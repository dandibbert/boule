"""SQLite WAL connection pool, BEGIN IMMEDIATE transactions, and UTC helpers (§15)."""

from __future__ import annotations

import json
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, TypeVar

from backend.config import get_config
from backend.errors import retryable_busy

T = TypeVar("T")

# Allow injecting a custom clock for deterministic tests
_clock_override: Callable[[], datetime] | None = None


def set_clock(fn: Callable[[], datetime] | None) -> None:
    global _clock_override
    _clock_override = fn


def utc_now() -> datetime:
    if _clock_override is not None:
        dt = _clock_override()
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return format_iso(utc_now())


def format_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    dt = datetime.fromisoformat(value)
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def add_minutes_iso(dt: datetime, minutes: int) -> str:
    return format_iso(dt + timedelta(minutes=minutes))


def add_days_iso(dt: datetime, days: int) -> str:
    return format_iso(dt + timedelta(days=days))


def new_id(prefix: str = "") -> str:
    raw = uuid.uuid4().hex
    return f"{prefix}_{raw}" if prefix else raw


def new_high_entropy_token(prefix: str = "") -> str:
    # 32 random bytes = 256 bits entropy
    token = secrets.token_urlsafe(32)
    return f"{prefix}{token}"


def open_connection(db_path: Path | None = None) -> sqlite3.Connection:
    cfg = get_config()
    target = db_path or cfg.db_path
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(target),
        timeout=cfg.sqlite_busy_timeout_ms / 1000.0,
        isolation_level=None,  # Explicit transaction control (BEGIN / BEGIN IMMEDIATE)
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {int(cfg.sqlite_busy_timeout_ms)}")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


@contextmanager
def read_connection(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = open_connection(db_path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def write_transaction(
    db_path: Path | None = None,
    max_retries: int = 5,
    initial_backoff_s: float = 0.02,
) -> Iterator[sqlite3.Connection]:
    """Execute a write transaction using BEGIN IMMEDIATE with bounded SQLITE_BUSY retries (§15.3)."""
    conn = open_connection(db_path)
    attempt = 0
    try:
        while True:
            try:
                conn.execute("BEGIN IMMEDIATE")
                break
            except sqlite3.OperationalError as exc:
                msg = str(exc).lower()
                if ("locked" in msg or "busy" in msg) and attempt < max_retries:
                    attempt += 1
                    time.sleep(initial_backoff_s * (2 ** (attempt - 1)))
                    continue
                if "locked" in msg or "busy" in msg:
                    raise retryable_busy() from exc
                raise
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def record_audit(
    conn: sqlite3.Connection,
    actor_type: str,
    actor_id: str,
    action: str,
    entity_type: str,
    entity_id: str,
    detail: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_logs (id, actor_type, actor_id, action, entity_type, entity_id, detail_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            new_id("aud"),
            actor_type,
            actor_id,
            action,
            entity_type,
            entity_id,
            json.dumps(detail or {}, ensure_ascii=False, sort_keys=True),
            utc_now_iso(),
        ),
    )


def backup_sqlite_database(source_path: Path, dest_path: Path) -> None:
    """Consistent online SQLite backup using SQLite backup API (§15.5)."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    src = open_connection(source_path)
    dst = sqlite3.connect(str(dest_path))
    try:
        src.backup(dst)
        dst.execute("PRAGMA integrity_check")
    finally:
        dst.close()
        src.close()
