# 变更日志（CHANGELOG）

本文件按照 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 规范与 [语义化版本 2.0.0（SemVer）](https://semver.org/lang/zh-CN/) 记录 **「渝电小信」平台底座（`dsh-web-intranet`）** 的正式版本里程碑。

> **独立场景解耦声明**：垂直业务应用（如 `dsh-supervision`、`dsh-audit-plugin`）各自在独立仓库按独立版本号发版打包为标准 `.tgz` 上传平台热挂载，不混入本底座变更日志。

---

## [1.2.12] - 2026-12-18

**会话轨迹一键脱敏导出（Markdown / JSON）、国网 ISC `L-100514` 纯 API 短信二次认证直通（邮箱插件 `2.2.0` + 平台 `cas_direct` 登录双闭环）、复用 TGC 票据签发器及全链路 CI/E2E 回归修复**

### 新增与优化 (Added & Changed)
- **会话诊断轨迹一键脱敏导出（员工自助排障 + 管理员只读巡检通用）**：
  - 新增 `deploy/instance/trace-export.mjs`（随 `Dockerfile` 装入 `/opt/dsh-web/`），安全定位并解压 DSH 原生两级会话轨迹（`sessions/<workspace-encoded>/<sessionId>/session.v4.jsonl.zstd` / `.jsonl`），对密码、Cookie、`TGC`、`JSESSIONID`、`EMPHPSID`、`gZid`、`Bearer`/API Key、`modifyTicket` 及超大 Base64 二进制载荷执行确定性脱敏，支持导出结构化 Markdown 诊断报告（概览表、错误摘要、上下文压缩统计、按轮次时间线）与可机读脱敏 JSON（`dsh-trace-export/v1`）；
  - `dsh-web-nav` 宿主侧新增纯只读路由 `GET /api/dsh-web-nav/session-trace/export?session_id=<id>&format=md|json`（在管理员只读巡检模式下天然放行且维持 100% 只读隔离），前端通过原生槽位 `conversation.session.header.utilities` 渲染 **`导出轨迹`** 按钮与青衡下拉菜单（`导出诊断报告 (.md)` / `导出原始事件 (.json)` + 脱敏说明）。
- **国网重庆 ISC `L-100514` 纯 API 短信二次认证（SMS MFA）直通与统一 TGC 票据签发器**：
  - 升级内置 `deploy/platform/app/builtin_scripts/sgcc_mail/sgcc_auth.py` 并重打原生插件 **`dsh-sgcc-sso-auth@2.2.0`**（同步清退 `2.1.0.tgz`）：
    - 完整实装国网重庆 ISC 实测协议：`preLoginValidate/check` 命中 `code="L-100514"` 且 `sendSms=false` 时自动直行提交；`sendSms=true` 时保存无密码 0600 断点（`mfa_pending.json` + 同源 CAS `SESSION` Cookie，退出码 `6`），经 `POST /api/dsh-sgcc-sso/mfa-send`（`/isc_sso/preLoginValidate/sendSms`，精准处理 `100001` 与 `L-100001` 60 秒限频）和 `POST /api/dsh-sgcc-sso/mfa-verify`（`/isc_sso/preLoginValidate/validateSmsCode`，固定 `typeMode="unchecked"`，兼容 `100001/100002`）在「内网邮箱」弹窗内零浏览器一步完成短信校验并同步邮箱会话，同时保留受控浏览器 CDP 导入作为图形验证码兜底；
    - 新增可复用统一 TGC 票据签发接口 `issue_service_ticket()` 与 CLI `--json-ticket --service <URL> [--follow]`，供后续其他内网业务系统按需复用已签发 TGC 换取 ST 票据；同步修复 `preLogin/check` URL 编码与毫秒时间戳解析；
  - 平台入口 `deploy/hub/isc_cas.py`、`isc_auth.py` 与 `templates/cas_login.html` 同步支持 `cas_direct` 模式下 `L-100514` 短信二次认证页内直通（内存 TTL 无密码断点库 + `POST /hub/isc_mfa_send` + 60 秒倒计时），并向后兼容不提供 `preLoginValidate/check` 的 `mock-isc` 测试环境。

### 修复与加固 (Fixed & Hardened)
- **开放网关 Fail-Loud 审计兼容 Starlette 0.41 / 1.x**：将 `open_gateway.py` `_json_with_audit` 由 `BackgroundTask` 改为响应前 `await asyncio.to_thread(_record_open_audit, ...)`，既保持零阻塞事件循环，又根治生产与 CI（Starlette 0.41.3 + `BaseHTTPMiddleware`）吞掉审计落库异常的问题；
- **运维滚动发版与 CI/E2E 门禁对齐**：`dshctl.sh rollout --prewarm` 触发预热前新增 Hub `/hub/api/info` 就绪探测与瞬断重试，消除 Hub 刚重启时的 `Hub HTTP -1` 假失败；`hotAppsManager.jsx` 保留 E2E 专用 `dsh-web-sample` 侧栏可见性；同步修正 `tools/verify.py` `CORE_TABLES` 数量断言（`34 → 36`）及 `test_offline_packaging.py` / `build-offline.ps1` `control` 角色镜像数（`9 → 10`）。

---

## [1.2.11] - 2026-12-18

**LLM 网关思考耗尽空内容自愈、四层中文上下文工程与极速 PTC 兼容桥、受控迷你浏览器与国网 SSO 短信二次认证同步、零耗时临时文件隔离及目录级联授权**

### 修复与加固 (Fixed & Hardened)
- **LLM 网关思考耗尽空正文自动自愈重试 & 视觉 OCR 测速适配**：
  - 根治内网推理模型非流式调用因内部思考耗尽 `max_tokens` 返回 HTTP 200 但 `content: null` 导致业务脚本报「大模型未返回有效内容」的 P0 缺陷：在 `model_orchestrator.py` 与 `open_gateway.py`（含精确直连与 LiteLLM 双路径）自动识别 `finish_reason="length"` 或含思考内容但无正文与 `tool_calls` 的空回复，自动放大 `max_tokens` 并下调思考强度透明重试一次；默认网关请求超时由 `120s` 提升至 `180s`；
  - 修复 `/ops` 对 `vision_ocr` / PaddleOCR-VL 节点测速因发纯文本报 400 的问题：自动识别视觉 OCR 节点并发送 32×32 RGB PNG 多模态探针请求。
- **四层中文上下文工程（根治压缩卡死在 60%~70%）+ 保留极速 PTC 并全面加固**：
  - **Layer 1（CJK 精准计费 + 按比例重锚）**：通过标准 Cordis `tokenMeter` 接缝新增 `deploy/instance/dsh-web-token-meter.mjs`，修正上游固定 `CHARS_PER_TOKEN=4` 对中文低估 3× 的问题，并在压缩/裁剪后按真实密度比例重锚压力值，使 128K 中文长会话压后真实回落至 `20%~30%`；
  - **Layer 2（零 LLM 开销步前微压缩）**：新增 `deploy/instance/dsh-web-microcompact.mjs` 挂入 `agent/pre-step`，自动对早期超长工具输出执行确定性首尾摘要瘦身，严格豁免 `skill`、`memory_*`、`present`、`todo_*` 等关键工具，并收紧 `tool-result-pruner` 为 `4096 / 2048 / 768`；
  - **Layer 3（动态可配策略与 UI 去噪）**：宏观压缩触发线默认调优为 `82%`（保留 `12%`），连同 PTC 单次超时预算（默认 `300s`）接入 `/ops → 路由与编排` 在线动态可配；`dsh-web-nav` 自动隐藏内网 vLLM 恒为 0 的 `缓存命中 0%` 噪音；
  - **极速模式 PTC 加固（保持开启）**：`ptc-syntax-guard.mjs` 修正提示词 `filePath → file_path` 笔误、增补 `r.stdout.slice` 与 `file_path` 修正提示、新增标准 Cordis `tools` 接缝直调合法已注册工具兼容桥（不再因直调 `present`/`skill` 报错）及双重 JSON 字符串化数组/对象参数自动解包；`dsh-web-market/host.js` 引用资料库文件优先给出直接可读 `file_path`。
- **受控浏览器根治内网 HTTP 白屏、升级迷你浏览器与国网 SSO 短信二次认证一键同步**：
  - `deploy/instance/browser-start.sh` 补齐 Chromium 159 `--disable-features=HttpsUpgrades,HttpsFirstBalancedModeAutoEnable,LocalNetworkAccessChecks,...` 与 `--ignore-certificate-errors`，彻底根治内网 HTTP 域名 `307` 强制升级 HTTPS 与 `net::ERR_BLOCKED_BY_CLIENT` 白屏；
  - `browser-gate.mjs` 与 `dsh-web-browser-sidebar` 升级为真正的侧栏迷你浏览器（`←`/`→`/`↻`、IME 安全可编辑地址栏、多标签切换、`实时浏览器 | 操作回放` 切换），支持待命态直接输网址拉起、发新对话自动让回手动控制权与完成登录后自动解锁（根治手动模式死锁）；
  - 升级 `dsh-sgcc-sso-auth@2.1.0`（同步清退 `2.0.0.tgz`）：`sgcc_auth.py` 新增本机回环 CDP Cookie 导入（`--json-import-cookies`）与 `POST /api/dsh-sgcc-sso/import-browser-session`，登录弹窗命中短信二次认证（`L-100514`）/图形验证码时提供一键「在右侧浏览器完成认证」+「已登录，同步邮箱会话」。
- **零耗时中间文件隔离、资料库批量删除、目录级联授权与运维脚本修复**：
  - `start.sh` 导出 `DSH_SCRATCH_DIR=/tmp/dsh-scratch` 与 `TMPDIR`，`AGENTS.md` 与 `presets.mjs` 约束中间脚本/`*.out`/`*.log` 落入临时目录（零任务后清理耗时）；资料库隐藏 `.scratch/` 并新增多选复选框与「批量移入回收站」（`POST /api/dsh-web-library/batch-delete`）；
  - `catalog.py` 将 `assigned` 授权能力默认自动启用（尊重员工手动关闭），并实现专员绑定专属技能/MCP 级联自动放行（管理员只需授权数字员工，无需逐项二次勾技能或让员工再去工具箱点开）；
  - `preload-tool.py --dry-run` 提前静态强校验 `presets/*.json` 必填 `title` / `systemPrompt` 与 JSON 合法性；`security.py` 出站探活自动识别非 443 HTTP 端口并支持 `https→http` 自动回退；`dshctl.sh` `doctor` 优先核验 `.env` 中 `DSH_EXTRA_FONTS_DIR` 消除 NFS 字体误报，`rollout` 按容器标签解析真实 Hub 用户名并在兜底回收前清除 `restart_policy` 杜绝旧容器自动复活。

---

## [1.2.10] - 2026-12-17

**「办公助手」更名与 27 项内置能力正交收口、国网内网邮箱单插件合一（`dsh-sgcc-sso-auth@2.0.0`）、通用 Excel 批处理升级、大厂协议级思考控制与工具箱全内页弹窗预览**

### 新增与优化 (Added & Changed)
- **「办公助手」统一命名与 27 项内置能力清晰分工（消除重叠与概念错位）**：
  - 默认唯一全能主助手由「通用助手」更名为 **「办公助手（`preset-standard` v4.0.0，头像字 `办`）」**，默认交付目录切换为 `/home/dsh/工作空间/办公助手/`，同时将旧 `通用助手/` 纳入历史目录保留名单（含文件目录 100% 保留零丢失，0 文件空旧目录自动清理）；
  - **国网内网邮箱单插件合一（零技能/插件割裂）**：升级原生 DSH 插件 `dsh-sgcc-sso-auth@2.0.0`（标题 **「国网内网邮箱（含安全登录）」**），在包内直接随包提供标准 `skills/sgcc-intranet-mail/SKILL.md` 与 `scripts/*.py` 并通过官方 Cordis `ctx.skills.registerProvider()` 自动注册，同步退役独立技能 `sgcc-intranet-mail`；单插件开关统一控制弹窗认证、随包邮箱技能、对话底栏「内网邮箱」胶囊与 `设置 → 账户` 认证状态行；
  - **通用 Excel 与数据工具正交收口**：退役过窄的 `skill-excel-reconcile` 与重叠 `mcp-sqlite`，推出通用确定性批处理技能 **`skill-excel-processor`（「Excel 表格批处理与数据分析」**，覆盖 `merge` 多表汇总、`split` 按列拆表、`analyze` 清洗分组聚合透视与 `diff` 双表主键对账稽核，与单表编辑 `dsh-univer-office` 清晰互补）；同步精炼 `skill-pdf-toolkit` 为「PDF 表格提取与拆并」、`dsh-xmind-excel` 为「思维导图转推进台账」；
  - **工具箱显式纳管「网页操作（受控浏览器）」**：将 `browser` 注册入 `BUILTIN_GENERAL_MCPS`（默认开启，内置收敛为 **2 位数字员工 + 7 项技能 + 3 款 MCP［网页操作 / PDF 精读 / 网页正文速抓］+ 15 款纯离线插件 = 27 项**），员工可在 `工具箱 → MCP 连接器` 查看演示并免重启开关（关闭即实时卸载并隐藏底栏「网页操作」胶囊）。
- **成熟大厂协议级思考控制（零 Prompt 注入 hack）、节点协议一键自动探测与网关双向动态适配**：
  - 新增 **`POST /api/admin/model-pool/probe-protocol`** 与 `/ops` 模型表单 **「自动探测协议」** 按钮：针对无 `/openapi.json` 且静默吞参返回 200 的异构内网端点（如 `/llm/glm` 仅 `reasoning_effort="low"` 关思考、`/llm/qwen38/flash` 认 `chat_template_kwargs` 却 400 拒 `high` 认 `xhigh`），通过 5~7 组轻量行为实证探针自动学习并落库单节点 **`protocol_profile`**（`thinking_map`、`rejected_efforts`、`reasoning_response_field`、`supports_stream_usage`、`min_thinking_max_tokens` 与 `system_fingerprint` 漂移监测）；
  - 模型节点同时支持手动指定 6 种 **`thinking_protocol`**（`auto` / `openai_effort` / `qwen_chat_template` / `qwen_enable_thinking` / `ark_thinking` / `none`），逻辑档位支持可选协议级 **`thinking_budget`**（思考 Token 上限），并将 `dsh-default`（思考档）出厂默认强度由 `high` 调优为 `medium`；
  - `open_gateway.py` 与 `model_orchestrator.py` 升级为 **出站强类型协议清洗 + 双向响应/错误归一 + 意图隔离有序降级**：出站前强类型归一 `stream/temperature/max_tokens`、`stop ≤ 4`、无 `tools` 剥离 `tool_choice`、`temperature=0` 收敛 `n=1`、开思考 `max_tokens` 保底；入站流式 SSE 与非流式 JSON 自动将 `message.reasoning` / `delta.reasoning`（含同帧混发）补齐为标准 `reasoning_content`，并将 `400/422 text/plain` 与网关 `HTTP 500` 包装的 `401` 鉴权错误统一转译为标准 OpenAI JSON（杜绝误重试与解析崩溃）；
  - `/ops` 档位拨测与 A/B 对比沙箱新增实时识别 `thinking_detected`（精准识别 `reasoning`/`reasoning_content`/`usage.reasoning_tokens`/内联 `<think>` 且排除空 `<think></think>` 误报）、`reasoning_chars` 与实际下发参数 `sent_thinking_params`。
- **工具箱详情抽屉近全屏页内手册预览与图片灯箱缩放升级**：
  - 在 `@dsh-web/ui` `<Modal>` 升级 `size="xl"` / `size="viewer"` 为近全屏宽幅查看器（`min(1440px, calc(100vw - 32px))`，`QINGHENG_STYLE_VERSION = '17'` 自动覆盖旧版业务插件样式），将 `CatalogItemDrawer` 中的 **操作手册 PDF 在线预览（默认 `#view=FitH&toolbar=1` 适宽渲染 + `calc(100vh - 168px)` 大视口 + 底部下载）**、**高清截图画廊灯箱（支持 50%–300% 步进缩放、`适应窗口`、`1:1 原图`、点击图面切换缩放及 `+`/`-`/`0`/方向键快捷键）** 及 **演示视频放大播放** 全部收口为当前页内弹窗（零新标签页外跳）；
  - 清理早期草稿预置展陈素材并在 `CatalogStore.seed_builtins()` 增加失效 `/api/catalog-media/builtin/*` 链接幂等自愈清理（升级零 404、100% 保留管理员自定义上传视频/手册/截图）。

---

## [1.2.9] - 2026-12-17

**根治跨节点 `ATTACHMENT_NOT_FOUND` 附件丢失、静噪中文对话过程、弹性容器冻结池与预热参数 `/ops` 在线热配及四本分角色手册正交重构**

### 修复与加固 (Fixed & Hardened)
- **根治跨 Worker 重建与旧会话中的 `ATTACHMENT_NOT_FOUND` 永久卡死缺陷**：
  - `deploy/instance/start.sh` 将 `attachments` 纳入 `DSH_PERSIST_STATE_DIR` 共享 NFS 软链（与 `sessions / storages / custom-presets / skills` 同源跨节点漫游），避免容器跨 Worker 重建或升级后附件对象丢失；
  - 新增官方 Cordis 宿主插件 `deploy/instance/dsh-web-attachment-guard.mjs`（随 `admin-patch.mjs` 统一注入），拦截 `agent/request`（`{ prepend: true }`）、`session/event`、`agent/request-error` 与 `compaction/summary-error`，在发往上游 LLM 前先核验会话中未卸载图片磁盘状态，对已缺失或 0 字节的历史图片追加官方 `image/offload` 事件，确保单张历史附件失联绝不会永久阻断整段会话或上下文压缩。

### 新增与优化 (Added & Changed)
- **静噪中文对话过程与默认单行折叠思考加固**：
  - `dsh-web-nav` 同步 `data-dsh-transcript-view`，在默认「简洁」模式下自动隐藏例行系统上下文注入行（保留 `跨会话召回`、`工具已更新` 与「轨迹 / 详细」视图的完整可观测性），通过 React 安全 CSS `::before` 伪元素中文化 `time-context` 与 `Attachment object is missing.` 等英文残留，并强化 `[data-variant="think"]` 默认收起正文、仅保留单行动态抬头（点击展开保持用户意图）；
  - 在 `deploy/instance/community-bundles.py`（`_INTRANET_SANITIZE_REV = 23`）为 `dsh-language-guard` 注入 `extraRules` 并同步写入工作空间 `AGENTS.md`「过程静噪与直达结论」纪律，在不破坏 GPU Prefix KV Cache 的前提下抑制工具调用间隙冗长的过程自述播报。
- **弹性容器冻结池 0-Swap 4 小时硬回收默认值与 `/ops` 全参数在线免重启热配**：
  - `DSH_PAUSE_HARD_STOP_SECONDS` 缺省值由 `0` 调优为 `14400`（4 小时，设 `0` 可关闭），保障 0-Swap EulerOS 集群自动释放长时间冻结容器的匿名 V8 堆内存；
  - 将容器弹性冻结池与后台热实例预热池的全部核心参数（`pause_enabled`、`pause_idle_minutes`、`pause_hard_stop_minutes`、`pause_min_free_mem_pct`、`pause_max_paused`、`prewarm_enabled`、`prewarm_max_instances`、`prewarm_max_per_worker`）完整接入 `/ops → 人员与权限 → 实例运行配额` 与 `GET/POST /api/admin/runtime-quotas`、`platform`、`hub` 及 `guardian` 实时拉取链（15 秒内免重启热生效；在线关闭冻结池开关时 `guardian` 自动解冻全部已冻结实例，杜绝用户遇 `504`）；
  - 显性化知识底座入口名称：`/ops → 服务与模型` 页签更名为 **`知识底座与协同`**，资料库与工坊统一命名为 **`知识底座与专属 Token`** / **`管理专属 Token`**（兼容个人与场景专属 Token 语义）。
- **四本正交分角色手册重构（退役混编旧手册，`R6` 强校验）**：
  - 统一重构并同步生成四本角色清晰的 Markdown + Word 交付件：`docs/user-manual.md` + `docs/渝电小信-普通员工办公使用手册.docx`、`docs/admin-manual.md` + `docs/渝电小信-运营管理员治理手册.docx`、`docs/scenario-onboarding.md` + `docs/渝电小信-业务场景开发与迁入手册.docx`（新增 4 类场景选型与财务 8+4、i6000 监控与审计/督办 `.tgz` 真实改造实操）、`docs/deployment.md` + `docs/渝电小信-部署升级与跨节点运维手册.docx`（补齐 `v1.1.1 → v1.2.9` 无损升级与 `--enable-prefix-caching` 调优）。
- **内置工具合并精简、28 项全量预置展陈三件套与通用离线预装装载器**：
  - 合并重叠写作与公文排版技能：将原 `skill-sgcc-writing` 的 5 份分文种反套话写作参考并入 `skill-sgcc-word` 升格为唯一全链路引擎 **「国网公文写作与排版合稿（v3.0.0）」**，正式退役 `skill-sgcc-writing` 与冗余 `mcp-time`（内置收敛为 2 位数字员工 + 8 项技能 + 3 款 MCP + 15 款纯离线插件，共 28 项），并全面精炼中文化定位命名消除功能重名与混淆；
  - 新增 `tools/build_catalog_showcase.py` 为全部 28 项内置能力离线预生成并随 `platform` 镜像打包 **导览短视频（MP4）+ 单页图文操作手册（PDF）+ 高清展示截图（PNG）**，由 `catalog.py`（`/api/catalog-media/builtin/*` + `seed_builtins()`）非覆盖自动挂接，开箱即有且保留管理员在 `/ops` 上传替换自定义素材的优先级；
  - 新增纯底座通用离线预装装载引擎 `deploy/preload-tool.py`（支持 `./dshctl.sh preload <dir>` 及 `install.sh` 检测到 `./preload/` 时自动幂等执行），零硬编码一键导入 `apps/*.tgz`、`skills/*.zip`、`mcps/*.json`、`presets/*.json` 及带 `${ENV_VAR}` 密钥占位符的 `services/*.json`；同步在 `/ops → 能力目录 → 技能` 新增多选 `.zip` 批量一键导入。
- **个人资料库分裂上传按钮与单「文档批处理」入口、对话 `+` 紧凑材料菜单以及「通用助手」内网邮箱默认直开**：
  - `dsh-web-library` 与 `dsh-web-market` 共享 `folderUpload.js` 批量上传引擎：资料库顶栏与空态采用唯一分裂主按钮 **`[ 上传 | ⌄ ]`**（左半区一步直出文件选择器，右半区标准 SVG 箭头弹出「上传文件 / 上传文件夹」紧凑菜单与拖拽提示），同时移除资料库顶栏重复的「文档批处理」按钮仅保留左侧 `实用工具 → 文档批处理` 唯一入口；对话底栏唯一 **`+`** 按钮升级为 ChatGPT/Gemini 风格紧凑单行轻菜单，统一收纳 **「上传文件 / 上传文件夹 / 从资料库引用」**（移除底栏重复「引用资料库」胶囊，底栏更清爽正交），双端均支持直接拖拽多级文件夹（纯文件拖拽零干扰），自动保留多级子目录（12 级上限、含空子目录、自动过滤 `.DS_Store` / `Thumbs.db` / `~$*` / `.git` / `node_modules`、>300 文件二次确认、3 路并发与实时进度），对话侧上传后自动归档至 `个人上传与笔记/<文件夹名>/` 并即时挂载为本轮文件夹引用胶囊；
  - 将 `sgcc-intranet-mail` 纳入「通用助手（`preset-standard` v3.5.0）」默认绑定技能清单，同时在 `dsh-web-market/host.js` 与 `EquipmentBar.jsx` 严格遵循个人在「工具箱 → 技能」中的关闭偏好（默认全员开箱可用，个人停用即真停用）。

---

## [1.2.8] - 2026-12-17

**默认锁定模型内部思考、中间过程说明与工具调用描述为规范简体中文（接入纯离线 MIT 插件 `dsh-language-guard@0.4.1`，15 款零撞车离线工作台插件）**

### 新增与优化 (Added & Changed)
- **接入并净化 `dsh-language-guard@0.4.1`（MIT、100% 纯离线、零额外 LLM 调用、100% 保留 GPU Prefix KV Cache）**：
  - 按 `P-CHECK-1 ~ P-CHECK-6` 六维审查规约登记至 `deploy/plugins-manifest.json`（总计 **15 款**纯离线工作台插件：**13 默认开启 + 2 思维导图按需开启**，归入工具箱底部 `平台默认基础组件` 折叠区，替代已禁用的 `experimental-cot-translation-bundle`）；
  - 在 `deploy/instance/community-bundles.py` 为其写入内网默认配置（`languageMode: manual`、`targetLanguage: zh-CN`、`strength: C`［常驻 head `-2000` / mid `5100` / tail `11200` 三段提示词］、`preserveCodeTerms: true`、`showQuickSwitch: false`），并通过 `drop_client: true` 与 `neutralize_public_net: true` 剥离侧栏底部快切与外链，零界面噪音即可将内部推理（thinking）、中间步骤说明与工具调用描述（含 `运行命令 · ...` 与 PTC `run_code` 描述）统一锁定为规范简体中文，同时保持代码、命令、路径、标识符与原始报错不翻译，并保留 `/language` 斜杠命令供按需临时切换。

- **修复 `.xlsx` 显式列宽表格导入必现 `Missing sheet block ... for sheet uni1` 缺陷并加固 `.univer` 影子缓存自愈**：
  - 根治 `deploy/instance/community-bundles.py` `__autoFitImportedWorkbookColumns` 将 `outEnvelope.sheetBlocks` 按引用直传给上游 `transformSnapshotToWorkbookData` 遭原地清空（`block.data = null`、`sheetBlocks.length = 0`），导致已设置全列显式列宽且 `defaultColumnWidth >= 80`（`touched === false`）的 `.xlsx` 台账在预览导入阶段 100% 抛出 `Missing sheet block <id> for sheet uni1` 的问题（改为传入浅拷贝副本保护原 `sheetBlocks`）；
  - 为 `__obEnsureShadow` 与 `__obBuildOfficeState` 增加 SQLite 伴生文件（`-wal/-shm/-journal`）清理、失败影子自动回滚清理以及损坏影子单次自动重建自愈，提升多节点 NFSv4 下 Univer 在线打开稳定性（`_INTRANET_SANITIZE_REV = 22`）。

---

## [1.2.7] - 2026-12-17

**开源 Univer Core 富编辑器多人实时协同（ADR 0010 Plan B1 完整落地）、多令牌知识库加密托管与数字员工零配置团队共享、`.html` 沙箱预览、单行动态折叠思考抬头、主动图示化与 PTC/ZIP 运行时加固**

### 新增与优化 (Added & Changed)
- **开源 Univer Core 富编辑器 + Yjs / `JSONX.transform` 多人实时协同（严格兑现 ADR 0010 Plan B1）**：
  - 在 `deploy/univer-collab/` 接入纯开源 Apache-2.0/MIT 官方套件 `@univerjs/{core,presets,preset-docs-core,preset-sheets-core,preset-sheets-filter}@1.6.3`（零 `@univerjs-pro/*`、零到期锁、零人数上限、零水印、100% 离线拆包并剥离第三方 CSS 占位外链、Chrome 88 兼容），以 `gzip` + `ETag 304` + 内容指纹防陈旧缓存分发；
  - `docType === 'docx'` 挂载完整 **Univer Docs** 富文本文档编辑器（字体、字号、加粗/斜体/下划线、对齐、列表、表格编辑、撤销/重做、缩放、分页纸张视图），基于 `@univerjs/core` `JSONX.transform` 实现字符级并发 OT 收敛与 Yjs 持久化；`docType === 'xlsx'` 挂载完整 **Univer Sheets** 电子表格编辑器（公式栏、单元格样式、合并单元格、多 Sheet、行列宽与筛选），基于 Yjs CRDT 实现实时同步与公式重算；
  - 升级 `deploy/platform/app/collab_codec.py` 与 `deploy/univer-collab/shared/doc-schema.mjs` 至 Schema v2，支持 Word 复杂表格（含 `w:gridSpan`/`w:vMerge` 合并单元格、样式、边框底纹与列宽）与 Excel 多工作表/公式/样式/合并单元格的高保真导入导出，同时自动无损迁移 `univer-collab-data` 卷中历史 v1 房间；
  - 消除双层重复状态栏：`<DocumentSurface />` 透传 `&embedded=1`，协同页嵌入态自动隐藏重复 `.collab-header`（独立访问保留），并叠加 `pointer-events: none` 远端实名彩色光标与选区提示。
- **平台多令牌知识库加密托管与数字员工上架零配置团队共享**：
  - `kb_bridge.py` 将平台托管令牌池升级为服务端主密钥加密存储（`token_cipher`，向后兼容旧明文迁移）与 `all`（全员公共）/ `assigned`（场景或部门定向授权）分级管控，`/ops → 服务与模型 → 协同与知识检索` 提供结构化成员选择弹窗（按姓名/账号/部门筛选，零裸逗号文本框）与 `由数字员工上架托管` 来源标识；
  - 抽离共享组件 `<PersonalKbTokensModal />` 至 `@dsh-web/ui` 由资料库与工坊同源复用；工坊数字员工编辑页常驻「绑定知识库空间」与「管理我的专属知识令牌」快捷入口，携带个人专属知识空间的数字员工审批上架通过后自动将对应个人令牌安全托管进平台令牌池并随数字员工授权变更双向同步，同组获权同事零配置直接使用。
- **工作台体验增强与技能/PTC 运行时加固**：
  - `<DocumentSurface />` 新增 `.html`/`.htm` 安全沙箱预览（`sandbox="allow-scripts"`、`referrerPolicy="no-referrer"` + `网页预览 | 查看源码` 切换）；
  - `dsh-web-nav` 升级对话思考块为默认单行动态折叠抬头（流式思考中与完成后均保留当前步骤单行摘要，点击展开后完整展示并保持手动展开态），并将超长 `本轮运行失败` 报错限制为最大 `120px` 可滚动防溢出容器，杜绝遮挡底部指标栏；
  - `presets.mjs` 与 `start.sh` 增补主动图示化呈现纪律（`dsh-genui` 12 类图表 + `dsh-md-plus` 离线 Mermaid + 离线自包含 `.html` 报告）；
  - `ptc-syntax-guard.mjs` 增补 PTC 模式下禁直调非 `run_code` 工具与防 >6KB 大载荷 JSON 截断（`Unterminated string in JSON` / `MALFORMED_RESPONSE`）的纪律与中文自愈修正提示；
  - `catalog.py` `parse_uploaded_skill_archive()` 支持 Windows `GB18030`/`CP936` 非 UTF-8 ZIP 技能包文件名自动解码，并在检测到预损坏 `U+FFFD` 乱码文件名时 Fail-Loud 精确报错拦截；
  - 单参数 `contextWindow` 全链路比例推导模型输出上限：`compaction-policy.mjs`、`admin-patch.mjs`、`dsh-web-default-model`、`dsh-web-market`、`model_orchestrator.py` 与 `/ops` 模型表单统按 `max(512, floor(W * DSH_MODEL_MAX_OUTPUT_RATIO))`（默认 `0.125`，即 `32K→4K`、`128K→16K`、`256K→32K`）自动推导并热同步 `maxTokens`，上下文压缩摘要预算按其 50% 比例推导（清零硬编码 `8192`），网关自动裁剪超限 `max_tokens`/`max_completion_tokens`（尊重显式 `extra_body`/`default_body` 覆写）。

---

## [1.2.6] - 2026-12-17

**唯一国网公文排版与合稿引擎收敛（100% 对齐单位 `公文模板.wps` 规范、退役重叠插件 `gongwen-skill` 与 `@deepwhale-cn/dsh-doc-merge`）、内网邮箱快捷入口动态显隐与员工个人关闭偏好永久尊重**

### 新增与优化 (Added & Changed)
- **公文与 Word 排版工具全平台收敛为唯一标准（退役 2 款重叠插件，16 → 14 款零撞车离线插件）**：
  - 正式退役存在版式口径冲突的 `gongwen-skill` 与输出非国网样式的 `@deepwhale-cn/dsh-doc-merge`（写入 `retired_builtin_ids` 并自动从 PG 与在线容器清理残留），14 款在役插件收敛为 12 默认开启 + 2 思维导图按需开启；
  - 将 `skill-sgcc-word`（`build_docx.py`）升级为 `build`（从 0 生成）+ `clean`（已有 `.docx/.md/.txt` 一键套模版清洗）+ `merge`（多文件/目录自然序带目录页与标题降级合稿成册）三合一唯一公文排版引擎，完整落实单位标准 `公文模板.wps` 全部要素：A4、上 3.7 / 下 3.5 / 左 2.8 / 右 2.6 cm、页眉 1.5 cm、页脚 2.5 cm、22 行 × 28 字网格、标题二号 `方正小标宋_GBK`（28 磅行距后空 1 行）、正文及三/四级标题三号 `方正仿宋_GBK`（不加粗、29 磅固定行距、`firstLineChars=200` + `32 pt` 首行缩进 2 字符）、一级标题三号 `方正黑体_GBK`、二级标题三号 `方正楷体_GBK`、表题 `表X XXX`（三号居中）与表格四号 `方正仿宋_GBK` 单倍行距 + `#D7D7D7` 灰底加粗跨页重复表头 + 黑色单细线边框、正文末尾「附件：1.XXX / 2.XXX」悬挂对齐、另页顶格三号 `方正黑体_GBK`「附件：」+ 二号小标宋标题，以及四号 `宋体` `— 页码 —` 奇右偶左页脚；
  - `deploy/doc-service/app.py`（资料库「文档批处理 → Word 公文排版与合册」）与 `deploy/instance/plugins/dsh-web-library/host.js`（会议纪要 Word 导出）同步对齐上述 100% 一致的公文规范，全平台零双轨口径。
- **永久尊重员工手动关闭偏好**：
  - `CatalogStore`（`seed_builtins` / `upsert_item` / `update_acl`）不再因管理员编辑或将能力设为 `default_enabled=True` 而清空非核心项的 `user_enables(state='disabled')` 记录；除 4 个核心底座外，员工主动关闭的能力持续保持关闭，同时对未手动关闭及新授权员工继续默认生效。
- **内网邮箱快捷入口随授权与启用状态动态显隐**：
  - `runtimeBus.js` 广播实时技能与插件启用快照，`EquipmentBar.jsx` 仅在授权且启用 `sgcc-intranet-mail`（或当前数字员工显式绑定）时显示底栏「内网邮箱」胶囊（关闭/撤权时自动解除会话勾选）；`AccountSection.jsx` 仅在 `sgcc-intranet-mail` 与 `dsh-sgcc-sso-auth` 同时启用且挂载时显示「设置 → 账户信息 → 内网邮箱认证」。

---

## [1.2.5] - 2026-12-16

**弹性容器冻结秒醒池（`docker pause` + `< 1s` 透明唤醒 + 内存水位 LRU 淘汰）、业务应用按需开关与个人 `.tgz` 直出申请上架、全站表单对齐、内网源去 `macOS` 与底座离线办公/RPA 运行时增强**

### 新增与优化 (Added & Changed)
- **弹性容器冻结池（0% CPU 驻留 + `< 1s` 透明解冻无 504 + 内存水位防 OOM）**：
  - `guardian` 新增后台冻结与水位守护循环：闲置达 `DSH_PAUSE_IDLE_SECONDS`（默认 `1800s` = 30 分钟）的非 `keep_alive` 容器（自动避让近期将触发的定时任务）自动执行 `docker pause`（0% CPU，宿主机启用 Swap/zram 时尽力执行 cgroup v2 `memory.reclaim`）并将 CHP `/user/<username>/` 切换至 `guardian` 唤醒代理；
  - 员工再次打开页面或重连 WebSocket 时，`guardian` 对同用户并发请求自动合并去重，执行 `docker unpause`、恢复 CHP 路由、刷新 Hub 活跃时间并透明转发首包 HTTP/WebSocket 流量（`< 1s` 无感秒醒，彻底消除冷启等待与 `504`）；
  - 当 Worker 可用内存低于 `DSH_PAUSE_MIN_FREE_MEM_PCT`（默认 `20%`）或触及 `DSH_PAUSE_MAX_PAUSED` / `max_concurrent_instances` 时，后台巡检与启动前钩子按 LRU 优雅淘汰最久冻结的非保活容器；`ElasticPauseProxy` 保护冻结路由不被 Hub `check_routes()` 覆写，`IntranetSpawner.stop()` 在停机前自动先解冻防 Docker `409`，`/ops` 区分展示 `运行中` 与 `已冻结（秒醒）` 状态。
- **工具箱业务应用按需 `Switch` 与个人 `.tgz` 直出「申请上架」**：
  - 放开 `POST /api/catalog/toggle` 与 `list_authorized_for_user` / `list_instance_fulfillment` 对 `category === "app"` 的按需启停支持（与其余 4 类 100% 统一）；员工可在 `工具箱 → 业务应用` 按需开关已授权业务应用（关闭后侧栏 `工具箱 ›` 浮层与容器履约即时隐藏，不收回管理员授权）；
  - 个人上传的 `.tgz` 应用/插件卡片在操作栏直接露出「申请上架」按钮（不再藏入 `⋯` 菜单），私有试用验证通过后一键申报全员或指定范围共享。
- **内网离线软件源去 `macOS` 与全站表单对齐打磨**：
  - 员工端「开发者中心 → 内网离线软件源」与 PyPI 指引移除 `macOS`，统一呈现 **`Windows PowerShell | Linux`**（默认选中 `Windows PowerShell`）；
  - 全局归一化 `@dsh-web/ui` 与 `/ops` 的 `.q-field__label` 最小高度，消除多列网格中首列 `.q-field` 残留底边距导致的横向基线错位，统一工坊 MCP 端点/参数行、`SKILL.md` 元数据行、扩展包上传弹窗及 `/ops` 多列网格的行高与列宽对齐。
- **底座实例离线办公与受控浏览器运行时补齐（严守纯底座边界）**：
  - 底座实例镜像与 PyPI 黄金源增补 `olefile>=0.47`、`defusedxml>=0.7.1`，容器镜像预装全局 `playwright`（复用既有 `/root/.cache/ms-playwright` 离线 Chromium，不重复下浏览器）与 `tsx` 并配置 `NODE_PATH=/usr/local/lib/node_modules`，供任意标准技能脚本离线直接调用；
  - `deploy/instance/browser-gate.mjs` 在 CDP 代理端口（`127.0.0.1:9222`）收发数据帧时同步续期 `lastUse`，避免长时自动化脚本在执行中触发闲置关闭。

---

## [1.2.4] - 2026-12-16

**四大扩展能力链路全开放标准升级（`agentskills.io` + MCP `2025-03-26` + 员工 `stdio` & 个人 `.tgz` 隔离自用 + 6 项深度审计 Bug 修复）与管理员工作台权限可见性均等化**

### 新增与优化 (Added & Changed)
- **前后台 5 类能力命名 100% 统一与全 5 类个人用建合一**：
  - 统一员工工作台「工具箱」与 `/ops → 能力目录` 命名口径为 **`业务应用` | `数字员工` | `技能` | `MCP 连接器` | `工作台插件`**（原「办公技能」→「技能」，「服务连接器 / 工具连接器 (MCP)」→「MCP 连接器」）；
  - 全 5 类在工具箱均开放 `全部 / 平台提供 / 我创建的` 筛选与个人自建/上传试用及 `申请上架` 审批闭环：员工可在「业务应用」与「工作台插件」上传符合 8 项离线与容器形态预检的标准 `.tgz` 包（纯前端应用秒级热挂载私有试用、纯实例插件隔离安装至个人容器重启生效、含 `service/` 全栈应用经管理员审批上架启动，绝不污染平台共享软件源）。
- **技能（Skill）全面对齐 `agentskills.io` 开放规范**：
  - 后端改用 PyYAML 无损解析与回写 YAML frontmatter（完整保留 `name` 严格 kebab-case 与根目录/导出 `.zip` 一致、`description <= 1024` 多行文本、`license`、`compatibility <= 500`、`metadata`、`allowed-tools`），彻底移除非标 `.tgz` 技能上传与写死 `scripts/browser_inspect.py` 注入；
  - 员工端工坊与 `/ops → 能力目录 → 技能` 全面升级多目录文件树工作区（`SKILL.md` + `scripts/` + `references/` + `assets/`，支持文本在线编辑、任意二进制资源上传/下载、本地文件夹 / `.zip` / `.md` 导入导出及生成文件文本预览）；实例宿主同步改用包含全部附属文件的 SHA-256 校验戳。
- **MCP 连接器全面对齐 MCP `2025-03-26` 并向员工开放隔离容器 `stdio`**：
  - 新增共享探针引擎 `mcp_probe.py`，支持 **`Streamable HTTP`**、**真实 Legacy `SSE`（`event: endpoint` 握手）** 与 **容器隔离 `stdio`**（自动剥离平台控制令牌等敏感变量）三种标准传输，支持 `Tools / Resources / Prompts` 全能力发现与在线调用及多服务 `mcpServers` JSON 导入/导出 `mcp.json`；
  - 员工端清晰拆分为「标准 MCP 服务」与「HTTP 接口转 MCP」（新增 `PATCH`、结构化参数/示例体编辑与未保存在线试调 `POST /api/workshop/mcps/test-compile`），并在员工工坊与 `/ops` 同步提供实时 **MCP Inspector**（`Tools / Resources / Prompts / mcp.json`）。
- **管理员工作台能力可见性均等化（去隐式特权暗门）**：
  - 移除 `/api/catalog`、`/api/instance/market`、`/plugin-index.json`、`/apps/*`、`/api/me/spawn-profile`、`/api/open/v1/catalog`、`/api/open/v1/directory/*` 及自定义开放服务用户级鉴权中的 `is_admin` 隐式绕过：`platform-admin` 保留 `/ops` 运营治理与原生轨迹只读巡检权限，但在本人工作台侧与普通员工遵循同等能力授权可见性策略（`assigned` 项须先在 `/ops` 授权后方可见可打开）。

### 修复 (Fixed)
- 修复员工工坊 `HTTP 转 MCP` 审批上架触发外部 SSRF `400` 且丢失 `base_url / endpoints / upstream_headers` 的问题；
- 修复 `/ops` 编辑保存 `open-svc-*` MCP 连接器触发回环地址 SSRF `403` 的问题；
- 修复 `/ops` OpenAPI/cURL 转 MCP 丢弃解析出的 `headers` 与 `auth_token`、`_debug_service_mcp` 忽略 `upstream_mcp_path` 以及实例探针 `host.js` 外层 10s 超时误杀 15s 工具调用的问题；
- 修复工坊自建数字员工 `ptcEnabled`（多工具并行加速）保存及审批上架时被丢弃的问题；
- 修复 `/ops` 编辑业务应用随包数字员工（`source === 'app_bundle'`）时误允许修改由 `cordis.patch.yml` 锁定的运行时字段，现前后端统一只读锁定并附 `?` 说明；
- 修复 `extension-starter-kit.zip` 中 `plugin-demo/` 无法通过 8 项预检的问题，并全量更新残留 `"7项"` 文案为 `"8项"`。

---

## [1.2.3] - 2026-12-15

**全平台信息架构与极简大厂级交互收敛：4 项零横线中性左侧栏 + 统一「工具箱 ›」右缘平铺浮层、工具箱单层五类用建合一、通用助手合多为一、`dsh-ppt` 升格核心底座与资料库「文档批处理」去撞名**

### 变更与优化 (Changed)
- **极简 4 项零横线中性左侧主导航 + 统一「工具箱 ›」右缘外弹平铺浮层**：
  - 顶栏恢复纯净品牌行（去冗余胶囊），左侧常驻精炼为 4 项中性左对齐基础入口（**`新会话`** → **`资料库`** → **`定时任务`** → **`工具箱 ›`**），彻底消除多处同色绿焦点撞车与生硬灰分割横线，统一克制中性灰白激活态，并理顺 `按员工` 模式下父分组与子会话的嵌套缩进；
  - 点击左侧 **`工具箱 ›`**（展开与收起窄栏均支持）紧贴左侧栏右边缘向外弹出紧凑单行平铺浮层（零遮挡侧栏列表、不拆二级分组），统一呈现 `演示文稿`、`会议纪要` 及已授权非撤权独立 `.tgz` 业务应用（差异化低饱和徽标，无截断副标题，支持 1 键直达与行尾星标钉选至左侧栏 `已钉选` 区跨刷新持久化），底部 **`更多…`** 直接进入完整 5 分类工具箱页面；
  - 将 `dsh-ppt`（演示文稿工作台）纳入 4 项核心底座保护清单（`CORE_FOUNDATION_CATALOG_IDS`：`preset-standard`、`dsh-univer-office`、`dsh-ppt`、`skill-platform-help`），防止普通用户误关闭，并将其工程归档目录统一对齐为 `/home/dsh/工作空间/演示文稿/`（与 `/home/dsh/工作空间/会议纪要/` 语义完全一致）。
- **工具箱重构为「单层五类 · 用建合一」（与 `/ops → 能力目录` 100% 同构）**：
  - 撤销原 `能力目录 | 我的工坊 | 开发者中心` 嵌套双层页签，改为顶部单层五类平铺：**`业务应用` | `数字员工` | `办公技能` | `服务连接器` | `工作台插件`**（默认落位 `数字员工`），`开发者中心`（开放接口手册 / 内网离线软件源 / 扩展包离线自测与脚手架）收口至右上角次级按钮一键切换；
  - `GET /api/catalog` 返回当前用户已授权的 `category='app'` 条目，在「业务应用」页签直接呈现归口部门、版本、随包专员、展陈视频/手册与一键 **`打开`** 工作台按钮（后端禁用接口拦截 `category=='app'` 与核心底座）；
  - `数字员工` / `办公技能` / `服务连接器` 推行「用建合一」：同一视图提供 `全部 / 平台提供 / 我创建的` 轻量筛选及右上角情景新建按钮（`+ 新建数字员工` / `+ 新建技能` / `+ 接入连接器`），其中业务应用随包专员动态标注 `来自：<应用名>`，服务连接器标注 `本地引擎 / HTTP 转 MCP / 远程接口` 形态标签；
  - `办公技能` 与 `工作台插件` 将平台默认基础项收纳至底部可折叠分区（`平台默认基础技能` / `平台默认基础组件`，搜索关键字命中时自动展开，核心底座项开关锁定开启防误关），主列表首屏聚焦高频扩展能力。
- **退役 3 个冗余通用数字员工、能力 100% 收敛至全能「通用助手」**：
  - 正式退役硬拆分的 `preset-writing`（公文与材料助手）、`preset-slides`（PPT 助手）、`preset-data`（表格与数据助手）并纳入 `retired_builtin_ids`（历史会话自动归入 `standard`，严格 0 文件空目录自动清理、含文件目录 100% 保留）；
  - 将全部 7 项通用办公技能（写作、国标 Word、Excel 对账、PDF 工具、统计图、多模态与平台帮助）与 4 款本地 MCP 连接器默认装配至全能 `preset-standard`（「通用助手」），完整保留 `切换助手` 下拉与 `按员工 | 按时间` 会话分组视图（零交互阉割）。
- **资料库内部「文档工具箱」更名为「文档批处理」并增加左侧栏固定入口**：
  - 消除与左侧主导航「工具箱」的同名撞车，将资料库内置的 Word/PDF/OFD/压缩包离线批量转换工具统一更名为 **「文档批处理」**，并在资料库左侧栏新增固定入口 **`实用工具 → 文档批处理`**（顶栏与文件行 `⋯` 菜单同步保留上下文入口）。

---

## [1.2.2] - 2026-12-15

**零功能阉割无损提速、恢复 `极速` 默认 PTC 并补齐 TypeScript 语法自愈双保险、多实例会话前缀粘滞缓存路由与断网单源双层提示**

### 新增与优化 (Added & Changed)
- **保留 `极速` 默认开启 PTC 并新增 TypeScript 语法自愈双保险（`ptc-syntax-guard.mjs` + Alembic `0039`）**：
  - 恢复 `fast_mode_ptc_default = true` 与内置 `dsh-fast` 档位默认 `ptc_enabled = true`（新增 Alembic `0039` 平滑恢复，`dsh-default` 思考档保持 `false`，`/ops` 仍可按档位在线切换），完整保留内网慢模型单轮并发调用工具与中间结果沙箱过滤的速度优势；
  - 新增 `deploy/instance/ptc-syntax-guard.mjs`：在 `*--ptc` 预设人设中注入单对象花括号传参纪律，并通过标准 `ptcRuntime` 服务接缝（零侵入 `node_modules`）对 `Expected ',', got ':'`（漏写 `{}` 对象花括号）、`Expected ']', got ':'`（误写 Python 切片）及推导式等语法异常追加精准中文修正指引，实现下一轮一步自愈。
- **零体验阉割上下文精炼与极速档零隐藏思考开销**：
  - 保留全套办公工具常驻与自然语言直呼体验，将 `dsh-genui` 默认档位从超载 `plus` 回调至官方标准档 `standard`（100% 保留全部 12 类统计图表、交互表格、页签与筛选测算器，剔除拾色器/IP 框/穿梭框等低代码表单冗余约 `6,500` Tokens，设置页仍支持 4 档自由切换）；
  - 当档位思考强度为 `reasoning_effort="none"`（`极速` 默认值）时，`apply_tier_request_overrides` 自动注入 `chat_template_kwargs: {"enable_thinking": false}` 关停 Qwen/vLLM 隐式长思考空转，流式请求默认补齐 `stream_options: {"include_usage": true}` 回传真实 `cached_tokens` 命中率（遇旧版网关 `400/422` 自动剥离全部附加扩展字段无损重试）。
- **多实例模型网关「会话前缀粘滞路由（Prefix Affinity）」**：
  - `ExactLlmEndpointRouter` 与 `ROUTING_STRATEGIES` 新增 `prefix-affinity`（会话前缀粘滞 · 缓存优先），并对多消息有状态对话自动按调用方与会话首消息指纹一致性哈希粘滞至同一健康算力实例（实例故障/429 时毫秒级自动漂移至备机），同步覆盖多实例标准 `/v1` 与非标精确路径模型池，最大化显卡 Prefix KV Cache 命中率。

### 修复 (Fixed)
- **断网双提示重叠遮挡与左栏底栏挤压截断收敛**：
  - 移除 `dsh-web-recover.mjs` 浮在工作台顶栏正中遮挡工具按钮的重复 `#dsh-recover-banner` 黄条，将连续心跳波动与 WebSocket `connecting / disconnected` 状态统一收口至左栏底部身份行**正上方**的独占整行状态卡（窄栏 `rail` 模式退化为带悬浮提示的状态图标按钮），彻底消除顶栏遮挡及左下角姓名与重连提示的双向挤压截断。

---

## [1.2.1] - 2026-12-15

**纯百分比零硬编码上下文压缩（根治 128K 内网模型每步双压缩死循环）、全档位上下文窗口无环热同步与存量升级自动默认关闭 PTC（Alembic `0038`）**

### 优化与修复 (Changed & Fixed)
- **纯百分比零硬编码上下文压缩（`compaction-policy.mjs`）**：
  - 提取单一共享策略模块 `deploy/instance/compaction-policy.mjs`（由 `admin-patch.mjs` 与 `dsh-web-market/presets.mjs` 同源复用，并通过重注册刷新 `cordis` 已挂载 generation），将 `@deepseek-ai/dsh-compaction-basic` 收敛为**零硬编码余量的纯比例模式**（默认 `headroomTokens: 0, thresholdRatio: 0.72, retainRatio: 0.12, maxTokens: 8192`，全量支持 `DSH_COMPACT_*` 环境变量覆盖）；
  - 彻底消除上游面向 `1M` 模型的 `65,536` 固定余量在 `128K` 内网模型上将触发阈值压低至 `48.8%`（对应 Qwen 中文分词约 `64%`）并紧贴不可压缩系统底盘导致每步连跑两次摘要的死循环，同时对 `8K ~ 1M` 任意上下文窗口及高 `maxOutputTokens` 模型 100% 按实际比例动态适配、零固定 Token 写死。
- **全逻辑档位 `contextWindow` 无环多跳联动与隐藏档位热同步**：
  - `model_orchestrator.py` 自动从逻辑档位绑定的物理算力节点推导真实 `contextWindow`，对未直绑节点的档位支持沿 `fallbackTier` 多跳无环回溯（或对齐主默认有节点档位）；
  - `/api/public/config` 新增 `all_enabled_model_tiers` 下发全部已启用档位（含 `visible_in_chat=false` 后台档位）的真实 `contextWindow`，由 `admin-patch.mjs`、`dsh-web-market` 与 `dsh-web-default-model` 免重启热同步至 `llm-pi-ai`。
- **默认关闭 PTC（`fast_mode_ptc_default = false`）与 Alembic `0038` 存量库无感迁移**：
  - 将新建与升级环境的 `fast_mode_ptc_default` 及内置 `dsh-fast` / `dsh-default` 档位 `ptc_enabled` 默认置为 `false`（新增 Alembic `0038` 自动复位 `v1.1.x / v1.2.0` 存量库的历史默认开关），彻底消除 `qwen38-flash-next` 等通用内网模型在 TypeScript `run_code` 沙箱写出 Python `:` 语法触发 `Expected ',', got ':'` 的报错重试与大段 SDK 提示词开销；管理员仍可在 `/ops → 路由与编排` 按档位随时开启。

---

## [1.2.0] - 2026-12-15

**通用办公与专业扩展底座全量升级：开源多人实时协同引擎（Plan B1 `univer-collab`）、双层多令牌公司知识底座桥接、全容器 7 天 `.trash/` 回收站、文档工具箱、一级会议纪要工作台、工作台 `C2` 极简交互正交收敛与自动三步收尾硬门禁（ADR 0010）**

### 新增 (Added)
- **双层多令牌公司知识服务底座（`sgcc-bdc v1.7.3`）权责解耦与直连检索**：停止将个人与共享资料草稿反向推送至外部知识底座（100% 本地闭环），新增 Alembic `0037`（`user_kb_tokens` 加密个人令牌表）、`/ops` 1~N 平台公共令牌池（含可选内置电力制度模拟空间开关）与员工端 `资料库 → 公司知识库` 一级视图（支持员工自助绑定/测试 1~N 个个人或部门专属知识令牌）；升级 `library_hybrid_search` 默认自动并入当前用户可见公共+个人知识空间，并向开放网关与 CLI 暴露 `/api/open/v1/kb/{spaces,search}` 与 `dsh-open kb`。
- **全容器 Web 产品形态与 7 天 `.trash/` 回收站统一、全格式「文档工具箱」与左侧一级「会议纪要」工作台**：清洗 `dsh-ppt` 桌面废纸篓与第三方私货设置页签，将其作品目录与删除动作统一接入 `/home/dsh/工作空间/PPT 助手/` 与 7 天 `.trash/`（同步桥接 `doc-service` 离线 PDF/PNG 回环导出）、拦截 Agent `fs.deleteFile` 接入工作空间回收站并修复 Univer 表格对齐枚举报错；新增纯离线全格式「文档工具箱」（Word GB/T 9704 版式清洗/多稿排序合册/旧版 `.doc/.xls/.ppt` 升级、PDF/OFD 斜向水印/混排合并/拆分删页旋转/抽表转 Excel/扫描 OCR 转 Word、`.zip/.rar/.7z` 目录预览与解压）；将「会议纪要」升级为左侧主导航一级三栏工作台（归档于 `会议纪要/` 并接入 `.trash/`，支持 30 秒分片录音、HTTP 206 音频跳播回放、单位名录同事声纹实名映射及单一标准模板分项导出 `.docx` 纪要与 `.xlsx` 行动待办台账）；强化「我的工坊」（`cURL`/OpenAPI 转托管 MCP 桥接与带参 `tools/call` 在线试调、一句话生成 `SKILL.md`+脚本及 `.zip` 导出、数字员工绑定知识空间 `kb_space_ids`）并新增扩展包第 8 项 Web 容器产品形态预检门禁。
- **纯开源多人实时协同引擎（Plan B1 `deploy/univer-collab/`）与平台开放协同契约**：针对 `dsh-univer-office@0.6.2` 商业许可 `2027-02-03` 到期及 3 人并发编辑限制，新建 Apache-2.0 `@univerjs/core` + MIT `Yjs` + `ws` 轻量协同服务并纳入 `04-core` 与离线打包流水线，零水印、零到期锁、无并发人数上限；新增 Alembic `0034`（6 张协同与共享表）、`/api/open/v1/collab/docs` 全生命周期接口（创建、`visibility_scope="app_isolated"` 业务隔离房、动态 ACL 与一键锁房只读、带 `X-Collab-Rev`/`X-Collab-Sha256` 的实时 `.docx`/`.xlsx` 导出、快照与回滚、一键另存个人资料库）、同源浏览器反代 `/services/platform/collab/view/{collab_id}` + WSS 通道，并升级 `@dsh-web/ui` 至 `1.1.0`（`<DocumentSurface collabId onCollabPresence />`）。
- **资料库轻量化原地「共享协同」与透明 L0/L1/L2 分层索引详情抽屉**：`dsh-web-library` 左侧栏新增「共享协同（我共享的 / 与我共享）」，支持单文件与文件夹原地共享、按人或按 `/api/idp/directory` 部门一键展开授权、平台受控目录 `DSH_SHARED_LIBRARY_DIR` 托管（零跨人 NFS 挂载）；新增 Alembic `0035`（`library_folder_index`、`library_doc_index` 与章节切片索引）与 `GET /api/library/index/detail`，点击索引状态点或 `⋯ → 查看索引大纲` 即打开「索引结构详情」抽屉透明检视 L0 目录导览、L1 摘要大纲与 L2 切片。
- **青衡 2.0 单舱启动台、工作台 `C2` 一体式界面、受控浏览器手动实时接管与正交能力矩阵**：升级 `/hub/spawn-pending` 为单舱统一启动台（新增 Alembic `0036` 定时任务唤醒状态表）；空白会话升级为 `C2` 一体式排版，对话流升级为 `48px` 极简顶栏、默认「简洁」工作步骤、异步柔和追问胶囊、Univer 紧凑文件卡 + 右侧宽屏分屏画布与后台记忆任务静默排队；受控浏览器新增人机验证自动暂停、`手动操作网页` 一键实时接管与鼠标按下拖拽透传；在役工作台插件收敛为 **16 款纯离线插件（14 默认预烘焙 + 2 思维导图按需）**，内置办公技能正交收敛为 **9 项**（自动清退重叠旧脚本技能）。
- **前端 AST/Cordis 静态硬门禁（`js-check.mjs`）与一键确定性滚动发版（`./dshctl.sh rollout`）**：新增 `oxlint` `no-undef` / TDZ / React Hooks 静态拦截与 14 个内置 Cordis 插件严格 `inject` 挂载冒烟，新增 `./dshctl.sh rollout` 自动优雅回收旧镜像在线容器、可选 `--prewarm` 预热并串联 `doctor` 7 项健康巡检。

### 修复 (Fixed)
- **`.univer` SQLite WAL 热快照与弹窗左侧主导航保宽**：修复 `open-buffer` 直接拷贝运行中 `.univer` SQLite 主文件漏掉 `-wal` 导致连续打开 Excel 预览偶发 `HTTP 500 Missing sheet block` 的问题（升级为 `sqlite3 VACUUM INTO` 一致性快照）；排除 `dialog / [role="dialog"] / .q-modal / .q-drawer / .q-doc-surface / .q-doc-buffer` 内嵌 `[data-univer-iframe]` 误触发右侧分屏检测导致左侧全局主导航自动收起的问题。
- **跨节点与生产运维稳定性修复**：修复 `dshctl.sh` 在 `IP:PORT` 绑定语法下的端口矩阵解析与 `rollout` 容器 `ImageID` 读取；修复非阻塞平滑重启与资料库隐藏二进制 `.db` 文件展示；修复 `deploy/instance/start.sh:36` 在 EulerOS 5.10 + NFSv4 下缺少 `setpriv --init-groups` 及 `deploy/mock-isc/Dockerfile` 构建上下文缺失 `hub/sm_crypto.py` 的问题。

---

## [1.1.1] - 2026-12-09

**单职责原子化 HTTP 服务体系（零多合一空壳卡）、9 项原子能力独立映射与 `/ops` 静态资源自动指纹防缓存**

### 变更与优化 (Changed)
- **彻底拆清多合一占位卡，践行「1 个真实接口 = 1 条独立服务」**：`/ops → 服务与模型 → HTTP 服务与基础引擎` 全新部署默认仅保留运行中的核心底座 **`doc`**（以及 `.env` 显式配置了地址的服务），不再预塞未配置的 `speech / vision / image / embedding / decision` 多合一空壳卡片；「+ 接入 HTTP 服务」快捷模板全面拆分为 **9 项单职责原子模板**（`语音识别 (ASR)`、`说话人分离 (Diarize)`、`语音合成 (TTS)`、`视觉 OCR`、`文生图`、`图生图`、`向量化 (Embedding)`、`语义重排 (Rerank)`、`快速决策 (Decision)`），保存时自动关联对应未绑定的原子能力。
- **「工作台能力映射」升级为 9 项独立原子能力**：将 `图生图（image_edit）` 与 `文生图（image_gen）`、`语义重排（rerank）` 与 `文本向量化（embedding）` 彻底拆分为独立映射项（共 9 项：`speech_asr / speech_diarize / speech_tts / vision_ocr / image_gen / image_edit / embedding / rerank / doc_engine`），支持全量完整 URL 原样直发零拼接；同一底层服务提供多项能力时可按需指向同一服务，拆分部署时独立切换互不牵连。

### 修复 (Fixed)
- **`/ops` 前端模块化资源自动内容指纹防旧缓存**：`main.py` 启动时自动对 `ops_ui/` 全部 `.js / .css / .png` 计算 12 位 SHA-256 内容指纹并动态注入 `/ops` 页面与完整 7 面板 `importmap`，彻底消除版本升级后浏览器 `max-age=3600` 读到旧前端脚本的问题。

---

## [1.1.0] - 2026-12-09

**五节点生产拉网加固、HTTP 服务彻底解耦与 `PaddleOCR-VL` / `qwen-image` / 语音三能力独立路由**

### 新增 (Added)
- **HTTP 服务去硬编码与非核心预置真移除**：`/ops → 服务与模型 → HTTP 服务与基础引擎` 仅保留核心底座 `doc`（公共文档与 OFD 引擎）为不可移除项；`speech / vision / image / embedding / decision` 5 项可选预置服务全面支持在线改名、改说明、改适配器及永久移除（落库 `_removed: true` 重启不复活），需回挂时随时通过「+ 接入 HTTP 服务」快捷模板一键恢复。
- **工作台 7 项内置能力独立映射与全量 URL 零拼接直发**：新增 **`speech_tts`** 独立路由槽位，在 `/ops` 新增「工作台能力映射」配置弹窗，将 **工作台语音输入（`speech_asr`）**、**会议录音说话人分离（`speech_diarize`）**、**语音合成（`speech_tts`）**、**票据与图片识别（`vision_ocr`）**、**文生图/图生图（`image_gen`）**、**文本向量化（`embedding`）** 与 **公共文档引擎（`doc_engine`）** 彻底解耦——既可拆开指向各自独立服务器，也可按需共用同一服务；服务实例填全量完整接口 URL 时，网关原样直发、严禁擅自拼接路径。
- **`PaddleOCR-VL-0.9B` 与 `qwen-image` 模型池节点直连复用及图生图闭环**：`vision_ocr` 与 `image_gen` 均支持直接绑定模型池具体节点（`target_type="model_node"`，免重复填写 URL 与 `TSAK-Authorization` 等自定义请求头）以及独立 HTTP 服务 Chat 协议适配器（`openai_chat_vision` / `openai_chat_image`）；原生支持 `qwen-image` 文生图与图生图（`messages` + `extra_body` 宽高/步数/引导系数 + data URI/Markdown/URL 通用图像提取与服务端代拉），容器内 `dsh-open image` 同步支持 `--input / --width / --height / --steps / --guidance`。

### 变更与优化 (Changed)
- **三 Worker 跨节点真均衡调度与大集群分页扩容**：重构 `DockerSpawner.client` 为按节点 URL 隔离的线程安全连接池并引入 90 秒在途并发预留，根治多 Worker 集群下全部实例粘滞至首台节点与瞬时并发堆叠的问题；NFS 共享存储跨机调度自动按实时低负载重均衡；JupyterHub API 默认分页上限提升至 `2000`（`max=5000`），彻底消除 200+ 员工场景的用户列表截断。
- **非标精确路径模型直连均衡与多鉴权全兼容**：支持 `http://ip:port/llm/...` 等非标准精确路径大模型多实例加权均衡、真流式 SSE 透传、自定义请求头（零伪造 `Authorization: Bearer`）、`reasoning_effort` 智能归一化与 `model-gateway` 自定义头免阻断冷启。
- **32 位国网安全浏览器（Chrome 109）与纯 HTTP 局域网全栈兼容**：补齐 `Array.prototype.toSpliced / with` 与纯 HTTP 剪贴板垫片、Scalar 零外网代理、`DocumentSurface / Univer` 图片懒加载与 `dsh-web-nav` 高频 DOM 观察节流、后台标签页空闲轮询暂停与 `dsh-web-browser-sidebar` ELB 源地址修复。

### 修复 (Fixed)
- **容器 502 僵尸自愈与 EulerOS 5.10 / NFSv4 硬防线**：`front-proxy.cjs` 增加 `dsh web` 与 `standaloneproxy` 双子进程异常退出监控，避免进程挂死但容器常绿导致的持久 `502`；`start.sh` 增加 `iptables-legacy` 临时链 `conntrack` 实测回退与 NFS `root_squash` 显式报错；`egress-proxy` 封堵内网管控网段与 `:32376` Docker API SSRF 路径；`isc_auth.py` 适配 ELB `X-Forwarded-For` 防全员共享限流桶；修复 `library.py` 文档服务鉴权透传与 `doc-service` FD 泄漏及高页数上限护栏；修复离线打包与安装脚本（`build-offline.sh` / `install*.sh` / `dshctl.sh`）多处跨节点变量与离线包加载边界问题。

---

## [1.0.2] - 2026-12-09

**跨节点生产集群稳态加固、EulerOS 5.10 / 信创旧浏览器兼容与全链路高并发调优**

### 新增 (Added)
- **旧内核与受限宿主机显式兼容降级（`DSH_ALLOW_NO_LANDLOCK=1` / `DSH_ALLOW_NO_IPTABLES=1`）**：默认维持硬门禁；针对华为云 EulerOS 2.0（Linux `5.10` `< 5.13`）等无 Landlock 系统调用的算力节点，开启 `DSH_ALLOW_NO_LANDLOCK=1` 后自动告警降级开机并同步将 `dsh web` / `dsh headless` 沙箱策略切换至容器级隔离（内核升至 `5.13+` 自动恢复原生 Landlock）；容器 `start.sh` 自动探测 `iptables / iptables-legacy / iptables-nft` 及 `xt_state` 回退。
- **Win7 / 信创低内核浏览器与纯 HTTP 局域网兼容层**：`dsh-web-compat-dom.js` 补齐旧版 Chromium 缺失的 `AbortSignal.any / timeout / abort / throwIfAborted`、纯 HTTP 来源下的 `crypto.randomUUID` 以及 `pdf.js` Blob Worker 垫片透传；登录门户与 `/ops` 运营管理台增加低版本/IE 兼容内核提醒横幅；演练 `mock-isc` 内置 21 部门、302 账号脱敏组织名录 `roster_seed.json`。

### 变更与优化 (Changed)
- **全子栈容器资源护栏与数据库/文档节点调优**：全栈容器补齐 `mem_limit` 上限与 `50m × 3` 日志轮转；PostgreSQL 16 调优至 `max_connections=300 / shared_buffers=512MB`；节点 2 `16C/32G` 专职文档池调优为双副本各 `7C / 12G`、`JVM -Xmx1536m`，并增加孤儿临时目录定期清理、排队超时 `503` 快速保护与有界 `SHA256` 渲染缓存；实例内 `/tmp/*.log` 超 `20 MB` 自动截断轮转，远程静态 IP 免 10 秒 DNS 空转轮询。
- **控制面与网关高并发加速**：`ConfigStore` 引入短 TTL 内存缓存（写操作即时失效）、静态资源 `ETag / 304` 与避开 SSE 流的安全 GZip；托管业务应用反代改为共享 `httpx.AsyncClient` 连接池复用；LiteLLM 支持多 Worker 与超时注入，`OpenGateway` 支持上游 `HTTPError` 主备节点自动降级。

### 修复 (Fixed)
- **跨节点调度与守护稳定性修复**：修复 `DockerSpawner.get_ip_and_port()` 在 `host_ip=0.0.0.0` 下返回 `localhost` 导致跨机回连失败的问题；高端口分配增加并发锁与 60 秒在途预留，Hub SQLite 开启 `WAL` 模式与 `30s busy_timeout`；修复 `guardian` `DockerClient` 连接句柄未关闭泄漏，并禁止对 `OOM (exitCode=137)` 容器盲目死循环重拉。

---

## [1.0.1] - 2026-12-08

**五节点按用途分包交付、重庆内网 `cas_direct` 开箱即用与 GitHub Actions 自动化多层缓存发版体系**

### 新增 (Added)
- **五节点角色化离线分包与专属一键安装器（`control / doc / worker / core`）**：`deploy/build-offline.sh` 与 `deploy/build-offline.ps1` 支持按目标服务器职责拆分构建主控完整包（`control`，9 镜像 + 业务 `.tgz` + 字库）、文档双副本节点包（`doc`，独立 `:32110,:32111` `install-doc.sh` + `doc-compose.yml`）、算力节点包（`worker`，含 Landlock 内核参数、`:32376` 守护进程与防火墙配置的 `install-worker.sh`）以及控制面轻量热更包（`core`，仅 `hub + platform + egress-proxy` 约 `250~540 MB` 秒级滚动热更）。
- **GitHub Actions 自动化离线分包与 Release 发版流水线（`.github/workflows/offline-packages.yml`）**：支持 `main` 分支按变更目录智能增量打对应角色包、手动 `workflow_dispatch` 指定角色打包以及 `v*` 标签全自动构建全套四包 + 全套 `.docx` 手册工具包并发布 GitHub Release（自动与 `e2e.yml` 共享 8 个 BuildKit `type=gha` 缓存作用域并行 Bake、`pigz` 多核并行归档、缓存基础镜像与 `esbuild` CLI，并对超 `1.9 GiB` 主控包自动无损分卷上传）。

### 变更与优化 (Changed)
- **重庆电力内网开箱即用默认认证与青衡 2.0 本地登录页**：离线构建包默认预置 `DSH_IDP=isc`、`DSH_ISC_MODE=cas_direct`（对接重庆 `cas.cq.sgcc.com.cn`）与 `DSH_DEFAULT_ACCESS_MODE=all`，登录页直挂内网根证书一键下载入口；同时提供青衡 2.0 视觉对齐的 `native-login.html` 替代上游原生 JupyterHub 橙色表单。
- **扩展包 `.tgz` 确定性时间戳幂等拆包**：`catalog.py` 统一采用 `mtime=0` 恒定 GZip 头封装拆分后的前后端 `.tgz`，确保跨秒/跨天重跑 `install.sh` 100% 幂等跳过、零冗余容器重建。

---

## [1.0.0] - 2026-12-08

**首个正式生产定版基线（「渝电小信」纯底座 × 五子栈跨节点集群 × `/ops` v4.5 行业标准运营台）**

### 新增 (Added)
- **生产跨节点五子栈集群体系（`5 × 16C/32G + 2 TB`）**：拆分为 `01-data`（PostgreSQL 16 独立块盘）、`02-mirrors`（PyPI / Verdaccio / 驱动三合一离线源）、`03-llm-gateway`（LiteLLM 逻辑路由）、`04-core`（Hub / Platform / Egress Proxy + 托管应用 `dsh-app-*` `:32200~32299`）与 `05-worker`（`:32376` 跨机调度与 `:32300~32499` 隔离实例池），对外收敛唯一 `:31081` 高端口，配套一键自签根 CA HTTPS（`deploy/tls/gen-intranet-cert.sh`）、`dshctl.sh doctor` 巡检与 26 张核心逻辑表无损平滑迁移工具（`deploy/migration-tool.py`）。
- **统一身份、人员精准授权与极速预热池**：对接重庆 `ISC_SSO` 三模认证（`oauth2` / `cas_direct` / `cas_sso`）与国网 SOAP 组织同步；取消对脆弱组织树的强耦合，支持在 `/ops → 人员与权限` 按人员配置准入与能力批量赋权及双 Sheet Excel 预检导入；内置 Golden Profile 预烘焙、单实例默认 `4 GiB / 24h` 配额、「常驻保活」及 `guardian` 热实例预热池实现 `< 1s` 秒进工作台。
- **员工工作台四大工作面与全平台统一文档表面**：
  - 对话工作台：可在线定制的「通用助手（`preset-standard`）」+ 按需研发助手 + 12 项内置通用技能（11 默认 + 1 按需）+ 4 款本地连接器、`极速 › | 思考 ›` 动态胶囊与原生 `PTC` 并发调用、4 个快捷办公场景胶囊及 `Ctrl/Cmd + K` 指令面板；
  - 分层解耦语音能力：右下角紧邻发送键复用宿主原生 `conversation.input.activity` 语音转文字，并解耦提供独立「记录会议」工作台（30 秒分片防丢录音/传音频 + 多人声纹分离 + 参会人映射 + `.docx` 纪要）；
  - 个人多级资料库：与工作空间 1:1 同源、200 MB 分块上传、7 天 `.trash` 回收站与全文分块索引；`.docx/.xlsx/.csv/.tsv` 默认直进定制去水印版 `dsh-univer-office@0.6.2` 在线编辑自动回存，`.ofd/.pdf/.pptx/旧 Office` 由 `doc-service`（`LibreOffice` + `OFDRW` + **内置 49 款国网与办公字库**）提供高清逐页预览；
  - 正交三栏工具箱：`能力目录`（14 款纯离线工作台插件：`8 默认 + 6 按需`，旁路视频与手册展陈）、`我的工坊`（AI 生成 + 沙箱试跑 + 申报上架）与 `开发者中心`（离线 Scalar OpenAPI 3.1 文档 / 三合一内网软件源 / 7 项扩展离线预检与脚手架）。
- **独立运营管理台 `/services/platform/ops`（v4.5 七大无编号扁平治理面板）**：覆盖 `运行总览`（去重成效表与三 Sheet `.xlsx` 导出）、`服务与模型`（5 要素全量 URL 直探大模型与 4 要素 HTTP 服务/基础引擎、青衡原生单层调试抽屉与一键转 MCP）、`路由与编排`（`TypeSafe Jev` `/v1/systemone` 前置升档、`ak-*` 密钥、A/B 沙箱）、`能力目录`（行业标准分流接入、合并「配置与展陈」）、`人员与权限`、`操作审计`（`front-proxy` 服务端只读护栏下原生轨迹巡检）与 `运维与安全`（工单、日志、0 秒联网围栏、软件源与备份）。
- **双向流式开放公共能力网关与脚本工具链**：暴露 `/api/open/v1/*`（LLM、System-One 决策、文档解析转换、OCR、语音、生图、向量、个人资料库、人员名录与休眠容器唤醒 `automation/trigger`）及容器内免密 `dsh-open` CLI。
- **工程治理与标准发版体系**：沉淀 `tools/verify.py`（7 项严格快检 + 真 PG16 往返迁移 CI）、`tools/repo-check.py`（文档与七大链路防漂移）、青衡 `ui-lint.mjs`、根目录 `CHANGELOG.md` 及一键发版脚本 `tools/release.py`。

### 变更与优化 (Changed)
- **全仓语义化版本收敛**：统一 `pyproject.toml`、`deploy/platform/app/foundation.py`（网关 MCP 与 OpenAPI 版本输出）及离线打包脚本默认版本号至 `1.0.0`。
- **能力目录与视觉识别体验收敛**：`vision` 支持在「HTTP 服务与基础引擎」行内直选复用对话多模态档位或独立 OCR 服务；实现基础引擎 ↔ 能力目录健康徽标双向联动跳转与删除 `409` 拦截；放开除 `preset-standard`、`dsh-univer-office`、`skill-platform-help` 3 项核心底座外的全品类真下架（记入墓碑、重启不复活）。
- **场景脚手架标准化**：全栈业务应用打包、导出脚本与开发文档统一对齐 `agentskills.io`（`.zip/.md`）、标准三模式 MCP（`Streamable-HTTP/SSE`、`stdio`、`OpenAPI 转 MCP`）及原生 `.tgz` 插件/应用契约。

### 安全与隔离基线 (Security)
- 未获准入账号在网关与门户双层强制 `403` 拦截且零容器唤醒；平台数据库与日志零业务口令留存。
- 全栈业务应用写接口双重校验同源 `X-DSH-User` 与 `X-DSH-Source: browser`；容器出站强制走双模 `egress-proxy` 与 `iptables` Default Deny + Landlock 沙箱；受控浏览器硬拦截反控 `/ops`，登录页自动暂停由员工本人实时手登；`stdio` 连接器阻断 `LD_PRELOAD` / `NODE_OPTIONS` 等高危环境变量并全量单向脱敏敏感键。

### 已退役清理 (Removed)
- 彻底清退 `onlyoffice/documentserver`、团队共享知识库、自动登录凭据保险箱、自研资料库页内简易编辑器、月度 `YYYY-MM` 套娃目录、`dsh-vl` 独立视觉模型档位、冗余「标准能力槽绑定」二次映射页签以及针对 Skill/MCP 的非标准私有 `.tgz` 封装。
