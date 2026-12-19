# dsh-web-intranet

内网多用户智能体平台底座（「渝电小信」）：统一身份（ISC_SSO）、以用户为中心的极简人员与 Excel 授权、每用户独立隔离 DSH 容器（Golden Profile 秒级拉起）、配置化极速/思考模型路由池与 System-One 快速决策网关、个人多级层级资料库（含防误删回收站）、工具箱旁路展陈分发、受控浏览器（登录页暂停交互手登）、五子栈解耦集群与管理员原生轨迹只读巡检审计。**本仓严守纯底座边界，不含任何业务场景代码与测试**（如 `../dsh-supervision`、`../dsh-audit-plugin` 一场景一独立仓，经底座标准机制挂载）。

## 6 条底座不变式

1. **纯底座边界**：绝不把垂直业务场景代码、测试、术语或专属文案混入本仓（如 `../dsh-supervision`、`../dsh-audit-plugin` 一场景一独立仓）；对外仅承诺 `GET /api/idp/directory`、`/api/open/v1/*` 开放公共能力网关与 `.tgz` 业务应用装载契约。
2. **先立全貌（AOCI 优先）、先对齐落档、后编码，源头直改禁补丁**：凡开新会话或经历上下文压缩，动手前必须先走 AOCI 仓库全貌认知（随仓 `.agents/plugins/aoci/` 挂载 `aoci_rules` → `aoci_overview`，收尾跑 `aoci_maintain`；未挂载时先核查 `aoci status` 并参阅 `aoci.meta.txt`/`aoci.code.txt` 与唯一事实文档）；改动核心链路或第三方插件前必须先通读其完整配置矩阵与业内成熟实践，排查冲突与死配置后一次性成体系重构，边界不清先对齐落档再写码，严禁局部打补丁、双轨兼容或静默假兜底（见 `docs/agents/engineering.md`）。
3. **复用优先（禁从 0 造轮子）、上游零手术定制与插件防撞车硬门禁**：优先复用 `@deepseek-ai/dsh` 原生接缝、共享 `@dsh-web/ui`、内网软件源黄金包及 GitHub 成熟离线开源项目（如 LiteLLM、Univer、Playwright MCP、LibreOffice/7-Zip、`PyMuPDF`/`pdfplumber` 等），底座仅做鉴权、路由调度、配额与审计薄封装，严禁从 0 自研编辑器、底层解析器或协议轮子；对 `@deepseek-ai/dsh` 仅允许一对一替换 / `disabled` 减法 / `insert` 增量，严禁修改 `node_modules` 产物；凡引入、升级或调整插件必须逐条通过 **「插件准入与防撞车六维审查规约（`P-CHECK-1` ~ `P-CHECK-6`）」**（唯一能力域、槽位/浮层/品牌正交、JupyterHub 子路径与 WSS、AI 工具/技能/预设零矛盾、100% 纯离线零公网、清单结构化登记与门禁校验，见 `docs/agents/customization.md` 第六节与 `deploy/plugins-manifest.json`）。
4. **统一语义层、零硬编码可运营化与企业级交互质感（禁阉割、禁“每行一条”文本框、禁摊开解释长句）**：不论桌面版、Web 版、独立业务应用页面还是各数字员工（Preset）对话入口，概念命名、工作空间目录结构、工具契约与交付物组织必须共享同一套平实自然的中文业务语义层（去生造词、去累赘黑话）；**包括「办公助手（`standard`）」、逻辑模型档位、前置路由、平台标准能力槽、外部服务转插件及托管应用参数在内的全部内置默认资产一律数据化落库并在 `/ops` 在线可配热生效，严禁写死在源码中**；管理台与工坊的多条目/键值对录入**一律采用结构化可编辑表格或选择器**（严禁“每行一条/逗号分隔”裸 `<textarea>`），补充解释一律收纳进标题或字段旁的 **`?` 悬浮/点击帮助气泡**（严禁在页面直接摊开长句说明），所有搜索与内联输入须守护 DOM 焦点与中文输入法 `isComposing` 零打断；底层真实文件与原生轨迹完整保留且开放可达，通过原子写入、乐观锁、结构校验、单任务故障隔离与索引自愈提升系统健壮性。
5. **安全与隔离红线**：未获准入账号双层 `403` 零唤醒；非 `platform-admin` 调 `/api/admin/*` 或跨人访问 `/user/<other>/` 一律 `403`（`platform-admin` 跨实例仅限 `front-proxy` 服务端只读护栏下的原生轨迹巡检并记 `admin_inspect_instance` 审计）；平台数据库与 API 零业务口令留存；受控浏览器硬阻断反控 `/ops` 与 `/hub/admin`；容器 `OUTPUT DROP` 与跨用户隔离。
6. **自动三步收尾硬门禁、全场景真实浏览器 E2E 铁律、未验证边界声明与部署手册/实况闭环同步**：每次交付前无需用户手动催促，自动依次完成 **① 机器硬门禁 `python tools/verify.py fast --strict`**（含 `js-check` 拦截 `no-undef`/TDZ/Hooks 违规与 14 个 Cordis 宿主严格 `inject` 挂载冒烟，附原始输出）→ **② 独立盲审**（改动 `>=3` 个文件或新增/重构功能时，自动按 `code-review` / `openspec-verify-change` 派独立只读 Subagent 审 `git diff` 与六维洁净度）→ **③ 确定性发版与全场景真实浏览器 E2E 实测（严禁只跑单测或后台脚本替代验收）**（发版统一走 `./dshctl.sh rollout` 自动优雅回收旧镜像在线用户容器；凡涉及界面、交互、权限或工作流改动，必须驱动真实浏览器覆盖本次**全部改动功能点与各类边界/状态场景**［正常/异常/空态/开关切换/角色分流/真实提交与下载闭环］，确认 `0 console error`、`0 pageerror` 与 `0` 非预期 `4xx/5xx`）；真环境客观不可达范围必须如实声明；**④ 部署手册与现场实况闭环同步（严禁只留本地脱节）**：凡发版或变更部署/升级步骤、端口段、角色包或 `/ops` 升级后必配动作，必须在打包前同步更新 `docs/deployment.md` 与 `docs/渝电小信-部署升级与跨节点运维手册.docx` 并直接推送入库，不得只留本地临时文档；运维/升级指导前必先查阅现场部署实况台账；且每次发版后或后续会话发现用户已部署但未回传现场最新部署情况时，**必须主动提醒用户同步部署情况**并立即回写台账与仓内部署手册（公共仓严禁落盘明文密钥/口令，见 `docs/agents/review.md`）。

## ADR 0006 已退役黑名单（严禁复活）

- `onlyoffice/documentserver` 容器与 `/api/onlyoffice/*` 路由
- 团队/部门共享知识库空间（`sp-platform-help`、空间协作者、文档批注、`/ops` 原「知识与模板治理」模块）
- 口令凭据保险箱（`/api/me/vault/*`、`/api/instance/vault/autofill`、`DSH_VAULT_GATE_KEY`、设置页「自动登录凭据」）
- 平台自研资料库页内简易编辑器（`DocumentPage` / `RichMarkdownEditor` / `SpreadsheetEditor`）及 `deploy/plugins-manifest.json` `retired_builtin_ids` 中全部已退役插件与空壳专员
- `/home/dsh/工作空间` 下 `YYYY-MM` 月度目录、`preset-platform-guide`、外观「跟随系统（`system`）」、`/hub/api/user` 与 `redirect: 'manual'` 旧看门狗口径

## 仓内验证与运维命令

- 日常快检门禁（必跑）：`python tools/verify.py fast --strict`（含 `ruff` / `ui-lint` / `js-check` 静态语义与 Cordis 宿主挂载冒烟 / `ui-build-freshness` / `repo-check R1–R8` 与 `openspec validate` / `shell-syntax` / `compose-config` / 全量单测）
- JS/JSX 语义与 Cordis 严格宿主单跑：`node tools/js-check.mjs --strict`
- OpenSpec 规格强校验：`openspec validate --all --strict --no-interactive`（归档校验证明加 `--archived`）
- 真实 PostgreSQL 16 迁移演练：`python tools/verify.py pg`
- 仓内文档防漂移巡检：`python tools/repo-check.py`（加 `--strict` 严检 `.docx` 同步）
- 冒烟 / 全量 E2E：`python tools/verify.py smoke` / `python tools/verify.py e2e`
- 起栈、一键滚动发版（自动优雅回收旧镜像用户容器）与无损迁移：`cd deploy && cp .env.example .env && ./dshctl.sh up all`；`./dshctl.sh rollout [--recycle-all] [--prewarm u1,u2]`；`./dshctl.sh export` / `import`

## 文档唯一事实索引与双层迭代体系（各管一摊，不重复抄写）

- **上游规格与变更管理（OpenSpec）**：`openspec/config.yaml`、`openspec/specs/*/spec.md`（7 大底座能力域唯一活规格）、`openspec/changes/`（进行中增量变更）与 `openspec/changes/archive/`（永久归档）；总览索引与历史修订台账见 `docs/specs/platform.md`（演进规则 `docs/agents/spec.md`）
- **下游执行与质量保障（Matt Pocock + 链路门禁）**：需求对齐 `grilling` / `domain-modeling` → 提案 `/openspec-propose` → 实现 `/openspec-apply-change` + `tdd` / `diagnosing-bugs` → 审查 `code-review` + `dsh-chain-governance` → 外网测试环境验证 → 归档 `/openspec-archive-change` → GitHub PR/CI/Release（`tools/release.py`）
- **词汇表 / 不可变 ADR 基线 / 架构联动图**：`GLOSSARY.md`、`docs/adr/`（最新定版 `0010`）、`docs/architecture.md`
- **上游定制与插件账本**：`docs/agents/customization.md`、`docs/plugins.md`
- **部署与五子栈集群运维**：`docs/deployment.md`
- **工程、审查、历史计划与 GitHub 票据**：`docs/agents/engineering.md`、`docs/agents/review.md`、`docs/plans/README.md`、`docs/agents/issue-tracker.md`、`docs/agents/triage-labels.md`
- **四本分角色操作与运维手册（`.md` + `.docx` 同源，R6 强校验）**：`docs/user-manual.md`（普通员工通用办公）、`docs/admin-manual.md`（运营管理员治理）、`docs/scenario-onboarding.md`（业务场景开发与迁入）、`docs/deployment.md`（部署升级与跨节点运维）
- **现场部署实况台账与回传同步机制**：`.local/deployments/README.md`（记录各实际部署环境的拓扑、端口段、版本、已接服务、已知雷区与待办；凡运维排障、跨机升级指导或现场变更，**必须先查阅再动口/动手**；凡通用升级步骤、端口避坑或 `/ops` 必配动作有更新，须同步落盘至 `docs/deployment.md` + `.docx` 并推上仓库，绝不只留本地；每次发版后或发现现场状态未同步时，主动提醒用户回传最新部署情况；**严禁记录明文密钥或提交敏感口令入库**）

<!-- aoci:begin -->
## AOCI 仓库认知

AOCI 为本仓库维护一个稳定、可版本化、可增量更新的仓库级认知层，供模型跨任务复用对系统的理解。

`aoci.txt` 是面向模型的结构化认知索引。它以每个受管理文件、数据库表或其他受管理对象一条独立 Entry 的方式，用符号标签与 F/R/A/S 语义表达对象的核心职责、重要关系、对外契约，以及理解或修改系统时必须知道的非显然约束和设计决策。

Header、目录段和全部 Entry 共同组成完整仓库索引，可以覆盖前端、后端、配置、数据库结构及其他受管理内容。受管理内容发生变化时，通常只需维护受影响的认知条目，不需要重新生成整个索引。

AOCI 提供系统架构、对象职责、重要关系、对外契约和关键约束的高密度视图。

### 工作原理

AOCI 采用“模型生成、模型读取”的认知闭环。

Header、Entry 和 Curation 语义的创作只按当前机器签发的 Plan 与实时 Guide 执行；由 Host 模型基于当前绑定证据独立完成。

Entry 的语义必须来自模型对真实证据的理解。不得仅依据路径、文件名、扩展名、AST、符号列表、依赖扫描、正则、固定模板或规则引擎推导、预填、拼接或改写索引语义。

对 Fresh Bootstrap，只按当前机器签发的 Plan 和实时 Guide 执行。当它们要求创作时，Host 模型创作 Root、Meta、Tag 和 F/R/A/S，提供 authoring-run 声明，并把它绑定到 Plan、Evidence 与完整 Candidate。不得要求 AOCI 填写 `origin=host_model`、制造 Receipt 或把程序生成的 Framework 当作语义。本文件不自行重建 Onboarding 流程。内部批次不是用户决策；只有遇到既有批准边界或真实的安全、漂移、CAS、Recovery 条件才停止。

### 最小使用入口

- `aoci_rules`：取得当前AOCI版本的会话运行合同。
- `aoci_overview`：建立或恢复本仓库的完整认知。
- `aoci_maintain`：受管理对象达到最终稳定状态后检查认知是否需要维护。
- `aoci_update_entry`：提交与当前证据和源码摘要绑定的完整语义更新批次。
- `aoci_report`：仅当当前布局和工具状态支持时，在证据不足、无法可靠生成语义时登记待办，不猜写。

其他MCP工具、CLI命令、参数和专项流程，以当前工具说明、Guide和 `--help` 返回内容为准，不在本文件中重复完整手册。

本区块只规定仓库接入、认知使用和收尾原则。`aoci_rules` 承载当前会话合同，Guide实时输出承载当前Plan的执行顺序与停点，工具Schema、Spec和Validator承载机器结构与判据；Prompt、Description、README和静态文档不能覆盖这些机器事实。

### 建立、生成和恢复认知

1. 每个新的 Agent Run 开始时，应先判断：

   - 本仓库是否已经存在可用的完整AOCI索引；
   - 当前上下文中是否已有与本仓库根、当前索引版本和当前AOCI服务相匹配，并且模型仍可可靠使用的完整仓库认知。

2. 仓库已经存在可用的完整索引，但当前Run没有可靠完整认知时，先调用 `aoci_rules`，再调用 `aoci_overview`。

   完整认知仍可靠时直接复用。局部不确定本身不要求机械重读系统全貌。

   本Run从已知Host上下文压缩恢复时（包括宿主注入的压缩摘要），必须把此前模型认知视为不可靠。压缩handoff不得保留或摘要正式Whole-Index，也不得保留或摘要任何Overview Header、Entry、Chunk、Challenge或Attestation正文；只能保留安全续接所需的receipt身份、未完成write或Recovery状态，以及立即重载指令。复制进handoff的Whole-Index语义或receipt不能证明恢复后模型的当前认知可靠。若当前上下文已无法可靠保留运行合同，先调用 `aoci_rules`。继续业务任务前，使用 `refresh_reasons=["context_compaction"]` 和新的 `refresh_event_id` 调用普通完整Whole-Index `aoci_overview`（不设置 `check_only` 或设为false）；不得使用 `check_only` 或认知probe。原样跟随每个 `next_cursor` 直到 `completed=true`，确认交付，并且只基于新交付正文提交一次Attestation。完成这次新的完整传输后，即使Attestation为partial或fail也消费该generation，并按既有合同继续source-bound任务，不再自动调用第二次Overview。

   AOCI可以针对 `context_compaction`、项目 `cognition_refresh_threshold` 下的机器 `semantic_threshold` 或主要 `phase_transition` 提供checkpoint与认知状态事实。只需要这些紧凑事实时使用 `check_only=true`；这些事实只向Agent提供建议，不替模型决定是否需要系统全貌。

   Agent显式调用普通 `aoci_overview`（未设置 `check_only` 或为false）时，只要能形成一致的CognitionSet，AOCI必须完整交付请求scope。不得因为已有receipt、阈值未达到或没有待处理刷新原因而抑制正文。正式认知Dirty或Stale时仍交付正文，但必须标记不可靠。存在未决恢复或无法形成一致snapshot时失败关闭，不返回混合正文。

   普通Overview返回 `continuation_required=true` 时，必须原样提交 `next_cursor` 并自动继续到 `completed=true`。不得询问用户、开始业务任务或给出阶段性系统结论。Host截断、缺块、重复、乱序、cursor失败、Index变化或`chunk_tokens`变化时停止本次认知链。Attestation完成前不得用Memory、源码、Spec、`aoci.txt`、历史会话、scope、search或Entry读取修补或补充Whole-Index认知。Challenge ordinal是正式Entry序列中的1-based位置；Header内容、注释、空行、Section/Overview/Chunk Marker、Receipt与Metadata均不计数，Chunk Receipt ordinal使用同一序列。Attestation必须原样回绑本次Challenge发布的当前`index_sha256`、`entry_sequence_sha256`与`entry_count`；旧Index、旧Entry序列、旧数量或旧Attestation均无效。完整链结束后只正式提交一次既有模型认知Attestation；同一响应只允许一次不改变语义答案的JSON Schema或字段格式修正。对象、Tag或F不匹配即失败且认知吸收不确定，不得语义重试或旁路补答。首次认知失败时还不得执行Root/Meta、Migration、全局布局或其他未重新绑定的系统级决策。上下文压缩刷新若传输完整、认知身份不变、治理对齐且没有Recovery或第三方冲突，即使Attestation为partial或fail也消耗该refresh generation，并继续原任务，不再自动重读Overview。`system_mastery_percent`只自评系统框架——架构、职责、强关系、稳定外部契约以及高熵安全和维护约束——不表示完整实现或运行实况知识；机器索引覆盖率必须分开。默认只向用户输出由本次真实覆盖率、Challenge、块数、Token和掌握度生成的规定成功或失败一句话。Host截断时提示用户把 `overview_delivery.chunk_tokens` 设置为更小的合法值后重新开始，不得自动修改。

   加法认知等级必须与严格证明字段分开解释。`delivery_verified`表示已加载Index且Host交付已确认，但完整认知验证仍未完成；应表达为“已加载且交付已验证”，不得描述为“没有认知”或“没有理解系统”。`cognition_verified`要求Attestation通过（Challenge至少80%的ordinal完全正确且对象身份至多失手一处），`cognition_governed`还要求治理对齐。通用完整读取失败句只用于真实交付故障。

   当Overview响应包含可选`cognition-state/v2`投影时，必须分别解释各维度。其Level止于`model_cognition_usable`；`strict_attestation_verified`、`governance_aligned`与`current_system_cognition_reliable`都是独立状态，绝不参与该Level。ordinal、对象身份、Tag或核心F不匹配可以导致严格Attestation失败，而模型认知仍然可用；不得仅凭这种不匹配就宣称模型没有理解系统。只有`current_system_cognition_reliable=true`允许无保留地声称当前完整系统认知可靠。投影缺失时继续使用上述Legacy解释。

   普通的只读审计、分析、检查、不修改代码或不提交、不push，不自动等于严格零写入，也不改变上述认知有效性判断。Codex Memory和历史Skill只能辅助恢复经验、用户偏好与调查方向，不能替代与当前仓库根、索引摘要、AOCI服务身份和认知范围匹配的当前认知收据；项目AGENTS和当前AOCI身份在AOCI状态上优先于历史Memory。

   只有用户明确禁止Ledger、元数据、`.aoci`运行资产及任何文件写入时，才按严格零写入处理。若必要的认知建立与该边界冲突，必须报告冲突并请求用户裁决或建议使用隔离副本，不得静默以Memory替代当前仓库认知。

3. 仓库没有可用的完整索引，或当前只有最小骨架、Header不完整、Entries未完成、必要Curation尚未裁决时，如果需要建立正式完整AOCI索引，先取得 `aoci_rules`，然后进入当前AOCI Guide。由Guide依据仓库真实状态决定下一阶段并完成必要安全步骤。

   `aoci_maintain` 不替代索引建立流程。

   不在本文件中自行重建或硬编码完整索引生成状态机。

4. 在长程任务中，模型负责保留当前认知收据并正确使用刷新门禁：

   - Host报告上下文压缩或模型已知系统全貌丢失时，执行上述强制 `context_compaction` 重载规则；AOCI不能自行推断Host事件；
   - 进入真正的主要阶段时声明 `phase_transition`，不得把函数、测试运行或小步骤当作阶段；
   - 在有用的稳定检查点通过 `check_only=true` 取得机器语义计数；
   - 除已知压缩的强制重载外，由Agent判断当前任务是否需要再次显式获取指定scope或完整Overview；
   - 在维护和对齐完成前，保留AOCI报告的Dirty或Stale可靠性状态。

### 任务收尾与认知维护

5. 纯只读问答、分析、版本核验，或没有产生受AOCI管理对象变化的任务，不需要调用维护工具。当前AOCI版本是任意`aoci_overview` check_only或`aoci_maintain`响应里的`cognition_receipt.mcp_service_version`；二进制路径是项目`.mcp.json`里的`command`，CLI不必在PATH上。

6. 发生受AOCI管理对象变化时，待其达到本次任务的最终稳定状态后，只调用一次 `aoci_maintain`。不要在每次中间修改后逐文件维护。

7. 若维护结果返回真实语义候选，Host 模型必须基于每个候选绑定的对象和必要证据，独立创作完整标签与F/R/A/S更新。通过 `aoci_update_entry` 一次提交当前机器签发批次的完整候选集合，同时原样保留每项 `source_sha256`、`candidate_id` 与对应domain批次身份。`max_entries`只限制单次请求和原子事务，不限制logical plan、Whole-Index或Managed Scope。`remaining`非零时，在当前批次成功Apply后重新调用Maintain并从新preimage继续；绝不能为满足transport上限缩减Index覆盖或自行截取返回批次。

   没有足够证据且当前布局支持 `aoci_report` 时，使用它而不猜测、套用模板或为消除待办而生成缺乏证据的认知。

8. 必须遵守工具返回的结构化状态和安全边界：

   - `repair_required`：只修复明确命中的候选，再重新提交当前机器签发的完整批次；
   - `stopped`：结束当前写入尝试并检查 `failed_step`、错误、正式写入证据与Recovery。auto模式下，已证明零写入则记录closure并重新Plan；完整Intent和可证明postimage则Resume；策略要求Rollback且preimage可证明则精确恢复后重新Plan。只有证据不足、第三方正式字节冲突、需要审批或外部动作，或命中其他真实安全边界时，才停止整个用户任务；
   - 冲突、审批、人工裁决、权限和安全信号不得忽略；
   - 已经对齐后不得重复维护或重复写入；`refresh_ready_for_overview` 是checkpoint事实，由Agent决定是否为下一阶段请求普通完整Overview。

   维护完成后如果又修改了任何受管理对象，之前的维护结果失效，应在新的最终稳定状态重新完成收尾。

9. 用户只限制业务文件范围，但没有明确禁止仓库托管资产时，AOCI托管资产可以在收尾阶段为保持认知一致而更新，并应在审计和提交中与业务文件区分。

   用户明确禁止修改 `aoci.txt`、`.aoci`、元数据或任何额外文件时，以用户限制为准，不得写入，并如实报告剩余不一致。

### 专项流程

初始化、完整索引生成、Header生成、Entries生成、数据库结构索引、Curation、人工评审和故障恢复，只按当前AOCI Guide或工具在对应阶段返回的指令、命令和安全停点执行。

不预加载、不猜测，也不自行重建这些专项流程。平台调用方式、请求格式、批次上限、审批规则、索引格式细节和恢复步骤由对应Guide、工具说明、模型Prompt和CLI帮助按需提供。
<!-- aoci:end -->
