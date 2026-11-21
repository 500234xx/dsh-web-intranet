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

## 替换清单（#92 落地）

| 上游件 | 替换件 | 状态 |
|---|---|---|
| `ui-plugin-market` | `dsh-web-market`（统一市场：插件/技能/MCP/套件按 `dsh.kind` 分组） | 已替换；`plugin-market` 宿主保留（agent 市场搜索工具） |
| `ui-sidebar-browser` | `dsh-web-browser-sidebar`（自写；iframe 固定走实例 Chromium 的 view.html） | 已替换 |
| `ui-entry-customization` | `dsh-web-entry-menu`（自写；同一菜单形状去掉「浏览更多插件」行） | 已替换 |
| `agent-default-model` | `dsh-web-default-model`（`ctx.provide` 同名服务；默认档读平台配置中心） | 已替换 |
| `llm-pi-ai` | 保留 + patch config 喂 provider 定义 | 不替换：`ctx.llm.registerAdapter` 要自带整个 openai 适配引擎（流式/重试/工具调用），fork = 重写 LLM 客户端零收益；`providers` 声明属部署拓扑（baseURL/密钥 env/档位清单）|
| `ui-settings-general` | 保留 + patch config 喂 `welcomeNoticeVersion` | 不替换：版本号是部署参数 |

## 官方目录裁剪

官方目录包经「删目录 + 影子包」两步原生裁剪，无文件手术：

- **镜像层**（`market-bundles.py` + Dockerfile）：官方目录里全部
  可选 bundle 的 `node_modules` 目录直接删除（系统件
  base/web-app/terminal/worktree 保留）；内网可用的九个
  （auto-review、voice-input、session-titles、recommendations、
  cot-translation、session-search、badge-skill、ralph、
  inspector-profile）先连依赖闭包打成 tgz 随镜像带走，
  `market-sync` 服务部署时发进 verdaccio——这些包经由统一市场
  正常安装，装完出现在「已安装」列表。
- **目录层**（`dsh-official-bundles-shim/`）：删了目录的包不产卡，
  但 `OFFICIAL_ON_DEMAND_CATALOG` 常量（subagent-claude-code 与
  subagent-codex，指向 GitHub 的按需安装目录，内网走不通）仍被
  `dsh-plugin-manager` 枚举为 `availability: 'missing'` 死卡。
  这个常量是库级数据，唯一消费方是 plugin-manager 的一个
  import——影子包利用 node 就近解析：放在
  `dsh-plugin-manager/node_modules/@deepseek-ai/dsh-official-bundles/`，
  只遮 plugin-manager 的解析结果，`OFFICIAL_ON_DEMAND_CATALOG`
  置空、其余导出原样转发上游包。`dsh-app-boot` 等其他消费方
  仍解析到上游原包；上游新增导出时具名 import 响亮报错，照
  名单补齐即可。上游哪天提供 catalog 的配置口或 cordis 接缝，
  再迁走。

## 禁止

- 文件手术：改 `node_modules` 里上游 build 产物（`patch-*.py` 替换
  client.js）。一律禁止，无例外——库级数据没有 cordis 接缝时走
  node 解析层（影子包）替代。
- config 注入改上游插件行为：要动行为就替换，config 只允许放真正
  的部署参数（端口、路径这类每个部署都不一样的值）。
- 新增禁用项进 `admin-patch.mjs` 分组清单并注明被平台哪部分接管。
