# dsh-web-intranet

## Workflow

通用协作流程（阶段、技能、迭代规则）见全局 `~/.codex/guides/agent-dev-workflow.md`。不绑定具体执行方——任何 agent 进本仓库都按同一套角色规则执行：

- **开发**：认领 `ready-for-agent` 票，一票一分支开 PR，按审查意见迭代到清零。
- **审查**：按 `docs/agents/review.md` 契约以「必须改 / 建议改 / 没问题」三组在 PR 评论交付结论；修完复审直到意见清零。
- **审查独立性**：默认审查方不得是写下被审代码的同一 agent/会话；当前平台底座阶段维护者允许开发方自查（`/code-review`），恢复默认时删除本句。
- **实现取向**：开发与审查都遵守 `docs/agents/engineering.md`（不过度防御、复用现有实现、不加需求外复杂度）。
- **合并**：PR 依次叠在前一票分支上；全部票完成、维护者试用通过后按序并入 `main`。

## Agent skills

### Issue tracker

Issues and tickets live as GitHub issues on this repo. See `docs/agents/issue-tracker.md`.

### Specs

Living specs are repo files under `docs/specs/`, published and evolved via PR. See `docs/agents/spec.md`.

### Review

PR review and pre-delivery self-review share one bar in `docs/agents/review.md`: spec coverage, coding standards, and a real-browser product walkthrough of every UI/interaction change with screenshots.

### Triage labels

Canonical five-role vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`. Naming for services, roles, env vars, tables, ticket ids and docs layout follows `docs/agents/naming.md`.

### Architecture docs

`docs/architecture.md` carries the four architecture views — 业务架构、应用架构、数据架构、技术架构 — as mermaid diagrams. Any structural change (new service, data store, network boundary, responsibility move) updates the affected views in the same change; the four views are the standing table of contents for architecture docs.
