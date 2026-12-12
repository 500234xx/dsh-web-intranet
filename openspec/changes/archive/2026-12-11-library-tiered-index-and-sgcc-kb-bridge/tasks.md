# Tasks: Library Tiered Index (L0/L1/L2) & SGCC Knowledge Base Bridge

- [x] 1. **Alembic `0035` 三层索引迁移与备份清单同步**：编写 `deploy/platform/alembic/versions/0035_library_tiered_index_and_kb_bridge.py`，同步更新 `deploy/migration-tool.py` `CORE_TABLES` 与 `tools/verify.py`。
- [x] 2. **公司知识底座适配层 `deploy/platform/app/kb_bridge.py`**：完整实现 `sgcc-bdc v1.7.3` 的 `batchUpdateChunks`、`chunksBatchDelete`（非空安全硬断言）、`chunksQuery`（强制 `bool_return_document_info=false` 与 ACL 隔离）、`ragRecall`、`spacePage`、`getRagList`、`EmbeddingChunk`、`RerankChunk`，并实现无知识底座时的本地 PG FTS + RRF 平滑降级。
- [x] 3. **资料库三层索引流水线、夜间调度与升级版 MCP 工具**：扩展 `deploy/platform/app/library.py` 支持 `personal:<user>` 与 `shared:<share_id>` 同源入库、L0/L1/L2 结构化切块（含完整表格与标题路径）、夜间 `APScheduler` 调度与超长文档分治摘要（Fail-Loud）、`POST /api/library/index/trigger`，以及 `library_browse_index` / `library_hybrid_search` / `library_read_section` 与兼容升级版 `library_search_chunks` / `library_read_document`。
- [x] 4. **`/ops` 协同与知识检索子页签 + `@引用资料库` 公司公共知识空间**：新增 `/api/admin/collab-kb/*` 配置/连通性测试/在线公共空间与 RAG 列表/索引队列扫描接口，在 `deploy/platform/app/ops_ui/panels/external.js` 增加第 3 子页签「协同与知识检索」（结构化表格 + `?` 气泡），在 `dsh-web-library` 补齐索引状态点、「立即更新索引」按钮及 `@引用资料库`「公司公共知识库」多选标签并重编插件。
- [x] 5. **全量单测、PG16 迁移与最终门禁**：新增 `tests/unit/test_library_tiered_index_and_kb_bridge.py`，运行 `python tools/verify.py pg`、`python tools/verify.py fast --strict`、`audit_chains.py` 与五维代码洁净度审查，同步文档并归档 OpenSpec 变更。
