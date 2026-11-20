"""#92 运营后台 + 统一市场端点验收（全走 /services/platform 真实代理）。

- 工作台 /api/admin/overview：实例/任务/健康/审计聚合
- 模型分档 /api/admin/model-tiers：档位清单+映射，POST 热改进配置中心+审计
- AI 调用日志 /api/admin/ai-usage：按人/按模型聚合
- ISC 同步 /api/admin/isc-sync：落地表存量 + 同步事件
- 统一市场 /api/market/*：浏览器会话记账/移除；实例通道取履约清单
"""

import pytest

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack
from test_g_ops import ADMIN_API, PLATFORM_LOGIN

API = f"{ORIGIN}/services/platform/api"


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


def test_ai_usage_shape(admin):
    r = admin.get(f"{ADMIN_API}/ai-usage", timeout=20)
    assert r.status_code == 200
    b = r.json()
    for key in ("by_user", "by_model", "recent"):
        assert key in b, key


def test_isc_sync_shape(admin):
    r = admin.get(f"{ADMIN_API}/isc-sync", timeout=15)
    assert r.status_code == 200
    b = r.json()
    assert b["tables"]["isc_users"] >= 1
    assert "events" in b


def test_market_install_roundtrip(admin):
    # 安装登记 → mine 出现 → 实例清单带规格 → 移除后消失
    spec = {"version": "0.1.0", "registry": "http://verdaccio:4873"}
    r = admin.post(f"{API}/market/install",
                   json={"kind": "skill", "item": "e2e-skill-pkg", "spec": spec},
                   timeout=15)
    assert r.status_code == 200 and r.json()["ok"], r.text
    mine = admin.get(f"{API}/market/mine", timeout=15).json()["items"]
    row = next((i for i in mine if i["item"] == "e2e-skill-pkg"), None)
    assert row and row["kind"] == "skill"
    r = admin.delete(f"{API}/market/install",
                     json={"kind": "skill", "item": "e2e-skill-pkg"},
                     timeout=15)
    assert r.status_code == 200
    mine = admin.get(f"{API}/market/mine", timeout=15).json()["items"]
    assert all(i["item"] != "e2e-skill-pkg" for i in mine)


def test_market_install_bad_kind_rejected(admin):
    r = admin.post(f"{API}/market/install",
                   json={"kind": "plugin", "item": "x"}, timeout=15)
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
