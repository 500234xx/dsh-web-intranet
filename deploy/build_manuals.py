"""生成平台底座两套正式 Word 交付手册（严格 Fail-Loud 校验截图完整性）：
1. docs/DSH平台操作手册.docx —— 与 docs/manual.md 同源（分四大独立章节，供不同同事按章试用）
2. docs/DSH平台场景接入手册.docx —— 与 docs/scenario-onboarding.md 同源（覆盖前端/后端/Skill/MCP/Preset/Playwright 全形态接入）
"""
from __future__ import annotations

import os
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

REPO = Path(__file__).resolve().parents[1]
MANUAL_DOCX = REPO / "docs" / "DSH平台操作手册.docx"
ONBOARD_DOCX = REPO / "docs" / "DSH平台场景接入手册.docx"

DEFAULT_SHOTS = "/Users/D/.gemini/antigravity/brain/f98ec4e4-2496-49ce-8fbf-16fbc5bd5991/phase2_qingheng_shots"
W1 = os.environ.get("DSH_MANUAL_SHOTS_DIR", DEFAULT_SHOTS if os.path.isdir(DEFAULT_SHOTS) else "/tmp/sup_walk")
W2 = os.environ.get("DSH_MANUAL_SHOTS_DIR2", W1)

BRAND = RGBColor(0x00, 0x6B, 0x5B)
DARK = RGBColor(0x14, 0x1A, 0x19)
GREY = RGBColor(0x66, 0x70, 0x6E)


def _zh_font(run, size=None, bold=None, color=None, mono=False):
    fname = "Menlo" if mono else "PingFang SC"
    run.font.name = fname
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color


def new_doc(title: str, sub: str) -> Document:
    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(2.4)
    sec.bottom_margin = Cm(2.4)
    sec.left_margin = Cm(2.4)
    sec.right_margin = Cm(2.4)
    st = doc.styles["Normal"]
    st.font.name = "PingFang SC"
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
    st.font.size = Pt(10.5)

    h = doc.add_paragraph()
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _zh_font(h.add_run(title), size=20, bold=True, color=DARK)

    s = doc.add_paragraph()
    s.alignment = WD_ALIGN_PARAGRAPH.CENTER
    s.paragraph_format.space_after = Pt(10)
    _zh_font(s.add_run(sub), size=10, color=GREY)
    return doc


def add_h1(doc: Document, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(16)
    p.paragraph_format.space_after = Pt(6)
    _zh_font(p.add_run(text), size=15, bold=True, color=BRAND)


def add_h2(doc: Document, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    _zh_font(p.add_run(text), size=12, bold=True, color=DARK)


def add_para(doc: Document, text: str, *, bold_prefix: str = ""):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = Pt(18)
    if bold_prefix:
        _zh_font(p.add_run(bold_prefix), size=10.5, bold=True, color=DARK)
    _zh_font(p.add_run(text), size=10.5, color=DARK)


def add_code_block(doc: Document, code_text: str):
    for line in code_text.strip("\n").splitlines():
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.6)
        p.paragraph_format.space_after = Pt(1)
        _zh_font(p.add_run(line), size=9, mono=True, color=DARK)


def add_table(doc: Document, header: list[str], rows: list[list[str]]):
    t = doc.add_table(rows=1 + len(rows), cols=len(header))
    t.style = "Table Grid"
    for j, htxt in enumerate(header):
        c = t.rows[0].cells[j]
        c.text = ""
        _zh_font(c.paragraphs[0].add_run(htxt), size=10, bold=True, color=DARK)
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            c = t.rows[i + 1].cells[j]
            c.text = ""
            _zh_font(c.paragraphs[0].add_run(str(v)), size=9.5, color=DARK)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


missing: list[str] = []


def _resolve_shot(name: str) -> str | None:
    for base in (W1, W2, "/tmp/sup_walk", "/tmp/sup_walk2"):
        cand = Path(base) / Path(name).name
        if cand.exists():
            return str(cand)
    if os.path.exists(name):
        return name
    return None


def add_fig(doc: Document, filename: str, caption: str, width=15.4):
    resolved = _resolve_shot(filename)
    if not resolved:
        missing.append(filename)
        return
    doc.add_picture(resolved, width=Cm(width))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(8)
    _zh_font(p.add_run(caption), size=9, color=GREY)


def build_platform_trial_manual():
    doc = new_doc(
        "信通千问（DSH 平台）功能介绍与分章试用操作手册",
        "面向多人分章并行试用 · 8大数字员工 / 12项技能 / 企业资料库 / 个人工坊 / 运营管理台 · 2026-11",
    )
    add_para(
        doc,
        "信通千问（DSH 平台）是内网多用户智能体办公底座。员工持统一权限（ISC）实名账号单点登录（正式入口 https://dsh.500234.cn，统一初始口令 Cqep.1234），"
        "获得相互隔离的个人工作台。本手册拆分为四个相互独立的章节，可直接按章分发给 4 位同事独立试用并收集体验反馈；智慧督办业务场景见独立《督办操作手册》。",
    )

    add_h1(doc, "导读：分章节多人并行试用分工建议表")
    add_table(doc, ["章节", "试用模块", "建议分工", "推荐登录账号（口令 Cqep.1234）", "核心功能体验看点"], [
        ["第一章", "智能对话工作台与办公生产力", "试用人 A", "liwenxin（李文鑫）/ zhouhang（周航）", "8 位预置数字员工、12 项技能与双连接器自由组合、Word/PPT/Excel 在线生成、受控网页操作与个人凭据托管"],
        ["第二章", "企业资料库与文档审阅协同", "试用人 B", "lidehui（李德辉）/ chengxiao（测跨单位隔离）", "5 类公共母版一键「用它起草」、多格式高清在线预览、Markdown/CSV 协同、AI 润色对比采纳、批注与历史版本回滚"],
        ["第三章", "工具箱：能力广场与个人工坊", "试用人 C", "shenzhenghua（沈正华）/ linjing（林静）", "浏览启停数字员工/技能/连接器、零代码自建数字员工与 .zip 技能包、掩码连接器配置、部门/单位共享上架申请"],
        ["第四章", "平台运营管理台（六大面板）", "试用人 D", "dengjunlin（邓钧霖 · 平台管理员）", "运行总览健康探测与回收、人员配额与防自锁授权、能力上架审批与组织树授权、出站白名单、全屏会话回放审计、模型热切换"],
    ])
    add_fig(doc, "00_isc_login.png", "图 0-1 统一权限（ISC）单点登录入口")

    # 第一章
    add_h1(doc, "第一章：智能对话工作台与开箱即用办公能力（供试用人 A）")
    add_para(doc, "本章聚焦日常高频办公问答、专业文档出稿与多工具协同，验证登录即用、免配底层参数的生产力体验。", bold_prefix="【章节定位】")
    add_h2(doc, "1.1 个人工作台导航与会话组织")
    add_para(doc, "登录后直达个人工作空间：左侧主导航固定为「+ 新会话 → 资料库 → 工具箱」（及所属组织已获授权的业务应用），左下角展示本人真实姓名身份卡；会话列表支持「按员工 | 按时间」分组检索，未发言空白草稿自动隐藏不重复堆叠。")
    add_fig(doc, "01_dsh_home.png", "图 1-1 个人工作台首页与数字员工选人网格")

    add_h2(doc, "1.2 八大预置专业「数字员工」开箱即用")
    add_table(doc, ["数字员工", "单字标识", "默认配备能力", "推荐试用场景与提问示例"], [
        ["公文拟稿专员", "文", "公文排版 + 资料库母版", "起草冬季机房安全检查通知，按 GB/T 9704 输出 .docx 成稿"],
        ["汇报 PPT 专家", "汇", "PPT 排版 + 资料库母版", "围绕季度建设成效生成 6 页 16:9 专项汇报 .pptx"],
        ["资料库问答顾问", "问", "资料库分块溯源检索", "检索资料库中的公文格式规范要点，逐条附原文出处"],
        ["数据分析与图表专家", "数", "Excel 建模 + 统计摘要连接器", "上传表格台账重算汇总公式，生成中文部门对比统计图"],
        ["会议纪要与周报秘书", "会", "纪要拆解 + 工作日排期连接器", "将会议讨论要点整理为《专题会议纪要》并推算里程碑日期"],
        ["制度与合同审校顾问", "审", "合同审校 + 金额大写/脱敏连接器", "核验合同金额 123456.78 元人民币大写与税额，排查风险条款"],
        ["技术方案与架构专员", "架", "可研方案 + 架构图 + 大纲诊断连接器", "编制监控模块技术实施方案、绘制泳道图并检查章节结构"],
        ["内网门户采编专员", "巡", "受控网页自动操作 + 简报凝练", "自动打开白名单内网页面巡检状态并汇总运行值班简报"],
    ])

    add_h2(doc, "1.3 十二项内置技能、双连接器装备栏与 Office 成稿归集")
    add_para(doc, "输入框底部提供「资料库 / 技能 / 连接器」三个线性按钮，支持在任意会话中按需挂载 12 项专业技能（标准公文、汇报 PPT、表格台账、会议纪要、PDF 制度比对、业务架构图、合同风险审校、信息化技术方案、周月报凝练、应急预案复盘、台账数据稽核、总结发言稿）与 2 套内置连接器（含工作日推算、公文体检、人民币大写换算、敏感信息脱敏、长文档大纲诊断、JSON/CSV 互转等 10 项工具）。生成的 .docx/.pptx/.xlsx 成稿自动归入「资料库 → 对话产物」。")

    add_h2(doc, "1.4 受控网页实况栏与左下角个人设置")
    add_para(doc, "触发网页自动操作时，右侧展开只读「网页操作」面板实时展示红框标注步骤图（闲置 2 分钟自动销毁浏览器）。点击左下角身份卡可打开设置弹窗：查看组织职务、保存单向加密的「自动登录凭据」（供官方单点登录页内核隔离代填）、切换深浅色主题与字号，以及安全重启个人工作台。")
    add_fig(doc, "16_account_card.png", "图 1-2 个人设置弹窗（账户信息、自动登录凭据与管理员运营台入口）")

    # 第二章
    add_h1(doc, "第二章：企业资料库、母版中心与文档审阅协同（供试用人 B）")
    add_para(doc, "本章聚焦多层级知识空间权限隔离、标准母版一键起草及在线文档改稿审阅闭环。", bold_prefix="【章节定位】")
    add_h2(doc, "2.1 四层资料空间与五份预置公共母版")
    add_para(doc, "点击左侧「资料库」，空间划分为「最近与收藏」「我的资料」「对话产物」「公文与 PPT 母版库（全员共享只读）」及「团队空间（含本部门空间与自建项目空间）」。公共母版库内置《标准公文母版（GB-T-9704）.docx》《专题工作会议纪要标准母版.docx》《专项工作汇报母版.pptx》《重点项目里程碑与预算执行跟踪母版.xlsx》与《公文行文与专项汇报材料编写规范要点.md》。")
    add_h2(doc, "2.2 「用它起草」、多格式免下载预览与全文检索")
    add_para(doc, "在母版行点击「用它起草」即可一键跳回对话并自动挂载该母版引用；点击「复制到我的资料」可生成个人可编辑副本。支持上传并高清在线预览 .docx/.xlsx/.pptx/.pdf 文档（.html 渲染安全下载引用卡片），顶部搜索框支持跨空间全文分块检索。")
    add_fig(doc, "07_lib_template_workspace.png", "图 2-1 企业资料库阅读协同与母版空间工作台")

    add_h2(doc, "2.3 在线协同编辑、AI 对比润色、划词批注与历史版本回滚")
    add_para(doc, "在线编辑 .md 文档或 .csv 表格时具备自动本地草稿保护与并发版本校验；点击「智能润色」并列呈现「原文 vs 建议稿」，确认采纳后方才替换；右上角支持展开「文档批注」与「版本历史」抽屉，支持一键恢复至任意历史版本。")

    # 第三章
    add_h1(doc, "第三章：工具箱 —— 能力广场与个人工坊定制（供试用人 C）")
    add_para(doc, "本章聚焦业务人员自助装配数字员工、沉淀团队技能包、安全接入外部接口并申请组织共享的零代码定制链路。", bold_prefix="【章节定位】")
    add_h2(doc, "3.1 能力广场：分类筛选、详情抽屉与秒级热启停")
    add_para(doc, "进入「工具箱 → 能力广场」，按「数字员工 | 技能 | 连接器」浏览本组织可见能力，点击卡片查阅包含的技能与工具明细，切换开关无需重启即刻在对话侧生效。")
    add_fig(doc, "22_toolbox.png", "图 3-1 工具箱：能力广场与我的工坊入口")

    add_h2(doc, "3.2 我的工坊：整页双栏编辑器定制数字员工、技能与连接器")
    add_para(doc, "切换到「我的工坊」，点击「+ 新建数字员工 / 新建技能 / 接入连接器」进入整页双栏防丢稿编辑器：\n"
             "· 自建数字员工：配置单字头像、头衔、勾选配套技能与连接器、按需开启网页自动操作，在右侧编写岗位职责说明并保存即刻可用；\n"
             "· 自建技能包：支持在线编写或拖拽上传包含说明与脚本的 .zip / .md 包，二次改字保留包内脚本；\n"
             "· 接入连接器：登记白名单内 HTTP 连接器地址与鉴权请求头（保存后密钥单向掩码隐藏）；\n"
             "· 申请上架：点击右上角「申请上架」选择「本部门可见」或「本单位可见」提交管理员审批。")
    add_fig(doc, "22b_workshop_fullpage_editor.png", "图 3-2 我的工坊整页双栏编辑器")

    # 第四章
    add_h1(doc, "第四章：平台运营管理台（供试用人 D / 管理员）")
    add_para(doc, "本章供平台管理员（dengjunlin）全面核验基础设施监控、组织级权限治理、网络出口安全、合规回放审计与大模型网关高可用。", bold_prefix="【章节定位】")
    add_h2(doc, "4.1 运行总览、账号实例配额与防自锁保护")
    add_para(doc, "从个人设置「账户 → 运营管理台」进入 /services/platform/ops：「运行总览」展示活跃实例、会话指标与 7 大核心服务健康点，支持一键回收闲置实例与登记后端业务服务；「账号与实例」支持查看 ISC 同步名录、授予/撤销管理员角色（内置禁止撤销本人管理员权限的防自锁保护）、强制停实例及修改 CPU/内存/空闲回收配额。")
    add_fig(doc, "08_ops_home.png", "图 4-1 运营管理台：运行总览与全组件健康监控")

    add_h2(doc, "4.2 能力与授权、网络白名单、全屏会话回放审计与模型主备热切")
    add_para(doc, "· 能力与授权：支持上传 .tgz 能力包，通过可搜索的 ISC 四级组织树抽屉精确勾选可见单位/部门，并在「待审申请」页签审批员工工坊上架单；\n"
             "· 网络与凭据：维护容器默认拒绝策略下的精确 IP/CIDR/域名端口白名单，并对违规个人工坊条目执行一键封禁；\n"
             "· 行为审计：按账号、动作类型过滤会话与事件流水，点击「回放」打开全屏阅读器对照审阅对话轨迹、工具调用详情与网页操作关键帧大图，支持导出 CSV；\n"
             "· 模型与网关：并列展示唯一逻辑模型绑定的主用与热备模型卡片，支持真发连通性拨测与二次确认一键主备热切换。")
    add_fig(doc, "26_ops_toolbox.png", "图 4-2 运营管理台：能力目录与 ISC 组织树授权治理")

    MANUAL_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(MANUAL_DOCX))
    print("Saved:", MANUAL_DOCX)


def build_scenario_onboarding_manual():
    doc = new_doc(
        "信通千问（DSH 平台）业务场景与扩展能力接入手册",
        "覆盖独立前端应用 / 后端服务 / Skill 技能包 / MCP 连接器 / 数字员工 / 受控 Playwright 全形态规范 · 2026-11",
    )
    add_para(
        doc,
        "本手册面向基于「信通千问」底座扩展垂直业务场景（如智慧督办、知识工程、运检助手、合规审校等）的研发与实施团队。"
        "平台底座严守通用边界，不含任何具体业务代码；一切业务场景与办公能力均通过本手册定义的六类标准形态开发、打包、配置白名单并按 ISC 组织树灰度挂载。",
    )

    add_h1(doc, "一、六类标准接入形态与选型矩阵")
    add_table(doc, ["接入形态", "适用诉求", "呈现入口", "权限与安全机制"], [
        ["1. 前端业务应用 (App Plugin)", "专属多页签 GUI、复杂表单抽屉、图表驾驶舱", "左侧一级主导航栏自动平铺挂载", "/ops 按 ISC 组织树授权 + 青衡 @dsh-web/ui 设计系统"],
        ["2. 独立业务后端 (Scenario Service)", "独立业务表、审批流转引擎、定时任务与报表导出", "同源暴露于 /services/<name>/*", "复用 dsh-platform-session Cookie + 只读消费底座名录 API"],
        ["3. 专业技能包 (Skill)", "行业制度规范、公文体例、Python/Office 自动化脚本", "对话底部「技能」菜单 / 数字员工装备", "SKILL.md + scripts/ (.zip 或 .tgz)，工坊或 /ops 分发"],
        ["4. 受控连接器 (MCP Server)", "实时查询业务库、确定性精算、桥接内网微服务 API", "对话底部「连接器」菜单 / 数字员工装备", "JSON-RPC 2.0 streamable-http + 出站白名单 + 掩码密钥头"],
        ["5. 数字员工预设 (Agent Preset)", "按岗位固化职责说明、引导语、技能与连接器组合", "新会话首屏网格 + 左栏按员工分组", "0 秒热注册生效 + 部门/单位级审批共享"],
        ["6. 受控网页自动化 (Playwright)", "对接暂无 API 的存量内网 Web 系统巡检、填报与摘编", "对话右侧只读「网页操作」实况栏", "8931 安全门面 + 白名单拦截 + ISC 凭据内核零明文代填 + 红框审计"],
    ])

    add_h1(doc, "二、前端业务应用插件（App Plugin）开发契约")
    add_para(doc, "1. 目录规范：包根包含 package.json（声明 dsh.kind='plugin'、dsh.appKind='business-app'、dsh.bundle.patch='./cordis.patch.yml'、dsh.client.entry='./lib/client.js'）、cordis.patch.yml、host.js 与 lib/client.js。\n"
             "2. 浏览器端编译铁律：使用 esbuild 将 React 组件与 @dsh-web/ui 编译后包裹进 window.__ModuleLoader__.load({ id, factory }) 工厂函数，外部依赖声明于 dsh.client.inject。\n"
             "3. 共享会话请求：统一使用 @dsh-web/ui 的 platformFetch('/services/<name>', '/api/...')，内置全局单飞 warmSession 自动完成同源会话校验，杜绝多插件并发 OAuth 竞争。\n"
             "4. 宿主侧令牌卫生（Token Hygiene）：实例启动时已剥离 process.env.JUPYTERHUB_API_TOKEN 环境变量，host.js 代理侧栏待办角标时须从 globalThis[Symbol.for('dsh.hostHubToken')] 读取安全内存令牌。")

    add_h1(doc, "三、独立业务后端服务接入契约")
    add_para(doc, "1. 编排与注册：场景仓提供独立 compose.yml 接入 internal 网络，暴露 /healthz 健康探针，并通过 DSH_SEED_SERVICES 或 /ops 界面注册服务令牌，双前缀挂载根路径与 /services/<name>。\n"
             "2. 身份与组织权威：浏览器读写接口验签 dsh-platform-session Cookie；实例只读角标接口向 Hub 核验 token，写操作对实例通道一律返回 403。严禁直连底座表 SQL，统一调底座只读接口 GET /api/idp/directory 与 /api/idp/user_groups/{u} 同步 ISC 组织与人员。\n"
             "3. 数据库与大模型网关：共用 PostgreSQL 时必须加专属表前缀（如 sup_*）与独立 Alembic 版本表；AI 能力直连 DSH_LLM_GATEWAY_URL（模型名 dsh-default），异常时响亮报错并提供前端重试，严禁硬编码假模板兜底。")

    add_h1(doc, "四、专业技能包（Skills）开发与投放")
    add_para(doc, "技能包以 SKILL.md 为核心（顶部含 name、description 的 YAML Frontmatter，正文写明步骤准则、输入输出表头及容器内 office_render / office_recalculate / Python 脚本调用指令）。复杂技能可将 SKILL.md、scripts/ 脚本与 resources/ 模板打包为 .zip 在「我的工坊」直接上传测试并申请部门/单位共享，或打成 dsh.kind='skill' 的 .tgz 包由管理员在 /ops 全局发布。")

    add_h1(doc, "五、连接器服务（MCP streamable-http）开发与安全放行")
    add_para(doc, "连接器暴露标准 JSON-RPC 2.0 POST 端点，实现 initialize、notifications/initialized（202）、tools/list 与 tools/call 四类方法。接入外部内网主机时，须先在 /ops「网络与凭据 → 容器出站白名单」放行目标 IP/域名与端口；需要识别当前提问员工身份时在 headers 配置 'Authorization': 'token ${JUPYTERHUB_API_TOKEN}'，需要固定第三方密钥时通过工坊或目录单向掩码请求头注入。")
    add_code_block(doc, """# MCP tools/call 标准响应结构示例
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "content": [{"type": "text", "text": "{\\"status\\": \\"ok\\", \\"items\\": [...]}"}],
    "isError": false
  }
}""")

    add_h1(doc, "六、数字员工预设（Preset）与受控 Playwright 网页自动化集成")
    add_para(doc, "1. 数字员工预设：通过 dsh.kind='preset' 配置单字头像（avatarChar）、头衔（roleTitle）、岗位职责说明（systemPrompt）、默认挂载的 skills 与 mcps 数组及 playwright 布尔开关。\n"
             "2. 存量 Web 系统自动化四步接入：① 在 /ops 出站白名单登记目标内网系统域名与端口；② 引导用户在「个人设置 → 自动登录凭据」加密保存本人认证口令（命中官方单点登录页时由 8931 安全门面在 CDP 内核自动代填，明文零进上下文与截图）；③ 在数字员工开启网页自动操作并配套编写页面导航 Skill；④ 运行中在对话右侧「网页操作」栏查看实时红框步骤图，在 /ops「行为审计」全屏回放核查合规留痕。")

    add_h1(doc, "七、打包发布、组织灰度授权与上线十项验收清单")
    add_para(doc, "投产前逐项核验：① 底座仓库零业务代码污染；② 前端通过 ui-lint.mjs 零违规；③ host.js 遵循 Symbol.for('dsh.hostHubToken') 令牌卫生且实例写通道 403；④ /ops 勾选目标 ISC 组织子树后跨单位账号严格 403 隔离；⑤ 冷启动与切号会话零竞争；⑥ 模型异常响亮报错可重试；⑦ 嵌套浮层与 Escape 键逐层安全关闭；⑧ 出站白名单最小化精确放行；⑨ /healthz 在运营台健康墙绿灯正常；⑩ 单元测试与实机浏览器全链路验证通过。")

    ONBOARD_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(ONBOARD_DOCX))
    print("Saved:", ONBOARD_DOCX)


if __name__ == "__main__":
    build_platform_trial_manual()
    build_scenario_onboarding_manual()
    if missing:
        raise SystemExit(
            f"Fail-Loud: 缺少实机浏览器截图文件，拒绝生成残缺操作手册（可通过 DSH_MANUAL_SHOTS_DIR 指定目录）: {missing}"
        )
