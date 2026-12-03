# 平台 V3 生产收敛与底座全面升级执行单

- 状态：`active`
- 关联决策：[ADR 0008](../../adr/0008-production-v3-native-bundle-gateway-and-fast-boot.md)、[platform.md](../../specs/platform.md)

## 目标

在不触碰离线镜像大包导出的前提下，将 `dsh-web-intranet` 底座一步到位升级至满足 `5 × 16C/32G (x86_64)` 生产落位、秒级容器启动、公文字体与 Univer 稳定渲染、透明模型与服务路由池、ISC CAS 3.0 正规闭环、100% 原生 DSH 制品契约（含导包兼容性测试台）及极简四板块 `/ops` 的可用好用状态。

## 任务清单（稳定编号）

- [x] **T1**：落档唯一事实文档（`ADR 0008`、`GLOSSARY.md`、`docs/specs/platform.md`、`docs/architecture.md`、`docs/deployment.md`、`docs/plugins.md`、`docs/agents/customization.md`、`docs/scenario-onboarding.md`，含 Scalar 服务中心、`/api/open/v1/agent/*` 智能体对话接口与全仓反造轮子选型契约）。
- [x] **T2**：全栈 `31081/31082` + `32101~32499` 确定性端口池、可配 Header 多节点模型路由池（`dsh-default/dsh-fast/dsh-vl`）、纯透传组件服务池（`/api/open/v1/<service>/*`）及托管服务自动分库 `DSH_APP_DB_URL`；增补 `/api/open/v1/agent/*` 原生智能体对话接口与离线内置 Scalar 服务中心（`/services/platform/api-docs`）。
- [x] **T3**：镜像预烘焙 `/opt/dsh-web/golden-profile` 秒级启动、清理 `chown -R` 与跨机 `15s` DNS 死等、热冷存储分离、`100MB` WS 帧上限、`:8889->:3080` Host/Origin 归一化及个人插件环境一键重置。
- [x] **T4**：国网公文四体开源字库 + `65-sgcc-doc-aliases.conf` + `/opt/dsh-fonts` 热挂载/`@font-face` 下发（清理手写 SFNT 二进制解析，改用系统 `fc-scan` 与标准映射）、Univer 超时放宽，以及老 `.doc/.xls/.ppt` 原件零篡改 PDF 保真预览与一键转新版入 Univer。
- [x] **T5**：ISC CAS 3.0 收口（删假 `oauth2`、补 `/isc_sso/logout`、多 Host 动态回调、`baseOrgId` 兜底、网页导入组织花名册 Excel、内置 `skill-sgcc-isc-jump`）+ 100% 原生 Bundle/Preset 解析（清零 `dsh.digitalEmployee` 与假 `.tgz`）+ 去联网 `preset-cordis` / `skill-dsh-intranet-spec` + 7 项导包离线兼容性测试器。
- [x] **T6**：极简四板块 `/ops`（数据看板 / 运营管控 / 运维监控［免 SSH 容器与实例日志 + 诊断包］/ 基础管控）重构、重编 `@dsh-web/ui` 与客户端插件、重生成 `.docx` 手册、五维代码洁净度审查、`verify.py fast` 全绿与 AOCI 对齐。
