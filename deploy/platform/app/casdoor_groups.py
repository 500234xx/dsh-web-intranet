"""读取 Casdoor 里的预装分组。管理这些分组用 Casdoor 自己的界面。"""

import json
import time
import urllib.request
from http.cookiejar import CookieJar

_cache = {"at": 0.0, "names": []}


def list_group_names(origin: str, username: str, password: str, ttl: float = 30) -> list:
    now = time.monotonic()
    if _cache["names"] and now - _cache["at"] < ttl:
        return list(_cache["names"])
    if not origin or not username or not password:
        return []
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    body = json.dumps({
        "application": "app-built-in",
        "organization": "built-in",
        "username": username,
        "password": password,
        "type": "login",
        "signinMethod": "Password",
    }).encode()
    opener.open(
        urllib.request.Request(
            origin.rstrip("/") + "/api/login",
            data=body,
            headers={"Content-Type": "application/json"},
        ),
        timeout=8,
    ).read()
    payload = json.loads(
        opener.open(
            urllib.request.Request(
                origin.rstrip("/") + "/api/get-groups?owner=dsh&p=1&pageSize=200"
            ),
            timeout=8,
        ).read()
    )
    names = []
    for group in payload.get("data") or []:
        name = group.get("name") if isinstance(group, dict) else ""
        if name:
            names.append(name)
    _cache["at"] = now
    _cache["names"] = names
    return list(names)


def _open_session(origin: str, username: str, password: str):
    body = json.dumps({
        "application": "app-built-in",
        "organization": "built-in",
        "username": username,
        "password": password,
        "type": "login",
        "signinMethod": "Password",
    }).encode()
    jar = CookieJar()
    opener = urllib.request.build_opener(HTTPCookieProcessor(jar))
    opener.open(
        urllib.request.Request(
            origin.rstrip("/") + "/api/login",
            data=body,
            headers={"Content-Type": "application/json"},
        ),
        timeout=8,
    ).read()
    return opener


def post_record(origin: str, username: str, password: str, record: dict) -> bool:
    """把一条审计写进 Casdoor 记录页。Casdoor 不可达时返回 False，不挡主流程。"""
    try:
        opener = _open_session(origin, username, password)
        req = urllib.request.Request(
            origin.rstrip("/") + "/api/add-record",
            data=json.dumps(record).encode(),
            headers={"Content-Type": "application/json"},
        )
        payload = json.loads(opener.open(req, timeout=8).read())
        return payload.get("status") == "ok"
    except Exception:
        return False
