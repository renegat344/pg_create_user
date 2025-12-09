# -*- coding: utf-8 -*-
from typing import Dict, Any, Tuple, Optional, List

def _normalize_spaces(text: str) -> str:
    s = text.replace("\r\n", "\n").replace("\r", "\n")
    s = (s
         .replace("\u00A0", " ")
         .replace("\u2007", " ")
         .replace("\u2009", " ")
         .replace("\u2002", " ")
         .replace("\u2003", " ")
         .replace("\u202F", " "))
    s = (s
         .replace("\u200B", "")
         .replace("\u200C", "")
         .replace("\u200D", "")
         .replace("\uFEFF", ""))
    return s

def _cf_to_map(custom_fields: List[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for it in custom_fields or []:
        name = (it.get("name") or it.get("code") or "").strip()
        if not name:
            continue
        out[name] = it.get("value")
    return out

def _first_nonempty(*vals: Optional[str]) -> Optional[str]:
    for v in vals:
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None

def render_request_text(srt: Dict[str, Any]) -> Tuple[str, str]:
    number = str(srt.get("number") or srt.get("id") or "").strip()
    srt_contact = srt.get("srtContactPerson")
    if srt_contact and isinstance(srt_contact, dict):
        email = srt_contact.get("email")
    #Let use only json as request text
	#req_details = _normalize_spaces(str(srt.get("requestDetails") or ""))
    cf_map = _cf_to_map(srt.get("customFieldsValues") or [])
    params = srt.get("params") or {}

    #if req_details:
    #    text = req_details
    #    if not text.endswith("\n"):
    #        text += "\n"
    #    return number, text

    action = _first_nonempty(cf_map.get("Требуемое действие"), params.get("Требуемое действие"))
    acct_kind = _first_nonempty(cf_map.get("Вид учетной записи"), params.get("Вид учетной записи"))
    db_type = _first_nonempty(cf_map.get("Тип СУБД"), params.get("Тип СУБД")) or "PostgreSQL"
    acct_name = _first_nonempty(cf_map.get("Наименование учетной записи"), params.get("Наименование учетной записи"))
    hosts = _first_nonempty(cf_map.get("Хосты СУБД"), params.get("Хосты СУБД"))
    base_role = _first_nonempty(cf_map.get("Роль в СУБД"), params.get("Роль в СУБД"))
    perms = _first_nonempty(cf_map.get("Полномочия УЗ"), params.get("Полномочия УЗ"))
    reason = _first_nonempty(cf_map.get("Обоснование"), params.get("Обоснование"))
    system_name = _first_nonempty(cf_map.get("ИТ-система, для которой создается УЗ"), params.get("ИТ-система, для которой создается УЗ"))
    contour = _first_nonempty(cf_map.get("Контур"), params.get("Контур"))
    owner = _first_nonempty(cf_map.get("Владелец УЗ"), params.get("Владелец УЗ"))
    ais_link = _first_nonempty(cf_map.get("Ссылка на АИС"), params.get("Ссылка на АИС"))
    ke_name = _first_nonempty(cf_map.get("Наименование КЕ СУБД"), params.get("Наименование КЕ СУБД"))
    descr = _normalize_spaces(_first_nonempty(cf_map.get("Описание"), params.get("Описание")) or "")
    term = _first_nonempty(cf_map.get("Срок действия учетной записи"), params.get("Срок действия учетной записи")) or "Бессрочно"
	

    lines: List[str] = []
    lines.append("ЕАСУП - Создание учетных записей в СУБД")
    if action: lines.append("Требуемое действие: " + action)
    if acct_kind: lines.append("Вид учетной записи - " + acct_kind)
    if db_type: lines.append("Тип СУБД - " + db_type)
    if acct_name: lines.append("Наименование учетной записи - " + acct_name)
    if hosts: lines.append("Хосты СУБД - " + hosts)
    if base_role: lines.append("Роль в СУБД - " + base_role)
    if perms: lines.append("Полномочия УЗ - " + perms)
    if reason: lines.append("Обоснование - " + reason)
    if system_name: lines.append("ИТ-система, для которой создается УЗ - " + system_name)
    if contour: lines.append("Контур - " + contour)
    if owner: lines.append("Владелец УЗ - " + owner)
    if ais_link: lines.append("Ссылка на АИС - " + ais_link)
    if ke_name: lines.append("Наименование КЕ СУБД - " + ke_name)
    if email: lines.append("Email заявителя - " + email)
    if descr:
        lines.append("Описание - " + descr.strip())
    lines.append("Срок действия учетной записи - " + term)
    text = "\n".join(lines) + "\n"
    return number, text, email

def service_req_name_ok(srt: Dict[str, Any]) -> bool:
    for cf in srt.get("customFieldsValues") or []:
        name = (cf.get("name") or cf.get("code") or "").strip()
        val = str(cf.get("value") or "")
        if name in ("serviceReqName", "Сервисный запрос") and "Создание учетных записей в СУБД" in val:
            return True
    return False