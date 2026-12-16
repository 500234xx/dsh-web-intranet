# Open Gateway Specification

## Purpose

定义平台「万物皆服务、一切皆插件」开放网关（`/api/open/v1/*`）、单职责 HTTP 服务与 9 项原子能力槽解耦、国际标准 `Skill`（`agentskills.io`）与 `MCP` 统一入口、离线独立 Scalar 服务中心以及 Mode A 托管应用流式反代契约。

## Requirements

### Requirement: Single-Responsibility HTTP Services and Full-URL Dispatch
The platform SHALL model HTTP services as one real endpoint per independent service with zero unconfigured combo placeholder cards (showing only non-deletable `doc` and explicitly `.env`-configured services on clean deployments), SHALL dispatch requests verbatim to configured full URLs without suffix concatenation, and SHALL offer 9 single-responsibility templates (`ASR / Diarize / TTS / OCR / Image / Embedding / Rerank / Decision`) for on-demand CRUD.

#### Scenario: Fresh deployment opens HTTP Services and Base Engines
- **WHEN** an administrator opens `/ops → 服务与模型 → HTTP 服务与基础引擎` with no external multimodal env URLs configured
- **THEN** only the built-in non-deletable `doc` engine appears, with zero unconfigured `speech / vision / image / embedding / decision` empty combo cards

### Requirement: Nine Atomic Capability Mappings and Model-Node Reuse
The platform SHALL map 9 independent atomic capabilities (`speech_asr`, `speech_diarize`, `speech_tts`, `vision_ocr`, `image_gen`, `image_edit`, `embedding`, `rerank`, `doc_engine`) to independent or shared HTTP pools, logical tiers, or direct model nodes (`target_type="model_node"` with `openai_chat_vision` and `openai_chat_image` adapters), and SHALL block deletion of referenced services with HTTP `409`.

#### Scenario: Binding vision_ocr or image_gen directly to a model pool node
- **WHEN** an administrator maps `vision_ocr` to `PaddleOCR-VL` or `image_gen`/`image_edit` to `qwen-image` using `target_type="model_node"`
- **THEN** `/api/open/v1/vision/ocr` and `/api/open/v1/image/*` invoke the node's exact URL and auth headers via `openai_chat_vision` / `openai_chat_image` without duplicating HTTP service records

#### Scenario: Attempting to delete a referenced HTTP service
- **WHEN** an administrator attempts to delete an HTTP service mapped to an atomic capability slot or catalog dependency
- **THEN** the API rejects deletion with HTTP `409` naming the active references

### Requirement: Standard agentskills.io Skills Packaging
The platform SHALL fully comply with `agentskills.io` across Workshop and `/ops`: preserving full YAML frontmatter (`name` kebab-case matching root dir, `description` <=1024 chars, `license`, `compatibility`, `metadata`, `allowed-tools`), authoring text/binary trees under `scripts/`, `references/`, `assets/`, importing `.md/.zip`/folders and exporting `<name>.zip`, enforcing Fail-Loud limits, and banning `.tgz` skills or hardcoded browser scripts.

#### Scenario: Importing and authoring a standard multi-directory Skill package
- **WHEN** an employee or administrator imports a standard `agentskills.io` `.zip` or folder (or edits `SKILL.md` plus `scripts/`, `references/`, `assets/` inline) and exports `<name>.zip`
- **THEN** all standard YAML frontmatter fields survive round-trip verbatim without truncation, exported root folder name equals frontmatter `name`, excessive files fail loudly instead of truncating, and helper scripts access registered HTTP services via loopback

### Requirement: Unified MCP Connector Entry and Bidirectional Engine Status
The platform SHALL unify MCP connectors under `MCP 连接器` in both `/ops` and employee Workshop supporting MCP `2025-03-26` (`Streamable HTTP`, real legacy `SSE`, and isolated-container `stdio` with control secrets stripped), multi-server `mcpServers` JSON import/export, and a live `Tools / Resources / Prompts` Inspector, cleanly split from `HTTP 接口转 MCP` (`open-svc-*` with `PATCH`, headers, params, and approval promotion).

#### Scenario: Configuring standard MCP or converting an HTTP service to MCP
- **WHEN** an employee or administrator configures a `Streamable HTTP`, `SSE`, or `stdio` MCP connector (or imports multi-server `mcpServers` JSON, or compiles an OpenAPI/cURL HTTP service to `open-svc-<id>`), and runs the Inspector
- **THEN** the Inspector probes real `initialize` (`2025-03-26`), `tools/list`, `resources/list`, and `prompts/list`, executes schema-driven `tools/call` / `resources/read` / `prompts/get` safely without leaking platform tokens, and admin approval promotes personal `http_compile` MCPs cleanly without SSRF errors

### Requirement: Standalone Offline Scalar Portal, Safe Admin Proxy, and Caller Isolation
The platform SHALL serve `/services/platform/api-docs` using 100% offline `@scalar/api-reference` and `@scalar/api-client`, SHALL provide SSRF-checked `POST /api/admin/api-client/proxy` for `/ops` native drawers, SHALL proxy Mode A apps via `DSH_SERVICE_TOKEN` (`300s` default timeout), SHALL enforce `public/assigned` ACL and `X-DSH-Caller` on custom services, and SHALL block browser admin sessions from cross-user gateway reads/writes.

#### Scenario: Browser administrator attempts cross-user Open Gateway access
- **WHEN** a logged-in administrator browser session attempts to access another user's data via `/api/open/v1/*`
- **THEN** the gateway rejects the request with HTTP `403`, restricting cross-user calls exclusively to scoped `ak-*` keys with explicit `subjects`

### Requirement: Platform Multi-User Collaborative Document Open API
The platform SHALL expose `/api/open/v1/collab/docs` (POST upload `.docx`/`.xlsx` with `visibility_scope` `"library" | "app_isolated"` and `acl`), `GET /api/open/v1/collab/docs/{collab_id}` (metadata, `rev`, online real-name collaborators, `locked`, caller role), `PUT .../acl` (dynamic ACL and read-only lock), `GET .../export` (live `.docx`/`.xlsx` bytes with `X-Collab-Rev` and `X-Collab-Sha256`), `GET/POST .../snapshots`, `POST .../rollback`, and `POST .../save-to-library`.

#### Scenario: Business app creates an isolated monthly report room and locks it on close
- **WHEN** an authorized Mode A service calls `POST /api/open/v1/collab/docs` with `visibility_scope="app_isolated"` and later calls `PUT .../acl` with `locked=true`
- **THEN** the room never appears in any user's library shared listing, all connected clients switch to read-only immediately on lock, and write mutations return HTTP `403`

#### Scenario: Exporting and rolling back a collaborative document
- **WHEN** an authorized caller invokes `POST .../snapshots`, edits the room, calls `GET .../export`, and then invokes `POST .../rollback`
- **THEN** `GET .../export` streams valid `.docx`/`.xlsx` bytes with matching `X-Collab-Rev` and `X-Collab-Sha256` headers, and rollback restores the snapshot state while advancing `rev`

### Requirement: Authenticated Same-Origin Collaborative Viewer Proxy and WSS Channel
The platform SHALL serve `/services/platform/collab/view/{collab_id}` and its companion WebSocket channel exclusively after verifying the logged-in browser user is present in the room ACL (returning HTTP `403` otherwise), and SHALL inject trusted server-side real-name identity, role, and lock headers into the internal `univer-collab` sync engine.

#### Scenario: Unauthorized user attempts to open or connect to a collaborative room
- **WHEN** a logged-in user not listed in `collab_acl` requests `/services/platform/collab/view/{collab_id}` or opens its WebSocket endpoint
- **THEN** the platform rejects both HTTP and WebSocket connections with `403` without forwarding traffic to `univer-collab`

### Requirement: Multi-Token SGCC Knowledge Base Bridge (v1.7.3), Open KB Endpoints, and Doc Toolbox APIs
The platform SHALL bridge `sgcc-bdc v1.7.3` via a dual-layer multi-token pool (1..N public tokens + 1..N encrypted personal tokens + optional demo mode) for `spacePage`, `getRagList`, `chunksQuery` (`bool_return_document_info=false`, `rerank_flag=true`), `ragRecall`, non-empty `chunksBatchDelete` guard, and `/api/open/v1/kb/{spaces,search}` (with `X-KB-Token`), plus `doc-service` `/v1/pdf/{watermark,manipulate}` and `/v1/word/clean`.

#### Scenario: Empty chunksBatchDelete guard prevents accidental full knowledge base wipe
- **WHEN** `kb_bridge.delete_chunks` is invoked with empty `document_ids` and empty `ids`
- **THEN** the bridge raises a validation exception prior to issuing any HTTP request to `sgcc-bdc`

#### Scenario: Multi-token KB open gateway and offline fallback
- **WHEN** a caller invokes `/api/open/v1/kb/spaces` or `/api/open/v1/kb/search` (or `library_hybrid_search`) with public/personal tokens, demo mode, or `X-KB-Token`
- **THEN** the gateway groups concurrent `chunksQuery`/`ragRecall` calls by owning token (or serves demo regulations / local PostgreSQL FTS+RRF fallback when unconfigured) without leaking token secrets
