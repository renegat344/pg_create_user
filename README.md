╔═══════════════════════════════════════════════════════════════════════════╗
║   ██████╗  ██████╗  ██████╗      ██████╗ ██████╗ ███████╗                 ║
║   ██╔══██╗██╔════╝ ██╔════╝     ██╔═══██╗██╔══██╗██╔════╝                 ║
║   ██████╔╝██║  ███╗██║          ██║   ██║██████╔╝███████╗                 ║
║   ██╔═══╝ ██║   ██║██║          ██║   ██║██╔═══╝ ╚════██║                 ║
║   ██║     ╚██████╔╝╚██████╗     ╚██████╔╝██║     ███████║                 ║
║   ╚═╝      ╚═════╝  ╚═════╝      ╚═════╝ ╚═╝     ╚══════╝                 ║
║                                                                           ║
║         PGC-OPS SQL GrantZ Automator v.1.0                                ║
║         PostgreSQL User Provisioning Tool                                 ║
╚═══════════════════════════════════════════════════════════════════════════╝

=================================================================
Краткое описание

PGC-OPS SQL GrantZ Automator — инструмент автоматизации создания учетных записей и выдачи привилегий PostgreSQL по заявкам Sfera SM.
Автоматизирует: загрузку, разбор, исполнение заявок, управление статусами SRT, работу с множеством баз данных, аудит выплняемых действий.

=================================================================
Пример конфигурации (config.json)

{
  "ssh": {
    "user": "dbaops",
    "password": "your_ssh_password",
    "db_user": "postgres"
  },
  "api": {
    "base_url": "https://sm.test.ru",
    "headers": {
      "Accept": "application/json"
    },
    "verify": "/path/to/corp_bundle.pem",
    "cookie_file": "session"
  }
}

- "ssh": SSH-логин для подключения к БД-хостам.
- "db_user": UNIX-пользователь БД.
- "api": параметры подключения к SM REST API (если нужен корпоративный SSL — путь к PEM в verify).

=================================================================
Структура проекта

.
├── tool.py                  # Главный скрипт CLI
├── config.json              # Конфигурация SSH/API/CA
├── pgprov/                  # Вспомогательные модули
│   ├── srt_api.py           # Работа с API SM
│   ├── srt_json_parse.py    # Парсер SM-заявок
│   ├── reqparse.py          # Парсер ручных заявок
│   ├── ... (прочее)
├── request/                 # Здесь выгружаются заявки (request/SRT-xxxx.txt)
├── out/                     # Лог выдачи и паролей по SRT
├── jobs.json                # План выполнения на все хосты/БД
├── rejected_srt             # Список не закрытых заявок
└── session                  # Cookies для API авторизации

=================================================================
Основные команды

получить SRT:
    python3 tool.py get-srt SRT-20102020

получить список SRTs (список заявок в requests_list):
    python3 tool.py get-srt-batch [--base-url ...]

подготовка & формирорование jobs.json:
    python3 tool.py prepare --ssh-user admin --ssh-password mypass

выполнение заданий из jobs.json:
    python3 tool.py run --show-passwords

взять заявки в работу:
    python3 tool.py in-progress SRT-20102020,SRT-20102021

вернуть заявки в очередь:
    python3 tool.py in-queue SRT-20102021

завершить заявку(и) с текстом:
    python3 tool.py complete SRT-20102020 --solution "Учётная запись создана"

массовое закрытие с проверками:
    python3 tool.py close-srt-batch --solution "Процесс завершён"

=================================================================
Как это работает (кратко)

1. get-srt / get-srt-batch — скачивает заявки из SM, размещает *.txt в request/, берет их в работу.
2. prepare — анализирует заявки, строит jobs.json: группировка GRANT по базам, plan для всех хостов.
3. run — подключается по SSH, заводит роли, делает все GRANT/ADP по плану.
4. complete / close-srt-batch — закрывает заявки в SM, только если реально обработаны (out/).

=================================================================
jobs.json (фрагмент):

{
  "hosts": {
    "host-pgc001": {
      "users": {
        "tdm_reader": {
          "db_order": ["testdb", "proddb"],
          "db_sql": {
            "testdb": {
              "connect": ["GRANT CONNECT ON DATABASE testdb TO tdm_reader;"],
              "statements": [
                "GRANT USAGE ON SCHEMA public TO tdm_reader;",
                "GRANT SELECT ON ALL TABLES IN SCHEMA public TO tdm_reader;"
              ]
            },
            "proddb": {
              "connect": [
                "GRANT CONNECT ON DATABASE proddb TO tdm_reader;"
              ],
              "statements": [
                "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO tdm_reader;"
              ]
            }
          },
          "srt": "SRT-20102020"
        }
      }
    }
  }
}

=================================================================
Troubleshooting

SSL error (certificate verify failed):  
 - Получите корпоративный CA-бандл в PEM, пропишите путь в config.json ("verify": "...").
 - Или экспортируйте переменную REQUESTS_CA_BUNDLE в среде.

Ошибка парсинга заявок — смотри prepare_errors.json  
Нет файла out/SRT — заявка не считается обработанной при close-srt-batch, её номер кладётся в rejected_srt.


=================================================================
Дополнительные параметры и переопределения

Параметры можно задавать через config.json (по умолчанию)  
ИЛИ ключами командной строки (они ПЕРЕЗАПИСЫВАЮТ значения из config.json):

--base-url <url>            # Адрес API SM (переопределяет config.json api.base_url)
--ssh-user <user>           # SSH-логин для подключения к хостам (поверх config.json)
--ssh-password <password>   # SSH-пароль (поверх config.json)
--db-user <user>            # Unix-пользователь базы (поверх config.json)
--pw-length <N>             # Длина генерируемого пароля (default: 16) для run
--list <file>               # Для get-srt-batch / close-srt-batch — указать файл со списком заявок
--solution "<text>"         # Завершение SRT: текст для поля "Решение" (по умолчанию: "Работа выполнена")

Для TLS к API:
--no-verify                 # Отключить проверку SSL/CA (НЕ для прода!)
--ca-bundle <path>          # Путь к PEM с корпоративными корнями (поверх verify из config)

Особенности команд:

--show-passwords            # Показывает реальные пароли в stdout при run (иначе только маски)
--no-file-passwords         # Не сохранять пароли пользователей в out/SRT.txt

По умолчанию используются параметры из config.json, если не указано иначе.

=================================================================
Примеры с дополнительными ключами:

python3 tool.py run --show-passwords --pw-length 24
python3 tool.py get-srt XXX --base-url https://sm.test.ru --no-verify
python3 tool.py close-srt-batch --solution "Все ок" --list my_requests.txt

=================================================================
Приоритеты параметров:

Порядок приоритета параметров (от большего к меньшему):
1. Ключи командной строки (--base-url, --ssh-user и т.п.)
2. Значения из config.json
3. Значения “по умолчанию” (например, --pw-length 16, --solution "Работа выполнена")

=================================================================
Обратите внимание:

- Если указан ключ в CLI, он используется всегда, игнорируя аналогичный в конфиге.
- Если ключ не указан явно, берётся значение из config.json.
- Если ключ не найден ни в CLI, ни в config.json — используется внутреннее дефолтное значение команды.
- Все boolean/флаговые параметры (например --show-passwords, --no-file-passwords, --no-verify) по умолчанию Off, включайте по необходимости.

=================================================================
Примеры типового workflow

# 1. Скачайте нужные заявки в request/ и сразу назначьте себе:
python3 tool.py get-srt-batch --base-url https://sm.test.ru

# 2. Постройте jobs.json для всех хостов:
python3 tool.py prepare --ssh-user dba --ssh-password dba123 --db-user postgres

# 3. Выполните run и получите пароли:
python3 tool.py run --show-passwords

# 4. Завершите заявки в SM:
python3 tool.py close-srt-batch --solution "READY!"

=================================================================

Пользуйтесь и не забывайте проверять выходные логи out/ и jobs.json для аудита!
