---
status: Accepted
date: 2026-12-03
supersedes: null
superseded_by: null
---

# ADR 0008：平台 V3 生产定版——100% 原生 DSH 制品契约、透明模型与服务路由池、Golden Profile 秒级启动、公文字库加固与 31081+ 端口矩阵

- 日期：2026-12-03
- 状态：已采纳

## 背景

在平台进入 `5 × 16C/32G (x86_64)` 计算节点 + 云负载均衡 ELB + `2TB` 云块存储生产落位并准备承接「督办」「项目审计」等核心场景前，对既有底座进行全链路工程复盘，识别出 6 项必须在底座源头彻底收敛的架构与非功能性短板：

1. **早期私有扩展方言造成双端割裂**：早期引入的假 npm `.tgz`（`dsh.kind: "skill" | "mcp" | "preset"`）及过渡字段 `dsh.digitalEmployee` 偏离了 `@deepseek-ai/dsh` 原生 Bundle 与 `@deepseek-ai/dsh-agent-preset` 标准，且外部团队导包缺乏无副作用的离线兼容性预检门禁。
2. **北向算力与模型接口存在多样鉴权头差异**：内网既有省公司人工智能平台推理接口，未来也将并存原生 GPU 推理集群（`vLLM`、`MinerU`、语音服务）；若在平台写死路径拼接或特判编排，会导致上游切换受阻。
3. **容器启动慢与全目录挂 NFS 的锁死风险**：原启动链路每次执行 `chown -R /home/dsh`、跨机 Worker 盲等本地容器 DNS `15s`，且未在镜像内预装默认 Profile，导致首启/补丁升级串行执行 15 次 `pnpm` 写数万小文件；若将 `node_modules` 与 Chromium SQLite 目录直接置于 NFSv4，会引发严重 IOPS 退化与文件锁死锁。
4. **公文字体缺失、大文档 WebSocket 断连与旧版二进制 Office 篡改隐患**：容器仅装 `fonts-noto-cjk`，缺少仿宋、楷体、小标宋与 `Times New Roman` 等宽兼容字库，导致服务端转 PDF/截图退化为单一黑体且分页漂移；Tornado 默认 `10MB` WS 帧上限与 Univer `3s` 网关超时在大文档下易断连；`.doc/.xls/.ppt` 若隐式改写会破坏审计证据原始哈希。
5. **ISC 需全面对齐重庆官方 OAuth2 正式规范并补齐单点登出、花名册导入与跨单位兜底**。
6. **端口与运维面板收敛诉求**：生产防火墙已批准对外高端口 `31081`（主）与 `31082`（备），集群内网需全面收敛至 `32101 ~ 32499`（`> 30000` 且 `< 32768`）；`/ops` 需对齐国网四大管控板块，以「单张完整主表 + 多维筛选排序」取代碎片子页面，并提供免 SSH 容器/实例日志诊断。

## 决定

1. **100% 对齐原生 `@deepseek-ai/dsh` 标准制品 + 导包一键离线兼容性测试器 + 原生开发辅助**：
   - 源头清零 `dsh.kind: "skill" | "mcp" | "preset"` 假 `.tgz` 分支与 `dsh.digitalEmployee` 私有字段；`.tgz` 唯一合法身份为原生 DSH Bundle（支持 `dsh.bundle.patch` 单路径或路径数组，含 `service/Dockerfile` 时由 `guardian` 托管容器并自动分配独立数据库 `DSH_APP_DB_URL`）；
   - 导入 `.tgz` 时静态解析包内 `cordis.patch.yml` 原生 `@deepseek-ai/dsh-agent-preset` 条目，自动合入唯一【数字员工】目录统一配置可见组织、排序与引导词，运行时保留原生专属工具树不覆盖；
   - 新增无副作用内存沙箱预检接口 `POST /api/admin/catalog/preflight`（及工坊预检），对上传包执行 Manifest/Preset 语法、内网 Verdaccio 依赖闭包、零公网/遥测、槽位/路由/子路径防撞车、青衡 `ui-lint`、`client.js` VM 预加载与 `service/` 健康契约 7 项体检；
   - 在 `admin-patch.mjs` 解禁去联网版原生 `preset-cordis`（「DSH 扩展开发助手」，保留原生 `dsh-doc`、`tool-cordis`、`plan-mode`、`tool-workflow` 与本容器 `tool-plugin-manager`，剥离公网 `tool-web`）并内置纯文档技能 `skill-dsh-intranet-spec`（承载内网底座差异规范与开放网关字典），配套个人插件环境一键重置回退 Golden Profile 自愈能力。
2. **透明配置化模型路由池、纯透传组件服务池、正规智能体对话接口（`/api/open/v1/agent/*`）与离线内置 Scalar 服务中心**：
   - 后台支持配置多个逻辑模型池（默认含 `dsh-default`、`dsh-fast`、`dsh-vl`），每池可挂 1～N 个上游节点，每节点由管理员直填**目标接口地址 + 模型名 + 自定义请求头字典（Headers）**（零硬编码路径拼接），100% 复用 **LiteLLM Proxy** 实现负载均衡、在线拨测与异常摘除；
   - `/api/open/v1/<service_id>/*`（含 `ocr`、`vision`、`speech` 及任意登记组件服务）只负责统一鉴权、`least-inflight` 多节点负载均衡与注入自定义上游请求头原样流式透传，平台绝不介入改写场景业务报文；
   - 新增正规智能体对话接口族 `/api/open/v1/agent/{chat,sessions,sessions/{session_id}/messages}`：底层 100% 直调 `@deepseek-ai/dsh` 原生会话引擎（`headless-runner` 与 `/home/dsh/.dsh/sessions` 原生轨迹），绝不自研 Agent 循环，支持指定 `preset_id` 数字员工、`session_id` 多轮续聊、同步 JSON 或标准 `text/event-stream` SSE 流式返回、查询会话列表与产出物，并与用户 Web 工作台会话同源互通；
   - 新增企业级 **「服务中心（Service Center）」**：100% 复用 **FastAPI 原生 OpenAPI 3.1**（`GET /api/open/v1/openapi.json`，实时聚合平台智能体对话、逻辑大模型、文档处理、组织名录、MCP 端点及后台动态登记的全部透传服务池）+ GitHub 开源 **Scalar API Reference (`@scalar/api-reference`, MIT License, 100% 本地离线内置 standalone JS 产物，零公网 CDN)**，在独立同源路由 `/services/platform/api-docs` 与工作台「工具箱 → 服务中心」双入口向所有已准入登录用户开放三栏接口门户、多语言调用代码（`cURL/Python/JS/Java`）、在线沙箱实测与 `openapi.json` 导出。
3. **严格执行「复用优先、严禁从 0 造轮子」选型铁律**：
   - 接口门户：复用 `FastAPI OpenAPI 3.1` + `@scalar/api-reference`（MIT），严禁手写接口文档页面；
   - 字体识别与回退：复用 Linux 标准 `fontconfig`（`fc-scan` + `65-sgcc-doc-aliases.conf`）与标准 CSS `@font-face`，严禁手写二进制 TTF/OTF `name` 表解析器；
   - 扩展包 7 项预检测试台：直接复用仓内 `PyYAML`、`esbuild` + Node `vm`（同源复用 `build.mjs` 模块加载器）、`tools/ui-lint.mjs`、`tools/repo-check.py` 与标准库 `tarfile`/`zipfile`，严禁手写语法解析器。
4. **Golden Profile 镜像预烘焙（`< 3~5s` 启动）、热冷存储分离与反代防断连**：
   - 构建 `dsh-web-instance` 镜像时将 6 个系统必须件与 9 个默认开启插件完整预装至 `/opt/dsh-web/golden-profile`；默认配置用户启动时零 `pnpm` 解包直接复用，仅对额外按需插件或业务应用做差量装卸；
   - 移除 `start.sh` 每次全盘 `chown -R` 与跨节点 `15s` 本地容器 DNS 盲等；存储采用热冷分层：`/home/dsh/工作空间` 与轻量状态（`sessions`、`storages`、`custom-presets`、`skills`、`.sgcc-sso-state`）挂共享 NFSv4，`node_modules` 与 Chromium 运行锁落节点本地高速盘；
   - 将 `run-standaloneproxy.py` WebSocket 帧上限调至 `100MB`，并在 `:8889 -> :3080` 回环段归一化 `Host / Origin / Cookie`，根治经负载均衡器访问时的重连闪断。
5. **国网公文四体开源字库 + `/opt/dsh-fonts` 热挂载 + Univer 超时放宽 + 旧版 Office 原件零篡改预览**：
   - 在 `dsh-web-instance` 与 `doc-service` 内置开源宋体/小标宋、仿宋、楷体、黑体四族中文字体与 `Liberation/Carlito/Caladea` 西文等宽字体及 `/etc/fonts/conf.d/65-sgcc-doc-aliases.conf` 全别名映射，预留 `/opt/dsh-fonts`（对应 `/data/fonts`）零重编挂载企业正版字库并向前端下发 `@font-face`；
   - 放宽 `dsh-univer-office` `gatewayStartupTimeoutMs=30000` 与 `gatewayRequestTimeoutMs=20000`；
   - 点击 `.doc / .xls / .ppt`（97-2003）时经 `doc-service` 生成只读高清 PDF 保真预览（原始文件零字节改动），并提供显式按钮一键转为同目录 `.docx / .xlsx / .pptx` 进入 Univer 编辑。
6. **`31081+` 全高端口矩阵、ISC 正式三模认证闭环与极简四板块 `/ops`**：
   - 对外唯一正式门户锁定防火墙已批端口 **`31081`**（`31082` 留作灰度/备控），集群内网通信锁定 **`32101 ~ 32499`**（含托管应用池 `32200-32299` 与员工容器池 `32300-32499`）；
   - 对齐国网重庆官方《ISC_SSO OAuth2 认证集成指导》完善正式路线 A（`DSH_ISC_MODE=oauth2`）、过渡路线 B（`cas_direct`）与 CAS 3.0 兼容模式（`cas_sso`），补齐携 `iscUserId` 的 `/isc_sso/logout` 单点登出、多授信 Host 动态回调、跨单位 `baseOrgId` 自动兜底建组、`/ops` 网页导入 `.xlsx/.csv` 花名册及共用 `.sgcc-sso-state` 的纯 API 跨系统跳转技能 `skill-sgcc-isc-jump`；
   - `/ops` 重构对齐 **`1. 数据看板` · `2. 运营管控` · `3. 运维监控`（含免 SSH 容器/实例日志查看器与脱敏诊断包导出）· `4. 基础管控`** 四大板块。

## 后果

- 正面：平台与桌面版 `@deepseek-ai/dsh` 100% 同构兼容，外部导包有硬体检门禁；模型与 OCR 等外部算力切换彻底配置化；员工容器启动从分钟级降至秒级且规避 NFS 锁死；公文渲染、旧版二进制文档与大文件稳定性闭环。
- 代价：此前依赖过渡字段 `dsh.digitalEmployee` 的场景包在后续场景升级时需统一改为原生 `cordis.patch.yml` `@deepseek-ai/dsh-agent-preset` 声明（符合既定“先定底座标准、再升双场景”路线）。
