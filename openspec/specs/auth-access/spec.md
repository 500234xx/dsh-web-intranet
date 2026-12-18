# Auth & Access Specification

## Purpose

定义「渝电小信」底座的统一身份认证（ISC 三模）、以用户为中心的人员准入与 Excel 批量授权、Golden Profile 秒级冷启与热实例预拉起池，以及内网自签 HTTPS 与国网安全浏览器兼容契约。

## Requirements

### Requirement: ISC Tri-Mode Authentication and Credential Zero-Retention
The platform SHALL support `oauth2`, `cas_direct`, and `cas_sso` ISC modes without org-tree coupling, anchor `username` to `iscAdCode`, support pure-API `L-100514` SMS MFA (`sendSms` + `validateSmsCode`) under `cas_direct` using ephemeral zero-password breakpoints, and strip all password-bearing fields at entry without storing user passwords in DB, auth state, or logs.

#### Scenario: CAS direct login triggers L-100514 SMS secondary verification
- **WHEN** `DSH_ISC_MODE=cas_direct` receives `preLoginValidate/check` code `L-100514` with `sendSms=true`
- **THEN** the Hub saves an ephemeral password-free MFA breakpoint in memory, renders an inline SMS verification step on `/hub/login` (with `/hub/isc_mfa_send`), validates the user's code via `validateSmsCode(typeMode="unchecked")`, and completes login using the same CAS session without storing any password

#### Scenario: CAS profile payload contains password digest
- **WHEN** the Hub receives an ISC authentication callback or profile payload containing `password` or `pwd` keys (case-insensitive)
- **THEN** the parser recursively removes those keys before persisting profile attributes or forwarding them to the platform service, and anchors the platform username to `iscAdCode`

#### Scenario: Running without ISC organization tree data
- **WHEN** the deployment operates with zero synced organization tree nodes or under `DSH_ISC_MODE=cas_direct`
- **THEN** login, platform access authorization, and mounted business scenarios continue to function solely from user-centric permissions

### Requirement: User-Centric Platform Access, Bidirectional Grants, and Excel Import
The platform SHALL enforce three selectable admission policies (`实名登录自动准入`, `白名单审批准入`, `全员无条件放行`), SHALL enforce Fail-Closed `403` with zero container wakeup for unauthorized accounts at both Hub and Platform layers, and SHALL support bidirectional user/capability grants, `manual_override` protection on edited ISC profiles, Excel dry-run precheck import, and two-step cleanup of non-ISC local test accounts with hard protection for all `platform-admin` accounts and the acting operator.

#### Scenario: Unauthorized user attempts workspace entry
- **WHEN** a user without platform admission attempts to access `/user/<username>/` or platform APIs
- **THEN** both Hub and Platform return HTTP `403` and no DSH instance container is spawned

#### Scenario: Excel batch import leaves grant column empty
- **WHEN** an administrator runs Excel precheck and formal import with an empty capability grant cell for an existing user
- **THEN** the platform preserves that user's existing grants and only clears grants when explicitly marked as clear

#### Scenario: Cleaning up non-ISC local test accounts
- **WHEN** an administrator previews and executes cleanup of non-ISC local accounts
- **THEN** every `platform-admin` account and the current operator account are unconditionally protected from deletion

### Requirement: Equal Capability Visibility Enforcement for Administrators
In user workbenches, `/api/catalog`, `/api/instance/market`, `/apps/*`, and `assigned` custom open-gateway services, `platform-admin` accounts SHALL follow the exact same `public`/`assigned` capability grant rules as ordinary employees and SHALL NOT bypass missing grants (`platform-admin` privileges apply only to `/ops` management and read-only audit inspection).

#### Scenario: Administrator has not been granted an assigned business app or capability
- **WHEN** a `platform-admin` opens their workbench or Toolbox without being explicitly granted an `assigned` business app, digital employee, skill, MCP connector, plugin, or custom service
- **THEN** the ungranted capability is hidden from `/api/catalog` and `/api/instance/market` and direct `/apps/*` or service calls return HTTP `403` until the administrator explicitly grants their account in `/ops`

### Requirement: Golden Profile Fast Cold Start and Hot Instance Pre-warm Pool
The platform SHALL pre-bake required system plugins and default-enabled general plugins into `/opt/dsh-web/golden-profile` for fast cold starts, SHALL default per-instance limits to configurable `DSH_INSTANCE_MEM_LIMIT=4g` and `DSH_IDLE_TIMEOUT=86400`, and SHALL run a `guardian` pre-warm pool that silently warms ready workspaces for admitted users when host free memory meets `DSH_PREWARM_MIN_FREE_MEM_PCT` up to `DSH_PREWARM_MAX_INSTANCES`.

#### Scenario: Admitted user logs in with pre-warmed instance available
- **WHEN** host free memory satisfies `DSH_PREWARM_MIN_FREE_MEM_PCT` and `guardian` has pre-warmed the user's instance
- **THEN** the user lands in a ready workspace without waiting for cold plugin installation

#### Scenario: Cross-filesystem workspace initialization
- **WHEN** user persistent storage resides on a separate mount or NFS volume from `/opt/dsh-web/golden-profile`
- **THEN** startup falls back cleanly from hardlink copy to archive copy without creating nested `golden-profile` directories and self-heals incomplete skeleton plugins

### Requirement: Elastic Container Pause Pool and Sub-Second Wake-Proxy
The platform SHALL run an env-configurable pause pool (`DSH_PAUSE_*`) where `guardian` pauses idle non-`keep_alive` containers via `docker pause`, protects paused CHP routes via `ElasticPauseProxy`, and coalesces incoming HTTP/WebSocket traffic to unpause and proxy in `< 1s` without `504`. Under low free memory or concurrent spawn caps, `guardian` SHALL LRU-evict the oldest-paused non-`keep_alive` container via Hub stop (unpausing first), and `/ops` SHALL distinguish `运行中` vs `已冻结（秒醒）`.

#### Scenario: User returns to a paused container
- **WHEN** an idle non-`keep_alive` container has been paused by `guardian` and the user opens `/user/<username>/` or reconnects via WebSocket
- **THEN** `guardian` wake-proxy coalesces concurrent requests for that user, unpauses the container, restores the CHP route to the container endpoint, updates Hub activity, and proxies the request cleanly without HTTP `504`

#### Scenario: Host memory pressure triggers LRU eviction
- **WHEN** Worker available memory falls below `DSH_PAUSE_MIN_FREE_MEM_PCT` or a new spawn hits `max_concurrent_instances`
- **THEN** `guardian` evicts the oldest-paused non-`keep_alive` container via Hub stop (unpausing first before Docker stop) while preserving `keep_alive` instances and user persistent workspaces

### Requirement: Intranet Self-Signed HTTPS and Enterprise Browser Compatibility
The platform SHALL provide offline self-signed root CA and multi-SAN certificate generation (`deploy/tls/gen-intranet-cert.sh`), root CA download endpoint, forced `lang="zh-CN"` / `notranslate` headers, and `polyfill.js` compatibility (`chrome>=88`) across workbench, Univer, `/ops`, and offline API docs.

#### Scenario: Client uses 32-bit enterprise Chromium 109 over HTTPS
- **WHEN** an employee accesses the portal via HTTPS with Chromium 109
- **THEN** all workbench, Univer, `/ops`, and API documentation surfaces render without modern JS syntax errors, browser English translation popups are suppressed, and microphone/`wss://` APIs are unlocked
