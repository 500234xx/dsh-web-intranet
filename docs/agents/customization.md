# 定制形态约定

对上游 dsh（`@deepseek-ai/dsh`）的定制只许三种形态，对所有 dsh 系
项目生效（维护者 2026-11-20 拍板）。

## 形态

1. **一对一替换**（首选）。上游插件 A 的任何行为要改动 → 交出我们
   自己的插件 A1，禁用 A、装 A1。A1 是 fork/自写的完整插件，不存在
   "原件还在、打补丁盖住"的状态。替换件命名 `dsh-web-*`，文件头注
   明 fork 自哪个上游包、对哪个版本，升级上游时按此回 diff。
2. **减法**（`disabled`）。不要的上游插件在 profile 分层里划掉——
   它根本没被加载，是声明式缺失，不是覆盖。
3. **新增**（`insert`/自有插件包）。上游没有的能力写成自己的
   插件插进树（activity/branding/mcp/recover、nav/browser 等）。

## 替换清单（#92 执行）

| 上游件 | 替换件 |
|---|---|
| `ui-plugin-market` / `plugin-market` | `dsh-web-market`（统一市场，顺手消化 patch-plugin-catalog 的 forge 隐藏） |
| `ui-sidebar-browser` | `dsh-web-browser-sidebar`（fork，改地址栏走本地 view.html） |
| `ui-entry-customization` | `dsh-web-entry`（fork，去掉「浏览更多插件」项） |
| `agent-default-model` | `dsh-web-default-model`（读配置中心定默认档） |
| `llm-pi-ai` | `dsh-web-llm`（fork，intranet provider + 档位清单做成默认值；若上游暴露 provider 注册 API 则可不 fork、由默认模型插件注册，实现时先查） |
| `ui-settings-general` | 欢迎版本改走 `dsh-web-intranet-conf` 或并入 default-model 插件，实现时定归属，不混 patch config |

## 禁止

- 文件手术：改 `node_modules` 里上游 build 产物（`patch-*.py` 替换
  client.js）。历史三个手术全部按上表退役。
- config 注入改上游插件行为：要动行为就替换，config 只允许放真正
  的部署参数（端口、路径这类每个部署都不一样的值）。
- 新增禁用项进 `admin-patch.mjs` 分组清单并注明被平台哪部分接管。
