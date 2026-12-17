"""弹性容器冻结池跨进程共享状态与动态参数读取模块（hub 与 guardian 同源复用）。

通过 OS 级 fcntl.flock 文件锁 + 临时文件原子替换（失败自动清理）彻底消除
jupyterhub 主进程与 guardian 子进程并发读写冻结状态文件的丢更新竞态。
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import tempfile
import threading
import urllib.parse
from contextlib import contextmanager

_THREAD_LOCK = threading.Lock()


def is_pause_pool_enabled(env_map: dict | None = None) -> bool:
    src = os.environ if env_map is None else env_map
    raw = str(src.get("DSH_PAUSE_ENABLED", "1") or "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def pause_idle_seconds(env_map: dict | None = None) -> int:
    src = os.environ if env_map is None else env_map
    try:
        return max(30, int(float(src.get("DSH_PAUSE_IDLE_SECONDS", "1800") or 1800)))
    except (TypeError, ValueError):
        return 1800


def pause_min_free_mem_pct(env_map: dict | None = None) -> float:
    src = os.environ if env_map is None else env_map
    try:
        return max(5.0, min(90.0, float(src.get("DSH_PAUSE_MIN_FREE_MEM_PCT", "20") or 20)))
    except (TypeError, ValueError):
        return 20.0


def pause_max_paused(env_map: dict | None = None) -> int:
    src = os.environ if env_map is None else env_map
    try:
        return max(0, int(float(src.get("DSH_PAUSE_MAX_PAUSED", "0") or 0)))
    except (TypeError, ValueError):
        return 0


def pause_poll_sec(env_map: dict | None = None) -> float:
    src = os.environ if env_map is None else env_map
    try:
        return max(5.0, min(300.0, float(src.get("DSH_PAUSE_POLL_SEC", "30") or 30)))
    except (TypeError, ValueError):
        return 30.0


def pause_initial_delay_sec(env_map: dict | None = None) -> float:
    src = os.environ if env_map is None else env_map
    try:
        return max(0.05, float(src.get("DSH_PAUSE_INITIAL_DELAY_SEC", "20") or 20))
    except (TypeError, ValueError):
        return 20.0


def pause_memory_reclaim_enabled(env_map: dict | None = None) -> bool:
    src = os.environ if env_map is None else env_map
    raw = str(src.get("DSH_PAUSE_MEMORY_RECLAIM", "1") or "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def pause_reclaim_bytes(env_map: dict | None = None) -> int:
    src = os.environ if env_map is None else env_map
    try:
        mb = max(16, min(4096, int(float(src.get("DSH_PAUSE_RECLAIM_MB", "256") or 256))))
    except (TypeError, ValueError):
        mb = 256
    return mb * 1024 * 1024


def pause_hard_stop_seconds(env_map: dict | None = None) -> int:
    src = os.environ if env_map is None else env_map
    raw = src.get("DSH_PAUSE_HARD_STOP_SECONDS")
    if raw is None or str(raw).strip() == "":
        return 14400
    try:
        return max(0, int(float(raw)))
    except (TypeError, ValueError):
        return 14400


def paused_state_file(env_map: dict | None = None) -> str:
    src = os.environ if env_map is None else env_map
    return (
        str(src.get("DSH_PAUSED_STATE_FILE", "/tmp/dsh-paused-users.json") or "/tmp/dsh-paused-users.json")
    ).strip()


def chp_api_url(env_map: dict | None = None) -> str:
    src = os.environ if env_map is None else env_map
    return (
        str(src.get("DSH_CHP_API_URL", "http://127.0.0.1:8001/api/routes") or "http://127.0.0.1:8001/api/routes")
    ).strip().rstrip("/")


def chp_auth_token(platform_token: str = "", env_map: dict | None = None) -> str:
    src = os.environ if env_map is None else env_map
    explicit = str(src.get("CONFIGPROXY_AUTH_TOKEN") or "").strip()
    if explicit:
        return explicit
    pf_tok = str(platform_token or src.get("DSH_PLATFORM_API_TOKEN") or "").strip()
    if pf_tok:
        return hashlib.sha256(f"dsh-chp:{pf_tok}".encode("utf-8")).hexdigest()
    return ""


def wake_target_url(env_map: dict | None = None) -> str:
    src = os.environ if env_map is None else env_map
    return (
        str(src.get("DSH_GUARDIAN_WAKE_TARGET", "http://127.0.0.1:8091") or "http://127.0.0.1:8091")
    ).strip().rstrip("/")


def wake_proxy_max_body_bytes(env_map: dict | None = None) -> int:
    src = os.environ if env_map is None else env_map
    try:
        mb = max(1, min(256, int(float(src.get("DSH_WAKE_PROXY_MAX_BODY_MB", "32") or 32))))
    except (TypeError, ValueError):
        mb = 32
    return mb * 1024 * 1024


def wake_proxy_http_timeout_sec(env_map: dict | None = None) -> float:
    src = os.environ if env_map is None else env_map
    try:
        return max(5.0, min(600.0, float(src.get("DSH_WAKE_PROXY_HTTP_TIMEOUT_SEC", "120") or 120)))
    except (TypeError, ValueError):
        return 120.0


def wake_proxy_ws_idle_sec(env_map: dict | None = None) -> float:
    src = os.environ if env_map is None else env_map
    try:
        return max(30.0, min(86400.0, float(src.get("DSH_WAKE_PROXY_WS_IDLE_SEC", "1800") or 1800)))
    except (TypeError, ValueError):
        return 1800.0


def wake_proxy_tcp_ready_sec(env_map: dict | None = None) -> float:
    src = os.environ if env_map is None else env_map
    try:
        return max(0.2, min(15.0, float(src.get("DSH_WAKE_PROXY_TCP_READY_SEC", "2.0") or 2.0)))
    except (TypeError, ValueError):
        return 2.0


def wake_proxy_recent_ttl_sec(env_map: dict | None = None) -> float:
    src = os.environ if env_map is None else env_map
    try:
        return max(5.0, min(300.0, float(src.get("DSH_WAKE_PROXY_RECENT_TTL_SEC", "30") or 30)))
    except (TypeError, ValueError):
        return 30.0


def extract_user_from_routespec(routespec: str) -> str:
    """从 CHP routespec（如 /user/alice/ 或 /user/alice）提取默认实例用户名，拦截点段穿越。"""
    parts = [seg for seg in str(routespec or "").strip().split("/") if seg]
    if len(parts) == 2 and parts[0] == "user":
        uname = urllib.parse.unquote(parts[1]).strip()
        if uname and uname not in (".", "..") and "/" not in uname and "\\" not in uname:
            return uname
    return ""


@contextmanager
def _state_file_lock(path: str):
    parent = os.path.dirname(path) or "/tmp"
    os.makedirs(parent, exist_ok=True)
    lock_path = f"{path}.lock"
    with _THREAD_LOCK:
        lf = open(lock_path, "a+", encoding="utf-8")
        try:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            yield
        finally:
            try:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
            finally:
                lf.close()


def _read_unlocked(path: str) -> dict[str, dict]:
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_unlocked_atomic(path: str, data: dict[str, dict]) -> None:
    parent = os.path.dirname(path) or "/tmp"
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".dsh-paused-", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_paused_map(state_file: str = "") -> dict[str, dict]:
    path = (state_file or paused_state_file()).strip()
    if not path:
        return {}
    return _read_unlocked(path)


def save_paused_map_atomic(data: dict[str, dict], state_file: str = "") -> None:
    path = (state_file or paused_state_file()).strip()
    if not path:
        return
    with _state_file_lock(path):
        _write_unlocked_atomic(path, dict(data))


def set_paused_user(username: str, entry: dict, state_file: str = "") -> None:
    uname = str(username or "").strip()
    path = (state_file or paused_state_file()).strip()
    if not uname or not path:
        return
    with _state_file_lock(path):
        cur = _read_unlocked(path)
        cur[uname] = dict(entry)
        _write_unlocked_atomic(path, cur)


def remove_paused_user(username: str, state_file: str = "") -> dict | None:
    uname = str(username or "").strip()
    path = (state_file or paused_state_file()).strip()
    if not uname or not path:
        return None
    with _state_file_lock(path):
        cur = _read_unlocked(path)
        removed = cur.pop(uname, None)
        if removed is not None:
            _write_unlocked_atomic(path, cur)
        return removed


def clear_paused_map(state_file: str = "") -> None:
    path = (state_file or paused_state_file()).strip()
    if not path:
        return
    with _state_file_lock(path):
        _write_unlocked_atomic(path, {})
