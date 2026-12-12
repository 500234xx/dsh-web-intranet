# Spec Delta: catalog-ops-audit

## ADDED Requirements

### Requirement: Dynamic Ops Configuration for Collaboration and Knowledge Retrieval
The platform SHALL add a third sub-tab (`协同与知识检索`) under `/ops → 服务与模型` persisted in `platform_config` with immediate runtime effect, letting administrators configure SGCC KB base URL, masked Bearer token, DSH vector `knowledge_base_id`, connectivity test, enabled public company knowledge spaces (with per-user or department-expanded ACL), nighttime index window, LLM tier, concurrency, `rerank_score`, and manual incremental scan using structured tables and `?` help popovers.

#### Scenario: Administrator configures SGCC KB and enables a public knowledge space
- **WHEN** a `platform-admin` saves SGCC KB connection settings, tests connectivity, selects an online public space from `spacePage`, and triggers an incremental index scan in `/ops`
- **THEN** settings persist masked in `platform_config`, authorized users see the public space in `@引用资料库` and `library_browse_index`, and audit logs record the change
