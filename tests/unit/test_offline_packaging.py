"""内网离线部署包构建（INSTANCE_IMAGE 单一事实源）与 install.sh 随包一体包静默幂等上架单元测试。"""

from __future__ import annotations

import hashlib
import importlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import types
import yaml

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DIR = REPO_ROOT / "deploy"
PLATFORM_DIR = DEPLOY_DIR / "platform"
if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))


def _find_working_bash() -> str:
    if os.name == "nt":
        git_bin = shutil.which("git")
        candidates: list[str] = []
        if git_bin:
            git_root = Path(git_bin).resolve().parent.parent
            for rel in ("bin/bash.exe", "usr/bin/bash.exe"):
                cand = git_root / rel
                if cand.is_file():
                    candidates.append(str(cand))
        for fixed in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files\Git\usr\bin\bash.exe"):
            if Path(fixed).is_file() and fixed not in candidates:
                candidates.append(fixed)
        for cand in candidates:
            probe = subprocess.run([cand, "-c", "true"], capture_output=True, check=False)
            if probe.returncode == 0:
                return cand
    bash_bin = shutil.which("bash")
    assert bash_bin is not None
    return bash_bin


def _bash_path(p: Path) -> str:
    s = p.resolve().as_posix()
    if os.name == "nt" and len(s) >= 3 and s[1:3] == ":/":
        return f"/{s[0].lower()}/{s[3:]}"
    return s


def _prepend_fake_bin_env(base: dict[str, str], fake_bin: Path) -> dict[str, str]:
    sep = ";" if os.name == "nt" else ":"
    return {**base, "PATH": f"{fake_bin}{sep}{base.get('PATH', '')}"}


def _make_executable(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8", newline="\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _build_fullstack_tgz(
    pkg_name: str = "dsh-web-demo-portal",
    version: str = "1.0.0",
    *,
    svc_name: str = "demoportal",
    preset_id: str = "demo-specialist",
    preset_title: str = "协同助手专员",
    client_marker: str = "v1",
) -> bytes:
    """构造符合跨仓标准契约的全栈业务应用一体包（含 package/service/ 与原生 cordis.patch.yml 预设）。"""
    manifest = {
        "name": pkg_name,
        "version": version,
        "description": f"示例业务应用一体包 ({client_marker})",
        "main": "host.js",
        "dsh": {
            "kind": "plugin",
            "appKind": "business-app",
            "title": "示例协同门户",
            "backend": {
                "serviceName": svc_name,
                "port": 8000,
                "healthz": "/healthz",
            },
            "bundle": {"patch": "./cordis.patch.yml"},
        },
    }
    patch_yml = (
        "insert:\n"
        "  - name: '@deepseek-ai/dsh-agent-preset'\n"
        "    config:\n"
        f"      id: {preset_id}\n"
        f"      name: {preset_title}\n"
        "      description: 内网离线随包预置数字员工\n"
        "      systemPrompt: 你是示例协同助手专员。\n"
    )
    files = {
        "package/package.json": json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
        "package/host.js": f"// host {version} {client_marker}\nexport default function apply() {{}}\n".encode("utf-8"),
        "package/lib/client.js": f"// client {version} {client_marker}\nexport default {{}};\n".encode("utf-8"),
        "package/cordis.patch.yml": patch_yml.encode("utf-8"),
        "package/service/app.py": (
            "from fastapi import FastAPI\n"
            "app = FastAPI()\n"
            "@app.get('/healthz')\n"
            "def healthz(): return {'ok': True}\n"
        ).encode("utf-8"),
    }
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for rel_name, raw in files.items():
            ti = tarfile.TarInfo(name=rel_name)
            ti.size = len(raw)
            ti.mode = 0o644
            tf.addfile(ti, io.BytesIO(raw))
    return buf.getvalue()


def _extract_embedded_bundle_publisher() -> str:
    install_txt = (DEPLOY_DIR / "offline" / "install.sh").read_text(encoding="utf-8")
    m = re.search(
        r"# __DSH_BUNDLE_PUBLISH_BEGIN__\n(.*?)\n# __DSH_BUNDLE_PUBLISH_END__",
        install_txt,
        re.S,
    )
    assert m is not None, "install.sh 缺少嵌入式 bundle publisher 标记块"
    return m.group(1)


def test_offline_scripts_shell_syntax_and_single_source_guards():
    """验证 build-offline.sh / offline-export.sh / install*.sh 语法合法，禁 source .env 且清零旧 local 默认值。"""
    bash_bin = _find_working_bash()

    for rel in (
        "deploy/build-offline.sh",
        "deploy/offline-export.sh",
        "deploy/offline/install.sh",
        "deploy/offline/install-doc.sh",
        "deploy/offline/install-worker.sh",
    ):
        proc = subprocess.run(
            [bash_bin, "-n", _bash_path(REPO_ROOT / rel)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{rel} bash -n failed: {proc.stderr}"

    doc_comp = yaml.safe_load((DEPLOY_DIR / "offline" / "doc-compose.yml").read_text(encoding="utf-8"))
    assert set((doc_comp.get("services") or {}).keys()) == {"doc-service-1", "doc-service-2"}
    for svc in (doc_comp["services"]["doc-service-1"], doc_comp["services"]["doc-service-2"]):
        assert svc["image"] == "dsh-web-doc-service:local"
        assert svc["pull_policy"] == "never"

    build_src = (DEPLOY_DIR / "build-offline.sh").read_text(encoding="utf-8")
    export_src = (DEPLOY_DIR / "offline-export.sh").read_text(encoding="utf-8")
    env_example_src = (DEPLOY_DIR / ".env.example").read_text(encoding="utf-8")

    assert "dsh-web-instance:local" not in build_src
    assert "dsh-web-instance:latest" not in export_src
    assert "DSH_INSTANCE_IMAGE=dsh-web-instance:0.2.2-rc.2" in env_example_src

    for script_name, src in (("build-offline.sh", build_src), ("offline-export.sh", export_src)):
        for ln in src.splitlines():
            stripped = ln.strip()
            if not stripped or stripped.startswith("#"):
                continue
            assert not re.match(r"^(source|\.)\s+.*\.env", stripped), f"{script_name} 禁止 source .env*: {stripped}"


def test_build_offline_and_export_extract_instance_image(tmp_path):
    """验证 build-offline.sh 与 offline-export.sh 动态从 .env.example 提取 DSH_INSTANCE_IMAGE、支持覆盖与缺失兜底。"""
    bash_bin = _find_working_bash()

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(parents=True, exist_ok=True)
    docker_log = tmp_path / "docker-calls.log"

    _make_executable(
        fake_bin / "node",
        "#!/usr/bin/env bash\nexit 0\n",
    )
    _make_executable(
        fake_bin / "docker",
        f"""#!/usr/bin/env bash
set -euo pipefail
echo "$*" >> "{docker_log.as_posix()}"
if [ "${{1:-}}" = "image" ] && [ "${{2:-}}" = "inspect" ]; then
  exit 0
fi
if [ "${{1:-}}" = "compose" ] && [ "${{2:-}}" = "config" ]; then
  printf 'postgres:16-alpine\\ndsh-web-platform:local\\n'
  exit 0
fi
if [ "${{1:-}}" = "save" ]; then
  if [ "${{2:-}}" = "-o" ]; then
    printf 'FAKE_TAR' > "${{3}}"
  else
    printf 'FAKE_TAR_STREAM'
  fi
  exit 0
fi
exit 0
""",
    )

    base_env = _prepend_fake_bin_env(
        {
            **os.environ,
            "PY_BIN": sys.executable,
        },
        fake_bin,
    )
    base_env.pop("INSTANCE_IMAGE", None)
    base_env.pop("ROLE", None)

    bundles_in = tmp_path / "extra-bundles"
    bundles_in.mkdir()
    sample_tgz = _build_fullstack_tgz(version="2.2.0")
    (bundles_in / "dsh-web-demo-portal-2.2.0.tgz").write_bytes(sample_tgz)

    # 1) 默认从真实 deploy/.env.example 提取 dsh-web-instance:0.2.2-rc.2 并附带 bundles/*.tgz
    out_default = tmp_path / "out-default"
    r1 = subprocess.run(
        [bash_bin, _bash_path(DEPLOY_DIR / "build-offline.sh")],
        env={
            **base_env,
            "SKIP_BUILD": "1",
            "VERSION": "3.0.0-test",
            "OUT_DIR": _bash_path(out_default),
            "EXTRA_BUNDLES_DIR": _bash_path(bundles_in),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert r1.returncode == 0, f"build-offline.sh failed:\n{r1.stdout}\n{r1.stderr}"
    tar_path = out_default / "dsh-web-offline-3.0.0-test-amd64.tar"
    assert tar_path.is_file()
    with tarfile.open(tar_path, "r") as tf:
        imgs_txt = tf.extractfile("dsh-web-offline-3.0.0-test-amd64/images.txt").read().decode("utf-8")
        sums_txt = tf.extractfile("dsh-web-offline-3.0.0-test-amd64/SHA256SUMS.txt").read().decode("utf-8")
        packed_bdl = tf.extractfile(
            "dsh-web-offline-3.0.0-test-amd64/bundles/dsh-web-demo-portal-2.2.0.tgz"
        ).read()
    assert "dsh-web-instance:0.2.2-rc.2" in imgs_txt.splitlines()
    assert "dsh-web-instance:local" not in imgs_txt
    assert packed_bdl == sample_tgz
    expected_bdl_sha = hashlib.sha256(sample_tgz).hexdigest()
    assert f"{expected_bdl_sha}  bundles/dsh-web-demo-portal-2.2.0.tgz" in sums_txt.splitlines()

    # 2) 自定义 .env.example（含带空格和 JSON 未引号字段，source 会报错，grep/cut 正常提取）
    custom_env_ex = tmp_path / "custom.env.example"
    custom_env_ex.write_text(
        'DSH_PRODUCT_NAME=Intranet Name With Unquoted Spaces\n'
        'DSH_MODEL_TIERS=[{"id":"dsh-fast","name":"极速模式"}]\n'
        'DSH_INSTANCE_IMAGE=dsh-web-instance:0.9.5-rc.1\r\n',
        encoding="utf-8",
    )
    out_custom = tmp_path / "out-custom"
    r2 = subprocess.run(
        [bash_bin, _bash_path(DEPLOY_DIR / "build-offline.sh")],
        env={
            **base_env,
            "SKIP_BUILD": "1",
            "VERSION": "3.0.1-test",
            "OUT_DIR": _bash_path(out_custom),
            "ENV_EXAMPLE_FILE": _bash_path(custom_env_ex),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert r2.returncode == 0, r2.stderr
    with tarfile.open(out_custom / "dsh-web-offline-3.0.1-test-amd64.tar", "r") as tf:
        imgs2 = tf.extractfile("dsh-web-offline-3.0.1-test-amd64/images.txt").read().decode("utf-8")
    assert "dsh-web-instance:0.9.5-rc.1" in imgs2.splitlines()

    # 3) .env.example 不含 DSH_INSTANCE_IMAGE= 时在 set -euo pipefail 下不崩溃，回退 dsh-web-instance:0.2.2-rc.2
    empty_env_ex = tmp_path / "empty.env.example"
    empty_env_ex.write_text("DSH_PUBLIC_PORT=31081\n", encoding="utf-8")
    out_fallback = tmp_path / "out-fallback"
    r3 = subprocess.run(
        [bash_bin, _bash_path(DEPLOY_DIR / "build-offline.sh")],
        env={
            **base_env,
            "SKIP_BUILD": "1",
            "VERSION": "3.0.2-test",
            "OUT_DIR": _bash_path(out_fallback),
            "ENV_EXAMPLE_FILE": _bash_path(empty_env_ex),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert r3.returncode == 0, r3.stderr
    with tarfile.open(out_fallback / "dsh-web-offline-3.0.2-test-amd64.tar", "r") as tf:
        imgs3 = tf.extractfile("dsh-web-offline-3.0.2-test-amd64/images.txt").read().decode("utf-8")
    assert "dsh-web-instance:0.2.2-rc.2" in imgs3.splitlines()

    # 4) 显式环境变量 INSTANCE_IMAGE 覆盖，并同步写入包内 deploy/.env.example
    out_override = tmp_path / "out-override"
    r4 = subprocess.run(
        [bash_bin, _bash_path(DEPLOY_DIR / "build-offline.sh")],
        env={
            **base_env,
            "SKIP_BUILD": "1",
            "VERSION": "3.0.3-test",
            "OUT_DIR": _bash_path(out_override),
            "INSTANCE_IMAGE": "dsh-web-instance:custom-tag",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert r4.returncode == 0, r4.stderr
    with tarfile.open(out_override / "dsh-web-offline-3.0.3-test-amd64.tar", "r") as tf:
        imgs4 = tf.extractfile("dsh-web-offline-3.0.3-test-amd64/images.txt").read().decode("utf-8")
        stage_env4 = tf.extractfile("dsh-web-offline-3.0.3-test-amd64/deploy/.env.example").read().decode("utf-8")
    assert "dsh-web-instance:custom-tag" in imgs4.splitlines()
    assert "DSH_INSTANCE_IMAGE=dsh-web-instance:custom-tag" in stage_env4.splitlines()
    assert "DSH_IDP=isc" in stage_env4.splitlines()
    assert "DSH_ISC_MODE=cas_direct" in stage_env4.splitlines()
    assert "DSH_DEFAULT_ACCESS_MODE=all" in stage_env4.splitlines()

    # 5) 验证 offline-export.sh 在无 .env 时同样从 .env.example 提取 dsh-web-instance:0.2.2-rc.2
    export_ws = tmp_path / "export-ws"
    export_ws.mkdir()
    shutil.copy2(DEPLOY_DIR / "offline-export.sh", export_ws / "offline-export.sh")
    shutil.copy2(DEPLOY_DIR / ".env.example", export_ws / ".env.example")
    export_out = export_ws / "dist"
    r_exp = subprocess.run(
        [bash_bin, _bash_path(export_ws / "offline-export.sh"), _bash_path(export_out)],
        env=base_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_exp.returncode == 0, f"offline-export.sh failed:\n{r_exp.stdout}\n{r_exp.stderr}"
    exp_imgs = (export_out / "images.txt").read_text(encoding="utf-8").splitlines()
    assert "dsh-web-instance:0.2.2-rc.2" in exp_imgs
    assert "dsh-web-instance:latest" not in exp_imgs


def test_install_sh_bundle_handling_skip_and_checksum_guard(tmp_path):
    """验证 install.sh 在 [6/6] 就绪后自动处理 bundles/*.tgz、支持 SKIP_BUNDLES=1 及损坏包 SHA256 硬拦截。"""
    bash_bin = _find_working_bash()

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(parents=True, exist_ok=True)
    exec_log = tmp_path / "install-docker.log"

    _make_executable(
        fake_bin / "docker",
        f"""#!/usr/bin/env bash
set -euo pipefail
echo "$*" >> "{exec_log.as_posix()}"
if [ "${{1:-}}" = "version" ]; then exit 0; fi
if [ "${{1:-}}" = "compose" ] && [ "${{2:-}}" = "version" ]; then exit 0; fi
if [ "${{1:-}}" = "image" ] && [ "${{2:-}}" = "inspect" ]; then exit 0; fi
if [ "${{1:-}}" = "network" ]; then exit 0; fi
if [ "${{1:-}}" = "compose" ]; then
  for arg in "$@"; do
    if [ "${{arg}}" = "dsh-web-demo-1.0.0.tgz" ]; then
      cat >/dev/null
      echo "DSH_BUNDLE_RESULT|installed|dsh-web-demo|1.0.0||app|aabbcc112233"
      exit 0
    fi
    if [ "${{arg}}" = "dsh-web-tools-0.2.0.tgz" ]; then
      cat >/dev/null
      echo "DSH_BUNDLE_RESULT|skipped|dsh-web-tools|0.2.0||plugin|ddeeff445566"
      exit 0
    fi
  done
  exit 0
fi
exit 0
""",
    )

    stage = tmp_path / "pkg"
    (stage / "deploy" / "stacks" / "04-core").mkdir(parents=True)
    (stage / "deploy" / "verdaccio").mkdir(parents=True)
    (stage / "bundles").mkdir(parents=True)
    shutil.copy2(DEPLOY_DIR / "offline" / "install.sh", stage / "install.sh")
    shutil.copy2(DEPLOY_DIR / ".env.example", stage / "deploy" / ".env.example")
    (stage / "deploy" / "dshctl.sh").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
    (stage / "deploy" / "verdaccio" / "config.yaml").write_text("storage: /verdaccio\n", encoding="utf-8")
    (stage / "deploy" / "plugins-manifest.json").write_text("{}", encoding="utf-8")
    (stage / "deploy" / "migration-tool.py").write_text("", encoding="utf-8")
    (stage / "images.txt").write_text("dsh-web-instance:0.2.2-rc.2\n", encoding="utf-8")

    b1 = b"bundle-demo-bytes"
    b2 = b"bundle-tools-bytes"
    (stage / "bundles" / "dsh-web-demo-1.0.0.tgz").write_bytes(b1)
    (stage / "bundles" / "dsh-web-tools-0.2.0.tgz").write_bytes(b2)
    (stage / "SHA256SUMS.txt").write_text(
        f"{hashlib.sha256(b1).hexdigest()}  bundles/dsh-web-demo-1.0.0.tgz\n"
        f"{hashlib.sha256(b2).hexdigest()}  bundles/dsh-web-tools-0.2.0.tgz\n",
        encoding="utf-8",
    )

    run_env = _prepend_fake_bin_env(
        {
            **os.environ,
            "SKIP_LOAD": "1",
        },
        fake_bin,
    )
    run_env.pop("SKIP_BUNDLES", None)

    # 1) 默认自动上架随包 .tgz 并输出清晰中文进度
    r_ok = subprocess.run(
        [bash_bin, _bash_path(stage / "install.sh")],
        env=run_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_ok.returncode == 0, f"install.sh failed:\n{r_ok.stdout}\n{r_ok.stderr}"
    assert "[首次上架] dsh-web-demo@1.0.0" in r_ok.stdout
    assert "[已就绪/跳过] dsh-web-tools@0.2.0" in r_ok.stdout
    assert "新增/更新 1 个，幂等跳过 1 个" in r_ok.stdout
    assert "restart platform" in exec_log.read_text(encoding="utf-8")

    # 2) SKIP_BUNDLES=1 时跳过上架
    exec_log.write_text("", encoding="utf-8")
    r_skip = subprocess.run(
        [bash_bin, _bash_path(stage / "install.sh")],
        env={**run_env, "SKIP_BUNDLES": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_skip.returncode == 0, r_skip.stderr
    assert "已按 SKIP_BUNDLES=1 跳过自动上架" in r_skip.stdout
    assert "dsh-web-demo-1.0.0.tgz" not in exec_log.read_text(encoding="utf-8")

    # 3) SHA256SUMS.txt 校验不匹配时 Fail-Loud 终止
    (stage / "SHA256SUMS.txt").write_text(
        f"{'0' * 64}  bundles/dsh-web-demo-1.0.0.tgz\n",
        encoding="utf-8",
    )
    r_bad = subprocess.run(
        [bash_bin, _bash_path(stage / "install.sh")],
        env=run_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_bad.returncode != 0
    assert "SHA256 校验失败" in r_bad.stderr


def test_role_based_split_offline_packaging_and_role_installers(tmp_path):
    """验证按五节点用途分包构建（split / control / doc / worker / core）及各角色包专属安装脚本与安全守卫。"""
    bash_bin = _find_working_bash()

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(parents=True, exist_ok=True)
    docker_log = tmp_path / "role-docker.log"

    _make_executable(fake_bin / "node", "#!/usr/bin/env bash\nexit 0\n")
    _make_executable(
        fake_bin / "docker",
        f"""#!/usr/bin/env bash
set -euo pipefail
echo "$*" >> "{_bash_path(docker_log)}"
if [ "${{1:-}}" = "version" ]; then exit 0; fi
if [ "${{1:-}}" = "compose" ] && [ "${{2:-}}" = "version" ]; then exit 0; fi
if [ "${{1:-}}" = "image" ] && [ "${{2:-}}" = "inspect" ]; then exit 0; fi
if [ "${{1:-}}" = "inspect" ]; then exit 1; fi
if [ "${{1:-}}" = "network" ]; then exit 0; fi
if [ "${{1:-}}" = "load" ]; then cat >/dev/null; exit 0; fi
if [ "${{1:-}}" = "save" ]; then
  if [ "${{2:-}}" = "-o" ]; then
    printf 'FAKE_TAR' > "${{3}}"
  else
    printf 'FAKE_TAR_STREAM'
  fi
  exit 0
fi
exit 0
""",
    )

    base_env = _prepend_fake_bin_env(
        {
            **os.environ,
            "PY_BIN": sys.executable,
            "PYTHONUTF8": "1",
        },
        fake_bin,
    )
    base_env.pop("INSTANCE_IMAGE", None)
    base_env.pop("ROLE", None)

    bundles_in = tmp_path / "extra-bundles"
    bundles_in.mkdir()
    sample_tgz = _build_fullstack_tgz(version="1.2.0")
    (bundles_in / "dsh-web-demo-portal-1.2.0.tgz").write_bytes(sample_tgz)

    # 1) ROLE=split 一次构建产出 control / doc / worker 三个独立用途包
    split_out = tmp_path / "out-split"
    r_split = subprocess.run(
        [bash_bin, _bash_path(DEPLOY_DIR / "build-offline.sh"), "--role", "split", "--skip-build"],
        env={
            **base_env,
            "VERSION": "1.0.0-split",
            "OUT_DIR": _bash_path(split_out),
            "EXTRA_BUNDLES_DIR": _bash_path(bundles_in),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_split.returncode == 0, f"ROLE=split failed:\n{r_split.stdout}\n{r_split.stderr}"

    ctrl_tar = split_out / "dsh-web-offline-control-1.0.0-split-amd64.tar"
    doc_tar = split_out / "dsh-web-offline-doc-1.0.0-split-amd64.tar"
    worker_tar = split_out / "dsh-web-offline-worker-1.0.0-split-amd64.tar"
    assert ctrl_tar.is_file() and doc_tar.is_file() and worker_tar.is_file()

    extract_kw = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}

    # 核验 control 包：9 个镜像（不含 doc-service），04-core 中 doc-service 被归入 local-doc profile，且含 bundles/*.tgz
    ctrl_extract = tmp_path / "run-control"
    with tarfile.open(ctrl_tar, "r") as tf:
        tf.extractall(ctrl_extract, **extract_kw)
    ctrl_dir = ctrl_extract / "dsh-web-offline-control-1.0.0-split-amd64"
    ctrl_imgs = (ctrl_dir / "images.txt").read_text(encoding="utf-8").splitlines()
    assert (ctrl_dir / "ROLE.txt").read_text(encoding="utf-8").strip() == "control"
    assert len(ctrl_imgs) == 10
    assert "dsh-web-univer-collab:local" in ctrl_imgs
    assert "dsh-web-doc-service:local" not in ctrl_imgs
    assert "dsh-web-instance:0.2.2-rc.2" in ctrl_imgs
    assert (ctrl_dir / "bundles" / "dsh-web-demo-portal-1.2.0.tgz").read_bytes() == sample_tgz
    core_comp = yaml.safe_load((ctrl_dir / "deploy" / "stacks" / "04-core" / "compose.yml").read_text(encoding="utf-8"))
    assert core_comp["services"]["doc-service"]["profiles"] == ["local-doc"]
    assert core_comp["services"]["platform"]["pull_policy"] == "never"

    # 核验 doc 包：仅 1 个镜像 (dsh-web-doc-service:local) + 双副本 compose + .env.example
    doc_extract = tmp_path / "run-doc"
    with tarfile.open(doc_tar, "r") as tf:
        tf.extractall(doc_extract, **extract_kw)
    doc_dir = doc_extract / "dsh-web-offline-doc-1.0.0-split-amd64"
    assert (doc_dir / "ROLE.txt").read_text(encoding="utf-8").strip() == "doc"
    assert (doc_dir / "images.txt").read_text(encoding="utf-8").splitlines() == ["dsh-web-doc-service:local"]
    assert (doc_dir / "docker-compose.yml").is_file() and (doc_dir / ".env.example").is_file()
    assert not (doc_dir / "deploy").exists()

    # 核验 worker 包：仅 1 个镜像 (dsh-web-instance:0.2.2-rc.2)，零主控冗余
    worker_extract = tmp_path / "run-worker"
    with tarfile.open(worker_tar, "r") as tf:
        tf.extractall(worker_extract, **extract_kw)
    worker_dir = worker_extract / "dsh-web-offline-worker-1.0.0-split-amd64"
    assert (worker_dir / "ROLE.txt").read_text(encoding="utf-8").strip() == "worker"
    assert (worker_dir / "images.txt").read_text(encoding="utf-8").splitlines() == ["dsh-web-instance:0.2.2-rc.2"]
    assert not (worker_dir / "deploy").exists() and not (worker_dir / "bundles").exists()

    # 2) ROLE=core 控制面轻量热更包：仅检验并打包 3 个控制面镜像
    docker_log.write_text("", encoding="utf-8")
    core_out = tmp_path / "out-core"
    r_core = subprocess.run(
        [bash_bin, _bash_path(DEPLOY_DIR / "build-offline.sh"), "--role=core", "--skip-build"],
        env={
            **base_env,
            "VERSION": "1.0.0-patch",
            "OUT_DIR": _bash_path(core_out),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_core.returncode == 0, r_core.stderr
    core_calls = docker_log.read_text(encoding="utf-8")
    assert "image inspect postgres:16-alpine" not in core_calls
    assert "image inspect dsh-web-doc-service:local" not in core_calls
    core_extract = tmp_path / "run-core"
    with tarfile.open(core_out / "dsh-web-offline-core-1.0.0-patch-amd64.tar", "r") as tf:
        tf.extractall(core_extract, **extract_kw)
    core_dir = core_extract / "dsh-web-offline-core-1.0.0-patch-amd64"
    assert (core_dir / "images.txt").read_text(encoding="utf-8").splitlines() == [
        "dsh-web-hub:local",
        "dsh-web-platform:local",
        "dsh-web-univer-collab:local",
        "dsh-web-egress-proxy:local",
    ]

    # 3) 实测各角色包 install.sh 行为与安全拦截
    # 3a) control 包 PREPARE_ONLY=1：自动生成 deploy/.env 强密钥并停在起栈前
    docker_log.write_text("", encoding="utf-8")
    r_prep = subprocess.run(
        [bash_bin, _bash_path(ctrl_dir / "install.sh")],
        env={**base_env, "PREPARE_ONLY": "1", "SKIP_LOAD": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_prep.returncode == 0, f"PREPARE_ONLY failed:\n{r_prep.stdout}\n{r_prep.stderr}"
    gen_env = (ctrl_dir / "deploy" / ".env").read_text(encoding="utf-8")
    assert "DSH_PLATFORM_API_TOKEN=dsh-pf-" in gen_env
    assert "compose" not in [ln for ln in docker_log.read_text(encoding="utf-8").splitlines() if " up " in ln]

    # 3b) core 增量包未拷贝 deploy/.env 时硬拦截；拷贝后仅热更新 04-core
    r_core_no_env = subprocess.run(
        [bash_bin, _bash_path(core_dir / "install.sh")],
        env={**base_env, "SKIP_LOAD": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_core_no_env.returncode != 0
    assert "core 控制面轻量热更包" in r_core_no_env.stderr

    shutil.copy2(ctrl_dir / "deploy" / ".env", core_dir / "deploy" / ".env")
    docker_log.write_text("", encoding="utf-8")
    r_core_up = subprocess.run(
        [bash_bin, _bash_path(core_dir / "install.sh")],
        env={**base_env, "SKIP_LOAD": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_core_up.returncode == 0, f"core upgrade failed:\n{r_core_up.stdout}\n{r_core_up.stderr}"
    core_up_calls = docker_log.read_text(encoding="utf-8")
    assert "04-core/compose.yml" in core_up_calls
    assert "01-data/compose.yml" not in core_up_calls
    assert "market-sync" not in core_up_calls

    # 3c) doc 包：未传 DOC_TOKEN 时拦截，传入 DOC_TOKEN 后写 .env 并拉起双副本 compose
    r_doc_no_tok = subprocess.run(
        [bash_bin, _bash_path(doc_dir / "install.sh")],
        env={**base_env, "SKIP_LOAD": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_doc_no_tok.returncode != 0
    assert "DSH_DOC_API_TOKEN" in r_doc_no_tok.stderr

    fonts_tmp = tmp_path / "fonts-ro"
    fonts_tmp.mkdir()
    docker_log.write_text("", encoding="utf-8")
    r_doc_ok = subprocess.run(
        [bash_bin, _bash_path(doc_dir / "install.sh")],
        env={
            **base_env,
            "SKIP_LOAD": "1",
            "SKIP_PROBE": "1",
            "DOC_TOKEN": "dsh-pf-shared-tok-999",
            "BIND_IP": "10.20.30.12",
            "FONTS_DIR": _bash_path(fonts_tmp),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_doc_ok.returncode == 0, f"doc install failed:\n{r_doc_ok.stdout}\n{r_doc_ok.stderr}"
    assert "DSH_DOC_API_TOKEN=dsh-pf-shared-tok-999" in (doc_dir / ".env").read_text(encoding="utf-8")
    assert "DSH_DOC_SERVICE_URLS=http://10.20.30.12:32110,http://10.20.30.12:32111" in r_doc_ok.stdout
    assert "compose -p dsh-doc" in docker_log.read_text(encoding="utf-8")

    # 3d) worker 包：严禁 NODE_IP=0.0.0.0；合法内网 IP 时合并 daemon.json 并生成 :32376 drop-in
    r_wk_bad = subprocess.run(
        [bash_bin, _bash_path(worker_dir / "install.sh")],
        env={**base_env, "SKIP_LOAD": "1", "CONFIGURE_DAEMON": "1", "NODE_IP": "0.0.0.0"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_wk_bad.returncode != 0
    assert "0.0.0.0" in r_wk_bad.stderr

    daemon_json = tmp_path / "etc-docker" / "daemon.json"
    daemon_json.parent.mkdir(parents=True)
    daemon_json.write_text('{"data-root": "/data/docker"}\n', encoding="utf-8")
    dropin_dir = tmp_path / "systemd-dropin"
    r_wk_ok = subprocess.run(
        [bash_bin, _bash_path(worker_dir / "install.sh")],
        env={
            **base_env,
            "SKIP_LOAD": "1",
            "SKIP_SYSTEMCTL": "1",
            "CONFIGURE_DAEMON": "1",
            "NODE_IP": "10.20.30.31",
            "DOCKER_DAEMON_JSON": _bash_path(daemon_json),
            "DOCKER_SYSTEMD_DROPIN_DIR": _bash_path(dropin_dir),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_wk_ok.returncode == 0, f"worker install failed:\n{r_wk_ok.stdout}\n{r_wk_ok.stderr}"
    merged_daemon = json.loads(daemon_json.read_text(encoding="utf-8"))
    assert merged_daemon["data-root"] == "/data/docker"
    assert merged_daemon["log-opts"]["max-size"] == "50m"
    assert "tcp://10.20.30.31:32376" in (dropin_dir / "dsh-worker.conf").read_text(encoding="utf-8")


def test_powershell_build_offline_split_and_core_parity(tmp_path):
    """验证 Windows 构建脚本 deploy/build-offline.ps1 在 -Role split / -Role core 下与 bash 版产出一致的角色包结构。"""
    pwsh_bin = shutil.which("pwsh")
    if pwsh_bin is None:
        pytest.skip("pwsh unavailable on current host")

    fake_bin = tmp_path / "ps-bin"
    fake_bin.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        (fake_bin / "docker.cmd").write_text(
            "@echo off\r\n"
            "if \"%1\"==\"image\" exit /b 0\r\n"
            "if \"%1\"==\"save\" (\r\n"
            "  if \"%2\"==\"-o\" (\r\n"
            "    if \"%~4\"==\"\" exit /b 2\r\n"
            "    if \"%~4\"==\"d\" exit /b 3\r\n"
            "    echo FAKE_PS_TAR %~4> \"%~3\"\r\n"
            "    exit /b 0\r\n"
            "  )\r\n"
            ")\r\n"
            "exit /b 0\r\n",
            encoding="utf-8",
        )
    else:
        _make_executable(
            fake_bin / "docker",
            "#!/usr/bin/env bash\n"
            "if [ \"${1:-}\" = \"save\" ] && [ \"${2:-}\" = \"-o\" ]; then printf 'FAKE_PS_TAR' > \"${3}\"; fi\n"
            "exit 0\n",
        )

    ps_out = tmp_path / "ps-dist"
    bundles_in = tmp_path / "ps-bundles"
    bundles_in.mkdir()
    sample_tgz = _build_fullstack_tgz(version="1.3.0")
    (bundles_in / "dsh-web-demo-portal-1.3.0.tgz").write_bytes(sample_tgz)

    env = _prepend_fake_bin_env({**os.environ, "PYTHONUTF8": "1"}, fake_bin)
    r_ps = subprocess.run(
        [
            pwsh_bin,
            "-NoProfile",
            "-File",
            str(DEPLOY_DIR / "build-offline.ps1"),
            "-Role",
            "split",
            "-SkipBuild",
            "-Version",
            "1.0.0-ps",
            "-OutDir",
            str(ps_out),
            "-ExtraBundlesDir",
            str(bundles_in),
            "-InstanceImage",
            "dsh-web-instance:0.2.2-rc.2-ps",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_ps.returncode == 0, f"build-offline.ps1 -Role split failed:\n{r_ps.stdout}\n{r_ps.stderr}"

    for role_name, expected_count in (("control", 10), ("doc", 1), ("worker", 1)):
        tar_file = ps_out / f"dsh-web-offline-{role_name}-1.0.0-ps-amd64.tar"
        assert tar_file.is_file(), f"missing {tar_file}"
        prefix = f"dsh-web-offline-{role_name}-1.0.0-ps-amd64"
        with tarfile.open(tar_file, "r") as tf:
            role_txt = tf.extractfile(f"{prefix}/ROLE.txt").read().decode("utf-8").strip()
            imgs = tf.extractfile(f"{prefix}/images.txt").read().decode("utf-8").splitlines()
            assert role_txt == role_name
            assert len(imgs) == expected_count
            if role_name == "control":
                assert "dsh-web-doc-service:local" not in imgs
                assert "dsh-web-instance:0.2.2-rc.2-ps" in imgs
                env_ex = tf.extractfile(f"{prefix}/deploy/.env.example").read().decode("utf-8")
                assert "DSH_INSTANCE_IMAGE=dsh-web-instance:0.2.2-rc.2-ps" in env_ex.splitlines()
                assert "DSH_IDP=isc" in env_ex.splitlines()
                assert "DSH_ISC_MODE=cas_direct" in env_ex.splitlines()
                comp_core = yaml.safe_load(
                    tf.extractfile(f"{prefix}/deploy/stacks/04-core/compose.yml").read().decode("utf-8")
                )
                assert comp_core["services"]["doc-service"]["profiles"] == ["local-doc"]
                assert tf.extractfile(f"{prefix}/bundles/dsh-web-demo-portal-1.3.0.tgz").read() == sample_tgz
            elif role_name == "doc":
                assert imgs == ["dsh-web-doc-service:local"]
            elif role_name == "worker":
                assert imgs == ["dsh-web-instance:0.2.2-rc.2-ps"]


def test_github_actions_offline_workflow_cache_scopes_and_plan_logic(tmp_path):
    """验证 .github/workflows/offline-packages.yml 语法安全（run 块零 ${{}} 注入）、与 e2e.yml 共享全部 8 个 BuildKit GHA 缓存作用域，且路径推导精准。"""
    wf_dir = REPO_ROOT / ".github" / "workflows"
    ci_wf = yaml.safe_load((wf_dir / "ci.yml").read_text(encoding="utf-8"))
    e2e_wf = yaml.safe_load((wf_dir / "e2e.yml").read_text(encoding="utf-8"))
    off_raw = (wf_dir / "offline-packages.yml").read_text(encoding="utf-8")
    off_wf = yaml.safe_load(off_raw)

    assert ci_wf and e2e_wf and off_wf
    steps = off_wf["jobs"]["build-offline-bundles"]["steps"]
    for st in steps:
        run_script = st.get("run") or ""
        assert "${{" not in run_script, f"Step {st.get('name')!r} run 块严禁内联 ${{{{...}}}} 表达式，应走 env 传参"

    # 核验与 e2e.yml 共享完全一致的 8 个 BuildKit GHA 缓存 scope
    e2e_raw = (wf_dir / "e2e.yml").read_text(encoding="utf-8")
    for scope in (
        "dsh-pypi",
        "dsh-model-gateway",
        "dsh-hub",
        "dsh-platform",
        "dsh-doc-service",
        "dsh-egress-proxy",
        "dsh-mock-isc",
        "dsh-instance-image",
    ):
        assert f"scope={scope}" in e2e_raw
        assert f'"{scope}"' in off_raw

    # 核验 Bake 步骤关闭 provenance/sbom，且 upload-artifact 关闭二次压缩
    bake_step = next(s for s in steps if s.get("uses", "").startswith("docker/bake-action@"))
    assert bake_step["with"]["provenance"] is False
    assert bake_step["with"]["sbom"] is False
    upload_step = next(s for s in steps if s.get("uses", "").startswith("actions/upload-artifact@"))
    assert upload_step["with"]["compression-level"] == 0

    # 提取并实跑 plan 步骤中的 Python 计划生成器（验证 Tag 全包 / 手动 core / Bake JSON 生成）
    plan_run = next(s["run"] for s in steps if s.get("id") == "plan")
    py_code = plan_run.split("python3 - <<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]

    gh_out = tmp_path / "gh_output.txt"
    gh_out.write_text("", encoding="utf-8")
    fake_repo = tmp_path / "repo"
    (fake_repo / "deploy").mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "pyproject.toml", fake_repo / "pyproject.toml")
    shutil.copy2(DEPLOY_DIR / ".env.example", fake_repo / "deploy" / ".env.example")

    r_plan = subprocess.run(
        [sys.executable, "-c", py_code],
        cwd=str(fake_repo),
        env={
            **os.environ,
            "EVENT_NAME": "workflow_dispatch",
            "REF_TYPE": "branch",
            "REF_NAME": "main",
            "HEAD_SHA": "deadbeef",
            "INPUT_ROLE": "core",
            "INPUT_VERSION": "",
            "GITHUB_OUTPUT": str(gh_out),
        },
        capture_output=True,
        text=True,
        check=True,
    )
    assert "roles=['core']" in r_plan.stdout
    out_kv = dict(ln.split("=", 1) for ln in gh_out.read_text(encoding="utf-8").splitlines() if "=" in ln)
    assert out_kv["should_build"] == "true"
    assert out_kv["roles"] == "core"
    assert out_kv["bake_targets"] == "hub,platform,univer-collab,egress-proxy"
    assert out_kv["needs_base_pull"] == "false"
    assert out_kv["needs_ui_build"] == "false"
    bake_json = json.loads((fake_repo / "docker-bake.offline.json").read_text(encoding="utf-8"))
    assert bake_json["group"]["default"]["targets"] == ["hub", "platform", "univer-collab", "egress-proxy"]
    assert bake_json["target"]["hub"]["cache-from"] == ["type=gha,scope=dsh-hub"]


def test_embedded_bundle_publisher_e2e_idempotent_upgrade_and_auth_boundary(monkeypatch, tmp_path):
    """直接执行 install.sh 内嵌 Python 发布器，验证首次安装、重复幂等跳过、同版本更新、跨版保留授权及外部鉴权边界零弱化。"""
    db_file = tmp_path / "offline_bundle_test.db"
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DSH_PLATFORM_DB_DSN", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("DSH_PLATFORM_DB_PASSWORD", "unused-sqlite-pw")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "pf-secret-token-offline-001")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "pf-cookie-secret-offline-0123456789")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "hub-api-tok-001")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:31081")
    monkeypatch.setenv("DSH_NPM_REGISTRY", "http://verdaccio:4873")
    monkeypatch.setenv("MARKET_BOT_PASSWORD", "mkt-bot-offline-test-pw")
    monkeypatch.setenv("DSH_GUARDIAN_URL", "http://hub:8091")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-master-offline-test")
    monkeypatch.setenv("DSH_MODEL_GATEWAY_URL", "http://model-gateway:4000")
    monkeypatch.setenv("DSH_CATALOG_MEDIA_DIR", str(media_dir))

    # Reload app.main with DATABASE_URL temporarily set (matching embedded publisher startup)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    import app.catalog as cat_mod
    import app.main as main_mod

    importlib.reload(main_mod)
    cat_mod.invalidate_verdaccio_cache()

    with main_mod.engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS isc_users (user_id TEXT PRIMARY KEY,"
                " login_name TEXT, real_name TEXT, user_status TEXT,"
                " bizorg_id TEXT, position_name TEXT,"
                " position_code TEXT DEFAULT '', duty TEXT DEFAULT '',"
                " employ_no TEXT DEFAULT '', base_org_id TEXT DEFAULT '',"
                " email TEXT DEFAULT '', mobile TEXT DEFAULT '', job TEXT DEFAULT '',"
                " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )

    # 内存态模拟 Verdaccio 与 Guardian 服务
    verdaccio_docs: dict[str, dict] = {}
    verdaccio_puts: list[str] = []
    verdaccio_deletes: list[str] = []
    guardian_deploys: list[dict] = []
    deployed_services_healthy: set[str] = set()

    def _fake_sync_get(url: str, **kw):
        if url == "http://hub:8091/apps/status":
            auth = (kw.get("headers") or {}).get("Authorization", "")
            assert auth == "Bearer pf-secret-token-offline-001"
            return httpx.Response(200, json={"apps": {}})
        if url.startswith("http://dsh-app-") and url.endswith("/healthz"):
            svc = url.removeprefix("http://dsh-app-").split(":", 1)[0]
            return httpx.Response(200 if svc in deployed_services_healthy else 503, json={"ok": svc in deployed_services_healthy})
        if url.startswith("http://verdaccio:4873/"):
            pkg_key = urllib.parse.unquote(url.removeprefix("http://verdaccio:4873/"))
            if pkg_key in verdaccio_docs:
                return httpx.Response(200, json=verdaccio_docs[pkg_key])
            return httpx.Response(404, json={"error": "not found"})
        if url == "http://hub:8081/hub/api/user":
            auth = (kw.get("headers") or {}).get("Authorization", "")
            if auth == "token pf-secret-token-offline-001":
                return httpx.Response(200, json={"name": "service-platform", "kind": "service"})
            if auth == "token inst-tok-alice":
                return httpx.Response(200, json={"name": "alice", "kind": "user"})
            return httpx.Response(401, json={"error": "bad token"})
        return httpx.Response(404, json={"error": "unexpected url"})

    import urllib.parse

    def _fake_put_compat(url: str, *, json_body: dict, headers: dict | None = None, timeout: float = 30):
        if "/-/user/org.couchdb.user:" in url:
            return httpx.Response(201, json={"ok": True, "token": "mkt-bot-tok"})
        if "/-rev/" in url:
            pkg_key = urllib.parse.unquote(url.removeprefix("http://verdaccio:4873/").split("/-rev/", 1)[0])
            verdaccio_docs[pkg_key] = {**json_body, "_rev": "2-updated"}
            return httpx.Response(201, json={"ok": True})
        pkg_key = urllib.parse.unquote(url.removeprefix("http://verdaccio:4873/"))
        if pkg_key in verdaccio_docs and "_rev" not in json_body:
            return httpx.Response(409, json={"error": "conflict"})
        verdaccio_puts.append(f"{pkg_key}@{json_body['dist-tags']['latest']}")
        verdaccio_docs[pkg_key] = {
            "_id": pkg_key,
            "_rev": "1-init" if pkg_key not in verdaccio_docs else "2-merged",
            "name": pkg_key,
            "description": json_body.get("description", ""),
            "dist-tags": dict(json_body.get("dist-tags") or {}),
            "versions": dict(json_body.get("versions") or {}),
        }
        return httpx.Response(201, json={"ok": True})

    def _fake_req_compat(method: str, url: str, **kw):
        if method.upper() == "DELETE" and url.startswith("http://verdaccio:4873/"):
            verdaccio_deletes.append(url)
            rel = url.removeprefix("http://verdaccio:4873/")
            if "/-/" not in rel and "/-rev/" in rel:
                pkg_key = urllib.parse.unquote(rel.split("/-rev/", 1)[0])
                verdaccio_docs.pop(pkg_key, None)
            return httpx.Response(200, json={"ok": True})
        return _fake_put_compat(url, json_body=kw.get("json_body") or {})

    real_async_client = httpx.AsyncClient

    async def _mock_async_handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url == "http://hub:8091/apps/deploy":
            payload = json.loads(req.content.decode("utf-8"))
            guardian_deploys.append(payload)
            deployed_services_healthy.add(payload["service_name"])
            return httpx.Response(200, json={"ok": True, "container": f"dsh-app-{payload['service_name']}"})
        if url.startswith("http://dsh-app-") and url.endswith("/healthz"):
            svc = url.removeprefix("http://dsh-app-").split(":", 1)[0]
            return httpx.Response(200 if svc in deployed_services_healthy else 503, json={"ok": True})
        if url == "http://model-gateway:4000/key/generate":
            return httpx.Response(200, json={"key": "sk-app-vkey-001"})
        return httpx.Response(404, json={"error": url})

    def _async_client_factory(**kw):
        if "transport" in kw:
            return real_async_client(**kw)
        return real_async_client(transport=httpx.MockTransport(_mock_async_handler), **kw)

    monkeypatch.setattr(httpx, "get", _fake_sync_get)
    monkeypatch.setattr(cat_mod, "_httpx_put_compat", _fake_put_compat)
    monkeypatch.setattr(cat_mod, "_httpx_request_compat", _fake_req_compat)
    monkeypatch.setattr(httpx, "AsyncClient", _async_client_factory)

    publisher_code = _extract_embedded_bundle_publisher()

    def _run_publisher(tgz_bytes: bytes, filename: str, init_vis: str = "") -> str:
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        fake_stdin = types.SimpleNamespace(buffer=io.BytesIO(tgz_bytes))
        monkeypatch.setattr(sys, "argv", ["bundle_pub", filename, init_vis])
        monkeypatch.setattr(sys, "stdin", fake_stdin)
        monkeypatch.setattr(sys, "stdout", stdout_buf)
        monkeypatch.setattr(sys, "stderr", stderr_buf)
        ns = {"__name__": "__main__"}
        try:
            exec(compile(publisher_code, "<install.sh:bundle_publisher>", "exec"), ns)
        except SystemExit as exc:
            if exc.code not in (0, None):
                pytest.fail(f"bundle publisher exited {exc.code}: {stderr_buf.getvalue()}")
        return stdout_buf.getvalue().strip()

    # 1) 首次安装 v1.0.0：全栈上架 + 原生数字员工合入 + 托管服务拉起
    tgz_v1 = _build_fullstack_tgz(version="1.0.0", client_marker="build-a")
    out1 = _run_publisher(tgz_v1, "dsh-web-demo-portal-1.0.0.tgz")
    assert out1.startswith("DSH_BUNDLE_RESULT|installed|dsh-web-demo-portal|1.0.0||app|")
    assert len(guardian_deploys) == 1
    assert len(verdaccio_puts) == 1
    item_v1 = main_mod.catalog_store.get_item("dsh-web-demo-portal")
    preset_v1 = main_mod.catalog_store.get_item("preset-demo-specialist")
    assert item_v1 is not None and item_v1["version"] == "1.0.0" and item_v1["category"] == "app"
    assert preset_v1 is not None and preset_v1["version"] == "1.0.0"

    # 模拟管理员在 /ops 为 alice 与 bob 开通该业务应用授权
    main_mod.catalog_store.update_acl(
        "dsh-web-demo-portal",
        visibility_mode="assigned",
        usernames=["alice", "bob"],
        actor="admin",
    )
    assert main_mod.catalog_store.get_item("dsh-web-demo-portal")["usernames"] == ["alice", "bob"]

    # 2) 使用完全相同的 v1.0.0 包跨秒/跨天重跑（模拟时钟推进 +86400s）：GZip mtime=0 确定性拆包 100% 幂等跳过，零容器重建、完整保留人员授权
    import time as _time_mod

    _orig_time = _time_mod.time
    monkeypatch.setattr(_time_mod, "time", lambda: _orig_time() + 86400.0)
    out2 = _run_publisher(tgz_v1, "dsh-web-demo-portal-1.0.0.tgz")
    monkeypatch.setattr(_time_mod, "time", _orig_time)
    assert out2.startswith("DSH_BUNDLE_RESULT|skipped|dsh-web-demo-portal|1.0.0||app|")
    assert len(guardian_deploys) == 1
    assert len(verdaccio_puts) == 1
    assert main_mod.catalog_store.get_item("dsh-web-demo-portal")["usernames"] == ["alice", "bob"]

    # 3) 同版本号（v1.0.0）热修重打包（SHA256 变化）：自动清理 Verdaccio 旧同版制品并平滑覆盖，不报 409 且保留授权
    tgz_v1_hotfix = _build_fullstack_tgz(version="1.0.0", client_marker="build-b-hotfix")
    out3 = _run_publisher(tgz_v1_hotfix, "dsh-web-demo-portal-1.0.0.tgz")
    assert out3.startswith("DSH_BUNDLE_RESULT|refreshed|dsh-web-demo-portal|1.0.0|1.0.0|app|")
    assert len(verdaccio_deletes) == 1
    assert len(guardian_deploys) == 2
    item_hotfix = main_mod.catalog_store.get_item("dsh-web-demo-portal")
    assert item_hotfix["usernames"] == ["alice", "bob"]
    assert item_hotfix["spec"]["tarballSha256"] != item_v1["spec"]["tarballSha256"]

    # 4) 跨版本平滑升级至 v1.1.0：更新应用与随包数字员工版本，继续保留既有人员授权
    tgz_v2 = _build_fullstack_tgz(version="1.1.0", client_marker="build-c")
    out4 = _run_publisher(tgz_v2, "dsh-web-demo-portal-1.1.0.tgz")
    assert out4.startswith("DSH_BUNDLE_RESULT|upgraded|dsh-web-demo-portal|1.1.0|1.0.0|app|")
    item_v2 = main_mod.catalog_store.get_item("dsh-web-demo-portal")
    preset_v2 = main_mod.catalog_store.get_item("preset-demo-specialist")
    assert item_v2["version"] == "1.1.0"
    assert item_v2["usernames"] == ["alice", "bob"]
    assert preset_v2["version"] == "1.1.0"

    # 5) 严格核验外部 HTTP 鉴权边界零弱化：匿名、实例令牌及内部服务令牌直调 POST /api/admin/catalog 均被拒绝
    tc = TestClient(main_mod.app)
    assert tc.post("/services/platform/api/admin/catalog", content=tgz_v2).status_code == 401
    assert (
        tc.post(
            "/services/platform/api/admin/catalog",
            content=tgz_v2,
            headers={"Authorization": "token pf-secret-token-offline-001"},
        ).status_code
        == 401
    )
    main_mod.access_store.set_policy("admin", mode="all")
    assert (
        tc.post(
            "/services/platform/api/admin/catalog",
            content=tgz_v2,
            headers={"Authorization": "token inst-tok-alice"},
        ).status_code
        == 403
    )
