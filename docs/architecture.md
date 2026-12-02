# 架构视图与页面联动全图（收敛定版）

内网多用户智能体与数字员工平台底座（`dsh-web-intranet`，「渝电光明」）的五维架构图及全平台页面功能联动表。行为契约以 [`docs/specs/platform.md`](specs/platform.md) 与 [`GLOSSARY.md`](../GLOSSARY.md) 为准，架构取舍见 [`docs/adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md`](adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md)，上游插件定制边界见 [`docs/agents/customization.md`](agents/customization.md)。

## 〇、访问面分层（单一来源，分层不分权）

全部访问面共用唯一对外入口（Hub `:8000` 及其 `/services/*`，另经 `extra_routes` 同源免密暴露只读三合一内网软件源 `/pypi/simple/`、`/npm/` 与 `/artifacts/`），凭 `dsh-platform-session` 共用 Cookie 一次登录处处可达，**平台管理员 ≠ 业务应用管理员**：

| 层 | 访问面 | 管什么 |
| --- | --- | --- |
| L0 身份与准入 | 统一登录（ISC OAuth2；联调期模拟 ISC `:9100/admin`）+ 平台准入范围门禁 | 谁能进：四级组织树与实名账号源 + 双模准入拦截（`scoped` 组织子树+特批个人白名单 / `all` 全员开放，未获准入返回 `403` 中文受限页且绝不唤醒实例） |
| L1 平台 | 个人工作台 `/user/<名>/`（对话 / 资料库 / 工具箱）+ 运营管理台 `/services/platform/ops` + 同源只读软件源（`/pypi/simple/` · `/npm/` · `/artifacts/`） | 平台怎么跑：隔离容器与常驻保活、外部自动化触发唤醒、唯一模型池、个人多级层级资料库 + 现成 DSH 办公预览编辑插件、数字员工与工具箱（含默认开启 `skill-platform-help`）、三合一内网软件源、受控浏览器登录页暂停人工接管、双模出站代理、五子栈解耦集群、静态合规审计 |
| L2 业务 | 已授权业务应用（如「督办」，按 ISC 组织授权直挂侧栏并免重启热同步） | 业务怎么转：场景自管组织锚点、业务角色、业务流转与场景自管表 |

---

## 一、双面视角与页面功能联动总表

```mermaid
flowchart LR
    subgraph ADMIN["管理面 —— 运营管理台 /services/platform/ops（四大治理模块）"]
        O1["1. 运营概览<br/>核心指标 / 活跃排行 / 顶栏常驻健康胶囊"]
        O2["2. 组织与成员<br/>ISC 四级组织树 / 平台准入范围(scoped·all)<br/>单用户常驻保活(keep_alive) / 实例配额"]
        O3["3. 应用与能力中心（5类用途×2种装载形式）<br/>业务应用·数字员工·技能·连接器·工作台插件<br/>在线配置(+新建/编辑/MCP测通) + 唯一导入标准包(.tgz)<br/>内网软件源(pip·npm·驱动) / 审核巡检"]
        O4["4. 模型、联网与审计<br/>主备模型热切 / 双模出站代理与拨测加白<br/>公共服务目录墙·分权ak密钥与备份导出 / 静态图文审计回放"]
    end
    subgraph USER["员工面 —— 个人 DSH 工作台 /user/&lt;账号&gt;/（四大一级导航）"]
        W1["1. 对话（数字员工 + 通用技能与MCP默认开启 + dsh-md-plus/dsh-genui可视化 + 删除会话）<br/>3x3 席位与引导词 → dsh-turn-speaker 专员抬头<br/>上方显著范围/引用条带 · 底栏 上传文件/资料库(全库·目录·文件)/网页操作/技能与工具"]
        W2["2. 资料库（纯个人多级文件管理 + 按已启用数字员工实建目录 + 定时整理）<br/>与 /home/dsh/工作空间 全开放合一（无 YYYY-MM）<br/>文档在线编辑由去水印同源 Univer 0.6.2 承接 · 常规文件走原生侧栏预览"]
        W3["3. 工具箱<br/>能力广场(4专员+4技能+4官方MCP+10款纯离线插件［8默认开·2专项按需］+ 折叠接入说明软件源) + 我的工坊"]
        W4["4. 已授权业务应用（如：督办）<br/>启动履约 + 前端轮询与焦点事件免重启热挂载/下架移除"]
        W5["个人设置弹窗与管理快捷入口（dsh-web-nav）<br/>账户(员工工号+岗位去重) / 偏好设置(浅色·深色 + 对话可视化卡片档位) / 管理后台"]
    end
    O2 -.->|"准入拦截 / 常驻保活 / 缩窄停容器"| USER
    O3 -.->|"组织授权 / 免重启热挂载 / 审核发布"| W1 & W3 & W4
    O4 -.->|"双模 egress 0秒切换 / 唯一逻辑模型热切"| USER & W1
    W1 & W2 & W3 -.->|"全轨迹 + 资料库操作 + 受控浏览器高亮截图"| O4
```

### 页面功能点与跨页关联明细

| 归属面 | 页面 / 入口 | 核心功能点 | 关联的上下游页面与数据联动 |
| --- | --- | --- | --- |
| **认证、准入与唤醒面** | **统一登录页、准入拦截页、无感看门狗 & 外部触发 API**<br>`:8000/hub/login` · `POST /api/automation/trigger` | 多标签并发 OAuth `state` 池（含实例代理持久 `cookie_secret` 与多状态池）；双层平台准入拦截（未获准入返回 `403` 中文受限页绝不唤醒实例）；`dsh-web-recover.mjs` 每 `15s` 以 `redirect: 'follow'` 静默探测 `/user/<name>/api/dsh-web-recover/ping`（顺带无感续期 OAuth 会话、抹除 `?redirects=1`、连续 3 次网络异常才弹顶部弱提示不强刷、仅连续 2 次［`2s` 二次确认］确认实例已停止或鉴权失效才拉起）；`start.sh` `DSH_CORE_OUT` 动态刷新核心基础设施 DNS 防失联；默认 `8h` 空闲回收并跨服务续期，支持 `/ops` 单用户 `常驻保活` 与服务令牌触发自动唤醒。 | 准入策略与常驻保活由 `/ops`「组织与成员」管控；`POST /api/automation/trigger` 自动唤醒已停止容器、等就绪后投递任务并记 `action_log`。 |
| **个人工作台** | **对话（新建对话 + 分组会话 + 可视化排版/图表 + 登录页暂停交互投屏）**<br>左栏一级「对话」 | 新建空白态展示 `3×3` 数字员工席位与 3 条引导词；全员默认开启内置技能 **`skill-platform-help`（「平台使用帮助」）** 与纯离线 **`dsh-md-plus`**（Mermaid SVG 缩放导出、折叠长表与语义卡片）、**`dsh-genui`**（默认全量、隐藏底栏 `✨` 按钮，在偏好设置可调）；底栏明面提供 `上传文件` · `资料库`（支持 **全量个人资料库 / 指定文件夹 / 多选具体文件**）· `网页操作` · `技能与工具` 并完整保留 `+`、`/`、`@` 极客习惯；右栏「网页操作」平时展示只读精准红框关键帧，**遇到登录页自动暂停并切换为 CDP 实时交互投屏手登模式（点击「我已登录，继续任务」自动发送续跑）**。 | 数字员工在对话中生成的办公交付物通过 **`dsh-univer-office@0.6.2`** 实时可视化编辑预览并落入 **资料库 `/home/dsh/工作空间/<数字员工名>/`**；全轨迹归档静态审计。 |
| **个人工作台** | **资料库（纯个人多级目录文件管理 · Univer 预览即编辑一体）**<br>左栏一级「资料库」 | 彻底取消团队共享空间、`OnlyOffice` 容器、内核冗余 `office-kit / skill-office / tool-office` 与平台自研页内简易编辑器，与本人 `/home/dsh/工作空间` 全开放合一（无 `YYYY-MM` 日期层）；根目录为已启用数字员工实建一级文件夹（各 `<数字员工名>/`、`通用助手/`、本人上传归 `个人上传与笔记/`、无主散落件定时归 `待整理/`），支持无限层级子文件夹、拖拽上传、移动路径、重命名、下载、删除、全文检索与一键「基于全库/本目录提问」；点击 `.xlsx/.csv/.tsv/.docx/.pptx/.univer` 直接满幅打开 **Univer 0.6.2 零水印在线画布（预览即编辑一体，自动防抖回写原文件）**，点击 `.pdf/.md/.txt/.png` 等非办公文件直开 DSH 原生右侧栏轻量预览。 | 实例宿主每 `30 分钟` 及回合空闲后自动将顶层散落交付物归整至对应数字员工目录并清理 `.tmp/.log/~$*` 残留（不碰用户手建子目录与 `.univer-office-cache` 隐藏缓存）；同目录存在标准办公交付物时自动隐藏同名 `.univer`；文件变动同步更新个人资料库全文检索索引。 |
| **个人工作台** | **工具箱（能力广场 + 整页智能工坊）**<br>左栏一级「工具箱」 | **能力广场**切回窗口自动同步最新状态，按 ISC 组织权限展示 `数字员工(4位) / 技能(4项真脚本与配图) / 扩展工具连接器(4款官方本地MCP) / 工作台插件(10款纯离线：8默认含dsh-univer-office@0.6.2与dsh-md-plus + 2专项按需)` 并支持一键「去对话使用」；向全员开放只读 **`内网软件源`**（工具栏配默认折叠 **「接入说明」**，源地址默认跟随访问地址并支持 `DSH_MIRROR_PUBLIC_ORIGIN` 固定 `IP:Port` 覆盖）；**我的工坊**支持一句话 AI 生成岗位配置、上传复合技能、接入连接器探活及申请上架。 | `community-bundles.py` 在构建期完成本地定制包注入、JupyterHub 子路径适配、`gongwen-skill` 公网联网清理与元数据净化；`market-publish.py` 按 SHA-1 保证更新必重发。 |
| **个人工作台** | **已授权业务应用 & 个人设置弹窗**<br>左栏业务入口 / 左下角头像 | 按组织授权平铺挂载业务应用，前端轮询与焦点事件免重启热挂载/移除；设置弹窗收敛为 **「账户」**（展示员工工号与去重岗位、重启实例、退出登录）与 **「偏好设置」**（外观仅保留 **`浅色 | 深色`** 二选一，并新增 **「对话可视化卡片」** `全量/标准/精简/关闭` 配置），管理员左下角配「管理后台」快捷入口。 | 全栈应用经 `/services/platform/apps/<名>/*` 免重启同源网关完成登录与组织 ACL 校验；偏好设置中对话可视化卡片直连实例 `/api/dsh-genui/prompt`。 |
| **运营管理台** | **四大高内聚治理模块（`ops_ui/`）**<br>`/services/platform/ops` | 左上角挂载「渝电光明」`CQ` 品牌徽标、顶栏常驻健康状态胶囊、北京时间日志；收敛为四大模块：`1. 运营概览`、`2. 组织与成员`（组织树 + 成员实例表含 **「常驻保活」开关** + 平台准入范围 + 配额）、`3. 应用与能力中心`（按 `业务应用 / 官方数字员工 / 技能 / 扩展工具连接器 / 工作台插件 / 内网软件源 / 审核与合规巡检` 7 栏治理，统一「在线可视化配置（含三态技能与远程 HTTP MCP 一键测通预览工具）+ 唯一 `导入标准包 (.tgz)` 自动识别归类」双通道）、`4. 模型、联网与审计`（主备模型热切 + 双模出站 0 秒切换与内联加白 + 静态图文审计回放）。 | 保活名单驱动守护协程免除空闲回收；三类软件源写操作转发至 `pypi:8081` 或 `verdaccio`（`market-bot`）并记入 `action_log`。 |

---

## 二、五子栈解耦集群与应用架构

```mermaid
flowchart LR
    Browser["员工浏览器 / 研发本机终端 / 外部定时调度器"]

    subgraph S04["04-core 核心控制与公共服务栈"]
        CHP["hub :8000（统一入口 · OAuth 准入拦截 · 常驻保活守护 · DSH_DOCKER_HOSTS 多节点调度）"]
        PLAT["platform :8000（四大模块 /ops · 能力目录 · /api/open/v1/* 统一开放公共能力网关 · 静态审计）"]
        DOCS["doc-service :8090（无状态公共文档转换·PNG光栅化·结构化提取·RAR/7z/ZIP 解压）"]
        EGP["egress-proxy :3128（默认放行 / 严格白名单 0 秒热切）"]
    end

    subgraph S01["01-data 数据库栈"]
        PDB[("platform-db :5432<br/>PostgreSQL 组织·权限·目录·审计库")]
    end

    subgraph S02["02-mirrors 离线软件源栈"]
        PYPI["pypi :8080 只读门面 / :8081 内网受控管理口<br/>（/pypi/simple · /artifacts · /npm 只读反代）"]
        VER["verdaccio :4873（内网 npm · 11 款纯离线插件 · 16 款黄金依赖包）"]
    end

    subgraph S03["03-llm-gateway 模型路由栈"]
        GW["model-gateway :4000（唯一逻辑模型 dsh-default → 主备上游池）"]
        LDB[("litellm-db :5432")]
    end

    subgraph S05["05-worker 用户实例弹性节点池（本机或 DSH_DOCKER_HOSTS 多台 Worker 节点）"]
        INST["每用户轻量隔离容器 dsh-web-&lt;user&gt;（默认 3g 上限）<br/>dsh web + 个人多级资料库 + Univer 0.6.2 在线办公画布<br/>+ 持久会话 Chromium（手登）+ 127.0.0.1:18935 公共服务回环代理 &amp; dsh-open CLI"]
        SCN["已挂载业务应用容器（如 dsh-supervision / dsh-app-*）"]
    end

    Browser --> CHP
    CHP --> PLAT & INST & SCN & PYPI
    PLAT --> PDB & PYPI & VER & GW & DOCS
    GW --> LDB
    INST --> GW & PLAT & EGP & PYPI & VER & SCN
```

---

## 三、数据架构与版本平滑迁移

```mermaid
flowchart TB
    subgraph 身份与能力域["01-data · platform-db（零用户业务密码存储）"]
        ISC[("isc_users / isc_bizorgs / isc_user_orgs<br/>四级组织树与人员归属")]
        CAT[("catalog_items / workshop_items / publish_requests / user_enables<br/>业务应用·数字员工·技能(含skill-platform-help)·连接器·10款纯离线工作台插件")]
        CFG[("platform_config / egress_whitelist / action_log / audit_browser_frames<br/>准入范围·常驻保活名单(keep_alive_users)·出站规则·模型映射·全轨迹审计")]
        PLIB[("library_docs / library_doc_chunks<br/>纯个人资料库元数据与全文检索分块")]
    end

    subgraph 离线制品卷["02-mirrors · pypi-data & verdaccio-data"]
        PYPID[("pypi-data（Python 轮子 + 四类驱动工具包）<br/>verdaccio-data（@dsh-web/ui + 黄金前端包 + DSH 精选插件 tgz）")]
    end

    subgraph 个人实例持久卷["05-worker · 每用户独立卷 dsh-web-&lt;user&gt;"]
        UD[("/home/dsh/工作空间/&lt;数字员工名&gt;/*（多级个人资料库 · 无 YYYY-MM）<br/>/home/dsh/.dsh/browser-profile（受控浏览器持久登录 Cookie）<br/>/home/dsh/.dsh/custom-presets & 会话 .jsonl.zstd")]
    end

    MIG["deploy/migration-tool.py（dshctl.sh export / import）<br/>manifest.json + Schema 版本 + SHA256 校验 · 跨版本/跨节点无损迁移"]

    ISC & CAT & CFG & PLIB & PYPID & UD <--> MIG
```

---

## 四、技术架构与网安合规边界

1. **零业务口令留存 + 登录页暂停 CDP 交互手登**：彻底移除数据库口令保险箱表与代填接口；受控浏览器挂载个人卷持久会话目录 `/home/dsh/.dsh/browser-profile`，命中登录页立即暂停自动化并在右侧面板开启实例本机 CDP 实时交互投屏（按键与鼠标直达本人容器 Chromium，零日志落盘、零经由大模型），同时硬阻断访问 `/services/platform/ops`、`/api/admin/*`、`/hub/admin` 防反控。
2. **双层平台准入硬拦截、核心服务动态防火墙与默认拒绝出站代理**：未获准入账号在 Hub 与平台双层 `403` 拦截绝不拉起容器；容器 `iptables` 默认拒绝直连外网且实例间互不可达，root 侧 `DSH_CORE_OUT` 守护链动态同步核心基础设施 DNS 新 IP 防子栈重启失联，受控外网流量统一经 `egress-proxy:3128` 实时执行双模出站策略。
3. **纯个人文件管理资料库 + 去水印同源 `dsh-univer-office@0.6.2` + 10 款纯离线插件净化**：彻底移除重型 `OnlyOffice` 容器、`dsh-office-kit`、平台自研简易页内编辑器及 6 款含公网依赖/冗余社区插件；文档编辑统一交由内网去水印同源定制包 `dsh-univer-office@0.6.2`（经 `community-bundles.py` 完成 JupyterHub 子路径、零遥测与本地 Chromium 适配），10 款纯离线插件（8 默认开 + 2 按需）统一在构建入库期完成内网净化。
4. **五子栈解耦运维与无损升级闭环**：`01-data ~ 05-worker` 可单机合跑亦可按服务器角色拆分部署（`DSH_DOCKER_HOST` 支持远程实例节点池），配合 `dshctl.sh export / import` 实现升级重构零数据丢失。
