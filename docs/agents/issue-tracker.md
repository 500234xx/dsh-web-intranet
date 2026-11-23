# Issue Tracker 约定（GitHub）

本仓库使用 GitHub Issues 管理底座任务票据，统一通过 `gh` CLI 操作。**规格（Specs）不发 Issue**，作为活文档存放在 `docs/specs/`（见 `docs/agents/spec.md`）；**业务场景（督办、知识库等）不在本仓开票**，归各自独立场景仓库管理。

## 常用操作

- **查看票据**：`gh issue view <n> --json number,title,body,labels,comments`
- **列出待办票**：`gh issue list --state open --json number,title,labels`
- **建票与追溯链**：`gh issue create --title "<域><号> ..." --body "..."`；正文首行写 `Spec: #<spec-pr>`（或指向 `docs/specs/platform.md`），实现 PR 正文写 `Closes #<n>`。
- **依赖关系（Blocking）**：使用 GitHub 原生依赖 `gh issue edit <child> --add-blocked-by <blocker>`（旧版 `gh` 调 `repos/<owner>/<repo>/issues/<child>/dependencies/blocked_by`）；无未关闭阻塞项的 `ready-for-agent` 票方可认领。
- **关闭票据**：先 `gh issue comment <n> --body "<说明或证据>"`，再 `gh issue close <n>`（对已关闭票用 `close --comment` 会静默丢评论）。
- **外部 PR 分诊**：关闭（`PRs as a request surface: no`）。
