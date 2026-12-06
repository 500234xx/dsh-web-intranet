"""A4 端到端测试：管理员管理账号。

管理页是 NativeAuthenticator 的 /hub/authorize（加了"新建用户"表单的定制
模板），建号走 POST /hub/create-user，启停用走 POST /hub/authorize/<用户>
（带 _xsrf；停用同时停实例、吊销该用户全部会话令牌），改密走自带的
/hub/change-password/<用户>。
断言的都是浏览器侧可见行为。
"""
import re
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
    """像浏览器一样提交建号表单：GET 页面解析 form 的 action 和
    隐藏 _xsrf，再 POST 回去——模板写错 action/字段名这里会抓到。"""
    page = admin_session.get(f"{ORIGIN}/hub/authorize", timeout=15)
    m = re.search(
        r'<form[^>]*action="([^"]*create-user[^"]*)"[^>]*>(.*?)</form>',
        page.text, re.S)
    assert m, "管理页缺建号表单"
    action, body = m.groups()
    xsrf = re.search(r'name="_xsrf"[^>]*value="([^"]+)"', body)
    assert xsrf, "建号表单缺 _xsrf 隐藏字段"
    url = action if action.startswith("http") else f"{ORIGIN}{action}"
    return admin_session.post(
        url,
        data={
            "_xsrf": xsrf.group(1),
            "username": username,
            "password": password,
            "password_confirm": password,
        },
        timeout=15,
    )


def toggle(admin_session, username):
    """像浏览器一样提交该用户行的启停用表单：解析行内 form 的
    action 和隐藏 _xsrf 再 POST——模板拼错 action 这里会抓到。"""
    page = admin_session.get(f"{ORIGIN}/hub/authorize", timeout=15)
    m = re.search(
        r'<form[^>]*action="([^"]*authorize/' + re.escape(username)
        + r'[^"]*)"[^>]*>(.*?)</form>',
        page.text, re.S)
    assert m, f"管理页缺 {username} 的启停用表单"
    action, body = m.groups()
    xsrf = re.search(r'name="_xsrf"[^>]*value="([^"]+)"', body)
    assert xsrf, "启停用表单缺 _xsrf 隐藏字段"
    url = action if action.startswith("http") else f"{ORIGIN}{action}"
    return admin_session.post(url, data={"_xsrf": xsrf.group(1)}, timeout=30)


@pytest.fixture(scope="module")
def managed(stack):  # noqa: F811
    """经管理员页面建一个普通用户；需要它的测试不依赖执行顺序。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    create_via_admin_page(sa, USER_C, USER_C_PW)
    return USER_C


def _row(page_html, username):
    """取用户行文本（含启用状态和操作按钮）。"""
    m = re.search(r"<tr[^>]*id=%s[^>]*>.*?</tr>" % re.escape(username),
                  page_html, re.S)
    return m.group(0) if m else ""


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
    # 建号表单在页面上真实存在（字段名与 action 错了这里会抓出来）
    assert 'name="username"' in r.text and 'name="password"' in r.text \
        and "create-user" in r.text, "管理页缺新建用户表单"
    # 普通用户直接访问管理页被拒（权限在后端判断，不是靠藏入口）；
    # 先用管理员建一个确实存在普通用户
    create_via_admin_page(sa, USER_C, USER_C_PW)
    # 列表行显示新用户且启用状态为 Yes，翻转按钮是 POST 表单
    r = sa.get(f"{ORIGIN}/hub/authorize", timeout=15)
    row = _row(r.text, USER_C)
    assert row and ">Yes<" in row, f"新用户行缺/状态不对: {row[:300]}"
    assert 'method="post"' in row and "_xsrf" in row, "启停用不是 POST 表单"
    su, _ = login(USER_C, USER_C_PW)
    r = su.get(f"{ORIGIN}/hub/authorize", timeout=15)
    assert r.status_code == 403
    # 直接调建号接口同样被拒
    r = su.post(f"{ORIGIN}/hub/create-user",
                data={"_xsrf": xsrf_of(su), "username": "x1",
                      "password": "x", "password_confirm": "x"},
                timeout=15)
    assert r.status_code == 403
    # 非管理员直接 POST 启停用同样被拒
    r = su.post(f"{ORIGIN}/hub/authorize/{USER_C}",
                data={"_xsrf": xsrf_of(su)}, timeout=15)
    assert r.status_code == 403


def test_admin_created_user_can_login(managed):
    s, r = login(USER_C, USER_C_PW)
    assert f"/user/{USER_C}/" in r.url or r.url.startswith(f"{ORIGIN}/hub/")


def test_toggle_user_never_logged_in():
    """已建号但从未登录（orm.User 还没创建）的用户也能停用/启用。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    fresh = f"fresh{uuid.uuid4().hex[:5]}"
    r = create_via_admin_page(sa, fresh, USER_C_PW)
    assert r.status_code == 200
    r = toggle(sa, fresh)     # 停用：不能因 orm.User 不存在而 404
    assert r.status_code == 200
    row = _row(sa.get(f"{ORIGIN}/hub/authorize", timeout=15).text, fresh)
    assert ">No<" in row, f"未登录用户停用后行状态没翻: {row[:300]}"
    r = toggle(sa, fresh)     # 再启用
    assert r.status_code == 200
    row = _row(sa.get(f"{ORIGIN}/hub/authorize", timeout=15).text, fresh)
    assert ">Yes<" in row, f"未登录用户启用后行状态没翻: {row[:300]}"


def test_toggle_orm_only_user_404s():
    """只有 orm.User 没有 UserInfo 的账号（API/Add Users 建的）：授权
    状态记在 UserInfo，翻转应对其 404，不能退化成 500。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    api_user = f"ormonly{uuid.uuid4().hex[:5]}"
    xsrf = xsrf_of(sa)
    r = sa.post(
        f"{ORIGIN}/hub/api/users/{api_user}",
        headers={"X-Xsrftoken": xsrf},
        json={},
        timeout=15,
    )
    assert r.status_code in (200, 201), f"API 建号失败: {r.status_code}"
    r = sa.post(
        f"{ORIGIN}/hub/authorize/{api_user}",
        data={"_xsrf": xsrf_of(sa)},
        timeout=15,
    )
    assert r.status_code == 404, f"orm.User-only 账号启停用应为 404: {r.status_code}"


def test_disable_stops_instance_revokes_session_blocks_login(managed):
    # 先把 USER_C 的实例跑起来、写个标记文件
    su, _ = login(USER_C, USER_C_PW)
    wait_spawned(su, USER_C)
    open_dsh(su, USER_C)
    docker("exec", f"dsh-web-{USER_C}", "touch", "/home/dsh/e2e-a4-marker")

    sa, _ = login(ADMIN, ADMIN_PW)
    # GET 不再翻转状态（破坏性动作只走 POST）
    r = sa.get(f"{ORIGIN}/hub/authorize/{USER_C}", timeout=15)
    assert r.status_code in (403, 404, 405)
    # 缺 _xsrf 的 POST 被拒
    r = sa.post(f"{ORIGIN}/hub/authorize/{USER_C}", timeout=15)
    assert r.status_code == 403
    # 不存在的用户返回 404 而不是 500
    r = sa.post(f"{ORIGIN}/hub/authorize/ghost-{uuid.uuid4().hex[:4]}",
                data={"_xsrf": xsrf_of(sa)}, timeout=15)
    assert r.status_code == 404
    # 管理员自己不可被停用
    r = sa.post(f"{ORIGIN}/hub/authorize/{ADMIN}",
                data={"_xsrf": xsrf_of(sa)}, timeout=15)
    assert r.status_code == 403 and "不可停用" in r.content.decode("utf-8")

    r = toggle(sa, USER_C)
    assert r.status_code == 200
    # 管理页上该行状态翻成 No
    row = _row(sa.get(f"{ORIGIN}/hub/authorize", timeout=15).text, USER_C)
    assert ">No<" in row, f"停用后行状态没翻: {row[:300]}"

    # 实例立刻停止（remove=True → 容器消失）
    wait_container_gone(USER_C)
    # 已登录的浏览器立刻失效：hub 会话令牌被删，跳到登录页
    r = su.get(f"{ORIGIN}/hub/home", timeout=15, allow_redirects=True)
    assert "/hub/login" in r.url
    # 不能再登录（is_authorized=False）
    _, r = login(USER_C, USER_C_PW, expect_ok=False)
    assert "/hub/login" in r.url or "Invalid" in r.text


def test_enable_restores_login_and_data(managed):
    sa, _ = login(ADMIN, ADMIN_PW)
    r = toggle(sa, USER_C)          # 翻转回 authorized
    assert r.status_code == 200
    row = _row(sa.get(f"{ORIGIN}/hub/authorize", timeout=15).text, USER_C)
    assert ">Yes<" in row, f"重新启用后行状态没翻: {row[:300]}"
    su, _ = login(USER_C, USER_C_PW)
    wait_spawned(su, USER_C)
    open_dsh(su, USER_C)
    out = docker("exec", f"dsh-web-{USER_C}", "ls", "/home/dsh/e2e-a4-marker")
    assert "e2e-a4-marker" in out


def test_admin_resets_password(managed):
    # 用独立用户，不碰其他测试共享的 managed 账号（改完旧密码失效）
    sa, _ = login(ADMIN, ADMIN_PW)
    user_d = f"userd{uuid.uuid4().hex[:5]}"
    create_via_admin_page(sa, user_d, USER_C_PW)
    # 先取改密页拿 xsrf cookie，再 POST
    sa.get(f"{ORIGIN}/hub/change-password/{user_d}", timeout=15)
    r = sa.post(
        f"{ORIGIN}/hub/change-password/{user_d}",
        data={
            "_xsrf": xsrf_of(sa),
            "new_password": USER_C_PW2,
            "new_password_confirmation": USER_C_PW2,
        },
        timeout=15,
    )
    assert r.status_code == 200
    _, r = login(user_d, USER_C_PW, expect_ok=False)
    assert "/hub/login" in r.url or "Invalid" in r.text
    s, _ = login(user_d, USER_C_PW2)


def test_cross_user_isolation_and_admin_readonly_inspect(managed):
    """跨账号隔离与 ADR 0009 管理员只读巡检护栏：
    - 普通非管理员跨人访问他人实例或调启停接口一律 403/404；
    - platform-admin 可经 front-proxy 服务端只读护栏进入他人实例查看原生轨迹，
      写删/内网凭据/终端/Univer 保存一律 403 inspect_readonly 并记录 admin_inspect_instance 审计。
    """
    su, _ = login(USER_C, USER_C_PW)
    wait_spawned(su, USER_C)   # 用本人会话把实例跑起来
    open_dsh(su, USER_C)

    sa, _ = login(ADMIN, ADMIN_PW)
    user_e = f"usere{uuid.uuid4().hex[:5]}"
    assert create_via_admin_page(sa, user_e, USER_C_PW).status_code == 200
    se, _ = login(user_e, USER_C_PW)
    # 普通非管理员绝不可跨人访问他人实例，也不能代管他人实例生命周期
    r = se.get(f"{ORIGIN}/user/{USER_C}/", timeout=15, allow_redirects=True)
    assert r.status_code in (403, 404), f"普通用户跨人访问应被拒: {r.status_code} {r.url}"
    r = se.post(
        f"{ORIGIN}/hub/api/users/{USER_C}/servers/",
        headers={"X-XSRFToken": xsrf_of(se)},
        timeout=15,
    )
    assert r.status_code in (403, 404), f"普通用户跨人启停应被拒: {r.status_code}"

    # ADR 0009：platform-admin 经服务端只读护栏进入他人实例，inspect_mode=True
    r = sa.get(f"{ORIGIN}/user/{USER_C}/", timeout=15, allow_redirects=True)
    assert r.status_code == 200, f"管理员只读巡检进入失败: {r.status_code} {r.url}"
    st = sa.get(f"{ORIGIN}/user/{USER_C}/api/dsh-web-inspect/status", timeout=15)
    assert st.status_code == 200, st.text
    st_body = st.json()
    assert st_body.get("inspect_mode") is True, st_body
    assert st_body.get("owner") == USER_C and st_body.get("inspector") == ADMIN, st_body

    # 服务端只读护栏硬拦截：工作区写删、内网凭据、终端、Univer 保存全部 403 inspect_readonly
    for method, path, expected_reason in (
        ("POST", "api/dsh-web-library/mkdir", "workspace_write_disabled_in_inspect_mode"),
        ("GET", "api/dsh-sgcc-sso/status", "sso_credentials_disabled_in_inspect_mode"),
        ("GET", "api/terminal", "terminal_disabled_in_inspect_mode"),
        ("POST", "univer-api/office-save", "univer_write_disabled_in_inspect_mode"),
    ):
        rr = sa.request(
            method,
            f"{ORIGIN}/user/{USER_C}/{path}",
            json={} if method == "POST" else None,
            timeout=15,
        )
        assert rr.status_code == 403, (
            f"{method} /{path} 应被只读巡检护栏 403 拦截: {rr.status_code} {rr.text[:200]}"
        )
        err_body = rr.json()
        assert err_body.get("code") == "inspect_readonly", err_body
        assert err_body.get("reason") == expected_reason, err_body

    # 巡检进入异步上报 admin_inspect_instance 审计流水
    r_pf = sa.get(f"{ORIGIN}/services/platform/oauth_login", timeout=30, allow_redirects=True)
    assert r_pf.status_code != 401, f"平台会话没拿到: {r_pf.status_code} {r_pf.url}"
    deadline = time.time() + 10
    found_audit = False
    while time.time() < deadline:
        ev = sa.get(
            f"{ORIGIN}/services/platform/api/admin/audit?action=admin_inspect_instance&limit=20",
            timeout=15,
        ).json().get("events", [])
        if any(
            e.get("actor") == ADMIN
            and e.get("target") == USER_C
            and (e.get("detail") or {}).get("read_only") is True
            for e in ev
        ):
            found_audit = True
            break
        time.sleep(0.5)
    assert found_audit, f"未记录 {ADMIN} 只读巡检 {USER_C} 的 admin_inspect_instance 审计"


def test_admin_cannot_unauthorize_self():
    sa, _ = login(ADMIN, ADMIN_PW)
    r = toggle(sa, ADMIN)
    assert r.status_code == 403
    # 管理员仍是 authorized——还能登录
    sa2, _ = login(ADMIN, ADMIN_PW)
    r = sa2.get(f"{ORIGIN}/hub/authorize", timeout=15)
    assert r.status_code == 200
