# Design: 25 款纯离线通用插件正交组合与离线净化设计

## 1. 正交防撞车边界（`P-CHECK-1 ~ P-CHECK-6`）

- **能力域去重**：不引入与现有能力重叠或挤占底栏的 `dsh-plan-note`（重叠 `dsh-ask-selection`）、`dsh-work-out`（重叠资料库）、`dsh-quick-send` / `dsh-plugin-ui-zoom` / `dsh-todo-time-log`（拥挤 `composer.dock`）及 14.7MB 的 `dsh-excalidraw-plus`。
- **后缀与侧栏正交**：`@jeffreylong/dsh-mindmap` 仅声明 `sidebar.right.pane.tab#mindmap-exts:mm,opml,km,vym,xmind`，与 `dsh-univer-office` 零后缀重叠；`dsh-ppt` 启用 `drop_client: true` 杜绝普通插件挤占左侧一级主导航 `sidebar.panellist`。
- **JupyterHub 子路径闭环**：`@jeffreylong/dsh-mindmap` 与 `dsh-todo-checklist` 纳入 `_SUBPATH_PATCHED_PLUGINS`，通过统一 `__dshSubpath()` 注入自动拼接 `/user/<username>`；`dsh-kill-ai-slop` 走原生 `connection.fetch`（`rpc_relative`），其余 8 款无硬编码根 HTTP 请求。
- **100% 离线净化**：`dsh-ppt` 通过 `drop_dependencies: ["@stardustlc/dsh-updates"]`、`neutralize_public_net: true` 与 `_patch_dsh_ppt` 彻底移除更新检查与工作台路由；`dsh-kill-ai-slop` 开启 `neutralize_public_net: true`；全部带浏览器端入口插件由 `esbuild --target=chrome88` 自动降级适配国网安全浏览器。
