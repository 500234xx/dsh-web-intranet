# 定制形态约定

对上游 dsh（`@deepseek-ai/dsh`）的一切定制，按优先级只允许以下形态。
本约定对所有 dsh 系项目生效（维护者 2026-11-20 拍板）。

## 形态与优先级

1. **自写 cordis 插件**（首选）。任何替换上游 UI/行为的改动，做成
   我们自己的插件包（`deploy/instance/plugins/dsh-web-*`）：禁用上游
   对应插件 → 装我们的替换件。维护面只有自己的代码。
2. **profile 分层**（官方机制）。`cordis.patch.yml` 的 `disabled`
   划掉不要的上游插件、`insert` 挂自己的、`config` 注入配置
   （模型提供方、默认模型、欢迎版本等）。disabled 的插件根本没被
   加载，不算"留着再打补丁"。
3. **实例内小插件**（`.mjs` insert）。补丁型逻辑（活动上报、
   branding、MCP 注入、崩溃恢复）写成独立小插件文件插进插件树，
   不散在脚本里。

## 禁止

- **不许再做文件手术**：不改 `node_modules` 里上游 build 产物
  （`patch-*.py` 字符串替换 client.js 那种）。上游一重构就静默
  失配、坏在半截状态。历史遗留的三个手术（entry-menu /
  plugin-catalog / sidebar-browser）按 #92 全部退役换插件。
- 替换型改动不留"原插件 + 覆盖补丁"双层结构：要么禁用原件上
  自写件，要么只调 config。
- 新增禁用项进 `admin-patch.mjs` 的分组清单（`internetOnly` /
  `platformManaged`），注释写清被平台哪部分接管。

## 插件包结构

见 `docs/plugins.md`（`package.json` 的 `dsh.bundle.patch` +
`cordis.patch.yml` + `host.js`）。
