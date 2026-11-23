# 命名约定

仓库命名一经收敛按本页执行；改名只认"名不副实"，不为风格改。

## 服务与路由

- 平台层服务叫 `platform`（身份/审计/实例治理/插件索引），
  场景服务用场景域英文小写单词（`supervision`）。路由一律
  `/services/<服务名>`，容器名 `dsh-web-<服务名>-<n>`。
- 内部支撑件直说其作用：`model-gateway`、`platform-db`、`litellm-db`、
  `verdaccio`、`mock-isc`（模拟替身统一 `mock-*` 前缀）。

## 身份与角色

- 内部角色名 = 组名契约，同一个词贯穿授权表、组名、hub 角色：
  `platform-admin`（平台管理员）。新增内部角色遵循 `<域>-admin`
  或领域名词，不另起第二套叫法。
- ISC 侧对象保持对方命名：`isc_*` 表、`iscAdCode` 等字段照搬手册，
  不自造别名。

## 环境变量

- 平台自有统一 `DSH_*` 前缀；`JUPYTERHUB_*` 是上游 JupyterHub 的。
- 按作用对象命名不按位置：`DSH_MODEL_*`（模型网关）、
  `DSH_PLATFORM_*`（platform 服务）、`DSH_SUPERVISION_*`（督办服务）、
  `DSH_ISC_*`（ISC 对接）。前缀必须指向变量描述的那个东西。

## 数据与契约

- 角色组：`platform-admin`（内部角色组，`/api/idp/user_groups`
  直吐组名，不做前缀翻译——圈选式翻译已随 F7 退役）。
- 表名按域带前缀：`isc_*` 同步落地、场景表随场景仓自管前缀
  （如 dsh-supervision 的 `sup_*`）；平台核心表裸名
  （`platform_user_roles`、`platform_config`、`action_log`）。

## 工程件

- 实例资产统一 `dsh-web-*` 前缀（容器/卷/网络/镜像）；上游
  `@deepseek-ai/dsh` 与其撞词是已知情况，产品正式定名后一次性批量换。
- 票据编号 `<域><号>`：A=底座早期、F=地基、P=平台、K=知识库（S=督办已随场景拆库迁至 dsh-supervision 仓库，本仓不再有 S 域票）
  G=底座收口、H=底座借鉴增强、C=工程可靠性（CI/e2e）、O=运营台成熟化、
  T=试用与交付件。新域先登记本表再开票。
- `docs/` 放产品文档；`docs/agents/` 放协作约定；`docs/tickets/`
  放票工件（裁剪清单、容量报告等随票产生的材料）。
