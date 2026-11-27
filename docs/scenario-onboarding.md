# 信通千问（DSH 平台）业务场景与扩展能力接入手册

> **正式图文版交付件**：同目录 [DSH平台场景接入手册.docx](DSH平台场景接入手册.docx)（由 `deploy/build_manuals.py` 同源生成）。
> **架构铁律**：平台底座仓（`dsh-web-intranet`）严守通用边界，不含任何具体业务场景代码；垂直业务场景（如 `dsh-supervision`、知识工程、设备巡检、招采辅助等）一律采用独立仓库或标准能力包形态，通过本手册定义的标准契约挂载运行。

---

## 第一章：接入形态全景与技术选型矩阵

信通千问平台围绕「个人智能体容器 + 同源业务服务代理 + 统一组织授权目录 + 受控安全沙箱」提供 **六种标准接入与扩展形态**。业务团队可根据交互复杂度、是否需要独立持久化数据库及是否对接存量老系统按需单选或组合使用：

| 接入形态 | 适用业务诉求 | 用户侧呈现位置 | 权限与分发粒度 | 典型代表样例 |
|---|---|---|---|---|
| **形态 1：独立前端业务应用（App Plugin）** | 需要专属多页签工作台、复杂表单抽屉、图表驾驶舱与角色流转状态机 | 左侧一级主导航栏（位于「工具箱」下方，按组织自动挂载） | `/ops` 按 ISC 四级组织子树或指定账号授权 | 智慧督办（`dsh-web-supervision`） |
| **形态 2：独立业务后端服务（Scenario Service）** | 需要独立业务数据库表、定时任务、复杂审批引擎或跨人数据汇聚 | 统一经 `/services/<服务名>/*` 同源暴露，并在 `/ops` 健康墙监控 | 共用 `dsh-platform-session` 浏览器会话与实例安全令牌 | 督办后端（`supervision:8000`） |
| **形态 3：专业技能包（Skill）** | 沉淀标准化作业流程、公文/报告体例规范、Python 数据处理或排版脚本 | 对话底部「技能」菜单、数字员工默认装备、「能力广场」 | 个人工坊自用 / 申请上架本部门或本单位 / `/ops` 全局发布 | `skill-sgcc-gongwen`、`.zip` 多文件技能包 |
| **形态 4：受控连接器（MCP Server）** | 为智能体提供精准实时查询、计算核验或桥接内网既有业务 API | 对话底部「连接器」菜单、数字员工默认装备、「能力广场」 | 容器出站白名单校验 + 实例令牌或掩码密钥头注入 | `mcp-office-toolkit`、`mcp-enterprise-utils` |
| **形态 5：专属数字员工（Agent Preset）** | 面向特定岗位固化角色职责说明、开场引导语、专属技能包与连接器组合 | 新建对话首屏卡片网格、会话左上角铭牌、左侧按员工分组列表 | 个人工坊 0 秒热生效 / 部门或单位级共享上架 | 公文拟稿专员、制度与合同审校顾问 |
| **形态 6：受控网页自动化（Playwright + 凭据代填）** | 存量老旧内网 Web 系统尚无 API 接口，需智能体代为打开网页巡检、填表或摘编 | 对话右侧只读「网页操作」实况面板 + `/ops` 逐帧红框合规审计 | 容器出站域名白名单放行 + 个人「自动登录凭据」内核隔离代填 | 内网门户采编专员（`portal-inspector`） |

> **复合场景推荐范式**：重度业务场景推荐采用 **「独立仓库 = 前端业务应用插件（形态 1）+ 独立 FastAPI 后端服务（形态 2）」**，需要智能问答或智能填报辅助时由场景后端直连底座唯一模型网关；轻中度办公赋能场景推荐采用 **「连接器 MCP（形态 4）+ 专业技能包 Skill（形态 3）+ 数字员工 Preset（形态 5）」** 组合，零前端开发即可快速投产。

---

## 第二章：前端业务应用插件（App Plugin）开发规范

重界面业务应用本质上是一个声明了 `"appKind": "business-app"` 的标准 Cordis/DSH 插件包（参考脚手架 `deploy/instance/plugins/dsh-web-sample` 及生产级样板 `../dsh-supervision/plugin/dsh-web-supervision`）。

### 2.1 标准包目录结构

```text
dsh-web-<scenario>/
├── package.json          # 声明 kind="plugin", appKind="business-app" 及客户端注入依赖
├── cordis.patch.yml      # 将 ./host.js 插入宿主插件树
├── host.js               # Node 宿主侧：仅做侧栏待办角标（SideBadge）等轻量只读代理
├── build.mjs             # esbuild 打包脚本：编译 React 组件与 @dsh-web/ui 为 lib/client.js
├── locale/
│   └── zh.json           # 侧栏菜单中文名称等本地化词条
├── vendor/
│   └── ui-kit/           # 同步引入平台青衡设计系统（@dsh-web/ui）源码与令牌
├── src/
│   └── client.jsx        # 浏览器端入口：注册左侧一级导航图标、角标与主工作区面板
└── lib/
    └── client.js         # 构建产物（包裹 window.__ModuleLoader__.load 协议）
```

### 2.2 `package.json` 与 `cordis.patch.yml` 契约

1. **`package.json` 关键字段**：
```json
{
  "name": "dsh-web-myscenario",
  "version": "1.0.0",
  "type": "module",
  "files": ["package.json", "cordis.patch.yml", "host.js", "lib/client.js", "locale/"],
  "dsh": {
    "kind": "plugin",
    "appKind": "business-app",
    "title": "示例业务应用",
    "description": "按 ISC 组织树授权自动挂载侧栏的独立业务应用",
    "bundle": { "patch": "./cordis.patch.yml" },
    "client": {
      "entry": "./lib/client.js",
      "inject": ["ui.sidebar", "ui.workspace"]
    }
  }
}
```
2. **`cordis.patch.yml`**：
```yaml
- insert:
    - id: dsh-web-myscenario
      name: ./host.js
```

### 2.3 浏览器端打包与同源会话通信（`@dsh-web/ui`）

- **模块包装铁律**：DSH 客户端静态资源采用字节流拼接下发，`build.mjs` 必须将 `esbuild`（`format: 'cjs'`, `external: ['react', 'react-dom', 'react/jsx-runtime']`）编译产物包裹在 `window.__ModuleLoader__.load({ id: 'dsh-web-myscenario', factory: (require) => { var module = { exports: {} }; var exports = module.exports; ... return module.exports; } })` 中，严禁直接输出裸 ESM 或裸 CJS。
- **视觉与交互一致性**：所有弹窗（`Modal`）、抽屉（`Drawer`）、人员选择器（`PersonPicker` / `Combobox`）、无框指标条（`MetricStrip`）、表格（`DataTable`）统一消费 `@dsh-web/ui` 青衡设计系统并包裹在 `<QinghengRoot>` 下；严禁在源码中硬编码十六进制色值、虚线边框或装饰性 Emoji（提交前执行 `node tools/ui-lint.mjs src` 校验）。
- **同源 API 调用与零竞争会话预热**：前端页面统一通过 `@dsh-web/ui` 导出的 `platformFetch('/services/<name>', '/api/...', options)` 发起请求。`platformFetch` 内置跨插件全局共享的 `warmSession` 状态机，自动完成 `dsh-platform-session` Cookie 校验与单次无感 OAuth 续期。

### 2.4 宿主侧 `host.js` 与令牌卫生（Token Hygiene）规范

为防止智能体在对话执行 Shell 命令时通过环境变量窃取实例身份令牌，平台在启动容器主进程前已执行 `env -u JUPYTERHUB_API_TOKEN`，并将实例令牌安全存入不可枚举的全局内存符号 `Symbol.for('dsh.hostHubToken')`。若插件 `host.js` 需代表当前用户向后端拉取侧栏待办数字角标，**必须**按如下标准方式读取令牌：

```js
import fs from 'node:fs';

const HOST_TOK_SYM = Symbol.for('dsh.hostHubToken');
function readHostHubToken() {
  if (typeof globalThis[HOST_TOK_SYM] === 'string' && globalThis[HOST_TOK_SYM]) {
    return globalThis[HOST_TOK_SYM];
  }
  const tokFile = process.env.DSH_HOST_HUB_TOKEN_FILE || '/tmp/.dsh-host-hub.tok';
  try {
    if (fs.existsSync(tokFile)) {
      const tok = fs.readFileSync(tokFile, 'utf8').trim();
      try { fs.unlinkSync(tokFile); } catch {}
      if (tok) {
        Object.defineProperty(globalThis, HOST_TOK_SYM, { value: tok, writable: false, enumerable: false, configurable: false });
      }
      return tok;
    }
  } catch {}
  return '';
}
```

---

## 第三章：独立业务后端服务（Scenario Service）接入规范

### 3.1 Docker Compose 叠加编排与自动服务登记

业务场景仓在根目录提供叠加编排片段 `compose.yml`，不修改底座 `deploy/docker-compose.yml`：
1. 服务接入 `internal` 网络，暴露 `/healthz` 健康检查端点（返回 `200 {"ok": true}`）；
2. 通过为 `platform` 追加环境变量 `DSH_SEED_SERVICES`（如 `'[{"name":"myscenario","url":"http://myscenario:8000","token":"${DSH_MYSCENARIO_API_TOKEN}","title":"我的业务场景"}]'`）完成自注册，或在 `/ops → 运行总览` 界面手工登记获取服务令牌；
3. 在路由注册时同时挂载根路径 `""`（容器内网直连）与 `/services/myscenario`（浏览器经 Hub 同源代理）双前缀。

### 3.2 统一身份核验与只读消费 ISC 组织名录

- **双通道鉴权**：
  - **浏览器通道（读写业务操作）**：读取请求 Cookie 中的 `dsh-platform-session`，使用共用签名密钥 `DSH_PLATFORM_SECRET`（`itsdangerous.TimestampSigner`，`max_age=86400`）验签获取用户名；
  - **实例通道（仅限侧栏角标等只读查询）**：读取 `Authorization: token <tok>` 向 `http://hub:8081/hub/api/user` 核验令牌属主，实例通道严禁放行审批、删除等高危写接口（应返回 `403`）。
- **严禁直连底座表 SQL**：业务后端需要组织架构树、人员真实姓名、部门归属或平台管理员身份时，**100% 通过自身服务令牌调用底座标准只读接口**：
  - `GET http://platform:8000/api/idp/directory`（获取完整 ISC 四级组织树与启用人员名录，建议做 10~15 秒内存缓存）；
  - `GET http://platform:8000/api/idp/user_groups/{username}`（查询是否包含 `platform-admin`）。
- **数据库逻辑分域**：若复用 `platform-db` PostgreSQL 实例，业务表必须使用专属命名前缀（如 `sup_*`、`kb_*`）并配置独立的 Alembic 版本表（如 `version_table = "kb_alembic_version"`）。

### 3.3 直连唯一模型网关与响亮报错（Fail-Loud）

业务后端的智能抽取、润色、质检与问答能力直接通过内网调用 `DSH_LLM_GATEWAY_URL`（`http://model-gateway:4000/v1/chat/completions`，模型名统一传 `DSH_PLATFORM_MODEL` 默认 `dsh-default`）。调用超时或返回格式异常时，必须向前端返回明确中文错误码并由前端展示「重试」按钮，**严禁在后端用正则表达式切行或硬编码假文本静默兜底**。

---

## 第四章：专业技能包（Skills）开发与分发规范

当业务诉求是教会智能体遵循特定行业标准、公文版式、核算规则或执行固定 Python 数据处理脚本时，优先封装为 **Skill（技能包）**。

### 4.1 单文件技能与多文件 `.zip` 技能包结构

```text
skill-power-inspection/
├── SKILL.md              # 必需：含 YAML Frontmatter (name, description) 与分步操作指令
├── scripts/              # 可选：随技能下发至容器内可直接运行的 Python / Shell 辅助脚本
│   └── check_topology.py
└── resources/            # 可选：标准表头定义、校验规则 JSON 或示例模板
    └── rules.json
```

`SKILL.md` 编写要点：
```markdown
---
name: skill-power-inspection
description: 通信机房巡检台账完整性稽核与缺陷分级汇总规范
---

# 通信机房巡检台账稽核规范

1. **读取与校验**：优先执行技能同目录下的 `python3 scripts/check_topology.py <输入台账.xlsx>` 核查必填列与数值范围。
2. **输出成稿**：按「重大隐患 / 一般缺陷 / 已闭环项」三级结构生成 `.docx` 巡检报告，需要核验版式时调用容器内置 `office_render` 工具。
```

### 4.2 两种投放路径

1. **敏捷试用与部门共享（免运维打包）**：业务骨干进入 **「工具箱 → 我的工坊 → + 新建技能」**，直接粘贴 Markdown 或拖拽上传 `.zip` 压缩包，点击保存即可在本人对话中实测；确认无误后点击 **「申请上架」** 选择「本部门」或「本单位」，管理员在 `/ops` 批准后自动分发给范围内全体员工。
2. **平台级预置或 `.tgz` 正式发布**：打包为 `package.json` 含 `"dsh": { "kind": "skill", "title": "...", "description": "..." }` 且包根含 `SKILL.md` 的 `.tgz` 包，由管理员在 `/ops → 能力与授权` 上传并勾选可见组织与默认启用。

---

## 第五章：连接器服务（MCP Server）开发与安全接入

当智能体需要实时查询外部业务库、执行高精度确定性计算（如金额税率、排期日历、文档比对）或调用内网微服务时，封装为 **Streamable-HTTP MCP 服务**（参考实现：`deploy/platform/app/toolkit_mcp.py`）。

### 5.1 标准 JSON-RPC 2.0 协议契约

连接器仅需暴露一个支持 `POST` 的 HTTP 端点（例如 `http://my-mcp-svc:8090/mcp`），处理以下标准方法：
- `initialize`：返回 `protocolVersion`（`"2024-11-05"`）、`capabilities: {"tools": {"listChanged": false}}` 与 `serverInfo`；
- `notifications/initialized`：返回 HTTP `202 Accepted`；
- `tools/list`：返回 `{"tools": [{"name": "...", "description": "...", "inputSchema": {"type": "object", ...}}]}`；
- `tools/call`：读取 `params.name` 与 `params.arguments`，返回 `{"content": [{"type": "text", "text": "..."}], "isError": false}`。

### 5.2 最小 Python FastAPI 连接器参考骨架

```python
from fastapi import FastAPI, Request, Response

app = FastAPI()
TOOLS = [{
    "name": "query_device_ledger",
    "description": "按设备编码查询机房台账状态与维保到期日",
    "inputSchema": {
        "type": "object",
        "properties": {"device_code": {"type": "string", "description": "设备唯一编码"}},
        "required": ["device_code"],
    },
}]

@app.post("/mcp")
async def mcp_endpoint(request: Request):
    body = await request.json()
    method, mid = body.get("method", ""), body.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "mcp-device-ledger", "version": "1.0.0"},
        }}
    if method.startswith("notifications/"):
        return Response(status_code=202)
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        args = (body.get("params") or {}).get("arguments") or {}
        code = args.get("device_code", "")
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "content": [{"type": "text", "text": f"设备 {code} 状态：在运正常，维保至 2027-06-30"}],
            "isError": False,
        }}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "method not found"}}
```

### 5.3 网络白名单放行与双重鉴权配置

1. **防火墙白名单（必配）**：由于实例容器默认执行出站拒绝（Default Deny），若连接器部署在容器外部内网主机（如 `10.20.30.40:8090`），管理员须先在 **`/ops → 网络与凭据 → 容器出站白名单`** 添加放行规则（目标 `10.20.30.40:8090`，协议 `tcp`）。
2. **鉴权模式 A（透传当前登录员工身份）**：在目录包 `package.json` 的 `dsh.mcp.headers` 中配置 `"Authorization": "token ${JUPYTERHUB_API_TOKEN}"`，宿主挂载时自动从安全内存注入真实实例令牌，MCP 服务回查 Hub 即可精确识别当前提问人身份并做行级数据鉴权。
3. **鉴权模式 B（外部系统固定 API Key 掩码托管）**：在「我的工坊 → 接入连接器」配置自定义 Header（如 `X-API-Key`），平台加密入库并在前端单向掩码隐藏，上架后员工可安全调用但无法查看密钥明文。

---

## 第六章：数字员工组装与受控网页自动化（Playwright）集成

### 6.1 数字员工预设（Preset）组装规范

数字员工通过声明式 JSON 将「岗位职责说明 + 技能列表 + 连接器列表 + 受控浏览器开关」组合为开箱即用的专业助手。在 `.tgz` 目录包的 `package.json` 中声明如下：

```json
{
  "name": "preset-grid-dispatcher",
  "version": "1.0.0",
  "dsh": {
    "kind": "preset",
    "title": "运行值班助理",
    "description": "结合监控连接器与应急技能辅助生成值班交接日志",
    "preset": {
      "presetId": "grid-dispatcher",
      "title": "运行值班助理",
      "avatarChar": "值",
      "roleTitle": "生产调度 · 值班日志与异常初判",
      "welcomePrompt": "您好，我是运行值班助理，可协助核查告警台账并编制交接班简报。",
      "starterPrompts": ["汇总今日核心告警并生成交接班简报 .docx"],
      "skills": ["office-docx", "skill-emergency-drill"],
      "mcps": ["platform", "mcp-device-ledger"],
      "playwright": false,
      "systemPrompt": "你是运行值班助理，所有告警数据必须调用连接器核实，严禁编造。"
    }
  }
}
```

### 6.2 存量内网 Web 系统受控网页自动化（Playwright）接入四步法

针对暂无后端 API 的老旧内网门户或业务系统，平台内置了带安全审计门面的受控浏览器通道（`browser-gate.mjs`）：
1. **第一步：登记目标系统出站白名单**：管理员在 `/ops → 网络与凭据` 将目标内网系统域名或 IP:端口加入白名单（未在白名单内的网址将被 8931 安全门面直接拦截并明确报错）。
2. **第二步：对接统一认证自动代填（免暴露密码）**：若目标系统跳转官方 ISC 单点登录页，引导试用员工在左下角 **「个人设置 → 自动登录凭据」** 保存本人认证口令。当受控浏览器导航命中官方登录源且检测到密码框时，安全门面在 Chromium CDP 内核层自动完成账号口令填充提交——**密码明文零进大模型上下文、零进对话记录、零进截图**。
3. **第三步：绑定数字员工与网页操作技能**：创建专属数字员工并开启 **「网页自动操作」**（`playwright: true`），同时配套编写一份 `Skill` 明确目标系统的入口 URL、核心菜单文字标识与异常停止准则（遇到验证码或未知权限拦截时立即停止并报告用户，禁止死循环重试）。
4. **第四步：右侧实况查阅与合规回放验证**：会话执行网页操作期间，员工可在对话右侧只读 **「网页操作」** 面板实时查看每一步红框标注画面；无任务闲置满 2 分钟后 Chromium 自动销毁释放内存；全部关键帧自动同步至 `/ops → 行为审计` 供合规回放。

---

## 第七章：打包发布、灰度授权与上线核验十项清单

新业务场景或扩展能力包投产前，请逐项核对以下十项门禁：

1. **底座零污染检查**：确认 `dsh-web-intranet` 无任何业务场景专属代码或硬编码业务表名；
2. **设计系统与文案门禁**：前端插件通过 `node tools/ui-lint.mjs src`（零 Emoji、零硬编码色值、零虚线框、零裸露技术黑话）；
3. **令牌卫生检查**：`host.js` 使用 `Symbol.for('dsh.hostHubToken')` 读取宿主令牌，不依赖已剥离的 `process.env.JUPYTERHUB_API_TOKEN`，且实例通道写接口严格返回 `403`；
4. **组织范围隔离验证**：在 `/ops → 能力与授权` 上传 `.tgz` 后显式勾选目标 ISC 组织（如 `o1`），使用目标组织内外两套账号登录验证「授权组织自动可见、范围外账号侧栏不显示且直连返回 `403`」；
5. **同源会话零竞争验证**：冷启动首次登录与同浏览器切号登录时，所有接口稳定无 `400/401` 闪烁；
6. **模型调用响亮报错（Fail-Loud）**：断开或模拟模型异常时，界面展示清晰中文提示与「重试」按钮，无任何伪造假数据兜底；
7. **浮层与键盘无障碍验证**：抽屉内打开下拉框或二次确认弹窗时层级清晰不裁剪，按 `Escape` 仅逐层关闭最顶层浮层；
8. **出站白名单最小化**：外部 MCP 或受控网页目标均已在 `/ops` 精确登记域名/IP 与端口；
9. **健康探针接入**：独立后端服务已暴露 `/healthz` 并在 `/ops → 运行总览` 健康状态列表显示绿色「正常 (200)」；
10. **自动化测试与手册齐备**：单元测试、真实浏览器端到端走查全绿，并同步提供面向试用人员的操作手册。
