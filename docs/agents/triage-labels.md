# 分诊与模块标签

## 分诊状态标签（五选一）

| 标签 | 含义 |
| --- | --- |
| `needs-triage` | 待维护者评估范围与方案（如待设计的工程票） |
| `needs-info` | 待补充前置信息或外部条件 |
| `ready-for-agent` | 规格与边界已钉死，Agent 可直接认领实现 |
| `ready-for-human` | 需维护者本人操作或签核（如 Spec PR、外部申请单） |
| `wontfix` | 明确不做或迁出本仓 |

## 模块标签（`area/*`，仅限底座范畴）

| 标签 | 范围 |
| --- | --- |
| `area/a-base` | A 底座核心层（容器、网关、隔离、回收、恢复） |
| `area/p-platform` | P 平台公共能力（身份、角色、MCP 通道、审计） |
| `area/f-feature` | F 内网产品化能力（浏览器、工具箱机制） |
| `area/dsh-plugin` | 底座系统插件本体（`deploy/instance/plugins/dsh-web-*`） |
| `area/infra` | CI、部署、备份、复位脚本、文档与协作规范 |

*注：业务场景（如督办 `S` 域、知识库 `K` 域）已按「一场景一独立仓库」原则迁出，不在本仓使用。*
