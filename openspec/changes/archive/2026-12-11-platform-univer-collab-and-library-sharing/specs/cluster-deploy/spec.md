# Spec Delta: cluster-deploy

## ADDED Requirements

### Requirement: Core Stack Univer-Collab Service and Shared Storage Backup Integration
The platform SHALL include the internal `univer-collab` service in `deploy/stacks/04-core/compose.yml` and `deploy/docker-compose.yml` with persistent volumes (`univer-collab-data`, `dsh-shared-library`), SHALL package `dsh-web-univer-collab:local` in `core`/`control`/`all` offline bundles, and SHALL back up and restore all new collaboration/sharing tables and volumes in `deploy/migration-tool.py`.

#### Scenario: Offline core bundle packaging and logical backup
- **WHEN** an operator builds the `core` offline bundle or executes `./dshctl.sh export` and `./dshctl.sh import`
- **THEN** the `dsh-web-univer-collab:local` image, new collaboration/share tables, and persistent volumes are packaged, backed up, and restored without touching existing user NFS data
