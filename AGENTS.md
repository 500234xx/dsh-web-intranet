# dsh-web-intranet

## Workflow

通用协作流程（阶段、技能、迭代规则）见全局 `~/.codex/guides/agent-dev-workflow.md`。本仓库的角色绑定：

- **开发**：本地 Devin。
- **审查**：本地 Devin（`/code-review`，按 `docs/agents/review.md` 契约以「必须改 / 建议改 / 没问题」三组在 PR 评论交付结论；修完复审直到意见清零）。外部 dsh-superagent 审查实验暂停，恢复时改回本行。
- **实现取向**：开发与审查都遵守 `docs/agents/engineering.md`（不过度防御、复用现有实现、不加需求外复杂度）。
- **合并**：PR 依次叠在前一票分支上；全部票完成、维护者试用通过后按序并入 `main`。

## Agent skills

### Issue tracker

Issues and tickets live as GitHub issues on this repo. See `docs/agents/issue-tracker.md`.

### Specs

Living specs are repo files under `docs/specs/`, published and evolved via PR. See `docs/agents/spec.md`.

### Triage labels

Canonical five-role vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.
