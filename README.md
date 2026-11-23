# dsh-web-intranet

内网智能体平台：JupyterHub 给每个用户拉一个 DSH 实例，平台侧提供
统一身份（ISC_SSO）、模型网关、插件预装/市场、审计和共享场景服务。

## 文档

- `docs/specs/platform.md` — 平台目标态权威规格（取代 issue 内散落拍板）
- `docs/architecture.md` — 四张架构视图（业务/应用/数据/技术）
- `docs/foundation.md` — 地基决策记录（账号体系、角色、预装、审计）
- `docs/deployment.md` — 部署与联调操作手册（含 mock-isc、真 ISC 切换）
- `docs/manual.md` — 平台操作手册（用户面/运营台功能点，供逐条试用）
- `docs/plugins.md` — 预装插件机制与插件包结构
- `docs/tickets/capacity.md` — 容量实测与部署建议
- `docs/tickets/a7-removal-manifest.md` — 内网裁剪清单
- `docs/agents/` — 开发协作流程（issue/审查/标签）

## 开发

- 本地起栈：`cd deploy && cp .env.example .env && docker compose up -d`
- 单测：`.venv/bin/python -m pytest tests/unit`
- e2e：`tests/e2e/`（a/f/g/i/p 系列底座）；督办等场景的 s 系列随各场景仓（如 dsh-supervision）
