# Chat Workbench Specification

## Purpose

定义员工日常对话工作台的单一清晰功能动线、全量在线可配唯一默认全能「办公助手」（紧凑下拉切换与新会话点选）、极简 4 项零横线中性左侧导航与统一「工具箱 ›」右缘外弹浮层（平铺直达工作台与业务应用、星标钉选及底部「更多…」进完整工具箱）、账户级个人长期记忆可视化治理、原生定时任务及休眠定时唤醒自动回收闭环、实例启动卡片页、正交去重的精简对话底栏、原生 DSH 语音转文字与「会议纪要」工作台、纯通用办公技能及 `dsh-open` 脚本客户端契约。

## Requirements

### Requirement: Single All-In-One General Assistant, Compact Dropdown, and New-Session Picker
The platform SHALL provide 1 default all-in-one general digital employee (`preset-standard`「办公助手」, consolidating all default office skills and standard connectors while retiring `preset-writing`, `preset-slides`, and `preset-data`), plus opt-in `preset-cordis`, authorized business-app specialists, and personal workshop specialists editable online in `/ops`. Blank chats SHALL preserve the left-aligned greeting, integrated `切换助手` header cap, `2 × 2` starter grid, and `+ 新会话` picker.

#### Scenario: Administrator edits General Assistant starter prompts in Ops
- **WHEN** an administrator updates starter prompts or instructions of `preset-standard` in `/ops` and restarts the platform container
- **THEN** the customized values survive restart without seed overwrite and render starter prompts as a `2 × 2` equal-width card grid aligned to the composer below the new-chat input

#### Scenario: User clicks New Session in sidebar
- **WHEN** an employee clicks the left-sidebar `+ 新会话` button
- **THEN** a lightweight popover displays all currently enabled digital employees (avatar character + name only, built-ins before business apps) and starts a blank conversation with the selected employee

#### Scenario: Opening a historical session with a retired preset ID
- **WHEN** a user opens an older conversation referencing a retired built-in preset ID (including `preset-office-ops`, `writing`, `slides`, or `data`)
- **THEN** the workbench folds the session cleanly into `preset-standard`（「办公助手」）

### Requirement: Minimalist Four-Row Left Sidebar, Unified Toolbox Flyout, and Star Pinning
The left sidebar SHALL render a clean brand header without extra pills and 4 calm neutral base rows (`新会话`, `资料库`, `定时任务`, `工具箱 ›`) with zero horizontal dividers and properly nested session indentation. Clicking `工具箱 ›` SHALL open a compact flat flyout flush to the sidebar right edge listing all available workbenches and authorized non-revoked apps for 1-click launch or star-pinning under `已钉选`, with a footer `更多…` entry opening the full Toolbox page.

#### Scenario: Launching apps, star-pinning, or opening full Toolbox from the unified Toolbox flyout
- **WHEN** an employee clicks `工具箱 ›` in the expanded or collapsed left sidebar
- **THEN** a flat single-line flyout opens outside the sidebar right edge (zero sidebar overlap) listing `演示文稿`, `会议纪要`, and authorized non-revoked business apps without redundant group headers, clicking any app opens it directly, toggling its star icon pins or unpins it beneath `工具箱 ›` under `已钉选` across reloads, and clicking `更多…` opens the full 5-category Toolbox page

### Requirement: Compact Sidebar Session Folding with Expand-All Toggle
The left-sidebar session list SHALL show at most 3 sessions by default per employee group in `按员工` mode and at most 3 sessions overall in `按时间` mode (always keeping the currently active session visible if beyond the first 3), and SHALL render a subtle `···` overflow button beneath the 3rd row that expands all remaining sessions in place and toggles back via a `收起` control.

#### Scenario: User has more than three sessions in a sidebar group
- **WHEN** a digital employee group (or the `按时间` list) contains more than 3 non-blank sessions
- **THEN** only the top 3 sessions (plus the currently active session if lower) are visible initially with a `···` button underneath; clicking `···` reveals all sessions and offers `收起` to collapse back to 3

### Requirement: Deduplicated Command Palette Navigation
The `Ctrl/Cmd + K` global command palette SHALL normalize slot short names and package names by stem to prevent duplicates and SHALL separate standalone business apps from conversational assistants.

#### Scenario: Mounted business app appears alongside conversational assistants
- **WHEN** an employee opens `Ctrl/Cmd + K` while authorized for standalone business apps
- **THEN** each app appears once in its own section with no duplicate slot/package entries

### Requirement: Chat Composer Tier Selector and Context Strip
The chat composer bar SHALL synchronize visible logical tiers (`enabled && visible_in_chat`), collapsing selector chrome when only 1 tier is visible and linking `ptc_enabled` variants when multiple tiers exist. On blank sessions, the integrated composer header cap SHALL show the active employee and plain-Chinese tool summary without floating external chips, while the dock strip SHALL render only when ad-hoc citations, skills, or connectors are attached.

#### Scenario: Single visible logical tier
- **WHEN** only one logical model tier is marked `enabled && visible_in_chat`
- **THEN** the composer collapses redundant dropdown chrome while routing chat through that tier

#### Scenario: Selecting a digital employee displays its mounted tools
- **WHEN** a user selects a digital employee from the integrated `切换助手` dropdown or the `+ 新会话` picker
- **THEN** the integrated composer top header cap updates to show that employee's avatar, title, and active plain-Chinese tools without floating duplicate tool tags outside the composer card

### Requirement: Account-Level Personal Memory Management and Compact Work Steps Default
The workbench SHALL expose a `个人记忆` tab in Settings backed by `dsh-prime-memory` (`$DSH_HOME/memory/memory.db` with idempotent legacy migration and multi-node symlink, blocking writes in inspect mode). Distillation SHALL run out-of-band on `dsh-memory` with secret redaction and stripped upstream client UI, while seeding `ui-chat.transcriptView` to `compact`.

#### Scenario: Employee edits or deletes a personal memory in Settings
- **WHEN** an employee opens `设置 → 个人记忆`, adds or edits a memory entry, and switches to `记忆时间线`
- **THEN** changes persist directly in `$DSH_HOME/memory/memory.db` (and JSONL truth source, with any legacy `.dsh-meow/memory.db` entries migrated automatically once) shared across all digital employees without foreground reflection interruptions in the chat transcript, while read-only admin inspection returns HTTP `403` on mutating requests

#### Scenario: Background memory distillation runs out-of-band on the dedicated memory tier
- **WHEN** an employee completes conversation turns while `dsh-prime-memory` is enabled
- **THEN** L0 capture and L1/L2/L3 distillation execute asynchronously in the background via the `dsh-memory` logical tier (falling back to `dsh-fast` when unbound) with 8-category secret redaction and pure-offline SQLite FTS5 + jieba retrieval, never injecting foreground reflection turns into the user's active conversation window

### Requirement: Minimalist Active Conversation Chrome and Post-Turn Follow-Up Chips
Active conversations SHALL render a single-row 48px header with a bold session title on the left (without duplicate employee badges) and a compact right-aligned `对话 / 轨迹` switcher, soft neutral user bubbles, avatar+name-only turn speakers, borderless turn-duration rows, and 3 asynchronous contextual follow-up chips (`↗`) below the latest completed turn's action bar while keeping bottom `tok/s` and context indicators intact.

#### Scenario: Latest completed assistant turn renders contextual follow-up chips
- **WHEN** an assistant turn completes normally in an active conversation
- **THEN** the workbench keeps the turn's action icons visible, asynchronously fetches up to 3 contextual follow-up chips via `POST /api/chat/followups`, renders them with `↗` beneath the latest turn's action bar, and submits the chosen prompt immediately upon click

### Requirement: Native Scheduled Tasks with Sleep/Wake/Auto-Shutdown and Live Spawn Page
The platform SHALL enable `ui-schedule` and keep `tool-schedule` in presets while stripping coding-only orchestration tools (`tool-goal`, `command-goal`, `tool-workflow`, `workflow-ptc`, `tool-subagent-fork`) from office presets (preserved in `preset-cordis`). `guardian` SHALL wake sleeping instances before due runs, protect active runs, and stop idle schedule-woken instances. The spawn page SHALL render 3 QingHeng cards with live user identity, enabled capabilities, and 5-step progress.

#### Scenario: Scheduled task fires while a user instance is sleeping
- **WHEN** an employee has an active scheduled task whose `next_run_at` falls within the wake lead window while their container is stopped
- **THEN** `guardian` spawns the container automatically, protects it until the scheduled run finishes, and stops the schedule-woken container after the post-run grace period if no human session connected

### Requirement: Responsive Office Scenario Capsules, Single-Layer Skills & Connectors Popover, and Container UI Hygiene
The composer bar SHALL unify all context attachment actions (`上传文件`, `上传文件夹`, `从资料库引用`) into a compact upward `+` popover menu (plus direct drag-and-drop), render orthogonal mode toggle pills (`网页操作`, `内网邮箱`) alongside a single-layer upward `技能与连接器` popover without duplicating office workbenches (`会议纪要`), file upload (`+`), library `文档批处理`, or SSO buttons, collapsing overflow pills on narrow viewports and hiding desktop `Finder/文件夹` residues and third-party plugin settings tabs.

#### Scenario: Clicking Intranet Mail before SSO login
- **WHEN** a user clicks `内网邮箱` in the composer bar while `dsh-sgcc-sso-auth` is mounted and unauthenticated
- **THEN** the workbench opens the secure intranet SSO login modal (whose plugin natively registers the bundled `sgcc-intranet-mail` skill via `ctx.skills.registerProvider`), lighting the green status indicator once authenticated (with account switch/logout also reachable in `设置 → 账户信息`)

#### Scenario: Selecting per-session skills or connectors from the composer bar
- **WHEN** a user clicks `技能与连接器` on the composer bar
- **THEN** a single-layer upward checklist opens directly to toggle session-scoped office skills and connectors without nested multi-level `更多` menus

### Requirement: Controlled Browser Auto-Pause on Login/Verification, Mini-Browser Toolbar, and Manual Live Takeover with Drag
`dsh-web-market` SHALL mount `browser` MCP on demand only when `网页操作` is toggled on for the active session or declared `playwright: true` by the active preset. On login or challenge gates, `browser-gate.mjs` SHALL pause interactively, launch Chromium without forced HTTPS upgrades or local-network blocks, alias Playwright `0.0.86` `ref -> target`, and expose a mini-browser toolbar while blocking `/ops` and `/hub/admin`.

#### Scenario: User manually completes a login, slider verification, or page interaction in the right panel
- **WHEN** a target intranet HTTP portal triggers a login gate, SMS MFA challenge, or the user enters a URL directly into the sidebar address bar
- **THEN** Chromium loads the HTTP intranet page cleanly without forced HTTPS upgrades, the right panel switches to live interactive canvas mode supporting navigation, tabs, clicks, pointer drag, keyboard/IME input, and automatic handback on resume or new chat submission while blocking `/ops` and `/hub/admin` self-access

### Requirement: Native DSH Voice Dictation Reuse
The composer microphone button SHALL exclusively reuse upstream `@deepseek-ai/dsh-experimental-{speech-to-text,api-speech-to-text,client-ui-voice-input}` wired through `dsh-web-speech.mjs` to loopback `127.0.0.1:18935/api/open/v1/speech/v1/audio/transcriptions` and insert transcribed text via Lexical `inputActions.insertText()`.

#### Scenario: Short dictation into chat input
- **WHEN** a user clicks the native microphone button next to the send arrow and completes dictation
- **THEN** the upstream `<Waveform />` control transcribes via `speech_asr` and inserts text at the active Lexical selection without custom DOM microphone widgets

### Requirement: Standalone Meeting Minutes Workbench
The platform SHALL provide a standalone `会议纪要` workbench launched from the unified `工具箱 ›` flyout (optionally star-pinned under `已钉选`, without a duplicate composer `记录会议` drawer), persisted in `/home/dsh/工作空间/会议纪要/` with 7-day `.trash/`, 30s-chunked recording/upload, `speech_diarize` with `/api/idp/directory` speaker mapping, click-segment audio seek, and universal `.docx` minutes plus `.xlsx` action-item exports.

#### Scenario: Recording, mapping speakers, seeking audio, and exporting minutes and action ledger
- **WHEN** a user records or uploads meeting audio in `会议纪要`, maps speakers to colleagues, clicks a dialogue segment, and clicks export `.docx` or export `.xlsx`
- **THEN** audio seeks to the segment timestamp, speaker names update across segments, standard `.docx` minutes or `.xlsx` action items save independently to `/home/dsh/工作空间/会议纪要/`, and deleting a meeting moves it to 7-day `.trash/`

### Requirement: Pure General Office Skills, dsh-open CLI, and Onboarding UX
The base platform SHALL ship 6 default-enabled general office skills (with `skill-pdf-toolkit` unifying PDF `toc`/`read-pages` pagination plus table extraction/split/merge, retiring `mcp-pdf` and `mcp-fetch` in favor of native `web_fetch`) plus 1 opt-in extension spec skill, unify `sgcc-intranet-mail` inside `dsh-sgcc-sso-auth@2.2.0`, register `browser` in `BUILTIN_GENERAL_MCPS`, isolate scratch files to `/tmp/dsh-scratch/`, expose `dsh-open --json`, and provide a tour, banner, and feedback.

#### Scenario: Skill invokes platform capability via dsh-open
- **WHEN** an agent skill executes `dsh-open image --input <file> --json` or `dsh-open decide --json`
- **THEN** `dsh-open` calls loopback `http://127.0.0.1:18935/api/open/v1/*` and emits structured JSON or a Fail-Loud non-zero error

### Requirement: On-Demand Interactive Cards, PTC Compatibility Bridge, and Weave Multi-Layer Context Engineering
The workbench SHALL keep PTC enabled in fast mode with `ptc-syntax-guard.mjs`, run `dsh-compaction-weave@0.8.24` (`mode: replace`) across all four tiers with `dsh-web-token-meter.mjs`, load `dsh-genui@0.3.6` on demand, seal `dsh-prime-memory` to 3 core tools (`memory_search`/`memory_read_scene`/`memory_write`), keep `dsh-experimental-session-search` opt-in, tune `dsh-language-guard` to `strength: B`, and render one stacked connection bar.

#### Scenario: Network fluctuation or WebSocket disconnect occurs on any workbench view
- **WHEN** the browser experiences a WebSocket disconnect or repeated heartbeat fluctuation
- **THEN** a single full-width status bar renders cleanly stacked above the left-sidebar account row (or a compact status icon button in collapsed rail mode) without truncating user names or floating duplicate banners over top workspace toolbars

#### Scenario: Intranet model slips into named-argument or Python slice syntax inside PTC run_code
- **WHEN** an agent in PTC mode triggers a TypeScript syntax failure such as `Expected ',', got ':'` or `Expected ']', got ':'`
- **THEN** the runtime appends a concise Chinese TypeScript correction hint reminding the model to pass `{ key: value }` object arguments and `.slice(a, b)` so the next turn self-heals

#### Scenario: Agent in PTC mode loads skills and generates a large HTML report
- **WHEN** a user runs an agent in `极速` (PTC) mode to load multiple skills and produce an HTML inspection report
- **THEN** the system guardrail directs all `skill`/`read`/`bash`/`mcp_*` calls inside `run_code` via `await tools.*({...})` and instructs staging large HTML outputs via script or chunked writes rather than oversized JSON arguments, while any long error banner scrolls cleanly inside a bounded container without overlapping the bottom metrics bar

### Requirement: Redacted Diagnostic Trace Export
The platform SHALL hide `导出轨迹` from everyday chat headers and consolidate it into `/ops → 操作审计` session rows (replacing legacy `摘要`) plus read-only trajectory inspection headers (`inspectCtx.active`). The endpoint (`GET /user/<actor>/api/dsh-web-nav/session-trace/export?session_id=<id>&format=md|json`) SHALL enforce `platform-admin` `403` guards in `front-proxy.cjs` and `dsh-web-nav/host.js`, deduplicate v4 turn/tool events, redact secrets, and prepend a performance health summary.

#### Scenario: Platform administrator exports a session trace from Ops audit or read-only inspection while everyday chat stays clean and non-admins are blocked
- **WHEN** a regular employee or a `platform-admin` opens an everyday chat session, the `导出轨迹` button is absent from the chat header; when a `platform-admin` clicks `导出轨迹` on a session row in `/ops → 操作审计` (or from the header inside read-only trajectory inspection) and chooses Markdown or JSON, whereas a regular employee calls `/api/dsh-web-nav/session-trace/export` directly
- **THEN** the `platform-admin` downloads a redacted trace with performance health metrics, slowest steps, errors, tool calls, and compaction breakdown (zero cookies, passwords, API keys, or raw base64 images; transparently waking paused containers or offering confirmation to start stopped ones), while regular employees receive HTTP `403` on direct API access

### Requirement: Collapsible Single-Line Dynamic Thinking Header and Quiet Chinese Process Flow
The chat workbench SHALL collapse reasoning blocks by default into a single-line dynamic header (expanding on click and preserving manual expansion), SHALL hide routine system context-injection rows (`time-context`, system reminders, standalone `已注入上下文`) in `compact` mode while preserving `跨会话召回`, `工具已更新`, and full `轨迹`/`详细` visibility, and SHALL localize English source/error strings and constrain verbose narration via `dsh-language-guard` `extraRules`.

#### Scenario: Assistant streams a long chain-of-thought response
- **WHEN** a thinking model streams multi-paragraph reasoning before its final answer
- **THEN** the reasoning block stays collapsed to a single updating status line by default, expands smoothly on click to inspect full thought text, and remains expanded until clicked again

#### Scenario: Routine system context injection in default compact chat mode
- **WHEN** an employee chats in default `简洁` (`compact`) mode where `time-context` or workspace/skills system reminders are injected
- **THEN** routine system context-injection rows are hidden from the normal chat flow (while `跨会话召回` and `工具已更新` remain visible), English source badges (`time-context`) display localized Chinese labels when expanded in `详细` or `轨迹`, and the model keeps transitional tool-call planning inside collapsed thinking rather than printing verbose narration paragraphs

### Requirement: Cross-Node Attachment Persistence and Missing-Attachment Auto-Offload Self-Healing
Instance startup (`start.sh`) SHALL symlink `attachments` under `DSH_PERSIST_STATE_DIR` alongside `sessions`, `storages`, `custom-presets`, and `skills` for multi-node persistence. `dsh-web-attachment-guard.mjs` SHALL inspect active session surface nodes on `agent/request`, `session/event`, `agent/request-error`, and `compaction/summary-error`, appending official `image/offload` events for missing or unreadable on-disk image objects so conversations never brick with `ATTACHMENT_NOT_FOUND`.

#### Scenario: Conversation resumes on a different worker or after an image object goes missing
- **WHEN** a session contains a prior image reference whose backing file under `DSH_HOME/attachments/v1/objects/` is missing on disk and the user sends a follow-up message
- **THEN** `dsh-web-attachment-guard.mjs` appends an official `image/offload` event for the missing image before `llm.stream()` runs so the follow-up turn succeeds normally instead of failing permanently with `ATTACHMENT_NOT_FOUND`
