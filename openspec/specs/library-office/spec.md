# Library & Office Specification

## Purpose

定义个人多级层级资料库、7 天防误删回收站与配额硬限制、49 款全场景真字库、`.ofd`/旧版 Office 原生高清版式与全文检索，以及全平台统一 `Univer` 在线直编能力契约。

## Requirements

### Requirement: Personal Hierarchical Library and Dismissed Default Folders
The platform SHALL provide each user a strictly personal hierarchical library (zero shared team/department spaces), SHALL expose consistent create/rename/move/trash/restore/purge actions across the tree, toolbar, and file rows, and SHALL persist deleted default folders in `dismissed-folders.json` so they never resurrect on tree refresh.

#### Scenario: User deletes a default library folder
- **WHEN** a user deletes a seeded default folder from the sidebar tree or toolbar
- **THEN** the folder moves into `.trash/`, is recorded in `dismissed-folders.json`, and never reappears automatically on subsequent refreshes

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

### Requirement: Univer Acceleration, Buffer APIs, and High-DPI Layout Cards
The platform SHALL accelerate Univer via background Gateway pre-warming, warm import workers, `.gz` strong caching, and SHA-256 buffer snapshots, SHALL support unhydrated `sessionId` fallback, `/univer-api/workspace-open`, `/univer-api/buffer-{open,state,export,close}` (with `sheet`/`range`), and `/univer-api/buffer-{pages,page-image}`, and SHALL render `.ofd`, `.pdf`, `.pptx`, and legacy Office as zoomable per-page PNG layout cards.

#### Scenario: Rendering a legacy Office or OFD file in sidebar preview
- **WHEN** a user previews a `.ofd`, `.pdf`, `.pptx`, or `.doc/.xls/.ppt` file in the library or chat sidebar
- **THEN** the UI renders zoomable per-page PNG layout cards without raw PDF `<iframe>` and offers one-click conversion of legacy Office into editable Univer format
