"""#92 运营后台 + 统一市场端点验收（全走 /services/platform 真实代理）。

- 工作台 /api/admin/overview：实例/任务/健康/审计聚合
- 模型分档 /api/admin/model-tiers：档位清单+映射，POST 热改进配置中心+审计
- AI 调用日志 /api/admin/ai-usage：按人/按模型聚合
- ISC 同步 /api/admin/isc-sync：落地表存量 + 同步事件
- 用户台账 /api/admin/users：ISC 名录 + hub 活跃 + 平台角色汇总
- 统一市场 /api/market/*：浏览器会话记账/移除；实例通道取履约清单
"""

import pytest

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, compose, login, stack
from test_g_ops import ADMIN_API, PLATFORM_LOGIN

API = f"{ORIGIN}/services/platform/api"
GATEWAY = "http://model-gateway:4000"
MASTER = "sk-e2e-master"


def gw(path, body=None, timeout=90):
    """在 hub 容器里（internal 网）调网关管理 API；网关重建期间重试。"""
    import time
    script = (
        "import json,urllib.request;"
        f"req=urllib.request.Request('{GATEWAY}{path}',"
        f"data=json.dumps({body!r}).encode() if {body is not None} else None,"
        f"headers={{'Authorization':'Bearer {MASTER}',"
        f"'Content-Type':'application/json'}});"
        "print(urllib.request.urlopen(req,timeout=30).read().decode())"
    )
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        r = compose("exec", "-T", "hub", "python", "-c", script,
                    check=False)
        if r.returncode == 0:
            return r.stdout
        last = r.stderr or r.stdout
        time.sleep(3)
    raise RuntimeError(f"网关管理 API {path} 超时不通: {last}")


@pytest.fixture(scope="module")
def admin(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    r = sa.get(PLATFORM_LOGIN, timeout=30, allow_redirects=True)
    assert r.status_code != 401, f"平台会话没拿到: {r.status_code} {r.url}"
    return sa


def test_overview_shape(admin):
    r = admin.get(f"{ADMIN_API}/overview", timeout=20)
    assert r.status_code == 200
    b = r.json()
    assert b["users_total"] >= 1
    for key in ("instances_running", "tasks_today", "tasks_failed",
                "last_runs", "unhealthy", "ops_last"):
        assert key in b, key


def test_model_tiers_roundtrip(admin):
    r = admin.get(f"{ADMIN_API}/model-tiers", timeout=15)
    assert r.status_code == 200
    b = r.json()
    tier_ids = {t["id"] for t in b["tiers"]}
    assert {"dsh-deep", "dsh-std", "dsh-fast"} <= tier_ids
    pool_ids = {p["id"] for p in b["pool"]}
    assert "intranet-chat" in pool_ids
    assert "dsh-fast" in b["live"] or "intranet-chat" in b["live"]
    # 热改一档 → 配置中心 + 审计留痕；改回原样收尾
    r = admin.post(f"{ADMIN_API}/model-tiers",
                   json={"tier": "dsh-fast", "pool": "intranet-chat"},
                   timeout=20)
    assert r.status_code == 200 and r.json()["ok"], r.text
    again = admin.get(f"{ADMIN_API}/model-tiers", timeout=15).json()
    assert again["mapping"]["dsh-fast"] == "intranet-chat"
    audit = admin.get(f"{ADMIN_API}/audit", timeout=15).json()
    assert any(a["action"] == "model_tier" and a.get("target") == "dsh-fast"
               for a in audit["events"])


def test_model_tier_single_deployment(admin):
    """改档后每档在 litellm 只能有一条部署——同名两条会被负载均摊，
    新映射看似生效实际请求仍打旧池。再断言部署真指向所选池。"""
    import json

    r = admin.post(f"{ADMIN_API}/model-tiers",
                   json={"tier": "dsh-std", "pool": "intranet-chat"},
                   timeout=20)
    assert r.status_code == 200 and r.json()["ok"], r.text
    info = json.loads(gw("/model/info"))
    for tier in ("dsh-deep", "dsh-std", "dsh-fast"):
        same = [d for d in info["data"] if d.get("model_name") == tier]
        assert len(same) == 1, \
            f"{tier} 有 {len(same)} 条部署: {[d.get('model_info') for d in same]}"
    dep = next(d for d in info["data"] if d.get("model_name") == "dsh-std")
    assert dep["litellm_params"]["model"] == "openai/fake-chat", \
        dep["litellm_params"]


def test_pool_model_roundtrip(admin):
    """O2/O3：台上加池模型（多上游字段）→档位可映射→被引用拒删→
    下池；部署侧基底不可删；api_key 任何回显都不出现。"""
    r = admin.post(f"{ADMIN_API}/model-pool",
                   json={"id": "intranet-e2e", "name": "e2e 池模型",
                         "upstream": "fake-chat",
                         "base_url": "http://mock-llm:8080/v1",
                         "api_key": "e2e-own-key",
                         "contextWindow": 32000, "maxOutput": 4096},
                   timeout=15)
    assert r.status_code == 200, r.text
    tiers = admin.get(f"{ADMIN_API}/model-tiers", timeout=15).json()
    row = next(p for p in tiers["pool"] if p["id"] == "intranet-e2e")
    assert row["source"] == "console" and row["upstream"] == "fake-chat"
    assert row["base_url"] == "http://mock-llm:8080/v1"
    assert row["contextWindow"] == 32000
    # api_key 永不出端点
    assert "api_key" not in row and "e2e-own-key" not in str(tiers)
    # 台加模型能被档位映射（litellm 部署热换，带自己的 base/key）
    r = admin.post(f"{ADMIN_API}/model-tiers",
                   json={"tier": "dsh-fast", "pool": "intranet-e2e"}, timeout=20)
    assert r.status_code == 200 and r.json()["ok"], r.text
    # 被引用时下池被拒
    r = admin.delete(f"{ADMIN_API}/model-pool/intranet-e2e", timeout=15)
    assert r.status_code == 409
    # 改回映射后可下池（收尾恢复原映射）
    r = admin.post(f"{ADMIN_API}/model-tiers",
                   json={"tier": "dsh-fast", "pool": "intranet-chat"}, timeout=20)
    assert r.status_code == 200, r.text
    r = admin.delete(f"{ADMIN_API}/model-pool/intranet-e2e", timeout=15)
    assert r.status_code == 200, r.text
    tiers = admin.get(f"{ADMIN_API}/model-tiers", timeout=15).json()
    assert all(p["id"] != "intranet-e2e" for p in tiers["pool"])
    # 部署侧基底（env 播种）不可删
    r = admin.delete(f"{ADMIN_API}/model-pool/intranet-chat", timeout=15)
    assert r.status_code == 404
    audit = admin.get(f"{ADMIN_API}/audit", timeout=15).json()["events"]
    assert any(a["action"] == "model_pool_add" and a["target"] == "intranet-e2e"
               for a in audit)


def test_ai_usage_shape(admin):
    r = admin.get(f"{ADMIN_API}/ai-usage", timeout=20)
    assert r.status_code == 200
    b = r.json()
    for key in ("by_user", "by_model", "recent"):
        assert key in b, key


def test_isc_sync_shape(admin):
    # 先推一条 syncUser 让落地表有存量——干净栈上 isc_users 是空的
    r = admin.post(f"{API}/idp/sync", json={
        "op": "syncUser",
        "records": [{"USER_ID": "e2e-isc-1", "LOGIN_NAME": "e2e-isc-user",
                     "REAL_NAME": "E2E ISC 用户",
                     "UPDATE_DATE": "2026-01-01 00:00:00"}]}, timeout=15)
    assert r.status_code == 200 and r.json().get("ok"), r.text
    r = admin.get(f"{ADMIN_API}/isc-sync", timeout=15)
    assert r.status_code == 200
    b = r.json()
    assert b["tables"]["isc_users"] >= 1
    for tbl in ("isc_bizorgs", "isc_bizroles", "isc_bizrolegroups",
                "isc_bizorgroles", "isc_user_bizroles",
                "isc_user_bizorgroles"):
        assert isinstance(b["tables"].get(tbl), int), \
            f"{tbl} 不在 isc-sync 返回里: {b['tables']}"
    assert "events" in b


def test_users_ledger_shape(admin):
    # 先推一条 syncUser 让名录有数据；台账把 ISC 名录、hub 活跃、角色汇成一表
    r = admin.post(f"{API}/idp/sync", json={
        "op": "syncUser",
        "records": [{"USER_ID": "e2e-isc-9", "LOGIN_NAME": "e2e-ledger-user",
                     "REAL_NAME": "台账用户", "POSITION_NAME": "专员",
                     "UPDATE_DATE": "2026-01-02 00:00:00"}]}, timeout=15)
    assert r.status_code == 200 and r.json().get("ok"), r.text
    r = admin.get(f"{ADMIN_API}/users", timeout=15)
    assert r.status_code == 200
    b = r.json()
    assert "idp" in b and isinstance(b["users"], list)
    row = next((u for u in b["users"] if u["username"] == "e2e-ledger-user"), None)
    assert row, b["users"]
    assert row["real_name"] == "台账用户"
    assert row["position"] == "专员"
    assert isinstance(row["dept"], str) and isinstance(row["roles"], list)
    # hub 注册账号兜底出现——本地模式下名录空，至少登录过的人要在
    assert any(u["username"] == "admin" for u in b["users"])


def test_market_user_endpoints_retired(admin):
    """O3 禁自装：按用户记账的 market/mine、market/install 全部退役。"""
    r = admin.get(f"{API}/market/mine", timeout=15)
    assert r.status_code == 404
    r = admin.post(f"{API}/market/install",
                   json={"kind": "skill", "item": "x"}, timeout=15)
    assert r.status_code == 404
    r = admin.delete(f"{API}/market/install",
                     json={"kind": "skill", "item": "x"}, timeout=15)
    assert r.status_code == 404


def test_model_test_endpoint(admin):
    """O3 档位测试：经网关真发一条对话，回显耗时/上游/结果（mock-llm
    在假上游后面，dsh-fast 默认映射 intranet-chat → 必通）。"""
    r = admin.get(f"{ADMIN_API}/model-test/dsh-fast", timeout=60)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["ok"] is True, b
    assert b["tier"] == "dsh-fast" and b["ms"] >= 0
    assert b["upstream"] == "fake-chat"
    # 未知档位 400
    r = admin.get(f"{ADMIN_API}/model-test/no-such-tier", timeout=15)
    assert r.status_code == 400


def test_instance_market_needs_instance_token(admin):
    # 浏览器会话拿不到履约通道
    r = admin.get(f"{API}/instance/market", timeout=15)
    assert r.status_code == 403
    # 无凭据同样拒
    s, _ = login(ADMIN, ADMIN_PW)
    s.cookies.clear()
    r = s.get(f"{API}/instance/market", timeout=15)
    assert r.status_code in (401, 403)


def test_audit_actor_timeline(admin):
    """P5：按用户看时间线——actor 过滤生效；台账带名录状态行数据。"""
    # 先有素材：登录动作必然有 admin 的记录
    r = admin.get(f"{ADMIN_API}/audit?actor=admin&limit=200", timeout=15)
    assert r.status_code == 200, r.text
    events = r.json()["events"]
    assert events, "admin 应至少有登录动作记录"
    assert all(e["actor"] == "admin" for e in events)
    # 不存在的人：空时间线而不是全量
    r = admin.get(f"{ADMIN_API}/audit?actor=no-such-person", timeout=15)
    assert r.status_code == 200
    assert r.json()["events"] == []
    # 过滤与分类可叠加
    r = admin.get(
        f"{ADMIN_API}/audit?actor=admin&category=user&limit=200", timeout=15)
    assert r.status_code == 200
    assert all(e["action"] in
               ("login", "logout", "command", "fetch_url", "file_write",
                "browser_url", "instance_start")
               for e in r.json()["events"])


def test_users_ledger_source_line(admin):
    """P5：台账响应带名录状态（最近同步走审计流水 + 人数）。"""
    admin.post(f"{API}/idp/sync", json={
        "op": "syncUser",
        "records": [{"USER_ID": "e2e-isc-src", "LOGIN_NAME": "e2e-src-user",
                     "REAL_NAME": "状态行用户",
                     "UPDATE_DATE": "2026-01-02 00:00:00"}]}, timeout=15)
    r = admin.get(f"{ADMIN_API}/users", timeout=15)
    assert r.status_code == 200
    sync = r.json()["idp_sync"]
    assert isinstance(sync["count"], int) and sync["count"] >= 1
    # 刚才的 syncUser 在审计流水里留了 isc_syncUser 事件
    assert sync["last"], "最近同步时间没从审计流水取到"


def test_sync_creates_hub_user(admin):
    """ISC 名录推来的活跃用户当场在 hub 建档（ISC 是唯一账号权威）：
    台账看得到的人必须登录得进——名录与可登录账号单向一致，
    管理员无需再去 hub 侧手工建号。"""
    r = admin.post(f"{API}/idp/sync", json={
        "op": "syncUser",
        "records": [{
            "USER_ID": "e2e-isc-born-1", "LOGIN_NAME": "e2e-isc-born",
            "REAL_NAME": "同步即建档",
            "UPDATE_DATE": "2026-01-03 00:00:00"}]}, timeout=15)
    assert r.status_code == 200 and r.json().get("ok"), r.text
    assert "e2e-isc-born" in r.json().get("ensured", []), r.json()
    rr = admin.get(f"{ORIGIN}/hub/api/users/e2e-isc-born", timeout=15)
    assert rr.status_code == 200, rr.text
    assert rr.json().get("name") == "e2e-isc-born"
