"""用户定时任务休眠按时唤醒与执行完成后自动关闭调度器（schedule_wake.py）。

职责：
1. 持久化每用户从实例内 `dsh-web-activity.mjs` 上报的原生定时任务快照（`user_schedule_states`）；
2. 根据可配置环境参数计算三类决策集合：
   - `wake_users`：当前未运行且有临近到期定时任务的准入用户（由 Guardian 提前唤醒实例）；
   - `stop_users`：因定时任务唤醒、期间无真人交互、任务已执行完毕且近期无后续任务的非保活实例（由 Guardian 优雅关闭）；
   - `protected_users`：正在执行定时任务或即将触发的实例（并入 `keep-alive` 保护名单防止 idle-culler 误回收）。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import os

from sqlalchemy import text

from app.foundation import now_iso


def _env_int(name: str, default: int, *, lo: int = 0, hi: int = 86400) -> int:
    raw = str(os.environ.get(name, "") or "").strip()
    if not raw:
        return default
    try:
        return max(lo, min(hi, int(raw)))
    except (TypeError, ValueError):
        return default


def parse_iso_utc(raw: str | None) -> datetime | None:
    s = str(raw or "").strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _max_iso(a: str | None, b: str | None) -> str | None:
    da = parse_iso_utc(a)
    db = parse_iso_utc(b)
    if da is None:
        return db.isoformat() if db is not None else None
    if db is None:
        return da.isoformat()
    return (da if da >= db else db).isoformat()


def _norm_nonneg_int(val, default: int = 0) -> int:
    try:
        return max(0, int(val))
    except (TypeError, ValueError):
        return default


class ScheduleWakeStore:
    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS user_schedule_states (
                        username VARCHAR(128) PRIMARY KEY,
                        next_run_at VARCHAR(64),
                        pending_count INTEGER NOT NULL DEFAULT 0,
                        active_run_count INTEGER NOT NULL DEFAULT 0,
                        running_agents_count INTEGER NOT NULL DEFAULT 0,
                        last_human_activity_at VARCHAR(64),
                        last_run_completed_at VARCHAR(64),
                        woken_for_schedule_at VARCHAR(64),
                        wake_reason VARCHAR(64) NOT NULL DEFAULT '',
                        updated_at VARCHAR(64) NOT NULL DEFAULT ''
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_user_schedule_states_next_run "
                    "ON user_schedule_states (next_run_at)"
                )
            )

    def get(self, username: str) -> dict | None:
        uname = str(username or "").strip()
        if not uname:
            return None
        with self.engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT username, next_run_at, pending_count, active_run_count, "
                    "running_agents_count, last_human_activity_at, last_run_completed_at, "
                    "woken_for_schedule_at, wake_reason, updated_at "
                    "FROM user_schedule_states WHERE username = :u"
                ),
                {"u": uname},
            ).mappings().first()
        return dict(row) if row else None

    def list_all(self) -> list[dict]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT username, next_run_at, pending_count, active_run_count, "
                    "running_agents_count, last_human_activity_at, last_run_completed_at, "
                    "woken_for_schedule_at, wake_reason, updated_at "
                    "FROM user_schedule_states ORDER BY username"
                )
            ).mappings().all()
        return [dict(r) for r in rows]

    def upsert_instance_state(self, username: str, payload: dict) -> dict:
        uname = str(username or "").strip()
        if not uname:
            raise ValueError("username required")
        next_run_dt = parse_iso_utc(payload.get("next_run_at"))
        next_run_val = next_run_dt.isoformat() if next_run_dt is not None else None
        pending_count = _norm_nonneg_int(payload.get("pending_count"), 0)
        active_run_count = _norm_nonneg_int(payload.get("active_run_count"), 0)
        running_agents_count = _norm_nonneg_int(payload.get("running_agents_count"), 0)
        in_human = parse_iso_utc(payload.get("last_human_activity_at"))
        in_done = parse_iso_utc(payload.get("last_run_completed_at"))
        now_s = now_iso()

        with self.engine.begin() as conn:
            prev = conn.execute(
                text(
                    "SELECT last_human_activity_at, last_run_completed_at, "
                    "woken_for_schedule_at, wake_reason "
                    "FROM user_schedule_states WHERE username = :u"
                ),
                {"u": uname},
            ).mappings().first()
            prev_human = prev["last_human_activity_at"] if prev else None
            prev_done = prev["last_run_completed_at"] if prev else None
            woken_at = prev["woken_for_schedule_at"] if prev else None
            wake_reason = str(prev["wake_reason"] or "") if prev else ""

            merged_human = _max_iso(prev_human, in_human.isoformat() if in_human else None)
            merged_done = _max_iso(prev_done, in_done.isoformat() if in_done else None)

            # 若定时唤醒后用户本人打开并操作了工作台，立即转为正常人工会话，严禁自动关闭
            woken_dt = parse_iso_utc(woken_at)
            merged_human_dt = parse_iso_utc(merged_human)
            if woken_dt is not None and merged_human_dt is not None and merged_human_dt > woken_dt:
                woken_at = None
                wake_reason = ""

            params = {
                "u": uname,
                "next_run_at": next_run_val,
                "pending_count": pending_count,
                "active_run_count": active_run_count,
                "running_agents_count": running_agents_count,
                "last_human_activity_at": merged_human,
                "last_run_completed_at": merged_done,
                "woken_for_schedule_at": woken_at,
                "wake_reason": wake_reason,
                "updated_at": now_s,
            }
            if prev is None:
                conn.execute(
                    text(
                        "INSERT INTO user_schedule_states "
                        "(username, next_run_at, pending_count, active_run_count, running_agents_count, "
                        "last_human_activity_at, last_run_completed_at, woken_for_schedule_at, wake_reason, updated_at) "
                        "VALUES (:u, :next_run_at, :pending_count, :active_run_count, :running_agents_count, "
                        ":last_human_activity_at, :last_run_completed_at, :woken_for_schedule_at, :wake_reason, :updated_at)"
                    ),
                    params,
                )
            else:
                conn.execute(
                    text(
                        "UPDATE user_schedule_states SET "
                        "next_run_at = :next_run_at, "
                        "pending_count = :pending_count, "
                        "active_run_count = :active_run_count, "
                        "running_agents_count = :running_agents_count, "
                        "last_human_activity_at = :last_human_activity_at, "
                        "last_run_completed_at = :last_run_completed_at, "
                        "woken_for_schedule_at = :woken_for_schedule_at, "
                        "wake_reason = :wake_reason, "
                        "updated_at = :updated_at "
                        "WHERE username = :u"
                    ),
                    params,
                )
        return self.get(uname) or params

    def mark_woken(self, username: str, *, now_iso_str: str | None = None, reason: str = "scheduled_task") -> None:
        uname = str(username or "").strip()
        if not uname:
            return
        ts = now_iso_str or now_iso()
        with self.engine.begin() as conn:
            res = conn.execute(
                text(
                    "UPDATE user_schedule_states SET "
                    "woken_for_schedule_at = :ts, wake_reason = :r, updated_at = :ts "
                    "WHERE username = :u"
                ),
                {"u": uname, "ts": ts, "r": str(reason or "scheduled_task")[:64]},
            )
            if res.rowcount == 0:
                conn.execute(
                    text(
                        "INSERT INTO user_schedule_states "
                        "(username, woken_for_schedule_at, wake_reason, updated_at) "
                        "VALUES (:u, :ts, :r, :ts)"
                    ),
                    {"u": uname, "ts": ts, "r": str(reason or "scheduled_task")[:64]},
                )

    def clear_woken(self, username: str) -> None:
        uname = str(username or "").strip()
        if not uname:
            return
        ts = now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE user_schedule_states SET "
                    "woken_for_schedule_at = NULL, wake_reason = '', "
                    "active_run_count = 0, running_agents_count = 0, updated_at = :ts "
                    "WHERE username = :u"
                ),
                {"u": uname, "ts": ts},
            )


def compute_schedule_plan(
    states: list[dict],
    *,
    now_dt: datetime | None = None,
    running_users: set[str] | None = None,
    pending_users: set[str] | None = None,
    keep_alive_users: set[str] | None = None,
    allowed_fn: Callable[[str], bool] | None = None,
    lead_sec: int | None = None,
    post_run_grace_sec: int | None = None,
    rewake_window_sec: int | None = None,
    max_wake_wait_sec: int | None = None,
) -> dict[str, list[str]]:
    """纯函数调度计算：输出 wake_users / stop_users / protected_users。"""
    now = (now_dt or datetime.now(timezone.utc)).astimezone(timezone.utc)
    running = set(running_users or ())
    pending = set(pending_users or ())
    keep_alive = set(keep_alive_users or ())

    lead = _env_int("DSH_SCHEDULE_WAKE_LEAD_SEC", 75, lo=15, hi=900) if lead_sec is None else max(1, int(lead_sec))
    grace = (
        _env_int("DSH_SCHEDULE_POST_RUN_GRACE_SEC", 120, lo=10, hi=3600)
        if post_run_grace_sec is None
        else max(0, int(post_run_grace_sec))
    )
    rewake = (
        _env_int("DSH_SCHEDULE_REWAKE_WINDOW_SEC", 300, lo=30, hi=7200)
        if rewake_window_sec is None
        else max(0, int(rewake_window_sec))
    )
    max_wait = (
        _env_int("DSH_SCHEDULE_MAX_WAKE_WAIT_SEC", 600, lo=60, hi=14400)
        if max_wake_wait_sec is None
        else max(30, int(max_wake_wait_sec))
    )

    wake_users: list[str] = []
    stop_users: list[str] = []
    protected_users: list[str] = []

    for st in states:
        uname = str(st.get("username") or "").strip()
        if not uname:
            continue
        if allowed_fn is not None and not allowed_fn(uname):
            continue

        pending_count = _norm_nonneg_int(st.get("pending_count"), 0)
        active_run_count = _norm_nonneg_int(st.get("active_run_count"), 0)
        running_agents_count = _norm_nonneg_int(st.get("running_agents_count"), 0)
        next_run_dt = parse_iso_utc(st.get("next_run_at"))
        human_dt = parse_iso_utc(st.get("last_human_activity_at"))
        done_dt = parse_iso_utc(st.get("last_run_completed_at"))
        woken_dt = parse_iso_utc(st.get("woken_for_schedule_at"))

        is_running = uname in running
        is_pending = uname in pending
        has_due_soon = (
            pending_count > 0
            and next_run_dt is not None
            and (now - timedelta(hours=24)) <= next_run_dt <= (now + timedelta(seconds=lead))
        )
        has_upcoming_rewake = (
            pending_count > 0
            and next_run_dt is not None
            and next_run_dt <= (now + timedelta(seconds=rewake))
            and next_run_dt >= (now - timedelta(hours=24))
        )

        # 1) 保护名单：正在执行定时任务、即将触发、或刚被定时唤醒尚未达到自动关闭条件
        is_protected = active_run_count > 0 or has_due_soon

        # 2) 唤醒判断：休眠态 + 有临近/已到期定时任务 + 非 90s 内重复触发
        if not is_running and not is_pending and has_due_soon:
            recently_woken = woken_dt is not None and (now - woken_dt).total_seconds() < 90
            if not recently_woken:
                wake_users.append(uname)

        # 3) 自动关闭判断：仅针对因定时任务唤醒且期间无真人交互的非保活运行中实例
        should_stop = False
        if is_running and not is_pending and uname not in keep_alive and woken_dt is not None:
            human_took_over = human_dt is not None and human_dt > woken_dt
            if not human_took_over:
                busy = active_run_count > 0 or running_agents_count > 0
                if not busy and not has_upcoming_rewake:
                    completed_after_wake = done_dt is not None and done_dt >= woken_dt
                    if completed_after_wake and (now - done_dt).total_seconds() >= grace:
                        should_stop = True
                    elif (now - woken_dt).total_seconds() >= max_wait:
                        should_stop = True
                if not should_stop:
                    is_protected = True

        if should_stop:
            stop_users.append(uname)
        elif is_protected:
            protected_users.append(uname)

    return {
        "wake_users": wake_users,
        "stop_users": stop_users,
        "protected_users": protected_users,
    }
