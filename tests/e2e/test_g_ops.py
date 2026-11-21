"""G2/G3/G4 管理运营台：集成状态、停实例、配置中心、服务接入。

逐项验收（全走 /services/platform 真实代理 + 管理员会话）：
- 健康墙聚合各服务探测，注册表里的场景服务动态出现
- 配置中心：admin 可读写，未知键拒绝，改动进审计
- 服务接入：注册发令牌/审计留痕/吊销，名单接口不吐令牌
- 实例监控：列表可读，停不存在用户 404
- F7：按组织预装下线，规则端点全部退役（DSH_PLUGINS 全员通道不受影响）
"""

import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack

ADMIN_API = f"{ORIGIN}/services/platform/api/admin"
PLATFORM_LOGIN = f"{ORIGIN}/services/platform/oauth_login"
SVC = f"g{uuid.uuid4().hex[:5]}"


@pytest.fixture(scope="module")
def admin(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    # ops 端点认 dsh-platform-session：带 hub 会话走 oauth_login 回跳即签发
    r = sa.get(PLATFORM_LOGIN, timeout=30, allow_redirects=True)
    assert r.status_code != 401, f"平台会话没拿到: {r.status_code} {r.url}"
    return sa


def test_health_wall(admin):
    r = admin.get(f"{ADMIN_API}/health", timeout=20)
    assert r.status_code == 200
    services = {s["name"]: s["ok"] for s in r.json()["services"]}
    # 注册表里的场景服务动态出现在健康墙（G4）
    assert "supervision" in services and services["supervision"]
    assert services.get("platform-db") and services.get("hub")


def test_instances_list_and_stop_404(admin):
    r = admin.get(f"{ADMIN_API}/instances", timeout=15)
    assert r.status_code == 200
    names = [i["username"] for i in r.json()["instances"]]
    assert ADMIN in names
    r = admin.post(f"{ADMIN_API}/instances/no-such-user/stop", timeout=15)
    assert r.status_code == 404


def test_preset_endpoints_retired(admin):
    """F7：圈选式预装退役——管理端点与实例履约通道全部 404。"""
    r = admin.get(f"{ADMIN_API}/presets", timeout=15)
    assert r.status_code == 404
    r = admin.post(f"{ADMIN_API}/presets", json={"plugin": "x"}, timeout=15)
    assert r.status_code == 404
    r = admin.delete(f"{ADMIN_API}/presets/1", timeout=15)
    assert r.status_code == 404
    r = admin.post(f"{ADMIN_API}/presets/import", json={"text": "a"}, timeout=15)
    assert r.status_code == 404
    # 实例侧履约通道（原 instance-token 专用）同轮退役
    r = admin.get(f"{ORIGIN}/services/platform/api/presets/mine", timeout=15)
    assert r.status_code == 404


def test_admin_grant_revoke_roundtrip(admin):
    """P4：权限二元——台账上设/撤管理员（platform-admin），落审计。

    台账只收 ISC 名录 ∪ hub 活跃里的人，凭空名字不进台账——
    所以先推一条 syncUser 让名录里有这个人，再走真实管理员流。"""
    name = f"p4-user-{uuid.uuid4().hex[:5]}"
    r = admin.post(f"{ORIGIN}/services/platform/api/idp/sync", json={
        "op": "syncUser",
        "records": [{"USER_ID": f"e2e-{name}", "LOGIN_NAME": name,
                     "REAL_NAME": "P4 用户", "UPDATE_DATE": "2026-01-03 00:00:00"}]},
        timeout=15)
    assert r.status_code == 200 and r.json().get("ok"), r.text
    r = admin.post(f"{ADMIN_API}/roles",
                   json={"username": name, "role": "platform-admin"}, timeout=15)
    assert r.status_code == 200, r.text
    ledger = admin.get(f"{ADMIN_API}/users", timeout=15).json()["users"]
    row = next(u for u in ledger if u["username"] == name)
    assert "platform-admin" in row["roles"]
    r = admin.delete(f"{ADMIN_API}/roles",
                     json={"username": name, "role": "platform-admin"}, timeout=15)
    assert r.status_code == 200, r.text
    ledger = admin.get(f"{ADMIN_API}/users", timeout=15).json()["users"]
    row = next((u for u in ledger if u["username"] == name), None)
    assert row is None or "platform-admin" not in row["roles"]
    audit = admin.get(f"{ADMIN_API}/audit", timeout=15).json()["events"]
    assert any(a["action"] == "permission_change" for a in audit)
    # foundation/me 二元化：只剩 is_admin，没有 can_audit
    r = admin.get(f"{ORIGIN}/services/platform/api/foundation/me", timeout=15)
    assert r.status_code == 200
    me = r.json()
    assert me["is_admin"] is True
    assert "can_audit" not in me and "can_preset" not in me


def test_config_center_roundtrip(admin):
    r = admin.get(f"{ADMIN_API}/config", timeout=15)
    assert r.status_code == 200
    conf = r.json()["config"]
    assert "product_name" in conf

    r = admin.put(
        f"{ADMIN_API}/config",
        json={"key": "product_name", "value": "DSH-e2e"},
        timeout=15,
    )
    assert r.status_code == 200
    assert admin.get(f"{ADMIN_API}/config", timeout=15).json()[
        "config"]["product_name"] == "DSH-e2e"
    # 未知键拒绝；恢复默认
    assert admin.put(
        f"{ADMIN_API}/config", json={"key": "nope", "value": "x"},
        timeout=15,
    ).status_code == 400
    admin.put(
        f"{ADMIN_API}/config",
        json={"key": "product_name", "value": "DSH"},
        timeout=15,
    )


def test_service_registry_lifecycle(admin):
    # supervision 作为第一个注册户已在表里
    r = admin.get(f"{ADMIN_API}/services", timeout=15)
    assert r.status_code == 200
    assert "supervision" in [s["name"] for s in r.json()["services"]]
    assert all("token" not in s for s in r.json()["services"])

    r = admin.post(
        f"{ADMIN_API}/services",
        json={"name": SVC, "url": f"http://{SVC}:9000"},
        timeout=15,
    )
    assert r.status_code == 200
    token = r.json()["service"]["token"]
    assert token.startswith("dsh-svc-")

    # 注册后健康墙立刻能看到（探测失败也算"在名单里"）
    health = admin.get(f"{ADMIN_API}/health", timeout=20).json()["services"]
    assert SVC in [s["name"] for s in health]

    assert admin.delete(
        f"{ADMIN_API}/services/{SVC}", timeout=15
    ).status_code == 200


def test_admin_audit_records_ops(admin):
    r = admin.get(f"{ADMIN_API}/audit?limit=500", timeout=15)
    assert r.status_code == 200
    actions = {e["action"] for e in r.json()["events"]}
    assert {"config_change", "service_register", "service_revoke"} <= actions


def test_non_admin_rejected(stack):  # noqa: F811
    r = requests.get(f"{ADMIN_API}/health", timeout=10)
    assert r.status_code in (401, 403)
