# Spec Delta: library-office

## ADDED Requirements

### Requirement: License-Free Open-Source Real-Time Multi-User Univer Canvas (Plan B1)
The platform SHALL drive multi-user real-time collaborative editing of `.docx` and `.xlsx` files using pure open-source Apache-2.0 Univer Core components paired with a platform-hosted Node `ws` + `Yjs` sync service (`univer-collab`), supporting 5+ concurrent editors with real-name colored cursor presence, zero watermark, zero license expiry, and `<DocumentSurface collabId onCollabPresence />` integration in `@dsh-web/ui`.

#### Scenario: Five concurrent users edit the same collaborative document
- **WHEN** 5 distinct authenticated users open the same `collabId` simultaneously and perform concurrent edits
- **THEN** all 5 edits synchronize in real time with visible online presence and colored cursors, and exporting `.docx` preserves every editor's changes without a 3-user cap

### Requirement: Lightweight In-Place Library Sharing and Collaborative Folders
The `dsh-web-library` workbench SHALL keep a two-group sidebar (`我的资料` and `共享协同`), SHALL let owners share an office document or folder in place with user-level `editor`/`viewer` ACLs (with one-click department member expansion via `/api/idp/directory`), SHALL store shared folder files in platform-controlled storage without cross-user NFS mounts, and SHALL enforce immediate `403` revocation on unshare while keeping owner files intact.

#### Scenario: Owner shares a folder with edit access and later revokes a member
- **WHEN** user A shares a folder with user B as `editor`, user B uploads a file and edits a `.docx`, and user A subsequently removes user B from the share ACL
- **THEN** user B's uploaded file and edits remain safely persisted for user A while user B immediately receives `403` on subsequent read/write requests to that share
