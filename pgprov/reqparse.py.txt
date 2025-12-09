# -*- coding: utf-8 -*-
import re
from typing import Dict, Any, List, Optional

HOST_SPLIT_RE = re.compile(r"[,\s]+")

def parse_kv(content: str, keys_upper: List[str]) -> Dict[str, str]:
    """
    Универсальный парсер key = value из postgresql.conf-подобных файлов.
    Возвращает только ключи из keys_upper (в верхнем регистре).
    """
    out: Dict[str, str] = {}
    for line in content.splitlines():
        line = line.split("#", 1)[0]
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip().upper()
        v = v.strip().strip(" '\"")
        if k in keys_upper:
            out[k] = v
    return out

def _normalize_spaces(text: str) -> str:
    """
    Нормализация пробелов и переносов:
    - CRLF/CR -> LF
    - NBSP/EN/EM/thin/narrow NBSP -> обычный пробел
    - удаление zero-width символов (ZWSP/ZWJ/ZWNJ/BOM)
    """
    s = text.replace("\r\n", "\n").replace("\r", "\n")
    s = (s
         .replace("\u00A0", " ")   # NBSP
         .replace("\u2007", " ")   # Figure space
         .replace("\u2009", " ")   # Thin space
         .replace("\u2002", " ")   # En space
         .replace("\u2003", " ")   # Em space
         .replace("\u202F", " ")   # Narrow NBSP
         )
    s = (s
         .replace("\u200B", "")    # Zero-width space
         .replace("\u200C", "")    # Zero-width non-joiner
         .replace("\u200D", "")    # Zero-width joiner
         .replace("\uFEFF", "")    # Zero-width no-break space (BOM)
         )
    return s

def parse_request_text_strict(text: str) -> Dict[str, Any]:
    """
    Парсер заявки:
      - Наименование учетной записи (обязательно)
      - Хосты СУБД (обязательно), фильтруются по подстроке "-pgc"
      - Роль в СУБД (обязательно)
      - Команды GRANT: извлекаются все строки, начинающиеся с GRANT или ALTER DEFAULT PRIVILEGES.
        CREATE USER/ROLE исключаются, каждая команда завершается ';' при необходимости.
        После последней ';' обрезается посторонний текст, не относящийся к SQL.
      - Имя базы dbname извлекается из первого GRANT CONNECT ON DATABASE <dbname> TO ...
    """
    # Наименование учетной записи
    m = re.search(r"Наименование\s+учетной\s+записи\s*-\s*([^\r\n]+)", text, re.IGNORECASE)
    if not m:
        raise ValueError("Не найдено поле 'Наименование учетной записи - ...'")
    account_name = m.group(1).strip()

    # Хосты СУБД (только *-pgc*)
    m = re.search(r"Хосты\s+СУБД\s*-\s*([^\r\n]+)", text, re.IGNORECASE)
    if not m:
        raise ValueError("Не найдено поле 'Хосты СУБД - ...'")
    raw_hosts = m.group(1).strip()
    if not raw_hosts:
        raise ValueError("Список хостов пуст в поле 'Хосты СУБД - ...'")
    hosts_all = [h for h in HOST_SPLIT_RE.split(raw_hosts) if h]
    hosts = [h for h in hosts_all if "-pgc" in h]
    if not hosts:
        raise ValueError("В списке 'Хосты СУБД' отсутствуют хосты с префиксом -pgc")

    # Роль в СУБД
    m = re.search(r"Роль\s+в\s+СУБД\s*-\s*([^\r\n]+)", text, re.IGNORECASE)
    if m:
        role = m.group(1).strip()
    else:
        role = None

    # Email
    m = re.search(r"Email\s+заявителя\s*-\s*([^\r\n]+)", text, re.IGNORECASE)
    if m:
        email = m.group(1).strip()
    else:
        email = None

    # Нормализация всего текста и удаление декоративных разделителей
    full = _normalize_spaces(text)
    full = re.sub(r"(?m)^\s*-{3,}\s*$", "", full)

    # Извлекаем все команды как самостоятельные блоки:
    # от начала строки с GRANT | ALTER DEFAULT PRIVILEGES до следующего такого начала или конца текста
    cmd_re = re.compile(
        r"^[ \t]*(?:GRANT\b|ALTER[ \t]+DEFAULT[ \t]+PRIVILEGES\b|ALTER[ \t]+(?:USER|ROLE)\b)"
        r".*?"
        r"(?=^[ \t]*(?:GRANT\b|ALTER[ \t]+DEFAULT[ \t]+PRIVILEGES\b|ALTER[ \t]+(?:USER|ROLE)\b)|\Z)",
        flags=re.IGNORECASE | re.MULTILINE | re.DOTALL
    )
    raw_cmds = [m.group(0) for m in cmd_re.finditer(full)]

    grants_sql: List[str] = []
    for seg in raw_cmds:
        seg = _normalize_spaces(seg).strip()
        if not seg:
            continue
        
        # пост-обработка: обрезаем по последней ";" если дальше идет не SQL
        if ';' in seg:
            parts = seg.split(';')
            if len(parts) > 1:
                # Проверить, что после последней ";" нет SQL-продолжения
                after_semicolon = parts[-1].strip()
                if after_semicolon:
                    # SQL-ключевые слова, которые могут встречаться после ";"
                    sql_keywords = ['GRANT', 'ALTER', 'TO', 'ON', 'SCHEMA', 'TABLE', 'TABLES', 
                                   'SELECT', 'INSERT', 'UPDATE', 'DELETE', 'WITH', 'FOR', 'IN', 'SET', 'USER', 'ROLE']
                    # Если после ";" нет SQL-ключевых слов, обрезаем
                    if not any(word in after_semicolon.upper() for word in sql_keywords):
                        seg = ';'.join(parts[:-1]) + ';'
        
        up = seg.upper()
        if up.startswith("CREATE USER") or up.startswith("CREATE ROLE"):
            continue
        if up.startswith("GRANT") or up.startswith("ALTER DEFAULT PRIVILEGES") or up.startswith("ALTER USER") or up.startswith("ALTER ROLE"):
            if not seg.rstrip().endswith(";"):
                seg = seg.rstrip() + ";"
            grants_sql.append(seg)

    # Имя базы из первого GRANT CONNECT ON DATABASE ...
    dbname: Optional[str] = None
    if grants_sql:
        joined = "\n".join(grants_sql)
        m_db = re.search(
            r"\bGRANT\s+CONNECT\s+ON\s+DATABASE\s+(\"[^\"]+\"|[A-Za-z0-9_]+)\s+TO\s+",
            joined, flags=re.IGNORECASE
        )
        if m_db:
            raw_db = m_db.group(1)
            dbname = raw_db.strip('"')

    return {
        "account_name": account_name,
        "hosts": hosts,
        "role": role,
		"email": email,
        "grants_sql": grants_sql,
        "dbname": dbname
    }
