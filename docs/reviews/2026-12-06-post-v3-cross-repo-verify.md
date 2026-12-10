# 三仓 V3 收口、14 款正交插件清理与 `:31081` 真栈联调核验报告

- **日期**：`2026-12-06`
- **工作分支（三仓同名，暂不推送远端 `main`）**：`chore/post-v3-cleanup-and-verify`
  - 底座仓 `dsh-web-intranet`（基线 `origin/main = 6dc056e`）
  - 督办仓 `../dsh-supervision`（基线 `origin/main = 49173c5`，`v2.2.0`）
  - 审计仓 `../dsh-audit-plugin`（基线 `origin/main = 67ab1d8`，`v0.7.0`）
- **关联执行单**：
  - [2026-12-06-post-v3-plugin-cleanup-and-stack-verify.md](../plans/archive/2026-12-06-post-v3-plugin-cleanup-and-stack-verify.md)
  - `../dsh-supervision/docs/plans/active/v2.2.0-ci-manual-and-verify.md`
  - `../dsh-audit-plugin/docs/plans/active/v0.7.0-manual-sync-and-verify.md`

---

## 一、本轮收口与源头修复项汇总（按仓库与 `文件:行号` 追溯）

### 1.1 底座仓 `dsh-web-intranet`

1. **14 款正交离线插件（10 默认 + 4 按需）、全能「通用助手」与人员级准入（ADR 0009）全链路文案收口**：
   - `deploy/platform/app/help_kb.py:42-158`、`docs/manual.md`、`tools/build_platform_manual.py`、`docs/scenario-onboarding.md`、`tools/build_scenario_onboarding.py`、`README.md`、`docs/architecture.md`、`docs/agents/customization.md:15`、`deploy/instance/start.sh`、`deploy/instance/bake-golden-profile.py:7`、`deploy/instance/plugins/dsh-web-market/host.js`、`deploy/platform/app/ops_ui/panels/catalog.js:2598-2601`：彻底清零 `2526339` 插件精简后残留在内置帮助技能、手册、生成器与运营管理台界面的过期数量、虚构/旧插件包名与旧「按部门范围授权」文案，同步重新生成 `docs/DSH平台操作手册.docx`、`docs/DSH平台快速上手与常见问答.docx`、`docs/DSH平台场景接入手册.docx`。
2. **`tools/repo-check.py` `R5` 防漂移硬门禁加固**：
   - `tools/repo-check.py:488-518`：新增对 `README.md`、`docs/*.md`、`deploy/platform/app/help_kb.py`、`tools/build_platform_manual.py` 的退役/漂移插件数量与包名扫描拦截。
3. **真实 `:31081` 联调与浏览器走查捕获并源头修复的两项后端问题**：
   - **未登录直访 `/services/platform/ops` 首次 ISC 登录报 `400 {"error":"bad oauth state"}`**（`deploy/hub/isc_auth.py:441-453`，新增回归单测 `tests/unit/test_isc_cas_auth.py:1008-1024`）：未登录直访 `/ops` 时 JupyterHub 生成的 `next` 为 `/hub/api/oauth2/authorize?client_id=service-platform&...&state=<S1>`；原 `platform_session_bootstrap_url()` 仅豁免了 `/services/platform/oauth_*` 前缀，导致将该在途授权 URL 二次包裹进 `/services/platform/oauth_login?next=...` 覆写并消费了原 `oauth_state` Cookie。现识别 `client_id=service-platform` 的在途授权链直接放行，实测首次登录即 `200 OK` 直达 `/ops`。
   - **`POST /services/platform/api/admin/catalog` 上传格式双向兼容**（`deploy/platform/app/catalog.py:3447-3466`）：此前 `/preflight` 兼容 `multipart/form-data`（`file` 字段）与裸字节流，而正式上架接口仅读取 `request.body()` 裸字节流，导致跨仓脚本以 `multipart/form-data` 提交时报 `400 {"error":"bad tarball"}`。现统一复用 `_read_preflight_upload()` 双向兼容裸 `application/gzip` 与 `multipart/form-data`，并修正函数文档注释中的人员级默认 ACL 说明。
4. **真实 PostgreSQL 16 迁移核销（`U3`）与历史计划单治理**：
   - `python3 tools/verify.py pg` 实测 `postgres:16-alpine` `0001 → 0033 → 0031 → 0033` 往返与 GIN FTS 全绿，同步勾选 `README.md` `U3`；归档已完成 [2026-12-06-platform-v3-convergence.md](../plans/archive/2026-12-06-platform-v3-convergence.md)，更新 [isc-cas-real-integration.md](../plans/active/isc-cas-real-integration.md) `T2=DONE`。
5. **修复 `2526339` 跨挂载点 `cp -al` `EXDEV` 与 `dash` `IFS=$'\t'` 导致线上用户卷丢失 6 款骨架插件及底部「退出登录 / 切换账号」入口的回归缺陷**：
   - **根因 1（跨设备硬链失败残留空目录导致嵌套 `profiles/web/golden-profile`）**：`2526339` 在 `deploy/instance/start.sh` 与 `deploy/instance/fulfill-plugins.sh` 使用 `cp -al "$_GOLDEN_DIR" "$DSH_HOME/profiles/web" 2>/dev/null || cp -a "$_GOLDEN_DIR" "$DSH_HOME/profiles/web"`；生产 Docker 环境下 `/opt/dsh-web/golden-profile`（容器 `overlay2`）与 `/home/dsh`（独立用户命名卷 `dsh-web-<user>`）跨设备触发 `EXDEV`，`cp -al` 先建出空 `profiles/web` 目录树与悬空软链再报错退出，紧随其后的 `cp -a` 因目标目录已存在而把黄金 Profile 误拷入嵌套子目录 `profiles/web/golden-profile/`，导致 `profiles/web/package.json` 与全部 6 款 `dsh-web-*` 骨架插件（`dsh-web-nav`、`dsh-web-library`、`dsh-web-market` 等）及 10 款默认办公插件全部丢失，界面退回上游默认 `DSH 本地构建` 鲸鱼图标且无「资料库 / 工具箱 / 账户设置 / 退出登录」。
   - **根因 2（`/bin/sh` = `dash` 下 `IFS=$'\t'` 按字母 `t` 截断包名）**：`deploy/instance/fulfill-plugins.sh` 被 `sh`（Debian `dash`）调用时，`IFS=$'\t'` 不解析转义而把字母 `t` 当作分隔符，导致凡包名含 `t` 的插件（如 `dsh-web-audit`、`dsh-sgcc-sso-auth`）被截断安装失败，仅不含字母 `t` 的 `dsh-web-supervision` 成功装入。
   - **源头修复与坏卷自愈**：
     - `deploy/instance/start.sh:646-706,770-790`：新增同设备号校验 + `cp -a "$_GOLDEN_DIR/." "$DSH_HOME/profiles/web/"` 防嵌套克隆函数 `_clone_golden_profile()`，以及 `_check_sys_plugins_intact()` 骨架完整性门禁——凡检测到存量持久卷存在残留 `profiles/web/golden-profile` 或任一系统骨架插件缺失，即使 `.market-bundle-sha256` 未变也自动触发 `heal-corrupted-profile` 秒级自愈（100% 保留 `工作空间` 与 `storages/` 会话历史）；
     - `deploy/instance/fulfill-plugins.sh:144-165,330-360`：修复重置恢复分支跨设备拷贝与 `.deploy-plugins` 同步，并将 `IFS=$'\t'` 替换为纯 POSIX `_TAB="$(printf '\t')"`；
     - `deploy/instance/preinstall-plugins.sh:29-58`：校验 `package.json`（含 `dsh.profile.bundles`）与非空安装目录，杜绝悬空软链误走 `cp -a` 快路径；
     - `deploy/instance/bake-golden-profile.py:140-209`：将构建暂存目录对齐为 5 层深度（`/tmp/dsh-gb-xxxx/.dsh/profiles/web`，与运行期 `/home/dsh/.dsh/profiles/web` 软链层级完全一致）并归一化 `.modules.yaml` 默认源为 `http://verdaccio:4873`；
     - `deploy/instance/plugins/dsh-web-nav/src/AccountSection.jsx:196-205`（同步重编 `lib/client.js`）：将账户页「退出登录」升级为显式描边次按钮「`退出登录 / 切换账号`」；新增回归单测 `tests/unit/test_workbench_plugins_and_office_loop.py:2671-2840`。

### 1.2 督办仓 `dsh-supervision@2.2.0`

1. **手册、`.docx` 与 `AGENTS.md` 对齐 `2.2.0`**：更新 `AGENTS.md`、`docs/manual.md`、`tools/build_manual.py` 至 `2.2.0` 一体包、按人员/Excel 授权、`<DocumentSurface />` 附件预览与周月报五列附表 Univer 版式预览，重新生成两本 `.docx` 与 `tools/toolbox/dsh-web-supervision-2.2.0.tgz`（`1.71 MB`）。
2. **补齐独立 GitHub Actions CI**：在 `tools/pack_all_in_one.py` 增加 `--skip-build`、在 `tools/verify.py` 增加 `--only`，新增 `.github/workflows/ci.yml` 支持单仓免跨私仓检出执行严格快检。
3. **修复演示与上架脚本契约**：`tools/demo-toolbox-publish.py:61-80` 改为 `Content-Type: application/gzip` 上传并按 `visibility_mode="assigned"` 人员名单授权（保留外部测试账号 `403` 隔离）；`tools/_demo_common.py:220-241`、`tools/demo-org-setup.py:37`、`tools/demo-seed.py:23-35` 新增 `resolve_supervision_api()` 自动适配模式 A（`/services/platform/apps/supervision/api`）与模式 B（`/services/supervision/api`）并默认携带同源 `Origin / Referer` 头。

### 1.3 审计仓 `dsh-audit-plugin@0.7.0`

1. **规格、手册与 `.docx` 对齐 `0.7.0`**：更新 `docs/specs/audit.md`、`README.md`、`docs/manual.md`、`docs/审计智能体分角色快速上手指南.md` 至左侧「数字化审计」入口、按人员/Excel 授权及 Univer 原文选区定位/底稿改稿口径，重新生成两本同源 `.docx`。
2. **修复生产 Linux 容器 `ext4`/`overlay2` 超长中文文件名 `ENAMETOOLONG` 跨平台缺陷**：
   - `src/core/util.ts:57-77`：新增按 Unicode 码点边界安全裁剪 UTF-8 字节长度的 `sliceUtf8Bytes()`，将 `safeName(value, maxBytes = 180)` 严格限制在 `≤ 180` UTF-8 字节；
   - `src/core/runs.ts:270-274`：导入原件快照时按 `180 - byteLength(extension)` 预算截断主文件名并保留原始格式扩展名，叠加 `16-hex_` 前缀（`17B`）与 `.UUID.tmp` 原子临时后缀（`41B`）后总长 `≤ 238 <= 255` 字节；
   - `scripts/run-storage-check.mjs:48-52`：补充超长中文 `.docx` 快照文件名 UTF-8 字节预算断言。
3. **修复 `tools/publish_web_tgz.py` 上架契约并产出 `dsh-web-audit-0.7.0.tgz`（`0.43 MB`）**：先执行 `/preflight` 7 项离线体检，再以 `application/gzip` 上传并支持 `--public` / `--allow-user` 人员级授权。

---

## 二、统一快检与真库门禁原始终端输出

### 2.1 `dsh-web-intranet`：`python3 tools/verify.py fast --strict` & `python3 tools/verify.py pg`

```text
==> [1/7] ruff
    [PASS] ruff (0.03s) All checks passed!
==> [2/7] ui-lint
    [PASS] ui-lint (0.11s) [ui-lint] PASSED (76 files clean, 0 violations)
==> [3/7] ui-build-freshness
    [PASS] ui-build-freshness (6.28s) ui-kit + 4 plugins byte-for-byte fresh
==> [4/7] repo-check
    [PASS] repo-check (0.20s) Summary: 0 error(s), 0 warning(s)
==> [5/7] shell-syntax
    [PASS] shell-syntax (0.05s) 12 scripts ok
==> [6/7] compose-config
    [PASS] compose-config (0.53s) single-host + e2e-overlay ok
==> [7/7] unit-tests
    [PASS] unit-tests (98.12s) 174 passed, 1 warning in 96.71s (0:01:36)

=== verify fast summary ===
  [PASS] ruff                       0.03s - All checks passed!
  [PASS] ui-lint                    0.11s - [ui-lint] PASSED (76 files clean, 0 violations)
  [PASS] ui-build-freshness         6.28s - ui-kit + 4 plugins byte-for-byte fresh
  [PASS] repo-check                 0.20s - Summary: 0 error(s), 0 warning(s)
  [PASS] shell-syntax               0.05s - 12 scripts ok
  [PASS] compose-config             0.53s - single-host + e2e-overlay ok
  [PASS] unit-tests                98.12s - 174 passed, 1 warning in 96.71s (0:01:36)
Total: 7 PASS, 0 FAIL, 0 SKIP (105.31s)
```

```text
=== verify pg summary ===
  [PASS] pg-container               3.19s - postgres:16-alpine on 127.0.0.1:32768
  [PASS] pg-upgrade-head            4.28s - rev=0033, 26 CORE_TABLES + seen_users ok, 7 retired absent, GIN FTS ok
  [PASS] pg-downgrade-0031-seed     1.58s - downgraded to 0031 & seeded legacy content row
  [PASS] pg-upgrade-backfill-fts    4.13s - chunk_text backfill + ix_library_doc_chunks_fts GIN + LibraryStore search ok
Total: 4 PASS, 0 FAIL, 0 SKIP (13.18s)
```

### 2.2 `dsh-supervision`：`python3 tools/verify.py fast --strict`

```text
=== verify fast summary ===
  [PASS] ruff                        0.36s - All checks passed!
  [PASS] ui-lint                     0.13s - [ui-lint] PASSED (58 files clean, 0 violations)
  [PASS] repo-check                  0.36s - Summary: 0 error(s), 0 warning(s)
  [PASS] compose-config              0.46s - 5-stack + supervision overlay ok
  [PASS] unit-tests                 19.46s - 83 passed in 15.88s
Total: 5 PASS, 0 FAIL, 0 SKIP (20.78s)
```

### 2.3 `dsh-audit-plugin`：`python3 tools/verify.py fast --strict`

```text
=== dsh-audit-plugin verify (fast, strict) ===
[PASS] py-lint          (  0.0s)  ruff: All checks passed!
[PASS] syntax-check     (  5.9s)  {"syntaxFiles":80,"failed":0}
[PASS] ui-lint          (  0.1s)  [ui-lint] PASSED (16 files clean, 0 violations)
[PASS] repo-check       (  0.2s)  Summary: 0 error(s), 0 warning(s)
[PASS] service-pytest   (  3.4s)  6 passed, 1 warning in 2.18s
[PASS] full-verify      ( 74.9s)  {"kind":"summary","scope":"business-source","planned":45,"executed":45,"passed":45,"failed":0,"skipped":0,"installedRuntime":{"requested":false,"planned":3,"executed":0,"status":"not-run"},"modelRequests":0}
[PASS] pack-web         (  0.4s)  dsh-web-audit-0.7.0.tgz (0.4 MB < 50MB, max entry classifications.csv 0.3 MB < 20MB)
------------------------------------------------------------------------
SUMMARY: 7 passed, 0 skipped, 0 FAILED
```

---

## 三、`:31081` 真实 Docker 栈联调与浏览器端到端走查过程

1. **全镜像实建与 `market-sync` / `doctor` 巡检**：
   - 构建全部 9 个服务与实例镜像（`dsh-web-instance:0.2.2-rc.2` 完成 6 个系统骨架件 + 10 个默认开启插件 Golden Profile 预烘焙及非 root `7z`/`dsh-open` 自检）；
   - 拉起 `:31081` 全栈（`platform-db`、`litellm-db`、`verdaccio`、`pypi`、`doc-service`、`mock-isc`、`mock-llm`、`model-gateway`、`platform`、`egress-proxy`、`hub`），`market-sync` 发布 `175` 个离线包 `0` 失败，`dshctl.sh doctor` 端口矩阵、磁盘水位、主库与模型网关全部 `PASS`（并准确告警当前 microVM 内核未开启 Landlock LSM）。
2. **双场景一体包 `7/7` 预检上架、Guardian 容器编排与权限隔离实测**：
   - `demo-isc-sync.py`：同步 `81` 名人员与 `19` 个组织至 `mock-isc` 并经 SOAP 推送落库；
   - `dsh-web-supervision-2.2.0.tgz`：`/preflight` `7/7` 通过，Guardian 自动构建拉起 `dsh-app-supervision:2.2.0` 及独立数据库，`demo-org-setup.py` 导入 33 名成员与 10 个部门角色，`demo-seed.py` 完成全套立项、流转与周月报种子构造；
   - `dsh-web-audit-0.7.0.tgz`：`/preflight` `7/7` 通过，Guardian 自动构建拉起 `dsh-app-audit:0.7.0` 并提取随包原生数字员工「项目审计专员」，`GET /services/platform/apps/audit/api/shared/bootstrap` 返回 `policy: 63`、`classification: 884`；
   - 未登录访问双场景接口返回 `401`，已登录未获授权外部测试账号访问双场景接口均返回 `403`。
3. **真实浏览器端到端走查（`http://127.0.0.1:31081`）**：
   - 从未登录状态直访 `http://127.0.0.1:31081/services/platform/ops#operations`，经 `:32109` 模拟 ISC OAuth2 首次提交即 `200 OK` 进入「渝电小信 · 运营管理台」，右上角「系统服务正常」健康胶囊展开确认全部 11 项服务（含 `数字化审计`、`督办`、`大模型网关`、`公共离线文档服务`）运行正常；
   - 「运营管控 → 能力目录与上架审批」准确呈现 `业务应用 2`（`数字化审计`、`督办` 均显示 `全栈一体包 · 后端运行正常` 与 `指定人员` 授权）、`数字员工 2`（`项目审计专员`、`DSH 扩展开发助手`，零退役分身专员）、`工作台插件 14`（14 款正交离线插件齐全，零退役插件残留），副标题已更新为获权人员口径；
   - 「模型路由配置」准确展示 `极速模式` / `思考模式` / `多模态视觉池` 三档逻辑池；独立入口 `/services/platform/api-docs` 离线渲染内置 Scalar 服务中心接口手册，零外网请求报错。

---

## 四、五维代码洁净度审查结论

1. **源头直改，无补丁与兼容债（通过）**：`isc_auth.py` OAuth 跳转、`runs.ts`/`util.ts` UTF-8 文件名截断、`publish_web_tgz.py`/`demo-toolbox-publish.py` 人员级授权均在根因函数直接修正，一次性清零退役组织树 ACL 参数与漂移插件名。
2. **零死代码与零僵尸资产（通过）**：已清除工作区临时 `.env`、测试容器与打包缓存，三仓 `repo-check.py --strict` 均 `0 error(s), 0 warning(s)`，零个人绝对路径与明文口令残留。
3. **单一事实与去重收敛（通过）**：插件名录唯一对齐 `deploy/plugins-manifest.json`（由 `repo-check.py` `R5` 跨文档强锁），Univer 预览编辑统一经 `@dsh-web/ui` 同源桥接。
4. **上游零手术与依赖克制（通过）**：`@deepseek-ai/dsh@0.2.2-rc.2` 零 `node_modules` 手术修改，未新增任何非必要第三方依赖。
5. **Fail-Loud 与错误可观测（通过）**：`start.sh` 在无 Landlock 内核上显式拒启报错而非降级裸奔；预检失败、未授权 `403` 与并发乐观锁冲突均结构化报错。

- **必须改**：无（本轮发现的 6 项跨仓与运行期缺陷已全部源头修复并复验清零）。
- **建议改**：`/services/platform/ops` 当前固定 `data-theme="light"` 浅色工作面（工作台 `/user/<name>/` 支持浅/深双主题切换），后续若运营管理台有夜间值班诉求可按需接入顶栏主题切换器。
- **审查结论**：**审查通过（本地待同步）**。

---

## 五、工作台容器命名卷坏卷自愈实测与未验证边界显式声明

1. **个人工作台真实跨卷自愈与桌面/手机双端浅深双主题实测（已验）**：
   - 在真实独立 Docker 命名卷（`overlay2` 镜像层 → 独立命名卷 `/home/dsh`）先复现 `2526339` `EXDEV` 坏卷现场（残留 `profiles/web/golden-profile`、已打 `.market-bundle-sha256` 戳记且仅剩 `dsh-web-supervision`），随后运行修复后的 `start.sh` + `fulfill-plugins.sh`：自动命中 `heal-corrupted-profile` 秒级自愈并批量装齐 `6` 款系统骨架件 + `10` 款默认办公插件 + `dsh-web-supervision@2.2.0` + `dsh-web-audit@0.7.0`（用户 `storages/` 历史与 `工作空间` 100% 保留）；
   - 通过容器内 Playwright Chromium 完成 `1440×900` 桌面端与 `390×844` 移动端（对话首页、左侧抽屉菜单、账户设置页「`退出登录 / 切换账号`」按钮）浅/深双主题零报错截图走查（零 `pageerror`、零 `DSH 本地构建` / `预览版` 残留）。
   - 受限于云端 Firecracker microVM 内核（`Linux 6.18.65`，`/sys/kernel/security/lsm = lockdown,capability`）未编译开启 `CONFIG_SECURITY_LANDLOCK`，`start.sh` root 段仍按安全红线拒启完整 `/user/<name>/` 沙箱入口，完整 Hub Spawner 链路待回具备 Landlock 的宿主机或 Mac Docker VM 复跑 `verify.py smoke`。
2. **真实内网生产环境项（`U1` / `U2` / `R12`）**：真实国网重庆 `ISC_SSO` 单点登录/登出/SOAP 增量同步，以及 5 台物理机五子栈跨主机部署连通性，尚未在真内网环境实测。
3. **待拍板事项（`U4`）与桌面物理安装器**：Issue `#104`（`needs-triage` 试用环境复位脚本）待维护者确认清库边界后再编码；Windows 桌面端 `.exe` 离线安装包未在 Linux 云端实机运行。
4. **AOCI 仓库认知索引维护**：本云端容器未安装 `aoci` CLI 二进制，严守规范未手改 `aoci.txt` / `.aoci/baseline.json`，须在同步回 Mac 后运行一次 `aoci_maintain` 对齐受变更条目的认知摘要（含 `start.sh`、`fulfill-plugins.sh`、`preinstall-plugins.sh`、`bake-golden-profile.py`、`AccountSection.jsx`）。

---

## 六、线上服务器（如 `dsh.500234.cn`）恢复步骤与 Mac 重连同步手册

### 6.1 线上环境一键平滑修复（100% 保留所有用户历史对话与资料库文件）
待本分支推送到远端后，在线上服务器 `dsh-web-intranet/deploy` 目录执行：

```bash
git pull
./dshctl.sh up worker               # 重建含修复脚本的 dsh-web-instance:0.2.2-rc.2 并同步 verdaccio
docker ps -q --filter "name=^dsh-web-" \
  | while read -r cid; do
      nm="$(docker inspect --format '{{.Name}}' "$cid" | sed 's#^/##')"
      case "$nm" in
        dsh-web-hub|dsh-web-platform|dsh-web-egress-proxy|dsh-web-doc-service|dsh-web-platform-db|dsh-web-litellm-db|dsh-web-model-gateway|dsh-web-pypi|dsh-web-verdaccio|dsh-web-mock-*) ;;
        dsh-web-*) echo "Recreating user instance $nm" && docker rm -f "$cid" ;;
      esac
    done
```
> 用户刷新网页时，JupyterHub 看门狗自动以新镜像拉起实例，`start.sh` 自动识别残损 `profiles/web` 并秒级自愈全部 6 款骨架插件（左上角 `渝电小信`、左侧 `资料库 / 工具箱 / 督办 / 数字化审计`、左下角个人头像与 `退出登录 / 切换账号` 立即恢复），历史会话与资料库原件无损保留。

### 6.2 Mac 恢复连接后一键同步与收尾步骤

#### 方式 A：由本云端会话直接推送分支至 GitHub，Mac 端拉取合入（最省力）
在聊天中告知“请推送分支”，本云端智能体将把三仓 `chore/post-v3-cleanup-and-verify` 推送至远端，随后在 Mac 上执行：

```bash
for repo in dsh-web-intranet dsh-supervision dsh-audit-plugin; do
  echo "=== Syncing ${repo} ==="
  cd /path/to/${repo}
  git status -sb   # 先确认 Mac 本地无未提交改动（若有先 git stash）
  git fetch origin
  git checkout main
  git merge --ff-only origin/chore/post-v3-cleanup-and-verify
  git push origin main
done
```

#### 方式 B：Mac 合入后执行的收尾动作（约 2 分钟）

1. 在 `dsh-web-intranet` 会话中调用一次 `aoci_maintain`（并按需 `aoci_update_entry`），使 `aoci.txt` 与本轮修改的 `start.sh`、`fulfill-plugins.sh`、`preinstall-plugins.sh`、`bake-golden-profile.py`、`AccountSection.jsx`、`help_kb.py`、`isc_auth.py`、`catalog.py`、`ops_ui/panels/catalog.js`、`repo-check.py` 摘要对齐；
2. 若需在 Mac Docker Desktop（内置 Linux VM 已开启 Landlock LSM）补跑个人容器工作台真浏览器冒烟，执行 `python3 tools/verify.py smoke`；
3. 将三仓已合入的 `docs/plans/active/*.md` 按生命周期约定移入各自 `docs/plans/archive/2026-12-06-*.md`。
