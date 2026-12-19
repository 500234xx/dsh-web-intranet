# Model Routing Specification

## Purpose

定义大模型服务极简 5 要素接入、精确全量接口路径直连均衡、动态逻辑模型档位与 System-One（Jev）前置快判路由、原生单层调试抽屉、在线 A/B 对比沙箱及外部 `ak-*` 调用密钥治理契约。

## Requirements

### Requirement: Five-Element LLM Service Onboarding and Exact-Path Delivery
The platform SHALL allow onboarding LLM services in `/ops → 服务与模型 → 大模型服务` with 5 core elements (name, upstream `model` ID, `OpenAI Chat Completions` or `Anthropic Messages` protocol, default auth `none / bearer / custom header`, and 1..N full endpoint URLs with weights and per-instance keys/headers/query/`default_body`), and SHALL dispatch requests verbatim to full URLs without path concatenation.

#### Scenario: Upstream model exposes a non-standard full endpoint path
- **WHEN** an administrator registers `http://upstream:18064/llm/qwen38/flash` with custom header `TSAK-Authorization`
- **THEN** health probing and chat traffic send directly to that exact URL with zero `/v1/chat/completions` suffix mutation

### Requirement: Direct Health Probing and Seed Tombstone Persistence
The platform SHALL probe LLM endpoint health via direct `max_tokens=1` requests without requiring `/models`, and SHALL persist online overrides and `_deleted` tombstones for `LLM_MODELS` initial seeds while enforcing at least 1 active model node.

#### Scenario: Administrator deletes an initial seeded model node
- **WHEN** an administrator deletes a model seeded from `LLM_MODELS` while another active model node exists
- **THEN** a `_deleted` tombstone persists in storage so the deleted seed does not resurrect on restart

### Requirement: Dynamic Logical Model Tiers and Loopback Isolation
The platform SHALL manage configurable logical tiers (seeding `dsh-fast`, `dsh-default`, and background-only `dsh-memory` with `visible_in_chat=false` and multi-hop fallback to `dsh-fast`) supporting weighted/prefix-sticky routing, multi-hop fallback, `thinking_budget`, `extra_body`, and `visible_in_chat`, hot-syncing edits via `127.0.0.1:18935/api/open/v1/llm/v1`.

#### Scenario: Editing a logical tier weight or protocol-level thinking parameter
- **WHEN** an administrator updates tier weights, `reasoning_effort`, `thinking_budget`, `ptc_enabled`, or a model node's `thinking_protocol` in `/ops`
- **THEN** LiteLLM, the Open Gateway, and per-node capability caches reload immediately without restarting containers, chat pills reflect visible tiers, and `/ops` probes report whether thinking chains were genuinely suppressed alongside `sent_thinking_params`

### Requirement: Protocol-Level Thinking Control and Active Protocol Profile Auto-Discovery
Model nodes SHALL support configurable `thinking_protocol` (`auto`, `openai_effort`, `qwen_chat_template`, `qwen_enable_thinking`, `ark_thinking`, `none`) and optional probed `protocol_profile` without prompt-injection hacks. `/api/admin/model-pool/probe-protocol` SHALL empirically discover per-node thinking-off switches, valid `reasoning_effort` enums, response reasoning field, stream usage support, and `system_fingerprint`.

#### Scenario: Probing heterogeneous intranet GLM and Qwen endpoints automatically
- **WHEN** an administrator clicks「自动探测协议」on a `/llm/glm` node (silently ignoring `chat_template_kwargs` and disabling thinking only on `reasoning_effort="low"`) and a `/llm/qwen38/flash` node (disabling on `chat_template_kwargs` and rejecting `high` in favor of `xhigh`)
- **THEN** the platform persists distinct per-node `protocol_profile` maps so `极速` and `思考` compile to each node's empirically verified parameters without hardcoding model names

### Requirement: Bidirectional Gateway Request Sanitization, Empty-Content Thinking Self-Healing, and Response Normalization
The Open Gateway SHALL enforce outbound type/parameter guards, map `reasoning` to `reasoning_content`, translate `400/422 text/plain` and `500`-wrapped `401` errors to OpenAI JSON, retry thinking-exhausted empty HTTP 200 responses once with larger `max_tokens` and lower effort (`180s` default timeout), and probe `vision_ocr` nodes with a 1×1 PNG payload.

#### Scenario: Upstream emits delta.reasoning, mixed SSE frames, 500-wrapped 401, or thinking-exhausted empty content
- **WHEN** an upstream endpoint streams mixed `delta.content` + `delta.reasoning` frames, returns HTTP `500` with `{"success":false,"message":"401:..."}`, or returns non-streaming HTTP `200` with `content: null` and `finish_reason: "length"` after reasoning exhaustion
- **THEN** the Open Gateway populates `delta.reasoning_content` cleanly in-stream, translates wrapped auth failures to non-retryable HTTP `401` JSON, and transparently retries thinking-exhausted empty responses once with larger `max_tokens` and reduced thinking effort so callers receive valid assistant content

### Requirement: Session-Prefix Sticky Load Balancing and Cache Usage Telemetry
When a logical tier or model node binds multiple upstream endpoints, the Open Gateway SHALL hash the caller and session prefix onto healthy weighted instances by default (failing over across healthy peers on transient errors) to preserve GPU Prefix KV Cache, and SHALL default `stream_options.include_usage=true` on OpenAI streams so `cached_tokens` hit rates report back to workspaces.

#### Scenario: Multi-step conversation hits multi-instance intranet model pool
- **WHEN** a multi-step agent session sends consecutive requests to a tier backed by 2 or more healthy upstream endpoints
- **THEN** requests from the same session stick to the same healthy upstream instance for Prefix KV Cache reuse and fail over automatically if that instance errors or throttles

### Requirement: Pure-Percentage Context Compaction, Runtime Budget Controls, and Window Propagation
The platform SHALL derive tier `contextWindow`, proportional `maxTokens` (`0.125`), and `spill-policy` `maxInlineTokens` (`2%` clamped `1500..6000`), expose `compact_threshold_pct` (`82%`), `compact_retain_pct` (`8%`), `compact_summary_tier`, and `ptc_timeout_sec` (`300s`) in `/ops`, propagate four-tier settings (`headroomTokens: 0`, `manualRetainTokens: 0`, `idleCompactionMinutes: 30`) to `dsh-compaction-weave`, and clamp oversize `max_tokens`.

#### Scenario: Running an agent loop across small or 128K intranet models
- **WHEN** a logical tier routes to any `8K–1M` model node (such as a `32768`-token `32K` or `131072`-token `128K` intranet model)
- **THEN** the workspace receives the derived `contextWindow`, proportional `maxTokens` (`4096` for `32K`, `16384` for `128K`), and proportional `spill-policy` inline cap (`2560` for `128000` / `2621` for `131072`), `dsh-compaction-weave` (and headless `compaction-basic`) scales trigger, retention, and summary output purely by window percentage (`headroomTokens: 0`), and the Open Gateway clamps oversize caller `max_tokens` down to the derived limit unless explicitly overridden by `extra_body` or `default_body`

### Requirement: Native System-One Jev Pre-Routing
The platform SHALL support optional millisecond pre-routing escalation by invoking the native Jev `System-One` `/v1/systemone` engine under configurable gateway timeouts and circuit breakers.

#### Scenario: System-One pre-routing escalates a complex prompt
- **WHEN** pre-routing is enabled and a request enters a fast tier
- **THEN** the gateway evaluates the prompt via the configured Jev `decision` engine and escalates to the target tier or falls back Fail-Loudly on timeout

### Requirement: Native Debugging Drawers, A/B Sandbox, and External Automation Keys
The platform SHALL provide native single-layer debugging drawers in `/ops` for LLM chat/reasoning and Jev `{state, questions} -> JSON` evaluation, a single/dual-tier A/B comparison sandbox, and `ak-*` external keys governed by RPM/daily quotas and structured per-user subject delegation tables.

#### Scenario: External caller invokes Open Gateway with ak-* key
- **WHEN** an external system calls `/api/open/v1/*` with a valid `ak-*` key for a user in its structured subjects table
- **THEN** the gateway enforces RPM/daily limits, verifies subject authorization, injects `X-DSH-Caller`, and records `usage_daily` telemetry
