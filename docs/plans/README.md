# 历史微型执行单归档（已由 OpenSpec 接管）

> **重要变更（2026-12-10）**：本仓库已全面采用成熟的 **OpenSpec（`openspec/`）** 管理需求提案、增量规格与变更归档。**今后所有新增跨模块需求、数据库迁移与多回合变更一律走 `/openspec-propose` → `openspec/changes/<name>/` → `/openspec-archive-change`（归档至 `openspec/changes/archive/`），本目录不再新建执行单。**

## 历史留存说明

- `docs/plans/archive/`：保留 OpenSpec 接入前已归档的历史执行单，供变更溯源查档（如 `2026-12-06-platform-v3-convergence.md`、`2026-12-06-post-v3-plugin-cleanup-and-stack-verify.md`）。
- `docs/plans/active/isc-cas-real-integration.md`：保留为 OpenSpec 接入前唯一存量内网真实 ISC-SSO（Apereo CAS 3.0）协议实测情报与剩余真机核销单（`T9–T10`，为 `tools/isc_probe.py` 引用依据）；真机验收核销后一并迁入 `docs/plans/archive/`。
