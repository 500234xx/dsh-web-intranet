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
The platform SHALL import and export `agentskills.io`-compliant Skills (`SKILL.md` with YAML frontmatter plus optional `scripts/`, `references/`, `assets/` in `.zip` or `.md`), SHALL ban `.tgz` under the Skills tab, and SHALL let skill scripts invoke registered HTTP services passwordlessly via loopback `http://127.0.0.1:18935/api/open/v1/<id>/*`.

#### Scenario: Importing a standard public Skill zip offline
- **WHEN** an administrator uploads a standard `agentskills.io` `.zip` package containing `SKILL.md` and helper scripts
- **THEN** the skill installs without modifying its standard structure and its scripts access registered HTTP services via loopback

### Requirement: Unified MCP Connector Entry and Bidirectional Engine Status
The platform SHALL unify all external agent tools under `能力目录 → 工具连接器 (MCP)` supporting remote `Streamable-HTTP / SSE`, local `stdio`, and OpenAPI/cURL compilation to `/api/open/v1/<id>/mcp` (`open-svc-<id>`) with `tools/list` and `tools/call` testing, and SHALL maintain live bidirectional status links between base engines and dependent catalog items.

#### Scenario: Converting a registered HTTP service to an MCP connector
- **WHEN** an administrator enables `expose_as_plugin` / 「转 MCP」 on an HTTP service with OpenAPI or endpoint definitions
- **THEN** the platform exposes `/api/open/v1/<id>/mcp`, projects `open-svc-<id>` into `工具连接器 (MCP)`, and supports live `tools/list` and `tools/call` testing

### Requirement: Standalone Offline Scalar Portal, Safe Admin Proxy, and Caller Isolation
The platform SHALL serve `/services/platform/api-docs` using 100% offline `@scalar/api-reference` and `@scalar/api-client`, SHALL provide SSRF-checked `POST /api/admin/api-client/proxy` for `/ops` native drawers, SHALL proxy Mode A apps via `DSH_SERVICE_TOKEN` (`300s` default timeout), SHALL enforce `public/assigned` ACL and `X-DSH-Caller` on custom services, and SHALL block browser admin sessions from cross-user gateway reads/writes.

#### Scenario: Browser administrator attempts cross-user Open Gateway access
- **WHEN** a logged-in administrator browser session attempts to access another user's data via `/api/open/v1/*`
- **THEN** the gateway rejects the request with HTTP `403`, restricting cross-user calls exclusively to scoped `ak-*` keys with explicit `subjects`
