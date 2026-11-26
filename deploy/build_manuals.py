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


# ============ DSH 平台操作手册（Platform 2.0 · 青衡设计系统版） ============
doc = new_doc(
    "DSH 平台操作手册（信通千问 2.0）",
    "内网多用户智能体平台 · 数字员工 / 企业资料库 / 整页工坊 / 运营管理台 · 2026-11",
)
doc.add_paragraph(
    "DSH（信通千问）：内网多用户智能体平台底座——员工用统一权限（ISC）账号登录，"
    "获得隔离的个人智能体工作台（左侧四大固定入口：对话 / 资料库 / 工具箱 / 个人设置，"
    "加上按 ISC 组织子树自动挂载的业务应用）；内置青衡设计系统三幕式数字员工体验、"
    "企业资料库在线协同与全员公共「公文与 PPT 母版库」、我的工坊整页编辑器及只读「网页操作」实况留痕；"
    "平台统一收敛唯一逻辑模型主备池、出站白名单默认拒绝、自动登录凭据加密托管与静态合规审计。"
    "督办等业务应用以独立仓库 + 能力目录包形式挂载在底座之上。"
)
table(doc, ["账号", "口令", "角色与说明"], [
    ["dengjunlin（邓钧霖）", "Cqep.1234", "平台管理员：运营管理台 /services/platform/ops 六大治理面板"],
    ["heyingchun、hechuang、huangzhengjie、yikedeng、lidehui、liwenxin、liyou、shenzhenghua 等", "Cqep.1234", "信息通信分公司领导与各部门/中心员工：登录直达个人 DSH 工作台与组织授权应用"],
    ["chengxiao（程晓）", "Cqep.1234", "外单位（星河供电公司）人员：验证跨单位 ISC 组织子树授权隔离边界与公共母版库访问"],
])

h1(doc, "一、业务同事（个人 DSH 实例 /user/<账号>/）")
point(doc, 1, "统一登录与 ISC 名录即账号",
      "打开平台入口 → 自动跳统一权限（ISC）登录页 → 输入账号口令（统一口令 Cqep.1234）→ 直接进入本人 DSH 工作台；"
      "ISC 新增活跃人员同步即自动可登，停用或标删立即吊销会话并停止容器。")
fig(doc, f"{W1}/00_isc_login.png", "图1 统一权限平台登录页")

point(doc, 2, "左侧四大固定入口与组织业务应用自动挂载",
      "首屏自动进入个人默认工作空间，左侧主导航自上而下固定为「对话（新对话）→ 资料库 → 工具箱」，"
      "底部常驻「个人设置（真实姓名身份片）」；所属 ISC 组织已获授权的业务应用无需手动安装，启动即自动挂载于左侧栏。")
fig(doc, f"{W1}/01_dsh_home.png", "图2 个人 DSH 工作台首页（青衡设计系统）")

point(doc, 3, "数字员工三幕式对话体验与会话按员工分组",
      "第一幕（选人）：新对话顶部展示东八区问候语与 3×2 无框数字员工网格（公文拟稿专员 / 汇报 PPT 专家 / 资料库问答顾问 / 数据分析与图表专家 / 会议纪要与周报秘书 / 通用助手）；\n"
      "第二幕（在岗）：首轮发出后网格收起，收敛为会话头极简「专属单字头像 + 数字员工名」，助手回复附带数字员工铭牌，会话「轨迹」页签面向全员保留；\n"
      "第三幕（装备栏）：底栏提供线性图标按钮「资料库 / 技能 / 连接器」与按会话隔离的中性标签芯片（仅点击 × 移除）；左侧会话列表支持「按员工 / 按时间」分组。")

point(doc, 4, "企业资料库（720px 阅读版心、公文与 PPT 母版库及对比润色）",
      "点击左侧栏「资料库」进入双栏工作台：涵盖最近、收藏、对话产物、我的资料、全员公共「公文与 PPT 母版库」（去具体单位名，支持一键「用它起草」「复制到我的资料」「下载」）及部门/项目空间；"
      "支持 .md 与 .csv 乐观锁协同编辑、本地草稿自动保存、默认收起的右侧浮动批注与历史版本抽屉、AI 润色前后对比预览（采纳 / 放弃），"
      "以及 .docx/.xlsx/.pptx/.pdf 高清在线预览（.html 文件渲染安全下载与引用卡片，不做内联网页预览）。")

point(doc, 5, "工具箱（能力广场 + 我的工坊整页编辑器与申请上架）",
      "「能力广场」按数字员工 / 技能 / 连接器展示组织授权能力，支持乐观更新启停与 480px 详情抽屉查阅；\n"
      "「我的工坊」采用独立整页双栏防丢稿编辑器（自动生成后台唯一标识），支持编写「岗位职责说明」组装个人数字员工、上传个人技能、配置口令掩码式远程连接器，并必选共享组织范围提交「申请上架」。")
fig(doc, f"{W2}/22_toolbox.png", "图3 工具箱：能力广场与我的工坊")

point(doc, 6, "个人设置与自动登录凭据",
      "点击左下角身份片打开个人设置：含「账户」（ISC 组织岗位信息、重启工作台确认、退出登录、管理员进运营管理台）、「自动登录凭据」（加密保存本人统一认证口令，"
      "供网页自动操作在官方登录页脱敏代填，任何人无法查看原文）与「偏好设置」（精选 6 项）。")
fig(doc, f"{W2}/16_account_card.png", "图4 个人设置弹窗")

point(doc, 7, "只读「网页操作」实况面板",
      "网页自动操作按需唤醒受控浏览器（闲置 2 分钟自动销毁）；右侧栏「网页操作」只读展示每步操作日志与高亮关键帧截图（标签页隐藏自动暂停轮询）。")

point(doc, 8, "容器空闲自动回收与自恢复",
      "关闭页面且无运行中任务满 30 分钟自动停容器省资源，数据持久保留，再访问时自动拉起恢复。")

h1(doc, "二、平台管理员（运营管理台 /services/platform/ops）")
point(doc, 9, "概览",
      "首屏通过无框指标条查看在线实例、东八区今日活跃会话、待审上架单及各核心服务健康状态点，支持闲置实例一键回收。")
fig(doc, f"{W1}/08_ops_home.png", "图5 运营管理台概览")

point(doc, 10, "人员与实例",
      "分段切换人员、在线实例与资源配额（空闲回收最低 60 秒保护），固定右侧操作列支持管理员授权与强制下线。")

point(doc, 11, "能力与授权",
      "上传业务应用/数字员工/技能/连接器 .tgz 包（新上传业务应用默认无人可见，通过可搜索组织树抽屉勾选 ISC 组织子树后生效）；"
      "在「待审」分段审批员工上架申请单，支持巡检并一键封禁违规自建条目。")
fig(doc, f"{W2}/26_ops_toolbox.png", "图6 能力与授权面板")

point(doc, 12, "安全",
      "维护双网默认拒绝（Default Deny）策略下的出站白名单（IPv4 / CIDR / 域名:端口，修改后对新启动实例生效），注册服务使用不可误触关闭的一次性令牌弹窗。")

point(doc, 13, "审计",
      "按人员、数字员工、能力类型与时间区间检索会话轨迹，点击「回放」打开全屏会话阅读页查看完整工具调用与关键帧截图，支持流式导出 CSV。")

point(doc, 14, "模型",
      "左右并列展示唯一逻辑模型绑定的主用与热备模型卡片，支持二次确认一键切换主备、连通性拨测与调用流水巡检。")

if missing:
    raise SystemExit(
        f"Fail-Loud: 缺少实机浏览器截图文件，拒绝生成残缺操作手册（可通过 DSH_MANUAL_SHOTS_DIR / DSH_MANUAL_SHOTS_DIR2 指定目录）: {missing}"
    )

BASE_DOCX.parent.mkdir(parents=True, exist_ok=True)
doc.save(str(BASE_DOCX))
print("Saved:", BASE_DOCX)
