"""G2/G4 管理运营台：集成状态、停实例、服务接入 + F7/P4/O1 收口。

逐项验收（全走 /services/platform 真实代理 + 管理员会话）：
- 健康墙聚合各服务探测，注册表里的场景服务动态出现
- 服务接入：注册发令牌/审计留痕/吊销，名单接口不吐令牌
- 实例监控：列表可读，停不存在用户 404
- F7：按组织预装下线，规则端点全部退役（DSH_PLUGINS 全员通道不受影响）
- P4：台账上设/撤管理员，foundation/me 二元
- O1：配置中心退役（404 + 公开配置 env 直供）、工具箱上架/下架回环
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
    # 底座核心服务常在；场景服务经服务接入注册表动态出现（G4），
    # 底座默认栈不预置任何场景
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


def test_config_center_retired(admin):
    """O1：配置中心机制退役——管理端点与实例拉取通道全部 404，
    运行配置随部署 .env 定死。"""
    r = admin.get(f"{ADMIN_API}/config", timeout=15)
    assert r.status_code == 404
    r = admin.put(f"{ADMIN_API}/config",
                  json={"key": "product_name", "value": "x"}, timeout=15)
    assert r.status_code == 404
    r = admin.get(f"{ORIGIN}/services/platform/api/config", timeout=15)
    assert r.status_code == 404


def test_public_config_from_env(admin):
    """登录/等待页的公开配置改由部署 env 直供。"""
    r = admin.get(f"{ORIGIN}/services/platform/api/public/config", timeout=15)
    assert r.status_code == 200
    conf = r.json()["config"]
    assert conf["product_name"] == "测试品牌"  # 夹具 env：DSH_PRODUCT_NAME
    assert "login_notice" in conf


def test_toolbox_roundtrip(admin):
    """工具箱管理面（ADR 0001）：tgz 上架只进目录、个人可声明安装与卸载、下架彻底清目录与声明。
    suite 已砍（三类白名单），MCP 上架即探测。"""
    import io
    import json as _json
    import tarfile

    def pack(m):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            info = tarfile.TarInfo("package/package.json")
            payload = _json.dumps(m).encode()
            info.size = len(payload)
            tf.addfile(info, io.BytesIO(payload))
        return buf.getvalue()

    pkg = f"e2e-tbx-{uuid.uuid4().hex[:5]}"
    manifest = {
        "name": pkg, "version": "0.1.0", "description": "e2e 工具箱用例",
        "dsh": {"kind": "skill", "title": "工具箱测试技能"},
    }
    r = admin.post(f"{ADMIN_API}/toolbox", data=pack(manifest),
                   headers={"content-type": "application/octet-stream"},
                   timeout=30)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["name"] == pkg and body["kind"] == "skill"

    items = admin.get(f"{ADMIN_API}/toolbox", timeout=20).json()["items"]
    row = next((i for i in items if i["name"] == pkg), None)
    assert row and row["kind"] == "skill" and row["title"] == "工具箱测试技能"
    assert row.get("mine") is False, "上架只进目录，未点安装时 mine 应为 False"

    # 用户安装声明往返：安装 → mine=True → 卸载 → mine=False
    inst = admin.post(f"{ORIGIN}/services/platform/api/toolbox/install",
                      json={"name": pkg}, timeout=15)
    assert inst.status_code == 200, inst.text
    idx = admin.get(f"{ORIGIN}/services/platform/plugin-index.json", timeout=15).json()
    assert next(i for i in idx["plugins"] if i["name"] == pkg)["mine"] is True

    uninst = admin.post(f"{ORIGIN}/services/platform/api/toolbox/uninstall",
                        json={"name": pkg}, timeout=15)
    assert uninst.status_code == 200, uninst.text
    idx = admin.get(f"{ORIGIN}/services/platform/plugin-index.json", timeout=15).json()
    assert next(i for i in idx["plugins"] if i["name"] == pkg)["mine"] is False

    # O3：suite 已砍——三类白名单外一律 400
    for bad_kind in ("suite", "library"):
        bad = dict(manifest)
        bad["dsh"] = {"kind": bad_kind}
        r = admin.post(f"{ADMIN_API}/toolbox", data=pack(bad),
                       headers={"content-type": "application/octet-stream"},
                       timeout=15)
        assert r.status_code == 400, bad_kind

    # O3：MCP 上架即校验——transport 是注册入口必填字段，缺失 400 人话
    no_tr = f"e2e-mcp-{uuid.uuid4().hex[:5]}"
    bad_tr = {
        "name": no_tr, "version": "0.1.0",
        "dsh": {"kind": "mcp", "title": "缺 transport 用例",
                "mcp": {"url": "http://hub:8081/hub/api"}},
    }
    r = admin.post(f"{ADMIN_API}/toolbox", data=pack(bad_tr),
                   headers={"content-type": "application/octet-stream"},
                   timeout=30)
    assert r.status_code == 400 and "transport" in r.json()["error"], r.text

    # O3：MCP 上架即探测——清单里的服务地址不可达即拒收
    mcp_pkg = f"e2e-mcp-{uuid.uuid4().hex[:5]}"
    mcp = {
        "name": mcp_pkg, "version": "0.1.0",
        "dsh": {"kind": "mcp", "title": "探测用例",
                "mcp": {"url": "http://no-such-host-e2e:1/mcp"}},
    }
    r = admin.post(f"{ADMIN_API}/toolbox", data=pack(mcp),
                   headers={"content-type": "application/octet-stream"},
                   timeout=30)
    assert r.status_code == 400 and "不可达" in r.json()["error"], r.text

    # 下架撤目录 + 清空全体用户的安装声明（audit 的 plugin_unpublish 带 kind）
    r = admin.delete(f"{ADMIN_API}/toolbox/{pkg}", timeout=30)
    assert r.status_code == 200, r.text
    items = admin.get(f"{ADMIN_API}/toolbox", timeout=20).json()["items"]
    assert all(i["name"] != pkg for i in items)
    audit = admin.get(f"{ADMIN_API}/audit", timeout=15).json()["events"]
    assert any(a["action"] == "plugin_unpublish"
               and a["target"] == pkg and a["detail"].get("kind") == "skill"
               for a in audit)


def test_audit_category_filter(admin):
    """O3：审计分类——用户动作与管理动作分开看。"""
    # 本会话管理动作（service_register 等）必然存在
    r = admin.get(f"{ADMIN_API}/audit?category=admin&limit=200", timeout=15)
    assert r.status_code == 200
    assert all(a["action"] not in
               ("login", "logout", "command", "fetch_url", "file_write")
               for a in r.json()["events"])
    # 用户动作类：过滤参数生效即可（测试栈未必有用户行为记录）
    r = admin.get(f"{ADMIN_API}/audit?category=user&limit=200", timeout=15)
    assert r.status_code == 200
    assert all(a["action"] in
               ("login", "logout", "user_input", "assistant_step",
                "command", "fetch_url", "file_write", "file_read",
                "workspace_upload", "workspace_download", "workspace_mkdir",
                "browser_url", "mcp_call", "ptc_call", "tool_call",
                "turn_end", "approval", "subagent", "instance_start", "ai_call",
                "toolbox_install", "toolbox_uninstall")
               for a in r.json()["events"])


def test_service_registry_lifecycle(admin):
    r = admin.get(f"{ADMIN_API}/services", timeout=15)
    assert r.status_code == 200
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
    assert {"permission_change", "service_register", "service_revoke"} <= actions


def test_non_admin_rejected(stack):  # noqa: F811
    r = requests.get(f"{ADMIN_API}/health", timeout=10)
    assert r.status_code in (401, 403)


def test_recycle_returns_and_audits(admin):
    """一键回收：无在跑实例也 200，审计留 ops_recycle 痕。

    回归：record() 少传 detail 必 TypeError→500（2026-11-23
    审查发现，此前该端点无任何覆盖）。"""
    r = admin.post(f"{ADMIN_API}/recycle", json={}, timeout=60)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "stopped" in body and "idle_timeout" in body, body
    audit = admin.get(f"{ADMIN_API}/audit", timeout=15).json()
    assert any(a["action"] == "ops_recycle"
               for a in audit["events"]), audit["events"][:3]


def test_agent_tasks_and_legacy_redirects_retired(admin):
    """平台侧定时任务、Webhook 与历史跳转入口已彻底下线（0030）。"""
    for path in (
        f"{ORIGIN}/services/platform/api/tasks",
        f"{ADMIN_API}/tasks",
        f"{ADMIN_API}/hooks",
        f"{ORIGIN}/services/platform/admin",
        f"{ORIGIN}/services/platform/admin/foundation",
    ):
        assert admin.get(path, timeout=10, allow_redirects=False).status_code == 404, path
    tbl = docker(
        "exec", "dsh-web-test-platform-db-1",
        "psql", "-U", "platform", "-d", "platform", "-tAc",
        "SELECT to_regclass('public.agent_tasks') IS NULL"
        " AND to_regclass('public.agent_task_runs') IS NULL"
        " AND to_regclass('public.webhook_hooks') IS NULL",
    ).strip()
    assert tbl == "t", f"僵尸任务表未清零: {tbl}"
