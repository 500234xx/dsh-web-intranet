# 预装系统必须件、100% 原生业务应用与功能插件契约

实例与平台的能力按三层正交组织，**底层 100% 遵循原生 `@deepseek-ai/dsh@0.2.2-rc.2` 标准制品规范（已彻底废止 `dsh.kind: "skill"|"mcp"|"preset"` 假 npm 包及私有 `dsh.digitalEmployee` 字段）**：

1. **系统必须件（Golden Profile 预烘焙，`DSH_PLUGINS`）**：镜像 `/opt/dsh-plugins/` 下的 6 个平台骨架插件（`dsh-web-nav`、`dsh-web-library`、`dsh-web-market`、`dsh-web-browser-sidebar`、`dsh-web-entry-menu`、`dsh-web-default-model`），在构建镜像时连同 15 款默认开启插件一并预烘焙至 `/opt/dsh-web/golden-profile`，配合 `guardian` 热实例预拉起池实现登录 `< 1s` 秒进，不进入工具箱卡片、用户不可卸载。
2. **业务应用（`category = "app"`，原生 DSH Bundle 挂载、自动分库与原生 `Agent Preset` 联动）**：
   - 独立仓库开发的业务系统（如「督办」「项目审计」），打包为标准 npm `.tgz`（`package.json` 含 `dsh.bundle.patch`［支持单字符串或路径数组，如 `["./cordis.patch.yml", "./presets/audit-desktop/cordis.patch.yml"]`］与 `dsh.client`，标注 `dsh.appKind: "business-app"` 或挂载主面板）；
   - **随包原生数字员工自动提取入库**：若包内 YAML 声明了原生 `@deepseek-ai/dsh-agent-preset` 条目，平台导入时自动静态提取其 `id / name / description / order` 合入唯一【数字员工】表统一配置可见部门与开场引导词；获权且已装载该包的实例在首页展示该专员卡片并实建同名资料库目录，运行时 100% 保留其原生专属 Cordis 工具树绝不覆盖；
   - **全栈后端托管与自动分库**：若包内含 `package/service/Dockerfile`，`guardian` 在 `32200~32299` 固定端口段自动构建拉起容器 `dsh-app-<名>`，自动创建独立 PostgreSQL 数据库并注入 `DSH_APP_DB_URL`、持久目录与平台服务令牌，前端经 `/services/platform/apps/<名>/*` 同源反代（剥外部伪造头、注实名 `X-DSH-User`）访问。
3. **对话与工作台增强能力（`preset | skill | mcp | plugin` + 开发辅助）**：
   - **数字员工（`preset`）**：支持在线可视化组装或由业务应用 `.tgz` 原生提取；同时按需开放去联网版原生 **`preset-cordis`（「DSH 扩展开发助手」）**，自带官方 `dsh-doc` 与内网规范技能 `skill-dsh-intranet-spec` 双知识库；
   - **技能（`skill`）**：遵循 `agentskills.io` 标准 `.md` 或多文件 `.zip`（顶层含 `SKILL.md`），支持顶栏 `+ 导入技能 (.zip / .md)` 直传及每行 `导出 (.zip)`；内置通用办公技能与跨内网系统纯 API 免密跳转技能 `skill-sgcc-isc-jump`；
   - **工具连接器 (MCP)（`mcp`）**：内置 4 款本地 `stdio` 连接器，并在 `/ops → 能力目录 → 工具连接器 (MCP)` 支持标准三模式接入：**远程 `Streamable-HTTP / SSE`**、**本地进程 `stdio`（`command / args / env` + `mcpServers` JSON）** 与 **`OpenAPI / HTTP 转 MCP`**；
   - **功能插件（`plugin`）**：单一事实清单 `deploy/plugins-manifest.json` 维护 17 款正交纯离线插件（15 默认开启 + 2 思维导图按需开启）及第三方导入的原生 DSH Bundle `.tgz`（100% 保持公网原生标准包结构，展陈视频与手册由平台控制面「配置与展陈」旁路挂载，无重点推广置顶噪音）。除 `preset-standard`、`dsh-univer-office` 与 `skill-platform-help` 三项核心底座能力外，其余内置与扩展项均支持全品类真实下架且不自动复活。

## 原生 DSH Bundle 目录结构示例

```text
my-dsh-extension/
  package.json        # 标准 npm 元数据 + dsh.bundle.patch (string | string[]) + dsh.client
  cordis.patch.yml    # 挂载宿主服务与/或原生 @deepseek-ai/dsh-agent-preset
  host.js             # 宿主侧服务（可选）：inject 声明依赖，路由挂 /api/<pkg>/*
  lib/client.js       # 浏览器端（可选）：window.__ModuleLoader__.load 工厂包裹
  locale/zh.json      # 中文标题与详情元数据（可选）
  service/Dockerfile  # 全栈业务应用独立后端（可选，须暴露 GET /healthz）
```

## 导包一键离线兼容性测试器（`POST /api/admin/catalog/preflight`）与 `P-CHECK-1 ~ 6` 门禁

任何外部开发完成的 `.tgz` 或 `.zip/.md` 在 `/ops → 能力目录`（或个人工坊）上传时，`.tgz` 包可先执行零副作用内存沙箱兼容性测试，逐项核验：

1. **原生 Manifest 与 Preset 语法**：校验 `package.json`、全部 `cordis.patch.yml` 及原生 `@deepseek-ai/dsh-agent-preset` 结构合法，拦截已废止的假 `.tgz` 方言。
2. **内网离线依赖闭包**：核对 `dependencies` / `optionalDependencies` 在平台内网 `Verdaccio`（含 `@dsh-web/ui` 与 16 款黄金包及 Linux `x64` 二进制子包）全部可解。
3. **`P-CHECK-1` 能力域与冲突正交**：能力职责唯一，不与现役插件冲突；严禁业务应用或功能插件私自捆绑 `superdoc`、`@onlyoffice/*`、`@fortune-sheet/*`、`luckysheet` 等第二套办公文档或表格引擎（文档与表格内嵌预览、定位与受控改稿统一调用 `@dsh-web/ui` 的 `<DocumentSurface />`、`openDocumentSidebar()` 与 `mountOfficeBuffer()`）。
4. **`P-CHECK-2` 槽位、浮层与青衡 `ui-lint`**：独占槽位与预览后缀零重叠，剥离已停用客户端注入项，无硬编码裸色值、Emoji 噪音或上游鲸鱼水印。
5. **`P-CHECK-3` JupyterHub 子路径与 WSS 安全**：前端绝对路径请求适配 `/user/<username>` 子路径，HTTPS 下严禁降级 `ws:`。
6. **`P-CHECK-4 & P-CHECK-5` 零矛盾与 100% 纯离线**：不挂载已禁用工具、不裸露 `/home/dsh` 路径、零公网 URL 与零遥测泄漏，并在 Node `vm` 沙箱通过 `client.js` 加载冒烟测试（全栈包同步核验 `service/Dockerfile` 与 `/healthz`）。
