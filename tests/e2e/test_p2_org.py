"""P2 部门名单和角色。

逐项验收：
- 管理员建/改名/停用部门，给用户分部门，登记部门三角色、
  主要负责人、督办专责
- 普通用户调管理接口被拒；实例来源即使持管理员令牌也做不了管理动作
- 停用用户保留在历史数据里，但不能再被登记为新角色
- 其他模块可查：用户部门、部门三角色、主要负责人、督办专责
  （含实例来源的查询调用）
"""

import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, docker, login, stack
from test_p1_platform import _browser_login
from test_a4_admin import create_via_admin_page, toggle

P = f"{ORIGIN}/services/supervision"
U1 = f"p2a{uuid.uuid4().hex[:5]}"
U2 = f"p2b{uuid.uuid4().hex[:5]}"
PW = "p2-pass"
DEPT = f"综合部{uuid.uuid4().hex[:4]}"
DEPT2 = f"综合办公室{uuid.uuid4().hex[:4]}"


def _admin(stack):  # noqa: F811
    """平台会话就绪的管理员浏览器 + 建好两个普通用户。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (U1, U2):
        assert create_via_admin_page(sa, u, PW).status_code == 200
    _browser_login(sa)
    return sa


@pytest.fixture(scope="module")
def admin(stack):  # noqa: F811
    return _admin(stack)


def _dept_id(session, name):
    org = session.get(f"{P}/api/org", timeout=15).json()
    for d in org["departments"]:
        if d["name"] == name:
            return d["id"]
    raise AssertionError(f"部门不存在: {name}")


def test_admin_endpoints_reject_normal_and_instance(admin):
    """普通用户打不开管理面；实例来源（哪怕是管理员令牌）也不行。"""
    su, _ = login(U1, PW)
    _browser_login(su)
    for method, path, kw in [
        ("post", "/api/admin/departments", {"json": {"name": "x"}}),
        ("put", f"/api/admin/users/{U1}/department", {"json": {"dept_id": 1}}),
        ("put", "/api/admin/org/principal", {"json": {"username": U1}}),
    ]:
        r = getattr(su, method)(P + path, timeout=15, **kw)
        assert r.status_code == 403, f"{method} {path} -> {r.status_code}"
    # 管理页面面在 platform（/admin 跳 /ops，普通用户 403）
    r = su.get(f"{ORIGIN}/services/platform/admin", timeout=15)
    assert r.status_code == 403
    # 实例来源：拿到管理员的实例令牌，走 instance 通道 → 403
    sa, _ = login(ADMIN, ADMIN_PW)
    from test_a1_stack import wait_spawned
    wait_spawned(sa, ADMIN)
    out = docker(
        "exec", f"dsh-web-{ADMIN}", "node", "-e",
        "fetch('http://supervision:8000/api/admin/org/principal',{method:'PUT',"
        "headers:{authorization:'token '+process.env.JUPYTERHUB_API_TOKEN,"
        "'content-type':'application/json'},body:'{\"username\":\"x\"}'})"
        ".then(r=>console.log(r.status))",
    )
    assert out.strip() == "403"


def test_department_lifecycle(admin):
    """建、改名、停用部门；停用的部门不再收人。"""
    r = admin.post(f"{P}/api/admin/departments",
                   json={"name": DEPT}, timeout=15)
    assert r.status_code == 201
    did = r.json()["id"]
    r = admin.post(f"{P}/api/admin/departments",
                   json={"name": DEPT}, timeout=15)
    assert r.status_code == 409, "重名部门应该 409"
    r = admin.patch(f"{P}/api/admin/departments/{did}",
                    json={"name": DEPT2}, timeout=15)
    assert r.status_code == 200
    assert _dept_id(admin, DEPT2) == did
    # 停用后不能往里面分人
    r = admin.patch(f"{P}/api/admin/departments/{did}",
                    json={"enabled": False}, timeout=15)
    assert r.status_code == 200
    r = admin.put(f"{P}/api/admin/users/{U1}/department",
                  json={"dept_id": did}, timeout=15)
    assert r.status_code == 409, "停用部门不该再收人"
    # 恢复供后面的用例使用
    admin.patch(f"{P}/api/admin/departments/{did}",
                json={"enabled": True}, timeout=15)


def test_assign_user_department_and_roles(admin):
    """分部门、登记三角色；组织查询里能看到。"""
    did = _dept_id(admin, DEPT2)
    r = admin.put(f"{P}/api/admin/users/{U1}/department",
                  json={"dept_id": did}, timeout=15)
    assert r.status_code == 200
    for role, user in (("admin", U1), ("head", U2), ("leader", ADMIN)):
        r = admin.put(f"{P}/api/admin/departments/{did}/roles",
                      json={role: user}, timeout=15)
        assert r.status_code == 200, f"{role} -> {r.status_code} {r.text}"
    org = admin.get(f"{P}/api/org", timeout=15).json()
    dept = next(d for d in org["departments"] if d["id"] == did)
    assert U1 in dept["members"]
    assert dept["roles"] == {"admin": U1, "head": U2, "leader": ADMIN}
    # 单用户视角查询
    org = admin.get(f"{P}/api/users/{U1}/org", timeout=15).json()
    assert org["department"]["id"] == did
    assert {"role": "admin", "dept_id": did} in org["dept_roles"]


def test_principal_and_inspectors(admin):
    """主要负责人唯一、督办专责多人；其他模块可查。"""
    r = admin.put(f"{P}/api/admin/org/principal",
                  json={"username": ADMIN}, timeout=15)
    assert r.status_code == 200
    r = admin.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [U1, U2]}, timeout=15)
    assert r.status_code == 200
    org = admin.get(f"{P}/api/org", timeout=15).json()
    assert org["principal"] == ADMIN
    assert sorted(org["inspectors"]) == sorted([U1, U2])
    # 换人覆盖主要负责人
    admin.put(f"{P}/api/admin/org/principal",
              json={"username": U1}, timeout=15)
    org = admin.get(f"{P}/api/org", timeout=15).json()
    assert org["principal"] == U1


def test_disabled_user_kept_but_not_selectable(admin):
    """停用用户保留在数据里，但不能再被选为新角色；已拿的平台
    会话也立即失效（whoami 回查 hub 授权状态）。"""
    did = _dept_id(admin, DEPT2)
    # U2 先拿到平台会话（停用前），后面验证停用后它立即失效
    su, _ = login(U2, PW)
    assert _browser_login(su).status_code == 200
    # U2 已是 dept head；把 U2 在 hub 侧停用
    r = toggle(admin, U2)
    assert r.status_code == 200
    try:
        org = admin.get(f"{P}/api/org", timeout=15).json()
        dept = next(d for d in org["departments"] if d["id"] == did)
        assert dept["roles"].get("head") == U2, "历史角色记录应保留"
        # 但不能再选为新角色：分管领导换成 U2 被拒
        r = admin.put(f"{P}/api/admin/departments/{did}/roles",
                      json={"leader": U2}, timeout=15)
        assert r.status_code == 409
        # 也不能再分进部门
        r = admin.put(f"{P}/api/admin/users/{U2}/department",
                      json={"dept_id": did}, timeout=15)
        assert r.status_code == 409
        # 不存在的用户同样被拒
        r = admin.put(f"{P}/api/admin/users/ghost-x/department",
                      json={"dept_id": did}, timeout=15)
        assert r.status_code == 404
        # 停用前的平台会话整体失效：whoami 和所有 browser 端点都 401
        # （授权回查在 _identify 的 browser 分支，不只在 whoami）
        r = su.get(f"{P}/api/whoami", timeout=15)
        assert r.status_code == 401, f"停用用户的平台会话仍有效: {r.status_code}"
        r = su.get(f"{P}/api/org", timeout=15)
        assert r.status_code == 401, f"停用用户仍可查 /api/org: {r.status_code}"
        r = su.get(f"{P}/api/users/{U1}/org", timeout=15)
        assert r.status_code == 401, f"停用用户仍可查 user org: {r.status_code}"
    finally:
        toggle(admin, U2)  # 恢复启用，不污染后续用例


def test_query_from_instance_source(admin):
    """实例内部（智能体/终端）也能查组织架构——带实例令牌即可。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    from test_a1_stack import wait_spawned
    wait_spawned(sa, ADMIN)
    out = docker(
        "exec", f"dsh-web-{ADMIN}", "node", "-e",
        "fetch('http://supervision:8000/api/org',{headers:{authorization:"
        "'token '+process.env.JUPYTERHUB_API_TOKEN}})"
        ".then(r=>r.json()).then(j=>console.log(JSON.stringify("
        "{depts:j.departments.length,principal:j.principal})))",
    )
    assert '"principal"' in out
    body = __import__("json").loads(out.strip())
    assert body["depts"] >= 1
    assert body["principal"], "实例来源也该查到主要负责人"
