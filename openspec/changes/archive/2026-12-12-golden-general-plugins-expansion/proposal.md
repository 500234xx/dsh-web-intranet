# Proposal: 通用离线插件黄金全开矩阵扩容（14 → 25 款，24 默认开启 + 1 按需安全护栏）

- **涉及能力域**: `openspec/specs/catalog-ops-audit`

## Why

1. 内网生产部署后发现 6 款已入库纯离线通用插件（`dsh-sgcc-sso-auth`、`gongwen-skill`、`@deepwhale-cn/dsh-doc-merge`、`dsh-xmind-excel`、`meow-memory`、`dsh-mask`）此前设为 `default_enabled: false`，导致员工新开实例后缺少内网统一认证弹窗、公文审校、合稿、导图转台账与长期记忆体验；
2. 结合 DSH 社区插件生态实测核验（8,117 款索引，严检 MIT/Apache-2.0 协议、零 CDN、不与现有 `Univer`/`dsh-md-plus`/`dsh-genui`/`dsh-ask-selection`/`dsh-web-library` 撞车），选出 11 款高频纯离线通用办公插件（PPT 专业制作、思维导图侧栏编辑、长文分块翻译、去 AI 味质检、规范简体中文锁定、会话提问目录条、输入框展开、中途插话保护、回合完成桌面提醒、会话 Markdown/HTML 归档、个人待办清单），一并预烘焙至 Golden Profile 默认开启，仅保留 `dsh-mask`（敏感信息前置脱敏）作为唯一按需开启的安全专项插件避免误打码正常业务编号。

## What Changes

- `deploy/plugins-manifest.json`：现有 5 款通用插件切换为 `default_enabled: true`（仅 `dsh-mask` 维持 `false`），新增 11 款纯离线通用插件（全部 `default_enabled: true`），总计 **25 款**（**24 默认开启 + 1 按需开启**），逐条登记 `P-CHECK-1 ~ P-CHECK-6` 元数据。
- `deploy/instance/community-bundles.py`：新增 `dsh-ppt`（剥离 `@stardustlc/dsh-updates` 公网更新检查与 `sidebar.panellist` 侧栏客户端，纯离线保留 `skill:dsh-ppt` 与 13 个按需懒激活 `ppt_*` 工具）、`@jeffreylong/dsh-mindmap`（`/dsh-mindmap/save` JupyterHub 子路径适配）与 `dsh-todo-checklist`（`/dsh-tasks/api*` JupyterHub 子路径适配）清洗器，递增 `_INTRANET_SANITIZE_REV = 17`。
- `tools/repo-check.py`、`docs/agents/customization.md`、`openspec/specs/catalog-ops-audit/spec.md` 与契约单测同步收敛至 25 款（24 默认 + 1 按需）基线。

## Out of Scope

- 不升级 `@deepseek-ai/dsh` 宿主版本（保持已实机验证稳定的 `0.2.2-rc.2`；`0.3.0-alpha.1` 含破坏性 API 变更与 Node 24.22+ 强依赖，暂不采纳）；
- 不修改任何垂直业务场景仓库。
