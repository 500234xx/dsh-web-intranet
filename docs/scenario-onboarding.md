# 信通千问（DSH 平台）业务场景与扩展能力接入手册

> **正式交付件**：同目录 [DSH平台场景接入手册.docx](DSH平台场景接入手册.docx) 与开箱即改脚手架压缩包 `docs/信通千问底座扩展开发手册与脚手架包.zip`（均由 `deploy/build_manuals.py` 同源生成）。
> **核心原则**：「信通千问」只做纯粹、稳固的多用户智能体平台底座（统一单点登录、四级组织权限树、每用户独立容器、双模联网代理、受控浏览器、OnlyOffice 协同知识库与统一模型网关）。**外部团队或业务部门在底座之上加能力、加脚本、加网页自动化、加独立业务系统，一律通过以下 6 类标准扩展接口挂载，无需修改底座仓库任何一行代码。**

---

## 一、底座扩展全景：别人想在上面加东西，该选哪一种？

按开发投入从轻到重（5 分钟 → 3 天），平台提供 6 种标准扩展路径：

| 扩展路径 | 典型业务诉求举例 | 是否需要写代码 | 在哪里上传/挂载 | 生效方式与权限控制 |
|---|---|---|---|---|
| **1. 纯规则或带脚本的技能包 (`Skill`)** | 公文审校规范；**用 Python 脚本自动核对 Excel 预算表、提取 PDF 台账、套红头 Word 模板** | 纯规则零代码；复合包附 `scripts/*.py` 脚本 | 员工「工具箱 → 我的工坊 → + 新建技能」或管理员「管理后台 → 应用与能力中心 → + 新建技能」直接拖入 `.md` 或 `.zip` | **0 秒热生效**（自动解压至容器 `~/.dsh/skills/<技能ID>/` 并赋执行权限），可按部门或全员授权 |
| **2. 受控网页自动操作 (`Playwright`)** | **自动打开暂无 API 的老旧内网 Web 系统巡检、登录查表、跨页抓取或公开网页检索** | 常规巡检零代码（写步骤说明）；复杂批处理可附 Python/Node 脚本 | 开启数字员工「网页操作能力」+ 绑定步骤 `Skill` + 后台配置联网域名 | 走容器本地 `8931(MCP)` / `9222(CDP)` 受控网关 + `egress-proxy` 实时放行 + `ISC_SSO` 免明文代填 + 逐帧红框审计 |
| **3. 工具连接器 (`MCP`)** | 让大模型实时查询部门现有 MySQL/达梦业务库、调用工单/ERP 微服务接口 | 任意语言写 1 个 `POST /mcp` HTTP 接口（约 60 行） | 个人「我的工坊 → + 接入连接器」填 URL 直连，或后台传 `.tgz` 正式上架 | 标准 `streamable-http` JSON-RPC 2.0；请求头密钥单向掩码加密；后台按组织树授权 |
| **4. 岗位数字员工 (`Preset`)** | 把角色指令 + 开场引导词 + 多个脚本技能 + 连接器 + 网页操作打包成专属岗位专员 | 零代码（支持「一句话智能生成配置」） | 员工工坊新建/申请上架，或管理后台「+ 新建数字员工」直接发布 | 0 秒出现在授权部门员工的新会话首屏九宫格 |
| **5. 独立业务场景应用 (`App Plugin + Service`)** | **像「智能督办」一样，在左侧主导航增加一级菜单、拥有多页签专属界面、独立后端服务与业务表** | 独立前后端仓库（React 插件 + FastAPI/Java/Go 后端） | 后端 `compose.yml` 叠加启动并在后台登记路由；前端打 `.tgz` 上传后台勾选开放部门 | 同源挂载于 `/services/<服务名>/*`，直接复用底座登录态 Cookie、四级组织架构树与大模型网关 |
| **6. 模板与团队知识库扩展 (`OnlyOffice + RAG`)** | 沉淀各部门标准合同/公文/PPT 母版与规章制度库供 AI 检索和多人在线修订 | 零代码 | 「资料库」或「管理后台 → 知识与模板治理」直接上传 | 自动切片建全文索引，`.docx/.xlsx/.pptx` 原生唤起 OnlyOffice 多人实时协同编辑 |

---

## 二、Skill 技能扩展详解（重点：带脚本与模板的复合技能包怎么整？）

当纯文字提示词不够用（例如需要**精确计算 Excel 跨表公式、解析复杂 PDF 报表、按像素级排版生成红头 Word / 图表 PPT、清洗 CSV 数据**）时，可以把 **说明文档 + Python/Shell/Node 脚本 + Office 模板文件** 打成一个普通的 `.zip` 压缩包上传。

### 2.1 标准 `.zip` 复合技能包目录结构

```text
excel-budget-checker.zip          # 直接压缩为普通 .zip（支持个人工坊与管理后台网页直接拖拽上传，≤ 8MB）
├── SKILL.md                      # 【必填】技能主指令文件：写明触发时机、脚本调用命令、输入输出约定
├── scripts/                      # 【可选】可执行脚本目录（平台下发时自动赋予 chmod 755 执行权限）
│   ├── check_table.py            # Python 数据核查/图表生成/文档转换脚本
│   └── export_helper.sh          # Shell 辅助脚本
└── resources/                    # 【可选】随包静态资源目录
    ├── 核查通报标准模板.docx     # 标准 Word / PPT / Excel 空白母版
    └── 科目映射字典.json         # 业务编码对照表或规则配置
```

### 2.2 每个用户容器已预装的开箱即用运行环境

脚本在每位员工相互隔离的专属工作台容器（Debian Bookworm + Python 3 + Node 22）内以非特权 `dsh` 用户执行，**无需再 `pip install` 即可直接 `import` 以下预装库**：

- **表格与数据分析**：`pandas`、`openpyxl`、`XlsxWriter`、`tabulate`
- **公文与演示文稿生成**：`python-docx`、`python-pptx`、`reportlab`、`markdown`、`pyyaml`
- **PDF 与网页解析**：`pdfplumber`、`pypdf`、`beautifulsoup4`、`lxml`
- **统计绘图与图像处理**：`matplotlib`（已内置思源黑体/Noto CJK 中文字体 `Noto Sans CJK SC`，画图中文不乱码）、`Pillow`
- **命令行工具**：`python3`、`node`（v22）、`curl`、`jq`、`qpdf`、`pdftoppm`、`pdftotext`、`zip/unzip`

### 2.3 `SKILL.md` 如何准确调用包内脚本？（完整可运行范例）

平台会将技能自动同步到容器的固定路径：
- **管理后台发布的官方技能**：`/home/dsh/.dsh/skills/<技能标识>/`（若不确定具体目录名，可在命令中用 `find ~/.dsh/skills -name "check_table.py" | head -n 1` 动态定位，最稳妥！）
- **员工「我的工坊」自建技能**：`/home/dsh/.dsh/skills/custom-<技能slug>/`

**`SKILL.md` 编写范例**：

```markdown
---
name: budget-table-checker
description: 自动核对 Excel 费用预算明细表的科目汇总、异常超支项并生成核查通报 Word 文档
---

# 部门费用预算明细表自动核查技能

当用户上传 `.xlsx` 费用或预算明细表并要求核对数据、查找异常或生成通报时，严格按以下步骤执行：

1. **定位本技能自带脚本与母版**：
   在终端运行以下命令找到脚本路径：
   ```bash
   SKILL_SCRIPT=$(find ~/.dsh/skills -path "*/scripts/check_table.py" | head -n 1)
   python3 "$SKILL_SCRIPT" --input "<用户上传的Excel路径>" --output "./预算核查结果通报.docx"
   ```
2. **核对脚本输出的 JSON 摘要**：
   脚本会在标准输出打印总金额、超支条目数及生成的 `.docx` 文件路径；严禁脱离脚本计算结果口算编造数字。
3. **交付成果**：
   将脚本生成的 `./预算核查结果通报.docx` 路径呈现给用户（平台会自动将该文件归入用户的「资料库 → 我的空间」，用户点开即可用 OnlyOffice 在线修订）。
```

### 2.4 上传与生效步骤（零命令行）

- **个人自用或部门试跑**：进入工作台左侧 **「工具箱 → 我的工坊 → + 新建技能」**，将 `.zip` 拖入左侧「导入技能压缩包」框，点击右上角 **「保存」** 即可 0 秒在个人对话中生效；验证无误后点 **「申请上架」** 即可共享给本部门或本单位。
- **管理员全员/分部门直发**：进入 **「管理后台 → 应用与能力中心 → + 新建技能」**，直接选择 `.zip` 复合技能包上传、勾选可见部门并点击 **「保存并发布」**，全员无需重启工作台即刻可用。

---

## 三、Playwright 网页自动操作扩展详解（怎么让 AI 自动跑网页？）

很多内网老系统或外部行业门户暂时没有开放 API 接口，只能通过浏览器点选查询、巡检截图或批量填报。底座在每个用户容器内预置了 **受控无头浏览器安全门面（`browser-gate`）**，提供 **零代码提示词驱动** 和 **确定性脚本驱动** 两种扩展方式。

### 3.1 底座受控浏览器架构与三大内建保障

```text
数字员工 / 自定义脚本
   │
   ├── 方式 A：MCP 工具协议 ──► http://127.0.0.1:8931/mcp  (自动拉起浏览器 + 联网校验 + SSO 免密代填 + 红框抓图审计)
   │
   └── 方式 B：CDP 调试协议 ──► http://127.0.0.1:9222      (供复杂 Playwright 脚本 connectOverCDP 挂载同一受控 Chromium)
                                      │
                                      ▼
                     受控无头 Chromium (--proxy-server=http://egress-proxy:3128)
```

1. **双模联网代理实时放行（`egress-proxy`）**：
   - **默认放行模式**（试用期默认）：无需配任何规则，直接可访问百度、政府公开门户与内网可达页面（自动阻断云元数据与敏感管理段）；
   - **严格白名单模式**（正式封闭内网）：管理员在 **「管理后台 → 模型、联网与审计 → 联网访问控制」** 填入目标系统根域名（如 `oa.cqxt.sgcc.local` 或 `baidu.com`），**0 秒生效、免重启任何用户容器**，自动放行该域名全部子域及页面加载所需的 CSS/JS/字体静态资源，并支持在后台点「测试连通性」一键验证。
2. **统一认证口令保险箱免明文代填**：
   - 员工只需在左下角个人头像 **「设置 → 自动登录凭据」** 加密预存一次本人统一认证密码；
   - 当受控浏览器打开业务系统被重定向至官方 `ISC_SSO` 单点登录页时，`browser-gate` 在浏览器底层（CDP 内核）直接完成账号密码代填与提交，**密码全程不进大模型上下文、不落日志、截图保持圆点掩码，且底层自动拦截任何尝试读取密码框 DOM 的脚本**。
3. **右侧实时画面与后台合规回放**：
   - 经 `8931` 执行的每一步网页点击、输入、跳转，都会自动绘制红色高亮操作框并推送到对话右侧 **「网页操作」** 实况栏，同时归档至管理后台「安全审计回放」备查；闲置满 2 分钟自动关闭无头 Chromium 释放容器内存。

### 3.2 方式 A：零代码配置（适合 90% 网页检索、门户巡检、按条件查表）

只需四步，不写一行代码：
1. **配网络**：在管理后台「联网访问控制」确认目标网站可连通；
2. **写步骤 `SKILL.md`**：用清晰的步骤写明目标网址、点击哪个菜单、在哪个输入框填什么词、需要把页面哪张表格整理成什么格式；
3. **绑数字员工**：在管理后台或个人工坊新建数字员工（如「设备台账网页核查员」），绑定上述技能，并打开 **「默认开启网页操作能力」** 开关；
4. **直接使用**：员工点选该数字员工发起提问，模型会自动依次调用 `browser_navigate`、`browser_snapshot`、`browser_click`、`browser_type` 完成操作并在右侧实时展示红框画面。

### 3.3 方式 B：在复合 Skill 中编写确定性网页自动化脚本（适合固定流程批量抓取/循环填报）

如果某个网页流程步骤极其固定（例如要连续翻页抓取 20 页公告，或者要把 Excel 里的 30 行数据逐行填入网页表单，不想让大模型每一步都思考一遍消耗耗时），可以在复合 Skill 的 `scripts/` 目录放一个 Python 或 Node 脚本：

- **推荐写法 1（调本地 `http://127.0.0.1:8931/mcp` 门面 —— 自动享受红框截图与 SSO 代填）**：
  脚本通过标准 HTTP POST 调用容器本地 `127.0.0.1:8931/mcp` 顺序执行 `browser_navigate` / `browser_click` / `browser_evaluate`（配套脚手架包 `示例2_Playwright网页自动操作扩展模板/portal-inspector.zip` 已提供完整封装好的 `scripts/portal_inspector.py`，改一下 URL 和选择器即可直接用）。
- **推荐写法 2（Node 脚本通过 Playwright `connectOverCDP('http://127.0.0.1:9222')` 直连受控浏览器）**：
  容器内已预装 Playwright 核心库，Node 脚本可直接连接本地 `http://127.0.0.1:9222` 端口操控同一个已挂好 `egress-proxy` 出网代理和用户会话目录的无头 Chromium：

```javascript
// scripts/batch_scrape.mjs —— 在复合 Skill 包中通过本地 9222 端口驱动受控浏览器
import { createRequire } from 'node:module';
// 复用容器预装的 playwright-core
const require = createRequire('/usr/local/lib/node_modules/@playwright/mcp/package.json');
const { chromium } = require('playwright-core');

const browser = await chromium.connectOverCDP('http://127.0.0.1:9222');
const context = browser.contexts()[0] || (await browser.newContext());
const page = await context.newPage();

await page.goto(process.argv[2] || 'https://www.baidu.com', { waitUntil: 'domcontentloaded' });
const title = await page.title();
console.log(JSON.stringify({ ok: true, title, url: page.url() }, null, 2));
await page.close();
await browser.close();
```

---

## 四、MCP 工具连接器扩展详解（怎么把业务数据库或内部 API 接进来？）

当希望大模型**直接查询业务数据库、调用内部微服务接口或执行高精度行业公式计算**时，推荐封装为标准 `streamable-http` MCP 服务（参考底座内置的 `deploy/platform/app/toolkit_mcp.py` 或脚手架包中的 `示例3`）。

### 4.1 60 行 Python FastAPI 最小标准 MCP 服务端模板

只需暴露单个 `POST /mcp` 接口，响应四个标准 JSON-RPC 动作：

```python
from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI()

TOOLS = [
    {
        "name": "query_device_ledger",
        "description": "按部门或设备名称查询机房设备维保台账状态",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "设备名称或资产编号关键词"},
            },
            "required": ["keyword"],
        },
    }
]

@app.get("/healthz")
def healthz():
    return {"ok": True}

@app.post("/mcp")
async def mcp_endpoint(request: Request, authorization: str = Header(default="")):
    body = await request.json()
    method = body.get("method")
    req_id = body.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "device-ledger-mcp", "version": "1.0.0"},
            },
        }
    if method == "notifications/initialized":
        return {"jsonrpc": "2.0", "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = body.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "query_device_ledger":
            kw = args.get("keyword", "")
            # 在此查询真实业务数据库或调用内部接口
            data = [{"asset_no": "EQ-2026-008", "name": f"{kw}精密空调", "status": "在运正常"}]
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": str(data)}], "isError": False},
            }
    raise HTTPException(status_code=400, detail=f"Unsupported method: {method}")
```

### 4.2 挂载到平台的两种方式

1. **免打包快速接入（个人或部门共享）**：
   - 若部署在外部服务器且平台开启了「严格白名单模式」，先在「管理后台 → 联网访问控制」添加该服务 IP:端口（0 秒生效）；
   - 在「工具箱 → 我的工坊 → + 接入连接器」填入 `http://<服务IP>:8200/mcp` 及可选鉴权 Header（如 `Authorization: Bearer xxx`，保存后单向掩码加密，前端永不回显明文），点击「连接测试」看到工具列表即接入成功！
2. **打 `.tgz` 正式上架至全员能力广场**：
   - 新建 `package.json` 声明 `"dsh": { "kind": "mcp", "title": "设备维保台账查询", "mcp": { "transport": "streamable-http", "url": "http://device-mcp:8200/mcp" } }`；
   - 运行 `npm pack`（或使用脚手架包里的 `pack_mcp_tgz.py`）生成 `.tgz`，在 **「管理后台 → 应用与能力中心 → 上传能力包 (.tgz)」** 上传并勾选可见部门即可。

---

## 五、独立业务场景全栈接入详解（像「智能督办」一样加一整套业务系统）

如果团队要开发一套像 **「智能督办（`dsh-supervision`）」** 那样拥有**左侧独立主菜单入口、多页签复杂交互界面、独立业务数据库表、多人流转审批与后台定时任务**的完整业务应用，严格采用 **「一场景一独立仓库，前后端标准契约挂载」** 模式：

### 5.1 独立业务场景仓库标准目录结构

```text
dsh-<业务场景名>/                 # 与 dsh-web-intranet 平级的独立 Git 仓库
├── compose.yml                   # 叠加编排文件：把场景后端容器挂入底座 internal 网络并自动注册路由
├── service/                      # 独立场景后端（FastAPI / Go / Java 均可）
│   ├── Dockerfile
│   └── app.py                    # 校验底座同源会话 Cookie + 调底座组织人员树 + 调统一模型网关
└── plugin/
    └── dsh-web-<场景名>/         # 前端业务应用插件（打包为 .tgz 上传至管理后台）
        ├── package.json          # dsh.kind="plugin", dsh.appKind="business-app"
        ├── cordis.patch.yml      # 注册宿主侧 host.js
        ├── host.js               # 宿主侧代理路由与左侧导航待办数字角标轮询
        ├── src/client.jsx        # React 前端界面（直接 import '@dsh-web/ui' 保持视觉完全统一）
        └── lib/client.js         # esbuild 构建产物
```

### 5.2 后端服务与底座的四大标准对接契约（零侵入底座）

1. **容器叠加与路由注册（同源暴露在 `/services/<场景名>/*`）**：
   - 启动命令：`docker compose -f ../dsh-web-intranet/deploy/docker-compose.yml -f compose.yml up -d --build`
   - 既可在 `compose.yml` 中通过 `DSH_SEED_SERVICES` 自动注册，也可在 **「管理后台 → 应用与能力中心 → 后端服务路由配置」** 填入 `name` 与 `http://<容器名>:8000` 一键签发接入令牌，JupyterHub 会自动将 `https://<域名>/services/<场景名>/*` 同源反向代理至你的场景容器。
2. **直接复用底座单点登录会话（免二次登录）**：
   - 浏览器访问 `/services/<场景名>/api/*` 时会自动携带 `dsh-platform-session` 签名 Cookie（使用共享 `DSH_PLATFORM_SECRET` 验签即可直接拿到当前登录账号 `username`，或回调 Hub API 校验）；
   - **安全红线**：凡修改业务数据的 `POST / PUT / PATCH / DELETE` 写接口，必须校验请求来自真实浏览器会话（拒绝实例代理 Token 写操作，返回 `403`）。
3. **只读获取四级组织架构与人员实名档案（严禁直连底座表）**：
   - 场景后端携带本身的服务令牌请求 `GET http://platform:8000/api/idp/directory`（Header: `Authorization: token <场景服务令牌>`），即可实时拿到完整的国网 ISC 四级组织树（省公司 → 单位 → 部门 → 班组）及人员姓名、工号、岗位、兼职部门列表。
4. **统一通过底座模型网关调用大模型**：
   - 场景后端直接请求 `POST ${DSH_LLM_GATEWAY_URL}/v1/chat/completions`（模型名固定传 `dsh-default`，Header 带 `Authorization: Bearer ${LITELLM_MASTER_KEY}`），享受底座统一的主备模型热切与算力统计。

### 5.3 前端插件挂载左侧一级导航与组织树授权

1. **`package.json` 关键声明**：
   ```json
   {
     "name": "dsh-web-contract",
     "version": "1.0.0",
     "dsh": {
       "kind": "plugin",
       "appKind": "business-app",
       "title": "合同审查",
       "bundle": { "patch": "./cordis.patch.yml" },
       "client": {
         "platform": "web",
         "entry": "./lib/client.js",
         "inject": ["slots", "routes", "locale"]
       }
     }
   }
   ```
   > **升级铁律**：每次修改前端插件重新打包上传时，务必递增 `version`（如 `1.0.0 → 1.0.1`），用户容器下次拉起时 `fulfill-plugins.sh` 会自动识别版本号差异完成平滑无感升级。
2. **复用 `@dsh-web/ui` 组件库与 `platformFetch`**：
   - 前端直接引入 `@dsh-web/ui` 的 `Button`、`Drawer`、`Modal`、`Tabs`、`EmptyState`、`platformFetch`，天然与底座「清衡」松石绿视觉体系 100% 融为一体，无需重复造 UI 轮子；
   - `platformFetch('/services/contract', '/api/list')` 已内置全局单飞 OAuth 会话预热，不会出现并发请求鉴权跳页问题。
3. **按 ISC 组织树精准授权可见范围**：
   - 将打好的 `.tgz` 在 **「管理后台 → 应用与能力中心 → 上传能力包 (.tgz)」** 上传后，该应用自动归入「业务应用」页签；
   - 点击 **「授权范围」** 即可按四级组织树勾选开放给哪些单位/部门（默认注册时不向未授权部门暴露，外单位登录完全不可见）。

---

## 六、复用底座知识库与 OnlyOffice 在线协同文档

无论是自定义数字员工、带脚本的 Skill 还是独立业务场景，都可直接联动底座资料库：
1. **对话检索知识库**：内置 `platform` 工具连接器已预装 `library_search`、`library_read_doc`、`library_list_templates`，数字员工可直接检索当前员工有权访问的「我的空间」与「团队知识库」切片原文；
2. **生成 Office 文档自动入库并支持多人实时协同**：Skill 脚本在会话工作区生成的 `.docx`、`.xlsx`、`.pptx` 文件，会由容器后台 `audit-watch` 自动同步归入该员工的「资料库 → 我的空间（AI 对话产出）」，员工或团队成员点击即可直接在网页内唤起 **OnlyOffice** 进行多人实时协同修订、批注与历史版本回滚。

---

## 七、配套脚手架压缩包清单与上线前 8 项自检表

为方便扩展开发团队直接拷走改写，同目录已生成打包好的 **`docs/信通千问底座扩展开发手册与脚手架包.zip`**，解压即含以下 4 套完整可运行工程模板：

1. `示例1_带Python脚本与模板的复合Skill包/`（含可直接上传试跑的 `budget-table-checker.zip` 成品包及 `SKILL.md` + `scripts/check_table.py` + `resources/` 源码）；
2. `示例2_Playwright网页自动操作扩展模板/`（含零代码巡检 `SKILL.md` 模板 + 调本地 `8931/mcp` 与 `9222/CDP` 的确定性网页采集复合包 `portal-inspector.zip`）；
3. `示例3_标准MCP工具连接器服务端模板/`（含 FastAPI `server.py`、`Dockerfile` 与免装 npm 一键生成 `.tgz` 上架包的 Python 脚本 `pack_mcp_tgz.py`）；
4. `示例4_独立业务场景前后端整仓脚手架/`（含 `compose.yml`、后端 `service/app.py` 登录态与组织树对接模板、前端一级导航插件 `plugin/` 模板与打包脚本）。

### 扩展能力上线前 8 项自检清单

1. **边界清晰**：业务代码独立维护在各自的 Skill 包、MCP 服务或场景仓库中，不污染底座仓库；
2. **脚本路径稳健**：复合 Skill 包根目录包含 `SKILL.md`，包内脚本优先使用动态查找或相对技能目录调用，不写死个人临时路径；
3. **视觉与文案合规**：前端业务应用插件通过 `node tools/ui-lint.mjs` 扫描（零 Emoji、零硬编码色值、中文语义清晰）；
4. **鉴权与读写分离**：场景后端写接口严格校验浏览器 `dsh-platform-session` Cookie，宿主 `host.js` 通过 `Symbol.for('dsh.hostHubToken')` 取代理令牌；
5. **组织权限隔离**：上线后在管理后台核对可见组织范围，用非授权部门账号登录验证不可见、不可调；
6. **异常直报不造假**：外部接口或大模型超时直接返回明确中文原因并支持重试，绝不硬编码假数据兜底；
7. **联网白名单验证**：若目标环境启用「严格白名单模式」，在管理后台添加域名并通过「测试连通性」验证返回 HTTP 200；
8. **健康检查接入**：独立场景后端与 MCP 服务均提供 `GET /healthz` 接口，确保管理后台顶栏服务状态实时可观测。
