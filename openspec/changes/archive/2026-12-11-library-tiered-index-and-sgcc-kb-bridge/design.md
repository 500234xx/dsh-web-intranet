# Design: Library Tiered Index (L0/L1/L2) & SGCC Knowledge Base Bridge

## Architecture

1. **三层树状索引数据结构（Alembic `0035`）**：
   - **L0 `library_folder_index`**：`(space_id, folder_path)` 维护 `doc_count`、`summary`、`keywords_json`、`source_hash`、`updated_at`；
   - **L1 `library_doc_index`**：`doc_id` 维护 `space_id`、`rel_path`、`folder_path`、`content_hash`、`index_status`（`pending | structural_ready | indexing | ready | failed`）、`index_error`、`summary`、`keywords_json`、`outline_json`、`kb_synced_hash`、`indexed_at`；
   - **L2 `library_doc_chunks`**：新增 `section_id`、`section_path`、`start_char`、`end_char`，按真实标题层级与完整表格切块，保留 PG GIN FTS 索引。
2. **双速建索引流水线（白天秒可用 + 夜间低峰补全 + 手动急刷）**：
   - 个人资料（`personal:<user>`）与共享资料（`shared:<share_id>`）走同一流水线；
   - **白天同步/改稿瞬间**：确定性抽取标题树 + 完整表格切块 + PG FTS 入库，标记 `structural_ready`（0 LLM 耗时）；若已配置公司知识底座且 `content_hash != kb_synced_hash`，立即增量推送 `batchUpdateChunks`（`ARG1=space_id`、`ARG2=folder_path`、`ARG3=section_id`、`ARG4=ext`），删除/取消共享时调用带非空断言保护的 `chunksBatchDelete`；
   - **夜间空闲调度（`APScheduler`）**：按 `/ops` 动态配置的 `kb_night_enabled`、`kb_night_window`（默认 `01:00-06:00`）、`kb_index_llm_tier`、`kb_index_concurrency`（默认 `2`），对 `content_hash` 变更或未就绪文档执行 LLM 摘要/关键词/章节要点提炼（超长文档按一级章节分治提炼再汇总），自底向上更新 L0 文件夹导览；失败严格标红 `index_status='failed'` 并记录 `index_error`；
   - **手动急刷**：用户调用 `POST /api/library/index/trigger`（单文件/文件夹），管理员可在 `/ops` 触发全库增量扫描并查看队列状态。
3. **`sgcc-bdc v1.7.3` 精确协议适配（`deploy/platform/app/kb_bridge.py`）**：
   - 统一 `Authorization: Bearer ${TOKEN}`；
   - `2.4.7 chunksBatchDelete` 发包前强制断言 `document_ids` 或 `ids` 为非空列表，为空直接抛 `ValueError`；
   - `2.1.5 chunksQuery` 强制 `bool_return_document_info=False`、`rerank_flag=True`、按实时 ACL 传入逗号分隔 `document_ids` 或 `args` 并在本地二次过滤；
   - `2.3.1 spacePage` 走 `GET /api/sgcc-bdc/doHttpService?interface_name=spacePage`；`2.3.8 getRagList` / `2.1.6 ragRecall` / `2.2.7 EmbeddingChunk` / `2.2.8 RerankChunk` 走 `POST /api/sgcc-bdc/service`；
   - 未启用或未配置知识底座时自动降级为本地 PG FTS + 可选 `embedding`/`rerank` 槽 RRF 融合。
4. **MCP 三步检索与 `/ops` 协同与知识检索子页签**：
   - MCP 工具集新增 `library_browse_index`、`library_hybrid_search`、`library_read_section`，保留 `library_search_chunks` / `library_read_document` 向后兼容并纳入实时共享 ACL；
   - `/ops → 服务与模型 → 协同与知识检索` 收纳全部动态参数（使用结构化表格 + `?` 帮助气泡，严禁裸文本框）。
