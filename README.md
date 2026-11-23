# dsh-web-intranet

内网智能体平台：JupyterHub 给每个用户拉一个 DSH 实例，平台侧提供
统一身份（ISC_SSO）、模型网关、插件预装/市场、审计和共享场景服务。

## 文档

- `GLOSSARY.md` — 底座与场景共用标准词汇表
- `docs/specs/platform.md` — 平台目标态唯一权威行为规格
- `docs/adr/` — 重大架构取舍记录（如 ADR 0001 工具箱目录与用户安装声明）
- `docs/architecture.md` — 四张架构视图与全平台页面功能联动表
- `docs/agents/customization.md` — 上游 `@deepseek-ai/dsh` 定制与版本升级维护账本
- `docs/deployment.md` — 部署、备份与真 ISC 切换手册
- `docs/manual.md` — 平台操作手册（配套带图版 `docs/DSH平台操作手册.docx`）
- `docs/plugins.md` — 系统必须件预装机制与工具箱包结构
- `docs/tickets/` — 容量实测报告与早期裁剪清单
- `docs/agents/` — 开发与审查协作规范

## 开发

- 本地起栈：`cd deploy && cp .env.example .env && docker compose up -d`
- 单测：`.venv/bin/python -m pytest tests/unit`
- e2e：`tests/e2e/`（a/f/g/i/p 系列底座）；督办等场景的 s 系列随各场景仓（如 dsh-supervision）
