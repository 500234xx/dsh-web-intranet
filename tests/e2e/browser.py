"""浏览器级 e2e 助手：playwright 驱动本机 Chrome（channel="chrome"），
不下载独立浏览器。DSH 是重 SPA，等待要给足。"""
import time

from playwright.sync_api import sync_playwright

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN

CHROME_CHANNEL = "chrome"
SAMPLE_ENTRY = "text=/示例插件|Sample/"
# 侧栏入口文案渲染在可点击行内部，点击要落在容器上（span 自身 inert）
SAMPLE_CLICK = (
    'button:has-text("示例插件"), [role="button"]:has-text("示例插件"),'
    ' a:has-text("示例插件"), [class*=panelRow]:has-text("示例插件"),'
    ' button:has-text("Sample"), [role="button"]:has-text("Sample"),'
    ' a:has-text("Sample"), [class*=panelRow]:has-text("Sample")'
)
SUP_CLICK = (
    'button:has-text("督办"), [role="button"]:has-text("督办"),'
    ' a:has-text("督办"), [class*=panelRow]:has-text("督办"),'
    ' button:has-text("Supervision"),'
    ' [role="button"]:has-text("Supervision"),'
    ' a:has-text("Supervision"),'
    ' [class*=panelRow]:has-text("Supervision")'

)


class DshPage:
    """登录 → 拉起实例 → 打开面板的最小封装（P1/A8 浏览器断言共用）。"""

    def __init__(self, pw):
        self.browser = pw.chromium.launch(
            channel=CHROME_CHANNEL, headless=True
        )
        self.ctx = self.browser.new_context(viewport={"width": 1280, "height": 800})
        self.page = self.ctx.new_page()

    def close(self):
        self.ctx.close()
        self.browser.close()

    def login(self, username=ADMIN, password=ADMIN_PW):
        """hub 登录表单 → 经 /hub/home。实例是否已起无关。"""
        page = self.page
        page.goto(f"{ORIGIN}/hub/login", wait_until="domcontentloaded")
        page.fill('input[name="username"]', username)
        page.fill('input[name="password"]', password)
        page.click('input[type="submit"], button[type="submit"]')
        # 登录成功落到默认实例 /user/<name>/ 或 /hub/home，不是 /hub/ 下
        page.wait_for_url(
            lambda u: "/hub/login" not in u, timeout=60_000
        )

    def open_dsh(self, username=ADMIN, timeout=300_000):
        """进实例页并等 DSH SPA 就绪（含拉起/spawn-pending 全程）。"""
        page = self.page
        page.goto(f"{ORIGIN}/user/{username}/", wait_until="domcontentloaded")
        deadline = time.time() + timeout / 1000
        while time.time() < deadline:
            if page.locator(SAMPLE_ENTRY).count() > 0:
                self.dismiss_first_run_dialogs()
                return
            page.wait_for_timeout(3000)
            # 停在 not_running/spawn-pending 时戳回实例页让它继续
            if "/user/" not in page.url:
                page.goto(
                    f"{ORIGIN}/user/{username}/", wait_until="domcontentloaded"
                )
        raise AssertionError(f"DSH 页面没就绪，停在 {page.url}")

    def dismiss_first_run_dialogs(self, timeout=20_000):
        """首跑的引导/预览说明弹窗把整个应用置 inert——比侧栏晚渲染，
        出现后逐个点掉；连续 ~4s 没有 inert 容器才算干净。"""
        deadline = time.time() + timeout / 1000
        clean_since = None
        while time.time() < deadline:
            inert = self.page.locator("div[inert]").count() > 0
            btn = self.page.locator(
                '[role="dialog"] button:visible, ._root_1ytzq_6 button:visible'
            )
            if btn.count() > 0:
                btn.last.click()
                self.page.wait_for_timeout(600)
                clean_since = None
                continue
            if not inert:
                clean_since = clean_since or time.time()
                if time.time() - clean_since > 4:
                    return
            else:
                clean_since = None
            self.page.wait_for_timeout(500)

    def open_sample_panel(self):
        """点侧栏示例插件入口，等主区面板出现。"""
        self.dismiss_first_run_dialogs()
        self.page.locator(SAMPLE_CLICK).first.click()
        self.page.wait_for_selector(
            "[data-testid='browser-identity'], [data-testid='instance-identity']",
            timeout=30_000,
        )

    def open_supervision_panel(self, username=ADMIN):
        """点侧栏督办入口；首进提示登录平台时走一遍 OAuth 往返。"""
        self.dismiss_first_run_dialogs()
        self.page.locator(SUP_CLICK).first.click()
        # 面板未登录态给"登录平台"链接；OAuth 经 hub 会话自动授权后
        # 整页跳回 DSH——SPA 重载后要重新点开入口
        self.page.wait_for_selector(
            "[data-testid='sup-panel'], [data-testid='sup-login']",
            timeout=60_000)
        if self.page.locator("[data-testid='sup-login']").count():
            self.page.locator("[data-testid='sup-login']").click()
            self.page.wait_for_url(
                lambda u: "/user/" in u, timeout=60_000)
            self.open_dsh(username)
            self.dismiss_first_run_dialogs()
            self.page.locator(SUP_CLICK).first.click()
        try:
            self.page.wait_for_selector("[data-testid='sup-panel']",
                                        timeout=60_000)
        except Exception:
            page = self.page
            print(f"[sup-panel 未出现] url={page.url}")
            print(f"[sup-panel 未出现] sup-login={page.locator('[data-testid=sup-login]').count()}"
                  f" sup-click-matches={page.locator(SUP_CLICK).count()}"
                  f" dialogs={page.locator('[role=dialog]').count()}"
                  f" inert={page.locator('div[inert]').count()}")
            body = page.locator("body").inner_text()[:800]
            print(f"[sup-panel 未出现] body={body!r}")
            page.screenshot(path="/tmp/sup_panel_fail.png")
            raise
