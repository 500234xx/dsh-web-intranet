# Issue Tracker 约定（GitHub + OpenSpec）

本仓库使用 GitHub Issues 管理底座需求立项与缺陷票据，统一通过 `gh` CLI 或 `.github/ISSUE_TEMPLATE/` 操作。**活规格不发 Issue**，统一由 `openspec/specs/` 与 `openspec/changes/` 演进（见 `docs/agents/spec.md`）；**业务场景（督办、审计等）不在本仓开票**，归各自独立场景仓库管理。

## 常用操作

- **查看票据**：`gh issue view <n> --json number,title,body,labels,comments`
- **列出待办票**：`gh issue list --state open --json number,title,labels`
- **建票与 OpenSpec 追溯链**：`gh issue create --title "<域> ..." --body "..."`；对应 OpenSpec 提案 `openspec/changes/<name>/proposal.md` 头部标注 `GitHub Issue: #<n>`，实现 PR / 提交正文写 `Closes #<n>` 并附归档变更路径。
- **依赖关系（Blocking）**：使用 GitHub 原生依赖 `gh issue edit <child> --add-blocked-by <blocker>`；无未关闭阻塞项的 `ready-for-agent` 票方可认领。
- **关闭票据**：先 `gh issue comment <n> --body "<验证证据与归档变更路径>"`，再 `gh issue close <n>`（对已关闭票用 `close --comment` 会静默丢评论）。
- **外部 PR 分诊**：关闭（`PRs as a request surface: no`）。
