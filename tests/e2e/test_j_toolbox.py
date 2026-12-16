"""J 工具箱整页与自助重启实例（整页替换 + 启停闭环）。

逐项验收：
- /api/instance/restart：浏览器会话先停后拉本人实例并返回 spawn_url，
  未登录一律 401；审计记 instance_stop / self-restart
- 工具箱整页（dsh-web-market 顶替 ui-plugin-manager）：标题固定
  「工具箱」、单层五类用建合一页签（业务应用 / 数字员工 / 办公技能 / 服务连接器 / 工作台插件）与右上角「开发者中心」、无「添加插件」
- 技能卡片热启停闭环（catalog-card-* / catalog-switch-*）：未启用 → 开启 → 已开启 → 关闭
"""
import uuid

import pytest
import requests
from playwright.sync_api import sync_playwright

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, wait_spawned
from browser import DshPage

ADMIN_API = f"{ORIGIN}/services/platform/api/admin"
PLATFORM_LOGIN = f"{ORIGIN}/services/platform/oauth_login"
# 侧栏入口文案渲染在可点击行内部（与 browser.py 的 SAMPLE_CLICK 同套路）
TOOLBOX_CLICK = (
    'button:has-text("工具箱"), [role="button"]:has-text("工具箱"),'
    ' a:has-text("工具箱"), [class*=panelRow]:has-text("工具箱")'
)


def _platform_session():
    """ADMIN 登录 + 平台会话（与 g 系列同口径）。"""
    s, _ = login(ADMIN, ADMIN_PW)
    r = s.get(PLATFORM_LOGIN, timeout=30, allow_redirects=True)
    assert r.status_code != 401, f"平台会话没拿到: {r.status_code} {r.url}"
    return s


def test_instance_restart_endpoint(stack):
    """自助重启端点：401 拦未登录（供 platformFetch 自动续期）；停旧拉新返回 spawn_url；审计留痕。"""
    s = _platform_session()
    wait_spawned(s, ADMIN)

    bare = requests.Session()
    bare.trust_env = False
    r = bare.post(f"{ORIGIN}/services/platform/api/instance/restart", timeout=15)
    assert r.status_code == 401, r.text

    r = s.post(f"{ORIGIN}/services/platform/api/instance/restart", timeout=60)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["spawn_url"].endswith(f"/hub/spawn/{ADMIN}")
    # 停旧拉新之后实例重新就绪
    wait_spawned(s, ADMIN)
    events = s.get(f"{ADMIN_API}/audit", timeout=15).json()["events"]
    assert any(e["action"] == "instance_stop" and e["target"] == "self-restart"
               for e in events), "自助重启未记审计"


def test_toolbox_full_page(stack):
    """工具箱整页三态闭环（浏览器级）：经在线可视化接口上架技能并验证热启停与下架清场。"""
    s = _platform_session()
    name = f"e2e-tbx-skill-{uuid.uuid4().hex[:5]}"

    r = s.post(
        f"{ADMIN_API}/catalog/visual",
        json={
            "category": "skill",
            "item": name,
            "title": "整页三态测试技能",
            "description": "e2e 整页用例",
            "skill_md": (
                "---\nname: e2e-tbx-skill\n---\n\n# e2e 整页测试技能\n"
                "占位技能：仅验证工具箱声明装载链路。\n"
            ),
            "default_enabled": False,
            "visibility_mode": "public",
        },
        timeout=30,
    )
    assert r.status_code == 200, r.text

    with sync_playwright() as pw:
        d = DshPage(pw)
        try:
            d.login()
            d.open_dsh()
            page = d.page
            d.dismiss_first_run_dialogs()
            page.locator(TOOLBOX_CLICK).first.click()
            page.wait_for_selector(
                "[data-testid='sidebar-toolbox-flyout']", timeout=15_000)
            page.locator("[data-testid='sidebar-toolbox-more-btn']").click()
            page.wait_for_selector(
                "[data-testid='toolbox-page-title']", timeout=30_000)
            # 标题固定「工具箱」，采用单层五类用建合一页签 + 右上角「开发者中心」，切换至「办公技能」
            title = page.locator("[data-testid='toolbox-page-title']")
            assert title.inner_text().strip() == "工具箱"
            assert page.locator("[data-testid='tab-app']").is_visible()
            assert page.locator("[data-testid='tab-preset']").is_visible()
            assert page.locator("[data-testid='tab-skill']").is_visible()
            assert page.locator("[data-testid='tab-mcp']").is_visible()
            assert page.locator("[data-testid='tab-plugin']").is_visible()
            assert page.locator("[data-testid='toolbox-developer-center-btn']").is_visible()
            page.locator("[data-testid='tab-skill']").click()
            assert page.locator('button:has-text("添加插件")').count() == 0

            # 技能卡片热启停闭环：catalog-card-* / catalog-switch-* 开关切换
            card = page.locator(f"[data-testid='catalog-card-{name}']")
            card.wait_for(timeout=30_000)
            sw = page.locator(f"[data-testid='catalog-switch-{name}']")
            assert sw.get_attribute("aria-checked") == "false"
            sw.click()
            page.wait_for_selector(
                f"[data-testid='catalog-switch-{name}'][aria-checked='true']:not([disabled])",
                timeout=30_000,
            )
            sw.click()
            page.wait_for_selector(
                f"[data-testid='catalog-switch-{name}'][aria-checked='false']:not([disabled])",
                timeout=30_000,
            )
        finally:
            d.close()
    # 清场：下架即清目录与声明
    r = s.delete(f"{ADMIN_API}/catalog/{name}", timeout=30)
    assert r.status_code == 200, r.text
