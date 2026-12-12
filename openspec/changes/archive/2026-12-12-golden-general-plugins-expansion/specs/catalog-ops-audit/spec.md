# Spec Delta: catalog-ops-audit

## ADDED Requirements

### Requirement: Twenty-Five Orthogonal Offline Plugins and Six-Dimension Collision Gate
The platform SHALL treat `deploy/plugins-manifest.json` as the single source of truth for its 25 pure-offline plugins (24 default-enabled + 1 on-demand safety guard `dsh-mask`), SHALL enforce `P-CHECK-1` through `P-CHECK-6`, and SHALL block bundles smuggling duplicate office engines (`superdoc`, `@onlyoffice/*`, `@fortune-sheet/*`, `luckysheet`).

#### Scenario: New user launches a fresh workspace from Golden Profile
- **WHEN** an authorized user boots their isolated instance for the first time
- **THEN** all 24 default-enabled orthogonal general plugins (including `dsh-ppt`, `@jeffreylong/dsh-mindmap`, `dsh-todo-checklist`, `dsh-sgcc-sso-auth`, `gongwen-skill`, and `meow-memory`) are active immediately offline while `dsh-mask` remains opt-in in the toolbox
