"""验证 tools/js-check.mjs 静态语义/Cordis 严格宿主门禁与 deploy/dshctl.sh rollout 一键发版命令契约。"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
JS_CHECK = REPO_ROOT / "tools" / "js-check.mjs"
DSHCTL = REPO_ROOT / "deploy" / "dshctl.sh"


def test_js_check_blocks_undef_tdz_and_missing_cordis_inject(tmp_path: Path):
    node_bin = shutil.which("node")
    assert node_bin, "测试环境需安装 node"

    # 1) Cordis 严格 ctx Proxy：未在 inject 声明 fs 即读取 ctx.fs 必须直接报错拦截
    bad_host = tmp_path / "bad-host.mjs"
    bad_host.write_text(
        "export const name = 'bad-host';\n"
        "export const inject = ['connection'];\n"
        "export function apply(ctx) { void ctx.fs.exists; }\n",
        encoding="utf-8",
    )
    bad_cordis = subprocess.run(
        [node_bin, "--no-warnings", str(JS_CHECK), "--probe-cordis", str(bad_host)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_cordis.returncode != 0
    assert "ctx.fs" in (bad_cordis.stderr + bad_cordis.stdout)

    good_host = tmp_path / "good-host.mjs"
    good_host.write_text(
        "export const name = 'good-host';\n"
        "export const inject = { connection: { required: false }, fs: { required: false } };\n"
        "export function apply(ctx) { void ctx.fs.exists; }\n",
        encoding="utf-8",
    )
    good_cordis = subprocess.run(
        [node_bin, "--no-warnings", str(JS_CHECK), "--probe-cordis", str(good_host)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert good_cordis.returncode == 0, good_cordis.stderr

    # 2) Oxlint AST 语义：未定义变量（如漏 import os）与 TDZ 声明前引用必须直接报错拦截
    probe_clean = tmp_path / "clean.jsx"
    probe_clean.write_text("export function Ok() { return <div>ok</div>; }\n", encoding="utf-8")
    clean_res = subprocess.run(
        [node_bin, "--no-warnings", str(JS_CHECK), "--probe-semantic", str(probe_clean)],
        capture_output=True,
        text=True,
        check=False,
    )
    if clean_res.returncode == 2:
        pytest.skip("本机未缓存 oxlint 二进制，跳过语义探针断言")
    assert clean_res.returncode == 0, clean_res.stderr

    bad_undef = tmp_path / "undef.jsx"
    bad_undef.write_text(
        "export function Crash() { return <div>{missingHelperFn()}</div>; }\n",
        encoding="utf-8",
    )
    undef_res = subprocess.run(
        [node_bin, "--no-warnings", str(JS_CHECK), "--probe-semantic", str(bad_undef)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert undef_res.returncode != 0
    assert "missingHelperFn" in (undef_res.stderr + undef_res.stdout)

    bad_tdz = tmp_path / "tdz.jsx"
    bad_tdz.write_text(
        "export function TdzComp() {\n"
        "  const deps = [secondValue];\n"
        "  const secondValue = 42;\n"
        "  return <span>{deps[0]}</span>;\n"
        "}\n",
        encoding="utf-8",
    )
    tdz_res = subprocess.run(
        [node_bin, "--no-warnings", str(JS_CHECK), "--probe-semantic", str(bad_tdz)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert tdz_res.returncode != 0
    assert "secondValue" in (tdz_res.stderr + tdz_res.stdout)


def test_dshctl_rollout_help_and_options_contract():
    bash_bin = shutil.which("bash")
    assert bash_bin, "测试环境需安装 bash"
    res = subprocess.run(
        [bash_bin, str(DSHCTL), "rollout", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    for flag in ("--recycle-all", "--keep-running", "--prewarm", "--skip-worker", "--skip-core"):
        assert flag in res.stdout

    bad = subprocess.run(
        [bash_bin, str(DSHCTL), "rollout", "--unknown-flag"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 2
