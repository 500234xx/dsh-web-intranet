# Change Proposal: Univer 开源富编辑器协同升级（Plan B1）、多令牌知识共享治理与工作台 v1.2.7 体验收口

## Why

1. **平台级多人实时协同画布尚未兑现 ADR 0010 Plan B1**：当前 `deploy/univer-collab/` 仅从 `@univerjs/core` 导入了 `LocaleType` 常量，前端以原生 `<textarea>` 与极简块编辑器凑数，缺少真正的 Univer Docs / Univer Sheets 工具栏、分页纸张、公式栏与样式编辑能力；同时外层 `@dsh-web/ui` `<DocumentSurface />` 的 `q-doc-status-bar` 与 iframe 内部 `.collab-header` 上下叠加重复状态条；`collab_codec.py` 导入 Word 表格时还将 `w:gridSpan` 合并表头拍扁成重复单元格并丢失样式。
2. **知识服务底座多令牌场景共享与个人数字员工绑定待闭环**：当员工在工坊为数字员工绑定个人/部门专属知识库 Token 并提交「申请上架」共享给同事时，其他获授权同事需要零配置即可直接复用该知识空间，且 `/ops` 需要支持托管「公共全员」与「定向授权（部门/人员）」两类平台托管知识令牌。
3. **工作台高频办公体验与技能/PTC 健壮性待补齐**：资料库缺少 `.html`/`.htm` 沙箱网页预览（如巡检 HTML 报告只能看纯文本源码）；对话流中长思考过程默认摊开占屏、超长 `MALFORMED_RESPONSE` 报错会溢出遮挡底栏；PTC 模式下内网模型偶发直接调用 `skill` 报错或把超大 HTML 塞进单次 `run_code` JSON 触发截断；Windows GBK 或已损坏乱码 ZIP 技能包导入缺少自动解码与 Fail-Loud 拦截。

## What Changes

1. **真正挂载纯开源 Univer Core（`@univerjs/*@1.6.3`，100% Apache-2.0/MIT）+ Yjs / `JSONX.transform` 实时协同**：
   - `deploy/univer-collab/` 引入 `@univerjs/presets@1.6.3`、`@univerjs/preset-docs-core@1.6.3`、`@univerjs/preset-sheets-core@1.6.3`、`@univerjs/preset-sheets-filter@1.6.3`（零 `@univerjs-pro/*`、零商业授权锁、零水印、剥离占位外链后 0 公网请求）；
   - 按文档类型拆分为 `collab-docs.{js,css}` 与 `collab-sheets.{js,css}`（`esbuild` `chrome88` 目标、构建期产出并从 Git 移除 22 MB 编译产物、服务端开启 gzip + ETag 缓存）；
   - 升级协同真相模型至 Schema v2（原生 `IDocumentData` / `IWorkbookData`）：Docs 使用开源 `@univerjs/core` `JSONX.transform` 实现服务端字符级并发 OT + `Y.Doc` 持久化，Sheets 使用 Yjs `Y.Map` CRDT + 结构变更增量同步与实时公式重算；对既有 `univer-collab-data` 磁盘 v1 `blocks`/`sheets` 房间与外部 v1 `/state` 写入自动无损迁移；
   - 升级 `deploy/platform/app/collab_codec.py` 支持高保真 `.docx`（保留 `w:gridSpan`/`w:vMerge` 合并单元格、字体/字号/加粗/斜体/下划线/颜色/对齐/表格边框与列宽）与 `.xlsx`（多 Sheet、公式、合并单元格、样式、列宽）双向无损往返；
   - 嵌入态（`window.self !== window.top` 或 `?embedded=1`，`<DocumentSurface />` 显式透传 `embedded=1`）自动隐藏 iframe 内重复 `.collab-header`，画布内叠加无干扰 `pointer-events: none` 远端实名彩色光标/选区浮层。
2. **`v1.2.7` 多令牌知识共享治理、HTML 沙箱预览、单行动态折叠思考与主动图示化**：
   - 扩展 `kb_bridge.py`、`catalog.py` 与 `/ops → 协同与知识检索`：支持平台托管知识令牌区分 `scope="all"`（全员公共）与 `scope="assigned"`（按人/按部门定向授权，服务端密文存储，获授权同事零配置直用）；工坊数字员工编辑器新增「管理专属知识令牌」快捷入口，并在「申请上架」审批通过时支持将创建者绑定的个人知识令牌自动托管升格为平台定向/全员令牌（零明文外泄）；
   - 升级 `@dsh-web/ui` `<DocumentSurface />` 支持 `.html`/`.htm` 沙箱预览（`<iframe sandbox="allow-scripts" srcDoc={...} />`，禁 `allow-same-origin` 与 `allow-top-navigation`，提供「网页预览 / 查看源码」切换，下载接口维持 `attachment` + `nosniff`）；
   - 升级 `dsh-web-nav`：默认将长思考过程折叠为单行动态抬头（点击展开/收起，保留用户手动展开态），并为超长运行错误条增加最大高度与内部滚动防护；
   - 升级 `presets.mjs`、`start.sh` 与 `ptc-syntax-guard.mjs`：补充主动图示化引导（`dsh-genui` 12 类交互图表 + `dsh-md-plus` 离线 Mermaid），并在 PTC 提示词与错误自愈中明确禁止直接调 `skill`/`read`/`bash`/`mcp_*` 及禁止在单次 `run_code` JSON 参数中硬塞大段 HTML/长文源码；
   - 升级 `catalog.py` 技能 ZIP 导入：自动解码 Windows `GB18030` 中文文件名，检测到压缩包内已损坏的 `U+FFFD` 乱码文件名时当场 Fail-Loud 拦截提示；
   - 升级 `compaction-policy.mjs`、`admin-patch.mjs`、`dsh-web-default-model`、`dsh-web-market`、`model_orchestrator.py` 与 `/ops` 模型表单：仅需配置单一 `contextWindow`，单次最大输出预算按 `DSH_MODEL_MAX_OUTPUT_RATIO`（默认 `0.125`）全链路动态比例推导、压缩摘要按其 50% 比例推导（清零硬编码 `8192`），网关自动裁剪超限 `max_tokens`/`max_completion_tokens`（显式配置 `extra_body`/`default_body` 除外）。

## Impact

- 影响规格：`library-office`、`chat-workbench`、`catalog-ops-audit`、`model-routing`（均保持 100% 既有 API/WSS/`postMessage`/ACL 契约与存量数据库卷兼容）。
- 受影响服务与构建：`univer-collab`、`platform`、`ui-kit`、`dsh-web-nav`、`dsh-web-market`、`dsh-web-library`、`instance-image`。
- 严守纯底座边界：本仓不混入任何垂直业务场景技能或代码，仅沉淀通用底座能力与离线打包健壮性。
