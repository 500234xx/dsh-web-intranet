## 关联票据与计划单

- Closes #<issue>
- 微型执行单（如适用）：`docs/plans/active/<slug>.md`

## 改动摘要

- <核心改动 1>
- <核心改动 2>

## 提交前自检（5 项必勾）

- [ ] 已执行 `python tools/verify.py fast` 且 **0 FAILED**，并在下方贴出原始输出摘要
- [ ] 已同步更新对应的唯一事实文档（`docs/specs/platform.md` / `GLOSSARY.md` / `docs/architecture.md` / `docs/deployment.md` / `docs/agents/customization.md`）或确认无行为/契约变更
- [ ] 如涉及数据库模型变更，已补充 Alembic 迁移并验证 `upgrade -> downgrade -> upgrade` 闭环
- [ ] 已对照 `docs/agents/review.md` 完成五维代码洁净度自检（无补丁债、无死代码、无个人路径、未修改 `node_modules`）
- [ ] 已在下文明示本次**未验证边界**（不以单测或 `mock-isc` 冒充真环境通过）

## `python tools/verify.py fast` 原始输出摘要

```text
<粘贴命令原始汇总输出>
```

## 未验证边界声明

- <例如：未在真实 ISC_SSO / 跨物理机五子栈 / 真浏览器环境实测>
