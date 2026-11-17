"""A4 端到端测试：管理员管理账号。

管理页是 NativeAuthenticator 的 /hub/authorize（加了"新建用户"表单的定制
模板），建号走 POST /hub/create-user，启停用走 GET /hub/authorize/<用户>
（停用同时停实例、吊销该用户全部会话令牌），改密走自带的
/hub/change-password/<用户>。
断言的都是浏览器侧可见行为。
"""
import time
import uuid

import pytest  # noqa: F401
import requests
from test_a1_stack import (
    ADMIN,
    ADMIN_PW,
    ORIGIN,
    docker,
    login,
    open_dsh,
    stack,  # noqa: F401 — 复用同一个会话级栈 fixture
    wait_spawned,
)

USER_C = f"user{uuid.uuid4().hex[:6]}"
USER_C_PW = "e2e-user-pw-3"
USER_C_PW2 = "e2e-user-pw-4"


def xsrf_of(session):
    return next(
        (c.value for c in session.cookies if c.name == "_xsrf" and c.path == "/hub/"),
        next((c.value for c in session.cookies if c.name == "_xsrf"), ""),
    )


def create_via_admin_page(admin_session, username, password):
    """管理员在 /hub/authorize 的表单上建号（POST /hub/create-user）。"""
    xsrf = xsrf_of(admin_session)
    return admin_session.post(
        f"{ORIGIN}/hub/create-user",
        data={
            "_xsrf": xsrf,
            "username": username,
            "password": password,
            "password_confirm": password,
        },
        timeout=15,
    )


def toggle(admin_session, username):
    return admin_session.get(f"{ORIGIN}/hub/authorize/{username}", timeout=30)


def wait_container_gone(username, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        out = docker("ps", "-a", "--filter", f"name=dsh-web-{username}",
                     "--format", "{{.Names}}")
        if f"dsh-web-{username}" not in out.split():
            return
        time.sleep(1)
    raise AssertionError(f"dsh-web-{username} 容器还在")


def test_no_self_service_signup():
    r = requests.get(f"{ORIGIN}/hub/signup", timeout=10)
    assert r.status_code == 404
    # POST 先过 xsrf 校验（403），过了也是 404——反正注册不开放
    r = requests.post(f"{ORIGIN}/hub/signup", timeout=10)
    assert r.status_code in (403, 404)


def test_uncreated_user_cannot_login():
    _, r = login(f"ghost{uuid.uuid4().hex[:4]}", "whatever", expect_ok=False)
    assert "/hub/login" in r.url or "Invalid" in r.text


def test_admin_page_lists_users_and_denies_normal_user():
    sa, _ = login(ADMIN, ADMIN_PW)
    r = sa.get(f"{ORIGIN}/hub/authorize", timeout=15)
    assert r.status_code == 200
    assert ADMIN in r.text
    # 普通用户直接访问管理页被拒（权限在后端判断，不是靠藏入口）；
    # 先用管理员建一个确实存在普通用户
    create_via_admin_page(sa, USER_C, USER_C_PW)
    su, _ = login(USER_C, USER_C_PW)
    r = su.get(f"{ORIGIN}/hub/authorize", timeout=15)
    assert r.status_code == 403
    # 直接调建号接口同样被拒
    r = su.post(f"{ORIGIN}/hub/create-user",
                data={"_xsrf": xsrf_of(su), "username": "x1",
                      "password": "x", "password_confirm": "x"},
                timeout=15)
    assert r.status_code == 403


def test_admin_created_user_can_login():
    # USER_C 由上一条测试建出（同一会话内顺序执行）
    s, r = login(USER_C, USER_C_PW)
    assert f"/user/{USER_C}/" in r.url or r.url.startswith(f"{ORIGIN}/hub/")


def test_disable_stops_instance_revokes_session_blocks_login():
    # 先把 USER_C 的实例跑起来、写个标记文件
    su, _ = login(USER_C, USER_C_PW)
    wait_spawned(su, USER_C)
    open_dsh(su, USER_C)
    docker("exec", f"dsh-web-{USER_C}", "touch", "/home/dsh/e2e-a4-marker")

    sa, _ = login(ADMIN, ADMIN_PW)
    r = toggle(sa, USER_C)
    assert r.status_code == 200

    # 实例立刻停止（remove=True → 容器消失）
    wait_container_gone(USER_C)
    # 已登录的浏览器立刻失效：hub 会话令牌被删，跳到登录页
    r = su.get(f"{ORIGIN}/hub/home", timeout=15, allow_redirects=True)
    assert "/hub/login" in r.url
    # 不能再登录（is_authorized=False）
    _, r = login(USER_C, USER_C_PW, expect_ok=False)
    assert "/hub/login" in r.url or "Invalid" in r.text


def test_enable_restores_login_and_data():
    sa, _ = login(ADMIN, ADMIN_PW)
    r = toggle(sa, USER_C)          # 翻转回 authorized
    assert r.status_code == 200
    su, _ = login(USER_C, USER_C_PW)
    wait_spawned(su, USER_C)
    open_dsh(su, USER_C)
    out = docker("exec", f"dsh-web-{USER_C}", "ls", "/home/dsh/e2e-a4-marker")
    assert "e2e-a4-marker" in out


def test_admin_resets_password():
    sa, _ = login(ADMIN, ADMIN_PW)
    # 先取改密页拿 xsrf cookie，再 POST
    sa.get(f"{ORIGIN}/hub/change-password/{USER_C}", timeout=15)
    r = sa.post(
        f"{ORIGIN}/hub/change-password/{USER_C}",
        data={
            "_xsrf": xsrf_of(sa),
            "new_password": USER_C_PW2,
            "new_password_confirmation": USER_C_PW2,
        },
        timeout=15,
    )
    assert r.status_code == 200
    _, r = login(USER_C, USER_C_PW, expect_ok=False)
    assert "/hub/login" in r.url or "Invalid" in r.text
    s, _ = login(USER_C, USER_C_PW2)


def test_admin_cannot_open_other_users_dsh():
    sa, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(sa, USER_C)   # 确保 USER_C 实例在跑（管理员可代为拉起）
    r = sa.get(f"{ORIGIN}/user/{USER_C}/", timeout=15, allow_redirects=True)
    assert r.status_code in (403, 404)


def test_admin_cannot_unauthorize_self():
    sa, _ = login(ADMIN, ADMIN_PW)
    r = toggle(sa, ADMIN)
    assert r.status_code == 200
    # 管理员仍是 authorized——还能登录
    sa2, _ = login(ADMIN, ADMIN_PW)
    r = sa2.get(f"{ORIGIN}/hub/authorize", timeout=15)
    assert r.status_code == 200
