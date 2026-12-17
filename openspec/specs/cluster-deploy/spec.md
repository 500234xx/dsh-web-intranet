# Cluster & Deployment Specification

## Purpose

定义全栈动态可配高端口矩阵、`5 × 16C/32G` 五子栈生产集群拓扑、双入口脱敏部署实况快照，以及热更与版本升级零数据破坏四重护栏契约。

## Requirements

### Requirement: Configurable High-Port Matrix and Five-Stack Production Topology
The platform SHALL default external entry to `31081` (with `31082` canary reserve) and internal ports to `32101~32499`, SHALL allow full dynamic remapping via `deploy/.env` (such as migrating to a `28xxx` block on shared CCE/K8s clusters to avoid `30000~32767` NodePorts), SHALL support the 5-node decoupled topology with `guardian` supervision and `OUTPUT DROP` isolation, and SHALL verify dynamic ports and `KUBE-NODEPORTS` collisions in `./dshctl.sh doctor`.

#### Scenario: Deploying on a shared K8s/CCE cluster where 31081 is occupied
- **WHEN** an operator remaps `deploy/.env` ports to `28081` and `28101~28499` and runs `./dshctl.sh doctor`
- **THEN** `doctor` validates the configured port block, scans `KUBE-NODEPORTS` / `iptables` for collisions, and reports zero conflicts

### Requirement: Dual-Entry Sanitized Deployment Snapshot
The platform SHALL produce identical sanitized Markdown/JSON deployment snapshots via both `/ops → 运维与安全` (`GET /api/admin/deployment/snapshot`, also embedded inside `/api/admin/diagnostics/bundle`) and `./dshctl.sh snapshot` (`deploy/snapshot-tool.py`), covering topology, ports, K8s NodePort scans, model pools, HTTP services/9 capability slots, persistent volumes, and errors while emitting zero plaintext secrets or employee PII and logging `deployment_snapshot_export`.

#### Scenario: Exporting a deployment snapshot for offline troubleshooting
- **WHEN** an operator exports the snapshot via `/ops → 运维与安全` or runs `./dshctl.sh snapshot` on the control node
- **THEN** the output captures complete topology, port, model/service wiring, and volume inventory while redacting all secrets, tokens, passwords, and employee PII

### Requirement: Install Script Zero-Data-Loss Upgrade Guardrails
`deploy/offline/install.sh` SHALL detect existing database or persistent Docker volumes and Fail-Loud abort if legacy `deploy/.env` is missing instead of regenerating random secrets, and SHALL support `UPGRADE_FROM=<old_dir>` to inherit `.env` and `tls/`, preserve `COMPOSE_PROFILES`, and automatically capture a pre-upgrade `.env` and logical database backup.

#### Scenario: Operator runs install.sh on a host with existing database volumes but missing .env
- **WHEN** `bash install.sh` executes in a freshly unpacked directory on a host with existing PostgreSQL volumes without copying `.env` or setting `UPGRADE_FROM`
- **THEN** `install.sh` refuses to generate fresh random secrets, exits non-zero with recovery instructions, and leaves existing volumes intact

### Requirement: Full Platform, Managed App Volume, and NFS Metadata Backup
`deploy/migration-tool.py` SHALL export and restore all 26 core platform tables alongside every managed business application Docker volume (`dsh-app-data-*`) and cross-node NFS `DSH_USER_DATA_ROOT` metadata in `manifest.json`, while `offline-packages.yml` and `tools/release.py` SHALL publish deterministic SHA-256 verified offline bundles and GitHub Releases.

#### Scenario: Exporting and restoring managed business application volumes
- **WHEN** an operator runs `./dshctl.sh export` and `./dshctl.sh import` across an upgrade or migration
- **THEN** all core tables and every `dsh-app-data-*` managed application volume restore intact with `DSH_USER_DATA_ROOT` metadata verification

### Requirement: Core Stack Univer-Collab Service and Shared Storage Backup Integration
The platform SHALL include the internal `univer-collab` service in `deploy/stacks/04-core/compose.yml` and `deploy/docker-compose.yml` with persistent volumes (`univer-collab-data`, `dsh-shared-library`), SHALL package `dsh-web-univer-collab:local` in `core`/`control`/`all` offline bundles, and SHALL back up and restore all new collaboration/sharing tables and volumes in `deploy/migration-tool.py`.

#### Scenario: Offline core bundle packaging and logical backup
- **WHEN** an operator builds the `core` offline bundle or executes `./dshctl.sh export` and `./dshctl.sh import`
- **THEN** the `dsh-web-univer-collab:local` image, new collaboration/share tables, and persistent volumes are packaged, backed up, and restored without touching existing user NFS data

### Requirement: Elastic Pause Pool 0-Swap Guardrail and Live /ops Container Config
The elastic pause pool SHALL default `DSH_PAUSE_HARD_STOP_SECONDS` to `14400` (4 hours; `0` disables) for 0-Swap Worker memory reclamation. All pause-pool and prewarm parameters SHALL be live-configurable in `/ops → 人员与权限 → 实例运行配额` (`GET/POST /api/admin/runtime-quotas`) and hot-reloaded by `platform`, `hub`, and `guardian` without restarting Hub; disabling `pause_enabled` in `/ops` SHALL auto-unpause paused containers on the next cycle.

#### Scenario: 0-Swap Worker node holds idle paused containers past hard-stop threshold
- **WHEN** a non-keep-alive container remains paused for longer than `DSH_PAUSE_HARD_STOP_SECONDS` (default 4 hours) or the `/ops` `pause_hard_stop_minutes` override
- **THEN** `guardian` gracefully unpauses and stops the container via Hub API to release its anonymous heap memory while preserving all user workspace and persisted state files

#### Scenario: Operator adjusts container pause-pool and prewarm parameters live in /ops
- **WHEN** a platform admin modifies `pause_enabled`, `pause_idle_minutes`, `pause_hard_stop_minutes`, `pause_min_free_mem_pct`, `pause_max_paused`, `prewarm_enabled`, `prewarm_max_instances`, or `prewarm_max_per_worker` in `/ops → 人员与权限 → 实例运行配额` and saves
- **THEN** `platform` persists and audits the updated policy and `guardian`/`hub` pick up the new thresholds automatically within 15 seconds without restarting Hub (and immediately unpause paused containers if `pause_enabled` is switched off)

### Requirement: Four Role-Separated Manuals, Pre-Bundled Showcase Triads, and Generic Offline Preload
The platform SHALL maintain four role-separated `.md` + `.docx` manuals (`user-manual`, `admin-manual`, `scenario-onboarding`, `deployment`), SHALL ship pre-bundled showcase media (MP4/PDF/PNG) for every built-in catalog item via `/api/catalog-media/builtin/*` without overwriting admin uploads, and SHALL provide generic idempotent `deploy/preload-tool.py` (`./dshctl.sh preload` / `install.sh`) for drop-in `apps/`, `skills/`, `mcps/`, `presets/`, and `services/` bundles.

#### Scenario: Fresh deployment or upgrade loads built-in showcase media and optional drop-in preload bundles
- **WHEN** an operator deploys or upgrades the platform and optionally places standard scenario bundles under `preload/`
- **THEN** every built-in catalog item automatically displays its pre-bundled video, PDF manual, and screenshots (preserving any custom admin-uploaded media), and `preload-tool.py` idempotently imports drop-in apps, skills, MCPs, presets, and services via standard admin APIs with `${ENV_VAR}` secret substitution
