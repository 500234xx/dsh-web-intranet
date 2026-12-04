"""P1 平台后端认出当前用户。

逐项验收：
- 平台后端+库随 compose 启动，迁移落地、写读可走通（seen_users 表）
- 浏览器路径：OAuth 登录后 whoami 返回 {username, source: browser}
- 实例路径：JUPYTERHUB_API_TOKEN 调用返回 {username, source: instance}
- 伪造：自报用户名/伪造会话 cookie 被拒或忽略；实例令牌变不成 browser
- 未登录访问平台接口 401
- 两个用户各自看到自己的名字
"""

import json
import uuid

import pytest
import requests

from test_a1_stack import (
    ADMIN, ADMIN_PW, ORIGIN, docker, login, open_dsh, stack, wait_spawned,
)

PLATFORM_WHOAMI = f"{ORIGIN}/services/platform/api/whoami"
PLATFORM_LOGIN = f"{ORIGIN}/services/platform/oauth_login"
INSTANCE_PLUGIN_WHOAMI = "api/dsh-web-sample/whoami-instance"
USER = f"p1{uuid.uuid4().hex[:5]}"
USER_PW = "p1-pass"


def _create_user(admin_session):
    """经管理员页面建号（复用 A4 的真实表单提交）。"""
    from test_a4_admin import create_via_admin_page

    r = create_via_admin_page(admin_session, USER, USER_PW)
    assert r.status_code == 200


@pytest.fixture(scope="module")
def p1user(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    _create_user(sa)
    return USER


def _browser_login(session):
    """走一遍 OAuth：未带平台会话 → oauth_login → 回跳带 cookie。"""
    r = session.get(PLATFORM_WHOAMI, timeout=15)
    assert r.status_code == 401, f"未走 OAuth 不该认出用户: {r.status_code}"
    r = session.get(PLATFORM_LOGIN, timeout=30, allow_redirects=True)
    if r.status_code == 503 and "/user/" in r.url:
        # 回跳终点落在用户实例而容器还在拉：等 spawn 就绪再重走一遍登录
        from test_a1_stack import wait_spawned

        wait_spawned(session, r.url.split("/user/", 1)[1].split("/", 1)[0])
        r = session.get(PLATFORM_LOGIN, timeout=30, allow_redirects=True)
    assert r.status_code == 200, f"OAuth 回跳失败: {r.status_code} {r.url}"
    return session.get(PLATFORM_WHOAMI, timeout=15)


def test_unauthenticated_rejected(stack):
    """未登录直接访问平台接口被拒。"""
    r = requests.get(PLATFORM_WHOAMI, timeout=15)
    assert r.status_code == 401


def test_browser_flow_returns_username(p1user):
    """人在页面：OAuth 证明身份，whoami 返回浏览器来源。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    r = _browser_login(sa)
    assert r.status_code == 200
    body = r.json()
    assert body["username"] == ADMIN, body
    assert body["source"] == "browser", body
    # display_name 字段恒在；值随名录（联调栈 mock-ISC 推了
    # 种子用户，会给出真名）
    assert isinstance(body.get("display_name"), str), body


def test_two_users_each_see_own_name(p1user):
    """两个用户同时使用，各自看到自己的用户名。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    su, _ = login(USER, USER_PW)
    for s, expect in ((sa, ADMIN), (su, USER)):
        r = _browser_login(s)
        body = r.json()
        assert body["username"] == expect, body
        assert body["source"] == "browser", body


def test_logout_clears_service_session(p1user):
    """hub 登出清平台会话 cookie：换人登录不再顶着上一人身份。

    回归共享浏览器身份残留（服务会话 24h 不随登出失效，
    2026-11-23 走查实测发现）。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    assert _browser_login(sa).status_code == 200
    r = sa.get(f"{ORIGIN}/hub/logout", timeout=30,
               allow_redirects=False)
    assert r.status_code == 302, r.status_code
    # 登出后平台不再认旧身份
    r = sa.get(PLATFORM_WHOAMI, timeout=15)
    assert r.status_code == 401, (r.status_code, r.text[:200])
    # 换人登录 + OAuth：新身份正常签发
    su, _ = login(USER, USER_PW)
    r = _browser_login(su)
    assert r.status_code == 200
    assert r.json()["username"] == USER, r.text[:200]


def test_instance_call_identifies_instance(stack):
    """实例内部调用：插件宿主侧用实例令牌，平台回查 hub 出用户名。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(sa, ADMIN)
    open_dsh(sa, ADMIN)   # 等路由就绪，否则打进去还是 424
    r = sa.get(
        f"{ORIGIN}/user/{ADMIN}/{INSTANCE_PLUGIN_WHOAMI}", timeout=30)
    assert r.status_code == 200
    body = r.json()
    assert body["username"] == ADMIN, body
    assert body["source"] == "instance", body


def test_instance_token_cannot_fake_username_or_browser(stack):
    """实例里拿不到任何能冒充别人/冒充"人在页面"的凭证。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(sa, ADMIN)
    # 从实例里直接打平台（实例→platform 已放行）：
    # 自报 x-user 头部被忽略，whoami 仍认令牌属主
    out = docker(
        "exec", f"dsh-web-{ADMIN}", "node", "-e",
        "fetch('http://platform:8000/api/whoami',{headers:{"
        "authorization:'token '+process.env.JUPYTERHUB_API_TOKEN,"
        "'x-user':'root'}}).then(r=>r.json().then(j=>"
        "console.log(r.status+' '+JSON.stringify(j))))",
    )
    status, body = out.strip().split(" ", 1)
    assert status == "200"
    assert json.loads(body)["username"] == ADMIN, body
    # 实例令牌只算 instance 来源；伪造平台会话 cookie 直接 401
    out = docker(
        "exec", f"dsh-web-{ADMIN}", "node", "-e",
        "fetch('http://platform:8000/api/whoami',{headers:{"
        "cookie:'dsh-platform-session=admin','x-user':'root'}})"
        ".then(r=>console.log(r.status))",
    )
    assert out.strip() == "401"
    # 实例里没有浏览器登录态：就算把 JUPYTERHUB_API_TOKEN 当凭证带上
    # 走 OAuth authorize，页面级 handler 不收令牌，照样被弹回登录页，
    # 拿不到 code，完不成"人在页面"的证明
    out = docker(
        "exec", f"dsh-web-{ADMIN}", "node", "-e",
        "fetch('http://hub:8081/hub/api/oauth2/authorize?client_id="
        "service-platform&redirect_uri=http://x/services/platform/"
        "oauth_callback&response_type=code',{redirect:'manual',headers:{"
        "authorization:'token '+process.env.JUPYTERHUB_API_TOKEN}})"
        ".then(r=>console.log(r.status+' '+(r.headers.get('location')||'')))",
    )
    status, loc = out.strip().split(" ", 1)
    assert status in ("302", "303") and "/hub/login" in loc and "code=" not in loc, out


def test_platform_db_records_seen_users(stack):
    """迁移已落地且身份识别有落库（seen_users 表可读写）。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    _browser_login(sa)
    out = docker(
        "exec", "dsh-web-platform-db-1",
        "psql", "-U", "platform", "-d", "platform", "-tAc",
        f"select source from seen_users where username='{ADMIN}'",
    )
    assert "browser" in out.split()


def test_plugin_page_fetches_platform_whoami(stack):
    """示例插件页面取 whoami 的代码随 client.js 下发。"""
    import re

    sa, _ = login(ADMIN, ADMIN_PW)
    from test_a8_plugins import _open_dsh

    html = _open_dsh(sa, ADMIN)
    m = re.search(r'"url":"([^"]*dsh-web-sample/client\.js[^"]*)"', html)
    assert m, "入口图里没有 client.js 资源地址"
    url = m.group(1)
    if not url.startswith("http"):
        url = f"{ORIGIN}/user/{ADMIN}/" + url.lstrip("/")
    r = sa.get(url, timeout=15)
    assert "/services/platform/api/whoami" in r.text, \
        "插件页面没有调平台 whoami"


def test_plugin_panel_renders_identity_browser(stack):
    """浏览器里点开示例插件面板：页面身份和实例身份真实渲染出来。

    先经 oauth_login 建好平台会话（浏览器完成 hub OAuth），再开面板，
    断言 [data-testid] 两处分别显示 {username: admin, source: browser}
    和实例回显的 admin/instance。"""
    from playwright.sync_api import sync_playwright

    from browser import DshPage

    sa, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(sa, ADMIN)
    with sync_playwright() as pw:
        d = DshPage(pw)
        try:
            d.login()
            # 先建平台会话：走一遍 oauth_login→authorize→callback
            d.page.goto(PLATFORM_LOGIN, wait_until="domcontentloaded")
            d.open_dsh(ADMIN)
            d.open_sample_panel()
            d.page.wait_for_selector(
                "[data-testid='browser-identity']", timeout=60_000
            )
            ident = d.page.inner_text("[data-testid='browser-identity']")
            assert ADMIN in ident and "browser" in ident, ident
            d.page.wait_for_selector(
                f"[data-testid='instance-identity']:has-text('{ADMIN}')",
                timeout=60_000,
            )
            inst = d.page.inner_text("[data-testid='instance-identity']")
            assert "instance" in inst, inst
        finally:
            d.close()


def test_identity_chip_and_logout_browser(stack):
    """身份片：侧栏一眼看到登录身份（头像+用户名），账户页有退出登录。

    登录身份不能藏在小图标后面——点身份片进账户页，
    退出登录是显式入口（hub 登出同时清平台会话）。"""
    from playwright.sync_api import sync_playwright

    from browser import DshPage

    sa, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(sa, ADMIN)
    with sync_playwright() as pw:
        d = DshPage(pw)
        try:
            d.login()
            d.page.goto(PLATFORM_LOGIN, wait_until="domcontentloaded")
            d.open_dsh(ADMIN)
            page = d.page
            # 身份片：whoami 落地后从「账户」占位翻成登录身份。
            # 片上显真名（联调栈 mock-ISC 有名录），title 恒带用户名
            chip = page.locator("button[aria-label='账户']")
            chip.first.wait_for(timeout=60_000)
            page.wait_for_function(
                "document.querySelector(\"button[aria-label='账户']\")"
                ".textContent.trim() !== '账户'")
            assert (chip.first.get_attribute("title") or "").endswith(
                ADMIN), "身份片 title 应带用户名"
            chip.first.click()
            page.wait_for_selector(
                "[role='dialog'] [data-testid='settings-account-section'], "
                "[role='dialog']:has-text('登录账号'), "
                "[role='dialog']:has-text('当前登录')",
                timeout=30_000,
            )
            # 账户页有自己一份 whoami，等它落到账号行（读取中→admin）
            page.wait_for_function(
                "document.querySelector('[role=dialog]')"
                ".textContent.includes('admin')", timeout=30_000)
            acct = page.locator(
                "[role='dialog']").inner_text()
            assert ADMIN in acct, acct[:200]
            assert page.locator(
                "[role='dialog'] [data-testid='logout-btn'], "
                "[role='dialog'] button:has-text('退出登录'), "
                "[role='dialog'] a[href='/hub/logout']"
            ).count() >= 1, "账户页没有退出登录入口"
        finally:
            d.close()
