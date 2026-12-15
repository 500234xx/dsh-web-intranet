"""验证 tools/js-check.mjs 静态语义/Cordis 严格宿主门禁与 deploy/dshctl.sh rollout 一键发版命令契约。"""

from __future__ import annotations

import importlib.util
import shutil
import sqlite3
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
    dshctl_src = DSHCTL.read_text(encoding="utf-8")
    assert 'getattr(ctr, "image", None)' not in dshctl_src, "禁止裸读 ctr.image 属性以免旧镜像被清理后抛 ImageNotFound"
    assert 'ctr_attrs.get("ImageID")' in dshctl_src
    assert "def parse_bind_port(" in dshctl_src, "doctor 须兼容 127.0.0.1:8000 形式的 Docker Compose 端口绑定语法"
    lib_client_src = (REPO_ROOT / "deploy" / "instance" / "plugins" / "dsh-web-library" / "src" / "client.jsx").read_text(encoding="utf-8")
    assert ".q-doc-surface" in lib_client_src and ".q-doc-buffer" in lib_client_src, "弹窗与页面内嵌 Univer 缓冲/文档表面不得被误判为右侧分屏而折叠全局左侧栏"


def test_univer_buffer_open_materializes_sqlite_wal_into_standalone_cache(tmp_path: Path):
    """回归验证：.univer 在 WAL 模式下（sheet_blocks 尚在 -wal 未 checkpoint 且连接仍由网关持有时），
    __obMaterializeUniverFile 必须通过 VACUUM INTO 生成完整独立单文件缓存，杜绝二次打开抛出 Missing sheet block。"""
    node_bin = shutil.which("node")
    assert node_bin, "测试环境需安装 node"

    cb_path = REPO_ROOT / "deploy" / "instance" / "community-bundles.py"
    spec = importlib.util.spec_from_file_location("community_bundles_wal_test", cb_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    snippet: str = mod._UNIVER_OFFICE_HOST_BRIDGE_SNIPPET
    assert '"v2:" + ext + "\\0"' in snippet
    assert "__obMaterializeUniverFile(shadowPath, tmpUniver)" in snippet

    start_idx = snippet.index("async function __obMaterializeUniverFile(")
    brace_depth = 0
    end_idx = start_idx
    opened = False
    for idx in range(start_idx, len(snippet)):
        ch = snippet[idx]
        if ch == "{":
            brace_depth += 1
            opened = True
        elif ch == "}":
            brace_depth -= 1
            if opened and brace_depth == 0:
                end_idx = idx + 1
                break
    fn_source = snippet[start_idx:end_idx]

    shadow_db = tmp_path / "buffer.univer"
    conn = sqlite3.connect(str(shadow_db))
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA wal_autocheckpoint=0;")
        conn.execute("CREATE TABLE units (unit_id TEXT PRIMARY KEY, head_rev INTEGER);")
        conn.execute("INSERT INTO units VALUES ('uni1', 1);")
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(FULL);")

        # 模拟 Univer Gateway 合并 worktree 后连接未关闭、sheet_blocks 仅驻留于 -wal 文件的真实状态
        conn.execute("CREATE TABLE sheet_blocks (unit_id TEXT, block_id TEXT, payload TEXT);")
        conn.execute("INSERT INTO sheet_blocks VALUES ('uni1', 'blk-0', '完整单元格数据块');")
        conn.commit()
        wal_file = Path(f"{shadow_db}-wal")
        assert wal_file.is_file() and wal_file.stat().st_size > 0

        cached_db = tmp_path / "cached.univer"
        driver = tmp_path / "run-materialize.cjs"
        driver.write_text(
            'const __obFs = require("node:fs");\n'
            'const __obFsp = require("node:fs/promises");\n'
            'const __obChildProcess = require("node:child_process");\n'
            f"{fn_source}\n"
            "__obMaterializeUniverFile(process.argv[2], process.argv[3]).catch((e) => {\n"
            "  console.error(e);\n"
            "  process.exit(1);\n"
            "});\n",
            encoding="utf-8",
        )
        run_res = subprocess.run(
            [node_bin, "--no-warnings", str(driver), str(shadow_db), str(cached_db)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert run_res.returncode == 0, run_res.stderr
        assert cached_db.is_file() and cached_db.stat().st_size > 0
    finally:
        conn.close()

    # 仅复制单文件 cached.univer（无 -wal 伴生文件）到新缓冲目录，验证 sheet_blocks 100% 完整可读
    reopened_db = tmp_path / "reopened" / "buffer.univer"
    reopened_db.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(cached_db, reopened_db)
    check_conn = sqlite3.connect(str(reopened_db))
    try:
        rows = check_conn.execute(
            "SELECT unit_id, block_id, payload FROM sheet_blocks WHERE unit_id = 'uni1'"
        ).fetchall()
        assert rows == [("uni1", "blk-0", "完整单元格数据块")]
    finally:
        check_conn.close()

