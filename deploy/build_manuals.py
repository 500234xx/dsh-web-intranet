"""生成平台底座操作手册 docx（带实机截图，严格 Fail-Loud 校验截图完整性）：
- 底座手册：docs/DSH平台操作手册.docx（与 docs/manual.md 同源；不含任何业务场景手册逻辑）
"""
import os
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

REPO = Path(__file__).resolve().parents[1]
BASE_DOCX = REPO / "docs" / "DSH平台操作手册.docx"

W1 = os.environ.get("DSH_MANUAL_SHOTS_DIR", "/tmp/sup_walk")
W2 = os.environ.get("DSH_MANUAL_SHOTS_DIR2", os.environ.get("DSH_MANUAL_SHOTS_DIR", "/tmp/sup_walk2"))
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


def _resolve_shot(path: str) -> str | None:
    candidates = [
        path,
        str(Path(W1) / Path(path).name),
        str(Path(W2) / Path(path).name),
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def fig(doc, path, caption, width=15.2):
    resolved = _resolve_shot(path)
    if not resolved:
        missing.append(path)
        return
    doc.add_picture(resolved, width=Cm(width))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(caption)
    _zh_font(r, size=9)
    r.font.color.rgb = GREY


# ============ DSH 平台操作手册（Platform 2.0） ============
doc = new_doc(
    "DSH 平台操作手册（信通千问 2.0）",
    "内网多用户智能体平台 · 数字员工 / 企业资料库 / 个人工坊 / 运营管理台 · 2026-11",
)
doc.add_paragraph(
    "DSH（信通千问）：内网多用户智能体平台底座——员工用统一权限（ISC）账号登录，"
    "获得隔离的个人智能体工作台（左侧四大固定入口：对话 / 资料库 / 工具箱 / 个人设置，"
    "加上按 ISC 组织树自动挂载的业务应用）；内置三幕式数字员工体验、企业资料库在线协同与标准母版库、"
    "我的工坊 0 秒热组装及受控无头浏览器只读实况留痕；平台统一收敛唯一逻辑模型「信通千问」、"
    "出站白名单默认拒绝、加密凭据托管与静态合规审计。督办等业务应用以独立仓库 + 能力目录包形式挂载在底座之上。"
)
table(doc, ["账号", "口令", "角色与说明"], [
    ["dengjunlin（邓钧霖）", "Cqep.1234", "平台管理员：运营管理台 /services/platform/ops 六大治理板块"],
    ["heyingchun、hechuang、huangzhengjie、yikedeng、lidehui、liwenxin、liyou、shenzhenghua 等", "Cqep.1234", "信息通信分公司领导与各部门/中心员工：登录直达个人 DSH 工作台与组织授权应用"],
    ["chengxiao（程晓）", "Cqep.1234", "兄弟单位（星河供电公司）人员：验证跨单位 ISC 组织子树授权隔离边界"],
])

h1(doc, "一、业务同事（个人 DSH 实例 /user/<账号>/）")
point(doc, 1, "统一登录与 ISC 名录即账号",
      "打开平台入口 → 自动跳统一权限（ISC）登录页 → 输入账号口令（统一口令 Cqep.1234）→ 直接进入本人 DSH 实例；"
      "ISC 新增活跃人员同步即自动可登，停用或标删立即吊销会话并停止容器。")
fig(doc, f"{W1}/00_isc_login.png", "图1 统一权限平台登录页")

point(doc, 2, "左侧四大固定入口与组织业务应用自动挂载",
      "首屏自动进入个人默认工作区，左侧主导航自上而下固定为「对话（新对话）→ 资料库 → 工具箱」，"
      "底部常驻「个人设置（真实姓名身份片）」；所属 ISC 组织已获授权的业务应用无需手动安装，启动即自动挂载于左侧栏。")
fig(doc, f"{W1}/01_dsh_home.png", "图2 个人 DSH 工作台首页")

point(doc, 3, "数字员工三幕式对话体验与会话按员工分组",
      "第一幕（选人）：新对话顶部展示已启用的数字员工卡片（公文拟稿专员 / PPT 汇报专家 / 资料库问答顾问 / 数据分析与图表专家 / 会议纪要与周报秘书），不选默认通用助手；\n"
      "第二幕（在岗）：首轮发出后顶部卡片收起，收敛为会话头极简「专属头像 + 数字员工名」（点击或悬停查看绑定技能与 MCP），助手回复附带数字员工专属头像与岗位头衔铭牌；\n"
      "第三幕（极简装备栏）：隐藏模型与思考开关（统一使用唯一逻辑模型「信通千问」），底栏提供 @资料库 引用与 24px 紧凑技能、网页自动化绿色胶囊；左侧会话列表支持「按员工 / 按时间」聚簇分组。")

point(doc, 4, "企业资料库（在线协同、标准母版库与零下载高清预览）",
      "点击左侧栏「资料库」进入双栏工作台：涵盖最近、对话产物、我的资料及团队空间（含只读「公司标准公文与 PPT 母版库」与本部门空间，只读空间点击新建自动切换至我的资料）；"
      "支持 .md 富文本与 .csv 表格多人原子乐观锁协同编辑、未保存离开提醒、划词评论、历史版本回滚、Fail-Loud AI 润色，以及 .docx/.xlsx/.pptx/.pdf/.html 零下载高清预览。")

point(doc, 5, "工具箱（能力广场 + 我的工坊 0 秒热组装与申请上架）",
      "「能力广场」按数字员工 / 技能 / 受控 MCP 展示组织授权能力（含 6 项默认启用通用办公技能与平台通用办公工具集 mcp-office-toolkit）并支持 0 秒热启停；\n"
      "「我的工坊」输入中文名称自动生成唯一标识，支持上传个人技能（.md 或含脚本模板的 .zip）、配置带认证请求头的远程 HTTP MCP、多选绑定技能与 MCP 0 秒热组装个人数字员工，并一键提交「申请审核上架」。")
fig(doc, f"{W2}/22_toolbox.png", "图3 工具箱：能力广场与我的工坊")

point(doc, 6, "个人设置与自动化凭据托管（加密保险箱）",
      "点击左下角身份片打开个人设置：含「账户」（ISC 组织岗位信息、重启我的实例、退出登录）、「自动化凭据托管」（AES-256-GCM 单向只写保存 ISC 密码，"
      "供受控浏览器在官方 ISC_SSO 登录页隔离代填，明文永不回显且对大模型不可见）与「通用设置」（精选 6 项）。")
fig(doc, f"{W2}/16_account_card.png", "图4 个人设置弹窗")

point(doc, 7, "受控无头浏览器与只读「自动化执行实况」",
      "网页自动化按需唤醒受控无头 Chromium（闲置 2 分钟自动销毁回收）；右侧栏「自动化执行实况」只读展示每步操作摘要与红框高亮关键帧截图。")

point(doc, 8, "容器空闲自动回收与自恢复",
      "关闭页面且无运行中任务满 30 分钟自动停容器省资源，数据持久保留，再访问时自动拉起恢复。")

h1(doc, "二、平台管理员（运营管理台 /services/platform/ops）")
point(doc, 9, "运行概览",
      "首屏查看在线/闲置实例（配「一键回收」）、活跃用户、待审上架单及核心服务与已注册业务场景实时健康墙。")
fig(doc, f"{W1}/08_ops_home.png", "图5 运营管理台首屏")

point(doc, 10, "用户与实例",
      "汇总 ISC 四级组织路径、岗位、角色与实例运行状态，支持设/撤平台管理员与强制下线异常实例。")

point(doc, 11, "能力目录与组织授权（含审核队列与工坊治理）",
      "上传业务应用/数字员工/技能/MCP 的 .tgz 包并配置全员、指定 ISC 组织子树（自动向下继承）或指定账号可见与默认启用；"
      "审批员工工坊上架申请单（自动打包进内网源并挂载目录），支持巡检并一键封禁违规自建条目。")
fig(doc, f"{W2}/26_ops_toolbox.png", "图6 能力目录与组织授权")

point(doc, 12, "安全与出站白名单",
      "维护双网默认拒绝（Default Deny）策略下的出站白名单（IPv4 / CIDR / 精确域名:端口，禁止通配符域名），联动约束容器 iptables、受控浏览器与自定义 MCP。")

point(doc, 13, "静态合规审计中心",
      "按 ISC 组织子树、人员、数字员工、工具类型与时间区间检索会话轨迹，抽屉内联动回看完整工具入参出参与 Playwright 红框关键帧胶片，支持导出 CSV。")

point(doc, 14, "唯一模型网关配置",
      "维护多上游模型池（密钥永不回显），为员工侧唯一逻辑模型「信通千问」配置主备映射，支持一键主备热切与真发连通性探测。")

if missing:
    raise SystemExit(
        f"Fail-Loud: 缺少实机浏览器截图文件，拒绝生成残缺操作手册（可通过 DSH_MANUAL_SHOTS_DIR / DSH_MANUAL_SHOTS_DIR2 指定目录）: {missing}"
    )

BASE_DOCX.parent.mkdir(parents=True, exist_ok=True)
doc.save(str(BASE_DOCX))
print("Saved:", BASE_DOCX)
