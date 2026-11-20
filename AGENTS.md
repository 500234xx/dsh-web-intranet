# dsh-web-intranet

## Workflow

Development in this repo follows the Matt Pocock flow: the maintainer is interviewed (`/grill-me`, `/grill-with-docs`) until shared understanding, `/to-spec` publishes a spec as a GitHub issue for maintainer sign-off, `/to-tickets` slices it into vertical-slice tickets, `/implement` builds ticket by ticket with TDD at agreed seams, and `/code-review` reviews the diff. Code lands on a branch as a PR; an external superagent (DeepSeek Harness) reviews PRs, and review comments are addressed until clean. Nothing merges without the maintainer.

## Agent skills

### Issue tracker

Issues and specs live as GitHub issues on this repo. See `docs/agents/issue-tracker.md`.

### Review

PR review and pre-delivery self-review share one bar in `docs/agents/review.md`: spec coverage, coding standards, and a real-browser product walkthrough of every UI/interaction change with screenshots.

### Triage labels

Canonical five-role vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`. Naming for services, roles, env vars, tables, ticket ids and docs layout follows `docs/agents/naming.md`.

### Architecture docs

`docs/architecture.md` carries the four architecture views — 业务架构、应用架构、数据架构、技术架构 — as mermaid diagrams. Any structural change (new service, data store, network boundary, responsibility move) updates the affected views in the same change; the four views are the standing table of contents for architecture docs.
