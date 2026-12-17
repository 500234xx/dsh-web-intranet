# Catalog, Ops Console & Audit Delta Specification

## MODIFIED Requirements

### Requirement: Dynamic Ops Configuration for Collaboration and Multi-Token Knowledge Retrieval
The platform SHALL provide `协同与知识检索` under `/ops → 服务与模型` persisted in `platform_config` with immediate runtime effect, letting administrators manage 1..N platform-hosted SGCC KB Bearer tokens with per-token `access_mode` (`all` public or `assigned` user/department ACL, encrypted at rest and masked in API responses), optional built-in demo regulations mode, nighttime L0/L1/L2 index window, LLM tier, concurrency, `rerank_score`, and manual scan using structured tables and `?` help popovers.

#### Scenario: Administrator configures multiple public KB tokens and tests connectivity
- **WHEN** a `platform-admin` saves 1..N public SGCC KB tokens (or enables demo regulations mode), tests connectivity, and triggers an incremental local index scan in `/ops`
- **THEN** tokens persist masked in `platform_config`, auto-discovered public spaces become immediately searchable alongside employee personal tokens, and audit logs record the change

#### Scenario: Administrator configures an assigned scene KB token or approves a preset with personal KB spaces
- **WHEN** a `platform-admin` creates an `assigned` platform KB token scoped to specific users/departments in `/ops`, or approves a workshop digital employee submitted with personal KB spaces
- **THEN** the token is encrypted and stored in the platform hosted token pool without exposing plaintext secrets, authorized employees access the bound spaces immediately with zero personal token configuration, and unauthorized users cannot see or search those spaces

## ADDED Requirements

### Requirement: Windows GBK Skill Archive Decoding and Corrupted Filename Fail-Loud Guard
`parse_uploaded_skill_archive()` SHALL automatically decode non-UTF-8 (`flag_bits & 0x800 == 0`) Chinese filenames inside uploaded `.zip` skill packages via `utf-8 -> gb18030 -> cp936` fallback and SHALL fail loudly with an explicit Chinese error when an archive contains pre-corrupted `U+FFFD` replacement characters in filenames.

#### Scenario: Uploading a Windows-zipped Chinese skill package or a corrupted-filename archive
- **WHEN** an employee uploads a `.zip` skill package compressed with Windows GBK filenames or one whose filenames contain `U+FFFD` replacement characters
- **THEN** valid GBK Chinese filenames decode cleanly to UTF-8 matching `SKILL.md` paths, while pre-corrupted `U+FFFD` filenames are rejected immediately with an actionable Chinese error message
