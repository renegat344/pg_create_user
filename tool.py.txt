# -*- coding: utf-8 -*-
import argparse
import json
import sys
from pathlib import Path
from typing import Dict, Any, Optional
import secrets
import re
import os
import smtplib, ssl
from email.mime.text import MIMEText

from pgprov.sshclient import SSH
from pgprov.pgdiscover import discover_postgres_via_ps, psql_exec, is_standby, role_exists
from pgprov.reqparse import parse_request_text_strict
from pgprov.srt_api import SessionAPI
from pgprov.srt_json_parse import render_request_text, service_req_name_ok

REQUEST_DIR = Path("request")
PLAN_FILE = Path("jobs.json")
OUT_DIR = Path("out")
CONFIG_FILE = Path("config.json")

def load_config() -> Dict[str, Any]:
    if CONFIG_FILE.exists():
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    return {}

# --- SRT commands ---

def cmd_get_srt(args):
    cfg = load_config()
    api_cfg = (cfg.get("api") or {})
    base_url = args.base_url or api_cfg.get("base_url")
    verify = api_cfg.get("verify", True)
    headers = api_cfg.get("headers") or {}
    cookie_file = api_cfg.get("cookie_file", "session")
    api = SessionAPI(base_url=base_url, headers=headers, verify=verify, timeout=30, cookie_file=cookie_file)

    srt_num = args.srt.strip()
    srt = api.get_srt(srt_num)

    if not service_req_name_ok(srt):
        print(f"{srt_num}: пропущено (serviceReqName не содержит 'Создание учетных записей в СУБД')")
        return
    number, req_text, email = render_request_text(srt)
    if not number:
        number = srt_num
    REQUEST_DIR.mkdir(exist_ok=True)
    (REQUEST_DIR / f"{number}.txt").write_text(req_text, encoding="utf-8")
    # auto take in work
    assignee = api.username
    #404 error, invalid payload maybe
	#api.set_srt_assignee(number, assignee)
    api.set_srt_status(number, "PROGRESS")
    print(f"{number}: назначен {assignee}, переведён в работу (PROGRESS) и выгружен")

def cmd_get_srt_batch(args):
    cfg = load_config()
    api_cfg = (cfg.get("api") or {})
    base_url = args.base_url or api_cfg.get("base_url")
    verify = api_cfg.get("verify", True)
    headers = api_cfg.get("headers") or {}
    cookie_file = api_cfg.get("cookie_file", "session")
    api = SessionAPI(base_url=base_url, headers=headers, verify=verify, timeout=30, cookie_file=cookie_file)

    list_path = Path(args.list or "requests_list")
    if not list_path.exists():
        alt = Path("requsts_list")
        if alt.exists():
            list_path = alt
        else:
            print(f"Не найден файл списка: {list_path}", file=sys.stderr)
            sys.exit(2)
    REQUEST_DIR.mkdir(exist_ok=True)
    for line in list_path.read_text(encoding="utf-8").splitlines():
        srt_num = line.strip()
        if not srt_num:
            continue
        try:
            srt = api.get_srt(srt_num)
        except Exception as e:
            print(f"{srt_num}: ошибка запроса: {e}", file=sys.stderr)
            continue
        if not service_req_name_ok(srt):
            print(f"{srt_num}: пропущено (serviceReqName без 'Создание учетных записей в СУБД')")
            continue
        number, req_text, email = render_request_text(srt)
        if not number:
            number = srt_num
        (REQUEST_DIR / f"{number}.txt").write_text(req_text, encoding="utf-8")
        assignee = api.username
        #404 error, invalid payload maybe
        #api.set_srt_assignee(number, assignee)
        api.set_srt_status(number, "PROGRESS")
        print(f"{number}: назначен {assignee}, переведён в работу (PROGRESS) и выгружен")

def cmd_in_progress(args):
    cfg = load_config()
    api = SessionAPI(base_url=(cfg["api"]["base_url"]), headers=cfg["api"].get("headers"), verify=cfg["api"].get("verify", True))
    assignee = api.username
    for srt_num in args.srts.split(',') if ',' in args.srts else [args.srts]:
        api.set_srt_assignee(srt_num, assignee)
        api.set_srt_status(srt_num, "PROGRESS")
        print(f"{srt_num}: назначен {assignee}, PROGRESS")

def cmd_in_queue(args):
    cfg = load_config()
    api = SessionAPI(base_url=(cfg["api"]["base_url"]), headers=cfg["api"].get("headers"), verify=cfg["api"].get("verify", True))
    for srt_num in args.srts.split(',') if ',' in args.srts else [args.srts]:
        api.set_srt_status(srt_num, "QUEUED")
        print(f"{srt_num}: QUEUED")

def cmd_complete(args):
    cfg = load_config()
    api = SessionAPI(base_url=(cfg["api"]["base_url"]), headers=cfg["api"].get("headers"), verify=cfg["api"].get("verify", True))
    solution = args.solution or ""
    for srt_num in args.srts.split(',') if ',' in args.srts else [args.srts]:
        api.set_srt_solution(srt_num, "Выполнено", solution)
        api.set_srt_status(srt_num, "COMPLETED")
        print(f"{srt_num}: COMPLETED")
		
def cmd_reject(args):
    cfg = load_config()
    api = SessionAPI(base_url=(cfg["api"]["base_url"]), headers=cfg["api"].get("headers"), verify=cfg["api"].get("verify", True))
    solution = args.solution or ""
    for srt_num in args.srts.split(',') if ',' in args.srts else [args.srts]:
        api.set_srt_solution(srt_num, "Отклонено", solution)
        api.set_srt_status(srt_num, "COMPLETED")
        print(f"{srt_num}: COMPLETED")
		

def cmd_close_srt_batch(args):
    cfg = load_config()
    api = SessionAPI(base_url=(cfg["api"]["base_url"]), headers=cfg["api"].get("headers"), verify=cfg["api"].get("verify", True))
    out_path = Path("out")
    rejected_file = Path("rejected_srt")
    rejected = []
    solution = args.solution or "Работа выполнена"
    list_path = Path(args.list or "requests_list")
    srts = [line.strip() for line in list_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for srt_num in srts:
        if not (out_path / f"{srt_num}.txt").exists():
            print(f"{srt_num}: Задание отсутствует в списке обработанных")
            rejected.append(srt_num)
            continue
        api.set_srt_solution(srt_num, "Выполнено", solution)
        api.set_srt_status(srt_num, "COMPLETED")
        print(f"{srt_num}: completed")
    if rejected:
        rejected_file.write_text('\n'.join(rejected), encoding='utf-8')
        print("Некоторые SRT не завершены, см. rejected_srt")

# --- prepare с группировкой грантов по базам ---

def cmd_prepare(args):
    cfg = load_config()
    ssh_user = args.ssh_user or (cfg.get("ssh") or {}).get("user")
    ssh_password = args.ssh_password or (cfg.get("ssh") or {}).get("password")
    db_user = args.db_user or (cfg.get("ssh") or {}).get("db_user") or "postgres"

    plan = {"hosts": {}}
    errors: Dict[str, list] = {}

    if not REQUEST_DIR.exists():
        print("Нет папки request", file=sys.stderr)
        sys.exit(1)
    all_hosts = []
    parsed_requests = []
    srts_without_role = []
    for p in REQUEST_DIR.glob("*.txt"):
        srt = p.stem
        text = p.read_text(encoding="utf-8", errors="ignore")
        try:
            req = parse_request_text_strict(text)
            parsed_requests.append((srt, req))
            all_hosts.extend(req["hosts"])
            
            # Проверка наличия роли
            if req["role"] is None or not req["role"].strip():
                srts_without_role.append((srt, req["account_name"]))
        except ValueError as e:
            errors.setdefault(srt, []).append(str(e))
	
    if not parsed_requests:
        print("Нет валидных заявок для обработки.", file=sys.stderr)
        if errors:
            Path("prepare_errors.json").write_text(json.dumps(errors, indent=2, ensure_ascii=False), encoding="utf-8")
            print("Все заявки содержат ошибки парсинга. См. prepare_errors.json", file=sys.stderr)
        sys.exit(1)

    # Предупреждение о заявках без роли
    if srts_without_role:
        print("\n ВНИМАНИЕ: Обнаружены заявки без указания роли в СУБД:")
        for srt, acct_name in srts_without_role:
            print(f"  - {srt}: пользователь '{acct_name}'")
        print("\nДля этих заявок будет создан только пользователь без назначения базовой роли.")
        print("Пользователь не получит никаких прав, кроме явно указанных в блоке GRANT.")
        
        answer = input("\nПродолжить создание пользователей БЕЗ ролей? (yes/no): ").strip().lower()
        if answer != "yes":
            print("Отменено пользователем. Заявки без роли пропущены см. prepare_errors.json", file=sys.stderr)
            # Удаляем заявки без роли из обработки
            srt_set = {srt for srt, _ in srts_without_role}
            parsed_requests = [(srt, req) for srt, req in parsed_requests if srt not in srt_set]
            for srt in srt_set:
                errors.setdefault(srt, []).append("Пропущено: отсутствует роль в СУБД, обработка отклонена пользователем")
            if errors:
                Path("prepare_errors.json").write_text(json.dumps(errors, indent=2, ensure_ascii=False), encoding="utf-8")
            
            # Пересчитываем хосты после исключения заявок
            all_hosts = []
            for srt, req in parsed_requests:
                all_hosts.extend(req["hosts"])
            
            if not parsed_requests:
                print("Не осталось заявок для обработки после исключения заявок без роли.", file=sys.stderr)
                if errors:
                    Path("prepare_errors.json").write_text(json.dumps(errors, indent=2, ensure_ascii=False), encoding="utf-8")
                sys.exit(1)

    uniq_hosts = sorted(set(all_hosts))
    if not uniq_hosts:
        print("ВНИМАНИЕ: Не найдено ни одного хоста в валидных заявках.", file=sys.stderr)
        sys.exit(1)

    print("Найдены следующие хосты:", *uniq_hosts, sep="\n - ")
    answer = input("\nПродолжить подключение ко всем этим хостам? yes для продолжения: ").strip().lower()
    if answer != "yes":
        print("Отменено пользователем. Выход.")
        sys.exit(0)

    unresolved = [h for h in uniq_hosts if not can_resolve(h)]
    if unresolved:
        for h in unresolved:
            for srt, req in parsed_requests:
                if h in req["hosts"]:
                    errors.setdefault(srt, []).append(h + ": DNS resolve failed")
        print("Обнаружены неразрешимые имена, см. prepare_errors.json", file=sys.stderr)

    for srt, req in parsed_requests:
        for h in req["hosts"]:
            if h in unresolved:
                continue
            ssh = SSH(h, ssh_user, ssh_password)
            try:
                ssh.connect()
                ctx, derr = discover_postgres_via_ps(ssh, db_user=db_user)
                if derr:
                    errors.setdefault(srt, []).append(h + ": " + derr)
                    continue
                standby, serr = is_standby(ssh, ctx, db_user=db_user)
                if serr:
                    errors.setdefault(srt, []).append(h + ": ошибка проверки реплики: " + serr)
                    continue
                if standby:
                    continue

                host_entry = plan.setdefault("hosts", {}).setdefault(h, {})
                host_entry["ctx"] = {
                    "port": ctx.get("port"),
                    "socket_dir": ctx.get("socket_dir"),
                    "psql_path": ctx.get("psql_path"),
                    "db_user": db_user,
                }
                users = host_entry.setdefault("users", {})
                user_key = req["account_name"]

                user_entry = users.setdefault(user_key, {
                    "srt": srt, 
                    "role": req["role"], 
                    "role_settings": [],
                    "email": req["email"],
                    "db_sql": {}, 
                    "db_order": []
                })
                if user_entry.get("srt") != srt:
                    errors.setdefault(srt, []).append(h + ": конфликт SRT для пользователя " + user_key)
                    continue
                role_settings = user_entry["role_settings"]
                db_sql = user_entry["db_sql"]
                db_order = user_entry["db_order"]
                current_db = None
                fallback_db = req.get("dbname") or "postgres"
                re_connect = re.compile(r"\bGRANT\s+CONNECT\s+ON\s+DATABASE\s+(\"[^\"]+\"|[A-Za-z0-9_]+)\s+TO\s+", re.IGNORECASE)
                re_alter_user = re.compile(r"^ALTER\s+(?:USER|ROLE)\b", re.IGNORECASE)
                for q in req["grants_sql"]:
                    stmt = (q or "").strip()
                    if not stmt: continue
					
                    if re_alter_user.match(stmt):
                        if not stmt.endswith(";"):
                           stmt += ";"
                        role_settings.append(stmt)
                        continue

                    m = re_connect.search(stmt)
                    if m:
                        db = m.group(1).strip('"')
                        current_db = db
                        if db not in db_sql:
                            db_sql[db] = {"connect": [], "statements": []}
                            db_order.append(db)
                        db_sql[db]["connect"].append(stmt if stmt.endswith(";") else stmt + ";")
                        continue
                    up = stmt.upper()
                    if up.startswith("GRANT") or up.startswith("ALTER DEFAULT PRIVILEGES"):
                        db = current_db or fallback_db
                        if db not in db_sql:
                            db_sql[db] = {"connect": [], "statements": []}
                            db_order.append(db)
                        db_sql[db]["statements"].append(stmt if stmt.endswith(";") else stmt + ";")
                if not db_order:
                    db_sql["postgres"] = {"connect": [], "statements": []}
                    db_order.append("postgres")
            finally:
                ssh.close()

    PLAN_FILE.write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Сформирован jobs.json")
    if errors:
        Path("prepare_errors.json").write_text(json.dumps(errors, indent=2, ensure_ascii=False), encoding="utf-8")
        print("Есть ошибки парсинга/валидации, см. prepare_errors.json", file=sys.stderr)


def ensure_user(ssh: SSH, ctx: Dict[str, Any], username: str, password: str,
                role: Optional[str], role_settings: list, db_sql: dict, db_order: list, srt: Optional[str]) -> list:
    actions = []
    db_user = ctx.get("db_user") or "postgres"

    exists, err = role_exists(ssh, ctx, username, db_user=db_user)
    if err:
        actions.append("ERROR checking role " + username + ": " + err)
        return actions
    if exists:
        actions.append("ERROR: role " + username + " already exists; creation and grants skipped by policy")
        return actions
    def qident(s: str) -> str: return '"' + s.replace('"', '""') + '"'
    def qlit(s: str) -> str: return "'" + s.replace("'", "''") + "'"
    create_stmt = "CREATE ROLE " + qident(username) + " LOGIN PASSWORD " + qlit(password) + ";"
    rc, out, err = psql_exec(ssh, ctx, create_stmt, db_user=db_user, dbname="postgres")
    actions.append("CREATE ROLE " + username + ": rc=" + str(rc) + " " + (err or out))
    if rc != 0: return actions

    if role:
        grant_role = "GRANT " + qident(role) + " TO " + qident(username) + ";"
        rc, out, err = psql_exec(ssh, ctx, grant_role, db_user=db_user, dbname="postgres")
        actions.append("GRANT role " + role + " TO " + username + ": rc=" + str(rc) + " " + (err or out))
        if rc != 0:
            actions.append("WARNING: failed to grant base role " + role + ", continuing")

    if srt:
        comment_text = "SRT: " + srt
        comment_sql = "COMMENT ON ROLE " + qident(username) + " IS " + qlit(comment_text) + ";"
        rc, out, err = psql_exec(ssh, ctx, comment_sql, db_user=db_user, dbname="postgres")
        actions.append("COMMENT ON ROLE " + username + ": rc=" + str(rc) + " " + (err or out))
        if rc != 0:
            actions.append("WARNING: failed to set comment, continuing")

    for stmt in role_settings:
        rc, out, err = psql_exec(ssh, ctx, stmt, db_user=db_user, dbname="postgres")
        actions.append(f"SQL (role setting): {stmt} rc={rc} " + (err or out))
        if rc != 0:
            actions.append("WARNING: role setting failed, continuing")

    for db in db_order:
        for stmt in db_sql.get(db, {}).get("connect", []):
            rc, out, err = psql_exec(ssh, ctx, stmt, db_user=db_user, dbname="postgres")
            actions.append(f"SQL (CONNECT {db} in postgres): {stmt} rc={rc} " + (err or out))
            if rc != 0:
                actions.append(f"WARNING: connect grant failed for {db}, continuing")

    for db in db_order:
        for stmt in db_sql.get(db, {}).get("statements", []):
            rc, out, err = psql_exec(ssh, ctx, stmt, db_user=db_user, dbname=db)
            actions.append(f"SQL ({db}): {stmt} rc={rc} " + (err or out))
            if rc != 0:
                actions.append(f"WARNING: statement failed in {db}, continuing")
    return actions
	
def cmd_send_passwords(args):
    cfg = load_config()
    mail_cfg = cfg["mail"]
    plan = json.load(open("jobs.json", encoding="utf-8"))
    out_dir = Path("out")
		  
    # Собираем {srt: email} и путь к файлу для рассылки
    srt_to_email = {}
    for host, hdata in plan.get("hosts", {}).items():
        for user, udata in hdata.get("users", {}).items():
            srt = udata.get("srt")
            email = udata.get("email")
            if email:
                srt_to_email[srt] = email
            else:
                print("Нет почтового ящика для отправки по заявке " + srt)
                continue
            
    # SMTP connect
    #context = ssl.create_default_context()
    if mail_cfg.get("use_ssl", True):
        server = smtplib.SMTP_SSL(mail_cfg["smtp_host"], mail_cfg["smtp_port"], timeout=30)
    else:
        server = smtplib.SMTP(mail_cfg["smtp_host"], mail_cfg["smtp_port"], timeout=30)
        server.starttls(context=context)
    server.ehlo(mail_cfg["computer_name"])
    server.login(mail_cfg["smtp_user"], mail_cfg["smtp_password"])
    for srt, email in srt_to_email.items():
        body_path = out_dir / f"{srt}.txt"
        if not body_path.exists():
            print(f"  Нет файла: {body_path}, пропускаю отправку для заявки {srt}")
            continue
        with body_path.open("r", encoding="utf-8") as f:
            msg_body = f.read()
        msg = MIMEText(msg_body, 'plain', 'utf-8')
        msg['Subject'] = srt
        msg['From'] = mail_cfg["from_email"]
        msg['To'] = email
        server.sendmail(mail_cfg["from_email"], [email], msg.as_string())
        print(f"Отправлено на {email} по заявке {srt}")
    server.quit()

def cmd_run(args):
    cfg = load_config()
    ssh_user = args.ssh_user or (cfg.get("ssh") or {}).get("user")
    ssh_password = args.ssh_password or (cfg.get("ssh") or {}).get("password")
    if not PLAN_FILE.exists():
        print("Нет jobs.json, выполните prepare", file=sys.stderr)
        sys.exit(1)
    plan = json.loads(PLAN_FILE.read_text(encoding="utf-8"))
    results = {"hosts": {}}
    for host, hdata in plan.get("hosts", {}).items():
        ctx = hdata.get("ctx", {})
        host_res = {"users": {}, "ctx": ctx}
        ssh = SSH(host, ssh_user, ssh_password)
        try:
            ssh.connect()
            for user, udata in hdata.get("users", {}).items():
                pwd = gen_password(args.pw_length)
                actions = ensure_user(
                    ssh=ssh,
                    ctx=ctx,
                    username=user,
                    password=pwd,
                    role=udata.get("role"),
                    role_settings=udata.get("role_settings", []),
                    db_sql=udata.get("db_sql", {}),
                    db_order=udata.get("db_order", ["postgres"]),
                    srt=udata.get("srt"),
                )
                status = "error_exists" if any(a.startswith("ERROR: role") for a in actions) else "ok"
                host_res["users"][user] = {
                    "srt": udata.get("srt"),
                    "role": udata.get("role"),
				    "role_settings": udata.get("role_settings"),
                    "db_sql": udata.get("db_sql", {}),
                    "db_order": udata.get("db_order", ["postgres"]),
                    "password": pwd if args.show_passwords else "***",
                    "actions": actions,
                    "status": status,
                }
                if status == "ok" and any(a.startswith("CREATE ROLE") and "rc=0" in a for a in actions):
                    srt = udata.get("srt")
                    if srt:
                        append_srt_line(srt, host, user, pwd, write_files=not args.no_file_passwords)
        finally:
            ssh.close()
        results["hosts"][host] = host_res
    print(json.dumps(results, indent=2, ensure_ascii=False))

def gen_password(length: int = 16) -> str:
    allowed = "23456789abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ"
    if length < 16: length = 16
    return "".join(secrets.choice(allowed) for _ in range(length))

def append_srt_line(srt: str, host: str, user: str, password: str, write_files: bool = True):
    if not write_files:
        return
    OUT_DIR.mkdir(exist_ok=True)
    p = OUT_DIR / f"{srt}.txt"
    prev = p.read_text(encoding="utf-8") if p.exists() else ""
    p.write_text(prev + f"По заявке #{srt} на хосте {host} создан пользователь {user} с паролем {password} \n", encoding="utf-8")

def can_resolve(host: str) -> bool:
    import socket
    try:
        socket.getaddrinfo(host, 22)
        return True
    except Exception:
        return False

def main():
    ap = argparse.ArgumentParser(description="...Postgres Create User automation CLI...")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ap_get = sub.add_parser("get-srt", help="Fetch single SRT via API and write request/<SRT>.txt (filtered by serviceReqName)")
    ap_get.add_argument("srt", help="SRT number")
    ap_get.add_argument("--base-url", default=None)
    ap_get.set_defaults(func=cmd_get_srt)

    ap_getb = sub.add_parser("get-srt-batch", help="Fetch list from requests_list and write request/*.txt (filtered by serviceReqName)")
    ap_getb.add_argument("--list", default=None, help="Path to requests_list file (default: ./requests_list)")
    ap_getb.add_argument("--base-url", default=None, help="API base URL (overrides config.json api.base_url)")
    ap_getb.set_defaults(func=cmd_get_srt_batch)

    ap_inpr = sub.add_parser("in-progress", help="В работу SRT")
    ap_inpr.add_argument("srts", help="SRTs через запятую")
    ap_inpr.set_defaults(func=cmd_in_progress)

    ap_que = sub.add_parser("in-queue", help="В очередь SRT")
    ap_que.add_argument("srts", help="SRTs через запятую")
    ap_que.set_defaults(func=cmd_in_queue)

    ap_comp = sub.add_parser("complete", help="Завершить SRT c решением")
    ap_comp.add_argument("srts", help="SRTs через запятую")
    ap_comp.add_argument("--solution", default="", help="Текст решения")
    ap_comp.set_defaults(func=cmd_complete)
	
    ap_comp = sub.add_parser("reject", help="Отклонить SRT c решением")
    ap_comp.add_argument("srts", help="SRTs через запятую")
    ap_comp.add_argument("--solution", default="", help="Текст решения")
    ap_comp.set_defaults(func=cmd_reject)

    ap_close = sub.add_parser("close-srt-batch", help="Закрыть список")
    ap_close.add_argument("--list", default=None)
    ap_close.add_argument("--solution", default="Работа выполнена")
    ap_close.set_defaults(func=cmd_close_srt_batch)

    ap_prep = sub.add_parser("prepare", help="Parse requests, confirm hosts, discover psql/port/socket, exclude standbys, build jobs.json")
    ap_prep.add_argument("--ssh-user", default=None, help="SSH user (overrides config.json)")
    ap_prep.add_argument("--ssh-password", default=None, help="SSH password (overrides config.json)")
    ap_prep.add_argument("--db-user", default=None, help="System user for DB sudo (default: postgres)")
    ap_prep.set_defaults(func=cmd_prepare)
	
    ap_send = sub.add_parser("send-passwords", help="Разослать пароли по email из out/SRT.txt")
    ap_send.set_defaults(func=cmd_send_passwords)


    ap_run = sub.add_parser("run", help="Create users on hosts from jobs.json")
    ap_run.add_argument("--ssh-user", default=None, help="SSH user (overrides config.json)")
    ap_run.add_argument("--ssh-password", default=None, help="SSH password (overrides config.json)")
    ap_run.add_argument("--pw-length", type=int, default=16, help="Password length (>=16)")
    ap_run.add_argument("--show-passwords", action="store_true", help="Show passwords in stdout/JSON (files always real unless --no-file-passwords)")
    ap_run.add_argument("--no-file-passwords", action="store_true", help="Do not create out/<SRT>.txt with password")
    ap_run.set_defaults(func=cmd_run)
	

    args = ap.parse_args()
    args.func(args)

if __name__ == "__main__":
    main()