# A7 内网版裁剪清单

2026-11-19 起，只关闭必须使用互联网的能力。定时任务、插件管理、内网抓取、本地反馈和用户自己添加的内网 MCP 已恢复。自写标题插件已撤。仍关闭的项以下表为准，生成逻辑在 `deploy/instance/admin-patch.mjs`。下文旧表里与此冲突的句子不再有效。

逐项记录每个"内网里用不了或不该出现"的功能是怎么去掉的。
机制只有两类：**profile 补丁禁用插件**（不动 DSH 源码），或
**web profile 本来就不挂该插件**（天然不存在）。裁剪生效在
`deploy/instance/start.sh` 生成的管理补丁（`/tmp/dsh-admin.patch.yml`）里。

| 验收项 | 结论 | 涉及的插件 |
|---|---|---|
| DeepSeek 账号登录 | 补丁禁用 | `deepseek-account`、`llm-deepseek-account`、`llm-deepseek`（API Key provider）、`deepseek-llm-api-extensions`、`ui-settings-account`、`ui-account-notifications` |
| 公网搜索和网页抓取 | 补丁禁用 | `web-search-deepseek`、`web-deepseek-api`（搜索/抓取 provider）、`web-fetch-http`、`tool-web`（模型侧工具）、`ui-settings-web-search` |
| 遥测 | 补丁禁用 | `otel`、`session-telemetry-otel`、`session-log-deepseek`（会话日志回传）。`desktop-product-telemetry`、`product-analytics` 在 web profile 下本来就 disabled |
| 反馈上报 | 补丁禁用 | `message-feedback`、`ui-message-feedback`、`command-feedback` |
| 插件市场 | 见下 | `ui-plugin-manager`、`ui-settings-plugins`、`plugin-package-inventory-deepseek`（市场包索引源）补丁禁用；`plugin-market`、`plugin-market-index`、`client-ui-plugin-market`、`experimental-plugin-market-bundle` 包存在但 web profile 不挂，天然不存在 |
| 用户自行安装插件 | 补丁禁用 | `plugin-manager`/`tool-plugin-manager` 在 web profile 本来就 disabled；另禁 `plugin-inventory`、`ui-settings-plugin-inventory`、`entry-customization`（可自行创建插件的入口），用户侧无任何插件安装/创建入口 |
| 浏览器操控 | 天然不存在 | `dsh-computer-use`（电脑/浏览器操控 provider 注册）不在 web profile 挂载列表 |
| 电脑操控 | 天然不存在 | 同上，`computer-use` 未挂载；`ui-sidebar-browser` 在 web profile 本来就 disabled |
| 定时任务 | 补丁禁用 | `schedule`（定时提醒/任务）、`ui-schedule`（任务管理页）。`jobs`/`tool-jobs`/`ui-jobs` 是智能体后台任务不是定时任务，保留 |
| GitHub 评审 | 天然不存在 | `dsh-experimental-forge-github` 包存在但 web profile 不挂 |
| 首次"预览提示" | 补丁配置 | `ui-settings-general.welcomeNoticeVersion` 直接置 `9999-12-31.1`（视为全部版本已读） |
| 首次"登录 DeepSeek 账号或填 API Key" | 补丁禁用 | 弹窗由账号/模型 provider 体系触发；`deepseek-account`、`llm-deepseek-account`、`llm-deepseek` 禁用后不再出现，且模型已由 `agent-default-model` 指定 intranet provider |
| 产品名显示为 "DSH" | 插件转换 | `dsh-web-branding` 插件经 `webServer.tapIndex` 把 `<title>` 换成 `DSH`（官方给的 index 转义口，不改包内文件）；`ui-brand-official` 补丁禁用去掉品牌图 |

## 只靠配置去不掉的项

暂无需要向维护者报告的项。两点边界说明：

- `<title>` 是前端静态 index.html 里的字面量，改它用的是
  `tapIndex`（官方文档里明确标注的 index 转义口），属于运行时转换，
  不算改 DSH 源码。
- 客户端包内的少量文案（如个别设置页字符串）仍可能含 "DeepSeek"，
  验收项要求的是产品名显示，标题与品牌图已处理；若试用时发现具体
  残留文案再按实际位置评估。

## 保留能力核对

对话、读写文件、执行命令、终端、技能、子智能体、文件上传下载、
会话历史均未动；模型工具列表实测 22 项（bash/read/write/edit/
glob/grep/skill/subagent/todo/goal/jobs/workflow/agents 等），
无任何 web 抓取、账号、市场、反馈、定时类工具。
