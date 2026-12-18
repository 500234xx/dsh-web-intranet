"""五子栈解耦集群编排、dshctl.sh 统一运维脚本与跨版本平滑迁移工具单元测试。"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DIR = REPO_ROOT / "deploy"
STACKS_DIR = DEPLOY_DIR / "stacks"
DSHCTL_PATH = DEPLOY_DIR / "dshctl.sh"
MIGRATION_TOOL_PATH = DEPLOY_DIR / "migration-tool.py"


def _load_migration_module():
    spec = importlib.util.spec_from_file_location("migration_tool", MIGRATION_TOOL_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mig = _load_migration_module()


def _unquote_yaml_scalar(raw: str) -> Any:
    val = raw.strip()
    if val == "":
        return None
    if val == "{}":
        return {}
    if val == "[]":
        return []
    if (val.startswith('"') and val.endswith('"')) or (
        val.startswith("'") and val.endswith("'")
    ):
        return val[1:-1]
    if val.startswith("[") and val.endswith("]"):
        try:
            return json.loads(val)
        except ValueError:
            inner = val[1:-1].strip()
            if not inner:
                return []
            return [_unquote_yaml_scalar(p) for p in inner.split(",")]
    if val in ("true", "True"):
        return True
    if val in ("false", "False"):
        return False
    if val.isdigit():
        return int(val)
    return val


def _strip_inline_yaml_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def _parse_simple_yaml(path: Path) -> dict[str, Any]:
    """零第三方依赖解析本仓 Compose / Verdaccio YAML 子集（缩进映射与列表）。"""
    cleaned: list[tuple[int, str]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        no_comment = _strip_inline_yaml_comment(raw_line)
        if not no_comment.strip():
            continue
        indent = len(no_comment) - len(no_comment.lstrip(" "))
        cleaned.append((indent, no_comment.strip()))

    def parse_block(idx: int, expected_indent: int) -> tuple[Any, int]:
        if idx >= len(cleaned):
            return {}, idx
        first_indent, first_text = cleaned[idx]
        if first_indent < expected_indent:
            return {}, idx

        if first_text.startswith("- "):
            items: list[Any] = []
            while idx < len(cleaned):
                cur_indent, cur_text = cleaned[idx]
                if cur_indent < expected_indent or not cur_text.startswith("- "):
                    break
                assert cur_indent == expected_indent
                item_body = cur_text[2:].strip()
                idx += 1
                if not item_body:
                    if idx < len(cleaned) and cleaned[idx][0] > cur_indent:
                        sub_val, idx = parse_block(idx, cleaned[idx][0])
                        items.append(sub_val)
                    else:
                        items.append(None)
                elif (item_body.endswith(":") or ": " in item_body) and not (
                    item_body.startswith(("'", '"')) and item_body.endswith(("'", '"'))
                ):
                    key_part, _, rest = item_body.partition(":")
                    key = str(_unquote_yaml_scalar(key_part))
                    rest = rest.strip()
                    item_map: dict[str, Any] = {}
                    if rest:
                        item_map[key] = _unquote_yaml_scalar(rest)
                    elif idx < len(cleaned) and cleaned[idx][0] > cur_indent + 2:
                        child_val, idx = parse_block(idx, cleaned[idx][0])
                        item_map[key] = child_val
                    else:
                        item_map[key] = {}
                    if idx < len(cleaned) and cleaned[idx][0] == cur_indent + 2 and not cleaned[idx][1].startswith("- "):
                        sibling_map, idx = parse_block(idx, cur_indent + 2)
                        assert isinstance(sibling_map, dict)
                        item_map.update(sibling_map)
                    items.append(item_map)
                else:
                    items.append(_unquote_yaml_scalar(item_body))
            return items, idx

        mapping: dict[str, Any] = {}
        while idx < len(cleaned):
            cur_indent, cur_text = cleaned[idx]
            if cur_indent < expected_indent:
                break
            if cur_indent > expected_indent:
                raise AssertionError(f"YAML 缩进异常 {path}: {cur_text}")
            if cur_text.startswith("- "):
                break
            key_part, sep, rest = cur_text.partition(":")
            assert sep == ":", f"YAML 键值语法异常 {path}: {cur_text}"
            key = str(_unquote_yaml_scalar(key_part))
            rest = rest.strip()
            idx += 1
            if rest:
                mapping[key] = _unquote_yaml_scalar(rest)
            else:
                if idx < len(cleaned) and cleaned[idx][0] > cur_indent:
                    child_val, idx = parse_block(idx, cleaned[idx][0])
                    mapping[key] = child_val
                else:
                    mapping[key] = {}
        return mapping, idx

    parsed, end_idx = parse_block(0, 0)
    assert end_idx == len(cleaned)
    assert isinstance(parsed, dict)
    return parsed


def test_five_stacks_structure_paths_and_include_wrapper():
    expected_stacks = {
        "01-data": {"platform-db"},
        "02-mirrors": {"pypi", "verdaccio"},
        "03-llm-gateway": {"litellm-db", "model-gateway", "mock-llm"},
        "04-core": {"hub", "platform", "univer-collab", "doc-service", "egress-proxy", "mock-isc"},
        "05-worker": {"instance-image", "market-sync"},
    }

    root_doc = _parse_simple_yaml(DEPLOY_DIR / "docker-compose.yml")
    assert root_doc["name"] == "dsh-web"
    assert "services" not in root_doc, "根 compose 不得与 include 重复声明顶层 services，避免 Compose v2 冲突"
    assert root_doc["include"] == [
        {
            "path": [
                "./stacks/01-data/compose.yml",
                "./stacks/02-mirrors/compose.yml",
                "./stacks/03-llm-gateway/compose.yml",
                "./stacks/04-core/compose.yml",
                "./stacks/05-worker/compose.yml",
                "./stacks/single-host-deps.yml",
            ]
        }
    ]
    deps_doc = _parse_simple_yaml(STACKS_DIR / "single-host-deps.yml")
    assert set((deps_doc.get("services") or {}).keys()) == {"platform", "hub", "market-sync"}

    all_volumes: set[str] = set()
    stack_docs: dict[str, dict[str, Any]] = {}

    for stack_name, expected_services in expected_stacks.items():
        compose_path = STACKS_DIR / stack_name / "compose.yml"
        assert compose_path.is_file(), f"缺少子栈编排文件: {compose_path}"
        doc = _parse_simple_yaml(compose_path)
        stack_docs[stack_name] = doc

        assert doc["name"] == "dsh-web"
        services = doc.get("services") or {}
        assert set(services.keys()) == expected_services

        # 栈内 depends_on 不允许引用栈外服务，确保分栈独立 config / up 合法
        for svc_name, svc_cfg in services.items():
            deps = svc_cfg.get("depends_on") or {}
            if isinstance(deps, dict):
                dep_names = set(deps.keys())
            else:
                dep_names = set(deps)
            assert dep_names.issubset(expected_services), (
                f"{stack_name}/{svc_name} 引用了跨栈服务: {dep_names - expected_services}"
            )

            # 校验 build.context 与 additional_contexts 相对路径存在
            build_cfg = svc_cfg.get("build")
            if isinstance(build_cfg, str):
                ctx_path = (compose_path.parent / build_cfg).resolve()
                assert ctx_path.is_dir(), f"{stack_name}/{svc_name} build 路径不存在: {ctx_path}"
            elif isinstance(build_cfg, dict):
                ctx_rel = build_cfg.get("context")
                assert isinstance(ctx_rel, str) and ctx_rel
                ctx_path = (compose_path.parent / ctx_rel).resolve()
                assert ctx_path.is_dir(), f"{stack_name}/{svc_name} build.context 不存在: {ctx_path}"
                for ctx_alias, extra_rel in (build_cfg.get("additional_contexts") or {}).items():
                    extra_path = (compose_path.parent / extra_rel).resolve()
                    assert extra_path.exists(), (
                        f"{stack_name}/{svc_name} additional_contexts.{ctx_alias} 不存在: {extra_path}"
                    )

            # 校验相对 bind mount 源路径存在
            for vol_spec in svc_cfg.get("volumes") or []:
                assert isinstance(vol_spec, str)
                src = vol_spec.split(":", 1)[0]
                if src.startswith("."):
                    bind_path = (compose_path.parent / src).resolve()
                    assert bind_path.exists(), (
                        f"{stack_name}/{svc_name} bind 挂载源不存在: {bind_path}"
                    )

        nets = doc.get("networks") or {}
        if "internal" in nets:
            assert nets["internal"]["name"] == "dsh-web-internal"
            assert nets["internal"]["internal"] is True
        if "egress" in nets:
            assert nets["egress"]["name"] == "dsh-web-egress"

        for vol_name in (doc.get("volumes") or {}).keys():
            all_volumes.add(vol_name)

    # 持久卷集合与原线上编排完全一致（移除 onlyoffice-data，含 dsh-catalog-media / dsh-workshop-bundles / univer-collab-data / dsh-shared-library）
    assert all_volumes == {
        "platform-db-data",
        "litellm-db-data",
        "hub-data",
        "pypi-data",
        "verdaccio-data",
        "dsh-catalog-media",
        "dsh-workshop-bundles",
        "univer-collab-data",
        "dsh-shared-library",
    }

    # 核对各子栈核心契约细节
    db_ports = stack_docs["01-data"]["services"]["platform-db"]["ports"]
    assert any("DSH_DB_EXPOSE_PORT" in p and ":5432" in p for p in db_ports)

    core_svcs = stack_docs["04-core"]["services"]
    hub_env = core_svcs["hub"]["environment"]
    assert hub_env["DSH_IDLE_TIMEOUT"] == "${DSH_IDLE_TIMEOUT:-86400}"
    assert "DSH_DOCKER_HOST" in hub_env
    assert "DSH_INSTANCE_PLATFORM_URL" in hub_env
    assert "DSH_INSTANCE_HUB_API_URL" in hub_env
    assert "DSH_INSTANCE_EGRESS_PROXY_URL" in hub_env
    assert "DSH_INSTANCE_LLM_GATEWAY_URL" in hub_env
    assert "DSH_INSTANCE_PYPI_URL" in hub_env
    assert "DSH_INSTANCE_NPM_REGISTRY" in hub_env
    assert hub_env["DSH_EGRESS_NETWORK"] == "${DSH_EGRESS_NETWORK:-dsh-web-egress}"
    assert any("DSH_HUB_API_PORT" in p and ":8081" in p for p in core_svcs["hub"]["ports"])
    assert any("DSH_PLATFORM_PORT" in p and ":8000" in p for p in core_svcs["platform"]["ports"])
    assert any("DSH_EGRESS_PORT" in p and ":3128" in p for p in core_svcs["egress-proxy"]["ports"])

    plat_cfg = core_svcs["platform"]
    plat_env = plat_cfg["environment"]
    for cross_host_var in (
        "DSH_DB_URL",
        "DSH_PYPI_INTERNAL_URL",
        "DSH_VERDACCIO_URL",
        "DSH_LLM_GATEWAY_URL",
    ):
        assert cross_host_var in plat_env
    assert "../../plugins-manifest.json:/app/plugins-manifest.json:ro" in (
        plat_cfg.get("volumes") or []
    )

    worker_svcs = stack_docs["05-worker"]["services"]
    inst_build = worker_svcs["instance-image"]["build"]
    assert inst_build["context"] == "../../instance"
    assert inst_build["additional_contexts"] == {"deploy_root": "../.."}
    assert "dsh-web-instance:0.3.0-rc.4" in worker_svcs["instance-image"]["image"]
    assert "MARKET_BOT_PASSWORD" in worker_svcs["market-sync"]["environment"]

    # Verdaccio 离线零公网穿透与 market-bot 唯一账号锁死发布策略核验
    verdaccio_cfg = _parse_simple_yaml(DEPLOY_DIR / "verdaccio" / "config.yaml")
    assert verdaccio_cfg["uplinks"] == {}
    assert verdaccio_cfg["auth"]["htpasswd"]["max_users"] == 1
    pkg_all = verdaccio_cfg["packages"]["**"]
    assert pkg_all["publish"] == "market-bot"
    assert pkg_all["unpublish"] == "market-bot"

    # 若当前环境装有 docker compose v2 CLI，则离线运行 config 校验 YAML 合法性（零容器运行）
    if shutil.which("docker"):
        probe = subprocess.run(
            ["docker", "compose", "version"],
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode == 0:
            for stack_name in expected_stacks:
                res = subprocess.run(
                    [
                        "docker",
                        "compose",
                        "-f",
                        f"stacks/{stack_name}/compose.yml",
                        "--env-file",
                        ".env.example",
                        "config",
                        "--quiet",
                    ],
                    cwd=DEPLOY_DIR,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                assert res.returncode == 0, f"{stack_name} compose config 失败: {res.stderr}"

            root_res = subprocess.run(
                [
                    "docker",
                    "compose",
                    "--env-file",
                    ".env.example",
                    "config",
                    "--quiet",
                ],
                cwd=DEPLOY_DIR,
                capture_output=True,
                text=True,
                check=False,
            )
            assert root_res.returncode == 0, f"根 compose config 失败: {root_res.stderr}"

            e2e_res = subprocess.run(
                [
                    "docker",
                    "compose",
                    "-f",
                    "docker-compose.yml",
                    "-f",
                    "../tests/e2e/docker-compose.test.yml",
                    "--env-file",
                    ".env.example",
                    "config",
                    "--quiet",
                ],
                cwd=DEPLOY_DIR,
                capture_output=True,
                text=True,
                check=False,
            )
            assert e2e_res.returncode == 0, f"根 + e2e 覆盖 compose config 失败: {e2e_res.stderr}"


def test_zero_onlyoffice_and_vault_residue_in_cluster_configs():
    checked_files = [
        DEPLOY_DIR / "docker-compose.yml",
        DEPLOY_DIR / ".env.example",
        DEPLOY_DIR / "verdaccio" / "config.yaml",
        DSHCTL_PATH,
        STACKS_DIR / "single-host-deps.yml",
        *(STACKS_DIR / s / "compose.yml" for s in (
            "01-data",
            "02-mirrors",
            "03-llm-gateway",
            "04-core",
            "05-worker",
        )),
    ]
    for fpath in checked_files:
        text = fpath.read_text(encoding="utf-8")
        lower = text.lower()
        assert "onlyoffice" not in lower, f"{fpath} 残留 onlyoffice 配置"
        assert "vault" not in lower, f"{fpath} 残留废弃 VAULT 配置"

    env_text = (DEPLOY_DIR / ".env.example").read_text(encoding="utf-8")
    assert "DSH_IDLE_TIMEOUT=86400" in env_text
    assert "DSH_DOCKER_HOST=" in env_text


@pytest.mark.linux_only
def test_dshctl_syntax_help_and_dependency_order(tmp_path: Path):
    assert DSHCTL_PATH.is_file()
    assert os.access(DSHCTL_PATH, os.X_OK), "deploy/dshctl.sh 必须具备可执行权限"
    script_text = DSHCTL_PATH.read_text(encoding="utf-8")
    assert "set -euo pipefail" in script_text

    syntax = subprocess.run(
        ["bash", "-n", str(DSHCTL_PATH)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert syntax.returncode == 0, syntax.stderr

    help_res = subprocess.run(
        [str(DSHCTL_PATH), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_res.returncode == 0
    for keyword in (
        "up",
        "down",
        "restart",
        "status",
        "logs",
        "build",
        "all",
        "data",
        "mirrors",
        "llm",
        "core",
        "worker",
        "export",
        "import",
    ):
        assert keyword in help_res.stdout

    bad_target = subprocess.run(
        [str(DSHCTL_PATH), "up", "nonexistent-stack"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_target.returncode != 0

    # 用伪造 docker CLI 记录命令调用序列（绝不触碰真实 Docker 守护进程）
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log_file = tmp_path / "docker_calls.log"
    fake_docker = fake_bin / "docker"
    fake_docker.write_text(
        "#!/usr/bin/env bash\n"
        f'printf "%s\\n" "$*" >> "{log_file}"\n'
        'if [[ "${1:-}" == "network" && "${2:-}" == "inspect" ]]; then\n'
        "  exit 1\n"
        "fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_docker.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
    env["DSH_ENV_FILE"] = str(DEPLOY_DIR / ".env.example")

    up_all = subprocess.run(
        [str(DSHCTL_PATH), "up", "all"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert up_all.returncode == 0, up_all.stderr

    calls = log_file.read_text(encoding="utf-8").splitlines()
    assert any("network create" in c and "--internal" in c and "dsh-web-internal" in c for c in calls)
    assert any("network create" in c and "dsh-web-egress" in c for c in calls)

    compose_ups = [c for c in calls if c.startswith("compose ") and " up " in c]
    assert len(compose_ups) == 5
    expected_order = [
        "stacks/01-data/compose.yml",
        "stacks/02-mirrors/compose.yml",
        "stacks/03-llm-gateway/compose.yml",
        "stacks/05-worker/compose.yml",
        "stacks/04-core/compose.yml",
    ]
    for actual_call, expected_fragment in zip(compose_ups, expected_order):
        assert expected_fragment in actual_call


def _create_legacy_v20_schema_and_seed(db_url: str) -> None:
    """构建含全部 15 张核心表 + 旧版废弃列（onlyoffice_*, vault_*）的源库并灌入测试数据。"""
    engine = sa.create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(sa.text(
            "CREATE TABLE isc_bizorgs ("
            " bizorg_id TEXT PRIMARY KEY,"
            " bizorg_name TEXT NOT NULL,"
            " parent_bizorg_id TEXT NOT NULL DEFAULT '',"
            " bizorg_type TEXT NOT NULL DEFAULT '',"
            " is_deleted INTEGER NOT NULL DEFAULT 0,"
            " raw JSON)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE isc_users ("
            " user_id TEXT PRIMARY KEY,"
            " login_name TEXT NOT NULL,"
            " real_name TEXT NOT NULL,"
            " user_status TEXT NOT NULL DEFAULT '1',"
            " bizorg_id TEXT NOT NULL DEFAULT '',"
            " vault_ciphertext TEXT NOT NULL DEFAULT '',"
            " isc_vault_enabled INTEGER NOT NULL DEFAULT 1,"
            " raw JSON)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE isc_user_orgs ("
            " user_id TEXT NOT NULL,"
            " bizorg_id TEXT NOT NULL,"
            " is_primary INTEGER NOT NULL DEFAULT 0,"
            " PRIMARY KEY (user_id, bizorg_id))"
        ))
        conn.execute(sa.text(
            "CREATE TABLE platform_user_roles ("
            " username TEXT NOT NULL,"
            " role TEXT NOT NULL,"
            " PRIMARY KEY (username, role))"
        ))
        conn.execute(sa.text(
            "CREATE TABLE platform_config ("
            " key TEXT PRIMARY KEY,"
            " value TEXT NOT NULL,"
            " updated_by TEXT NOT NULL DEFAULT '',"
            " updated_at TEXT NOT NULL DEFAULT '')"
        ))
        conn.execute(sa.text(
            "CREATE TABLE platform_services ("
            " name TEXT PRIMARY KEY,"
            " url TEXT NOT NULL,"
            " title TEXT NOT NULL DEFAULT '',"
            " token TEXT NOT NULL)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE catalog_items ("
            " item TEXT PRIMARY KEY,"
            " category TEXT NOT NULL,"
            " kind TEXT NOT NULL,"
            " title TEXT NOT NULL,"
            " default_enabled INTEGER NOT NULL DEFAULT 0,"
            " spec TEXT NOT NULL DEFAULT '{}')"
        ))
        conn.execute(sa.text(
            "CREATE TABLE user_enables ("
            " username TEXT NOT NULL,"
            " item TEXT NOT NULL,"
            " state TEXT NOT NULL DEFAULT 'enabled',"
            " PRIMARY KEY (username, item))"
        ))
        conn.execute(sa.text(
            "CREATE TABLE workshop_items ("
            " id INTEGER PRIMARY KEY,"
            " username TEXT NOT NULL,"
            " category TEXT NOT NULL,"
            " slug TEXT NOT NULL,"
            " title TEXT NOT NULL,"
            " spec TEXT NOT NULL DEFAULT '{}',"
            " UNIQUE (username, category, slug))"
        ))
        conn.execute(sa.text(
            "CREATE TABLE publish_requests ("
            " id INTEGER PRIMARY KEY,"
            " username TEXT NOT NULL,"
            " category TEXT NOT NULL,"
            " slug TEXT NOT NULL,"
            " title TEXT NOT NULL,"
            " status TEXT NOT NULL DEFAULT 'pending')"
        ))
        conn.execute(sa.text(
            "CREATE TABLE egress_whitelist ("
            " id INTEGER PRIMARY KEY,"
            " target TEXT NOT NULL UNIQUE,"
            " port INTEGER,"
            " enabled INTEGER NOT NULL DEFAULT 1)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE library_docs ("
            " id TEXT PRIMARY KEY,"
            " space_id TEXT NOT NULL,"
            " title TEXT NOT NULL,"
            " content_text TEXT NOT NULL DEFAULT '',"
            " onlyoffice_doc_key TEXT NOT NULL DEFAULT '',"
            " onlyoffice_session_url TEXT NOT NULL DEFAULT '')"
        ))
        conn.execute(sa.text(
            "CREATE TABLE library_doc_chunks ("
            " id INTEGER PRIMARY KEY,"
            " doc_id TEXT NOT NULL,"
            " space_id TEXT NOT NULL,"
            " chunk_index INTEGER NOT NULL,"
            " content TEXT NOT NULL)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE action_log ("
            " id INTEGER PRIMARY KEY,"
            " at TEXT NOT NULL,"
            " actor TEXT NOT NULL,"
            " action TEXT NOT NULL,"
            " target TEXT NOT NULL,"
            " detail TEXT NOT NULL)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE audit_browser_frames ("
            " id INTEGER PRIMARY KEY,"
            " actor TEXT NOT NULL,"
            " session_id TEXT NOT NULL,"
            " step_summary TEXT NOT NULL,"
            " vault_autofill_used INTEGER NOT NULL DEFAULT 0)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE platform_disabled_users ("
            " username TEXT PRIMARY KEY,"
            " disabled_by TEXT NOT NULL DEFAULT '',"
            " disabled_at TEXT NOT NULL DEFAULT '')"
        ))
        conn.execute(sa.text(
            "CREATE TABLE mirror_package_meta ("
            " ecosystem TEXT NOT NULL,"
            " pkg_name TEXT NOT NULL,"
            " category TEXT NOT NULL DEFAULT '',"
            " featured INTEGER NOT NULL DEFAULT 0,"
            " PRIMARY KEY (ecosystem, pkg_name))"
        ))
        conn.execute(sa.text(
            "CREATE TABLE mirror_requests ("
            " id INTEGER PRIMARY KEY,"
            " ecosystem TEXT NOT NULL,"
            " pkg_name TEXT NOT NULL,"
            " reason TEXT NOT NULL DEFAULT '',"
            " status TEXT NOT NULL DEFAULT 'pending')"
        ))
        conn.execute(sa.text(
            "CREATE TABLE egress_settings ("
            " key TEXT PRIMARY KEY,"
            " value TEXT NOT NULL)"
        ))

        conn.execute(
            sa.text("INSERT INTO isc_bizorgs VALUES ('o1', '信息通信分公司', '', '1', 0, :raw)"),
            {"raw": json.dumps({"ORG_CODE": "SGCC-XT"}, ensure_ascii=False)},
        )
        conn.execute(
            sa.text(
                "INSERT INTO isc_users VALUES "
                "('u1', 'dengjunlin', '邓俊林', '1', 'o1', 'legacy-cipher-xyz', 1, :raw)"
            ),
            {"raw": json.dumps({"EMPLOY_NO": "10086"}, ensure_ascii=False)},
        )
        conn.execute(sa.text("INSERT INTO isc_user_orgs VALUES ('u1', 'o1', 1)"))
        conn.execute(sa.text("INSERT INTO platform_user_roles VALUES ('dengjunlin', 'platform-admin')"))
        conn.execute(
            sa.text(
                "INSERT INTO platform_config VALUES "
                "('platform_access_policy', :v, 'dengjunlin', :at)"
            ),
            {"v": '{"mode":"scoped","org_ids":["o1"]}', "at": "2026-11-30T10:00:00Z"},
        )
        conn.execute(
            sa.text(
                "INSERT INTO platform_services VALUES ('supervision', :u, '督办', 'svc-tok-1')"
            ),
            {"u": "http://supervision:8000"},
        )
        conn.execute(
            sa.text(
                "INSERT INTO catalog_items VALUES "
                "('skill-platform-help', 'skill', 'skill', '平台使用帮助', 1, :spec)"
            ),
            {"spec": '{"builtin":true}'},
        )
        conn.execute(sa.text(
            "INSERT INTO user_enables VALUES ('dengjunlin', 'dsh-univer-office', 'enabled')"
        ))
        conn.execute(sa.text(
            "INSERT INTO workshop_items VALUES (1, 'dengjunlin', 'preset', 'weekly-bot', '周报助手', '{}')"
        ))
        conn.execute(sa.text(
            "INSERT INTO publish_requests VALUES (1, 'dengjunlin', 'preset', 'weekly-bot', '周报助手', 'approved')"
        ))
        conn.execute(sa.text(
            "INSERT INTO egress_whitelist VALUES (10, 'intranet.sgcc.com.cn', 443, 1)"
        ))
        conn.execute(
            sa.text(
                "INSERT INTO library_docs VALUES "
                "('doc-1', :sp, '季度总结.md', '# 总结正文', 'oo-legacy-key', :oo_url)"
            ),
            {"sp": "personal:dengjunlin", "oo_url": "http://onlyoffice/old"},
        )
        conn.execute(
            sa.text(
                "INSERT INTO library_doc_chunks VALUES (1, 'doc-1', :sp, 0, '总结正文分块')"
            ),
            {"sp": "personal:dengjunlin"},
        )
        conn.execute(
            sa.text(
                "INSERT INTO action_log VALUES (1, :at, 'dengjunlin', 'login', 'account', '{}')"
            ),
            {"at": "2026-11-30T10:01:00Z"},
        )
        conn.execute(sa.text(
            "INSERT INTO audit_browser_frames VALUES (1, 'dengjunlin', 'sess-1', '已完成人工登录，继续任务', 1)"
        ))
        conn.execute(sa.text(
            "INSERT INTO platform_disabled_users VALUES ('retired_u', 'dengjunlin', '2026-11-30T10:02:00Z')"
        ))
        conn.execute(sa.text(
            "INSERT INTO mirror_package_meta VALUES ('pypi', 'openpyxl', '办公与文档', 1)"
        ))
        conn.execute(sa.text(
            "INSERT INTO mirror_requests VALUES (1, 'pypi', 'polars', '大表高速聚合分析', 'pending')"
        ))
        conn.execute(sa.text(
            "INSERT INTO egress_settings VALUES ('mode', 'open')"
        ))
    engine.dispose()


def _create_upgraded_v21_schema(db_url: str) -> None:
    """构建跨版本升级后的目标库：移除全部 onlyoffice/vault 旧列，新增可空列、默认列与非空列，并预埋冲突行。"""
    engine = sa.create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(sa.text(
            "CREATE TABLE isc_bizorgs ("
            " bizorg_id TEXT PRIMARY KEY,"
            " bizorg_name TEXT NOT NULL,"
            " parent_bizorg_id TEXT NOT NULL DEFAULT '',"
            " bizorg_type TEXT NOT NULL DEFAULT '',"
            " is_deleted INTEGER NOT NULL DEFAULT 0,"
            " short_name TEXT,"
            " raw JSON)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE isc_users ("
            " user_id TEXT PRIMARY KEY,"
            " login_name TEXT NOT NULL,"
            " real_name TEXT NOT NULL,"
            " user_status TEXT NOT NULL DEFAULT '1',"
            " bizorg_id TEXT NOT NULL DEFAULT '',"
            " employ_no TEXT NOT NULL DEFAULT '未配置',"
            " keep_alive_note TEXT,"
            " raw JSON)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE isc_user_orgs ("
            " user_id TEXT NOT NULL,"
            " bizorg_id TEXT NOT NULL,"
            " is_primary INTEGER NOT NULL DEFAULT 0,"
            " update_date TEXT NOT NULL DEFAULT '',"
            " PRIMARY KEY (user_id, bizorg_id))"
        ))
        conn.execute(sa.text(
            "CREATE TABLE platform_user_roles ("
            " username TEXT NOT NULL,"
            " role TEXT NOT NULL,"
            " PRIMARY KEY (username, role))"
        ))
        conn.execute(sa.text(
            "CREATE TABLE platform_config ("
            " key TEXT PRIMARY KEY,"
            " value TEXT NOT NULL,"
            " updated_by TEXT NOT NULL DEFAULT '',"
            " updated_at TEXT NOT NULL DEFAULT '')"
        ))
        conn.execute(sa.text(
            "CREATE TABLE platform_services ("
            " name TEXT PRIMARY KEY,"
            " url TEXT NOT NULL,"
            " healthz TEXT NOT NULL DEFAULT '/healthz',"
            " title TEXT NOT NULL DEFAULT '',"
            " token TEXT NOT NULL)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE catalog_items ("
            " item TEXT PRIMARY KEY,"
            " category TEXT NOT NULL,"
            " kind TEXT NOT NULL,"
            " title TEXT NOT NULL,"
            " default_enabled INTEGER NOT NULL DEFAULT 0,"
            " spec TEXT NOT NULL DEFAULT '{}',"
            " license TEXT NOT NULL)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE user_enables ("
            " username TEXT NOT NULL,"
            " item TEXT NOT NULL,"
            " state TEXT NOT NULL DEFAULT 'enabled',"
            " updated_at TEXT,"
            " PRIMARY KEY (username, item))"
        ))
        conn.execute(sa.text(
            "CREATE TABLE workshop_items ("
            " id INTEGER PRIMARY KEY,"
            " username TEXT NOT NULL,"
            " category TEXT NOT NULL,"
            " slug TEXT NOT NULL,"
            " title TEXT NOT NULL,"
            " spec TEXT NOT NULL DEFAULT '{}',"
            " UNIQUE (username, category, slug))"
        ))
        conn.execute(sa.text(
            "CREATE TABLE publish_requests ("
            " id INTEGER PRIMARY KEY,"
            " username TEXT NOT NULL,"
            " category TEXT NOT NULL,"
            " slug TEXT NOT NULL,"
            " title TEXT NOT NULL,"
            " status TEXT NOT NULL DEFAULT 'pending')"
        ))
        conn.execute(sa.text(
            "CREATE TABLE egress_whitelist ("
            " id INTEGER PRIMARY KEY,"
            " target TEXT NOT NULL UNIQUE,"
            " port INTEGER,"
            " rule_type TEXT NOT NULL DEFAULT 'allow',"
            " enabled INTEGER NOT NULL DEFAULT 1)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE library_docs ("
            " id TEXT PRIMARY KEY,"
            " space_id TEXT NOT NULL,"
            " parent_id TEXT NOT NULL DEFAULT '',"
            " title TEXT NOT NULL,"
            " content_text TEXT NOT NULL DEFAULT '')"
        ))
        conn.execute(sa.text(
            "CREATE TABLE library_doc_chunks ("
            " id INTEGER PRIMARY KEY,"
            " doc_id TEXT NOT NULL,"
            " space_id TEXT NOT NULL,"
            " chunk_index INTEGER NOT NULL,"
            " heading TEXT NOT NULL DEFAULT '',"
            " content TEXT NOT NULL)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE action_log ("
            " id INTEGER PRIMARY KEY,"
            " at TEXT NOT NULL,"
            " actor TEXT NOT NULL,"
            " action TEXT NOT NULL,"
            " target TEXT NOT NULL,"
            " detail TEXT NOT NULL,"
            " preset_id TEXT NOT NULL DEFAULT '')"
        ))
        conn.execute(sa.text(
            "CREATE TABLE audit_browser_frames ("
            " id INTEGER PRIMARY KEY,"
            " actor TEXT NOT NULL,"
            " session_id TEXT NOT NULL,"
            " step_summary TEXT NOT NULL,"
            " created_at TEXT)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE platform_disabled_users ("
            " username TEXT PRIMARY KEY,"
            " disabled_by TEXT NOT NULL DEFAULT '',"
            " disabled_at TEXT NOT NULL DEFAULT '')"
        ))
        conn.execute(sa.text(
            "CREATE TABLE mirror_package_meta ("
            " ecosystem TEXT NOT NULL,"
            " pkg_name TEXT NOT NULL,"
            " category TEXT NOT NULL DEFAULT '',"
            " featured INTEGER NOT NULL DEFAULT 0,"
            " description TEXT NOT NULL DEFAULT '',"
            " PRIMARY KEY (ecosystem, pkg_name))"
        ))
        conn.execute(sa.text(
            "CREATE TABLE mirror_requests ("
            " id INTEGER PRIMARY KEY,"
            " ecosystem TEXT NOT NULL,"
            " pkg_name TEXT NOT NULL,"
            " reason TEXT NOT NULL DEFAULT '',"
            " status TEXT NOT NULL DEFAULT 'pending',"
            " requester TEXT NOT NULL DEFAULT '')"
        ))
        conn.execute(sa.text(
            "CREATE TABLE egress_settings ("
            " key TEXT PRIMARY KEY,"
            " value TEXT NOT NULL)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE automation_keys ("
            " id TEXT PRIMARY KEY,"
            " name TEXT NOT NULL DEFAULT '',"
            " token_prefix TEXT NOT NULL DEFAULT '',"
            " token_sha256 TEXT NOT NULL DEFAULT '',"
            " scopes_json TEXT NOT NULL DEFAULT '[]',"
            " subjects_json TEXT NOT NULL DEFAULT '[\"*\"]')"
        ))
        conn.execute(sa.text(
            "CREATE TABLE user_capability_grants ("
            " username TEXT NOT NULL,"
            " item_id TEXT NOT NULL,"
            " granted_at TEXT,"
            " granted_by TEXT,"
            " PRIMARY KEY (username, item_id))"
        ))
        conn.execute(sa.text(
            "CREATE TABLE platform_user_access ("
            " username TEXT PRIMARY KEY,"
            " allowed INTEGER NOT NULL DEFAULT 1,"
            " note TEXT,"
            " updated_by TEXT,"
            " updated_at TEXT)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE open_service_categories ("
            " category_id TEXT PRIMARY KEY,"
            " title TEXT NOT NULL,"
            " sort_order INTEGER NOT NULL DEFAULT 100,"
            " updated_at TEXT)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE usage_daily ("
            " day TEXT NOT NULL,"
            " item_kind TEXT NOT NULL,"
            " item_id TEXT NOT NULL,"
            " username TEXT NOT NULL,"
            " unit_name TEXT,"
            " dept_name TEXT,"
            " call_count INTEGER NOT NULL DEFAULT 1,"
            " PRIMARY KEY (day, item_kind, item_id, username))"
        ))
        conn.execute(sa.text(
            "CREATE TABLE feedback_tickets ("
            " ticket_id TEXT PRIMARY KEY,"
            " username TEXT NOT NULL,"
            " session_id TEXT,"
            " preset_id TEXT,"
            " category TEXT,"
            " content TEXT NOT NULL,"
            " error_summary TEXT,"
            " status TEXT NOT NULL DEFAULT 'open',"
            " admin_reply TEXT,"
            " created_at TEXT NOT NULL,"
            " updated_at TEXT NOT NULL)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE agent_async_jobs ("
            " job_id TEXT PRIMARY KEY,"
            " username TEXT NOT NULL,"
            " session_id TEXT,"
            " preset_id TEXT,"
            " status TEXT NOT NULL,"
            " reply TEXT,"
            " deliverables_json TEXT,"
            " error TEXT,"
            " created_at TEXT NOT NULL,"
            " finished_at TEXT)"
        ))

        # 预置旧值与次级唯一键冲突种子，验证按主键/唯一键幂等 Upsert 覆盖恢复
        conn.execute(
            sa.text(
                "INSERT INTO platform_config VALUES ('platform_access_policy', :v, 'seed', '')"
            ),
            {"v": '{"mode":"all"}'},
        )
        conn.execute(sa.text(
            "INSERT INTO egress_whitelist (id, target, port, rule_type, enabled) "
            "VALUES (1, 'intranet.sgcc.com.cn', 80, 'allow', 0)"
        ))
    from app.collab import CollabStore, LibraryShareStore
    from app.kb_bridge import UserKbTokenStore
    from app.library import LibraryStore
    from app.schedule_wake import ScheduleWakeStore

    LibraryShareStore(engine, CollabStore(engine)).ensure()
    LibraryStore(engine).ensure()
    ScheduleWakeStore(engine).ensure()
    UserKbTokenStore(engine).ensure()
    engine.dispose()


@pytest.mark.linux_only
def test_migration_export_wipe_schema_evolution_and_idempotent_import(tmp_path: Path):
    src_db = f"sqlite:///{tmp_path / 'src_v20.db'}"
    dst_db = f"sqlite:///{tmp_path / 'dst_v21.db'}"
    archive_path = tmp_path / "backups" / "dsh-mig-210.tar.gz"

    _create_legacy_v20_schema_and_seed(src_db)

    # 通过 dshctl.sh CLI 驱动导出
    exp_res = subprocess.run(
        [
            str(DSHCTL_PATH),
            "export",
            str(archive_path),
            "--db-url",
            src_db,
            "--skip-volumes",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert exp_res.returncode == 0, exp_res.stderr
    assert archive_path.is_file()

    with tarfile.open(archive_path, mode="r:gz") as tf:
        manifest_bytes = tf.extractfile("manifest.json").read()
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    v22_new_tables = {
        "automation_keys",
        "user_capability_grants",
        "platform_user_access",
        "open_service_categories",
        "usage_daily",
        "feedback_tickets",
        "agent_async_jobs",
        "collab_docs",
        "collab_acl",
        "collab_snapshots",
        "library_shares",
        "library_share_acl",
        "library_share_files",
        "library_folder_index",
        "library_doc_index",
        "user_schedule_states",
        "user_kb_tokens",
    }
    assert manifest["schema_version"] == "2.2.0"
    assert set(manifest["tables"].keys()) == set(mig.CORE_TABLES)
    for tname, count in manifest["tables"].items():
        expected_cnt = 0 if tname in v22_new_tables else 1
        assert count == expected_cnt, f"{tname} 导出计数异常: {count}"
    assert len(manifest["files"]) == len(mig.CORE_TABLES)

    # 源库清空后再建异构 v2.2 新库，验证跨版本自适应导入与二次重复导入幂等性
    _create_upgraded_v21_schema(dst_db)

    for attempt in range(2):
        imp_res = subprocess.run(
            [
                str(DSHCTL_PATH),
                "import",
                str(archive_path),
                "--db-url",
                dst_db,
                "--skip-volumes",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert imp_res.returncode == 0, f"第 {attempt + 1} 次导入失败: {imp_res.stderr}"

    dst_engine = sa.create_engine(dst_db)
    with dst_engine.connect() as conn:
        for table_name in mig.CORE_TABLES:
            cnt = conn.execute(sa.text(f'SELECT COUNT(*) FROM "{table_name}"')).scalar_one()
            expected_cnt = 0 if table_name in v22_new_tables else 1
            assert cnt == expected_cnt, f"{table_name} 恢复行数不符: {cnt}"

        user_row = conn.execute(
            sa.text("SELECT login_name, real_name, employ_no, keep_alive_note, raw FROM isc_users WHERE user_id='u1'")
        ).mappings().one()
        assert user_row["login_name"] == "dengjunlin"
        assert user_row["real_name"] == "邓俊林"
        assert user_row["employ_no"] == "未配置"  # 新增默认列自动取 DEFAULT
        assert user_row["keep_alive_note"] is None  # 新增可空列自动兼容 NULL
        raw_val = user_row["raw"]
        if isinstance(raw_val, str):
            raw_val = json.loads(raw_val)
        assert raw_val == {"EMPLOY_NO": "10086"}

        cfg_val = conn.execute(
            sa.text("SELECT value FROM platform_config WHERE key='platform_access_policy'")
        ).scalar_one()
        assert json.loads(cfg_val) == {"mode": "scoped", "org_ids": ["o1"]}

        doc_row = conn.execute(
            sa.text("SELECT title, content_text, parent_id FROM library_docs WHERE id='doc-1'")
        ).mappings().one()
        assert doc_row["title"] == "季度总结.md"
        assert doc_row["content_text"] == "# 总结正文"
        assert doc_row["parent_id"] == ""

        egress_row = conn.execute(
            sa.text("SELECT id, port, rule_type, enabled FROM egress_whitelist WHERE target='intranet.sgcc.com.cn'")
        ).mappings().one()
        assert egress_row["id"] == 10
        assert egress_row["port"] == 443
        assert egress_row["rule_type"] == "allow"
        assert egress_row["enabled"] == 1
    dst_engine.dispose()


def test_migration_sha256_tamper_and_rogue_file_rejection(tmp_path: Path):
    src_db = f"sqlite:///{tmp_path / 'src.db'}"
    dst_db = f"sqlite:///{tmp_path / 'dst.db'}"
    _create_legacy_v20_schema_and_seed(src_db)
    _create_upgraded_v21_schema(dst_db)

    export_dir = tmp_path / "export_dir"
    mig.export_migration(export_dir, db_url=src_db, skip_volumes=True)

    # 1. 等字节数篡改 JSONL 内容（绕过长度检查，纯靠 SHA256 拦截）
    tampered_dir = tmp_path / "tampered_dir"
    shutil.copytree(export_dir, tampered_dir)
    users_jsonl = tampered_dir / "tables" / "isc_users.jsonl"
    orig_text = users_jsonl.read_text(encoding="utf-8")
    assert "dengjunlin" in orig_text
    users_jsonl.write_text(orig_text.replace("dengjunlin", "tamperedxx", 1), encoding="utf-8", newline="\n")

    tampered_tar = tmp_path / "tampered.tar.gz"
    with tarfile.open(tampered_tar, mode="w:gz") as tf:
        for item in sorted(tampered_dir.rglob("*")):
            if item.is_file():
                tf.add(item, arcname=item.relative_to(tampered_dir).as_posix())

    with pytest.raises(mig.MigrationIntegrityError, match="SHA256"):
        mig.import_migration(tampered_tar, db_url=dst_db, skip_volumes=True)

    # CLI 层同样必须非零退出拦截
    cli_res = mig.main(["import", "--input", str(tampered_tar), "--db-url", dst_db, "--skip-volumes"])
    assert cli_res != 0

    # 确认目标库未被污染（isc_users 仍为 0 行）
    dst_engine = sa.create_engine(dst_db)
    with dst_engine.connect() as conn:
        assert conn.execute(sa.text("SELECT COUNT(*) FROM isc_users")).scalar_one() == 0
    dst_engine.dispose()

    # 2. 夹带未在 manifest.json 登记的额外文件必须立即拒绝
    rogue_dir = tmp_path / "rogue_dir"
    shutil.copytree(export_dir, rogue_dir)
    (rogue_dir / "tables" / "rogue.jsonl").write_text("{}\n", encoding="utf-8", newline="\n")
    with pytest.raises(mig.MigrationIntegrityError, match="未在 manifest.json 登记"):
        mig.import_migration(rogue_dir, db_url=dst_db, skip_volumes=True)


def _build_malicious_tar(tar_path: Path, member_info: tarfile.TarInfo, payload: bytes = b"evil") -> None:
    with tarfile.open(tar_path, mode="w:gz") as tf:
        if member_info.type == tarfile.REGTYPE:
            member_info.size = len(payload)
            tf.addfile(member_info, io.BytesIO(payload))
        else:
            tf.addfile(member_info)


def test_migration_tar_slip_and_symlink_blocking(tmp_path: Path):
    dst_db = f"sqlite:///{tmp_path / 'dst_sec.db'}"
    _create_upgraded_v21_schema(dst_db)
    victim_file = tmp_path / "escaped_victim.txt"

    # 1. '..' 相对路径穿越拦截
    rel_slip_tar = tmp_path / "rel_slip.tar.gz"
    ti_rel = tarfile.TarInfo(name="../../escaped_victim.txt")
    _build_malicious_tar(rel_slip_tar, ti_rel, b"pwned")
    with pytest.raises(mig.MigrationSecurityError, match="Tar-Slip"):
        mig.import_migration(rel_slip_tar, db_url=dst_db, skip_volumes=True)
    assert not victim_file.exists()

    # 2. 绝对路径穿越拦截
    abs_slip_tar = tmp_path / "abs_slip.tar.gz"
    ti_abs = tarfile.TarInfo(name=str(victim_file))
    _build_malicious_tar(abs_slip_tar, ti_abs, b"pwned")
    with pytest.raises(mig.MigrationSecurityError, match="Tar-Slip"):
        mig.import_migration(abs_slip_tar, db_url=dst_db, skip_volumes=True)
    assert not victim_file.exists()

    # 3. 反斜杠路径穿越拦截
    bslash_tar = tmp_path / "bslash_slip.tar.gz"
    ti_bs = tarfile.TarInfo(name="tables\\..\\..\\escaped_victim.txt")
    _build_malicious_tar(bslash_tar, ti_bs, b"pwned")
    with pytest.raises(mig.MigrationSecurityError, match="Tar-Slip"):
        mig.import_migration(bslash_tar, db_url=dst_db, skip_volumes=True)

    # 4. 危险软链接（SYMTYPE）与硬链接（LNKTYPE）拦截
    sym_tar = tmp_path / "symlink_attack.tar.gz"
    ti_sym = tarfile.TarInfo(name="tables/isc_users.jsonl")
    ti_sym.type = tarfile.SYMTYPE
    ti_sym.linkname = "/etc/passwd"
    _build_malicious_tar(sym_tar, ti_sym)
    with pytest.raises(mig.MigrationSecurityError, match="Tar-Slip"):
        mig.import_migration(sym_tar, db_url=dst_db, skip_volumes=True)

    lnk_tar = tmp_path / "hardlink_attack.tar.gz"
    ti_lnk = tarfile.TarInfo(name="tables/isc_users.jsonl")
    ti_lnk.type = tarfile.LNKTYPE
    ti_lnk.linkname = "../outside"
    _build_malicious_tar(lnk_tar, ti_lnk)
    with pytest.raises(mig.MigrationSecurityError, match="Tar-Slip"):
        mig.import_migration(lnk_tar, db_url=dst_db, skip_volumes=True)

    # 5. 目录模式含软链接同样硬拦截
    bad_dir = tmp_path / "bad_input_dir"
    bad_dir.mkdir()
    outside_target = tmp_path / "secret.txt"
    outside_target.write_text("top-secret", encoding="utf-8")
    (bad_dir / "manifest.json").symlink_to(outside_target)
    with pytest.raises(mig.MigrationSecurityError, match="软链接"):
        mig.import_migration(bad_dir, db_url=dst_db, skip_volumes=True)


def test_migration_container_auto_probe_and_volume_flow_mocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """在不启动真实 Docker 容器的前提下模拟验证容器自动探测、platform-db.sql 与持久卷打包恢复链路。"""
    executed_sql: list[str] = []
    created_volumes: list[str] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        stdout_target = kwargs.get("stdout")
        if cmd[:2] == ["docker", "ps"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="dsh-web-platform-db-1\n", stderr="")
        if cmd[:2] == ["docker", "exec"] and "pg_dump" in cmd:
            assert stdout_target is not None
            stdout_target.write(b"-- PostgreSQL platform-db snapshot\nSELECT 1;\n")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr=b"")
        if cmd[:2] == ["docker", "exec"] and "psql" in cmd:
            sql_in = str(kwargs.get("input") or "")
            executed_sql.append(sql_in)
            if "FROM pg_tables" in sql_in:
                return subprocess.CompletedProcess(cmd, 0, stdout="platform_config\nplatform_user_roles\n", stderr="")
            if "information_schema.columns" in sql_in:
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout=(
                        "platform_config|key|text|NO|\n"
                        "platform_config|value|text|NO|\n"
                        "platform_user_roles|username|text|NO|\n"
                        "platform_user_roles|role|text|NO|\n"
                    ),
                    stderr="",
                )
            if "indisprimary" in sql_in and '"platform_config"' in sql_in:
                return subprocess.CompletedProcess(cmd, 0, stdout="key\n", stderr="")
            if "indisprimary" in sql_in and '"platform_user_roles"' in sql_in:
                return subprocess.CompletedProcess(cmd, 0, stdout="username\nrole\n", stderr="")
            if 'FROM (SELECT * FROM "platform_config"' in sql_in:
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout='{"key":"egress_mode","value":"open","legacy_onlyoffice":"drop-me"}\n',
                    stderr="",
                )
            if 'FROM (SELECT * FROM "platform_user_roles"' in sql_in:
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout='{"username":"admin","role":"platform-admin"}\n',
                    stderr="",
                )
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd[:3] == ["docker", "volume", "ls"]:
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout=(
                    "dsh-web_platform-db-data\n"
                    "dsh-web_pypi-data\n"
                    "dsh-web_verdaccio-data\n"
                    "dsh-web_hub-data\n"
                    "dsh-web-alice\n"
                ),
                stderr="",
            )
        if cmd[:3] == ["docker", "image", "inspect"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="[]", stderr="")
        if cmd[:3] == ["docker", "volume", "create"]:
            created_volumes.append(cmd[3])
            return subprocess.CompletedProcess(cmd, 0, stdout=cmd[3] + "\n", stderr="")
        if cmd[:2] == ["docker", "run"] and "-czf" in cmd:
            # 在宿主机备份挂载目录直接写出合法 tar.gz 模拟容器卷打包产物
            backup_mount = next(c for c in cmd if c.endswith(":/backup"))
            host_backup_dir = Path(backup_mount[:-len(":/backup")])
            out_arg = cmd[cmd.index("-czf") + 1]
            tar_file = host_backup_dir / Path(out_arg).name
            payload = b"workspace-sample"
            with tarfile.open(tar_file, mode="w:gz") as tf:
                ti = tarfile.TarInfo(name="marker.txt")
                ti.size = len(payload)
                tf.addfile(ti, io.BytesIO(payload))
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd[:2] == ["docker", "run"] and "-xzf" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        raise AssertionError(f"未预期的命令调用: {cmd}")

    monkeypatch.setattr(mig.subprocess, "run", fake_run)

    archive_out = tmp_path / "container_full.tar.gz"
    manifest = mig.export_migration(archive_out, db_url=None, skip_volumes=False)
    assert "platform-db.sql" in manifest["files"]
    vol_names = {v["logical_name"] for v in manifest["volumes"]}
    assert vol_names == {"pypi-data", "verdaccio-data", "hub-data", "dsh-web-alice"}

    result = mig.import_migration(archive_out, db_url=None, skip_volumes=False)
    assert result["restored_volumes"] == 4
    assert set(created_volumes) == {
        "dsh-web_pypi-data",
        "dsh-web_verdaccio-data",
        "dsh-web_hub-data",
        "dsh-web-alice",
    }
    batch_sql = executed_sql[-1]
    assert "ON CONFLICT (\"key\") DO UPDATE" in batch_sql
    assert "ON CONFLICT (\"username\", \"role\") DO NOTHING" in batch_sql
    assert "legacy_onlyoffice" not in batch_sql

