# Change: Library Tiered Index (L0/L1/L2) & SGCC Knowledge Base Bridge (v1.7.3)

## Why

随着个人资料库与共享协同文件夹积累的制度、纪要与长文稿增多，单纯依赖关键词切块检索容易漏召语义相近段落，而整篇倒灌上下文又会迅速挤爆模型窗口；同时公司内网已建成成熟的《公司级知识服务底座（`sgcc-bdc v1.7.3`）》，拥有 Milvus 向量库、ReRank 精排与现成的公司公共知识空间。遵循「强强联合、零重复造向量轮子」原则，由 DSH 底座掌控三层结构化索引地图（L0/L1/L2）与实时 ACL 权限过滤，将 L2 向量存储/精排与公共制度空间直接桥接至公司知识底座，并保留独立环境的本地平滑降级能力。

## What Changes

- **三层树状索引（Alembic `0035`）**：新增 `library_folder_index`（L0 文件夹导览）、`library_doc_index`（L1 文档摘要/关键词/完整章节树/索引状态）并扩展 `library_doc_chunks`（L2 携带 `section_id`、`section_path`、`start_char`、`end_char`）；白天上传/改稿 0 大模型耗时秒级进入 `structural_ready`，夜间低峰 `APScheduler` 按 `/ops` 动态时间窗、档位与并发数生成 L1/L0 摘要（超长文档按章分治汇总、失败 Fail-Loud 标红），并支持单文件/目录手动急刷 `POST /api/library/index/trigger`。
- **公司知识底座适配层（`deploy/platform/app/kb_bridge.py`）**：严格遵循 `sgcc-bdc v1.7.3`（单一 `Authorization: Bearer ${TOKEN}`），落地 `2.4.5 batchUpdateChunks`、`2.4.7 chunksBatchDelete`（硬断言非空 `document_ids`/`ids` 严防清空整库事故）、`2.1.5 chunksQuery`（强制 `bool_return_document_info=false`、`rerank_flag=true` 与实时 ACL 隔离）、`2.1.6 ragRecall`、`2.3.1 spacePage`、`2.3.8 getRagList`，以及 `2.2.7 EmbeddingChunk` / `2.2.8 RerankChunk` 槽位兼容；无知识底座时平滑降级为本地 PG FTS + 可选 `embedding`/`rerank` 槽 RRF 融合。
- **公司公共知识空间直连与 MCP 三步检索**：`/ops → 服务与模型 → 协同与知识检索` 支持全参数动态配置与在线勾选开放公共知识空间；`@引用资料库` 新增「公司公共知识库」多选标签；MCP 新增 `library_browse_index`、`library_hybrid_search`、`library_read_section`，并扩展 `library_search_chunks` / `library_read_document` 覆盖实时授权的共享文档。

## Impact

- Affected specs: `library-office`, `open-gateway`, `catalog-ops-audit`
- Affected code: `deploy/platform/alembic/versions/0035_*`, `deploy/platform/app/kb_bridge.py`, `deploy/platform/app/library.py`, `deploy/platform/app/open_gateway.py`, `deploy/platform/app/main.py`, `deploy/platform/app/ops_ui/panels/{external.js,collab_kb.js}`, `deploy/instance/plugins/dsh-web-library/src/`
