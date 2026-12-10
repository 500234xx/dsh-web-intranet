# Catalog, Ops Console & Audit Specification

## Purpose

定义工具箱正交三栏与零推广置顶、14 款纯离线标准插件与六维防撞车门禁、`/ops` 7 大扁平治理台与三 Sheet 成效报表、企业级后台表单交互红线，以及管理员跨实例原生轨迹只读巡检契约。

## Requirements

### Requirement: Orthogonal Three-Tab Toolbox and Zero Promotional Pinning
The toolbox SHALL organize entry points into three audience-scoped tabs (`能力目录`, `我的工坊`, `开发者中心` with three sub-tabs), SHALL eliminate all promotional pinning/featured badges in favor of enabled-first listing, and SHALL allow true tombstone removal of all catalog items except the 3 core base components (`preset-standard`, `dsh-univer-office`, `skill-platform-help`).

#### Scenario: Administrator delists a non-core built-in catalog item
- **WHEN** an administrator delists an optional built-in skill, connector, or plugin in `/ops → 能力目录`
- **THEN** a tombstone is recorded so the item does not resurrect on restart and only returns if explicitly re-imported

### Requirement: Fourteen Orthogonal Offline Plugins and Six-Dimension Collision Gate
The platform SHALL treat `deploy/plugins-manifest.json` as the single source of truth for its 14 pure-offline plugins (8 default-enabled + 6 on-demand), SHALL enforce `P-CHECK-1` through `P-CHECK-6` (unique capability domain, exclusive UI slots/extensions, non-overlapping HTTP routes and subpath strategy, unique tools/commands, zero CDN, and cross-doc sync), and SHALL block bundles smuggling duplicate office engines (`superdoc`, `@onlyoffice/*`, `@fortune-sheet/*`, `luckysheet`).

#### Scenario: Extension bundle contains a conflicting spreadsheet engine or overlapping route
- **WHEN** an administrator runs offline preflight on a `.tgz` package bundling `@fortune-sheet/*` or claiming an occupied plugin HTTP prefix
- **THEN** preflight fails loudly naming the violated `P-CHECK` or duplicate engine rule and blocks publication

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
