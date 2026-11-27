# dsh-web-intranet

内网多用户智能体平台底座（「信通千问」）：统一身份（ISC_SSO）、每用户独立 DSH 容器、模型分档网关、工具箱分发与平台通道审计。**本仓严守底座边界，不含任何业务场景代码与测试**；业务场景（如平级仓库 `../dsh-supervision`、未来 `dsh-knowledge`）一律一场景一独立仓，经底座标准机制挂载。

## Workflow & 铁律

通用协作与快修门禁见全局 `~/.codex/guides/agent-dev-workflow.md`（当前阶段允许开发方按 `docs/agents/review.md` 自审）：

1. **先对齐、先落档、后编码**：需求或交互边界不清先用 `grilling` + `domain-modeling` 对齐；结论必须先落入 `GLOSSARY.md`、`docs/specs/platform.md` 或 `docs/adr/`，再按文档改代码，禁止仅凭对话记忆裸改。
2. **源头直改，禁补丁与历史兼容**：遵守 `docs/agents/engineering.md`。结构或模型变更直接改源头并清零被替代的代码、状态文件与全仓/界面旧文案，不留兼容分支或回退包装。
3. **上游零手术定制**：对 `@deepseek-ai/dsh` 的一切裁剪、替换与扩展严守 `docs/agents/customization.md`（一对一插件替换 / `disabled` 减法 / `insert` 新增，严禁改 `node_modules` 构建产物）。
4. **全链路与跨机验证门禁**：常规票走分支 PR，维护者授权快修可直提 `main`，但提交前均须满足——① 受影响链路在真实浏览器从入口走到结果并留截图；② 本地测试全绿；③ 先在 Mac 本机栈验证通过，再同步部署至 Linux 笔记本正式栈。

## Run / Verify

- 本机起栈：`cd deploy && cp .env.example .env && docker compose up -d --build`
- 单元测试：`.venv/bin/python -m pytest tests/unit -q`
- 端到端测试：`pytest tests/e2e -x -q`（GitHub Actions 恢复前，本地套件绿是合并硬门槛）
- 文档门禁：`node /Users/D/.codex/scripts/check-agents-docs.mjs /Users/D/Desktop/dsh-web-intranet`

## 文档唯一事实索引（各管一摊，不重复抄写）

- **词汇表**：`GLOSSARY.md`（底座与场景共用术语，见 `docs/agents/domain.md` 与 `docs/agents/naming.md`）
- **行为契约（唯一规格主页）**：`docs/specs/platform.md`（演进规则见 `docs/agents/spec.md`）
- **重大架构取舍**：`docs/adr/`
- **架构与页面联动图谱**：`docs/architecture.md`（业务/应用/数据/技术四视图 + 页面功能联动表，结构变动同改）
- **上游 DSH 定制与升级维护账本**：`docs/agents/customization.md` + `docs/plugins.md`
- **部署与 ISC 切换运维**：`docs/deployment.md`
- **功能试用与场景接入手册**：`docs/manual.md`（`docs/DSH平台操作手册.docx`）、`docs/scenario-onboarding.md`（`docs/DSH平台场景接入手册.docx`）
- **审查、票据与分诊**：`docs/agents/review.md`、`docs/agents/issue-tracker.md`、`docs/agents/triage-labels.md`
