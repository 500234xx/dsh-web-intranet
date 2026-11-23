"""模拟 ISC 统一权限平台：按手册实现 OAuth2 三步 + 同步推送。

只用于开发联调（DSH_IDP=isc 时顶替真 ISC），验证整条链路：
  authorize（登录页→回 ticket）→ accessToken（ticket 换 token）
  → profile（iscAdCode 等字段）。启动后把组织/用户按
  {"op","records"} 原报文推给 platform 的 /api/idp/sync。

用户/组织数据走 ISC_MOCK_DATA JSON 环境变量；默认值见 SEED。
"""

import asyncio
import json
import os
import secrets
import time
import urllib.parse

import httpx
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

ISC_BASE = os.environ.get("ISC_MOCK_BASE", "http://mock-isc:9100").rstrip("/")
ISC_PUBLIC = os.environ.get(
    "ISC_MOCK_PUBLIC_BASE", "http://127.0.0.1:9100"
).rstrip("/")
CLIENT_ID = os.environ.get("ISC_MOCK_CLIENT_ID", "dsh-web")
CLIENT_SECRET = os.environ.get("ISC_MOCK_CLIENT_SECRET", "dsh-web-secret")
PLATFORM_URL = os.environ.get(
    "DSH_PLATFORM_INTERNAL_URL", "http://platform:8000"
).rstrip("/")
PLATFORM_TOKEN = os.environ.get("DSH_PLATFORM_API_TOKEN", "")

# 默认用户和组织：仿真实统一权限（4A）名录——市供电公司 → 职能部门 →
# 班组三级，人名/登录名（拼音）/岗位（主任·主管·专责·职员·班组长）
# 均按真实样式。iscAdCode 即登录名 → 我们的 username。admin 是平台
# 种子管理员保留；其余登录名与 e2e 零耦合（测试不引用种子账号）。
SEED = {
    "orgs": [
        {"BIZORG_ID": "o1", "BIZORG_NAME": "清源供电公司",
         "PARENT_BIZORG_ID": "", "BIZORG_TYPE": "公司"},
        {"BIZORG_ID": "o2", "BIZORG_NAME": "办公室",
         "PARENT_BIZORG_ID": "o1", "BIZORG_TYPE": "部门"},
        {"BIZORG_ID": "o3", "BIZORG_NAME": "发展策划部",
         "PARENT_BIZORG_ID": "o1", "BIZORG_TYPE": "部门"},
        {"BIZORG_ID": "o4", "BIZORG_NAME": "财务资产部",
         "PARENT_BIZORG_ID": "o1", "BIZORG_TYPE": "部门"},
        {"BIZORG_ID": "o5", "BIZORG_NAME": "人力资源部",
         "PARENT_BIZORG_ID": "o1", "BIZORG_TYPE": "部门"},
        {"BIZORG_ID": "o6", "BIZORG_NAME": "安全监察部",
         "PARENT_BIZORG_ID": "o1", "BIZORG_TYPE": "部门"},
        {"BIZORG_ID": "o7", "BIZORG_NAME": "信息通信分公司",
         "PARENT_BIZORG_ID": "o1", "BIZORG_TYPE": "部门"},
        {"BIZORG_ID": "o8", "BIZORG_NAME": "调度自动化班",
         "PARENT_BIZORG_ID": "o7", "BIZORG_TYPE": "班组"},
        {"BIZORG_ID": "o9", "BIZORG_NAME": "信息运维班",
         "PARENT_BIZORG_ID": "o7", "BIZORG_TYPE": "班组"},
    ],
    "users": [
        {"USER_ID": "u-admin", "LOGIN_NAME": "admin",
         "REAL_NAME": "系统管理员", "USER_STATUS": "1",
         "BIZORG_ID": "o2", "POSITION_NAME": "信息管理专责",
         "password": "wsad8246"},
        {"USER_ID": "u-zhangwg", "LOGIN_NAME": "zhangwg",
         "REAL_NAME": "张伟国", "USER_STATUS": "1",
         "BIZORG_ID": "o2", "POSITION_NAME": "办公室主任",
         "password": "Demo@2026"},
        {"USER_ID": "u-liuy", "LOGIN_NAME": "liuy",
         "REAL_NAME": "刘雅静", "USER_STATUS": "1",
         "BIZORG_ID": "o3", "POSITION_NAME": "计划主管",
         "password": "Demo@2026"},
        {"USER_ID": "u-maj", "LOGIN_NAME": "maj",
         "REAL_NAME": "马骏", "USER_STATUS": "1",
         "BIZORG_ID": "o3", "POSITION_NAME": "电网规划专责",
         "password": "Demo@2026"},
        {"USER_ID": "u-chenmh", "LOGIN_NAME": "chenmh",
         "REAL_NAME": "陈明辉", "USER_STATUS": "1",
         "BIZORG_ID": "o4", "POSITION_NAME": "财务副主任",
         "password": "Demo@2026"},
        {"USER_ID": "u-xuf", "LOGIN_NAME": "xuf",
         "REAL_NAME": "徐帆", "USER_STATUS": "1",
         "BIZORG_ID": "o4", "POSITION_NAME": "预算管理职员",
         "password": "Demo@2026"},
        {"USER_ID": "u-wangyy", "LOGIN_NAME": "wangyy",
         "REAL_NAME": "王媛媛", "USER_STATUS": "1",
         "BIZORG_ID": "o5", "POSITION_NAME": "薪酬管理职员",
         "password": "Demo@2026"},
        {"USER_ID": "u-zhaop", "LOGIN_NAME": "zhaop",
         "REAL_NAME": "赵鹏", "USER_STATUS": "1",
         "BIZORG_ID": "o6", "POSITION_NAME": "安全监察专责",
         "password": "Demo@2026"},
        {"USER_ID": "u-sunl", "LOGIN_NAME": "sunl",
         "REAL_NAME": "孙丽", "USER_STATUS": "1",
         "BIZORG_ID": "o7", "POSITION_NAME": "信息通信分公司经理",
         "password": "Demo@2026"},
        {"USER_ID": "u-zhout", "LOGIN_NAME": "zhout",
         "REAL_NAME": "周涛", "USER_STATUS": "1",
         "BIZORG_ID": "o8", "POSITION_NAME": "调度自动化班长",
         "password": "Demo@2026"},
        {"USER_ID": "u-wux", "LOGIN_NAME": "wux",
         "REAL_NAME": "吴霞", "USER_STATUS": "1",
         "BIZORG_ID": "o8", "POSITION_NAME": "自动化运维技术",
         "password": "Demo@2026"},
        {"USER_ID": "u-zhengj", "LOGIN_NAME": "zhengj",
         "REAL_NAME": "郑建国", "USER_STATUS": "1",
         "BIZORG_ID": "o9", "POSITION_NAME": "信息运维班长",
         "password": "Demo@2026"},
        {"USER_ID": "u-huy", "LOGIN_NAME": "huy",
         "REAL_NAME": "胡晓燕", "USER_STATUS": "1",
         "BIZORG_ID": "o9", "POSITION_NAME": "信息系统运维技术",
         "password": "Demo@2026"},
        {"USER_ID": "u-lim", "LOGIN_NAME": "lim",
         "REAL_NAME": "李明", "USER_STATUS": "1",
         "BIZORG_ID": "o2", "POSITION_NAME": "文书",
         "password": "Demo@2026"},
    ],
}

_data = json.loads(os.environ.get("ISC_MOCK_DATA") or "null") or SEED
USERS = {u["LOGIN_NAME"]: u for u in _data["users"]}
ORGS = _data["orgs"]

# ticket → {user, redirect_uri, at}；token → user_login_name
TICKETS = {}
TOKENS = {}

app = FastAPI()


# 公网试用期 /admin 钥匙门：开发联调的管理页能建号删号，暴露公网
# 就等于开放注册。DSH_MOCK_ISC_ADMIN_KEY 设了才启用——带对 ?key=
# 换 cookie 免得每次都带；没设（纯内网联调）保持原样无感。
@app.middleware("http")
async def _admin_gate(request: Request, call_next):
    key = os.environ.get("DSH_MOCK_ISC_ADMIN_KEY", "")
    if key and request.url.path.startswith("/admin"):
        ok = request.cookies.get("mock_isc_admin") == key \
            or request.query_params.get("key", "") == key
        if not ok:
            return HTMLResponse(
                "<h3>管理页已上锁（公网试用期间）</h3>"
                "<p>需要维护名录请联系管理员，或在链接后加 ?key=钥匙。</p>",
                status_code=403)
        resp = await call_next(request)
        if request.query_params.get("key", "") == key \
                and request.cookies.get("mock_isc_admin") != key:
            resp.set_cookie("mock_isc_admin", key, httponly=True)
        return resp
    return await call_next(request)

LOGIN_PAGE = """<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>统一权限平台登录（模拟）</title><style>
body{font:14px/1.6 system-ui,sans-serif;display:flex;justify-content:center;
align-items:center;min-height:100vh;margin:0;background:#f5f6f8}
.card{background:#fff;border:1px solid #e5e5e5;border-radius:10px;
padding:32px 36px;width:320px}
h1{font-size:18px;margin:0 0 4px}p{color:#888;font-size:13px;margin:0 0 20px}
input{width:100%;box-sizing:border-box;padding:8px 10px;margin:6px 0;
border:1px solid #ddd;border-radius:6px;font:inherit}
button{width:100%;padding:9px;margin-top:14px;background:#2563eb;color:#fff;
border:0;border-radius:6px;font:inherit;cursor:pointer}
.err{color:#c0392b;font-size:13px;min-height:18px}
.tag{display:inline-block;background:#fff7e6;color:#ad6800;border:1px solid
#ffd591;border-radius:4px;font-size:12px;padding:0 6px;margin-left:6px}
</style></head><body><div class="card">
<h1>统一权限平台<span class="tag">模拟</span></h1>
<p>ISC_SSO · OAuth2 单点登录</p>
<form method="post" action="/isc_sso/oauth2.0/authorize">
<input type="hidden" name="client_id" value="__CID__">
<input type="hidden" name="redirect_uri" value="__URI__">
<input type="hidden" name="state" value="__STATE__">
<input name="login_name" placeholder="登录账号" autofocus required>
<input name="password" type="password" placeholder="口令" required>
<div class="err">__ERR__</div>
<button>登 录</button>
</form></div></body></html>"""


def _page(client_id="", redirect_uri="", state="", err=""):
    return (LOGIN_PAGE
            .replace("__CID__", client_id)
            .replace("__URI__", redirect_uri)
            .replace("__STATE__", state)
            .replace("__ERR__", err))


def _issue_ticket(login_name: str, redirect_uri: str) -> str:
    ticket = "ST-" + secrets.token_hex(16)
    TICKETS[ticket] = {
        "user": login_name, "redirect_uri": redirect_uri, "at": time.time(),
    }
    return ticket


@app.get("/isc_sso/oauth2.0/authorize", response_class=HTMLResponse)
async def authorize_get(request: Request):
    q = request.query_params
    return _page(q.get("client_id", ""), q.get("redirect_uri", ""),
                 q.get("state", ""))


@app.post("/isc_sso/oauth2.0/authorize", response_class=HTMLResponse)
async def authorize_post(
    login_name: str = Form(""),
    password: str = Form(""),
    client_id: str = Form(""),
    redirect_uri: str = Form(""),
    state: str = Form(""),
):
    user = USERS.get(login_name)
    if client_id != CLIENT_ID:
        return _page(client_id, redirect_uri, state, "client_id 未注册")
    if not user or user.get("password") != password:
        return _page(client_id, redirect_uri, state, "账号或口令错误")
    if user.get("IS_DELETED") == "1" or str(user.get("USER_STATUS") or "1").strip().lower() in ("0", "2", "disabled", "inactive", "停用", "冻结"):
        return _page(client_id, redirect_uri, state, "账号已停用")
    ticket = _issue_ticket(login_name, redirect_uri)
    sep = "&" if "?" in redirect_uri else "?"
    return RedirectResponse(
        f"{redirect_uri}{sep}ticket={ticket}&state={state}",
        status_code=302,
    )


@app.post("/isc_sso/oauth2.0/accessToken")
async def access_token(request: Request):
    form = await request.form()
    ticket = form.get("code", "")
    if form.get("client_id") != CLIENT_ID:
        return JSONResponse({"error": "invalid_client"}, status_code=401)
    if CLIENT_SECRET and form.get("client_secret") not in (
        CLIENT_SECRET, None, ""
    ):
        return JSONResponse({"error": "invalid_secret"}, status_code=401)
    t = TICKETS.pop(ticket, None)
    if not t or time.time() - t["at"] > 600:
        return JSONResponse({"error": "invalid_ticket"}, status_code=400)
    token = "at-" + secrets.token_hex(24)
    TOKENS[token] = t["user"]
    return {
        "access_token": token,
        "expires": 7200,
        "token_type": "bearer",
    }


@app.get("/isc_sso/oauth2.0/profile")
async def profile(access_token: str = ""):
    login = TOKENS.get(access_token)
    user = USERS.get(login) if login else None
    if not user or user.get("IS_DELETED") == "1":
        return JSONResponse({"error": "invalid_token"}, status_code=401)
    return {
        "iscAdCode": user["LOGIN_NAME"],
        "name": user.get("REAL_NAME", ""),
        "iscUserId": user["USER_ID"],
        "baseOrgId": user.get("BIZORG_ID", ""),
        "provinceId": "500000",
    }


@app.get("/isc_sso/logout", response_class=HTMLResponse)
async def logout(redirect_uri: str = "", iscUserId: str = ""):
    TOKENS.clear()  # 模拟统一登出：清掉服务端会话
    if redirect_uri:
        return RedirectResponse(redirect_uri)
    return """<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>已退出</title><style>
body{font:14px/1.6 system-ui,sans-serif;display:flex;justify-content:center;
align-items:center;min-height:100vh;margin:0;background:#f5f6f8}
.card{background:#fff;border:1px solid #e5e5e5;border-radius:10px;
padding:32px 36px;text-align:center}
a{color:#2563eb}</style></head><body><div class="card">
<h1>已退出登录</h1>
<p><a href="javascript:history.back()">返回</a></p>
</div></body></html>"""


async def _push_sync():
    """启动后把组织+用户按手册报文推给平台。等 platform 就绪。"""
    if not PLATFORM_TOKEN:
        return
    headers = {
        "Authorization": f"token {PLATFORM_TOKEN}",
        "Content-Type": "application/json",
    }
    ud = time.strftime("%Y-%m-%d %H:%M:%S")
    payloads = [
        {"op": "syncBizOrganization",
         "records": [{**o, "UPDATE_DATE": ud, "IS_DELETED": "0"}
                     for o in ORGS]},
        {"op": "syncUser",
         "records": [{k: v for k, v in u.items() if k != "password"}
                     | {"UPDATE_DATE": ud, "IS_DELETED": "0"}
                     for u in USERS.values()]},
    ]
    async with httpx.AsyncClient(timeout=10) as cli:
        for _ in range(60):
            try:
                ok = True
                for p in payloads:
                    r = await cli.post(
                        f"{PLATFORM_URL}/api/idp/sync",
                        headers=headers, json=p,
                    )
                    ok = ok and r.status_code == 200
                if ok:
                    print("[mock-isc] sync pushed", flush=True)
                    return
            except Exception:
                pass
            await asyncio.sleep(3)


@app.on_event("startup")
async def _startup():
    asyncio.create_task(_push_sync())


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


async def _push(op: str, records: list):
    """模拟 ISC 推送：管理台每处变更立刻按原报文推给平台。"""
    if not PLATFORM_TOKEN:
        return
    try:
        async with httpx.AsyncClient(timeout=8) as cli:
            await cli.post(
                f"{PLATFORM_URL}/api/idp/sync",
                headers={
                    "Authorization": f"token {PLATFORM_TOKEN}",
                    "Content-Type": "application/json",
                },
                json={"op": op, "records": records},
            )
    except Exception:
        pass


ADMIN_CSS = """<style>
body{font:14px/1.6 system-ui,sans-serif;max-width:900px;margin:24px auto;padding:0 16px}
h1{font-size:20px}h2{font-size:16px;margin-bottom:6px}
table{border-collapse:collapse;width:100%;margin:8px 0 16px}
td,th{border:1px solid #ddd;padding:6px 10px;text-align:left}
input,select{font:inherit;padding:4px 8px;margin-right:6px}
button{font:inherit;padding:4px 12px;cursor:pointer}
.del{color:#c0392b;border:1px solid #c0392b;background:#fff;border-radius:4px}
.mock-note{margin:8px 0 16px;padding:8px 12px;font-size:13px;color:#8a6d00;
background:#fff8e1;border:1px solid #f0d896;border-radius:8px}
.tag{display:inline-block;background:#fff7e6;color:#ad6800;border:1px solid
#ffd591;border-radius:4px;font-size:12px;padding:0 6px;margin-left:6px}
fieldset{border:1px solid #e0e0e0;border-radius:8px;margin-bottom:18px;padding:12px 16px}
legend{font-size:13px;color:#666;padding:0 6px}
form{display:inline}
</style>"""


def _org_options(sel=""):
    return "".join(
        f'<option value="{o["BIZORG_ID"]}"'
        f'{" selected" if o["BIZORG_ID"] == sel else ""}>'
        f'{o["BIZORG_NAME"]}</option>'
        for o in ORGS
    )


@app.get("/admin", response_class=HTMLResponse)
async def admin_page(q: str = "", edit: str = "", org_edit: str = ""):
    """模拟管理台：用户/组织增删改查、搜索。改动立刻推给平台
    （sync* 报文）。edit/org_edit 参数把既有行回填进顶部表单。"""
    editing = USERS.get(edit) or {}
    org_editing = next(
        (o for o in ORGS if o["BIZORG_ID"] == org_edit), {}) \
        if org_edit else {}
    ql = q.strip().lower()
    users = [u for u in USERS.values() if not ql or ql in
             f"{u['LOGIN_NAME']}{u.get('REAL_NAME','')}"
             f"{u.get('POSITION_NAME','')}".lower()]

    def _org_name(oid):
        return next((o["BIZORG_NAME"] for o in ORGS
                     if o["BIZORG_ID"] == oid), oid)

    org_rows = "".join(
        f"<tr><td>{o['BIZORG_ID']}</td><td>{o['BIZORG_NAME']}</td>"
        f"<td>{o.get('PARENT_BIZORG_ID','') or '—'}</td>"
        f"<td>{o.get('BIZORG_TYPE','')}</td>"
        f'<td><a href="/admin?org_edit={o["BIZORG_ID"]}">编辑</a> '
        f'<form method="post" action="/admin/org/delete">'
        f'<input type="hidden" name="bizorg_id" value="{o["BIZORG_ID"]}">'
        f'<button class="del">删除</button></form></td></tr>'
        for o in ORGS
    )
    user_rows = "".join(
        f"<tr><td>{u['LOGIN_NAME']}</td><td>{u.get('REAL_NAME','')}</td>"
        f"<td class='muted'>{u['USER_ID']}</td>"
        f"<td>{_org_name(u.get('BIZORG_ID',''))}</td>"
        f"<td>{u.get('POSITION_NAME','')}</td>"
        f'<td><a href="/admin?edit={u["LOGIN_NAME"]}&q={q}">编辑</a> '
        f'<form method="post" action="/admin/user/delete">'
        f'<input type="hidden" name="user_id" value="{u["USER_ID"]}">'
        f'<button class="del">删除</button></form></td></tr>'
        for u in users
    )
    legend = "编辑用户" if editing else "新增用户"
    org_legend = "编辑组织" if org_editing else "新增组织"
    return f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>统一权限平台管理台（模拟）</title>{ADMIN_CSS}</head><body>
<h1>统一权限平台管理台<span class="tag">模拟</span></h1>
<p class="mock-note">联调模拟环境：本页仅用于开发联调与演示建号，正式部署由
真实 ISC 统一权限平台接管名录，此入口届时下线。</p>

<fieldset><legend>{legend}</legend>
<form method="post" action="/admin/user/save">
<input name="login_name" placeholder="登录名" required
 value="{editing.get('LOGIN_NAME','')}"{' readonly' if editing else ''}>
<input name="real_name" placeholder="姓名" required
 value="{editing.get('REAL_NAME','')}">
<input name="position_name" placeholder="岗位"
 value="{editing.get('POSITION_NAME','')}">
<select name="bizorg_id"><option value="">所属组织</option>
{_org_options(editing.get('BIZORG_ID',''))}</select>
<input name="password" type="text" placeholder="口令" value="123456">
<button>保存</button>{'<a href="/admin">取消编辑</a>' if editing else ''}</form>
</fieldset>

<h2>用户（{len(users)}）</h2>
<form method="get" action="/admin" style="margin:4px 0">
<input name="q" placeholder="按登录名/姓名/岗位搜索" value="{q}">
<button>搜索</button>{'<a href="/admin">清除</a>' if q else ''}</form>
<table><tr><th>登录名</th><th>姓名</th><th>USER_ID</th>
<th>所属组织</th><th>岗位</th><th></th></tr>{user_rows}</table>

<fieldset><legend>{org_legend}</legend>
<form method="post" action="/admin/org/save">
{'<input type="hidden" name="bizorg_id" value="' + org_editing.get('BIZORG_ID','') + '">' if org_editing else ''}
<input name="bizorg_name" placeholder="组织名" required
 value="{org_editing.get('BIZORG_NAME','')}">
<select name="parent_bizorg_id"><option value="">上级（空=根）</option>
{_org_options(org_editing.get('PARENT_BIZORG_ID',''))}</select>
<input name="bizorg_type" placeholder="类型（公司/部门/班组）"
 value="{org_editing.get('BIZORG_TYPE','部门')}">
<button>保存</button>{'<a href="/admin">取消编辑</a>' if org_editing else ''}</form>
</fieldset>

<h2>组织</h2><table><tr><th>BIZORG_ID</th><th>名称</th><th>上级</th>
<th>类型</th><th></th></tr>{org_rows}</table>
</body></html>"""


@app.post("/admin/user/save", response_class=HTMLResponse)
async def admin_user_save(
    login_name: str = Form(""),
    real_name: str = Form(""),
    position_name: str = Form(""),
    bizorg_id: str = Form(""),
    password: str = Form(""),
):
    user = USERS.get(login_name) or {
        "USER_ID": "u-" + secrets.token_hex(4),
        "LOGIN_NAME": login_name,
    }
    user.update({
        "REAL_NAME": real_name,
        "USER_STATUS": "1",
        "BIZORG_ID": bizorg_id,
        "POSITION_NAME": position_name,
        "password": password or "123456",
    })
    USERS[login_name] = user
    await _push("syncUser", [
        {k: v for k, v in user.items() if k != "password"}
        | {"UPDATE_DATE": _now(), "IS_DELETED": "0"}
    ])
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/user/delete", response_class=HTMLResponse)
async def admin_user_delete(user_id: str = Form("")):
    for name, u in list(USERS.items()):
        if u["USER_ID"] == user_id:
            del USERS[name]
            await _push("syncUser", [{
                "USER_ID": user_id, "LOGIN_NAME": name,
                "UPDATE_DATE": _now(), "IS_DELETED": "1",
            }])
            break
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/org/save", response_class=HTMLResponse)
async def admin_org_save(
    bizorg_name: str = Form(""),
    parent_bizorg_id: str = Form(""),
    bizorg_type: str = Form(""),
    bizorg_id: str = Form(""),
):
    # 带 bizorg_id 是编辑既有组织（改名/换上级/换类型）；否则新增
    org = next((o for o in ORGS if o["BIZORG_ID"] == bizorg_id), None)
    if org is None:
        org = {
            "BIZORG_ID": "o-" + secrets.token_hex(4),
            "PARENT_BIZORG_ID": parent_bizorg_id,
            "BIZORG_TYPE": bizorg_type or "部门",
        }
        ORGS.append(org)
    org["BIZORG_NAME"] = bizorg_name
    org["PARENT_BIZORG_ID"] = parent_bizorg_id
    org["BIZORG_TYPE"] = bizorg_type or org.get("BIZORG_TYPE") or "部门"
    await _push("syncBizOrganization", [
        {**org, "UPDATE_DATE": _now(), "IS_DELETED": "0"}
    ])
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/org/delete", response_class=HTMLResponse)
async def admin_org_delete(bizorg_id: str = Form("")):
    for o in list(ORGS):
        if o["BIZORG_ID"] == bizorg_id:
            ORGS.remove(o)
            await _push("syncBizOrganization", [{
                "BIZORG_ID": bizorg_id,
                "UPDATE_DATE": _now(), "IS_DELETED": "1",
            }])
            break
    return RedirectResponse("/admin", status_code=303)


@app.get("/healthz")
async def healthz():
    return {"ok": True, "users": len(USERS), "orgs": len(ORGS)}
