"""SQLite connection management and schema for the mutuals desk."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import AppSettings, DEFAULT_SETTINGS, get_database_path
from .utils import aware_now, to_utc_iso

SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS accounts (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    username            TEXT NOT NULL COLLATE NOCASE,
    profile_url         TEXT NOT NULL,
    niche_tag           TEXT NOT NULL DEFAULT 'unspecified',
    date_followed       TEXT,
    follow_back_status  TEXT CHECK (
        follow_back_status IS NULL
        OR follow_back_status IN ('pending', 'mutual', 'unfollowed')
    ),
    last_checked        TEXT,
    interaction_notes   TEXT NOT NULL DEFAULT '',
    workflow_state      TEXT NOT NULL DEFAULT 'queued' CHECK (
        workflow_state IN ('queued', 'skipped', 'pending', 'mutual', 'unfollowed')
    ),
    is_blocked          INTEGER NOT NULL DEFAULT 0 CHECK (is_blocked IN (0, 1)),
    blocked_reason      TEXT NOT NULL DEFAULT '',
    priority            INTEGER NOT NULL DEFAULT 0,
    source              TEXT NOT NULL DEFAULT '',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    UNIQUE (username),
    CHECK (
        (workflow_state IN ('queued', 'skipped')
            AND follow_back_status IS NULL
            AND date_followed IS NULL)
        OR
        (workflow_state = 'pending'
            AND follow_back_status = 'pending'
            AND date_followed IS NOT NULL)
        OR
        (workflow_state = 'mutual'
            AND follow_back_status = 'mutual'
            AND date_followed IS NOT NULL)
        OR
        (workflow_state = 'unfollowed'
            AND follow_back_status = 'unfollowed'
            AND date_followed IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_accounts_queue
    ON accounts (is_blocked, workflow_state, priority DESC, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_accounts_followed
    ON accounts (date_followed);
CREATE INDEX IF NOT EXISTS idx_accounts_niche
    ON accounts (niche_tag COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS follow_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id  INTEGER NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
    event_type  TEXT NOT NULL CHECK (event_type IN ('follow', 'unfollow')),
    occurred_at TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_follow_events_time
    ON follow_events (occurred_at);
CREATE INDEX IF NOT EXISTS idx_follow_events_account
    ON follow_events (account_id, occurred_at DESC);

CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open a configured SQLite connection.

    A fresh connection is used per Streamlit rerun/operation. That keeps the
    app thread-safe and avoids SQLite objects leaking across Streamlit threads.
    """

    path = Path(db_path) if db_path is not None else get_database_path()
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(
        str(path),
        timeout=15,
        isolation_level=None,
        check_same_thread=False,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 15000")
    connection.execute("PRAGMA synchronous = NORMAL")
    if str(path) != ":memory:":
        connection.execute("PRAGMA journal_mode = WAL")
    return connection


@contextmanager
def database_session(
    db_path: Path | str | None = None,
    *,
    write: bool = False,
) -> Iterator[sqlite3.Connection]:
    """Yield a connection and manage a write transaction when requested."""

    connection = connect(db_path)
    try:
        if write:
            connection.execute("BEGIN IMMEDIATE")
        yield connection
        if write:
            connection.execute("COMMIT")
    except Exception:
        if write and connection.in_transaction:
            connection.execute("ROLLBACK")
        raise
    finally:
        connection.close()


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Manage an immediate transaction on an existing connection."""

    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except Exception:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise
    else:
        connection.execute("COMMIT")


def initialize_database(db_path: Path | str | None = None) -> Path | str:
    """Create the schema and seed safety defaults. Safe to call on every launch."""

    path = Path(db_path) if db_path is not None else get_database_path()
    connection = connect(path)
    try:
        version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                "This database was created by a newer version of Mutual Growth "
                f"(schema {version}; app supports {SCHEMA_VERSION})."
            )
        if version < SCHEMA_VERSION:
            connection.executescript(SCHEMA_SQL)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        _seed_settings(connection)
    finally:
        connection.close()
    return path


def _seed_settings(connection: sqlite3.Connection) -> None:
    now = to_utc_iso(aware_now())
    for key, value in DEFAULT_SETTINGS.as_dict().items():
        connection.execute(
            """
            INSERT INTO settings (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO NOTHING
            """,
            (key, str(value), now),
        )


def _read_int_setting(
    connection: sqlite3.Connection, key: str, fallback: int
) -> int:
    row = connection.execute(
        "SELECT value FROM settings WHERE key = ?", (key,)
    ).fetchone()
    if row is None:
        return fallback
    try:
        return int(row["value"])
    except (TypeError, ValueError):
        return fallback


def load_settings(connection: sqlite3.Connection) -> AppSettings:
    """Load settings, falling back to safe defaults if a value is malformed."""

    settings = AppSettings(
        daily_follow_cap=_read_int_setting(
            connection, "daily_follow_cap", DEFAULT_SETTINGS.daily_follow_cap
        ),
        hourly_follow_cap=_read_int_setting(
            connection, "hourly_follow_cap", DEFAULT_SETTINGS.hourly_follow_cap
        ),
        cooldown_seconds=_read_int_setting(
            connection, "cooldown_seconds", DEFAULT_SETTINGS.cooldown_seconds
        ),
        audit_after_hours=_read_int_setting(
            connection, "audit_after_hours", DEFAULT_SETTINGS.audit_after_hours
        ),
    )
    try:
        return settings.validated()
    except ValueError:
        return DEFAULT_SETTINGS


def save_settings(
    connection: sqlite3.Connection, settings: AppSettings
) -> AppSettings:
    """Validate and persist settings. Invalid safety values are rejected."""

    valid = settings.validated()
    now = to_utc_iso(aware_now())
    for key, value in valid.as_dict().items():
        connection.execute(
            """
            INSERT INTO settings (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            (key, str(value), now),
        )
    return valid
