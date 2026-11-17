"""A7 内网版 DSH：去掉用不了的功能。

逐项验收（清单见 docs/a7-removal-manifest.md）：
- 界面入口：被禁用的 client 插件不出现在 __DSH_BOOT__ 入口图里
- 智能体工具列表：fake-llm 记录 DSH 发给模型的 tools，断言无
  web 抓取/账号/市场/反馈/定时类工具
- 产品名：<title> 为 DSH
- 首次弹窗：账号体系插件不在入口图即弹窗代码不随页面下发；
  welcomeNoticeVersion 在管理补丁里
"""

import json
import re
import subprocess
import time

import pytest

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, docker, login, stack, wait_spawned
from test_a2_llm import _dsh_headless

# 补丁禁用的 client 插件 id（页面入口/弹窗来源）
BANNED_CLIENT_IDS = [
    "ui-settings-account", "ui-account-notifications",
    "ui-settings-web-search", "ui-message-feedback",
    "ui-plugin-manager", "ui-settings-plugins",
    "ui-settings-plugin-inventory", "ui-schedule",
    "ui-brand-official", "entry-customization",
]

# 工具名禁词：任何出现在模型 tools 名单里的都不许含这些
BANNED_TOOL_SUBSTR = (
    "web", "fetch", "search", "browse", "browser", "computer",
    "plugin", "market", "feedback", "account", "deepseek",
    "github", "review", "schedule", "remind", "timer",
)


def _index(s, username):
    wait_spawned(s, username)
    deadline = time.time() + 240
    while True:
        r = s.get(f"{ORIGIN}/user/{username}/", timeout=15)
        if r.status_code == 200 and "__DSH_BOOT__" in r.text:
            return r.text
        assert time.time() < deadline
        time.sleep(3)


def _boot_ids(html):
    return set(re.findall(r'"id":\s*"([^"]+)"', html))


def _seen_tools():
    out = subprocess.run(
        ["docker", "exec", "dsh-web-model-gateway-1", "python3", "-c",
         "import urllib.request,json;print(json.dumps(json.load("
         "urllib.request.urlopen('http://fake-llm:8080/_seen'))['tools']))"],
        capture_output=True, text=True, timeout=30)
    return json.loads(out.stdout)


def test_removed_entries_absent_from_page(stack):
    """验收：禁用项的界面入口不出现在页面入口图。"""
    s, _ = login(ADMIN, ADMIN_PW)
    html = _index(s, ADMIN)
    ids = _boot_ids(html)
    for b in BANNED_CLIENT_IDS:
        assert not any(b in i for i in ids), f"{b} 仍在入口图: {[i for i in ids if b in i]}"
    # 连包名都不该出现
    for frag in ("deepseek-account", "web-search", "web-fetch", "plugin-market",
                 "computer-use", "telemetry", "message-feedback"):
        assert frag not in html, f"{frag} 出现在 index"


def test_product_title_is_dsh(stack):
    """验收：产品名显示为 DSH。"""
    s, _ = login(ADMIN, ADMIN_PW)
    html = _index(s, ADMIN)
    title = re.search(r"<title>(.*?)</title>", html).group(1)
    assert title == "DSH", f"title 不是 DSH: {title!r}"


def test_agent_tool_list_is_trimmed(stack):
    """验收：发给模型的 tools 里没有公网/账号/市场/反馈/定时类工具。"""
    s, _ = login(ADMIN, ADMIN_PW)
    _index(s, ADMIN)
    r = _dsh_headless(ADMIN, "回复OK两个字即可")
    assert r.returncode == 0, f"headless 失败:\n{r.stdout[-1500:]}"
    tools = _seen_tools()
    bad = [t for t in tools
           if any(k in t.lower() for k in BANNED_TOOL_SUBSTR)]
    assert not bad, f"工具列表仍含禁用项: {bad}"
    # 保留能力抽查：对话、文件、命令、技能、子智能体
    for keep in ("bash", "read", "write", "skill", "subagent"):
        assert keep in tools, f"保留工具 {keep} 不在列表: {tools}"


def test_patch_carries_first_run_suppression(stack):
    """管理补丁含 welcomeNoticeVersion（预览提示抑制）与禁用项。"""
    s, _ = login(ADMIN, ADMIN_PW)
    _index(s, ADMIN)
    out = docker("exec", f"dsh-web-{ADMIN}", "cat",
                 "/tmp/dsh-admin.patch.yml")
    patch = json.loads(out)
    gen = next(e for e in patch if e.get("id") == "ui-settings-general")
    # 抑制值必须等于包内当前 WELCOME_NOTICE_VERSION，不等于会照弹
    assert gen["config"]["welcomeNoticeVersion"] == "2026-09-28.1"
    disabled = {e["id"] for e in patch if e.get("disabled") is True}
    for must in ("deepseek-account", "web-search-deepseek", "otel",
                 "message-feedback", "ui-plugin-manager", "schedule",
                 "ui-brand-official"):
        assert must in disabled, f"{must} 未在补丁里禁用"
