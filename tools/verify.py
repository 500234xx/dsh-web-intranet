#!/usr/bin/env python3
"""Cross-platform (Windows/Linux/macOS) stdlib-only verification entry point.

Usage:
    python tools/verify.py fast [--strict] [--only ruff,ui-lint,...]
    python tools/verify.py pg [--db-url postgresql://...]
    python tools/verify.py smoke
    python tools/verify.py e2e
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PLATFORM_DIR = REPO_ROOT / "deploy" / "platform"
MIGRATION_TOOL_PATH = REPO_ROOT / "deploy" / "migration-tool.py"

UI_LINT_TARGETS = (
    "deploy/instance/plugins",
    "deploy/instance/ui-kit/src",
    "deploy/platform/app/ops_ui",
)
SMOKE_TEST_FILES = (
    "tests/e2e/test_a1_stack.py",
    "tests/e2e/test_a3_security.py",
    "tests/e2e/test_p1_platform.py",
)
RETIRED_ADR0006_TABLES = frozenset(
    {
        "user_vault_credentials",
        "library_spaces",
        "library_space_members",
        "library_doc_versions",
        "library_doc_comments",
        "library_user_stars",
        "library_user_views",
    }
)
RETIRED_LIBRARY_DOC_COLS = frozenset(
    {
        "parent_id",
        "source",
        "artifact_path",
        "artifact_session_id",
        "blob_b64",
        "version_no",
    }
)


@dataclass
class StepResult:
    name: str
    status: str  # PASS | FAIL | SKIP
    elapsed: float
    detail: str = ""


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(errors="replace")
            except Exception:
                pass


def _run_cmd(
    cmd: list[str],
    *,
    cwd: Path = REPO_ROOT,
    env: dict[str, str] | None = None,
    timeout: int | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def _tail_output(proc: subprocess.CompletedProcess[str], max_lines: int = 30) -> str:
    combined = "\n".join(part for part in (proc.stdout.strip(), proc.stderr.strip()) if part)
    if not combined:
        return ""
    lines = combined.splitlines()
    if len(lines) <= max_lines:
        return "\n".join(lines)
    return "\n".join(lines[-max_lines:])


def _last_nonempty_line(text: str) -> str:
    for line in reversed(text.splitlines()):
        stripped = line.strip()
        if stripped:
            return stripped
    return ""


def _find_ruff_cmd() -> list[str] | None:
    ruff_bin = shutil.which("ruff")
    if ruff_bin:
        return [ruff_bin]
    if importlib.util.find_spec("ruff") is not None:
        return [sys.executable, "-m", "ruff"]
    return None


def _find_working_bash() -> str | None:
    candidates: list[str] = []
    if os.name == "nt":
        git_bin = shutil.which("git")
        if git_bin:
            git_root = Path(git_bin).resolve().parent.parent
            for rel in ("bin/bash.exe", "usr/bin/bash.exe"):
                cand = git_root / rel
                if cand.is_file():
                    candidates.append(str(cand))
        for fixed in (
            r"C:\Program Files\Git\bin\bash.exe",
            r"C:\Program Files\Git\usr\bin\bash.exe",
        ):
            if Path(fixed).is_file() and fixed not in candidates:
                candidates.append(fixed)
    sys_bash = shutil.which("bash")
    if sys_bash and sys_bash not in candidates:
        candidates.append(sys_bash)

    for cand in candidates:
        try:
            probe = _run_cmd([cand, "-c", "test -f deploy/dshctl.sh"], timeout=10)
        except Exception:
            continue
        if probe.returncode == 0:
            return cand
    return None


def _step_ruff(strict: bool) -> StepResult:
    t0 = time.monotonic()
    base = _find_ruff_cmd()
    if not base:
        status = "FAIL" if strict else "SKIP"
        return StepResult("ruff", status, time.monotonic() - t0, "ruff not installed (pip install ruff)")
    proc = _run_cmd([*base, "check", "deploy", "tests", "tools"])
    elapsed = time.monotonic() - t0
    if proc.returncode == 0:
        detail = _last_nonempty_line(proc.stdout) or "0 errors"
        return StepResult("ruff", "PASS", elapsed, detail)
    print(_tail_output(proc, max_lines=40))
    return StepResult("ruff", "FAIL", elapsed, f"exit {proc.returncode}")


def _step_ui_lint(strict: bool) -> StepResult:
    t0 = time.monotonic()
    node_bin = shutil.which("node")
    if not node_bin:
        status = "FAIL" if strict else "SKIP"
        return StepResult("ui-lint", status, time.monotonic() - t0, "node not installed")
    proc = _run_cmd([node_bin, "tools/ui-lint.mjs", *UI_LINT_TARGETS])
    elapsed = time.monotonic() - t0
    if proc.returncode == 0:
        detail = _last_nonempty_line(proc.stdout) or "clean"
        return StepResult("ui-lint", "PASS", elapsed, detail)
    print(_tail_output(proc, max_lines=40))
    return StepResult("ui-lint", "FAIL", elapsed, f"exit {proc.returncode}")


def _step_js_check(strict: bool) -> StepResult:
    t0 = time.monotonic()
    node_bin = shutil.which("node")
    if not node_bin:
        status = "FAIL" if strict else "SKIP"
        return StepResult("js-check", status, time.monotonic() - t0, "node not installed")
    cmd = [node_bin, "--no-warnings", "tools/js-check.mjs"]
    if strict:
        cmd.append("--strict")
    proc = _run_cmd(cmd, timeout=60)
    elapsed = time.monotonic() - t0
    if proc.returncode == 0:
        detail = _last_nonempty_line(proc.stdout) or "clean"
        return StepResult("js-check", "PASS", elapsed, detail)
    print(_tail_output(proc, max_lines=45))
    return StepResult("js-check", "FAIL", elapsed, f"exit {proc.returncode}")


def _step_ui_build_freshness(strict: bool) -> StepResult:
    t0 = time.monotonic()
    node_bin = shutil.which("node")
    if not node_bin:
        status = "FAIL" if strict else "SKIP"
        return StepResult("ui-build-freshness", status, time.monotonic() - t0, "node not installed")
    checks = (
        ("ui-kit", [node_bin, "deploy/instance/ui-kit/build.mjs", "--check"]),
        ("plugins", [node_bin, "deploy/instance/plugins/build.mjs", "--check"]),
    )
    for label, cmd in checks:
        proc = _run_cmd(cmd)
        if proc.returncode != 0:
            print(f"  [ui-build-freshness:{label}]")
            print(_tail_output(proc, max_lines=30))
            return StepResult(
                "ui-build-freshness",
                "FAIL",
                time.monotonic() - t0,
                f"{label} stale (run 'make build-ui')",
            )
    return StepResult(
        "ui-build-freshness",
        "PASS",
        time.monotonic() - t0,
        "ui-kit + 4 plugins byte-for-byte fresh",
    )


def _step_repo_check(strict: bool) -> StepResult:
    t0 = time.monotonic()
    script = REPO_ROOT / "tools" / "repo-check.py"
    if not script.is_file():
        status = "FAIL" if strict else "SKIP"
        return StepResult("repo-check", status, time.monotonic() - t0, "tools/repo-check.py not present")
    cmd = [sys.executable, str(script), *(["--strict"] if strict else [])]
    proc = _run_cmd(cmd)
    elapsed = time.monotonic() - t0
    if proc.returncode == 0:
        detail = _last_nonempty_line(proc.stdout) or "0 errors"
        return StepResult("repo-check", "PASS", elapsed, detail)
    print(_tail_output(proc, max_lines=40))
    return StepResult("repo-check", "FAIL", elapsed, f"exit {proc.returncode}")


def _step_shell_syntax(strict: bool) -> StepResult:
    t0 = time.monotonic()
    scripts = sorted(
        p.relative_to(REPO_ROOT).as_posix()
        for p in (REPO_ROOT / "deploy").rglob("*.sh")
        if "node_modules" not in p.parts and ".venv" not in p.parts
    )
    if not scripts:
        return StepResult("shell-syntax", "FAIL", time.monotonic() - t0, "no deploy/**/*.sh scripts found")
    bash_bin = _find_working_bash()
    if not bash_bin:
        status = "FAIL" if strict else "SKIP"
        return StepResult("shell-syntax", status, time.monotonic() - t0, "compatible bash unavailable")

    failures: list[str] = []
    for rel in scripts:
        proc = _run_cmd([bash_bin, "-n", rel], timeout=15)
        if proc.returncode != 0:
            err = _tail_output(proc, max_lines=10)
            failures.append(f"{rel}: {err or f'exit {proc.returncode}'}")
    elapsed = time.monotonic() - t0
    if not failures:
        return StepResult("shell-syntax", "PASS", elapsed, f"{len(scripts)} scripts ok")
    for msg in failures:
        print(f"  [shell-syntax] {msg}")
    return StepResult("shell-syntax", "FAIL", elapsed, f"{len(failures)}/{len(scripts)} failed")


def _docker_compose_available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        proc = _run_cmd(["docker", "compose", "version"], timeout=10)
        return proc.returncode == 0
    except Exception:
        return False


def _step_compose_config(strict: bool) -> StepResult:
    t0 = time.monotonic()
    if not _docker_compose_available():
        status = "FAIL" if strict else "SKIP"
        return StepResult("compose-config", status, time.monotonic() - t0, "docker compose unavailable")

    checks = [
        (
            "single-host",
            ["docker", "compose", "-f", "deploy/docker-compose.yml", "--env-file", "deploy/.env.example", "config", "--quiet"],
        ),
        (
            "e2e-overlay",
            [
                "docker",
                "compose",
                "-f",
                "deploy/docker-compose.yml",
                "-f",
                "tests/e2e/docker-compose.test.yml",
                "--env-file",
                "deploy/.env.example",
                "config",
                "--quiet",
            ],
        ),
    ]
    for label, cmd in checks:
        proc = _run_cmd(cmd, timeout=30)
        if proc.returncode != 0:
            print(f"  [compose-config:{label}]")
            print(_tail_output(proc, max_lines=25))
            return StepResult("compose-config", "FAIL", time.monotonic() - t0, f"{label} exit {proc.returncode}")
    return StepResult("compose-config", "PASS", time.monotonic() - t0, "single-host + e2e-overlay ok")


def _step_unit_tests(strict: bool) -> StepResult:
    t0 = time.monotonic()
    if importlib.util.find_spec("pytest") is None:
        status = "FAIL" if strict else "SKIP"
        return StepResult("unit-tests", status, time.monotonic() - t0, "pytest not installed")
    proc = _run_cmd([sys.executable, "-m", "pytest", "tests/unit", "-q"])
    elapsed = time.monotonic() - t0
    summary = _last_nonempty_line(proc.stdout) or _last_nonempty_line(proc.stderr)
    if proc.returncode == 0:
        return StepResult("unit-tests", "PASS", elapsed, summary or "ok")
    print(_tail_output(proc, max_lines=50))
    return StepResult("unit-tests", "FAIL", elapsed, summary or f"exit {proc.returncode}")


def run_fast(strict: bool, only: set[str] | None = None) -> int:
    steps = [
        ("ruff", _step_ruff),
        ("ui-lint", _step_ui_lint),
        ("js-check", _step_js_check),
        ("ui-build-freshness", _step_ui_build_freshness),
        ("repo-check", _step_repo_check),
        ("shell-syntax", _step_shell_syntax),
        ("compose-config", _step_compose_config),
        ("unit-tests", _step_unit_tests),
    ]
    if only:
        valid = {name for name, _ in steps}
        unknown = sorted(only - valid)
        if unknown:
            print(f"[verify] Unknown --only step(s): {', '.join(unknown)} (valid: {', '.join(sorted(valid))})", file=sys.stderr)
            return 2
        steps = [(name, fn) for name, fn in steps if name in only]

    results: list[StepResult] = []
    for idx, (name, fn) in enumerate(steps, 1):
        print(f"==> [{idx}/{len(steps)}] {name}", flush=True)
        res = fn(strict)
        results.append(res)
        print(f"    [{res.status}] {res.name} ({res.elapsed:.2f}s) {res.detail}", flush=True)

    return _print_summary("fast", results)


def _load_core_tables() -> set[str]:
    spec = importlib.util.spec_from_file_location("dsh_migration_tool_verify", MIGRATION_TOOL_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load {MIGRATION_TOOL_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return set(mod.CORE_TABLES)


def _resolve_pg_sqlalchemy_url(raw_url: str) -> str:
    if raw_url.startswith("postgresql://"):
        if importlib.util.find_spec("psycopg2") is not None:
            return raw_url
        if importlib.util.find_spec("psycopg") is not None:
            return "postgresql+psycopg://" + raw_url[len("postgresql://") :]
        raise RuntimeError(
            "PostgreSQL driver missing: install psycopg2-binary (pip install -r deploy/platform/requirements.txt)"
        )
    return raw_url


def _verify_pg_migrations(raw_db_url: str) -> list[StepResult]:
    try:
        import sqlalchemy as sa
        from alembic import command
        from alembic.config import Config
        from alembic.runtime.migration import MigrationContext
        from alembic.script import ScriptDirectory

        db_url = _resolve_pg_sqlalchemy_url(raw_db_url)
    except Exception as exc:
        return [StepResult("pg-deps", "FAIL", 0.0, str(exc))]

    results: list[StepResult] = []
    prev_db_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = db_url
    if str(PLATFORM_DIR) not in sys.path:
        sys.path.insert(0, str(PLATFORM_DIR))

    engine = sa.create_engine(db_url)
    try:
        cfg = Config(str(PLATFORM_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(PLATFORM_DIR / "alembic"))
        expected_head = ScriptDirectory.from_config(cfg).get_current_head()
        core_tables = _load_core_tables()
        if len(core_tables) != 36:
            raise AssertionError(f"Expected 36 CORE_TABLES, got {len(core_tables)}")

        # 1. Fresh DB: 0001 -> head
        t0 = time.monotonic()
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert engine.dialect.name == "postgresql", f"Expected postgresql dialect, got {engine.dialect.name}"
            rev = MigrationContext.configure(conn).get_current_revision()
            assert rev == expected_head, f"Expected head {expected_head}, got {rev}"
            insp = sa.inspect(conn)
            tables = set(insp.get_table_names())
            missing = core_tables - tables
            assert not missing, f"Missing CORE_TABLES: {sorted(missing)}"
            assert "seen_users" in tables, "Missing seen_users table"
            leaked = tables & RETIRED_ADR0006_TABLES
            assert not leaked, f"Retired ADR 0006 tables still present: {sorted(leaked)}"

            chunk_cols = {c["name"] for c in insp.get_columns("library_doc_chunks")}
            assert "chunk_text" in chunk_cols and "content" not in chunk_cols, f"Bad chunk cols: {sorted(chunk_cols)}"
            doc_cols = {c["name"] for c in insp.get_columns("library_docs")}
            assert "rel_path" in doc_cols, "library_docs.rel_path missing"
            assert doc_cols.isdisjoint(RETIRED_LIBRARY_DOC_COLS), f"Retired library_docs cols: {doc_cols & RETIRED_LIBRARY_DOC_COLS}"
            ew_cols = {c["name"] for c in insp.get_columns("egress_whitelist")}
            assert "rule_type" in ew_cols, "egress_whitelist.rule_type missing"
            cat_cols = {c["name"] for c in insp.get_columns("catalog_items")}
            assert {"demo_video_url", "manual_url", "ptc_enabled"}.issubset(cat_cols), f"Missing 0033 catalog_items cols: {sorted(cat_cols)}"
            ak_cols = {c["name"] for c in insp.get_columns("automation_keys")}
            assert "subjects_json" in ak_cols, "automation_keys.subjects_json missing"

            fts_def = conn.execute(
                sa.text(
                    "SELECT indexdef FROM pg_indexes"
                    " WHERE schemaname = 'public' AND indexname = 'ix_library_doc_chunks_fts'"
                )
            ).scalar()
            assert fts_def and "USING gin" in fts_def and "chunk_text" in fts_def, f"Bad FTS index: {fts_def!r}"
        results.append(
            StepResult(
                "pg-upgrade-head",
                "PASS",
                time.monotonic() - t0,
                f"rev={expected_head}, {len(core_tables)} CORE_TABLES + seen_users ok, 7 retired absent, GIN FTS ok",
            )
        )

        # 2. Downgrade to 0031 + insert legacy content row
        t1 = time.monotonic()
        command.downgrade(cfg, "0031")
        with engine.begin() as conn:
            rev_down = MigrationContext.configure(conn).get_current_revision()
            assert rev_down == "0031", f"Expected rev 0031 after downgrade, got {rev_down}"
            insp_down = sa.inspect(conn)
            down_cols = {c["name"] for c in insp_down.get_columns("library_doc_chunks")}
            assert "content" in down_cols and "chunk_text" not in down_cols, f"Bad 0031 chunk cols: {sorted(down_cols)}"
            assert "user_vault_credentials" in set(insp_down.get_table_names())

            conn.execute(
                sa.text(
                    "INSERT INTO library_docs"
                    " (id, space_id, is_folder, title, ext, mime_type, size_bytes,"
                    "  content_text, created_by, updated_by, created_at, updated_at, is_deleted)"
                    " VALUES ('doc-pg16-legacy', 'personal:alice', 0, 'legacy-grid.md', '.md',"
                    "  'text/markdown', 64, 'PG16_LEGACY_BACKFILL_SIGNAL 电力调度巡检',"
                    "  'alice', 'alice', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z', 0)"
                )
            )
            conn.execute(
                sa.text(
                    "INSERT INTO library_doc_chunks (doc_id, space_id, chunk_index, heading, content)"
                    " VALUES ('doc-pg16-legacy', 'personal:alice', 0, '巡检摘要',"
                    "  'PG16_LEGACY_BACKFILL_SIGNAL 电力调度巡检')"
                )
            )
        results.append(
            StepResult("pg-downgrade-0031-seed", "PASS", time.monotonic() - t1, "downgraded to 0031 & seeded legacy content row")
        )

        # 3. Upgrade back to head & verify backfill + GIN FTS + LibraryStore smoke
        t2 = time.monotonic()
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            rev_up2 = MigrationContext.configure(conn).get_current_revision()
            assert rev_up2 == expected_head, f"Expected rev {expected_head}, got {rev_up2}"
            insp_up2 = sa.inspect(conn)
            tables_up2 = set(insp_up2.get_table_names())
            assert core_tables.issubset(tables_up2) and "seen_users" in tables_up2
            assert tables_up2.isdisjoint(RETIRED_ADR0006_TABLES)

            chunk_cols_up2 = {c["name"] for c in insp_up2.get_columns("library_doc_chunks")}
            assert "chunk_text" in chunk_cols_up2 and "content" not in chunk_cols_up2

            backfilled = conn.execute(
                sa.text("SELECT chunk_text FROM library_doc_chunks WHERE doc_id = 'doc-pg16-legacy'")
            ).scalar()
            assert backfilled == "PG16_LEGACY_BACKFILL_SIGNAL 电力调度巡检", f"Backfill mismatch: {backfilled!r}"

            fts_def2 = conn.execute(
                sa.text(
                    "SELECT indexdef FROM pg_indexes"
                    " WHERE schemaname = 'public' AND indexname = 'ix_library_doc_chunks_fts'"
                )
            ).scalar()
            assert fts_def2 and "USING gin" in fts_def2 and "chunk_text" in fts_def2, f"Bad FTS index: {fts_def2!r}"

            fts_hit = conn.execute(
                sa.text(
                    "SELECT doc_id FROM library_doc_chunks"
                    " WHERE to_tsvector('simple', coalesce(heading, '') || ' ' || coalesce(chunk_text, ''))"
                    "       @@ plainto_tsquery('simple', 'PG16_LEGACY_BACKFILL_SIGNAL')"
                )
            ).scalar()
            assert fts_hit == "doc-pg16-legacy", f"PG FTS query failed: {fts_hit!r}"

        from app.library import LibraryStore

        hits = LibraryStore(engine).search_personal("alice", "PG16_LEGACY_BACKFILL_SIGNAL")
        assert len(hits) == 1 and hits[0]["doc_id"] == "doc-pg16-legacy", f"LibraryStore smoke failed: {hits!r}"
        results.append(
            StepResult(
                "pg-upgrade-backfill-fts",
                "PASS",
                time.monotonic() - t2,
                "chunk_text backfill + ix_library_doc_chunks_fts GIN + LibraryStore search ok",
            )
        )
    except Exception as exc:
        results.append(StepResult("pg-migration", "FAIL", 0.0, str(exc)))
    finally:
        engine.dispose()
        if prev_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_db_url
    return results


def _wait_pg_ready(cid: str, raw_db_url: str, timeout: int = 45) -> None:
    import sqlalchemy as sa

    db_url = _resolve_pg_sqlalchemy_url(raw_db_url)
    deadline = time.monotonic() + timeout
    last_err = "not ready"
    while time.monotonic() < deadline:
        ready = _run_cmd(["docker", "exec", cid, "pg_isready", "-U", "postgres", "-d", "dsh_verify"], timeout=5)
        if ready.returncode == 0:
            engine = sa.create_engine(db_url)
            try:
                with engine.connect() as conn:
                    conn.execute(sa.text("SELECT 1"))
                return
            except Exception as exc:
                last_err = str(exc)
            finally:
                engine.dispose()
        else:
            last_err = _tail_output(ready, max_lines=3) or f"pg_isready exit {ready.returncode}"
        time.sleep(1)
    raise RuntimeError(f"postgres:16-alpine container not ready within {timeout}s: {last_err}")


def run_pg(db_url: str) -> int:
    if db_url:
        print("==> Running real PostgreSQL 16 migration checks against --db-url", flush=True)
        results = _verify_pg_migrations(db_url)
        return _print_summary("pg", results)

    for pkg in ("sqlalchemy", "alembic"):
        if importlib.util.find_spec(pkg) is None:
            return _print_summary(
                "pg",
                [StepResult("pg-deps", "FAIL", 0.0, f"missing {pkg}; install deploy/platform/requirements.txt")],
            )
    try:
        _resolve_pg_sqlalchemy_url("postgresql://localhost/check")
    except RuntimeError as exc:
        return _print_summary("pg", [StepResult("pg-deps", "FAIL", 0.0, str(exc))])

    if not shutil.which("docker"):
        return _print_summary("pg", [StepResult("pg-container", "FAIL", 0.0, "docker CLI not found")])

    t0 = time.monotonic()
    info = _run_cmd(["docker", "info"], timeout=15)
    if info.returncode != 0:
        return _print_summary("pg", [StepResult("pg-container", "FAIL", time.monotonic() - t0, "Docker daemon not running")])

    cid = ""
    try:
        print("==> Starting ephemeral postgres:16-alpine container", flush=True)
        run_proc = _run_cmd(
            [
                "docker",
                "run",
                "-d",
                "--rm",
                "-p",
                "127.0.0.1::5432",
                "-e",
                "POSTGRES_USER=postgres",
                "-e",
                "POSTGRES_PASSWORD=dsh_verify_pg",
                "-e",
                "POSTGRES_DB=dsh_verify",
                "postgres:16-alpine",
            ],
            timeout=120,
        )
        if run_proc.returncode != 0:
            return _print_summary(
                "pg",
                [StepResult("pg-container", "FAIL", time.monotonic() - t0, _tail_output(run_proc, max_lines=10))],
            )
        cid = run_proc.stdout.strip().splitlines()[-1].strip()
        port_proc = _run_cmd(["docker", "port", cid, "5432/tcp"], timeout=10)
        if port_proc.returncode != 0 or ":" not in port_proc.stdout:
            return _print_summary(
                "pg",
                [StepResult("pg-container", "FAIL", time.monotonic() - t0, f"failed to inspect port: {port_proc.stderr}")],
            )
        host_port = port_proc.stdout.strip().splitlines()[0].rsplit(":", 1)[-1]
        ephemeral_url = f"postgresql://postgres:dsh_verify_pg@127.0.0.1:{host_port}/dsh_verify"
        _wait_pg_ready(cid, ephemeral_url, timeout=45)
        boot_result = StepResult("pg-container", "PASS", time.monotonic() - t0, f"postgres:16-alpine on 127.0.0.1:{host_port}")
        results = [boot_result, *_verify_pg_migrations(ephemeral_url)]
        return _print_summary("pg", results)
    except Exception as exc:
        return _print_summary("pg", [StepResult("pg-container", "FAIL", time.monotonic() - t0, str(exc))])
    finally:
        if cid:
            _run_cmd(["docker", "rm", "-f", cid], timeout=30)


def _run_e2e_pytest(mode: str, targets: list[str]) -> int:
    results: list[StepResult] = []
    t_docker = time.monotonic()
    info = _run_cmd(["docker", "info"], timeout=15) if shutil.which("docker") else None
    if info is None or info.returncode != 0:
        results.append(StepResult("docker-daemon", "FAIL", time.monotonic() - t_docker, "Docker daemon not running"))
        return _print_summary(mode, results)
    cfg_res = _step_compose_config(strict=True)
    results.append(cfg_res)
    if cfg_res.status == "FAIL":
        return _print_summary(mode, results)

    t0 = time.monotonic()
    cmd = [sys.executable, "-m", "pytest", *targets, "-x", "-q"]
    print(f"==> Running {' '.join(cmd)}", flush=True)
    proc = subprocess.run(cmd, cwd=str(REPO_ROOT), check=False)
    elapsed = time.monotonic() - t0
    status = "PASS" if proc.returncode == 0 else "FAIL"
    results.append(StepResult(f"pytest-{mode}", status, elapsed, f"exit {proc.returncode}"))
    return _print_summary(mode, results)


def _print_summary(mode: str, results: list[StepResult]) -> int:
    total = sum(r.elapsed for r in results)
    counts = {"PASS": 0, "FAIL": 0, "SKIP": 0}
    print(f"\n=== verify {mode} summary ===")
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
        suffix = f" - {r.detail}" if r.detail else ""
        print(f"  [{r.status:4s}] {r.name:<24s} {r.elapsed:6.2f}s{suffix}")
    print(
        f"Total: {counts['PASS']} PASS, {counts['FAIL']} FAIL, {counts['SKIP']} SKIP ({total:.2f}s)"
    )
    return 1 if counts["FAIL"] > 0 else 0


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description="dsh-web-intranet unified verification runner")
    parser.add_argument("mode", choices=("fast", "pg", "smoke", "e2e"), help="Verification tier to run")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail instead of skipping when optional local tools (ruff, bash, repo-check, docker) are missing",
    )
    parser.add_argument(
        "--only",
        default="",
        help="Comma-separated subset of fast steps (ruff,ui-lint,js-check,ui-build-freshness,repo-check,shell-syntax,compose-config,unit-tests)",
    )
    parser.add_argument(
        "--db-url",
        default="",
        help="Existing PostgreSQL 16 DATABASE_URL for `pg` mode (skips ephemeral Docker container)",
    )
    args = parser.parse_args(argv)

    if args.mode == "fast":
        only = {s.strip() for s in args.only.split(",") if s.strip()} if args.only else None
        return run_fast(strict=args.strict, only=only)
    if args.mode == "pg":
        return run_pg(db_url=args.db_url.strip())
    if args.mode == "smoke":
        return _run_e2e_pytest("smoke", list(SMOKE_TEST_FILES))
    return _run_e2e_pytest("e2e", ["tests/e2e"])


if __name__ == "__main__":
    raise SystemExit(main())
