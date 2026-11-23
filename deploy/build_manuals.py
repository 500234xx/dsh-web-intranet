"""生成两本操作手册 docx（带截图）：
- 底座手册：docs/DSH平台操作手册.docx（与 docs/manual.md 同源）
- 督办手册：../dsh-supervision/docs/督办操作手册.docx（存在时同步生成）
"""
import os
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

REPO = Path(__file__).resolve().parents[1]
SUP_DOCX = REPO.parent / "dsh-supervision" / "docs" / "督办操作手册.docx"
BASE_DOCX = REPO / "docs" / "DSH平台操作手册.docx"

W1 = "/tmp/sup_walk"
W2 = "/tmp/sup_walk2"
GREY = RGBColor(0x76, 0x76, 0x76)


def _zh_font(run, size=None, bold=None):
    run.font.name = "PingFang SC"
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold


def new_doc(title, sub):
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "PingFang SC"
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
    st.font.size = Pt(11)
    h = doc.add_paragraph()
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _zh_font(h.add_run(title), size=22, bold=True)
    s = doc.add_paragraph()
    s.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _zh_font(s.add_run(sub), size=10)
    for r in s.runs:
        r.font.color.rgb = GREY
    return doc


def h1(doc, text):
    p = doc.add_paragraph()
    _zh_font(p.add_run(text), size=15, bold=True)
    p.paragraph_format.space_before = Pt(14)
    p.paragraph_format.space_after = Pt(6)


def point(doc, no, title, body):
    p = doc.add_paragraph()
    _zh_font(p.add_run(f"{no}. {title}"), size=11.5, bold=True)
    p.paragraph_format.space_before = Pt(8)
    if body:
        for line in body.split("\n"):
            b = doc.add_paragraph()
            b.paragraph_format.space_after = Pt(2)
            _zh_font(b.add_run(line), size=10.5)


def table(doc, header, rows):
    t = doc.add_table(rows=1 + len(rows), cols=len(header))
    t.style = "Table Grid"
    for j, htxt in enumerate(header):
        c = t.rows[0].cells[j]
        c.text = ""
        _zh_font(c.paragraphs[0].add_run(htxt), size=10.5, bold=True)
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            c = t.rows[i + 1].cells[j]
            c.text = ""
            _zh_font(c.paragraphs[0].add_run(str(v)), size=10.5)
    return t


missing = []


def fig(doc, path, caption, width=15.2):
    if not os.path.exists(path):
        missing.append(path)
        return
    doc.add_picture(path, width=Cm(width))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(caption)
    _zh_font(r, size=9)
    r.font.color.rgb = GREY


# ============ DSH 平台操作手册 ============
doc = new_doc(
    "DSH 平台操作手册",
    "内网多用户智能体平台 · 用户面+运营管理台功能点 · 2026-11",
)
doc.add_paragraph(
    "DSH（信通千问）：内网多用户智能体平台底座——员工用统一权限（ISC）账号登录，"
    "获得隔离的个人智能体实例（默认工作区、三档模型、工具箱整页、右侧栏人机共用浏览器）；"
    "平台统一负责身份同步、模型网关分档、工具箱货源目录与平台通道审计。督办等业务场景"
    "以独立仓库服务+工具箱包形式长在底座之上（配套《督办场景操作手册》）。"
)
table(doc, ["账号", "口令", "角色与说明"], [
    ["admin", "wsad8246", "平台管理员：运营管理台 /services/platform/ops 及场景组织管理"],
    ["zhangwg、sunl、zhout、wux 等", "Demo@2026", "业务员工账号：登录直达个人 DSH 实例"],
])

h1(doc, "一、业务同事（个人 DSH 实例 /user/<账号>/）")
point(doc, 1, "统一登录",
      "打开平台入口 → 自动跳统一权限（ISC）登录页 → 输入账号口令 → 直接进入本人 DSH 实例。")
fig(doc, f"{W1}/00_isc_login.png", "图1 统一权限平台登录页")
point(doc, 2, "默认工作区",
      "首启自动挂载个人主目录为默认工作区，不再弹「选择工作区目录」拦住首屏；支持多会话、文件上传与终端。")
fig(doc, f"{W1}/01_dsh_home.png", "图2 个人 DSH 工作区首页")
point(doc, 3, "侧栏身份片",
      "左侧栏底部常驻彩色头像与 ISC 真实姓名，悬停显示登录账号。")
fig(doc, f"{W2}/15_identity_chip.png", "图3 侧栏底部真实姓名身份片")
point(doc, 4, "账户设置卡与重启实例",
      "点击身份片打开「账户」页：查看当前登录账号与姓名，提供「重启我的实例」（停旧容器并自动重拉恢复）"
      "与红字「退出登录」（兼任平台管理员的员工额外可见新标签页进入运营管理台入口）。")
fig(doc, f"{W2}/16_account_card.png", "图4 账户设置卡（含重启我的实例与退出登录）")
point(doc, 5, "退出登录与会话清理",
      "点击「退出登录」返回统一登录页，平台与已挂载业务场景的共用会话 Cookie 一并清除。")
point(doc, 6, "ISC 名录即账号",
      "统一权限新增活跃用户同步入库即自动在 Hub 建档可登；停用或标删立即吊销会话并停实例。")
point(doc, 7, "三档模型切换",
      "会话输入区切换「深思 / 标准 / 疾速」三档，真实上游与密钥由模型网关托管，个人免配。")
point(doc, 8, "工具箱整页（筛选、安装、卸载与一键重启生效）",
      "点击左侧栏「工具箱」打开单一目录页面（无双页签、不暴露系统内置插件）：顶部按「全部 / 插件 / 技能 / MCP 服务」"
      "筛选或搜索；卡片直接呈现「未安装 / 已安装 / 待重启生效」三态；装卸技能、MCP 或需重启插件时，"
      "页面顶部与卡片均给出「立即重启实例」一键完成生效闭环。")
fig(doc, f"{W2}/22_toolbox.png", "图5 工具箱整页：类型筛选与卡片已安装/未安装状态")
fig(doc, f"{W2}/22b_toolbox_pending.png", "图6 工具箱变更待重启提示与一键重启实例闭环")
point(doc, 9, "人机共用浏览器",
      "打开右侧栏「浏览器」页签，人与 Playwright 智能体共享同一实例 Chromium 实时画面。")
point(doc, 10, "空闲自动回收与自恢复",
      "关闭页面且无运行中任务满 30 分钟自动停容器，数据持久保留，再访问或点重启时自动恢复。")

h1(doc, "二、平台管理员（运营管理台 /services/platform/ops）")
point(doc, 11, "工作台总览与一键回收",
      "一屏查看在线实例、闲置实例（配「一键回收」）、注册与今日活跃用户、异常服务数及最近管理操作；"
      "左侧栏底部常驻各服务健康状态、已接入场景管理入口（如 supervision）与「退出登录」。")
fig(doc, f"{W1}/08_ops_home.png", "图7 运营管理台工作台首屏与侧栏场景管理/退出入口")
point(doc, 12, "用户管理与管理员授权",
      "顶部状态行显示名录来源、最近同步时间与总人数；汇总部门路径、岗位、角色与活跃状态，支持设/撤平台管理员。")
point(doc, 13, "工具箱目录管理",
      "上传插件/技能/MCP 的 .tgz 包进入工具箱目录（供用户按需安装，不强制全员装载）；下架彻底移除源包并清空全体安装声明。")
fig(doc, f"{W2}/26_ops_toolbox.png", "图8 运营管理台工具箱目录上下架页")
point(doc, 14, "模型运营",
      "维护多上游模型池（接口地址/密钥/上下文/最大输出，密钥永不回显），热切换三档映射并支持真发对话「测试」。")
point(doc, 15, "操作审计与 AI 调用日志",
      "按操作人查看单用户全量时间线（实时合并平台通道动作与模型网关调用），支持管理/用户分类筛选与 CSV 导出。")

BASE_DOCX.parent.mkdir(parents=True, exist_ok=True)
doc.save(str(BASE_DOCX))
print("Saved:", BASE_DOCX, "| 缺图:", missing if missing else "无")
