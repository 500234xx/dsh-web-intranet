# dsh-web-intranet

内网多用户智能体与数字员工平台底座（「渝电光明」）：统一身份（ISC_SSO）、每用户独立隔离 DSH 实例（支持常驻保活与外部自动化唤醒）、唯一逻辑模型网关、个人多级层级资料库（纯净文件管理 + 内网去水印同源版 `dsh-univer-office@0.6.2` 在线办公编辑 + DSH 原生侧栏预览）、工具箱 10 款纯离线插件与三合一离线软件源、受控浏览器（登录页暂停实时交互手登）、五子栈解耦集群编排及静态合规审计。

## 文档

- `GLOSSARY.md` — 底座与场景共用标准词汇表
- `docs/specs/platform.md` — 平台目标态唯一权威行为规格
- `docs/adr/` — 重大架构取舍记录（最新收敛定版见 `docs/adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md`）
- `docs/architecture.md` — 四张架构视图与全平台页面功能联动表
- `docs/agents/customization.md` — 上游 `@deepseek-ai/dsh` 定制与版本升级维护账本
- `docs/deployment.md` — 五子栈集群部署、版本平滑数据迁移与真 ISC 切换手册
- `docs/manual.md` — 「渝电光明」人工智能平台底座系统功能与操作说明书（配套图文版 `docs/DSH平台操作手册.docx`）
- `docs/DSH平台快速上手与常见问答.md` — 平台 5 分钟快速上手速查卡与高频排障 FAQ（配套可打印版 `docs/DSH平台快速上手与常见问答.docx`，与全员默认开启的内置技能 `skill-platform-help`「平台使用帮助」共享单一事实源）
- `docs/scenario-onboarding.md` — 场景接入与扩展开发规范手册（配套 `docs/DSH平台场景接入手册.docx`）
- `docs/plugins.md` — 系统必须件预装机制与工具箱包结构
- `docs/tickets/` — 容量实测报告与早期裁剪清单
- `docs/agents/` — 开发与审查协作规范

## 开发与运维

- 五子栈集群 / 单机起栈：`cd deploy && cp .env.example .env && ./dshctl.sh up all`（或 `docker compose up -d --build`）
- 平滑数据导出 / 导入：`cd deploy && ./dshctl.sh export ./backups/mig.tar.gz` / `./dshctl.sh import ./backups/mig.tar.gz`
- 单测：`.venv/bin/python -m pytest tests/unit -q`
- e2e：`tests/e2e/`（底座套件）；督办等场景的测试随各独立场景仓（如 `../dsh-supervision`）
