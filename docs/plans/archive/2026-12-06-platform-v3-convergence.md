# 平台 V3 生产收敛与底座全面升级执行单

- 状态：`done`
- 归档日期：`2026-12-06`
- 关联决策：[ADR 0008](../../adr/0008-production-v3-native-bundle-gateway-and-fast-boot.md)、[ADR 0009](../../adr/0009-xiaoxin-user-acl-system-one-ptc-and-native-trajectory.md)、[platform.md](../../specs/platform.md)

## 目标

在不触碰离线镜像大包导出的前提下，将 `dsh-web-intranet` 底座一步到位升级至满足 `5 × 16C/32G (x86_64)` 生产落位、秒级容器启动、公文字体与 Univer 稳定渲染、透明模型与服务路由池、ISC CAS 3.0 正规闭环、100% 原生 DSH 制品契约（含导包兼容性测试台）及极简四板块 `/ops` 的可用好用状态。

## 任务清单（稳定编号）

- [x] **T1**：落档唯一事实文档（`ADR 0008`、`GLOSSARY.md`、`docs/specs/platform.md`、`docs/architecture.md`、`docs/deployment.md`、`docs/plugins.md`、`docs/agents/customization.md`、`docs/scenario-onboarding.md`，含 Scalar 服务中心、`/api/open/v1/agent/*` 智能体对话接口与全仓反造轮子选型契约）。
- [x] **T2**：全栈 `31081/31082` + `32101~32499` 确定性端口池、可配 Header 多节点模型路由池（`dsh-default/dsh-fast/dsh-vl`）、纯透传组件服务池（`/api/open/v1/<service>/*`）及托管服务自动分库 `DSH_APP_DB_URL`；增补 `/api/open/v1/agent/*` 原生智能体对话接口与离线内置 Scalar 服务中心（`/services/platform/api-docs`）。
- [x] **T3**：镜像预烘焙 `/opt/dsh-web/golden-profile` 秒级启动、清理 `chown -R` 与跨机 `15s` DNS 死等、热冷存储分离、`100MB` WS 帧上限、`:8889->:3080` Host/Origin 归一化、热实例预拉起池及个人插件环境一键重置。
- [x] **T4**：国网公文 49 款真字库 + `65-sgcc-doc-aliases.conf` + `/opt/dsh-fonts` 热挂载/`@font-face` 下发、Univer 超时放宽，以及 `.ofd`/老 `.doc/.xls/.ppt` 免 PDFium 高清逐页预览与一键转新版入 Univer。
- [x] **T5**：ISC CAS 3.0 收口（补 `/isc_sso/logout`、多 Host 动态回调、`baseOrgId` 兜底、按人员与 Excel 一表授权、内置 `skill-sgcc-isc-jump`）+ 100% 原生 Bundle/Preset 解析 + 去联网 `preset-cordis` / `skill-dsh-intranet-spec` + 7 项导包离线兼容性测试器。
- [x] **T6**：极简四板块 `/ops` 重构、重编 `@dsh-web/ui` 与客户端插件、重生成 `.docx` 手册、五维代码洁净度审查、`verify.py fast` / `verify.py pg` 全绿与 AOCI 对齐。
