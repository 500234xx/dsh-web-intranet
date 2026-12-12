# Spec Delta: library-office

## ADDED Requirements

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
