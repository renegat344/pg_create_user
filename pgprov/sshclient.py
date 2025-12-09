# -*- coding: utf-8 -*-
from typing import Optional, Tuple
import paramiko

class SSH:
    def __init__(self, host: str, user: Optional[str], password: Optional[str], timeout: int = 30, port: int = 22):
        self.host = host
        self.user = user
        self.password = password
        self.timeout = timeout
        self.port = port
        self.cli: Optional[paramiko.SSHClient] = None

    def connect(self):
        cli = paramiko.SSHClient()
        cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        cli.connect(
            hostname=self.host,
            port=self.port,
            username=self.user,
            password=self.password,
            timeout=self.timeout,
            allow_agent=True,
            look_for_keys=True,
        )
        self.cli = cli

    def close(self):
        if self.cli:
            self.cli.close()
            self.cli = None

    def exec(self, cmd: str, sudo: bool = False) -> Tuple[int, str, str]:
        if not self.cli:
            self.connect()
        final_cmd = f"sudo -n {cmd}" if sudo else cmd
        stdin, stdout, stderr = self.cli.exec_command(final_cmd, timeout=self.timeout)
        out = stdout.read().decode(errors="ignore").strip()
        err = stderr.read().decode(errors="ignore").strip()
        rc = stdout.channel.recv_exit_status()
        return rc, out, err