# -*- coding: utf-8 -*-
import shlex
from typing import Optional, Tuple, Dict, Any, List
from .sshclient import SSH

def parse_kv(content: str, keys_upper: List[str]) -> Dict[str, str]:
    out = {}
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

def discover_postgres_via_ps(ssh: SSH, db_user: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    rc, out, err = ssh.exec("ps -eo pid,args -ww", sudo=False)
    if rc != 0 or not out:
        return None, "ps listing failed: " + (err or out or "")
    pg_bin = None
    pg_args: Optional[List[str]] = None
    valid_names = ("/bin/postgres", "/postgres", "/postmaster", "/postgmaster")
    for line in out.splitlines():
        line = line.strip()
        if not line or line.startswith("PID "):
            continue
        parts = line.split(None, 1)
        if len(parts) < 2:
            continue
        argv = parts[1].split()
        if not argv:
            continue
        cmd0 = argv[0]
        if any(cmd0.endswith(name) for name in valid_names):
            pg_bin = cmd0
            pg_args = argv
            break
    if not pg_bin or not pg_args:
        return None, "cannot locate postgres binary in ps output"

    pg_data = None
    config_file = None
    port = None
    for i, a in enumerate(pg_args):
        if a == "-D" and i + 1 < len(pg_args):
            pg_data = pg_args[i + 1]
        elif a.startswith("--config-file="):
            config_file = a.split("=", 1)[1]
        elif a.startswith("--port="):
            try:
                port = int(a.split("=", 1)[1])
            except Exception:
                pass
    if not pg_data:
        return None, "PGDATA not found in postgres args (-D missing)"
    if not config_file:
        config_file = pg_data.rstrip("/") + "/postgresql.conf"

    psql_path = pg_bin.rsplit("/", 1)[0] + "/psql"
    # Check executable status on db_user
    rc, xout, xerr = ssh.exec(f"sudo -u {shlex.quote(db_user)} test -x {shlex.quote(psql_path)} || echo MISSING", sudo=False)
    if "MISSING" in (xout or ""):
        return None, "psql not executable at " + psql_path

    # 1) postmaster.pid
    socket_dir = None
    rc, pm, e = ssh.exec(f"sudo -u {shlex.quote(db_user)} cat {shlex.quote(pg_data)}/postmaster.pid", sudo=False)
    if rc == 0 and pm:
        lines = [l for l in pm.splitlines() if l]
        if len(lines) >= 4 and port is None:
            try:
                port = int(lines[3].strip())
            except Exception:
                pass
        if len(lines) >= 5:
            sd = lines[4].strip()
            if sd:
                socket_dir = sd

    # 2) postgresql.conf
    rc, cfg, e = ssh.exec(f"sudo -u {shlex.quote(db_user)} cat {shlex.quote(config_file)}", sudo=False)
    if rc == 0 and cfg:
        vals = parse_kv(cfg, ["PORT", "UNIX_SOCKET_DIRECTORIES"])
        if port is None and "PORT" in vals:
            try:
                port = int(vals["PORT"])
            except Exception:
                pass
        if not socket_dir and "UNIX_SOCKET_DIRECTORIES" in vals:
            raw = vals["UNIX_SOCKET_DIRECTORIES"]
            parts = [p.strip().strip("'\"") for p in raw.split(",")]
            parts = [p for p in parts if p]
            if parts:
                socket_dir = parts[0]

    return ({"port": port, "socket_dir": socket_dir, "psql_path": psql_path}, None)

def psql_exec(ssh: SSH, ctx: Dict[str, Any], sql: str, db_user: str, dbname: str = "postgres") -> Tuple[int, str, str]:
    parts = [shlex.quote(ctx["psql_path"])]
    if ctx.get("port"):
        parts += ["-p", str(int(ctx["port"]))]
    if ctx.get("socket_dir"):
        parts += ["-h", shlex.quote(ctx["socket_dir"])]
    parts += ["-tA", "-d", shlex.quote(dbname), "-c", shlex.quote(sql)]
    return ssh.exec(f"sudo -u {shlex.quote(db_user)} " + " ".join(parts), sudo=False)

def is_standby(ssh: SSH, ctx: Dict[str, Any], db_user: str) -> Tuple[bool, str]:
    rc, out, err = psql_exec(ssh, ctx, "select pg_is_in_recovery();", db_user=db_user)
    if rc != 0:
        return False, "psql error: " + (err or out)
    return (out.strip().lower() in ("t", "true", "1")), ""

def role_exists(ssh: SSH, ctx: Dict[str, Any], username: str, db_user: str) -> Tuple[bool, str]:
    u_esc = username.replace("'", "''")
    sql = "SELECT 1 FROM pg_roles WHERE rolname = '" + u_esc + "';"
    rc, out, err = psql_exec(ssh, ctx, sql, db_user=db_user)
    if rc != 0:
        return False, (err or out)
    return (out.strip() == "1"), ""