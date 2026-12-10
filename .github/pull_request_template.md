## 关联票据与 OpenSpec 变更单

- Closes #<issue>（无关联票时写 `N/A（维护者直派）`）
- OpenSpec 变更单：`openspec/changes/<name>/`（已归档写 `openspec/changes/archive/<YYYY-MM-DD>-<name>/`；单文件极小修复写 `N/A`）

## 改动摘要

- <核心改动 1>
- <核心改动 2>

## 提交前自检（6 项必勾）

- [ ] 已执行 `python tools/verify.py fast --strict`（含 `R1–R8` 与 `openspec validate --all --strict`）且 **0 FAILED**，并在下方贴出原始输出摘要
- [ ] 如改动可见行为或契约，已通过 OpenSpec 增量规格同步至 `openspec/specs/<domain>/spec.md` 并更新 `docs/specs/platform.md` 修订记录、相关唯一事实文档及 `CHANGELOG.md`
- [ ] 如涉及数据库模型变更，已补充 Alembic 迁移并验证 `upgrade -> downgrade -> upgrade` 闭环，且未破坏存量数据/持久卷/密钥
- [ ] 已对照 `docs/agents/review.md` 完成五维代码洁净度自检（无补丁债、无死代码、无个人路径、无私密信息、未修改 `node_modules`）
- [ ] 如涉及前端、网关或运行栈改动，已在外网测试环境完成实机验证（或在下文明示暂缓原因）
- [ ] 已在下文明示本次**未验证边界**（不以单测或 `mock-isc` 冒充真环境通过）

## `python tools/verify.py fast --strict` 原始输出摘要

```text
<粘贴命令原始汇总输出>
```

## 未验证边界声明

- <例如：未在真实 ISC_SSO / 跨物理机五子栈 / 真浏览器环境实测>
