# Library & Office Delta Specification

## MODIFIED Requirements

### Requirement: License-Free Open-Source Real-Time Multi-User Univer Canvas (Plan B1)
The platform SHALL drive `.docx` and `.xlsx` collaboration using pure Apache-2.0/MIT Univer Core canvases (`@univerjs/preset-docs-core`, `@univerjs/preset-sheets-core`, `@univerjs/preset-sheets-filter`, zero `@univerjs-pro/*`, Chrome 88 offline split bundles) over `univer-collab` (Docs `JSONX.transform` OT, Sheets Yjs CRDT, v1 auto-migration), lossless OOXML roundtrip, colored cursors, and a single non-duplicated status bar in `<DocumentSurface />`.

#### Scenario: Five concurrent users edit the same collaborative document
- **WHEN** 5 distinct authenticated users open the same `collabId` simultaneously and perform concurrent edits
- **THEN** all 5 edits synchronize in real time with visible online presence and colored cursors, and exporting `.docx` preserves every editor's changes without a 3-user cap

#### Scenario: Two concurrent users edit a merged-table Word report and an Excel workbook in real time
- **WHEN** two authenticated users open the same `.docx` (containing multi-row merged-header tables) or `.xlsx` via `<DocumentSurface collabId />` and edit concurrently
- **THEN** both browsers render full Chinese Univer Docs/Sheets toolbars and canvases with a single top status bar (hiding duplicate iframe `.collab-header`), synchronize edits with colored presence cursors and zero console/network errors, and export lossless `.docx`/`.xlsx` preserving tables, merges, formulas, and styles

#### Scenario: Opening an existing legacy v1 room after upgrade
- **WHEN** a user opens an existing collaborative room persisted in legacy v1 `blocks`/`sheets` JSON format
- **THEN** `univer-collab` and `collab_codec.py` transparently migrate the room into native Univer `IDocumentData`/`IWorkbookData` without data loss or breaking `/api/open/v1/collab/*` contracts

### Requirement: Upgraded Library MCP Tools and Multi-Token Knowledge Space Retrieval
The platform SHALL expose `library_browse_index`, `library_hybrid_search`, and `library_read_section` alongside `library_search_chunks` and `library_read_document` across personal, shared, platform-hosted public/assigned tokens (zero personal token setup required for authorized users), and employee personal tokens, grouping concurrent queries by owning token and honoring preset `kb_space_ids`.

#### Scenario: Agent queries hybrid search across personal files and multi-token knowledge spaces
- **WHEN** an agent invokes `library_hybrid_search` during general chat or with explicit/preset-bound `public_space_ids`
- **THEN** it retrieves local personal/shared hits plus token-routed `chunksQuery`/`ragRecall` hits across active public and personal tokens with document and page citations

#### Scenario: Authorized colleague uses a digital employee bound to a platform-hosted assigned KB token
- **WHEN** an administrator approves a digital employee carrying a creator's personal KB space token (or configures an `assigned` platform KB token in `/ops`) and an authorized colleague without any personal token queries that employee
- **THEN** the platform resolves the server-side encrypted hosted token under ACL automatically, retrieves cited hits from that knowledge space without exposing plaintext tokens, and denies unauthorized users

## ADDED Requirements

### Requirement: Sandboxed HTML Preview in Unified Document Surface
`<DocumentSurface />` SHALL render `.html` and `.htm` files using a sandboxed `<iframe sandbox="allow-scripts" srcDoc={...} />` (strictly omitting `allow-same-origin` and `allow-top-navigation`) with a `网页预览 | 查看源码` toggle, while library file downloads SHALL continue sending `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`.

#### Scenario: Previewing an HTML inspection report inside Library or chat sidebar
- **WHEN** an employee opens a `.html` or `.htm` file in personal library or the chat right sidebar
- **THEN** `<DocumentSurface />` renders the interactive HTML page inside an isolated `sandbox="allow-scripts"` iframe by default, allows toggling to raw source view, and prevents script access to host cookies or DOM
