# 14 款正交插件清理收口、三仓 Univer 联调走查与跨会话同步执行单

- 状态：`done`（本地分支 `chore/post-v3-cleanup-and-verify` 已提交，待维护者 Mac 恢复后推送合入 `main`、执行 `aoci_maintain` 并归档本单）
- 负责人：Cloud Devbox Agent
- 目标：彻底清零 `2526339` 插件精简（`18 → 14` 款、`11 → 10` 默认开启、去编造分身专员）在手册/帮助技能/运营界面中的残留伪包名与旧数量，补齐督办 `2.2.0` 与审计 `0.7.0` 同源手册、CI 与上架工具，修复 `:31081` 真栈联调暴露的跨仓与鉴权缺陷并固化跨会话交接报告。
- 非目标：不混入垂直业务代码至底座仓；不绕过或削弱 `start.sh` Landlock 内核沙箱红线；不在拍板复位边界前擅自编码 `needs-triage` 的 Issue `#104`（保留于 `README.md` `U4`）；在维护者确认 Mac 状态前不推送远端 `origin/main`。

## 任务拆解（稳定 ID，永不重排）

| ID | 任务 | 状态 | 负责模块 / 交付物 |
| --- | --- | --- | --- |
| T1 | **计划单治理与跨会话交接立账**：归档已完成 `platform-v3-convergence.md`，同步 `isc-cas-real-integration.md` `T2=DONE`，在三仓建立统一分支 `chore/post-v3-cleanup-and-verify` 与配套执行单 | DONE | [2026-12-06-platform-v3-convergence.md](../archive/2026-12-06-platform-v3-convergence.md)、本单 |
| T2 | **底座 14 款插件、通用助手与人员级授权口径全链路清零**：修正 `help_kb.py`、`ops_ui/panels/catalog.js`、`bake-golden-profile.py`、`manual.md`、`scenario-onboarding.md`、`build_platform_*.py`、`README.md`、`architecture.md`、`customization.md`、`release-acceptance.md` 中残留伪包名与旧数量，重编三本 `.docx` | DONE | `deploy/platform/app/help_kb.py`、`deploy/platform/app/ops_ui/panels/catalog.js`、`docs/*.docx` |
| T3 | **`repo-check.py` 防漂移加固 + PG16 真迁移核销 + 真栈两项缺陷源头修复**：`R5` 硬拦截退役/虚构插件名；`verify.py pg` 跑通 PG16 `0001→0033→0031→0033` 核销 `U3`；修复 `isc_auth.py` 未登录直访 `/ops` 二次包裹 `oauth_login` 触发 `bad oauth state` 缺陷及 `catalog.py` `POST /api/admin/catalog` 兼容 `multipart/form-data` | DONE | [repo-check.py](../../../tools/repo-check.py)、[isc_auth.py](../../../deploy/hub/isc_auth.py)、[catalog.py](../../../deploy/platform/app/catalog.py) |
| T4 | **督办仓 `2.2.0` 收口**：同步 `AGENTS.md`、手册与 `.docx` 至 `2.2.0`，新增独立 CI，修复 `demo-toolbox-publish.py` 人员级授权与模式 A/B 自动寻址，通过 `verify.py fast --strict` | DONE | `../dsh-supervision` 分支 `chore/post-v3-cleanup-and-verify` |
| T5 | **审计仓 `0.7.0` 收口**：同步规格、手册与 `.docx` 至「数字化审计」与人员级授权，修复 Linux `ext4` `255` 字节文件名 `ENAMETOOLONG` 缺陷与 `publish_web_tgz.py`，通过 `45/45` 全量门禁 | DONE | `../dsh-audit-plugin` 分支 `chore/post-v3-cleanup-and-verify` |
| T6 | **`:31081` 真栈双场景 `7/7` 预检上架与 `/ops` 真实浏览器走查**：拉起 `:31081` 控制面与公共服务全栈，完成 `supervision@2.2.0` 与 `audit@0.7.0` `7/7` 预检、Guardian 托管拉起、种子初始化、`403` 隔离校验与 `/ops` + `/api-docs` 真浏览器核验 | DONE | [release-acceptance.md](../../reviews/release-acceptance.md)、[2026-12-06-post-v3-cross-repo-verify.md](../../reviews/2026-12-06-post-v3-cross-repo-verify.md) |
| T7 | **五维洁净度自审、本地原子提交与 Mac 重连同步指引固化**：汇总三仓 `verify.py fast --strict` 原始输出、未验证边界与 Mac 一键同步 + `aoci_maintain` 指引 | DONE | [2026-12-06-post-v3-cross-repo-verify.md](../../reviews/2026-12-06-post-v3-cross-repo-verify.md) |
| T8 | **修复 `2526339` 跨挂载点 `cp -al` `EXDEV` 导致线上持久卷丢失 6 款骨架插件（含退出登录/资料库/工具箱）及存量坏卷自愈**：修复 `start.sh` 与 `fulfill-plugins.sh` 跨设备 `cp -al` 失败后 `cp -a` 误拷成 `profiles/web/golden-profile` 子目录及 `/bin/sh`（`dash`）下 `IFS=$'\t'` 按字母 `t` 截断包名的双根因，补齐存量坏卷启动期骨架完整性校验与秒级自愈、对齐 `bake-golden-profile.py` 5 层路径深度与 `verdaccio` 源记录、强化 `preinstall-plugins.sh` 清单校验并优化账户设置页「退出登录 / 切换账号」显式按钮 | DONE | [start.sh](../../../deploy/instance/start.sh)、[fulfill-plugins.sh](../../../deploy/instance/fulfill-plugins.sh)、[preinstall-plugins.sh](../../../deploy/instance/preinstall-plugins.sh)、[bake-golden-profile.py](../../../deploy/instance/bake-golden-profile.py)、[AccountSection.jsx](../../../deploy/instance/plugins/dsh-web-nav/src/AccountSection.jsx) |

## 局部决策日志

- `2026-12-06`：三仓统一基于 `origin/main`（`6dc056e` / `49173c5` / `67ab1d8`）在分支 `chore/post-v3-cleanup-and-verify` 本地提交暂不推送 — 待维护者 Mac 恢复连接核对后再推送合入。
- `2026-12-06`：定位并根治线上实例（`dsh.500234.cn`）手机端截图丢失「退出登录 / 切换账号 / 资料库 / 工具箱」且退回 `DSH 本地构建` 鲸鱼图标的双重根因：`2526339` 在 `start.sh` 与 `fulfill-plugins.sh` 引入的跨挂载点 `cp -al || cp -a` 触发 `EXDEV` 后误生嵌套子目录 `profiles/web/golden-profile`，且 `fulfill-plugins.sh` 在 `/bin/sh`（`dash`）下使用 `IFS=$'\t'` 按字母 `t` 截断包名；已在源头彻底修复并补齐存量坏卷秒级自愈与 `1440×900` / `390×844` 浅深双主题 Playwright 实测。
- `2026-12-06`：云端 Firecracker microVM 内核（`6.18.65`，`lsm=lockdown,capability`）未开启 `CONFIG_SECURITY_LANDLOCK`，`start.sh` 按底座安全红线正确拒启 `/user/<name>/` 容器 — 严守不篡改安全沙箱原则，将完整沙箱下的多用户端到端联调列为待回 Landlock 宿主或 Mac Docker VM 补测项。
- `2026-12-06`：云端环境无私有 `aoci` CLI 二进制 — 严禁手改 `aoci.txt` 伪造摘要，已在核验报告写明同步回 Mac 后执行一次 `aoci_maintain` 收尾。
- `2026-12-06`：Issue `#104`（`U4` 试用复位脚本）带 `needs-triage` 且涉及破坏性清库边界 — 遵循 `engineering.md` 先对齐后编码原则保留于 `README.md` `U4`。

## Done Criteria（完成标准）

- [x] 三仓 `python3 tools/verify.py fast --strict` 均 `0 FAILED`、`0 error(s), 0 warning(s)`（原始输出载于核验报告）
- [x] 底座 `python3 tools/verify.py pg` 真实 PostgreSQL 16 升降级往返 `4 PASS, 0 FAIL`
- [x] 真实 Docker 栈 `:31081` 完成双场景 `7/7` 预检上架、`dsh-app-*` 托管拉起、直访 `/ops` 单次登录闭环与浏览器走查，未验证边界如实声明
- [x] 所有改动、验证结果、五维洁净度审查与 Mac 同步步骤完整落档于 [2026-12-06-post-v3-cross-repo-verify.md](../../reviews/2026-12-06-post-v3-cross-repo-verify.md)
