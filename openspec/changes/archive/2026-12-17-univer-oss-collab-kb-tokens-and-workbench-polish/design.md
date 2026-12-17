# Design: Univer 开源富编辑器协同升级（Plan B1）、多令牌知识共享治理与工作台 v1.2.7 体验收口

## 1. 平台级开源 Univer 协同架构（`deploy/univer-collab/` + `collab_codec.py` + `ui-kit`）

### 1.1 纯开源依赖与按类型拆包（100% Apache-2.0 / MIT、零公网）
- 仅依赖 `@univerjs/presets@1.6.3`、`@univerjs/preset-docs-core@1.6.3`、`@univerjs/preset-sheets-core@1.6.3`、`@univerjs/preset-sheets-filter@1.6.3`、`ws`、`yjs`、`esbuild`；严禁引入任何 `@univerjs-pro/*`。
- `build-client.mjs` 使用 `esbuild`（`target: ['chrome88', 'es2019']`，`minify: true`）产出独立拆包：
  - `public/collab-docs.js` + `public/collab-docs.css`（仅在 `.docx` 房间加载）
  - `public/collab-sheets.js` + `public/collab-sheets.css`（仅在 `.xlsx` 房间加载）
  - 构建期插件将 `@univerjs/design` CSS 中的占位规则 `url("https://example.com/a-b.svg")` 替换为 `none`，确保运行时 0 外链请求。
- `public/collab-shell.css` 保留在 Git 中；编译产物 `public/collab-docs.*` 与 `public/collab-sheets.*` 从 Git 移出并加入 `.gitignore`，由 `Dockerfile` 与离线构建确定性编译；`server.mjs` 对 `/internal/assets/*` 开启按 `Accept-Encoding: gzip` 动态压缩与 `ETag` / `If-None-Match` 304 强缓存。

### 1.2 Schema v2 状态模型、实时同步与 v1 自动无损迁移
- **Schema v2 结构**：
  - `.docx`：`{ schemaVersion: 2, kind: "docx", title, univerDoc: <IDocumentData>, blocks?: [...] }`
  - `.xlsx`：`{ schemaVersion: 2, kind: "xlsx", title, univerWorkbook: <IWorkbookData>, sheets?: [...] }`
- **v1 自动迁移（`deploy/univer-collab/shared/doc-schema.mjs` + `collab_codec.py`）**：
  - 读取现存 `univer-collab-data/*.json` 或 PG `collab_docs.state_json` 或外部 `POST /api/open/v1/collab/docs/{id}/state` 时，若无 `univerDoc` / `univerWorkbook`，自动将 v1 `blocks` 转为标准 `IDocumentData`（含传统 A4 分页纸张、标题字号加粗、表格 `dataStream` 控制符与 `tableSource`），将 v1 `sheets` 转为标准 `IWorkbookData`（含多 Sheet、公式、合并区、列宽），零破坏既有协同房间与单测。
- **Word（`.docx`）并发协同（`JSONX.transform` OT + Yjs 持久化）**：
  - 服务端持有权威 `univerDoc` 快照、修订号 `rev`、近期 `opHistory`（最近 200 条 `{ rev, clientId, actions }`），并将最新快照编码进 `Y.Doc`（`Y.Map('meta')` + `Y.Map('v2')`）与原子 JSON 落盘。
  - 客户端监听 `ICommandService.onCommandExecuted` 捕获本地 `doc.mutation.rich-text-editing`（过滤 `options.fromCollab`），连同 `baseRev` 与 `actions` 发送 `doc_op` 消息；服务端若发现 `baseRev < room.rev`，依次调用 `@univerjs/core` 原生 `JSONX.transform(actions, prev.actions, 'right')` 完成字符级并发变换后 `JSONX.apply`，递增 `room.rev`，向发起方回传 `ack`（若被并发变换则附带需要同步的远端差量或权威校验），向其他客户端广播变换后的 `doc_op`（客户端执行 `syncExecuteCommand(RichTextEditingMutation.id, { unitId, actions, segmentId, isSync: true }, { fromCollab: true, onlyLocal: true })`）。
  - 对于表格结构变更等非简单文本命令，客户端若发生无法直接用 `doc_op` 重放的突变，自动降级为防抖 `doc_snapshot_sync` 或直接复用原生 `RichTextEditingMutation`（实测 `CreateDocTableCommand` / 插删行列底层均走 `RichTextEditingMutation` `JSONX` actions！）。
- **Excel（`.xlsx`）并发协同（Yjs CRDT + 结构突变广播）**：
  - 服务端与客户端共享 `Y.Doc`：单元格级数据（`sheetCells:<sheetId>` `Y.Map` 存 `"r:c" -> JSON(ICellData)`）、样式表（`styles` `Y.Map`）、Sheet 顺序与元数据（`sheetOrder` / `sheetMeta`）与合并/列宽/行高走 Yjs 无冲突同步；客户端监听 `sheet.mutation.*`（过滤 `fromCollab`）写入 Yjs，收到远端 Yjs 更新时调用 `commandService.syncExecuteCommand` 精准更新变更单元格/合并/样式/结构并触发公式重算，不打断本地编辑焦点。
- **只读与锁房**：
  - Docs 使用 `setDocumentPermissionValue(permissionService, unitId, unitId, 1 /* UnitAction.Edit */, editable)`；
  - Sheets 使用 `WorkbookEditablePermission` 与 `WorksheetEditPermission` 置 `false`；
  - 服务端同时硬校验 `room.locked` 与 `client.role === 'editor'`，拒绝一切越权写消息并返回 `room_locked` / `read_only`。
- **单行状态栏与远端彩色光标**：
  - `DocumentSurface` 渲染 iframe 时拼接 `?readOnly=...&embedded=1`；`server.mjs` 与前端同时检测 `embedded=1` 或 `window.self !== window.top`，自动添加 `body.is-embedded` 隐藏 `.collab-header`（保留外层 `q-doc-status-bar` 单行显示，直开独立页面仍保留顶栏）。
  - 保留原有 `window.parent.postMessage({ source: 'dsh-univer-collab', type: 'collab-presence' | 'collab-dirty' | 'collab-error', ... })`。
  - 远端光标通过 `cursor` WS 消息广播（Docs 传 `{ kind: 'doc', offset, endOffset }`，Sheets 传 `{ kind: 'sheet', sheetId, row, col }`），前端以 `pointer-events: none` 状态胶囊叠层无干扰展示当前协作者实时位置。

### 1.3 高保真 `.docx` / `.xlsx` 编解码器（`deploy/platform/app/collab_codec.py`）
- **`.docx` → `IDocumentData`**：
  - 遍历 `doc.element.body` 保持段落与表格精确顺序；
  - 段落保留标题级别、居中/右对齐/两端对齐、段前段后距、行距、列表缩进；
  - Run 保留字体、字号（pt）、粗体、斜体、下划线、删除线、文字色、高亮底色；
  - 表格解析 XML `w:gridSpan`（横向合并 `columnSpan`）、`w:vMerge`（纵向合并 `rowSpan` + 被覆盖单元格 `rowSpan: 0, columnSpan: 0`）、列宽（`w:tblGrid/w:gridCol` 转 pt）、单元格底色（`w:shd`）、边框与单元格内多段落富文本。
- **`IDocumentData` → `.docx`**：
  - 按 `dataStream` 控制符（`\x1A`/`\x1B`/`\x1C`/`\x1D`/`\x0E`/`\x0F`/`\r`）精确还原段落与表格，完整写回标题样式、对齐、Run 字体/字号/加粗/颜色、以及通过 `cell.merge(...)` 还原 `columnSpan`/`rowSpan` 合并单元格、列宽、表头底色与 `Table Grid` 边框。
  - 同时保留 `blocks` 轻量兼容读取（若传入 v1 state 直接转换导出）。
- **`.xlsx` ↔ `IWorkbookData`**：
  - 保留多工作表、原始公式（`f`）与数值/布尔/字符串（`v`）、字体/字号/加粗/斜体/颜色/填充色/边框/对齐/自动换行/数字格式（`styles` 复用表）、合并单元格（`mergeData`）、列宽（`columnData`）与行高（`rowData`）。

## 2. 多令牌知识共享治理（`v1.2.7`）

- **数据层扩展（复用并扩展 `kb_public_tokens` 结构 + 兼容 `user_kb_tokens`，零破坏存量）**：
  - 平台托管知识令牌池中的每条令牌支持：`id`, `name`, `token`（在 `platform_config` 侧通过 `encrypt_kb_token` 密文落库或兼容明文平滑升格），以及权限字段：
    - `access_mode`: `"all"`（全员公共）或 `"assigned"`（定向授权，仅 `allowed_users` 列表内员工可用，前端支持按人/按部门展开选择）；
    - `source_owner` / `source_preset_id`（可选来源审计标记，标识由某数字员工上架自动托管升格）。
  - `_collect_resolved_spaces_for_user(engine, username)` 合并三层来源并去重：
    1. 平台托管令牌（`access_mode == "all"` 或 `username in allowed_users`）：获授权员工**零配置**直接检索，结果标记 `source="public"`（全员）或 `source="assigned"`（场景/部门共享）；
    2. 员工个人令牌（`user_kb_tokens`）：仅本人可见，`source="personal"`；
    3. 内置演示制度库（可选）。
  - **数字员工审批上架自动共享令牌**：
    - 员工在工坊编辑数字员工时，可随时点击「管理我的知识令牌」弹窗增删个人专属 Token 并立即刷新可选知识空间列表；
    - 提交「申请上架」时，若所选 `kb_space_ids` 命中了创建者名下的个人专属 Token，保存 `spec.kb_token_ids`（仅存 ID 引用、绝不暴露明文）并提示管理员「含个人知识空间，审批通过后将安全托管为平台共享令牌，获授权同事无需自配 Token」；
    - 管理员在 `/ops` 审批通过上架该数字员工时，平台自动把对应个人 Token 复制并加密托管入平台托管令牌池（默认 `access_mode="assigned"` 并同步数字员工授权范围，或随数字员工 `access_mode="all"` 开放），所有获授权同事使用该数字员工时零配置即可直接调用该知识空间！

## 3. 工作台体验与 PTC / 技能导入 / 模型输出预算比例推导加固（`v1.2.7`）

1. **沙箱 `.html` / `.htm` 预览（`deploy/instance/ui-kit/src/document.jsx`）**：
   - 将 `.html`/`.htm` 从纯文本提升为专属 `HTML_EXTS` 视图，顶部状态条提供 `网页预览 | 查看源码` 切换：
     - 默认「网页预览」：使用 `<iframe sandbox="allow-scripts" referrerPolicy="no-referrer" srcDoc={htmlContent} />`（严格不含 `allow-same-origin`、`allow-top-navigation`、`allow-popups`），防止脚本读取宿主页 Cookie/DOM/API，同时允许交互图表/表格脚本离线运行；
     - 「查看源码」：纯文本 `<pre>` 查看原始源码；
     - `dsh-web-library/host.js` 下载路由对 `.html`/`.htm` 维持 `Content-Disposition: attachment` + `X-Content-Type-Options: nosniff`，杜绝同源直开 XSS。
2. **单行动态折叠思考抬头 + 超长报错防溢出（`deploy/instance/plugins/dsh-web-nav/`）**：
   - 基于实测宿主 DOM 结构，在 `dsh-web-nav` 增加轻量 `MutationObserver` + 样式规则：
     - 将模型思考/推理块默认折叠为单行动态抬头（流式输出时实时显示最新小节标题或摘要，如 `正在思考：正在核对指标… ▾`，完成后显示 `已思考 ▾`），用户点击即可展开查看全文并记录手动展开状态（不被后续流式更新强行折回）；
     - 为对话内 `本轮运行失败` / 错误提示块增加 `max-height: 160px; overflow-y: auto; overflow-wrap: anywhere; word-break: break-word;` 防护，杜绝超长 `Received arguments:` 溢出遮挡底栏。
3. **主动图示化引导 + PTC 纪律升级 + ZIP 编码容错**：
   - `deploy/instance/ptc-syntax-guard.mjs`：首句明确 PTC 模式下除 `run_code` 外严禁直接调 `skill`/`read`/`bash`/`mcp_*`（必须全部放入 `run_code` 内 `await tools.xxx({...})` 并发调用），并严禁在单次 `run_code` JSON 参数中塞入超大 HTML/长文源码（>6KB 须改用脚本模板或分步写盘防截断）；同时对 `only 'run_code' is callable directly` / `Unterminated string in JSON` 类异常补齐精准中文自愈提示；
   - `deploy/instance/plugins/dsh-web-market/presets.mjs` 与 `deploy/instance/start.sh`：在通用助手与数字员工人设中补充主动图示化引导（汇报/对比/趋势/架构说明优先主动用内置 `dsh-genui` 交互图表或标准 ```mermaid``` 流程图/时序图辅助可视化）；
   - `deploy/platform/app/catalog.py`：`parse_uploaded_skill_archive()` 对未置 `0x800` UTF-8 标志的 ZIP 条目自动按 `utf-8 -> gb18030 -> cp936` 解码中文文件名；对已含 `\ufffd`（`U+FFFD`）损坏字符的文件名当场抛出清晰中文 `ValueError`（Fail-Loud）。
4. **单参数 `contextWindow` 比例推导模型 `maxTokens` 与网关上限护栏**：
   - `deploy/instance/compaction-policy.mjs`、`deploy/platform/app/model_orchestrator.py` 新增同构 `deriveModelMaxTokens(W) = max(512, floor(W * DSH_MODEL_MAX_OUTPUT_RATIO))`（默认 `0.125`，即 `32K→4K`、`128K→16K`、`256K→32K`），压缩摘要预算同步推导为 `max(512, floor(deriveModelMaxTokens(refW) * 0.5))`（彻底清零硬编码 `8192`）；
   - 启动补丁 `admin-patch.mjs` 与热同步 `dsh-web-default-model` / `dsh-web-market` 自动将推导后的 `maxTokens` 同步至 `llm-pi-ai`；
   - 平台网关 `apply_tier_request_overrides` 对未在 `extra_body`/`default_body` 显式覆写输出上限的请求，自动将超限 `max_tokens`/`max_completion_tokens` 裁剪至 `derive_model_max_tokens(eff_ctx_w)`，避免小窗口模型被上游 400 拒收。
