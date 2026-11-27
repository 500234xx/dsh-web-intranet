# 信通千问（DSH 平台）业务场景与扩展能力接入手册

> **正式图文版交付件**：同目录 [DSH平台场景接入手册.docx](DSH平台场景接入手册.docx)（由 `deploy/build_manuals.py` 同源生成）。
> **定位**：面向研发与实施团队，覆盖在「信通千问」底座之上接入 **前端业务应用、独立后端服务、Skills 技能包、MCP 连接器、数字员工 Preset、受控 Playwright 网页自动化及 OnlyOffice 协同文档** 的完整规范。

---

## 一、全类型接入形态选型表

| 接入类型 | 典型场景举例 | 用户在哪里用 | 核心安全与挂载机制 |
|---|---|---|---|
| **1. 前端业务应用 (`App Plugin`)** | 智能督办、运检工作台、项目管理等带专属界面的独立应用 | 左侧主导航栏自动平铺显示（与资料库、工具箱同级） | 管理后台按 ISC 部门组织树授权；复用 `@dsh-web/ui` 设计系统 |
| **2. 独立场景后端 (`Scenario Service`)** | 场景自管数据库表、多人审批流、定时任务与复杂报表接口 | 同源暴露在 `/services/<服务名>/*` | 共享 `dsh-platform-session` 登录态；只读调用底座 `/api/idp/directory` 组织人员接口 |
| **3. 技能包 (`Skill`)** | 某专业的制度审校规则、公文格式要求、Python 表格处理脚本 | 对话框左下角「技能与工具」或绑定进数字员工 | 单个 `.md` 或带 `scripts/` 的 `.zip/.tgz` 包；支持个人工坊上传或管理后台网页直建 |
| **4. 工具连接器 (`MCP`)** | 实时查内网业务库接口、精确公式换算、外部系统数据查询 | 对话框左下角「技能与工具」或绑定进数字员工 | 标准 `streamable-http` JSON-RPC 2.0；经 `egress-proxy` 联网控制放行；密钥单向掩码存储 |
| **5. 数字员工 (`Preset`)** | 针对具体岗位打包好的虚拟专员（如合同审校顾问、周报秘书） | 新建对话九宫格 + 左侧会话按员工分组 | 管理后台网页可视化新建/编辑（或员工一句话 AI 生成后申请上架），0 秒生效 |
| **6. 网页自动操作 (`Playwright`)** | 暂无接口的老旧内网网页巡检、自动登录查表、公开网页检索 | 对话框左下角「网页操作」开关 + 右侧实时截图栏 | `8931` 安全门面 + `egress-proxy` 双模实时放行 + ISC 托管密码内核免明文代填 + 逐帧红框审计 |

---

## 二、前端业务应用插件（App Plugin）开发规范

1. **目录结构**（参考脚手架 `deploy/instance/plugins/dsh-web-sample/`）：
   - `package.json`：声明 `"dsh": { "kind": "plugin", "appKind": "business-app", "title": "应用中文名", "bundle": { "patch": "./cordis.patch.yml" }, "client": { "platform": "web", "inject": [...] } }`；每次更新代码发包时递增 `version`（如 `1.0.1 -> 1.0.2`），确保用户实例无冲突升级。
   - `cordis.patch.yml`：`- insert: [{ id: <包名>, name: ./host.js }]`。
   - `lib/client.js`：用 `esbuild` 打包 React 代码并包裹在 `window.__ModuleLoader__.load({ id, factory })` 内，统一使用 `@dsh-web/ui` 的 `platformFetch('/services/<服务名>', '/api/...')` 发起同源 API 请求（内置全局单飞 `warmSession`，自动防止并发鉴权冲突）。
   - `host.js`：实例已剥离 `process.env.JUPYTERHUB_API_TOKEN` 环境变量，宿主侧向后端查询待办角标时，统一从 `globalThis[Symbol.for('dsh.hostHubToken')]`（或启动瞬态文件 `/tmp/.dsh-host-hub.tok`）读取令牌。

---

## 三、独立场景后端服务接入规范

1. **容器编排与服务登记**：场景仓库自备 `compose.yml` 接入 `dsh-web-internal` 网络，提供 `GET /healthz` 健康检查接口；可通过环境变量 `DSH_SEED_SERVICES` 自动注册，或在「管理后台 → 应用与能力中心 → 后端服务路由配置」界面手动登记并获取服务令牌。
2. **统一登录态与 ISC 组织名录**：
   - 浏览器端请求统一校验 `dsh-platform-session` 签名 Cookie；实例代理角标请求校验 Hub Token，且**所有修改数据的写接口必须限制仅浏览器端可调（实例通道返回 `403`）**。
   - **严禁直接连底座数据库表查用户**，统一调用底座标准接口 `GET http://platform:8000/api/idp/directory` 获取四级组织树与人员信息。
3. **数据库与大模型调用**：使用场景专属表前缀（如 `sup_*`）；AI 调用统一走 `DSH_LLM_GATEWAY_URL`（逻辑模型名 `dsh-default`），遵循 **异常直报可重试、绝不硬拼假数据兜底** 原则。

---

## 四、Skills 技能包与 MCP 连接器接入规范

### 4.1 技能包（`Skills`）
- **极简方式**：直接在「管理后台 → 应用与能力中心 → + 新建技能」或员工「我的工坊 → + 新建技能」粘贴 Markdown 作业规范即刻生效。
- **带脚本的复合技能包（`.zip` / `.tgz`）**：根目录放置 `SKILL.md`（顶部含 `name`、`description` 头信息），同级可放 `scripts/*.py`（容器内已预装 `python-docx`、`python-pptx`、`openpyxl`、`pandas`、`matplotlib`、`pdfplumber` 及 LibreOffice 渲染工具 `office_render` / `office_recalculate`）。

### 4.2 工具连接器（`MCP streamable-http`）
- 服务实现单个 HTTP `POST /mcp` 接口（支持 `initialize`、`notifications/initialized`、`tools/list`、`tools/call`）。
- 若连接器部署在外部内网服务器，在严格白名单模式下仅需在「管理后台 → 模型、联网与审计 → 联网访问控制」添加目标 IP 或域名，**0 秒实时放行，无需重启任何用户工作台**。

---

## 五、数字员工组装、受控 Playwright 网页操作与 OnlyOffice 协同能力

1. **数字员工（Preset）**：既可在管理后台网页直接可视化新建全公司官方数字员工，也可打包为 `dsh.kind = "preset"` 的 `.tgz` 包导入；配置项包含名称、单字头像、职责头衔、3 条开场示例提问（`starterPrompts`）、岗位职责说明、绑定技能列表及是否默认开启网页操作。
2. **受控 Playwright 网页自动化接入四步曲**：
   - **① 联网策略配置**：平台内置 `egress-proxy` 双模受控代理——在「默认放行模式」下可直接访问公开网页与搜索引擎；在正式封闭内网切至「严格白名单模式」后，只需填写内网目标系统根域名或网段（自动兼容子域名及页面静态资源，0 秒生效免重启，后台自带一键连通性测试）。
   - **② 单点登录密码免明文代填**：引导员工在左下角「设置 → 自动登录凭据」保存本人统一认证密码；当受控浏览器跳转到官方 `ISC_SSO` 登录页时，`browser-gate` 自动在浏览器底层代填登录，大模型上下文、日志与截图全程看不到明文密码。
   - **③ 编写页面操作技能**：在配套 `SKILL.md` 中写明目标内网系统的菜单路径与查询步骤，绑定给对应数字员工（如「内网门户采编专员」）。
   - **④ 实时画面与合规回放**：执行过程中员工右侧自动展示带红框高亮的每步截图，管理员可在「管理后台 → 安全审计回放」随时完整回看。
3. **复用底座知识库与 OnlyOffice 在线协同**：各场景与数字员工可通过内置 `platform` 工具通道检索授权的「个人空间」与「团队知识库」分块内容，生成的 `.docx / .xlsx / .pptx` 文件自动归入用户「我的空间」，支持直接在浏览器中通过底座 `OnlyOffice` 服务多人实时协同修订。

---

## 六、上线前八项自检清单

1. 底座仓库保持零具体业务代码，业务场景独立建仓；
2. 前端通过 `node tools/ui-lint.mjs` 检查（无 Emoji、无硬编码色值、无生僻技术黑话）；
3. 宿主 `host.js` 通过 `Symbol.for('dsh.hostHubToken')` 读取代理凭据，写接口拦截非浏览器调用；
4. 在管理后台勾选授权部门后，用外单位账号（如 `chengxiao`）验证无权限隔离拦截；
5. 大模型或外部接口异常时给出清晰中文提示并允许重试，不拼凑假数据；
6. 严格白名单模式下通过后台「测试连通性」确认目标系统可达；
7. `/healthz` 在管理后台顶栏「系统服务状态」显示正常；
8. 单元测试与真实浏览器主流程走查通过。
