# 底座安全不变式定向变异验证清单（Adversarial Checklist）

本清单用于防止安全测试出现「假绿」或断言退化：在涉及准入控制、权限边界、凭据清理、受控浏览器防护、容器隔离或数据隔离的重大改动合入前，按表对 6 条底座安全不变式执行**定向变异证伪**，确认破坏单一守卫后对应测试**必然变红**。

## 执行纪律（强制）

1. **干净起点**：执行前先运行 `git status`，确保工作区无未提交改动。
2. **单点变异**：每次只注入 1 条红线的临时变异，立即运行对应的预期失败测试，核对报错信息精准命中安全断言（而非语法错误或无关导入失败）。
3. **即刻还原**：每条验证完毕立刻执行 `git checkout -- <file>` 还原生产代码，**严禁**将变异代码、注释掉的校验或临时开关带入任何提交或推送。
4. **收尾复核**：全部演练结束后确认 `git diff` 为空，并重跑 `python tools/verify.py fast` 确认 0 FAILED。

## 6 条核心安全不变式定向变异表（S1–S6）

| 红线编号 | 底座安全不变式 | 定向变异点（演练后立即还原） | 预期必须变红的测试 |
| --- | --- | --- | --- |
| `S1` | 未获准入账号绝不唤醒容器 | 在 `deploy/platform/app/foundation.py` 将 `PlatformAccessStore.check_access` 临时改为恒返 `(True, "")`；或在 `deploy/hub/isc_auth.py` 临时放行 `platform_allowed=False` | `tests/unit/test_security_compliance.py`（`test_10_platform_access_policy_dual_gate_mcp_demo_and_shanghai_time`、`test_11_...`、`test_12_...` `isc_auth` Fail-Closed 段） |
| `S2` | 非 `platform-admin` 调 `/api/admin/*` 与 `/ops` 一律返回 `403` | 在 `deploy/platform/app/main.py` 的 `_require_admin` 或 `deploy/platform/app/catalog.py` 的 `_admin` 临时移除 `platform-admin` 角色或 `source == "browser"` 校验 | `tests/unit/test_security_compliance.py`（`test_1_unauthenticated_and_2_employee_privilege_escalation`、`test_3_...` 实例令牌阻断段）+ `tests/e2e/test_g_ops.py`（`test_non_admin_rejected`） |
| `S3` | 平台数据库、配置与 API 零业务口令与退役组件残留（零 Vault / OnlyOffice） | 在迁移或运行库建回 `user_vault_credentials` 表，或在 `deploy/platform/app/main.py` 恢复 `/api/me/vault/*` 路由，或在 `deploy/.env.example` / `deploy/stacks/*/compose.yml` 写入 `DSH_VAULT_*` / `ONLYOFFICE_*` | `tests/unit/test_alembic_schema_convergence.py` + `tests/unit/test_cluster_and_migration.py`（`test_zero_onlyoffice_and_vault_residue_in_cluster_configs`）+ `tests/unit/test_security_compliance.py`（`test_7_zero_secret_echo_and_onlyoffice_ssrf_block`）+ `tests/unit/test_contracts.py` |
| `S4` | 受控浏览器硬阻断反控 `/ops`、`/services/platform` 与 `/hub/admin` | 在 `deploy/instance/browser-gate.mjs` 将 `isPlatformAdminUrl` 临时改为直接 `return false` | `tests/unit/test_browser_gate.py` + `tests/unit/test_security_compliance.py`（`test_12_audit_184_critical_high_medium_low_regressions` 中 `browser-gate` 多标签页与平台域反控段） |
| `S5` | 容器 `OUTPUT DROP` 默认拒绝、非 root 进程运行与无特权隔离 | 在 `deploy/instance/start.sh` 临时注释 `iptables -P OUTPUT DROP` 或 `DSH_CORE_OUT`；或在 `deploy/hub/guardian.py` 的 `_deploy_app` 临时放开 `privileged=True` / 去掉 `no-new-privileges:true` | `tests/e2e/test_a3_security.py`（`test_instance_processes_non_root`、`test_no_privileged_mode`、`test_network_boundary`）+ `tests/unit/test_security_compliance.py`（`test_6_...`、`test_8_...`、`test_12_...`） |
| `S6` | 跨用户个人资料库与跨组织能力目录硬隔离（A 不可读 B 资料库与未授权能力） | 在 `deploy/platform/app/library.py` 的 `search_personal` / `search_chunks` 临时移除 `space_id = personal:<username>` 过滤；或在 `deploy/platform/app/catalog.py` 移除组织子树 ACL 校验 | `tests/unit/test_library_personal_sync.py`（`test_personal_library_strict_cross_user_isolation_and_mcp_tools`）+ `tests/unit/test_security_compliance.py`（`test_3_cross_org_isolation_4_header_spoofing_5_instance_write_block`） |

## 演练留痕记录

| 日期 | 基线 SHA | 演练条目 | 触发失败的测试与断言摘要 | 还原后 `verify fast` | 执行人 |
| --- | --- | --- | --- | --- | --- |
| _YYYY-MM-DD_ | _`commit`_ | _`S1..S6`_ | _记录实际变红用例名与失败原因_ | _`PASS (0 FAILED)`_ | _姓名_ |
