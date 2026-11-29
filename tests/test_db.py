"""Schema, settings persistence, and validation tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from tiktok_mutuals.config import AppSettings, SettingsError, get_database_path
from tiktok_mutuals.db import (
    SCHEMA_VERSION,
    connect,
    database_session,
    initialize_database,
    load_settings,
    save_settings,
)


def test_schema_has_required_fields_and_version(db_path: Path) -> None:
    with database_session(db_path) as connection:
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(accounts)").fetchall()
        }
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    required = {
        "username",
        "profile_url",
        "niche_tag",
        "date_followed",
        "follow_back_status",
        "last_checked",
        "interaction_notes",
    }
    assert required.issubset(columns)
    assert version == SCHEMA_VERSION


def test_initialize_is_idempotent(db_path: Path) -> None:
    with database_session(db_path, write=True) as connection:
        connection.execute(
            """
            INSERT INTO accounts (
                username, profile_url, niche_tag, workflow_state,
                priority, source, created_at, updated_at
            )
            VALUES ('alice', 'https://www.tiktok.com/@alice',
                    'booktok', 'queued', 50, 'test',
                    '2026-06-15T12:00:00Z', '2026-06-15T12:00:00Z')
            """
        )
    initialize_database(db_path)
    with database_session(db_path) as connection:
        count = connection.execute("SELECT COUNT(*) AS count FROM accounts").fetchone()[
            "count"
        ]
    assert count == 1


def test_settings_round_trip(db_path: Path) -> None:
    desired = AppSettings(
        daily_follow_cap=35,
        hourly_follow_cap=8,
        cooldown_seconds=180,
        audit_after_hours=96,
    )
    with database_session(db_path, write=True) as connection:
        returned = save_settings(connection, desired)
    assert returned == desired

    with database_session(db_path) as connection:
        loaded = load_settings(connection)
    assert loaded == desired


def test_invalid_safety_settings_are_rejected(db_path: Path) -> None:
    with database_session(db_path, write=True) as connection:
        with pytest.raises(SettingsError):
            save_settings(
                connection,
                AppSettings(
                    daily_follow_cap=10,
                    hourly_follow_cap=10,
                    cooldown_seconds=90,
                    audit_after_hours=72,
                ),
            )


def test_malformed_setting_falls_back_to_safe_defaults(db_path: Path) -> None:
    with database_session(db_path, write=True) as connection:
        connection.execute(
            "UPDATE settings SET value = 'oops' WHERE key = 'daily_follow_cap'"
        )
    with database_session(db_path) as connection:
        loaded = load_settings(connection)
    assert loaded.daily_follow_cap == AppSettings().daily_follow_cap


def test_unique_username_is_case_insensitive(db_path: Path) -> None:
    with database_session(db_path, write=True) as connection:
        now = "2026-06-15T12:00:00Z"
        connection.execute(
            """
            INSERT INTO accounts (
                username, profile_url, niche_tag, workflow_state,
                priority, source, created_at, updated_at
            )
            VALUES ('Alice', 'https://www.tiktok.com/@Alice', 'booktok',
                    'queued', 0, 'test', ?, ?)
            """,
            (now, now),
        )
    with pytest.raises(sqlite3.IntegrityError):
        with database_session(db_path, write=True) as connection:
            connection.execute(
                """
                INSERT INTO accounts (
                    username, profile_url, niche_tag, workflow_state,
                    priority, source, created_at, updated_at
                )
                VALUES ('alice', 'https://www.tiktok.com/@alice', 'booktok',
                        'queued', 0, 'test', ?, ?)
                """,
                ("2026-06-15T12:00:00Z", "2026-06-15T12:00:00Z"),
            )


def test_database_path_can_be_overridden(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    override = tmp_path / "custom.db"
    monkeypatch.setenv("TIKTOK_MUTUALS_DB", str(override))
    assert get_database_path() == override.resolve()


def test_connect_creates_parent_directories(tmp_path: Path) -> None:
    nested = tmp_path / "nested" / "store.db"
    connection = connect(nested)
    connection.close()
    assert nested.exists()
