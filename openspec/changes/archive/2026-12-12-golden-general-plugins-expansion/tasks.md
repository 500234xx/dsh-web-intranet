# Tasks: 通用离线插件黄金全开矩阵扩容

- [x] 1. 更新 `deploy/plugins-manifest.json`（5 款转默认开启 + 新增 11 款纯离线通用插件，共 25 款：24 默认 + 1 按需 `dsh-mask`）。
- [x] 2. 在 `deploy/instance/community-bundles.py` 补齐 `dsh-ppt`、`@jeffreylong/dsh-mindmap`、`dsh-todo-checklist` 离线净化与 JupyterHub 子路径补丁，并完成真实 npm 打包清洗冒烟验证。
- [x] 3. 同步更新 `tools/repo-check.py`、`docs/agents/customization.md`、`openspec/specs/catalog-ops-audit/spec.md`、`deploy/instance/plugins/dsh-web-nav` 面板文案及相关文档。
- [x] 4. 更新与补充单元测试，跑通 `verify.py fast --strict`、`audit_chains.py`、五维洁净度审查并归档 OpenSpec 变更。
