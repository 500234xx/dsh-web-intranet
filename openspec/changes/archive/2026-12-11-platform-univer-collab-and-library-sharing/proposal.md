# Proposal: 平台级 Univer 实时多人协同文档与资料库原地协同共享

- **GitHub Issue**: N/A（维护者直派，对接底座升级契约文档）
- **涉及能力域**: `openspec/specs/library-office`, `openspec/specs/open-gateway`, `openspec/specs/cluster-deploy`
- **关联架构决策**: [ADR 0010](../../../../docs/adr/0010-platform-univer-collab-and-kb-bridge.md)

## Why

1. 上层业务场景（如重点工作督办月报）与日常办公资料库均需要**多人实时在线协同编辑同一份 `.docx` / `.xlsx` 文档**（含实名彩色光标、动态成员权限、一键锁房只读、快照回滚与实时导出）；
2. 前置 5 浏览器并发实测确认仓内 `dsh-univer-office-0.6.2` 捆绑许可证将于 `2027-02-03` 到期并降级为 3 人并发编辑硬上限，必须改采纯开源 **Plan B1（开源 Univer Core Apache-2.0 + Node `ws` + `Yjs`）** 彻底消除授权到期锁与并发人数限制；
3. 资料库需要在不复活 ADR 0006 臃肿团队空间后台的前提下，支持单文件与文件夹「原地变协同」共享沉淀。

## What Changes (In Scope)

- **轻量平台协同引擎 `deploy/univer-collab/`（Plan B1）**：基于开源 `@univerjs/*`（Apache-2.0）+ `Yjs` + `ws` 构建纯离线多人实时协同画布与 WebSocket 同步服务，零水印、零到期锁、无并发人数上限；接入 `deploy/stacks/04-core/compose.yml`、`deploy/docker-compose.yml`、`deploy/build-offline.sh` 与 `migration-tool.py`；
- **平台开放协同契约（`deploy/platform/app/collab.py` + Alembic `0034`）**：
  - 新增 `collab_docs`、`collab_acl`、`collab_snapshots`、`library_shares`、`library_share_acl` 五张新表（不触碰 ADR 0006 7 张退役表）；
  - 实现 `/api/open/v1/collab/docs`（创建）、`GET /{collab_id}`（元信息/在线人数/锁定态）、`PUT /{collab_id}/acl`（动态权限与锁定）、`GET /{collab_id}/export`（实时导出带 `X-Collab-Rev` / `X-Collab-Sha256`）、`GET/POST /{collab_id}/snapshots` & `POST .../rollback`、`POST /{collab_id}/save-to-library`；
  - 实现同源浏览器反代 `/services/platform/collab/view/{collab_id}` 与对应 WSS 通道（强制校验登录会话 ACL，无权 `403`，服务端注入实名身份与角色/锁定头）；
  - 严格隔离 `visibility_scope="app_isolated"` 业务协同房，绝不混入个人/共享资料库列表；
- **`@dsh-web/ui` 统一组件升级**：扩展 `deploy/instance/ui-kit/src/document.jsx` 的 `<DocumentSurface />`，新增 `collabId` 与 `onCollabPresence` 属性并升级 `@dsh-web/ui` 版本号；
- **资料库轻量化「共享协同」**：在 `dsh-web-library` 左侧栏新增「共享协同」（`我共享的` / `与我共享`），支持单文件与文件夹原地共享（按人选择 + 按 `/api/idp/directory` 部门展开勾选、`可协同编辑`/`仅查看`）、共享文件夹共同上传/新建/协同编辑、收回共享立即失权及一键另存个人目录。

## Out of Scope

- 不修改任何业务场景仓库（如 `../dsh-supervision`）；
- 不复活 ADR 0006 已退役的 `library_spaces` / `library_space_members` / `onlyoffice` 等组件；
- 资料库 L0/L1/L2 夜间分层索引与公司知识服务底座（`sgcc-bdc v1.7.3`）桥接由紧随其后的 OpenSpec Change 2（`library-tiered-index-and-sgcc-kb-bridge`）交付。

## 存量数据兼容与无损升级说明

- Alembic `0034` 仅执行 `CREATE TABLE` 新增 5 张表，不改动既有 26 张核心表结构，支持 `upgrade -> downgrade -> upgrade` 完整往返；
- 新增命名卷 `univer-collab-data` 与 `dsh-shared-library` 同步登记入 `deploy/migration-tool.py` `CORE_TABLES` 与 `INFRA_LOGICAL_VOLUMES`，升级不破坏存量 `.env`、用户 NFS `/data/users` 与 `dsh-app-data-*` 卷。
