# 词汇表

本仓库（底座）与场景仓库共用的术语。写 issue/PR/测试名时用这里的词，不自造同义词。

## 平台与部署

- **底座（dsh-web-intranet）**：多用户内网智能体平台的内核——账号/实例/模型/工具箱/审计。不含任何场景代码与测试。
- **场景（如 dsh-supervision）**：跑在底座上的业务插件，自带服务+插件+e2e+compose 片段，独立仓库。
- **三件通用接入**：场景接底座的唯一通道——`DSH_SEED_SERVICES`（服务接入注册表）、`DSH_PLUGINS`（构建上下文/预装名单）、`DSH_HEADLESS_INSERTS`（headless MCP 补位表）。
- **运营台（/ops）**：平台管理员的管理面：实例回收、模型分档、AI 用量、用户台账、工具箱货源、审计。
- **DSH 实例**：每用户一个的容器（`/user/<名>/`），对话/文件/终端/插件/浏览器。
- **模型档位（tier）**：深思/标准/疾速三档，档位→池映射经 litellm 热更新；用户在实例内选档。
- **池（pool）**：模型网关上的逻辑模型，实例只见档位不见池。
- **工具箱**：插件/技能/MCP 三类货物的统一下发通道：运营台上架 → verdaccio 存包 → `market_installs` 全员清单 → 实例启动履约。

## 身份与账号

- **ISC（统一权限平台）**：账号权威。经 `DSH_IDP=isc` 启用 IscAuthenticator；本地开发用 `deploy/mock-isc` 模拟。
- **平台会话（dsh-platform-session）**：平台签发、全平台服务共用的 cookie；hub 登出清理。
- **platform-admin**：平台管理员角色组（`platform_user_roles` 维护），运营台与场景管理页的门卫。

## 审计边界（2026-11 拍板）

- **平台审计（action_log）**：只记平台通道行为（login/logout/instance_*/command/file_write/fetch_url/browser_url/mcp_add/service_register…）。
- **场景业务过程**（审批链/填报历史等）：场景自身数据，不进平台审计，两向无管道。
