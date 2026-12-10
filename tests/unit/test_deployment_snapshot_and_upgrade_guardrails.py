"""脱敏部署实况快照引擎、dshctl snapshot / doctor K8s 撞口检测、托管业务应用卷备份与 install.sh 升级零数据破坏护栏单测。"""

from __future__ import annotations

import importlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DIR = REPO_ROOT / "deploy"
PLATFORM_DIR = DEPLOY_DIR / "platform"

if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))


def _load_script_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_deployment_snapshot_scrubs_secrets_and_redacts_ips():
    """验证部署快照引擎严格清除所有明文密钥/Header值/员工PII，并支持非回环 IPv4 确定性脱敏。"""
    from app.deployment_snapshot import (
        build_runtime_snapshot,
        render_snapshot_markdown,
        sanitize_env_value,
        sanitize_url,
    )

    assert "secret" not in sanitize_url("http://user:supersecret@198.51.100.10:8080/llm?api_key=abc123")
    assert sanitize_env_value("DSH_PLATFORM_API_TOKEN", "dsh-pf-1234567890abcdef").startswith("[已配置")
    assert sanitize_env_value("TSAK_HEADER_SECRET", "my-raw-tsak-secret").startswith("[已配置")
    assert sanitize_env_value("DSH_PUBLIC_PORT", "28081") == "28081"

    snap = build_runtime_snapshot(
        platform_version="1.1.2",
        product_name="渝电小信",
        public_origin="http://198.51.100.10:28081",
        directory_snap={
            "orgs": [{"bizorg_id": "o1", "bizorg_name": "测试中心"}],
            "users": [
                {
                    "login_name": "u_staff_01",
                    "real_name": "张三绝密姓名",
                    "mobile": "13800138000",
                    "email": "secret-staff@example.local",
                }
            ],
        },
        admin_usernames=["ops_admin"],
        model_pool={
            "qwen-fast": {
                "id": "qwen-fast",
                "name": "极速测试",
                "upstream": "qwen-fast-v1",
                "protocol": "openai",
                "auth_mode": "custom_headers",
                "endpoint_url": "http://198.51.100.20:18064/llm/fast",
                "api_key": "sk-must-never-appear-anywhere",
                "headers": {"TSAK-Authorization": "TOP-SECRET-TSAK-VALUE-999"},
            }
        },
        tier_defs=[{"id": "dsh-fast", "name": "极速模式", "reasoning_effort": "none"}],
        tier_routes={"dsh-fast": ["qwen-fast"]},
        open_services=[
            {
                "id": "doc",
                "title": "文档服务",
                "mode": "upstream_pool",
                "urls": ["http://198.51.100.30:28110", "http://127.0.0.1:28111"],
                "auth_mode": "bearer",
                "api_key": "doc-token-must-never-leak",
                "online": True,
                "latency_ms": 8,
            }
        ],
        capability_bindings=[
            {
                "slot_id": "vision_ocr",
                "title": "视觉 OCR",
                "target_type": "model_node",
                "model_node_id": "qwen-fast",
            }
        ],
        redact_ips=True,
    )

    serialized = json.dumps(snap, ensure_ascii=False)
    md = render_snapshot_markdown(snap)
    for blob in (serialized, md):
        assert "sk-must-never-appear-anywhere" not in blob
        assert "TOP-SECRET-TSAK-VALUE-999" not in blob
        assert "doc-token-must-never-leak" not in blob
        assert "张三绝密姓名" not in blob
        assert "13800138000" not in blob
        assert "secret-staff@example.local" not in blob
        assert "198.51.100.10" not in blob
        assert "198.51.100.20" not in blob
        assert "198.51.100.30" not in blob
        assert "<HOST-01>" in blob
        assert "127.0.0.1" in blob
        assert "TSAK-Authorization" in blob
    assert snap["directory_summary"]["user_count"] == 1
    assert snap["directory_summary"]["org_count"] == 1


def test_platform_deployment_snapshot_routes_rbac_and_diag_bundle(monkeypatch, tmp_path):
    """验证 /api/admin/deployment/snapshot 严守管理员浏览器会话边界、/api/internal/deployment-snapshot 严守服务令牌边界，并同源内嵌至诊断包 .zip。"""
    db_file = tmp_path / "snap_platform.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "snap-service-token-xyz")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "snap-session-secret-0123456789")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "snap-hub-token")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_SERVICE_PREFIX", "/services/platform/")
    monkeypatch.setenv("JUPYTERHUB_OAUTH_CALLBACK_URL", "/services/platform/oauth_callback")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://198.51.100.5:28081")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-snap-litellm-secret")
    monkeypatch.setenv("LLM_MODELS", json.dumps([{"id": "seed-fast", "name": "SeedFast", "upstream": "Qwen3-8B", "weight": 10}]))

    import app.main as main_mod
    from app.foundation import RoleStore

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_bizorgs (bizorg_id TEXT PRIMARY KEY, bizorg_name TEXT, parent_bizorg_id TEXT, bizorg_type TEXT DEFAULT '', bizorg_code TEXT DEFAULT '', short_name TEXT DEFAULT '', bizorg_catlog TEXT DEFAULT '2', sort_no INTEGER DEFAULT 0, base_org_code TEXT DEFAULT '', bizorg_desc TEXT DEFAULT '', is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_users (user_id TEXT PRIMARY KEY, login_name TEXT, real_name TEXT, user_status TEXT DEFAULT '1', bizorg_id TEXT DEFAULT '', position_name TEXT DEFAULT '', position_code TEXT DEFAULT '', duty TEXT DEFAULT '', employ_no TEXT DEFAULT '', base_org_id TEXT DEFAULT '', email TEXT DEFAULT '', mobile TEXT DEFAULT '', job TEXT DEFAULT '', is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_user_orgs (user_id TEXT, bizorg_id TEXT, is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '', PRIMARY KEY (user_id, bizorg_id))"))

    rs = RoleStore(main_mod.engine)
    rs.ensure()
    rs.grant("admin", "platform-admin")

    monkeypatch.setattr(main_mod, "_hub_user", lambda u: {"name": u} if u in ("admin", "alice") else None)
    monkeypatch.setattr(main_mod, "_is_admin", lambda u: u == "admin")
    monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)
    monkeypatch.setattr(main_mod, "_user_for_token", lambda tok: "alice" if tok == "inst-alice-tok" else None)
    monkeypatch.setattr(main_mod, "_collect_health_snapshot", lambda: {"services": [{"name": "platform", "ok": True, "ms": 0, "optional": False, "detail": "self"}], "ops_alerts": []})

    client = TestClient(main_mod.app)

    # 1) 未登录/非管理员/实例令牌调用 /api/admin/deployment/snapshot 一律拒绝
    assert client.get("/api/admin/deployment/snapshot").status_code == 401
    alice_ck = main_mod.signer.dumps({"u": "alice"})
    assert client.get("/api/admin/deployment/snapshot", cookies={main_mod.SESSION_COOKIE: alice_ck}).status_code == 403
    assert client.get("/api/admin/deployment/snapshot", headers={"Authorization": "token inst-alice-tok"}).status_code == 403

    # 2) /api/internal/deployment-snapshot 严格校验 SERVICE_TOKEN
    assert client.get("/api/internal/deployment-snapshot").status_code == 403
    assert client.get("/api/internal/deployment-snapshot", headers={"Authorization": "token wrong-tok"}).status_code == 403
    r_int = client.get("/api/internal/deployment-snapshot", headers={"Authorization": "token snap-service-token-xyz"})
    assert r_int.status_code == 200
    int_data = r_int.json()
    assert int_data["platform"]["public_origin"] == "http://198.51.100.5:28081"
    assert "snap-service-token-xyz" not in r_int.text
    assert "sk-snap-litellm-secret" not in r_int.text

    # 3) 管理员浏览器会话可导出 Markdown 与 JSON，且诊断包 .zip 内嵌同源快照
    admin_ck = main_mod.signer.dumps({"u": "admin"})
    r_md = client.get("/api/admin/deployment/snapshot?format=md", cookies={main_mod.SESSION_COOKIE: admin_ck})
    assert r_md.status_code == 200
    assert "text/markdown" in r_md.headers.get("content-type", "")
    assert "脱敏部署实况快照" in r_md.text
    assert "snap-service-token-xyz" not in r_md.text

    r_zip = client.get("/api/admin/diagnostics/bundle", cookies={main_mod.SESSION_COOKIE: admin_ck})
    assert r_zip.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_zip.content), "r") as zf:
        names = set(zf.namelist())
        assert "deployment-snapshot.md" in names
        assert "deployment-snapshot.json" in names
        assert "snap-service-token-xyz" not in zf.read("deployment-snapshot.md").decode("utf-8")


def test_snapshot_tool_k8s_conflict_scan_and_cli_redaction(tmp_path):
    """验证 deploy/snapshot-tool.py 的 K8s NodePort 撞口识别、.env 密钥脱敏与独立 CLI 导出。"""
    snap_mod = _load_script_mod("snapshot_tool_test", DEPLOY_DIR / "snapshot-tool.py")

    sample_ipt = (
        "-A KUBE-NODEPORTS -p tcp -m comment --comment \"ithink/higress:mcp-31081\" -m tcp --dport 31081 -j KUBE-EXT-1\n"
        "-A KUBE-NODEPORTS -p tcp -m comment --comment \"istio:32111\" -m tcp --dport 32111 -j KUBE-EXT-2\n"
    )
    nodeports = snap_mod.parse_k8s_nodeports(sample_ipt)
    assert nodeports == [31081, 32111]

    old_ports = snap_mod.collect_configured_ports(
        {"DSH_PUBLIC_PORT": "31081", "DSH_DOC_SERVICE_URLS": "http://198.51.100.2:32110,http://198.51.100.2:32111"}
    )
    assert sorted(p for p in nodeports if p in old_ports) == [31081, 32111]

    clean_ports = snap_mod.collect_configured_ports(
        {
            "DSH_PUBLIC_PORT": "28081",
            "DSH_HUB_API_PORT": "28101",
            "DSH_PLATFORM_PORT": "28102",
            "DSH_EGRESS_PORT": "28103",
            "DSH_LLM_GATEWAY_PORT": "28104",
            "DSH_PYPI_PORT": "28105",
            "DSH_PYPI_ADMIN_PORT": "28106",
            "DSH_VERDACCIO_PORT": "28107",
            "DSH_DB_HOST_PORT": "28108",
            "DSH_MOCK_ISC_PORT": "28109",
            "DSH_APP_PORT_RANGE": "28200-28299",
            "DSH_WORKER_PORT_RANGE": "28300-28499",
            "DSH_DOC_SERVICE_URLS": "http://198.51.100.2:28110,http://198.51.100.2:28111",
            "DSH_DOCKER_HOSTS": "tcp://198.51.100.3:28376",
        }
    )
    assert [p for p in nodeports if p in clean_ports] == []

    env_f = tmp_path / ".env"
    env_f.write_text(
        "DSH_PUBLIC_ORIGIN=http://198.51.100.1:28081\n"
        "DSH_PUBLIC_PORT=28081\n"
        "DSH_PLATFORM_API_TOKEN=dsh-pf-top-secret-token-value\n"
        "DSH_PLATFORM_DB_PASSWORD=dsh-db-super-secret\n",
        encoding="utf-8",
    )
    out_md = tmp_path / "snap.md"
    rc = snap_mod.main(["--env-file", str(env_f), "--output", str(out_md), "--redact-ips", "--no-alerts"])
    assert rc == 0
    txt = out_md.read_text(encoding="utf-8")
    assert "dsh-pf-top-secret-token-value" not in txt
    assert "dsh-db-super-secret" not in txt
    assert "198.51.100.1" not in txt
    assert "28081" in txt


def test_migration_tool_captures_managed_app_volumes_and_nfs_user_root(monkeypatch, tmp_path):
    """验证 migration-tool.py 将托管业务应用卷 (dsh-app-data-*) 纳入导出/恢复，并在 manifest 记录 NFS 用户目录元数据。"""
    mig = _load_script_mod("mig_app_vol_test", DEPLOY_DIR / "migration-tool.py")
    assert mig._APP_VOL_RE.match("dsh-app-data-audit")
    assert mig._APP_VOL_RE.match("dsh-app-data-supervision")
    assert not mig._APP_VOL_RE.match("dsh-web-alice")

    # 模拟 docker volume ls 返回托管业务卷与基础设施卷，验证 _export_volumes 正确归类 kind="app"
    created_tars: list[str] = []

    def fake_run(cmd, **kw):
        if cmd[:3] == ["docker", "volume", "ls"]:
            return subprocess.CompletedProcess(
                cmd, 0, stdout="dsh-web_hub-data\ndsh-app-data-audit\ndsh-app-data-supervision\ndsh-web-alice\n", stderr=""
            )
        if cmd[:2] == ["docker", "run"]:
            # 从 -czf /backup/<fname> 取出目标文件名并在宿主机目录写入占位 tar.gz
            backup_bind = next(a for a in cmd if a.endswith(":/backup"))
            host_dir = Path(backup_bind.split(":/backup")[0])
            fname = Path(cmd[cmd.index("-czf") + 1]).name
            (host_dir / fname).write_bytes(b"mock-tar-gz")
            created_tars.append(fname)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(mig.subprocess, "run", fake_run)
    monkeypatch.setattr(mig, "_pick_volume_helper_image", lambda: "postgres:16-alpine")

    vols_meta = mig._export_volumes(tmp_path / "volumes", exclude_media=True)
    by_name = {v["logical_name"]: v for v in vols_meta}
    assert by_name["dsh-app-data-audit"]["kind"] == "app"
    assert by_name["dsh-app-data-supervision"]["kind"] == "app"
    assert by_name["hub-data"]["kind"] == "infra"
    assert by_name["dsh-web-alice"]["kind"] == "user"

    # 验证 _build_manifest 在配置 DSH_USER_DATA_ROOT 时登记 NFS 目录统计且保持 schema_version 2.2.0
    nfs_dir = tmp_path / "nfs_users"
    (nfs_dir / "alice").mkdir(parents=True)
    (nfs_dir / "bob").mkdir(parents=True)
    monkeypatch.setenv("DSH_USER_DATA_ROOT", str(nfs_dir))
    staging = tmp_path / "stage"
    staging.mkdir()
    manifest = mig._build_manifest(staging, {}, [], skip_volumes=True)
    assert manifest["schema_version"] == "2.2.0"
    assert manifest["user_data_root"] == {"path": str(nfs_dir), "exists": True, "user_dir_count": 2}


def test_install_sh_blocks_fresh_env_when_existing_db_detected_and_supports_upgrade_from(tmp_path):
    """验证 install.sh 升级零数据破坏护栏：存在存量库/业务卷却缺 .env 时硬阻断；传 UPGRADE_FROM 自动承接旧密钥且不重新随机生成。"""
    bash_bin = shutil.which("bash")
    if not bash_bin:
        pytest.skip("bash not available")

    # 准备假 docker shim：报告宿主机已有 dsh-web-platform-db-1 容器
    shim_bin = tmp_path / "bin"
    shim_bin.mkdir()
    docker_shim = shim_bin / "docker"
    docker_shim.write_text(
        "#!/usr/bin/env bash\n"
        "case \"$1 $2\" in\n"
        "  'ps -a') echo 'dsh-web-platform-db-1'; exit 0 ;;\n"
        "  'ps --format') echo 'dsh-web-platform-db-1'; exit 0 ;;\n"
        "  'volume ls') echo 'dsh-app-data-audit'; exit 0 ;;\n"
        "  'image inspect') exit 0 ;;\n"
        "  'network inspect') exit 0 ;;\n"
        "  'version '*) exit 0 ;;\n"
        "  'compose '*) exit 0 ;;\n"
        "esac\n"
        "exit 0\n",
        encoding="utf-8",
    )
    docker_shim.chmod(0o755)

    def _stage_bundle(dir_path: Path) -> Path:
        (dir_path / "deploy" / "stacks" / "04-core").mkdir(parents=True)
        shutil.copy2(DEPLOY_DIR / "offline" / "install.sh", dir_path / "install.sh")
        shutil.copy2(DEPLOY_DIR / ".env.example", dir_path / "deploy" / ".env.example")
        (dir_path / "ROLE.txt").write_text("control\n", encoding="utf-8")
        return dir_path

    env = dict(os.environ)
    env["PATH"] = f"{shim_bin}:{env.get('PATH', '')}"
    env["SKIP_LOAD"] = "1"
    env["PREPARE_ONLY"] = "1"

    # 1) 缺 .env 但宿主机已有存量库 -> 必须 Fail-Loud 阻断，严禁自动重新生成随机密钥
    b1 = _stage_bundle(tmp_path / "bundle_blocked")
    r_block = subprocess.run([bash_bin, str(b1 / "install.sh")], cwd=str(b1), env=env, capture_output=True, text=True)
    assert r_block.returncode != 0
    assert "安全拦截" in (r_block.stdout + r_block.stderr)
    assert not (b1 / "deploy" / ".env").exists()

    # 2) 传 UPGRADE_FROM=<旧目录> -> 自动承接旧 .env 密钥与 28081 端口，严禁覆写随机密钥
    old_dir = tmp_path / "old_dsh"
    (old_dir / "deploy").mkdir(parents=True)
    (old_dir / "deploy" / ".env").write_text(
        "DSH_PUBLIC_PORT=28081\n"
        "DSH_PUBLIC_ORIGIN=http://198.51.100.1:28081\n"
        "DSH_PLATFORM_SECRET=preserved-secret-do-not-change\n"
        "DSH_PLATFORM_DB_PASSWORD=preserved-db-pw\n"
        "DSH_PLATFORM_API_TOKEN=preserved-pf-tok\n"
        "COMPOSE_PROFILES=dev-mock\n",
        encoding="utf-8",
    )
    b2 = _stage_bundle(tmp_path / "bundle_upgrade")
    env_upg = dict(env)
    env_upg["UPGRADE_FROM"] = str(old_dir)
    r_ok = subprocess.run([bash_bin, str(b2 / "install.sh")], cwd=str(b2), env=env_upg, capture_output=True, text=True)
    assert r_ok.returncode == 0, f"upgrade failed:\n{r_ok.stdout}\n{r_ok.stderr}"
    new_env_txt = (b2 / "deploy" / ".env").read_text(encoding="utf-8")
    assert "DSH_PLATFORM_SECRET=preserved-secret-do-not-change" in new_env_txt
    assert "DSH_PLATFORM_DB_PASSWORD=preserved-db-pw" in new_env_txt
    assert "DSH_PUBLIC_PORT=28081" in new_env_txt
    assert "COMPOSE_PROFILES=dev-mock" in new_env_txt
