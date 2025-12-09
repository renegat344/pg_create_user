# -*- coding: utf-8 -*-
from typing import Dict, Any, Optional, List
import requests
import pickle
import json
import getpass

class SessionAPI:
    def __init__(self, base_url: str, headers: Optional[Dict[str, str]] = None,
                 verify: Optional[object] = True, timeout: int = 30, cookie_file: str = "session"):
        self.base_url = base_url.rstrip("/")
        self.verify = verify  # bool or str (path to CA bundle)
        self.timeout = timeout
        self.cookie_file = cookie_file
        self.s = requests.Session()
        self.s.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0 Safari/537.36"
        })
        if headers:
            self.s.headers.update(headers)
        self._restore_cookies()
        try:
            if not self.logged_in():
                self.login()
        except requests.exceptions.SSLError as e:
            hint = (
                "SSL error: попробуйте задать api.verify (config.json: путь к CA-бандлу .pem), "
                "или переменную REQUESTS_CA_BUNDLE, либо для отладки --no-verify."
            )
            raise SystemExit(f"[TLS] {e}\n{hint}")
        self.username = self._get_username()
        self._save_cookies()

    def _restore_cookies(self):
        try:
            with open(self.cookie_file, "rb") as f:
                self.s.cookies.update(pickle.load(f))
        except FileNotFoundError:
            pass

    def _save_cookies(self):
        try:
            with open(self.cookie_file, "wb") as f:
                pickle.dump(self.s.cookies, f)
        except Exception:
            pass

    def login(self):
        user = input("Username: ").strip()
        auth_url = f"{self.base_url}/api/auth/login"
        auth_headers = {"content-type": "application/json"}
        while True:
            pwd = getpass.getpass()
            payload = json.dumps({"username": user, "password": pwd})
            r = self.s.post(auth_url, headers=auth_headers, data=payload,
                            timeout=self.timeout, verify=self.verify)
            if r.status_code == 200:
                self._save_cookies()
                return
            else:
                print("Ошибка аутентификации, попробуйте снова.")

    def logged_in(self) -> bool:
        url = f"{self.base_url}/api/profile/user-info"
        r = self.s.get(url, timeout=self.timeout, verify=self.verify)
        return r.status_code == 200

    def _get_username(self) -> str:
        url = f"{self.base_url}/api/profile/user-info"
        r = self.s.get(url, timeout=self.timeout, verify=self.verify)
        if r.ok:
            try:
                login = r.json().get("login", "")
                return (login or "").split("@")[0]
            except Exception:
                return ""
        return ""

    def get_srt(self, srt_num: str) -> Dict[str, Any]:
        url = f"{self.base_url}/app/sr/api/v0.1/entities/{srt_num}"
        r = self.s.get(url, timeout=self.timeout, verify=self.verify)
        r.raise_for_status()
        data = r.json()
        data["params"] = self.get_params(srt_num)
        return data

    def get_params(self, srt_num: str) -> Dict[str, Any]:
        url = f"{self.base_url}/app/sr/api/v0.1/entities/{srt_num}/parameters"
        r = self.s.get(url, timeout=self.timeout, verify=self.verify)
        r.raise_for_status()
        params: Dict[str, Any] = {}
        for field in r.json():
            params[str(field.get("label") or "")] = field.get("value")
        return params

    def set_srt_assignee(self, srt_num, assignee):
        payload = {"assignee": assignee.upper(), "propertiesToRemove": [], "customFieldsValues": [], "customFieldCodesToRemove": []}
        r = self.s.patch(f"{self.base_url}/app/sr/api/v0.1/entities/{srt_num}", data=json.dumps(payload),
                         headers={'content-type': "application/json"}, timeout=self.timeout, verify=self.verify)
        r.raise_for_status()

    def set_srt_status(self, srt_num, status):
        payload = {"status": status, "customFieldsValues": [], "propertiesToRemove": [], "attributesToRemove": [], "customFieldCodesToRemove": []}
        r = self.s.patch(f"{self.base_url}/app/sr/api/v0.1/entities/{srt_num}", data=json.dumps(payload),
                         headers={'content-type': "application/json"}, timeout=self.timeout, verify=self.verify)
        r.raise_for_status()

    def set_srt_solution(self, srt_num, closing_code, solution):
        payload = {
            "solution": {
                "pageId": "MY_SOLUTION",
                "header": "Мое решение",
                "solution": solution,
                "instruction": "",
                "changed": False,
                "version": "1",
                "problems": "",
                "endDate": "",
                "closeCode": "",
                "workgroups": []
            },
            "customFieldsValues": [{"code": "srtClosingCode", "value": closing_code}],
            "propertiesToRemove": [],
            "attributesToRemove": [],
            "customFieldCodesToRemove": []
        }
        r = self.s.patch(f"{self.base_url}/app/sr/api/v0.1/entities/{srt_num}", data=json.dumps(payload),
                         headers={'content-type': "application/json"}, timeout=self.timeout, verify=self.verify)
        r.raise_for_status()