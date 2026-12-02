# 预装系统必须件、业务应用与能力包结构

实例内的能力分三层来源，职责严格分离：

1. **系统必须件（预装通道，`DSH_PLUGINS`）**：镜像 `/opt/dsh-plugins/` 下的 6 个平台骨架插件（`dsh-web-nav`、`dsh-web-library`、`dsh-web-market`、`dsh-web-browser-sidebar`、`dsh-web-entry-menu`、`dsh-web-default-model`），由 `start.sh` 调用 `preinstall-plugins.sh` 在实例启动时固定装入 `web` profile，不进入「工具箱 → 能力广场」卡片、用户不可卸载。
2. **业务应用（`category = "app"`，跨仓挂载、免重启热同步与随包原生数字员工同源透出契约）**：独立仓库开发的重界面业务应用（全栈一体包或含 Node 宿主服务的业务应用），在 `package.json` 声明 `"dsh": { "kind": "plugin", "appKind": "business-app" }`（全栈一体包可同时包含 `package/service/` 后端源码；单人工作空间型应用可通过 `cordis.patch.yml + host.js` 直接复用开放公共能力网关 `/api/open/v1/doc/*`、容器内置 `dsh-open` / `DSH_DOC_RUNTIME_DIR=/opt/dsh-runtime` 同构桥接与内网 `verdaccio` 16 款黄金依赖包；若应用同时自带专属 Cordis 预设并声明 `dsh.digitalEmployee` 对象，`catalog.py` 原样保留于 `spec.digitalEmployee` 下发，获权且已静态装载 `ctx.agentPresets.definitions.has(presetId)` 的实例将其同步纳入首页数字员工名录与专属工作空间文件夹，且在 `nativePreset === true` 时仅登记 UI 名录元数据而不覆盖其原生专属工具树，部门撤权或下架时同步移除）打包为 `.tgz`，经运营管理台 `/ops`「应用与能力中心」上传（新上架应用默认可见范围为 `orgs=[]`，须显式勾选 ISC 组织子树后生效）。除实例启动期由 `fulfill-plugins.sh` 静态装入外，员工端前端通过轮询与窗口焦点事件同步本人已授权业务应用，支持新上架授权或刚下架应用动态挂载/即时移除左侧主导航入口（对需启动 Node 宿主服务的新授权应用自动提供青衡重启引导面板与错误边界保护）。
3. **对话与工作台增强能力（`preset | skill | mcp | plugin`，能力广场 + 我的工坊）**：
   - **官方与组织级能力（由单一事实清单 `deploy/plugins-manifest.json` 与 `catalog.py` 统一纳管，遵循「纯离线、零冗余、通用默认开启、业务强相关按需开启」）**：5 位绑定真实工具链的内置数字员工（含 `preset-intranet-mail` 内网邮件专员）、5 项通用内置技能（`skill-platform-help`、`skill-excel-reconcile`、`skill-docx-audit`、`skill-pdf-toolkit`、`sgcc-intranet-mail`）与 4 款官方开源本地 `stdio` MCP 连接器（`mcp-pdf`、`mcp-sqlite`、`mcp-fetch`、`mcp-time`）全部默认开启；**11 款纯离线工作台插件（`category="plugin"`：9 款通用办公、可视化与内网统一认证默认开启［含内网去水印同源定制包 `dsh-univer-office@0.6.2`、`dsh-sgcc-sso-auth@1.0.0`、`dsh-md-plus@0.6.2`、全量隐藏底栏按钮的 `dsh-genui@0.3.4` 等］+ 2 款专项按需开启［离线净化版 `gongwen-skill@2.17.0` 与 `dsh-mask@0.2.29`］；已彻底清退 7 款公网依赖或冗余插件）**，以及管理员上架/审核通过的能力进入「工具箱 → 能力广场」，按 ISC 四级组织树继承可见；`preset/skill/mcp` 启停由 `dsh-web-market/host.js` 即时热生效，`plugin` 启停由 `fulfill-plugins.sh` 经内网 `verdaccio` 幂等同步至个人 `web` profile（升级或增删插件仅需修改 `deploy/plugins-manifest.json`）。
   - **我的工坊自建能力**：员工可在「工具箱 → 我的工坊」整页编辑器中编写/上传个人技能（`.md`/`.zip`）、登记受控出站范围内的扩展工具连接器（`mcp`）、组装个人数字员工（填写「岗位职责说明」，持久化至 `~/.dsh/custom-presets/` 并通过 `ctx.agentPresets.register()` 即刻挂载），并提交「申请上架」指定共享组织范围。

## 插件与能力包结构（以 `deploy/instance/plugins/dsh-web-sample` 脚手架为例）

```
dsh-web-sample/
  package.json        # dsh.bundle.patch + dsh.client + dsh.kind (+ dsh.appKind / dsh.preset / dsh.mcp)
  cordis.patch.yml    # bundle 补丁：把 host.js insert 进插件树
  host.js             # 宿主侧：name / inject / apply(ctx)
  lib/client.js       # 浏览器侧（可选）：window.__ModuleLoader__.load 工厂包裹
  locale/zh.json      # 多语言词条（可选）
```

开发要点：

- `cordis.patch.yml` 挂自身宿主模块用 `- insert: [{id: <插件id>, name: ./host.js}]`。
- `host.js` 必须显式在 `inject` 中声明依赖的服务（如 `connection`、`mcpManager`、`agentPresets`），需登录的后端接口统一通过 `ctx.connection.fetch.register` 注册在 `/api/` 下。
- 浏览器端 `lib/client.js` 必须采用 `window.__ModuleLoader__.load({ id: '<包名>', factory: (require) => { ... return module.exports; } })` 包装，且所有外部前端依赖必须在 `package.json` 的 `dsh.client.inject` 中声明（combo 服务原样拼接字节，裸 CJS 在浏览器会抛 `require is not defined`；注意第三方开源插件在离线入库时须由 `community-bundles.py` 剥离已被平台停用的 `@deepseek-ai/dsh-client-ui-plugin-manager` / `ui-settings-plugins` 注入项）。
- 四类目录包通过 `package.json` 的 `dsh` 字段区分：
  - **业务应用（`app`）**：`dsh.kind: "plugin"`（推荐显式标注 `dsh.appKind: "business-app"`）；
  - **数字员工（`preset`）**：`dsh.kind: "preset"`，携带 `dsh.preset`（`id`、`name`、`avatar`、`description`、`systemPrompt`、`skillNames`、`mcpServers`、`starters`）；
  - **技能（`skill`）**：`dsh.kind: "skill"`，包根含 `SKILL.md`；
  - **扩展工具连接器（`mcp`）**：`dsh.kind: "mcp"`，声明 `dsh.mcp` 本地受控 `stdio` 或远程 `streamable-http` 连接规格（远程目标地址须在平台受控出站允许范围内，可用 `${JUPYTERHUB_API_TOKEN}` 占位实例令牌）。
- **全形态开发与挂载完整指南**：独立前端或全栈一体包业务应用、后端服务、多文件技能包、`streamable-http` 扩展工具连接器、数字员工组装与受控浏览器网页自动化的端到端接入步骤，详见 [docs/scenario-onboarding.md](scenario-onboarding.md) 及 `docs/DSH平台场景接入手册.docx`。

## 插件准入与防撞车六维必检门禁（`P-CHECK-1` ~ `P-CHECK-6`）

任何新增或升级的工作台插件入库前，必须对照 [docs/agents/customization.md](agents/customization.md) 第六节逐项核验并在 `deploy/plugins-manifest.json` 登记结构化元数据（由 `python tools/repo-check.py` 与 `tests/unit/test_contracts.py` 强制拦截违规项）：

1. **`P-CHECK-1` 能力域唯一**：`capability_domain` 全局唯一，严禁与现役插件或上游未禁用的内置插件双轨重叠（同类旧件须同步列入 `admin-patch.mjs` / `presets.mjs` / `retired_builtin_ids` 关停）。
2. **`P-CHECK-2` 前端槽位、浮层与品牌正交**：剥离已停用客户端注入项，独占槽位与预览后缀 `exts` 零冲突，禁止挂载遮挡右侧栏的常驻高 `z-index` 悬浮按钮，弹窗与导出图片严禁出现上游小鲸鱼或 `DeepSeek HARNESS` 字标。
3. **`P-CHECK-3` JupyterHub 子路径与 WSS 同源适配**：浏览器端以 `/` 发起的 `fetch` / `EventSource` / `<script>` / `<iframe>` 必须动态注入 `/user/<username>` 子路径前缀，HTTPS 下严禁将 `wss:` 降级为 `ws:`。
4. **`P-CHECK-4` AI 工具、技能与数字员工零矛盾**：严禁工作台插件私自调用 `agentPresets.register()` 注册野生预设或挂载已禁用工具（`tool-office`、`tool-plugin-manager`、`tool-schedule`、未配搜索源的 `tool-web`），严禁注入暴露 `/home/dsh` 容器路径或引导修改 `.dsh/profiles/` 的提示词。
5. **`P-CHECK-5` 100% 纯离线零公网**：清零遥测、公网 DoH、GitHub/PyPI 更新自检、在线字体下载、硬编码搜索引擎及示例公网图床 URL，剔除缺失的异构 `optionalDependencies`。
6. **`P-CHECK-6` 单点清单结构化声明**：在 `deploy/plugins-manifest.json` 完整填写 `capability_domain`、`surfaces`（`ui_slots` / `http_routes` / `subpath_mode` / `agent_tools` / `commands`）与 `conflicts_resolved`。
