# Design: Platform Univer Collab (Plan B1) & In-Place Library Sharing

## Architecture & Four-Level Reuse Rationale

1. **前置 5 客户端实测结论（ADR 0010）**：`dsh-univer-office-0.6.2` 的 `gateway.cjs` 捆绑商业许可证将于 `2027-02-03` 过期并硬限 `editingConnectionsLimit=3`；故全面采纳 **Plan B1**——前端复用纯开源 Apache-2.0 `@univerjs/*` 核心，后端自建轻量 Node 22 `ws` + `Yjs` 协同房引擎 `deploy/univer-collab/`，`.docx`/`.xlsx` 双向转换复用纯开源 `python-docx` / `openpyxl`（零到期锁、零 3 人上限、100% 离线跨架构）。
2. **职责边界与安全隔离**：
   - `platform`（FastAPI）是唯一鉴权与权限真相源：维护 `collab_docs` / `collab_acl` / `collab_snapshots` / `library_shares` / `library_share_acl`，对外暴露 `/api/open/v1/collab/*`、`/api/library/shares/*` 以及同源浏览器代理 `/services/platform/collab/view/{collab_id}`（HTTP + WSS）。
   - `univer-collab`（Node 22，`dsh-web-internal:8095`）仅接受携带共享内网密钥 `X-DSH-Internal-Token` 的 `platform` 内部请求，不暴露宿主机公网端口；按 `collab_id` 维护内存活跃 `Y.Doc` + JSON 状态快照落盘（`UNIVER_COLLAB_DATA_DIR=/var/lib/univer-collab`），并向所有已连客户端实时广播变更、彩色光标/选区 `awareness` 以及 `room_locked` / `acl_revoked` 控制事件。
   - **严守单用户容器隔离**：个人容器绝不跨挂他人 NFS 目录；共享文件夹的协同文档走 `univer-collab`，非协同文件（`.pdf`/`.ofd`/`.md` 等）存于平台受控共享目录 `DSH_SHARED_LIBRARY_DIR`（默认 `/var/lib/dsh-shared-library`），由 `platform` 实时校验 `library_share_acl` 后代理流式读写。
3. **Database Schema（Alembic `0034_platform_collab_and_library_shares.py`）**：
   - `collab_docs`：`collab_id` (PK), `unit_id`, `doc_type` (`docx` | `xlsx`), `title`, `source_app`, `source_ref`, `visibility_scope` (`library` | `app_isolated`), `owner_username`, `share_id`, `rev`, `sha256`, `locked` (0/1), `latest_doc_json`, `latest_bytes_b64`（或磁盘存储路径 `storage_rel_path`）, `created_at`, `updated_at`；
   - `collab_acl`：`(collab_id, username)` 复合 PK, `role` (`editor` | `viewer`), `dept_label`, `granted_by`, `updated_at`；
   - `collab_snapshots`：`snapshot_id` (PK), `collab_id` (indexed), `rev`, `label`, `sha256`, `state_json`, `file_rel_path`, `created_by`, `created_at`；
   - `library_shares`：`share_id` (PK), `owner_username`, `kind` (`file` | `folder`), `source_rel_path`, `title`, `collab_id` (可空，办公单文件直绑协同房), `revoked` (0/1), `created_at`, `updated_at`；
   - `library_share_acl`：`(share_id, username)` 复合 PK, `role` (`editor` | `viewer`), `dept_label`, `granted_by`, `updated_at`；
   - `library_share_files`（挂在共享文件夹内的文件清单，不复活任何 ADR 0006 旧表名！）：`file_id` (PK), `share_id` (indexed), `rel_path`, `title`, `ext`, `size_bytes`, `collab_id` (可空), `storage_rel_path`, `uploaded_by`, `updated_by`, `created_at`, `updated_at`, `is_deleted`。
4. **Format Fidelity（`.docx` & `.xlsx` 双向转换器 `deploy/platform/app/collab_codec.py`）**：
   - `.docx` → `CollabDocState`（结构化 blocks：headings、paragraphs 含 inline runs 样式、tables 含精确行列/合并/单元格文本）→ 前端开源 Univer Doc / 富协同表格编辑面与 Yjs 实时同步 → 导出 `.docx`（`python-docx` 精确还原标题层级、段落与表格，确保 `dsh-supervision` 附表 1/2 解析 100% 无损）；
   - `.xlsx` → `CollabSheetState`（多工作表、单元格值/公式、列宽、合并单元格）→ 前端开源 Univer Sheet 与 Yjs 实时同步 → 导出 `.xlsx`（`openpyxl` 精确还原多 Sheet 与公式）。
5. **Frontend `@dsh-web/ui` & `dsh-web-library`**：
   - `deploy/instance/ui-kit/src/document.jsx`：当传入 `collabId` 时，优先挂载同源协同画布 iframe `/services/platform/collab/view/${encodeURIComponent(collabId)}?readOnly=${effectiveReadOnly ? 1 : 0}`，经 `postMessage` 接收 `collab-presence` / `collab-dirty` / `collab-error` 事件并触发 `onCollabPresence` / `onDirty` / `onError`，顶栏实时渲染在线协作者彩色徽章与只读锁定状态；同步升级 `deploy/instance/ui-kit/package.json` 版本号并重编 `dist/` 与内置插件；
   - `deploy/instance/plugins/dsh-web-library/`：左侧栏「我的资料」+「共享协同（我共享的 / 与我共享）」；支持文件/文件夹一键「发起共享」（按人选择 + 按 `/api/idp/directory` 部门展开勾选、`可协同编辑`/`仅查看`）、动态增删成员/收回共享、共享文件夹内上传/新建 `.docx`/`.xlsx`/协同编辑、一键「另存到我的资料库」。
6. **Fail-Loud & Error Handling**：
   - 任何 ACL 越权、锁定房间写入、损坏文件上传、`univer-collab` 不可达或快照不存在均返回清晰中文 HTTP `400/403/404/409/502/503` JSON，严禁静默降级或丢弃编辑。
