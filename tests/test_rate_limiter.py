"""Rate limiter tests for daily caps, rolling hours, and cooldowns."""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from tiktok_mutuals.config import AppSettings
from tiktok_mutuals.db import database_session
from tiktok_mutuals.rate_limiter import check_follow_allowance
from tiktok_mutuals.utils import aware_now, local_day_bounds, to_utc_iso


def _late_local_now() -> datetime:
    """Return 23:30 on a fixed local date, with the correct offset for that date."""

    probe = datetime(2026, 6, 15, 12, 0, tzinfo=timezone.utc).astimezone()
    local_now = datetime.combine(probe.date(), time(23, 30), tzinfo=probe.tzinfo)
    return local_now.astimezone(timezone.utc)


def _seed_follows(db_path: Path, occurred_at: list[datetime]) -> None:
    with database_session(db_path, write=True) as connection:
        now_iso = to_utc_iso(occurred_at[0] if occurred_at else aware_now())
        connection.execute(
            """
            INSERT INTO accounts (
                username, profile_url, niche_tag, workflow_state,
                priority, source, created_at, updated_at
            )
            VALUES ('seed_account', 'https://www.tiktok.com/@seed_account',
                    'seed', 'queued', 0, 'test', ?, ?)
            """,
            (now_iso, now_iso),
        )
        account_id = connection.execute(
            "SELECT id FROM accounts WHERE username = 'seed_account'"
        ).fetchone()["id"]
        for moment in occurred_at:
            connection.execute(
                """
                INSERT INTO follow_events (account_id, event_type, occurred_at, note)
                VALUES (?, 'follow', ?, 'seed')
                """,
                (account_id, to_utc_iso(moment)),
            )


def test_rolling_hour_cap_excludes_the_exact_boundary(db_path: Path) -> None:
    now = datetime(2026, 6, 15, 12, 0, tzinfo=aware_now().tzinfo)
    recent = [now - timedelta(hours=1) + timedelta(minutes=minute) for minute in range(1, 11)]
    boundary = now - timedelta(hours=1)
    _seed_follows(db_path, [boundary, *recent])

    settings = AppSettings(
        daily_follow_cap=40,
        hourly_follow_cap=10,
        cooldown_seconds=90,
        audit_after_hours=72,
    )
    with database_session(db_path) as connection:
        allowance = check_follow_allowance(connection, now=now, settings=settings)
    assert allowance.hourly_used == 10
    assert allowance.can_follow is False
    assert "Hourly cap reached" in allowance.reason_text
    assert allowance.retry_after_seconds == 60

    later = now + timedelta(seconds=61)
    with database_session(db_path) as connection:
        reopened = check_follow_allowance(connection, now=later, settings=settings)
    assert reopened.hourly_used == 9
    assert reopened.can_follow is True


def test_daily_cap_blocks_until_local_midnight(db_path: Path) -> None:
    now = _late_local_now()
    day_start, day_end, _ = local_day_bounds(now)
    events = [
        max(day_start, now - timedelta(hours=16)) + timedelta(minutes=30 * index)
        for index in range(30)
    ]
    _seed_follows(db_path, events)
    settings = AppSettings(
        daily_follow_cap=30,
        hourly_follow_cap=10,
        cooldown_seconds=30,
        audit_after_hours=72,
    )
    with database_session(db_path) as connection:
        allowance = check_follow_allowance(connection, now=now, settings=settings)

    assert allowance.daily_used == 30
    assert allowance.daily_remaining == 0
    assert allowance.can_follow is False
    assert "Daily cap reached" in allowance.reason_text
    assert allowance.retry_after_seconds > 0
    assert allowance.next_follow_at is not None
    assert allowance.next_follow_at <= day_end


def test_cooldown_counts_down_and_releases(db_path: Path) -> None:
    now = datetime(2026, 6, 15, 12, 0, tzinfo=aware_now().tzinfo)
    _seed_follows(db_path, [now - timedelta(seconds=30)])
    settings = AppSettings(
        daily_follow_cap=40,
        hourly_follow_cap=10,
        cooldown_seconds=90,
        audit_after_hours=72,
    )
    with database_session(db_path) as connection:
        blocked = check_follow_allowance(
            connection, now=now, settings=settings
        )
    assert blocked.can_follow is False
    assert blocked.cooldown_remaining_seconds == 60
    assert "Cooldown active" in blocked.reason_text

    with database_session(db_path) as connection:
        released = check_follow_allowance(
            connection, now=now + timedelta(seconds=60), settings=settings
        )
    assert released.can_follow is True
    assert released.cooldown_remaining_seconds == 0


def test_warning_appears_near_the_daily_cap(db_path: Path) -> None:
    now = _late_local_now()
    day_start, _day_end, _ = local_day_bounds(now)
    events = [
        day_start + timedelta(hours=1 + index * 0.5) for index in range(24)
    ]
    _seed_follows(db_path, events)
    settings = AppSettings(
        daily_follow_cap=30,
        hourly_follow_cap=10,
        cooldown_seconds=30,
        audit_after_hours=72,
    )
    with database_session(db_path) as connection:
        allowance = check_follow_allowance(connection, now=now, settings=settings)

    assert allowance.daily_used == 24
    assert allowance.can_follow is True
    assert allowance.warning is not None
    assert "Daily follow usage is high" in allowance.warning
