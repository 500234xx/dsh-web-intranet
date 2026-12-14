# Library & Office Specification

## Purpose

定义个人多级层级资料库、7 天防误删回收站与配额硬限制、49 款全场景真字库、`.ofd`/旧版 Office 原生高清版式与全文检索，以及全平台统一 `Univer` 在线直编能力契约。

## Requirements

### Requirement: Personal Hierarchical Library and Dismissed Folder Persistence
The platform SHALL provide each user a strictly personal hierarchical library (zero shared team/department spaces), SHALL expose consistent create/rename/move/trash/restore/purge actions across the tree, toolbar, and file rows, and SHALL persist deleted default folders in `dismissed-folders.json` so they never resurrect on tree refresh.

#### Scenario: User deletes a default library folder
- **WHEN** a user deletes a seeded default folder from the sidebar tree or toolbar
- **THEN** the folder moves into `.trash/`, is recorded in `dismissed-folders.json`, and never reappears automatically on subsequent refreshes

### Requirement: Lazy Employee Folder Creation and Retired Empty-Folder Pruning
The platform SHALL create employee and system library directories lazily on first actual file save, upload, tidy, or user creation instead of pre-creating empty directories on startup, and SHALL automatically prune strictly 0-file empty retired/inactive system directories while strictly preserving any non-empty directory and any user-created empty folder.

#### Scenario: Startup and sync keep library free of empty retired system folders
- **WHEN** an instance starts, syncs enabled presets, or runs workspace tidy with retired 0-file employee directories alongside user-created empty folders and non-empty legacy directories
- **THEN** no new empty employee directories are pre-created, strictly 0-file empty retired/inactive system directories (and empty `待整理/`) are pruned automatically, while every directory containing visible files and every user-created empty folder remain untouched

### Requirement: Hide Unpreviewable Binary SQLite Database Files in Library
The platform SHALL exclude unpreviewable binary SQLite database files (`.db`, `.sqlite`, `.sqlite3`, and `-wal`/`-shm`/`-journal` companions) from library trees, workspace tidy moves, quick-command recent files, and platform full-text index sync without deleting underlying disk files, and SHALL omit non-user-created `待整理/` from the displayed tree if it contains only hidden database files.

#### Scenario: Workspace contains legacy or local SQLite database files
- **WHEN** a user opens the personal library, triggers workspace tidy, or syncs personal files while `.db` or `.sqlite3` files exist in the workspace or `待整理/`
- **THEN** binary database files and DB-only `待整理/` folders are hidden from library listings, search, and index sync while the underlying files remain intact on disk

### Requirement: Seven-Day Trash Isolation and Hard Storage Quotas
The platform SHALL move deleted files and folders into hidden `.trash/` (excluded from agent directory trees and search indexes, with 7-day retention and one-click restore or purge) and SHALL enforce configurable per-user storage quotas returning HTTP `413` before writing uploads or recording chunks when exceeded.

#### Scenario: Upload or recording chunk exceeds storage quota
- **WHEN** a user uploads a file or appends a meeting recording chunk that would exceed their remaining personal quota
- **THEN** the backend blocks disk writes and responds with HTTP `413`

### Requirement: Forty-Nine Enterprise True Fonts and Native OFD/Legacy Office Extraction
The platform SHALL read-only mount 49 enterprise Chinese, official document, CJK ExtB/ExtG, and math true fonts at `/opt/dsh-fonts` with cached `fonts.css` and `ETag/304` streaming, and SHALL run `doc-service` (LibreOffice + OpenJDK 17 `OFDRW` + PyMuPDF) to render `.ofd`, `.pdf`, `.pptx`, and legacy Office into high-DPI per-page PNG layouts and feed structured text into `LibraryStore` full-text search.

#### Scenario: Indexing and searching an OFD or legacy Office document
- **WHEN** a user saves a `.ofd` or `.doc/.xls/.ppt` file into their personal library
- **THEN** `LibraryStore` calls `doc-service` `POST /v1/extract`, indexes chunks in PostgreSQL GIN full-text search, and returns matching snippets

### Requirement: Unified Direct-Edit Univer Across All Surfaces
The platform SHALL assign `.xlsx/.csv/.tsv/.docx/.univer` exclusively to `dsh-univer-office@0.6.2` opening directly in editable mode (`readOnly=false`) across the library, chat split-pane, `<DocumentSurface />`, `mountOfficeBuffer()`, and authorized business apps, enforcing `readOnly=true` ONLY during `platform-admin` cross-user inspection or explicit historical snapshots.

#### Scenario: Opening a Word or Excel document in library or business app
- **WHEN** an employee opens a `.docx` or `.xlsx` file from the library, chat artifact pane, or a mounted business app
- **THEN** Univer opens immediately in editable mode (`readOnly=false`) with zero two-step edit toggle

#### Scenario: Administrator inspects another user's trajectory
- **WHEN** a `platform-admin` views a `.docx` or `.xlsx` artifact in cross-user trajectory inspection mode
- **THEN** Univer enforces `readOnly=true` and `front-proxy` blocks all mutating API calls with HTTP `403`

### Requirement: Compact Conversation File Cards and Auto-Opened Right Split-Screen Canvas
In chat turns, `dsh-univer-office` SHALL suppress floating top-right PIP windows and inline spreadsheet iframes by default, rendering a compact clickable file artifact card in the chat stream and opening the document (showing active worktree compare/merge views when `draft` or `ready`, or direct trunk editing otherwise) in the right split-screen sidebar automatically on live running turns and on card click.

#### Scenario: Agent creates or edits a spreadsheet during a live conversation turn
- **WHEN** an agent creates or modifies a Univer spreadsheet or document during an active turn
- **THEN** no floating top-right PIP window appears, the chat stream renders a compact 1-line file card, and the right split-screen canvas opens automatically displaying the full-width worktree review/merge or editable view

### Requirement: Univer Acceleration, Buffer APIs, and High-DPI Layout Cards
The platform SHALL accelerate Univer via background Gateway pre-warming, warm import workers, `.gz` strong caching, and SHA-256 buffer snapshots, SHALL support unhydrated `sessionId` fallback, `/univer-api/workspace-open`, `/univer-api/buffer-{open,state,export,close}` (with `sheet`/`range`), and `/univer-api/buffer-{pages,page-image}`, and SHALL render `.ofd`, `.pdf`, `.pptx`, and legacy Office as zoomable per-page PNG layout cards.

#### Scenario: Rendering a legacy Office or OFD file in sidebar preview
- **WHEN** a user previews a `.ofd`, `.pdf`, `.pptx`, or `.doc/.xls/.ppt` file in the library or chat sidebar
- **THEN** the UI renders zoomable per-page PNG layout cards without raw PDF `<iframe>` and offers one-click conversion of legacy Office into editable Univer format

### Requirement: License-Free Open-Source Real-Time Multi-User Univer Canvas (Plan B1)
The platform SHALL drive multi-user real-time collaborative editing of `.docx` and `.xlsx` files using pure open-source Apache-2.0 Univer Core components paired with a platform-hosted Node `ws` + `Yjs` sync service (`univer-collab`), supporting 5+ concurrent editors with real-name colored cursor presence, zero watermark, zero license expiry, and `<DocumentSurface collabId onCollabPresence />` integration in `@dsh-web/ui`.

#### Scenario: Five concurrent users edit the same collaborative document
- **WHEN** 5 distinct authenticated users open the same `collabId` simultaneously and perform concurrent edits
- **THEN** all 5 edits synchronize in real time with visible online presence and colored cursors, and exporting `.docx` preserves every editor's changes without a 3-user cap

### Requirement: Lightweight In-Place Library Sharing and Collaborative Folders
The `dsh-web-library` workbench SHALL keep a two-group sidebar (`我的资料` and `共享协同`), SHALL let owners share an office document or folder in place with user-level `editor`/`viewer` ACLs (with one-click department member expansion via `/api/idp/directory`), SHALL store shared folder files in platform-controlled storage without cross-user NFS mounts, and SHALL enforce immediate `403` revocation on unshare while keeping owner files intact.

#### Scenario: Owner shares a folder with edit access and later revokes a member
- **WHEN** user A shares a folder with user B as `editor`, user B uploads a file and edits a `.docx`, and user A subsequently removes user B from the share ACL
- **THEN** user B's uploaded file and edits remain safely persisted for user A while user B immediately receives `403` on subsequent read/write requests to that share

### Requirement: Three-Tier Library Index (L0/L1/L2) with Daytime Structural Readiness and Nighttime Summarization
The platform SHALL maintain `library_folder_index` (L0), `library_doc_index` (L1), and section-aware `library_doc_chunks` (L2 with `section_id`, `section_path`, `start_char`, `end_char`) for personal and shared spaces, reaching `structural_ready` immediately on sync, running configurable nighttime `APScheduler` summarization (divide-and-conquer, Fail-Loud), and exposing `POST /api/library/index/trigger`.

#### Scenario: Uploading a structured document and triggering manual or nighttime indexing
- **WHEN** a user syncs a Markdown or Office document with headings and tables and triggers indexing
- **THEN** `library_doc_index` enters `structural_ready` immediately with section outline and L2 `section_path` chunks, and summarization populates L1 summary/keywords and refreshes L0 folder guidance without regenerating unchanged `content_hash` documents

### Requirement: Upgraded Library MCP Tools and Public Knowledge Space Citation Picker
The platform SHALL expose `library_browse_index`, `library_hybrid_search`, and `library_read_section` MCP tools alongside ACL-aware backward-compatible `library_search_chunks` and `library_read_document` covering personal, authorized shared, and enabled public company knowledge spaces, and SHALL add a multi-select public knowledge space section to the `@引用资料库` picker.

#### Scenario: Agent follows browse-search-read workflow across personal, shared, and public spaces
- **WHEN** an agent invokes `library_browse_index`, `library_hybrid_search` (with optional `public_space_ids`), and `library_read_section`
- **THEN** it receives L0/L1 maps, hybrid-ranked hits scoped strictly to live user ACLs plus authorized public spaces, and exact full-section content by `doc_id` and `section_id`
