---
status: Accepted
date: 2026-12-11
supersedes: null
superseded_by: null
---

# ADR 0010：平台级 Univer 实时多人协同（Plan B1）、资料库原地协同共享与知识底座桥接架构

- 日期：2026-12-11
- 状态：已采纳（基于 `dsh-univer-office-0.6.2.tgz` `gateway.cjs` 5 浏览器真实并发与跨到期日实测拍板；局部增补修订 [ADR 0006](0006-foundation-convergence-personal-library-and-five-stack-cluster.md) 共享边界，严禁复活 ADR 0006 黑名单旧表与 OnlyOffice）

## 背景与前置 5 客户端并发实测结论

平台底座需要同时支撑：
1. **平台级多人实时协同办公文档**（供个人资料库「原地共享协同」及重点工作督办月报等上层独立业务应用零侵入复用）；
2. **资料库三层树状索引（L0/L1/L2）与公司级知识服务底座（`sgcc-bdc v1.7.3`）Milvus/ReRank 桥接**（无知识底座环境自动平滑降级至本地 PostgreSQL FTS + 可配 `embedding`/`rerank` 槽）。

### 前置实测证据（2026-12-11，5 独立 Playwright Chromium 客户端实测 `dsh-univer-office-0.6.2` `gateway.cjs`）

对仓内 `deploy/instance/vendor-plugins/dsh-univer-office-0.6.2.tgz` 解包运行真实 `gateway.cjs` 并通过 WS 隧道代理同时拉起 5 个独立浏览器上下文（`alice` / `bob` / `charlie` / `david` / `eve`，分别注入不同 `x-user-id`）并发编辑同一份导入 `.docx`：

1. **当前日期实测（2026-12-11）**：5 个客户端全部握手成功、零 WS 报错，并发编辑后 `headRev` 由 `1` 推进至 `6`，导出 `.docx` 包含全部 5 人写入内容；
2. **内置许可证解码与跨到期日实测（模拟 2027-03-01）**：
   - 解码 `gateway.cjs` 内联 `UNIVER_LICENSE` 确认其到期时间戳为 **`1801666800`（`2027-02-03T15:00:00Z`，距今不足 2 个月）**；
   - 模拟系统时间过 `2027-02-03` 后再次执行完全相同的 5 浏览器并发压测，`gateway.cjs` 明确输出：
     - `[univer-collab] warn: License loaded; collaboration authorization has expired {"status":"expired","editingConnectionsLimit":3,...,"expiresAt":"2027-02-03T15:00:00.000Z"}`
     - `License editing connections exceeded; submits blocked { limit: 3, used: 3, blockedSubmits: 1, blockedMembers: 1 }`
   - 最终 `headRev` 停在 `4`，第 4、5 位用户（`david`、`eve`）的实时编辑被**静默拦截丢弃**，导出 `.docx` 仅保留前 3 人内容。

**结论**：`dsh-univer-office-0.6.2` 捆绑的 `@univerjs-pro/collaboration-service` 存在 2027-02-03 过期后硬限 3 人并发编辑的商业授权锁定，违反纯内网长期断网自包含与严禁含试用期自毁组件红线，**否决分支 A，正式拍板采纳 Plan B1**。

## 决定

### 1. 平台级实时多人协同采纳 **Plan B1（纯 Apache-2.0 / MIT，零人数上限、零到期锁）**
- **前端画布**：100% 采纳开源 **Univer Core（Apache-2.0：`@univerjs/core`、`@univerjs/docs*`、`@univerjs/sheets*`、`@univerjs/ui`、`@univerjs/design` 等）**，保持全平台青衡视觉与零水印体验，构建产物纯离线静态打包并兼容国网安全浏览器（Chrome 109 / `chrome88` polyfill）；
- **实时同步引擎**：在 `deploy/univer-collab/` 新建轻量 Node 22 协同服务（`ws` + `Yjs` CRDT 状态同步与实名彩色光标/选区 `awareness`），仅挂载于 `04-core` 内部网络 `dsh-web-internal`（默认 `:8095`）与独立持久卷 `univer-collab-data`，彻底摆脱 3 人并发上限与许可证到期锁，不引入 OnlyOffice/Collabora 重容器；
- **高保真格式转换**：`.docx` / `.xlsx` 双向转换统一由纯开源 `python-docx` / `openpyxl`（零到期锁、跨 `linux/amd64` 与 `arm64` 同构）在 `platform` 与 `univer-collab` 间完成，完整保留段落、标题层级、样式与 Word 表格/Excel 多 Sheet 结构，保障上层业务场景（如月报附表解析）无损往返；
- **开放协同契约与双层隔离**：`platform` 新增 `deploy/platform/app/collab.py` 及新表 `collab_docs`、`collab_acl`、`collab_snapshots`，暴露 `/api/open/v1/collab/*` 与同源反代 `/services/platform/collab/view/{collab_id}`（HTTP + WSS 强制校验登录用户房间 ACL，无权 `403`，服务端注入 `X-DSH-User` / `X-DSH-Real-Name` / `X-DSH-Collab-Role` / `X-DSH-Collab-Locked`）；`visibility_scope="app_isolated"` 房间与个人/共享资料库严格物理/查询双隔离；
- **`@dsh-web/ui` 统一接缝**：升级 `<DocumentSurface />` 新增 `collabId`、`onCollabPresence` 属性并升级包版本，供个人资料库与全部独立业务应用零侵入复用。

### 2. 对 ADR 0006 的精确局部修订：轻量化「原地共享协同」（绝不复活旧团队空间）
- 保持 [ADR 0006](0006-foundation-convergence-personal-library-and-five-stack-cluster.md) 废止的 7 张旧表（`library_spaces`、`library_space_members`、`library_doc_versions`、`library_doc_comments`、`library_user_stars`、`library_user_views`、`user_vault_credentials`）永久退役、`verify.py pg` 黑名单校验不动摇；
- 在 `dsh-web-library` 仅保留极简双分组：**「我的资料」** + **「共享协同」**（`我共享的` / `与我共享`），新增轻量元数据表 `library_shares` 与 `library_share_acl`；
- **零组织树硬耦合（对齐 [ADR 0009](0009-xiaoxin-user-acl-system-one-ptc-and-native-trajectory.md)）**：底层 `collab_acl` / `library_share_acl` 一律以展开后的用户账号（`username`）为主键授权，前端复用 `/api/idp/directory` 提供按人选择与按部门一键展开勾选，ISC 无组织数据时仍 100% 可用；
- **跨容器存储隔离红线**：共享办公文档由平台级 `univer-collab` 统一托管；共享文件夹中的非协同文件（`.pdf/.ofd/.md` 等）存于平台受控共享目录（`DSH_SHARED_LIBRARY_DIR` 持久卷），经 `platform` API 实时校验 ACL 代理读写，严禁跨用户挂载他人 NFS `/data/users/<other>`。

### 3. 资料库三层索引（L0/L1/L2）与公司级知识服务底座（`sgcc-bdc v1.7.3`）桥接
- 新增 `library_folder_index`（L0）与 `library_doc_index`（L1）及增强型章节结构切块（L2，保留 PostgreSQL FTS `tsvector`）；上传/改稿瞬间 0 大模型耗时立即可搜，夜间空闲窗口由 `APScheduler` 按 `/ops` 动态配置生成 L1/L0 摘要，并支持白天手动急刷；
- 新增 `deploy/platform/app/kb_bridge.py` 严格按《公司级知识服务底座接口服务说明 v1.7.3》对接：单一永久 `Bearer` 令牌、`chunksBatchDelete` 发送前强制断言 `document_ids` 或 `ids` 非空列表（严防清空整库事故）、`chunksQuery` 强制传 `bool_return_document_info=false` 与实时 ACL 过滤、支持 `2.3.1 / 2.3.8 / 2.1.6` 直连公司既有公共知识空间、未配置知识底座时平滑降级至本地 PG FTS + 可配 `embedding`/`rerank` 槽；
- `/ops → 服务与模型` 新增第 3 个子页签 **「协同与知识检索」** 统一承载全参数在线动态配置；升级 MCP 工具集为 `library_browse_index` / `library_hybrid_search` / `library_read_section`（向后兼容 `library_search_chunks` / `library_read_document`）。

## 后果

- **正面**：彻底消除 2027-02-03 许可证过期与 3 人并发编辑天花板；纯开源栈离线打包体积小（`univer-collab` 仅轻节点镜像）、跨架构无原生商业插件依赖；两仓契约清晰，上层业务场景零侵入接入；同时保留单机/独立云机无知识底座的完整检索体验。
- **代价与运维注意**：`deploy/stacks/04-core/compose.yml` 与 `deploy/docker-compose.yml` 新增 1 个轻量内部容器 `univer-collab` 及 2 个命名卷（`univer-collab-data`、`dsh-shared-library`），需纳入 `migration-tool.py` 备份清单与 `build-offline.sh` `core`/`control`/`all` 角色包构建。
