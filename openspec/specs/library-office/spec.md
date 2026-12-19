# Library & Office Specification

## Purpose

定义个人多级层级资料库、7 天防误删回收站与配额硬限制、49 款全场景真字库、`.ofd`/旧版 Office 原生高清版式与全文检索，以及全平台统一 `Univer` 在线直编能力契约。

## Requirements

### Requirement: Personal Hierarchical Library and Dismissed Folder Persistence
The platform SHALL provide each user a strictly personal hierarchical library (zero shared team/department spaces), SHALL expose consistent create/rename/move/trash/restore/purge actions across the tree, toolbar, and file rows, and SHALL persist deleted default folders in `dismissed-folders.json` so they never resurrect on tree refresh.

#### Scenario: User deletes a default library folder
- **WHEN** a user deletes a seeded default folder from the sidebar tree or toolbar
- **THEN** the folder moves into `.trash/`, is recorded in `dismissed-folders.json`, and never reappears automatically on subsequent refreshes

### Requirement: Direct Folder Upload Preserving Nested Structure
The personal library and chat composer SHALL unify file and folder uploads under one single upload button (`上传` menu in the library, `+` menu in the chat composer) plus drag-and-drop (`webkitGetAsEntry()`), preserving nested subdirectories up to 12 levels deep, filtering OS hidden/junk entries (`.DS_Store`, `Thumbs.db`, `~$*`, `.git`), rejecting traversal/symlink escapes, and auto-attaching chat-uploaded folders as live folder citations.

#### Scenario: User uploads a multi-level folder into the personal library or chat composer
- **WHEN** a user clicks the single `上传` button (library) or `+` button (chat) and chooses `上传文件夹`, or drags a folder onto the library pane or chat composer
- **THEN** files and empty leaf subdirectories upload with relative paths preserved (chat uploads store under `个人上传与笔记/<文件夹名>/` and auto-attach a folder citation chip while leaving plain-file chat drops untouched), OS junk files are skipped cleanly, and traversal or symlink paths are rejected with HTTP `400`/`403`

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

### Requirement: Seven-Day Trash Isolation, Universal Workspace Trash, and Hard Storage Quotas
The platform SHALL route all user and agent file deletions across the library, `dsh-ppt` workbench, meeting minutes workbench, and `ctx.fs.deleteFile` workspace guard into `/home/dsh/工作空间/.trash/` (7-day retention, restore/purge, hidden from agent trees and search), and SHALL enforce storage quotas returning HTTP `413` before writing uploads or chunks when exceeded.

#### Scenario: Deleting a PPT deck or agent-deleted workspace file enters seven-day trash
- **WHEN** a user deletes a presentation in `演示文稿` or an agent invokes `deleteFile` on a non-hidden file under `/home/dsh/工作空间`
- **THEN** the target moves into `/home/dsh/工作空间/.trash/` and appears in the library recycle bin for 7-day restore without invoking desktop OS trash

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

### Requirement: Three-Group Library Navigation, Multi-Token Knowledge Spaces, and Fixed Document Batch Entry
The `dsh-web-library` left rail SHALL organize `我的资料`, `共享协同` (with `editor`/`viewer` sharing and instant `403` revocation), `公司知识库` (merging public and employee personal tokens), and a fixed `文档批处理` entry (renamed from `文档工具箱` to prevent collision with main sidebar `工具箱`) covering offline Word/PDF/OFD/archive batch operations. Presentations created by `演示文稿` (`dsh-ppt`) SHALL archive under `/home/dsh/工作空间/演示文稿/` alongside `/home/dsh/工作空间/会议纪要/`.

#### Scenario: Owner shares a folder with edit access and later revokes a member
- **WHEN** user A shares a folder with user B as `editor`, user B uploads a file and edits a `.docx`, and user A subsequently removes user B from the share ACL
- **THEN** user B's uploaded file and edits remain safely persisted for user A while user B immediately receives `403` on subsequent read/write requests to that share

#### Scenario: Employee binds a personal knowledge token and runs document or archive tools
- **WHEN** an employee adds a personal Bearer token under `公司知识库` or selects a library file to extract `.zip/.rar/.7z` or apply PDF watermark / Word GB/T 9704 formatting
- **THEN** `公司知识库` merges public and `专属` token spaces for browsing and chat retrieval without exposing plaintext tokens, and processed outputs save directly into the library within quota

### Requirement: Local-Only Three-Tier Library Index (L0/L1/L2) with Transparent Index Inspection Drawer
The platform SHALL keep personal and shared chunks strictly local in `library_folder_index` (L0), `library_doc_index` (L1), and `library_doc_chunks` (L2) without pushing drafts to `sgcc-bdc`, reaching `structural_ready` on sync, running nighttime `APScheduler` summarization (Fail-Loud), exposing `POST /api/library/index/trigger` and `GET /api/library/index/detail`, and rendering a clickable index inspection drawer in `资料库` (folding manual index/tidy into `⋯`).

#### Scenario: Uploading a structured document and inspecting its three-tier index in Library
- **WHEN** a user syncs a Markdown or Office document with headings and tables and clicks its index status indicator or `⋯ → 查看索引大纲`
- **THEN** `library_doc_index` enters `structural_ready` immediately locally without outbound `batchUpdateChunks`, and the index drawer displays the document's L1 summary, hierarchical section outline, L2 chunks, and one-click single-file refresh

### Requirement: Upgraded Library MCP Tools and Multi-Token Knowledge Space Retrieval
The platform SHALL expose the orthogonal three-step library MCP toolset (`library_browse_index`, `library_hybrid_search`, `library_read_section`, retiring legacy dual-track `library_search_chunks` and `library_read_document`) across personal, shared, platform-hosted public/assigned tokens (zero personal token setup required for authorized users), and employee personal tokens, grouping concurrent queries by owning token and honoring preset `kb_space_ids`.

#### Scenario: Agent queries hybrid search across personal files and multi-token knowledge spaces
- **WHEN** an agent invokes `library_hybrid_search` during general chat or with explicit/preset-bound `public_space_ids`
- **THEN** it retrieves local personal/shared hits plus token-routed `chunksQuery`/`ragRecall` hits across active public and personal tokens with document and page citations

#### Scenario: Authorized colleague uses a digital employee bound to a platform-hosted assigned KB token
- **WHEN** an administrator approves a digital employee carrying a creator's personal KB space token (or configures an `assigned` platform KB token in `/ops`) and an authorized colleague without any personal token queries that employee
- **THEN** the platform resolves the server-side encrypted hosted token under ACL automatically, retrieves cited hits from that knowledge space without exposing plaintext tokens, and denies unauthorized users

### Requirement: Sandboxed HTML Preview in Unified Document Surface
`<DocumentSurface />` SHALL render `.html` and `.htm` files using a sandboxed `<iframe sandbox="allow-scripts" srcDoc={...} />` (strictly omitting `allow-same-origin` and `allow-top-navigation`) with a `网页预览 | 查看源码` toggle, while library file downloads SHALL continue sending `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`.

#### Scenario: Previewing an HTML inspection report inside Library or chat sidebar
- **WHEN** an employee opens a `.html` or `.htm` file in personal library or the chat right sidebar
- **THEN** `<DocumentSurface />` renders the interactive HTML page inside an isolated `sandbox="allow-scripts"` iframe by default, allows toggling to raw source view, and prevents script access to host cookies or DOM
