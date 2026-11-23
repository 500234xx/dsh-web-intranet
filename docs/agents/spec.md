# 行为规格（specs）演进规则

规格是**仓内的活文档**，不是工单。`docs/specs/<能力域>.md` 是该能力域当前行为的唯一权威表述，随代码同步演进：底座能力域 = `docs/specs/platform.md`，场景能力域在各自场景仓（督办 = `dsh-supervision/docs/specs/supervision.md`）。

## 生命周期

- **演进**：任何改动 observable 行为的提交，在同一个提交里更新受影响的 `docs/specs/` 文件并追加修订记录行。规格描述的是**已合并的现实**，不是愿望。
- **拍板**：边界不清的改动先走 `grilling` + `domain-modeling` 对齐，结论落入规格或 `docs/adr/` 后再写码，禁止仅凭对话记忆裸改。
- **退役**：砍掉的能力在规格正文整段删除（不留「Deprecated」占位假话），重大取舍的理由留在 `docs/adr/`；修订记录行说明去向，不悄悄改写历史。

## 与工单的关系

GitHub issues 只承载变更提案、票据与分诊（见 `issue-tracker.md`）；规格文件是**定稿结果**。历史 spec 票（#78 及更早）只作存档，其定稿内容已陆续蒸馏进 `docs/specs/`。

## 约定

- 一个能力域一个文件，不按票拆分。
- 词汇表归 `GLOSSARY.md`，不在规格里重复抄写；耐用理由归 `docs/adr/`。
- 规格只记行为契约与联动关系，实现细节归 `docs/agents/customization.md` 与代码注释。
