# 行为规格（specs）演进规则（OpenSpec + GitHub 原生模式）

规格是**仓内的活文档**，不是工单。本仓采用成熟的 **OpenSpec（`@fission-ai/openspec`）** 管理底座活规格与增量变更，下游配合已装 **Matt Pocock 技能集**（`grilling`、`domain-modeling`、`tdd`、`diagnosing-bugs`、`code-review`、`pr`）与仓内 7 重门禁：

- **权威活规格**：`openspec/specs/<能力域>/spec.md`（7 大底座能力域，随代码归档同步演进）；`docs/specs/platform.md` 作为总览索引与历史修订台账。业务场景规格仍归各自独立场景仓（如督办仓、审计仓）。
- **增量变更单**：`openspec/changes/<change-name>/` 承载一次具体需求的 `proposal.md`、增量 `specs/`、`design.md` 与 `tasks.md`；验证通过后执行 `/openspec-archive-change` 合入 `openspec/specs/` 并永久归档至 `openspec/changes/archive/<YYYY-MM-DD>-<change-name>/`。
- **仓库级护栏配置**：`openspec/config.yaml` 固化了纯底座边界、6 条不变式、ADR 0006 退役黑名单与升级零数据破坏护栏。

## 标准迭代生命周期（与 GitHub 无缝衔接）

1. **立项（可选 Issue）**：中大型需求或团队协作可在 GitHub 创建 Issue（使用 `.github/ISSUE_TEMPLATE/` 或 `gh issue create`），单人快改可直接立项并在 `proposal.md` 标注 `N/A（维护者直派）`。
2. **对齐拍板**：存在多解或交互边界不清时，先用 `grilling` + `domain-modeling` 对齐；涉及不可逆架构取舍时补充 `docs/adr/`。
3. **提案拆解**：运行 `/openspec-propose` 生成 `openspec/changes/<name>/{proposal.md,specs/,design.md,tasks.md}`，增量规格严格采用 `ADDED / MODIFIED / REMOVED / RENAMED Requirements`、`SHALL/MUST` 与 `Scenario (WHEN/THEN)`。
4. **实现与自检**：运行 `/openspec-apply-change` 逐项实现（复杂逻辑走 `tdd`，疑难排障走 `diagnosing-bugs`），完成后执行 `code-review` 与 `python tools/verify.py fast --strict`（含 `R8` OpenSpec 强校验）。
5. **实机验证与归档**：涉及前端/网关/运行栈的改动在外网测试环境实机核验后，运行 `/openspec-archive-change` 自动合入主规格并归档，同时在 `docs/specs/platform.md` 修订记录表与 `CHANGELOG.md` 追加一行。
6. **GitHub CI 与发版**：PR（`.github/pull_request_template.md`）或推送 `main` 触发 `.github/workflows/ci.yml`（全量严格门禁 + PG16 迁移 + `openspec validate --strict`）；纯文档/规格推送会被 `offline-packages.yml` 自动跳过零算力浪费；正式发版执行 `python tools/release.py <X.Y.Z> --publish` 打 Tag 并发布 GitHub Release 与全套离线包。

## 约定

- 词汇表归 `GLOSSARY.md`，不在规格里重复抄写；重大取舍理由归 `docs/adr/`；实现细节归 `docs/agents/customization.md` 与代码注释。
- 砍掉的能力通过 OpenSpec `REMOVED Requirements` 从主规格彻底删除（不留「Deprecated」占位假话），重大取舍留痕在 `docs/adr/` 与修订记录。
- 规格中严禁出现个人本机路径、内网真实密钥或未加退役说明的已废除旧口径（由 `tools/repo-check.py` `R1/R2/R3/R8` 在 CI 中硬拦截）。
