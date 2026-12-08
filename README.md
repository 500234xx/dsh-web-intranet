# dsh-web-intranet

内网多用户智能体与数字员工平台底座（「渝电小信」）：统一身份（ISC_SSO）、以用户为中心的极简人员与 Excel 授权、每用户独立隔离 DSH 实例（Golden Profile 秒级拉起、热实例预热池、常驻保活与自动化唤醒）、极速（默认关思考+原生 PTC 并发）/思考两档模型路由池与 System-One 快速决策网关、个人多级层级资料库（7 天防误删回收站 + 去水印 `dsh-univer-office@0.6.2` + `OFDRW` `.ofd` 原生解析 + 49 款真字库）、工具箱旁路视频/手册展陈与 14 款纯离线插件、受控浏览器（登录页暂停手登）、五子栈解耦集群编排及管理员原生轨迹只读巡检审计。**本仓严守纯底座边界**，业务场景（如平级仓库 `../dsh-supervision`、`../dsh-audit-plugin`）一律一场景一独立仓，经底座标准机制挂载。

## 底座阶段里程碑与验收基线

| 阶段 | 里程碑内容 | 架构基线 / 关键落点 | 状态 |
| --- | --- | --- | --- |
| M1 地基与单源访问面 | ISC 四级组织同步、单域名分层访问面、工具箱目录模型 | [ADR 0001](docs/adr/0001-toolbox-catalog-and-user-declarations.md) / [ADR 0002](docs/adr/0002-access-faces-single-origin.md) | 已落地 |
| M2 平台 2.0 与青衡视觉 | 四大一级工作面、同构数字员工 Preset、青衡 `@dsh-web/ui` 与 `ui-lint` 门禁 | [ADR 0003](docs/adr/0003-digital-employees-library-and-egress-guard.md) / [ADR 0004](docs/adr/0004-qingheng-design-system.md) | 已落地 |
| M3 离线源与出站治理 | 三合一离线软件源（pip/npm/驱动）、双模 `egress-proxy` 0 秒热切、双模平台准入控制 | [docs/deployment.md](docs/deployment.md) / `deploy/stacks/02-mirrors/` | 已落地 |
| M4 纯底座收敛定版 | 纯个人多级资料库 + 去水印 `dsh-univer-office@0.6.2` + 10 款纯离线插件、零口令持久浏览器手登、常驻保活与 `ak-...` 唤醒、五子栈集群、Alembic `0032` 收敛 | [ADR 0006](docs/adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md) / `957e89c` | 已落地 |
| M5 轻量化工程治理 | `tools/verify.py` 分层门禁、PR 快检 + 真 PG16 迁移 CI、`tools/repo-check.py` 防漂移门禁、ADR 冻结与契约/发版验收体系 | [tools/repo-check.py](tools/repo-check.py) / [docs/plans/README.md](docs/plans/README.md) | 已落地 |

## 仍未验证与待联调清单（Honest Unverified Ledger）

> 凡未在真实目标环境完成实测的边界项均如实登记于此；禁止用单元测试或 `mock-isc` 替代真实生产环境验收结论。

**已核销**：
- 正式门户 `https://dsh.500234.cn` 的官方 ISC SSO 登录已于 `2026-12-05/06` 实机走查通过（仅核销登录，不含国网 SOAP 组织同步、单点注销、换号或准入 `403` 全链路）。
- 原 `U3`（真实 `postgres:16-alpine` Alembic `upgrade head → downgrade 0031 → upgrade head` 升降级往返演练）已于 `2026-12-06` 在 GitHub Actions `ci.yml`（`pg-migration`）及云端 Linux 环境 `python tools/verify.py pg` 实跑全绿核销。

| 编号 | 待验证项 | 当前替代验证手段 | 真实闭环条件 |
| --- | --- | --- | --- |
| U1 | **国网 SOAP 组织同步与真 ISC 注销/换号/403 全链路**（正式门户 ISC SSO 登录已核销，见上） | 联调容器 `mock-isc`、门户静态导入与单元测试 | 真实内网环境实测通过 |
| U2 | **多物理机跨节点五子栈集群部署**（`01-data ~ 05-worker` + `DSH_DOCKER_HOST`） | 单机聚合编排与 Compose 双配置校验 | 跨物理机分栈部署、远程 Worker 建容器并实测回连与恢复 |
| U4 | **Issue `#104` 试用环境一键复位脚本**（`needs-triage`） | 待与维护者对齐删表/保正式 ISC 数据边界后再编码 | 边界拍板落档后独立交付并实测 |

## 一键验证与运维速查

| 命令 | 耗时 | 说明 |
| --- | --- | --- |
| `python tools/verify.py fast` | `< 20s` | **日常必跑快检**：ruff / `ui-lint` / `repo-check` / `.sh` 语法 / Compose 双校验 / 单元与契约测试（CI 加 `--strict`） |
| `python tools/verify.py pg` | `~30s` | 临时起 `postgres:16-alpine` 容器，实跑真实 Alembic `upgrade head → downgrade 0031 → upgrade head` |
| `python tools/verify.py smoke` | `~5m` | 启动测试栈并执行 3 个核心底座 E2E 套件（25 条用例） |
| `python tools/verify.py e2e` | `~20m` | 启动测试栈并执行全量底座 E2E 回归（103 条用例；业务场景测试随独立场景仓） |
| `python tools/repo-check.py` | `< 2s` | 仓内文档防漂移与 `plugins-manifest.json` 同步 6 项巡检（加 `--strict` 将 `.docx` 提示升为错误） |
| `cd deploy && cp .env.example .env && ./dshctl.sh up data && ./dshctl.sh up core` | — | 五子栈跨节点集群分栈起停与部署（完整 5 节点命令见 `docs/deployment.md`） |
| `cd deploy && ./dshctl.sh export ./backups/mig.tar.gz` | — | 平滑数据导出（对应 `./dshctl.sh import ./backups/mig.tar.gz` 幂等导入） |

## 文档导航（唯一事实源）

- [GLOSSARY.md](GLOSSARY.md) — 底座与场景共用标准词汇表
- [docs/specs/platform.md](docs/specs/platform.md) — 平台目标态唯一权威行为规格
- [docs/adr/](docs/adr/) — 重大架构取舍记录（最新定版见 [ADR 0009](docs/adr/0009-xiaoxin-user-acl-system-one-ptc-and-native-trajectory.md)）
- [docs/architecture.md](docs/architecture.md) — 架构视图与全平台页面功能联动表
- [docs/agents/customization.md](docs/agents/customization.md) — 上游 `@deepseek-ai/dsh` 定制与版本升级维护账本
- [docs/deployment.md](docs/deployment.md) — 五子栈集群部署、一键自签 HTTPS、版本平滑数据迁移与真 ISC 切换手册
- [docs/manual.md](docs/manual.md) — 「渝电小信」人工智能平台底座系统功能与操作说明书（配套图文版 [docs/DSH平台操作手册.docx](docs/DSH平台操作手册.docx)）
- [docs/DSH平台快速上手与常见问答.md](docs/DSH平台快速上手与常见问答.md) — 平台 5 分钟快速上手速查卡与高频排障 FAQ（配套 [docs/DSH平台快速上手与常见问答.docx](docs/DSH平台快速上手与常见问答.docx)，与全员默认开启的内置技能 `skill-platform-help` 共享单一事实源）
- [docs/scenario-onboarding.md](docs/scenario-onboarding.md) — 场景接入与扩展开发规范手册（配套 [docs/DSH平台场景接入手册.docx](docs/DSH平台场景接入手册.docx)）
- [docs/plugins.md](docs/plugins.md) — 系统必须件预装机制与工具箱包结构
- [docs/plans/README.md](docs/plans/README.md) — 跨模块任务微型执行单约定与标准模板
- [docs/agents/engineering.md](docs/agents/engineering.md) / [docs/agents/review.md](docs/agents/review.md) — 工程铁律与交付审查规范
- [docs/tickets/](docs/tickets/) — 容量实测报告与早期裁剪清单
