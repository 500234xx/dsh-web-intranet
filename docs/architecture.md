# 架构视图与页面联动全图（V3 生产定版）

内网多用户智能体与数字员工平台底座（`dsh-web-intranet`，「渝电光明」）的三层统一语义架构、全平台页面联动总表与 `5 × 16C/32G` 生产集群拓扑。行为契约以 [`docs/specs/platform.md`](specs/platform.md) 与 [`GLOSSARY.md`](../GLOSSARY.md) 为准，架构决策见 [`docs/adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md`](adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md)、[`docs/adr/0007-isc-cas-real-integration.md`](adr/0007-isc-cas-real-integration.md) 与 [`docs/adr/0008-production-v3-native-bundle-gateway-and-fast-boot.md`](adr/0008-production-v3-native-bundle-gateway-and-fast-boot.md)，上游定制边界见 [`docs/agents/customization.md`](agents/customization.md)。

## 〇、访问面分层（单一高端口入口 `31081`，分层不分权）

全部访问面共用唯一对外高端口入口（生产标准 `:31081` 及其 `/services/*`，另经同源路由免密暴露只读三合一内网软件源 `/pypi/simple/`、`/npm/` 与 `/artifacts/`），凭平台会话一次登录处处可达，**平台管理员 ≠ 业务应用管理员**：

| 层 | 访问面 | 管什么 |
| --- | --- | --- |
| L0 身份与准入 | ISC CAS 3.0 统一登录（`cas_direct` 直连 / `cas_sso` 跳登 + `/isc_sso/logout` 单点登出）+ 平台准入范围门禁 | 谁能进：四级组织树（WSDL 推送 + 网页花名册导入 + `baseOrgId` 自动兜底建组）+ 双模准入拦截（未获准入双层 `403` 零容器唤醒） |
| L1 平台 | 个人工作台 `/user/<名>/`（对话 / 资料库 / 工具箱）+ 服务中心 `/services/platform/api-docs`（OpenAPI 3.1 + Scalar）+ 运营管理台 `/services/platform/ops` + 开放网关 `/services/platform/api/open/v1/*` + 同源只读软件源 | 平台怎么跑：Golden Profile 秒级隔离实例（`32300~32499`）与常驻保活、正规智能体对话接口 `/api/open/v1/agent/*`、逻辑模型路由池、纯透传组件服务池、个人多级资料库 + 公文字库 + Univer 0.6.2、扩展包离线兼容性测试器、受控浏览器手登接管、极简四板块运维审计 |
| L2 业务 | 已授权原生业务应用（如「督办」「项目审计」，100% 原生 DSH Bundle 挂载侧栏，含随包原生 `Agent Preset` 数字员工联动） | 业务怎么转：纯实例内工具流或独立托管后端容器（`32200~32299`，自动分库 `DSH_APP_DB_URL`）承载场景业务流转 |

---

## 一、双面视角与极简页面联动总表

```mermaid
flowchart LR
    subgraph ADMIN["管理面 —— 运营管理台 /services/platform/ops（国网风格极简四大板块）"]
        O1["1. 数据看板<br/>核心指标卡 + 统一使用统计表(按类型/单位/时间筛选排序)"]
        O2["2. 运营管控<br/>① 应用与数字员工(含待审批筛选)<br/>② 工具箱与组件服务(含7项离线兼容性测试器)<br/>③ 模型路由配置(多节点模型池+自定义Headers)"]
        O3["3. 运维监控<br/>① 链路诊断与免SSH容器/实例日志查看器(含诊断包与插件重置)<br/>② 安全围栏策略(双模出站0秒切换)<br/>③ 统一运行与审计日志(单大表筛选+会话图文回放)"]
        O4["4. 基础管控<br/>① 组织、用户与实例配额(含网页导入花名册Excel)<br/>② 离线软件源与逻辑备份导出"]
    end
    subgraph USER["员工面 —— 个人 DSH 工作台 /user/&lt;账号&gt;/（四大一级导航 · Golden Profile 秒启）"]
        W1["1. 对话（通用助手 + 原生数字员工席位 + 去联网扩展开发助手按需开）<br/>上方范围/引用条带 · 底栏 上传文件/资料库/网页操作/技能与工具"]
        W2["2. 资料库（1:1 映射 /home/dsh/工作空间 · 按专员实建目录）<br/>现代办公件走去水印 Univer 0.6.2 预览即编辑 · 旧 .doc/.xls/.ppt 原件零篡改 PDF 预览+一键转新版"]
        W3["3. 工具箱<br/>能力广场(数字员工 | 技能与工具 | 功能插件 | 内网软件源) + 服务中心(Scalar 接口手册) + 我的工坊(含导包自测)"]
        W4["4. 已授权业务应用（如：督办 / 审计）<br/>原生 DSH Bundle 挂载 + 同名专员文件夹与开放网关互通"]
        W5["个人设置弹窗（dsh-web-nav）<br/>账户(工号+岗位+重置插件环境+登出) / 偏好设置(浅深色+可视化卡片)"]
    end
    O4 -.->|"准入拦截 / 花名册同步 / 常驻保活"| USER
    O2 -.->|"兼容性预检入库 / 组织授权 / 模型与服务池路由"| W1 & W3 & W4
    O3 -.->|"双模出站0秒切换 / 免SSH看日志与环境自愈"| USER
    W1 & W2 & W3 & W4 -.->|"登录管理 + 会话轨迹 + 组件调用 + 容器异常统一入账"| O3 & O1
```

---

## 二、五子栈解耦集群、`31081+` 端口矩阵与 `5 × 16C/32G` 生产落位拓扑

```mermaid
flowchart TB
    ELB["统一入口负载均衡 ELB (:31081 正式主口 / :31082 灰度备口 · 开启 WebSocket)"]

    subgraph CTRL1["控制与存储主节点 (CCE01 · 16C/32G · 挂载 2TB 云块盘 /data)"]
        HUB["hub :31081 对外 / :32101 内网 API<br/>CAS 3.0 认证 · 多节点最少负载派单"]
        PLAT["platform :32102<br/>极简四板块 /ops · 兼容性测试台 · /api/open/v1/* 纯透传与公共网关"]
        MGW["model-gateway :32104<br/>逻辑模型路由池 (dsh-default/fast/vl · 自定义 URL+Headers)"]
        EGP["egress-proxy :32103"]
        MIR["pypi :32105/:32106 + verdaccio :32107"]
        PG[("platform-db PostgreSQL 16<br/>本地块盘 /data/pgdata 直写 + 定时备份")]
    end

    subgraph CTRL2["公共文档引擎与托管组件服务节点 (CCE02 · 16C/32G)"]
        DOCS["doc-service 双副本 :32110, :32111<br/>LibreOffice + 公文四体字库 + 7z RAR"]
        APPS["guardian 托管组件服务池 :32200~32299<br/>dsh-app-supervision 等 (自动分库 DSH_APP_DB_URL)"]
    end

    subgraph WORKERS["员工隔离实例专职计算池 DSH_DOCKER_HOSTS (CCE03 ~ CCE05 · 3×16C/32G)"]
        WPOOL["dsh-web-&lt;user&gt; 容器池 (宿主端口池 :32300~32499 · 守护口 :32376)<br/>本地高速盘：/opt/dsh-web/golden-profile (零 pnpm 秒启) + 浏览器运行锁<br/>NFSv4 挂载：/home/dsh/工作空间 + 轻量会话状态 + /opt/dsh-fonts 只读字库"]
    end

    subgraph EXT["外部算力与企业基础设施"]
        ISC["重庆 ISC CAS 3.0 / WSDL 同步源"]
        GPU["省公司人工智能平台 / 原生 GPU 推理集群<br/>(主力大模型 / VL 视觉 / MinerU OCR / 语音)"]
    end

    ELB --> HUB
    HUB --> PLAT & MIR & WPOOL
    PLAT --> PG & MIR & MGW & DOCS & APPS & GPU
    MGW --> GPU
    HUB & PLAT --> ISC
    WPOOL --> MGW & PLAT & EGP & MIR & APPS
```

---

## 三、技术架构与网安合规边界

1. **100% 原生 DSH 制品与导包兼容性硬门禁**：清退私有 `dsh.digitalEmployee` 与假 `.tgz`，所有插件/应用包统一经 7 项内存沙箱兼容性预检通过后入库，原生 `Agent Preset` 自动归入唯一数字员工表且保留专属工具树。
2. **Golden Profile 秒级启动与热冷存储防锁死**：数据库 `pgdata` 走块存储本地直写，容器 `node_modules` 与 Chromium 运行锁走节点本地盘，仅个人工作空间与轻量会话配置走内网 NFSv4，兼顾 `< 3~5s` 启动速度与跨节点无损漂移。
3. **公文字体保真与原始证据零篡改**：容器内置开源公文四体 + 西文等宽字库并支持 `/opt/dsh-fonts` 热挂载正版字库；老旧 `.doc/.xls/.ppt` 默认走 PDF 只读保真预览，显式点击方生成新版 `.docx/.xlsx/.pptx` 进 Univer 编辑。
4. **零业务口令留存、双层 `403` 准入与受控浏览器手登**：未获准入账号零容器唤醒；平台与数据库不留存任何用户业务密码；受控浏览器硬阻断反控 `/ops` 与 `/hub/admin`。
