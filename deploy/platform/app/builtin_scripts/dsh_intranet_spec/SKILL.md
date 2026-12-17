---
name: skill-dsh-intranet-spec
description: "「渝电小信」内网多用户平台定制与扩展开发规范手册（第二知识库）：涵盖原生 DSH Bundle 打包契约、随包 @deepseek-ai/dsh-agent-preset 数字员工同源提取、JupyterHub 子路径规则、青衡 @dsh-web/ui 设计令牌、/api/open/v1/* 服务中心开放接口及 8 项离线与容器形态兼容性测试门禁。"
---

# 渝电小信（dsh-web-intranet）内网扩展与业务应用研发规范

本技能作为原生 `dsh-doc`（第一知识库：DSH 内核 Cordis、槽位与插件生命周期）的配套**内网底座规范知识库（第二知识库）**。在编写供「渝电小信」平台导入的技能、功能插件或业务应用（`.tgz`）时，请同时遵守以下内网契约：

## 1. 100% 原生 `@deepseek-ai/dsh` 制品契约（零私有打包方言）

1. **技能（Skill）**：统一交付标准 `SKILL.md`（单文件 `.md`）或含 `SKILL.md + scripts/ + references/ + templates/` 的 `.zip` 包；**严禁**将纯技能伪装成 `dsh.kind: "skill"` 的假 npm `.tgz`。
2. **功能插件与业务应用（`.tgz`）**：
   - 100% 遵循原生 DSH Bundle 标准：`package/package.json` 中声明 `"dsh": { "kind": "plugin", "bundle": { "patch": "./cordis.patch.yml" }, "client": { "entry": "./lib/client.js", "inject": [...] } }`；
   - 业务应用额外标记 `"appKind": "business-app"`，挂在工作台左侧「工具箱 ›」浮层（支持星标钉选至左侧栏）；若包含独立后端容器服务，置于 `package/service/Dockerfile`（暴露 `GET /healthz`，平台自动在 `32200~32299` 端口池拉起容器并注入独立 PostgreSQL 连接串 `DSH_APP_DB_URL`）；
   - **随包原生数字员工**：直接在 `dsh.bundle.patch`（支持单路径或路径数组，如 `["./cordis.patch.yml", "./presets/audit-desktop/cordis.patch.yml"]`）中以原生 `@deepseek-ai/dsh-agent-preset` 声明，平台导入 `.tgz` 时自动静态提取合入【数字员工】表统一配置组织可见性与引导词，运行时 100% 保留专属工具树（**严禁使用已废止的 `dsh.digitalEmployee` 私有字段**）。

## 2. JupyterHub 子路径与纯离线依赖闭包

1. **多租户子路径自适应**：员工工作台运行于 `/user/<username>/` 子路径下。前端发起宿主同源请求请使用相对路径或从 `window.location.pathname.match(/^\/user\/[^/]+/)` 提取子路径前缀，**严禁硬编码根路径 `fetch('/api/...')`**；请求平台服务固定以 `/services/platform` 为前缀。
2. **纯离线依赖与黄金包复用**：容器处于内网受控网络，禁止包含公网 CDN、遥测域名或 `engines.dsh` 死锁；前端 `lib/client.js` 须以 `__ModuleLoader__.load({ deps, load })` 包装且仅 external 宿主 `react` 与 `@deepseek-ai/*`（并剥离已由平台接管的 `@deepseek-ai/dsh-client-ui-plugin-manager` 与 `@deepseek-ai/dsh-client-ui-settings-plugins`）；可直接复用内网源预置的 `@dsh-web/ui`（含 `<DocumentSurface />`、`openDocumentSidebar()`、`mountOfficeBuffer()`、`renderOfficeBufferPages()` 统一文档预览编辑接缝，严禁业务包重复捆绑 `superdoc`、`@fortune-sheet/*` 等第二套办公或表格编辑器）、`jszip`、`@xmldom/xmldom`、`pdfjs-dist`、`echarts`、`xlsx`、`marked`、`dompurify`、`dayjs`、`zod` 等 16 款黄金 npm 包与 41 款 Python 黄金轮子。

## 3. 青衡设计系统（`@dsh-web/ui`）与 `ui-lint` 硬门禁

1. 所有颜色、背景、边框与圆角阴影必须消费 `--q-*` CSS 语义令牌（如 `var(--q-bg)`、`var(--q-surface-0)`、`var(--q-text-1)`、`var(--q-line)`、`var(--q-brand)`），适配浅色与深色双主题，**严禁硬编码十六进制或 `rgb()` 色值**；
2. **严禁**使用 Emoji 装饰符、虚线边框（`dashed`）或向终端员工裸露容器底层路径与底层黑话。

## 4. 平台服务中心（`/api/open/v1/*`）标准公共接口直调

所有扩展脚本与业务应用后端均可通过 **开发者中心 · 开放能力接口**（工作台 `工具箱 → 开发者中心` 或 `/services/platform/api-docs`，OpenAPI 3.1 规范 `/services/platform/api/open/v1/openapi.json`）查阅并调用底座公共能力（容器内免密直连 `http://127.0.0.1:18935/api/open/v1/*` 或使用 `dsh-open` CLI）：
- **智能体多轮对话**：`POST /api/open/v1/agent/chat`（支持 `preset_id`、`session_id` 续聊与 `stream` SSE 流式）、`GET /api/open/v1/agent/sessions`；
- **逻辑大模型池（OpenAI 兼容）**：`POST /api/open/v1/llm/v1/chat/completions`（支持 `dsh-default`、`dsh-fast`、`dsh-vl` 多节点权重负载均衡）；
- **公共离线文档处理**：`POST /api/open/v1/doc/{convert,extract,archive/list,archive/extract}`（LibreOffice + 公文四体字库 + PyMuPDF + 7-Zip RAR）；
- **四级组织与人员名录**：`GET /api/open/v1/idp/directory`；
- **纯透传组件算力池**：`/api/open/v1/<service_id>/*`（如 `vision/ocr`、`speech/asr` 等，网关自动注入上游自定义鉴权 Header 并按 `least-inflight` 负载均衡原样透传）。

## 5. 交付前必过 8 项离线与容器形态兼容性测试

打包完成后，引导用户在「工具箱 → 右上角开发者中心 → 扩展包离线自测与脚手架」或管理员在 `/ops → 能力目录 → 兼容性测试` 上传制品包，一次性核验结构契约、离线依赖闭包、零公网链接、`P-CHECK-1~4` 防撞车、`ui-lint`、前端 `vm` 预加载、`service/` 健康探针及 Web 容器形态与统一回收站合规 8 项门禁全绿后再正式导入。
