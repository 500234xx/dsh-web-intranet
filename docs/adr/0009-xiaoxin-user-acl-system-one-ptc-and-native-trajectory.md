---
status: Accepted
date: 2026-12-04
supersedes: null
superseded_by: null
---

# ADR 0009：升级「渝电小信」——用户中心极简授权、System-One 快速决策与极速 PTC 模式、双向流式网关、旁路展陈运营与管理员原生轨迹只读巡检

- 日期：2026-12-04
- 状态：已采纳

## 背景

在 V3 基线（ADR 0008）投入真机联调与生产准备过程中，围绕「万物皆服务，万物皆插件，公网生态 100% 同构兼容，全仓零硬编码，工具只管接入、授权全归用户，毫秒级响应与 60fps 丝滑体验」确立以下关键演进诉求：

1. **品牌与视觉体验升级**：平台正式定名为 **「渝电小信」**（参数可配置），升级「青衡 2.0」克制现代科技感视觉与全新几何矢量徽标，并归集齐备 49 款国网公文、现代屏显、超大生僻字（ExtB/ExtG）与数学公式真字库。
2. **组织树强耦合阻碍现场落地**：内网 ISC 认证环境未必能返回完整四级组织树；原 `mode='orgs'` 子树递归鉴权及历史硬编码（如 `'o1'`）易造成授权受阻，需彻底转向以用户为中心的极简人员与 Excel 批量授权，且业务场景（如督办）内部亦源头改为按人员与 Excel 配置。
3. **推理模型空想耗时长与多步工具串行慢**：日常明确任务若触发长思考链或逐轮串行工具调用会显著拖慢首字与端到端响应；需引入非生成式「System One」结构化快速决策服务（`Jev` 同构范式），并将默认「极速」档与 DSH 原生 `PTC`（编程式并发工具调用）结合。
4. **双向开放网关与文档能力补齐**：需打通同源流式个人资料库读写接口、基于 `dsh headless --json` 的无损回复与异步作业轮询（防第三方系统 60 秒网关超时）、复用 `OFDRW` 原生解析 `.ofd` 电子公文与数电发票、双层语音（短语音输入 + 长会议多人声纹分离转纪要），以及工具箱旁路展陈媒体（视频 `HTTP 206 Range`、手册）与东八区日汇总 `.xlsx` 运营报表。
5. **管理员原生轨迹巡检与上线级非功能保障**：管理员需直接查看 DSH 原生「轨迹」视图排查问题，同时必须在实例入口网关层实施服务端只读硬护栏；并补齐一键自签根 CA + SAN HTTPS、个人资料库回收站、一键反馈直联轨迹、全局 `Ctrl/Cmd + K` 指令面板及热路径性能根治。

## 决定

1. **品牌「渝电小信」、青衡 2.0 视觉与 49 款真字库按需流式服务**：
   - 全仓与配套场景清除写死旧品牌字样，默认产品名升级为可配置的「渝电小信」并配备全新矢量 SVG 徽标；
   - `dsh-web-branding.mjs` 按目录 `mtime` 内存缓存 `fonts.css`（消除每次请求同步调用 `fc-scan`），字库文件采用登录态受控异步流式传输 + 强 `ETag / 304` + `font-display: swap`，并在 `65-sgcc-doc-aliases.conf` 将真实方正/中易字族置顶。
2. **源头直改「以用户为中心」授权（取消 `mode='orgs'`，零假组织树派生）**：
   - 彻底移除按组织子树鉴权与 `'o1'` 硬编码；人员表保留 `单位 / 部门 / 岗位` 作为可选展示筛选文本字段（ISC 未返回时允许为空，严禁自动派生假组织树）；
   - 能力目录项仅声明 `public`（全员默认可用）或 `assigned`（需显式按人授权）；`/ops → 基础管控 → 用户与权限` 统一按人员管理平台登录准入与可用场景/插件/数字员工/技能勾选清单，支持可配置的新用户默认准入策略及附带能力字典参考页的 Excel 一表批量导入。
3. **后台自定模型、`Jev` 类开源「System One」快速决策服务与「⚡ 极速（关思考+PTC）/ 🧠 思考」两档**：
   - 大模型选型完全由 `/ops` 后台配置（前端对底层模型名称零感知），输入框仅提供 **「⚡ 极速 | 🧠 思考」** 两档，默认锁定「⚡ 极速」；
   - 「⚡ 极速」默认组合 **关闭思考参数（按节点方言自动映射）+ 开启 DSH 原生 `@deepseek-ai/dsh-tool-executor-ptc` 编程式并发工具执行**（`/ops` 保留 `[✓] 极速档启用 PTC` 开关以便弱代码小模型一键退回 `native`），且支持在 `/ops`、工坊与新会话前免重打包随时热切换 `PTC`；
   - 开放网关新增标准「System One」非生成式快速决策契约 `POST /api/open/v1/decision/evaluate`（输入 `state + questions`，支持 `noul / choice / score` 三类原语，返回校准概率 `probabilities` 与 `confidence`），未部署时 `urls=[]` 零阻塞待命，接入开源 `Strands Decider / Von / GLiClass` 等服务后既可做对话 20ms 前哨分流，也可通过 `dsh-open decide` 赋能督办与审计批量分类打分。
4. **双向真流式开放网关、`OFDRW` 原生 `.ofd`、同源资料库接口与无损异步 `agent/chat`**：
   - 明确区分纯透传服务池（`StreamingResponse` + 共享 `httpx.AsyncClient` 双向流式透传，支持有序服务分类 CRUD、后台异步健康快照与草稿拨测）与标准能力门面适配器；
   - `doc-service` 复用内置 OpenJDK 17 与 Apache-2.0 `OFDRW` 原生支持 `.ofd` 电子公文及数电发票转 PDF/高清 PNG 与结构化文本抽取；
   - 新增 `/api/open/v1/library/{list,upload,search,download}` 经内部权限流式转发至实例 `dsh-web-library` 同源路由（复用安全路径校验与全文索引，拦截隐藏目录与 `.trash`）；
   - `guardian` 运行任务改为解析 `dsh headless --json` 无损提取完整回复与原生 `present` 交付物相对路径，新增 `async=true` 返回 `job_id` 与 `GET /api/open/v1/agent/jobs/{job_id}` 异步轮询；`ak-*` 密钥同时校验 `scopes`、`subjects` 允许代理用户名单与目标 `preset_id` 授权。
5. **双层语音交互、18 款纯离线标准插件与内置确定性办公技能**：
   - 挂载官方 `speech-to-text` 短语音接缝；开放网关在 `/speech/v1/audio/transcriptions` 支持 `diarize=true / response_format=diarized_json`（及 `/speech/diarize` 别名），工作台内置「智能会议纪要」30 秒分片防丢长录音/上传、多发言人改名、一键生成 GB/T 9704 `.docx` 纪要与通用跨场景动作意图总线；
   - 保持 `.tgz` 100% 遵循上游原生标准（零私有包字段）；内置新增 `skill-sgcc-pptx`、`skill-audio-minutes`、`skill-chart-report`、`skill-multimodal-studio` 四项确定性脚本技能，`deploy/plugins-manifest.json` 精选扩容至 18 款纯离线 MIT/Apache-2.0 插件（11 默认 + 7 按需）。
6. **工具箱旁路展陈媒体与东八区日汇总 `.xlsx` 运营报表**：
   - 在 `/ops` 旁路挂载演示视频（存入 `dsh-catalog-media` 命名卷，支持 `HTTP 206 Range` 秒开拖动与逻辑备份默认跳过媒体）、手册、截图、归口部门与推荐置顶；
   - 补齐托管业务应用按日活跃记账（剔除系统唤醒与管理员巡检噪音），建立东八区 `usage_daily` 日汇总表并支持一键导出三 Sheet `.xlsx` 报表。
7. **管理员跨实例「只读巡检模式」直看原生轨迹（`front-proxy` 服务端硬护栏）**：
   - 为 `platform-admin` 授予 JupyterHub `access:servers` 与 `servers` 权限（普通员工互访仍严格 `403`），通过新标签页打开 `/user/<employee>/#inspect_session=<id>` 直达原生「轨迹」页签；
   - 在实例前置反代 `front-proxy.cjs` 识别非属主管理员巡检请求，服务端直接 `403` 硬阻断终端、受控浏览器交互、SSO 状态与资料库写删接口，使用 `sessionStorage` 隔离前端状态并展示只读巡检横幅。
8. **员工贴心体验、一键自签 HTTPS 与全链路性能加固**：
   - 补齐资料库 7 天 `.trash/` 回收站与空间配额水位条、桥接原生 `feedback` 的一键问题反馈（直跳问题会话原生轨迹）、首登三步引导漫游 + 复用 `@deepseek-ai/dsh-client-shortcuts` 的 `Ctrl/Cmd + K` 全局指令面板、顶栏可关闭系统公告；
   - 内置 `deploy/tls/gen-intranet-cert.sh` 一键签发私有根 CA + 多 SAN 证书与独立 HTTP→HTTPS 引导端口；根治 `whoami` 全表扫描（改为单键点查 + 停用撤权 0ms 同步清缓存）、连接池扩容与前端 SWR 零白屏秒切。

## 后果

- 正面：彻底消除组织树缺失导致的落地阻碍，简单任务零思考秒回、复杂多步工具由原生 `PTC` 并发提速，公网标准插件零改造兼容，管理员可直接复用原生「轨迹」精准排障且具备服务端写阻断护栏。
- 边界说明：`front-proxy.cjs` 服务端硬阻断覆盖实例 REST 写路由、终端、SSO 与受控浏览器交互口，对话输入框由客户端巡检锁禁用并全程记录 `admin_inspect_instance` 审计流水。
