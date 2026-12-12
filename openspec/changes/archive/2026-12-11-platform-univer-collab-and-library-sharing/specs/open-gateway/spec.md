# Spec Delta: open-gateway

## ADDED Requirements

### Requirement: Platform Multi-User Collaborative Document Open API
The platform SHALL expose `/api/open/v1/collab/docs` (POST upload `.docx`/`.xlsx` with `visibility_scope` `"library" | "app_isolated"` and `acl`), `GET /api/open/v1/collab/docs/{collab_id}` (metadata, `rev`, online real-name collaborators, `locked`, caller role), `PUT .../acl` (dynamic ACL and read-only lock), `GET .../export` (live `.docx`/`.xlsx` bytes with `X-Collab-Rev` and `X-Collab-Sha256`), `GET/POST .../snapshots`, `POST .../rollback`, and `POST .../save-to-library`.

#### Scenario: Business app creates an isolated monthly report room and locks it on close
- **WHEN** an authorized Mode A service calls `POST /api/open/v1/collab/docs` with `visibility_scope="app_isolated"` and later calls `PUT .../acl` with `locked=true`
- **THEN** the room never appears in any user's library shared listing, all connected clients switch to read-only immediately on lock, and write mutations return HTTP `403`

#### Scenario: Exporting and rolling back a collaborative document
- **WHEN** an authorized caller invokes `POST .../snapshots`, edits the room, calls `GET .../export`, and then invokes `POST .../rollback`
- **THEN** `GET .../export` streams valid `.docx`/`.xlsx` bytes with matching `X-Collab-Rev` and `X-Collab-Sha256` headers, and rollback restores the snapshot state while advancing `rev`

### Requirement: Authenticated Same-Origin Collaborative Viewer Proxy and WSS Channel
The platform SHALL serve `/services/platform/collab/view/{collab_id}` and its companion WebSocket channel exclusively after verifying the logged-in browser user is present in the room ACL (returning HTTP `403` otherwise), and SHALL inject trusted server-side real-name identity, role, and lock headers into the internal `univer-collab` sync engine.

#### Scenario: Unauthorized user attempts to open or connect to a collaborative room
- **WHEN** a logged-in user not listed in `collab_acl` requests `/services/platform/collab/view/{collab_id}` or opens its WebSocket endpoint
- **THEN** the platform rejects both HTTP and WebSocket connections with `403` without forwarding traffic to `univer-collab`
