# Spec Delta: open-gateway

## ADDED Requirements

### Requirement: SGCC Knowledge Base Bridge (v1.7.3) with Non-Empty Delete Guard and Offline Fallback
The platform SHALL bridge `sgcc-bdc v1.7.3` via Bearer token for `batchUpdateChunks`, `chunksBatchDelete` (asserting non-empty `document_ids`/`ids` before HTTP dispatch), `chunksQuery` (forcing `bool_return_document_info=false`, `rerank_flag=true`, and live ACL filtering), `ragRecall`, `spacePage`, `getRagList`, and `EmbeddingChunk`/`RerankChunk` slots, falling back to local PostgreSQL FTS and RRF when unconfigured.

#### Scenario: Empty chunksBatchDelete guard prevents accidental full knowledge base wipe
- **WHEN** `kb_bridge.delete_chunks` is invoked with empty `document_ids` and empty `ids`
- **THEN** the bridge raises a validation exception prior to issuing any HTTP request to `sgcc-bdc`

#### Scenario: Hybrid search works identically with SGCC KB enabled or disabled
- **WHEN** `library_hybrid_search` runs with SGCC KB enabled versus unconfigured
- **THEN** enabled mode sends `chunksQuery` with `bool_return_document_info=false` and live ACL filters, while unconfigured mode smoothly returns local PostgreSQL FTS / RRF fused results
