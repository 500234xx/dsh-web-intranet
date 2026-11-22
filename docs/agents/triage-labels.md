# Triage Labels

The skills speak in terms of five canonical triage roles. This file maps those roles to the actual label strings used in this repo's issue tracker.

| Label in mattpocock/skills | Label in our tracker | Meaning                                  |
| -------------------------- | -------------------- | ---------------------------------------- |
| `needs-triage`             | `needs-triage`       | Maintainer needs to evaluate this issue  |
| `needs-info`               | `needs-info`         | Waiting on reporter for more information |
| `ready-for-agent`          | `ready-for-agent`    | Fully specified, ready for an AFK agent  |
| `ready-for-human`          | `ready-for-human`    | Requires human implementation            |
| `wontfix`                  | `wontfix`            | Will not be actioned                     |

When a skill mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Edit the "Label in our tracker" column to match whatever vocabulary you actually use.

## Area labels

Orthogonal to triage: `area/*` marks which layer/plugin a ticket or PR touches. A ticket keeps being one independently-verifiable change; `area/*` is a filtering dimension only — apply every label that materially applies.

| Label | Scope |
| ----- | ----- |
| `area/a-base` | A 底座层 |
| `area/p-platform` | P 平台层 |
| `area/s-supervision` | S 督办层（已随场景拆库迁至 dsh-supervision 仓库，本仓停用） |
| `area/k-knowledge` | K 知识库层 |
| `area/f-feature` | F 系列产品化功能 |
| `area/infra` | CI、部署、文档、流水线 |
| `area/dsh-plugin` | 涉及 dsh 插件本体的改动（在正文注明插件名） |

New plugins/layers get their own `area/*` label as they appear.
