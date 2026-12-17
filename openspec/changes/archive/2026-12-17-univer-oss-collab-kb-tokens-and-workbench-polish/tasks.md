# Tasks: Univer 开源富编辑器协同升级（Plan B1）、多令牌知识共享治理与工作台 v1.2.7 体验收口

## 1. 开源 Univer Core 富编辑器 + Yjs / `JSONX.transform` 实时协同（Plan B1）
- [x] 1.1 升级 `deploy/univer-collab/package.json` 接入纯开源 `@univerjs/presets@1.6.3`、`@univerjs/preset-docs-core@1.6.3`、`@univerjs/preset-sheets-core@1.6.3`、`@univerjs/preset-sheets-filter@1.6.3`（零 `@univerjs-pro/*`），锁定 `package-lock.json`
- [x] 1.2 新建 `deploy/univer-collab/shared/doc-schema.mjs` 实现 Schema v2（`IDocumentData` / `IWorkbookData`）与历史 v1 `blocks`/`sheets` 自动无损迁移器
- [x] 1.3 重构 `deploy/univer-collab/server.mjs`：Docs `JSONX.transform` 并发 OT + Yjs 持久化、Sheets Yjs CRDT 同步、gzip + ETag 静态资源分发、Docs/Sheets 拆包 HTML 注入与嵌入态 `?embedded=1` 顶栏控制
- [x] 1.4 重构 `deploy/univer-collab/client/src/{common.mjs,docs-app.mjs,sheets-app.mjs}` 与 `build-client.mjs`、`public/collab-shell.css`，挂载真 Univer Docs & Univer Sheets 画布（中文工具栏、只读权限、远端彩色光标叠加、隐藏嵌入态重复顶栏、剥离 CSS 占位外链）；移除 Git 中的旧编译产物并更新 `.gitignore`、`Dockerfile`、`tools/js-check.mjs`
- [x] 1.5 升级 `deploy/platform/app/collab_codec.py` 与 `deploy/platform/app/collab.py` 支持 Schema v2 高保真 `.docx`（含 `w:gridSpan`/`w:vMerge` 合并单元格、样式、列宽）与 `.xlsx`（多 Sheet/公式/合并/样式/列宽）往返及 v1 兼容
- [x] 1.6 升级 `deploy/instance/ui-kit/src/document.jsx`：协同 iframe 显式透传 `&embedded=1` 消除双层重复状态栏，并实现 `.html`/`.htm` 沙箱预览（`sandbox="allow-scripts"` + `网页预览 | 查看源码` 切换）

## 2. `v1.2.7` 多令牌知识共享治理、单行折叠思考、主动图示化与 PTC/ZIP 加固
- [x] 2.1 升级 `deploy/platform/app/kb_bridge.py`、`deploy/platform/app/catalog.py`、`deploy/platform/app/ops_ui/panels/collab_kb.js` 与 `deploy/instance/plugins/dsh-web-market/src/workshop/WorkshopEditorPage.jsx`：支持平台托管令牌 `all`/`assigned` 权限、密文落库、工坊快捷管理个人令牌与数字员工上架审批自动托管共享（零配置使用）
- [x] 2.2 升级 `deploy/instance/plugins/dsh-web-nav/`：实现默认单行动态折叠思考抬头（点击展开并保持手动展开态）与超长 `本轮运行失败` 错误条滚动防溢出样式
- [x] 2.3 升级 `deploy/instance/ptc-syntax-guard.mjs`、`deploy/instance/plugins/dsh-web-market/presets.mjs` 与 `deploy/instance/start.sh`：补齐 PTC 禁直调非 `run_code` 工具与防大载荷截断纪律，以及主动图示化引导（`dsh-genui` + `dsh-md-plus`）
- [x] 2.4 升级 `deploy/platform/app/catalog.py` `parse_uploaded_skill_archive()` 支持 Windows `GB18030` ZIP 文件名自动解码与 `U+FFFD` 损坏文件名 Fail-Loud 拦截

## 3. 模型输出比例推导、重编产物、单测与严格门禁
- [x] 3.1 实现单参数 `contextWindow` 比例推导 `maxTokens`（`DSH_MODEL_MAX_OUTPUT_RATIO=0.125`）、压缩摘要 50% 比例推导（清零硬编码 `8192`）与平台网关超限裁剪护栏
- [x] 3.2 重编 `@dsh-web/ui`、`dsh-web-nav`、`dsh-web-market`、`dsh-web-library` 与 `deploy/univer-collab` 客户端产物，同步活文档与 `CHANGELOG.md`
- [x] 3.3 补充 Node 并发 OT/CRDT 与 v1 迁移单测 + Python pytest 全量单测，跑通 `python tools/verify.py fast --strict`（8/8 PASS）并完成双轴独立只读盲审与清零

## 4. 远端测试环境滚动发版、双浏览器真机验收与归档
- [x] 4.1 同步至远端测试环境执行 `./dshctl.sh rollout` 与 `./dshctl.sh doctor`
- [x] 4.2 用 Playwright 跑双账号并发真机验收：带合并附表 `.docx` 与 `.xlsx` 双端实时协同编辑、单行状态栏、无损导出、0 报错；同时实测 HTML 沙箱预览、单行折叠思考、多令牌知识共享与 `dsh-genui`/Mermaid 离线渲染
- [x] 4.3 执行 `/openspec-archive-change` 归档并做干净本地提交
