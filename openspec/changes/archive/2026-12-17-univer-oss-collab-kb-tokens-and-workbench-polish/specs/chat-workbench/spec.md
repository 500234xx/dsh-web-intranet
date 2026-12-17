# Chat Workbench Delta Specification

## MODIFIED Requirements

### Requirement: Standard Interactive Card Default, PTC Syntax Self-Healing, and Unified Connection Status
The workbench SHALL default `dsh-genui` to `standard` mode with proactive chart/Mermaid visualization prompts, SHALL enforce PTC `run_code` guardrails prohibiting direct non-`run_code` tool calls and oversized single-call HTML/report JSON payloads alongside TypeScript self-healing hints, SHALL constrain long run-error banners from overflowing bottom status bars, and SHALL render a single stacked connection status bar above the left-sidebar account row.

#### Scenario: Network fluctuation or WebSocket disconnect occurs on any workbench view
- **WHEN** the browser experiences a WebSocket disconnect or repeated heartbeat fluctuation
- **THEN** a single full-width status bar renders cleanly stacked above the left-sidebar account row (or a compact status icon button in collapsed rail mode) without truncating user names or floating duplicate banners over top workspace toolbars

#### Scenario: Intranet model slips into named-argument or Python slice syntax inside PTC run_code
- **WHEN** an agent in PTC mode triggers a TypeScript syntax failure such as `Expected ',', got ':'` or `Expected ']', got ':'`
- **THEN** the runtime appends a concise Chinese TypeScript correction hint reminding the model to pass `{ key: value }` object arguments and `.slice(a, b)` so the next turn self-heals

#### Scenario: Agent in PTC mode loads skills and generates a large HTML report
- **WHEN** a user runs an agent in `极速` (PTC) mode to load multiple skills and produce an HTML inspection report
- **THEN** the system guardrail directs all `skill`/`read`/`bash`/`mcp_*` calls inside `run_code` via `await tools.*({...})` and instructs staging large HTML outputs via script or chunked writes rather than oversized JSON arguments, while any long error banner scrolls cleanly inside a bounded container without overlapping the bottom metrics bar

## ADDED Requirements

### Requirement: Collapsible Single-Line Dynamic Thinking Header
The chat workbench SHALL collapse assistant reasoning/thinking blocks by default into a compact single-line dynamic header summarizing the active thinking step (e.g., `正在思考：… ▾` / `已思考 ▾`), expanding full reasoning text on user click and preserving manually expanded blocks across streaming updates.

#### Scenario: Assistant streams a long chain-of-thought response
- **WHEN** a thinking model streams multi-paragraph reasoning before its final answer
- **THEN** the reasoning block stays collapsed to a single updating status line by default, expands smoothly on click to inspect full thought text, and remains expanded until clicked again
