# Catalog, Ops Console & Audit Specification

## Purpose

定义工具箱单层五分类（用造合一、与 `/ops` 100% 同构、右上角收纳「开发者中心」及折叠平台默认基础组件）、18 款纯离线标准插件（14 默认开启 + 4 按需开启，含 `dsh-tool-search@0.1.19` 渐进式工具懒加载与 `dsh-univer-office` 技能触发按需挂工具）与六维防撞车门禁、唯一国网公文写作/去 AI 味审校/排版合稿引擎、`user_enables` 个人偏好尊重与邮箱动态显隐、`/ops` 7 大扁平治理台与三 Sheet 成效报表、企业级后台表单交互红线，以及管理员跨实例原生轨迹只读巡检契约。

## Requirements

### Requirement: Single-Layer Five-Category Toolbox, Unified Workshop Creation, and Foundation Folding
The `工具箱` page SHALL render a single five-category bar (`业务应用`, `数字员工`, `技能`, `MCP 连接器`, `工作台插件`) plus `开发者中心` (whose mirrors list `Windows PowerShell` and `Linux` without `macOS`). All five categories SHALL unify platform and personal items, let authorized employees toggle non-core items ON/OFF (including `业务应用`), show a visible `申请上架` button on eligible personal `.tgz` cards, and run 8-check preflight on uploaded `.tgz` bundles.

#### Scenario: Administrator delists a non-core built-in catalog item
- **WHEN** an administrator delists an optional built-in skill, connector, or plugin in `/ops → 能力目录`
- **THEN** a tombstone is recorded so the item does not resurrect on restart and only returns if explicitly re-imported

#### Scenario: Employee toggles an authorized business app on demand in Toolbox
- **WHEN** an authorized employee toggles a platform `业务应用` `Switch` OFF or ON in `工具箱 → 业务应用`
- **THEN** `POST /api/catalog/toggle` persists the personal preference, `/api/instance/market` and the sidebar `工具箱 ›` flyout immediately hide or restore the app while preserving the employee's admin grant

#### Scenario: Administrator updates default_enabled without overriding explicit employee opt-out
- **WHEN** an employee explicitly toggles off a non-core default-enabled item in Toolbox and an administrator later saves that item or sets `default_enabled` to `true` in `/ops`
- **THEN** the platform preserves that employee's explicit `disabled` preference in `user_enables` while enabling the item by default for all other authorized employees who have not opted out

#### Scenario: Intranet mail shortcuts hide dynamically when unauthorized or disabled
- **WHEN** an administrator restricts `dsh-sgcc-sso-auth` or an employee disables it in Toolbox
- **THEN** the unified plugin unregisters its bundled `sgcc-intranet-mail` skill, hides the composer `内网邮箱` shortcut pill (auto-unarming active session equipment), and hides `内网邮箱认证` in `设置 → 账户信息` immediately upon runtime-state refresh

#### Scenario: Viewing showcase video, manual, or screenshots in Toolbox drawer stays in-page
- **WHEN** an employee opens a capability drawer in `工具箱` and clicks `在线预览手册`, `放大播放`, or any screenshot thumbnail
- **THEN** the workbench opens a wide in-page `<Modal size="xl">` embedding the PDF manual, video player, or keyboard-navigable image lightbox without opening a new browser tab

#### Scenario: Employee uploads a personal `.tgz` app or plugin, uses it privately, and submits for approval
- **WHEN** an employee uploads a standard `.tgz` package under `工具箱 → 业务应用` or `工作台插件` and clicks the visible `申请上架` button on the card
- **THEN** `preflight.py` validates all 8 checks, pure instance bundles run privately in the uploader's own isolated container (full-stack `service/` bundles queue cleanly for admin approval), and `/ops → 能力目录 → 上架审批` publishes the verified tarball upon approval

#### Scenario: Employee browses Toolbox five categories and tests a personal MCP connector
- **WHEN** an employee opens `工具箱`, views authorized `.tgz` apps under `业务应用`, switches to `MCP 连接器`, configures `Streamable HTTP`, `SSE`, `stdio`, or `HTTP 接口转 MCP`, and runs the right-pane MCP Inspector
- **THEN** `业务应用` lists authorized and personal apps with manual/video drawer and launch, `MCP 连接器` discovers live `Tools`, `Resources`, and `Prompts` with schema-driven `tools/call` and server-side masked headers, and `preflight` flags any `.tgz` invoking desktop OS trash or Finder

### Requirement: Collapsible Foundation Assets, Core Protection, and Container-Form Preflight
The `工具箱` page SHALL fold platform-default foundation skills and workbench plugins into collapsible bottom sections that auto-expand on search, SHALL include `dsh-ppt` in the 4 core-protected foundation items alongside `dsh-univer-office`, `preset-standard`, and `skill-platform-help` (non-delistable and non-disableable), and SHALL enforce 8-check Web-container form compliance in `preflight.py`.

#### Scenario: Searching for a folded foundation plugin in Toolbox
- **WHEN** an employee opens `工具箱 → 工作台插件` and searches for a platform-default foundation component such as `Univer` or `PPT`
- **THEN** the bottom `平台默认基础组件` fold auto-expands to reveal the matching card while keeping core-protected switches locked ON

### Requirement: Eighteen Orthogonal Offline Plugins, Deferred Tool Search, Unified Official-Doc Engine, and Six-Dimension Collision Gate
The platform SHALL manage 18 offline plugins (14 default + 4 on-demand) via `deploy/plugins-manifest.json`, SHALL gate `dsh-univer-office` tools via `AgentToolRegistry`, SHALL provide bilingual deferred tool loading across native and PTC presets via `dsh-tool-search@0.1.19`, SHALL fuse anti-AI-slop into `skill-sgcc-word`, and SHALL block duplicate office engines.

#### Scenario: Extension bundle contains a conflicting spreadsheet engine or overlapping route
- **WHEN** an administrator runs offline preflight on a `.tgz` package bundling `@fortune-sheet/*` or claiming an occupied plugin HTTP prefix
- **THEN** preflight fails loudly naming the violated `P-CHECK` or duplicate engine rule and blocks publication

#### Scenario: New user launches a fresh workspace from Golden Profile
- **WHEN** an authorized user boots their isolated instance for the first time
- **THEN** all 14 default-enabled orthogonal general and workbench-foundation plugins (including `dsh-univer-office`, `dsh-tool-search`, `dsh-compaction-weave`, `@deepseek-ai/dsh-session-auto-resume`, `dsh-ppt`, `dsh-sgcc-sso-auth`, `dsh-prime-memory`, `dsh-genui`, `dsh-message-rewind`, and `dsh-language-guard`) are active immediately offline while the 4 on-demand plugins (`@deepseek-ai/dsh-experimental-session-search`, `@deepseek-ai/dsh-timeline`, `@jeffreylong/dsh-mindmap`, `dsh-xmind-excel`) remain opt-in and retired items (`dsh-kill-ai-slop`, `dsh-web-microcompact`, `meow-memory`, `gongwen-skill`, `mcp-pdf`, `mcp-fetch`) are pruned automatically

#### Scenario: First-turn tool surface slimming in native and PTC presets
- **WHEN** an employee starts a new conversation in `standard` or `standard--ptc` without loading Office/PPT skills
- **THEN** `univer_*` and `ppt_*` tool declarations remain absent on Turn 1, redundant `apply_patch` is disabled on `tool-fs`, long-tail tools and external MCP servers are collapsed behind `tool_search` / `tool_describe` / `tool_call` plus a compact grouped manifest (stripping both `ToolArgsMap` and `ToolOutputMap` entries in PTC mode), and invoking a matching skill or calling `tool_search` with Chinese or English queries dynamically exposes the needed tools for subsequent turns

### Requirement: Mode A Managed App Online Config and Hot Rebuild
The platform SHALL allow administrators to edit default logical model tier, container resource quotas, and masked environment variables for Mode A managed `.tgz` apps (`dsh-app-*`) in `/ops → 能力目录`, applying changes via `guardian` `< 1s` hot container rebuild without repackaging or losing app databases and persistent volumes.

#### Scenario: Updating environment variables on a mounted Mode A app
- **WHEN** an administrator saves an updated model tier or env var for a `dsh-app-*` app in `/ops`
- **THEN** `guardian` recreates the app container with the new configuration while preserving its `dsh-app-data-*` volume and database

### Requirement: Flat Seven-Panel Ops Console and Usage Analytics Export
The `/services/platform/ops` console SHALL provide 7 flat top-level panels (`运行总览`, `服务与模型`, `路由与编排`, `能力目录`, `人员与权限`, `操作审计`, `运维与安全`) preserving legacy hash redirects, and SHALL aggregate UTC+8 `usage_daily` analytics into scenario detail and department adoption views exportable as a 3-sheet `.xlsx` report excluding warmups/inspections and deduplicating unique users.

#### Scenario: Exporting usage analytics report from Ops overview
- **WHEN** an administrator selects a `7/30/90`-day window in `运行总览` and clicks export `.xlsx`
- **THEN** the download contains 3 sheets covering summary, scenario breakdown (flagging idle capabilities), and department adoption with deduplicated `DISTINCT username` totals

### Requirement: Enterprise Ops Form and IME Search Guardrails
All `/ops` and studio UI forms SHALL use structured editable tables for lists and key-value pairs (banning raw newline/comma-separated `<textarea>`), SHALL tuck explanatory text inside `?` hover/click help popovers with plain natural Chinese labels, and SHALL isolate live search result updates so DOM focus and Chinese IME `isComposing` are never interrupted.

#### Scenario: Typing Chinese characters in Ops live search boxes
- **WHEN** an administrator enters Pinyin in the Users & Permissions or Audit search input while `isComposing` is true
- **THEN** the input retains DOM focus and completes IME composition cleanly while filtering the detached result container

### Requirement: Audit Logging and Server-Enforced Read-Only Trajectory Inspection
The platform SHALL preserve audit filtering, search, red-box keyframe playback, and CSV export, SHALL replace legacy `摘要` on `/ops → 操作审计` session rows with direct `导出轨迹` (`.md`/`.json` across running, paused, and stopped-with-confirm-start containers), and SHALL let `platform-admin` inspect native trajectories under server-enforced `front-proxy.cjs` `403` read-only guardrails recording `admin_inspect_instance`.

#### Scenario: Administrator inspects a user's trajectory and attempts a mutating action
- **WHEN** a `platform-admin` opens a user's workspace from `/ops → 操作审计` or `问题反馈` and a request targets a write, terminal, or controlled browser endpoint
- **THEN** `front-proxy.cjs` rejects the request with HTTP `403`, preserves read-only trajectory viewing, and records an `admin_inspect_instance` audit event

### Requirement: Dynamic Ops Configuration for Collaboration and Multi-Token Knowledge Retrieval
The platform SHALL provide `知识底座与协同` under `/ops → 服务与模型` persisted in `platform_config` with immediate runtime effect, letting administrators manage 1..N platform-hosted SGCC KB Bearer tokens with per-token `access_mode` (`all` public or `assigned` user/department ACL, encrypted at rest and masked in API responses), optional built-in demo regulations mode, nighttime L0/L1/L2 index window, LLM tier, concurrency, `rerank_score`, and manual scan using structured tables and `?` help popovers.

#### Scenario: Administrator configures multiple public KB tokens and tests connectivity
- **WHEN** a `platform-admin` saves 1..N public SGCC KB tokens (or enables demo regulations mode), tests connectivity, and triggers an incremental local index scan in `/ops`
- **THEN** tokens persist masked in `platform_config`, auto-discovered public spaces become immediately searchable alongside employee personal tokens, and audit logs record the change

#### Scenario: Administrator configures an assigned scene KB token or approves a preset with personal KB spaces
- **WHEN** a `platform-admin` creates an `assigned` platform KB token scoped to specific users/departments in `/ops`, or approves a workshop digital employee submitted with personal KB spaces
- **THEN** the token is encrypted and stored in the platform hosted token pool without exposing plaintext secrets, authorized employees access the bound spaces immediately with zero personal token configuration, and unauthorized users cannot see or search those spaces

### Requirement: Windows GBK Skill Archive Decoding and Corrupted Filename Fail-Loud Guard
`parse_uploaded_skill_archive()` SHALL automatically decode non-UTF-8 (`flag_bits & 0x800 == 0`) Chinese filenames inside uploaded `.zip` skill packages via `utf-8 -> gb18030 -> cp936` fallback and SHALL fail loudly with an explicit Chinese error when an archive contains pre-corrupted `U+FFFD` replacement characters in filenames.

#### Scenario: Uploading a Windows-zipped Chinese skill package or a corrupted-filename archive
- **WHEN** an employee uploads a `.zip` skill package compressed with Windows GBK filenames or one whose filenames contain `U+FFFD` replacement characters
- **THEN** valid GBK Chinese filenames decode cleanly to UTF-8 matching `SKILL.md` paths, while pre-corrupted `U+FFFD` filenames are rejected immediately with an actionable Chinese error message
