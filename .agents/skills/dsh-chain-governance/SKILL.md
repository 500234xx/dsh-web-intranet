---
name: dsh-chain-governance
description: "渝电小信（dsh-web-intranet）七大端到端架构与治理链路维护规约、四级复用核查清单与跨仓触点巡检手册。凡修改品牌/主题、认证准入与热实例、模型路由三池、原生语音/会议纪要/资料库与文档表面、独立场景 .tgz 装载、工具箱/服务中心/离线源或只读轨迹巡检/围栏/备份时必须先阅读本技能并运行 R7 门禁。"
---

# 渝电小信七大端到端架构链路与长期治理规约（`dsh-chain-governance`）

本技能是 `dsh-web-intranet`（「渝电小信」内网多用户智能体平台底座）跨模块演进与防漂移审查的操作规程，直接对齐 [`docs/architecture.md`](../../../docs/architecture.md) 第三节「全平台七大端到端业务与治理链路」与 [`docs/specs/platform.md`](../../../docs/specs/platform.md)。

当你的任务触及以下任一领域时，**必须在改码前对照本技能清点全链路触点，并在交付前跑通 `R7` 自动化巡检**：
1. 品牌标识、浅/深双色主题、产品名称或 `/ops` 导航命名；
2. ISC / 本地认证、一步建号设密与准入、实例配额或热实例预热拉起；
3. 模型节点库、`/v1` 探测测速、极速/思考/视觉三池分流或 System-One 快速决策绑定；
4. 原生语音转文字（`conversation.input.activity`）、统一「工具箱 ›」右缘浮层直达的「会议纪要」工作台、个人资料库（含透明索引详情抽屉）或 Univer / `doc-service` 文档表面；
5. 纯底座与外部独立业务场景 `.tgz` 解耦装载边界；
6. 工具箱三栏、我的工坊、Scalar 开放接口手册或离线软件源；
7. 问题反馈工单、跨实例原生轨迹只读巡检、安全围栏或逻辑备份迁移。

---

## 一、全平台七大端到端架构链路触点地图

### 链路 1：品牌视觉、主题与导航
- **端到端路径**：`/ops` 系统与公告设置（`product_name` / `announcement`）→ `GET /services/platform/api/public/config` → Hub 门户 6 模板（`deploy/hub/templates/*.html`）/ 平台 `403` 与未准入页（`deploy/platform/app/main.py`）/ 运营管理台 `/services/platform/ops`（`deploy/platform/app/ops_ui/`）/ 服务中心 `/services/platform/api-docs`（`deploy/platform/app/service_center.py`）/ 工作台 `dsh-web-branding` + `dsh-web-nav` / 独立业务场景顶栏。
- **硬契约与不变式**：
  - `deploy/platform/app/ops_ui/brand-logo.png` 与 `deploy/platform/assets/brand-logo.png` 必须字节级 100% 一致，严禁回退为已退役的 `9230` 字节旧 `CQ` 图标；静态引用统一携带缓存破坏参数。
  - 修改 `product_name` 后，页面标题 `document.title`、顶栏品牌名、Logo `alt` 属性与逻辑模型文案全端动态同步，严禁残留 `渝电光明`、`信通千问` 等历史品牌词。
  - 浅/深双色主题通过 `localStorage`（`dsh.ops.theme` / `dsh-theme`）与 `prefers-color-scheme` 跨工作台、`/ops`、Hub 门户及 Scalar 服务中心实时同步。
  - `/services/platform/ops` 全站统一命名 **「运营管理台」**；子页签哈希（`#operations/models`、`#monitoring/audit`、`#foundation/users` 等）刷新与前进后退保持不丢。

### 链路 2：认证准入与热实例秒进
- **端到端路径**：国网 ISC（OAuth2 / CAS 3.0）或模拟 ISC / 本地认证 → Hub 准入核验 → `/ops → 基础管控 → 用户与权限及实例配额`（`users.js` + `foundation_http.py` 按人员准入、一步设密直通认证源、Excel 预检与正式导入、`0ms` 缓存驱逐）→ `guardian` 热实例预热池 → `deploy/instance/start.sh` Golden Profile 秒级拉起。
- **硬契约与不变式**：
  - **平台数据库零口令留存**：`platform-db`（含 `isc_users.raw` 与 `action_log`）严禁存储任何明文或密文业务登录口令；`mock_isc` 与 `local` 模式下口令仅在请求内存中直通认证源并立即擦除。
  - 零组织树强依赖鉴权；单实例默认内存配额 `4g`，空闲自动休眠默认 `1440` 分钟（`24` 小时）。

### 链路 3：统一资源接入、三页签逻辑档位编排（标准 `reasoning_effort`）与原生 Jev 快判
- **端到端路径**：`/ops → 服务与模型` & `路由与编排`（`external.js` + `models.js` + `main.py`：① 服务与模型采用「大模型服务 | HTTP 服务与基础引擎」双页签：大模型 5 要素接入［名称、model 编码、OpenAI/Anthropic 协议、免鉴权/Bearer/自定义头、1~N 全量实例地址含权重与可选独立 Key、可选上下文窗口］且全量地址直探不测 `/models`，`LLM_MODELS` 初始种子 100% 在线可编辑与带墓碑删除［至少保留 1 节点］；HTTP 服务与基础引擎 4 要素接入并保留分类管理，`vision` 支持独立 OCR 或直用对话档位，配青衡原生单层调试抽屉［模型对话调试 / 原生 Jev `/v1/systemone` 双栏纯 JSON 调试 / 原生 HTTP 调试］与一键「转 MCP」 → ② 路由与编排收敛为 **3 页签**「逻辑档位与前置路由 | 在线对话与 A/B 沙箱 | 外部调用密钥」，由单一逻辑档位抽屉编排 CRUD/排序、通用标准 `reasoning_effort`、`extra_body` JSON、`ptc_enabled`、`visible_in_chat` 并消费原生 System-One `noul` 概率前置升档及全局网关超时熔断）→ 实例本机回环 `127.0.0.1:18935/api/open/v1/llm/v1` → `open_gateway`（含 400 自动剥离 `reasoning_effort` 重试）+ `model-gateway`（LiteLLM）→ 工作台动态档位胶囊与场景模型选择器。
- **硬契约与不变式**：
  - `_DEFAULT_MODEL_TIERS` 出厂种子包含 `dsh-fast`、`dsh-default` 两个默认对话档位模板（所有对话档位在 `admin-patch.mjs` 原生声明 `["text", "image"]` 多模态输入）；运行时修改 `model_tiers` 须保证至少保留 1 个启用且绑定节点的默认对话档位。
  - `resolve_exact_llm_target_url` 与 `_normalize_model_api_base` 对完整接口地址做到所填即所发（不额外拼接路径或强依赖 `/models`），支持每实例独立 `api_key` 同步至 LiteLLM；无 `api_key` 且采用自定义 Header / 免鉴权模式时绝不发送伪造 `Bearer` 头。

### 链路 4：原生语音、会议纪要、资料库与文档表面
- **端到端路径**：
  - ① **对话框右下角原生语音转文字**：直接复用 `@deepseek-ai/dsh` 原生实验包（`conversation.input.activity` 声波条 + Lexical 版本化草稿插入）与 `dsh-web-speech.mjs` 对接 `/api/open/v1/speech/v1/audio/transcriptions`；
  - ② **「会议纪要」独立工作台（左侧「工具箱 ›」右缘浮层直达并支持星标钉选）**：`MeetingWorkbenchPage` 30s 分片防丢录音/上传长音频 → 声纹分离转写与通讯录实名映射 → 单一通用标准纪要格式直出 `.docx` 纪要与 `.xlsx` 待办台账（底栏不设重复入口）；
  - ③ **个人多级资料库、透明三层索引抽屉与 `<DocumentSurface />`**：全链路 `DSH_DOC_MAX_FILE_MB=200`（`200MB`）流式上传 + 7 天 `.trash/` 回收站 + 可点击查看 L1 摘要/章节树/L2 切片的透明索引详情抽屉 + Univer 0.6.2 / `doc-service` 统一渲染。
- **硬契约与不变式**：
  - 对话短语音 100% 复用宿主原生槽位，严禁自造聊天框 DOM 注入麦克风轮子或残留“单一「语音」入口”旧文案。
  - **文档格式能力边界**：仅 `.docx / .xlsx / .csv / .tsv / .univer` 默认直进 Univer 0.6.2 在线编辑并自动回存；`.pptx / .pdf / .ofd` 及旧版 `.doc / .xls / .ppt` 统一走 `doc-service` 高清逐页版式只读预览（旧版 `.doc / .xls` 可一键转新版后编辑），**严禁在任何清单、帮助或手册中宣称 `.pptx / PPT` 支持 Univer 在线编辑**。

### 链路 5：纯底座、独立场景 `.tgz` 热参数与开放标准 MCP / Skill 接入
- **端到端路径**：
  - ① 独立业务场景仓库（一场景一独立仓）→ `/api/admin/catalog/preflight` 八项沙箱预检 → `catalog.py` 拆包发布 Verdaccio + 分库 `dsh_app_<id>` + `guardian` 托管容器（`:32200~32299`，单令牌 `DSH_SERVICE_TOKEN` 同时直通 `/api/open/v1` 与 `/api/open/v1/llm/v1`，支持 `/ops → 能力目录` 在线配置默认模型档位、配额、`proxy_timeout_sec`［默认 `300s` 流式反代］与掩码环境变量并在 `<1s` 免重打包热重载）→ 实例 `fulfill-plugins.sh` 与 `hotAppsManager` 热装载；员工亦可在工具箱上传个人 `.tgz` 经 8 项预检后私有自用并一键 `申请上架`；
  - ② `/ops → 能力目录` 与员工工坊统一标准接入（`技能` 100% 兼容 `agentskills.io` 完整 YAML frontmatter 与 `scripts/`/`references/`/`assets/` 多目录；`MCP 连接器` 100% 遵循 MCP `2025-03-26`，支持 `Streamable HTTP` / 真实 `SSE` / 隔离容器 `stdio`、多服务 `mcpServers` JSON 导入导出、实时 `Tools / Resources / Prompts` Inspector 与 `HTTP 接口转 MCP`）与 `/ops → 服务与模型 → HTTP 服务与基础引擎`（4 要素极简接入 + 一键「转 MCP」+ 原生 HTTP/Jev 调试抽屉，独立全屏 `/api-docs` 保留 Scalar 接口手册）。
- **硬契约与不变式**：
  - **纯底座边界红线**：`dsh-web-intranet` 运行时代码（`deploy/platform/app`、`deploy/instance/plugins/*/src` 等）严禁硬编码任何垂直业务场景名称、路由、表结构或种子数据。

### 链路 6：工具箱单层五分类、工坊、服务中心与离线源
- **端到端路径**：工作台「工具箱」（单层五分类：`业务应用` | `数字员工` | `技能` | `MCP 连接器` | `工作台插件`，五类全面融合自建/上传与申请上架及底部折叠基础组件，右上角收纳 `开发者中心［开放接口手册 / 内网离线软件源 / 扩展包离线自测与脚手架］`）↔ 旁路视频/手册侧挂卷 `dsh-catalog-media` ↔ 离线 Scalar 服务中心 `/services/platform/api-docs` ↔ `pypi + verdaccio` ↔ `/ops → 基础管控 → 离线软件源与数据备份`。
- **硬契约与不变式**：
  - 严禁出现已退役的 `能力广场`、`应用与能力中心`、`长文大纲侧栏` 或暴露底层框架内部术语 `Cordis`。

### 链路 7：反馈工单、只读轨迹巡检、围栏与备份
- **端到端路径**：工作台一键问题反馈（绑定 `session_id`）→ `/ops → 运维监控`（`用户反馈与诊断` / `安全围栏策略` / `统一审计日志`）→ 新标签页 `#inspect_session` 跨实例原生轨迹只读巡检（`front-proxy.cjs` 服务端 `403` 只读护栏 + `admin_inspect_instance` 审计留痕）→ `dshctl.sh doctor / export / import`。
- **硬契约与不变式**：
  - 非 `platform-admin` 越权访问 `/api/admin/*` 或他人 `/user/<other>/` 一律 `403`；管理员跨实例巡检严禁放开任何写删、终端或受控浏览器操作。

---

## 二、四级复用优先级核查清单（改码前必查）

每次新增或调整功能前，按以下顺序逐级核验，严禁跳级从 0 造轮子：

1. **① 原生宿主与底座共享包优先**：
   - `@deepseek-ai/dsh` 是否有现成 Slot、命令面板扩展点或内置实验包（如原生语音输入、原生会话轨迹渲染）？
   - `@dsh-web/ui`（青衡 2.0 `tokens.css` / `qingheng.css` / `<DocumentSurface />`）是否有现成样式类（`.q-btn`、`.q-notice`、`.q-metric--static`）与通用组件？
2. **② 社区与公网开放标准优先**：
   - 扩展包是否 100% 遵循标准 `.tgz`（`package.json` / `cordis.patch.yml`）、`SKILL.md`、MCP JSON-RPC、OpenAI `/v1/*` 与 OpenAPI 3.1，零私有必填字段篡改？
   - 展陈视频、手册、归口单位与人员授权是否全部走平台控制面旁路侧挂？
3. **③ 成熟离线开源组件优先**：
   - 模型路由复用 LiteLLM、文档直编复用 Univer 0.6.2、版式转换复用 LibreOffice + OFDRW、网页受控自动化复用 Playwright MCP，且所有静态资产、字库与权重 100% 离线自包含（零公网 CDN 依赖）。
4. **④ 平台内部公共能力同源自复用**：
   - 身份目录统一读 `/api/idp/directory`，多模态与智能体会话统一走 `/api/open/v1/*`，审计统一写 `AuditLog`，手册 `.md` 与 `.docx` 统一从单一事实源脚本构建。

---

## 三、跨模块与跨仓变更触点检查表

- [ ] **改了品牌名 / Logo / 主题令牌**：同步核查 `ops_ui/`、`platform/assets/brand-logo.png`、`main.py` `403` 页、`service_center.py`、`deploy/hub/templates/*.html`（注意 `oauth_fragment_callback.html` 保持单 `<script>` 纯 ES5 契约）。
- [ ] **改了 `/ops` 页签名称 / 配额默认值 / 能力描述**：同步更新 `deploy/platform/app/help_kb.py`、`docs/user-manual.md`、`docs/admin-manual.md`、`docs/scenario-onboarding.md`、`docs/deployment.md`，并重跑四套分角色手册生成脚本同步 `.docx`。
- [ ] **改了内置插件或新增扩展包**：同步核对 `deploy/plugins-manifest.json` 与 `docs/agents/customization.md` 第五/六节（`P-CHECK-1` ~ `P-CHECK-6`）。
- [ ] **涉及业务场景需求**：确认业务代码落在独立业务仓，底座仓仅提供通用开放接口与标准装载契约，零业务名词残留。

---

## 四、验收与门禁运行手册（Runbook）

在提交代码前，依次在仓库根目录执行以下验证命令并确认全部零报错：

```bash
# 1. 七大链路跨模块不变量专项巡检（或直接跑下方 repo-check --strict）
python .agents/skills/dsh-chain-governance/scripts/audit_chains.py

# 2. 文档、清单与七大链路一致性严格门禁（R1 ~ R7）
python tools/repo-check.py --strict

# 3. 青衡 2.0 UI 静态合规扫描 + JS/JSX 语义与 14 个 Cordis 宿主严格挂载门禁
node tools/ui-lint.mjs deploy/platform/app/ops_ui
node tools/ui-lint.mjs deploy/hub/templates
node tools/js-check.mjs --strict

# 4. 若修改了 help_kb.py / 四本分角色手册源稿，同步重建 .docx
python tools/build_user_manual.py
python tools/build_admin_manual.py
python tools/build_scenario_onboarding.py
python tools/build_deployment_manual.py --docx-only

# 5. 仓内日常统一严格快检门禁（含 ruff + ui-lint + js-check + repo-check + 单测；发版走 cd deploy && ./dshctl.sh rollout）
python tools/verify.py fast --strict
```
