"""把 Casdoor 配成 hub 能用的登录：应用、分组、试用部门和试用账号。

读 deploy/.env，不把密码写进仓库。重复运行是补齐，不覆盖已有密码。
"""

import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
BASE = "http://127.0.0.1:8001"

GROUPS = [
    "platform-admin",
    "plugins",
    "presets",
    "audit",
    "company|试用公司",
    "dept|试用公司|综合部",
    "dept|试用公司|业务一部",
    "dept|试用公司|业务二部",
    "level|员工",
]

TRIAL_USERS = [
        ("zonghe", "综合部", "dept|试用公司|综合部"),
        ("yewu1", "业务一部", "dept|试用公司|业务一部"),
        ("yewu2", "业务二部", "dept|试用公司|业务二部"),
]


def load_env():
    env = {}
    for line in ENV_PATH.read_text().splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key] = value
    return env


def save_env(updates):
    text = ENV_PATH.read_text()
    lines = text.splitlines()
    keys = set()
    for index, line in enumerate(lines):
        if not line or line.startswith("#") or "=" not in line:
            continue
        key = line.split("=", 1)[0]
        if key in updates:
            lines[index] = f"{key}={updates[key]}"
            keys.add(key)
    for key, value in updates.items():
        if key not in keys:
            lines.append(f"{key}={value}")
    ENV_PATH.write_text("\n".join(lines) + "\n")


class Casdoor:
    def __init__(self, username, password):
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )
        self._json("POST", "/api/login", {
            "application": "app-built-in",
            "organization": "built-in",
            "username": username,
            "password": password,
            "type": "login",
            "signinMethod": "Password",
        })

    def _json(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(
            BASE + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with self.opener.open(req, timeout=20) as resp:
                payload = json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            payload = json.loads(exc.read().decode())
        if payload.get("status") != "ok":
            raise RuntimeError(f"{method} {path}: {payload.get('msg')}")
        return payload

    def get(self, path):
        return self._json("GET", path).get("data")

    def add(self, kind, body):
        try:
            self._json("POST", f"/api/add-{kind}", body)
            return "added"
        except RuntimeError as exc:
            message = str(exc).lower()
            if "exists" in message or "unique constraint" in message:
                return "exists"
            raise

    def update(self, kind, body, query):
        self._json("POST", f"/api/update-{kind}?{query}", body)


def main():
    env = load_env()
    client_id = env.get("DSH_OIDC_CLIENT_ID") or "dsh-hub"
    client_secret = env.get("DSH_OIDC_CLIENT_SECRET") or secrets.token_urlsafe(24)
    trial_password = env.get("DSH_TRIAL_PASSWORD") or secrets.token_urlsafe(12)
    origin = env["DSH_PUBLIC_ORIGIN"].rstrip("/")
    api = Casdoor(env["DSH_CASDOOR_ADMIN_USER"], env["DSH_CASDOOR_ADMIN_PASSWORD"])

    # built-in 里的用户全是 Casdoor 全局管理员，试用账号不放进去。
    # 登录用组织 dsh。管理员的 id 在创建时定为 admin，数据卷保持 dsh-web-admin。
    org = api.get("/api/get-organization?id=admin/built-in")
    org["name"] = "dsh"
    org["displayName"] = "试用公司"
    org["defaultApplication"] = "dsh-hub"
    org.pop("createdTime", None)
    print("org dsh:", api.add("organization", org))

    for name in GROUPS + [
        "plugin|dsh-web-sample",
        "rule|dsh-web-sample|dept|试用公司|业务一部",
    ]:
        state = api.add("group", {
            "owner": "dsh",
            "name": name,
            "displayName": name,
            "type": "Virtual",
            "isEnabled": True,
        })
        print(f"group {name}: {state}")

    def member(name, title, password, groups, is_admin=False):
        owned = [f"dsh/{group}" for group in groups]
        state = api.add("user", {
            "owner": "dsh",
            "name": name,
            "id": name,
            "displayName": title,
            "password": password,
            "signupApplication": "dsh-hub",
            "type": "normal-user",
            "isAdmin": is_admin,
            "isForbidden": False,
            "groups": owned,
        })
        if state == "exists":
            current = api.get(f"/api/get-user?id=dsh/{name}")
            merged = list(current.get("groups") or [])
            for group in owned:
                if group not in merged:
                    merged.append(group)
            current["groups"] = merged
            for key in (
                "password", "passwordSalt", "passwordType",
                "accessKey", "accessSecret",
            ):
                current.pop(key, None)
            api.update("user", current, f"id=dsh/{name}")
            state = "groups-updated"
        print(f"user {name}: {state}")

    current = None
    try:
        current = api.get("/api/get-application?id=admin/dsh-hub")
    except RuntimeError:
        current = None
    if current:
        app = current
    else:
        app = api.get("/api/get-application?id=admin/app-built-in")
        app["name"] = "dsh-hub"
    app["displayName"] = "DSH"
    app["organization"] = "dsh"
    app["cert"] = "cert-built-in"
    app["clientId"] = client_id
    app["clientSecret"] = client_secret
    app["redirectUris"] = [f"{origin}/hub/oauth_callback"]
    app["enablePassword"] = True
    app["grantTypes"] = ["authorization_code"]
    app["tokenFormat"] = "JWT"
    app["expireInHours"] = 168
    if current:
        api.update("application", app, "id=admin/dsh-hub")
        print("application dsh-hub: updated")
    else:
        api.add("application", app)
        print("application dsh-hub: added")

    member(
        "admin",
        "管理员",
        env["DSH_CASDOOR_ADMIN_PASSWORD"],
        [
            "platform-admin", "plugins", "presets", "audit",
            "company|试用公司", "dept|试用公司|综合部", "level|员工",
        ],
        is_admin=True,
    )
    for name, title, dept in TRIAL_USERS:
        extra = ["plugin|dsh-web-sample"] if name in ("zonghe", "yewu2") else []
        member(name, title, trial_password, [
            "company|试用公司", dept, "level|员工", *extra,
        ])

    save_env({
        "DSH_OIDC_CLIENT_ID": client_id,
        "DSH_OIDC_CLIENT_SECRET": client_secret,
        "DSH_OIDC_ISSUER": "http://casdoor:8000",
        "DSH_OIDC_PUBLIC_ORIGIN": "http://127.0.0.1:8001",
        "DSH_TRIAL_PASSWORD": trial_password,
    })
    print("env updated")


if __name__ == "__main__":
    main()
