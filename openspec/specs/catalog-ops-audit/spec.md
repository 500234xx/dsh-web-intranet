# Catalog, Ops Console & Audit Specification

## Purpose

定义工具箱正交三栏与零推广置顶、16 款纯离线标准插件（14 默认开启 + 2 按需开启）与六维防撞车门禁、`/ops` 7 大扁平治理台与三 Sheet 成效报表、企业级后台表单交互红线，以及管理员跨实例原生轨迹只读巡检契约。

## Requirements

### Requirement: Orthogonal Three-Tab Toolbox, Enhanced Personal Workshop, and Container-Form Preflight
The toolbox SHALL provide `能力目录`, `我的工坊`, and `开发者中心` with tombstone removal of non-core items; `我的工坊` SHALL support personal MCP creation from URL, `mcpServers` JSON, or `cURL`/OpenAPI HTTP compilation plus live `tools/call` testing, AI one-sentence Skill (`SKILL.md` + script) generation and `.zip` export, and preset `kb_space_ids` binding; and `preflight.py` SHALL enforce Web-container form checks against desktop OS trash/Finder/hidden output paths.

#### Scenario: Administrator delists a non-core built-in catalog item
- **WHEN** an administrator delists an optional built-in skill, connector, or plugin in `/ops → 能力目录`
- **THEN** a tombstone is recorded so the item does not resurrect on restart and only returns if explicitly re-imported

#### Scenario: User compiles an HTTP endpoint into a personal MCP tool and tests tools/call
- **WHEN** a user pastes a `cURL` or OpenAPI spec in `我的工坊` to create a personal MCP connector and invokes `试跑工具`
- **THEN** the platform compiles a hosted MCP endpoint with server-side masked headers and returns live `tools/call` output, while `preflight` flags any `.tgz` invoking desktop OS trash or Finder

### Requirement: Sixteen Orthogonal Offline Plugins and Six-Dimension Collision Gate
The platform SHALL treat `deploy/plugins-manifest.json` as the single source of truth for its 16 pure-offline plugins (14 default-enabled + 2 on-demand mindmap plugins in toolbox: `@jeffreylong/dsh-mindmap`, `dsh-xmind-excel`), SHALL enforce `P-CHECK-1` through `P-CHECK-6`, and SHALL block bundles smuggling duplicate office engines (`superdoc`, `@onlyoffice/*`, `@fortune-sheet/*`, `luckysheet`).

#### Scenario: Extension bundle contains a conflicting spreadsheet engine or overlapping route
- **WHEN** an administrator runs offline preflight on a `.tgz` package bundling `@fortune-sheet/*` or claiming an occupied plugin HTTP prefix
- **THEN** preflight fails loudly naming the violated `P-CHECK` or duplicate engine rule and blocks publication

#### Scenario: New user launches a fresh workspace from Golden Profile
- **WHEN** an authorized user boots their isolated instance for the first time
- **THEN** all 14 default-enabled orthogonal general and workbench-foundation plugins (including `dsh-univer-office`, `dsh-ppt`, `dsh-sgcc-sso-auth`, `gongwen-skill`, `@deepwhale-cn/dsh-doc-merge`, `dsh-kill-ai-slop`, `meow-memory`, and `dsh-message-rewind`) are active immediately offline while the 2 on-demand mindmap plugins (`@jeffreylong/dsh-mindmap`, `dsh-xmind-excel`) remain opt-in in the toolbox and retired plugins (including `dsh-prompt-bar`) are pruned automatically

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
The platform SHALL preserve audit event filtering, multi-term search, red-box keyframe playback, and CSV export, and SHALL let `platform-admin` open another user's native DSH trajectory without redundant OAuth prompts while `front-proxy.cjs` enforces server-side `403` blocks on all write/delete, terminal, managed browser, and SSO endpoints and records `admin_inspect_instance` audit logs.

#### Scenario: Administrator inspects a user's trajectory and attempts a mutating action
- **WHEN** a `platform-admin` opens a user's workspace from `/ops → 操作审计` or `问题反馈` and a request targets a write, terminal, or controlled browser endpoint
- **THEN** `front-proxy.cjs` rejects the request with HTTP `403`, preserves read-only trajectory viewing, and records an `admin_inspect_instance` audit event

### Requirement: Dynamic Ops Configuration for Collaboration and Multi-Token Knowledge Retrieval
The platform SHALL provide `协同与知识检索` under `/ops → 服务与模型` persisted in `platform_config` with immediate runtime effect, letting administrators manage 1..N structured public SGCC KB Bearer tokens (remark name, masked token, enabled toggle, connectivity test), optional built-in demo regulations mode, nighttime L0/L1/L2 index window, LLM tier, concurrency, `rerank_score`, and manual scan using structured tables and `?` help popovers without redundant per-user public space ACL tables.

#### Scenario: Administrator configures multiple public KB tokens and tests connectivity
- **WHEN** a `platform-admin` saves 1..N public SGCC KB tokens (or enables demo regulations mode), tests connectivity, and triggers an incremental local index scan in `/ops`
- **THEN** tokens persist masked in `platform_config`, auto-discovered public spaces become immediately searchable alongside employee personal tokens, and audit logs record the change
