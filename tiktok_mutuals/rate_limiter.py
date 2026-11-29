"""Safe follow pacing: local daily caps, rolling-hour caps, and cooldowns."""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

from .config import AppSettings
from .db import load_settings
from .utils import aware_now, local_day_bounds, parse_utc_iso, to_utc_iso


class FollowBlocked(RuntimeError):
    """Raised when a follow would exceed a safety limit."""

    def __init__(self, message: str, allowance: "FollowAllowance") -> None:
        super().__init__(message)
        self.allowance = allowance


@dataclass(frozen=True, slots=True)
class FollowAllowance:
    can_follow: bool
    daily_used: int
    hourly_used: int
    daily_cap: int
    hourly_cap: int
    cooldown_remaining_seconds: int
    retry_after_seconds: int
    next_follow_at: datetime | None
    daily_reset_at: datetime
    reasons: tuple[str, ...] = ()

    @property
    def daily_remaining(self) -> int:
        return max(0, self.daily_cap - self.daily_used)

    @property
    def hourly_remaining(self) -> int:
        return max(0, self.hourly_cap - self.hourly_used)

    @property
    def daily_fraction(self) -> float:
        if self.daily_cap <= 0:
            return 1.0
        return min(1.0, self.daily_used / self.daily_cap)

    @property
    def hourly_fraction(self) -> float:
        if self.hourly_cap <= 0:
            return 1.0
        return min(1.0, self.hourly_used / self.hourly_cap)

    @property
    def warning(self) -> str | None:
        if self.can_follow:
            if self.daily_used >= max(1, int(self.daily_cap * 0.8)):
                return (
                    f"Daily follow usage is high ({self.daily_used}/{self.daily_cap}). "
                    "Pause soon to stay under TikTok's radar."
                )
            if self.hourly_used >= max(1, self.hourly_cap - 1):
                return (
                    f"Hourly follow usage is high ({self.hourly_used}/{self.hourly_cap}). "
                    "Let the queue cool down before continuing."
                )
        return None

    @property
    def reason_text(self) -> str:
        return " ".join(self.reasons)


def _count_follows(
    connection: sqlite3.Connection,
    start_iso: str,
    end_iso: str,
    *,
    include_start: bool = True,
) -> int:
    comparison = ">=" if include_start else ">"
    row = connection.execute(
        f"""
        SELECT COUNT(*) AS count
        FROM follow_events
        WHERE event_type = 'follow'
          AND occurred_at {comparison} ?
          AND occurred_at <= ?
        """,
        (start_iso, end_iso),
    ).fetchone()
    return int(row["count"]) if row else 0


def _latest_follow(
    connection: sqlite3.Connection,
) -> tuple[str | None, datetime | None]:
    row = connection.execute(
        """
        SELECT occurred_at
        FROM follow_events
        WHERE event_type = 'follow'
        ORDER BY occurred_at DESC, id DESC
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        return None, None
    return row["occurred_at"], parse_utc_iso(row["occurred_at"])


def _oldest_recent_follow(
    connection: sqlite3.Connection,
    start_iso: str,
    end_iso: str,
) -> datetime | None:
    row = connection.execute(
        """
        SELECT occurred_at
        FROM follow_events
        WHERE event_type = 'follow'
          AND occurred_at > ?
          AND occurred_at <= ?
        ORDER BY occurred_at ASC, id ASC
        LIMIT 1
        """,
        (start_iso, end_iso),
    ).fetchone()
    return parse_utc_iso(row["occurred_at"]) if row else None


def check_follow_allowance(
    connection: sqlite3.Connection,
    *,
    now: datetime | None = None,
    settings: AppSettings | None = None,
) -> FollowAllowance:
    """Evaluate every pacing rule against the event ledger.

    This is a read-only check. The workflow layer calls it inside an immediate
    transaction, then re-checks before writing, so two rapid clicks cannot
    consume the same final slot.
    """

    current = aware_now(now)
    current_iso = to_utc_iso(current)
    config = settings or load_settings(connection)
    day_start, day_end, _ = local_day_bounds(current)
    day_start_iso = to_utc_iso(day_start)
    day_end_iso = to_utc_iso(day_end)
    hour_start = current - timedelta(hours=1)
    hour_start_iso = to_utc_iso(hour_start)

    daily_used = _count_follows(connection, day_start_iso, current_iso)
    hourly_used = _count_follows(
        connection, hour_start_iso, current_iso, include_start=False
    )
    _last_iso, last_follow = _latest_follow(connection)

    cooldown_remaining = 0
    if last_follow is not None:
        cooldown_until = last_follow + timedelta(seconds=config.cooldown_seconds)
        cooldown_remaining = max(
            0, math.ceil((cooldown_until - current).total_seconds())
        )

    blockers: list[tuple[int, str]] = []
    if daily_used >= config.daily_follow_cap:
        seconds = max(0, math.ceil((day_end - current).total_seconds()))
        blockers.append(
            (
                seconds,
                f"Daily cap reached ({daily_used}/{config.daily_follow_cap}). "
                "Your local day resets at midnight.",
            )
        )

    if hourly_used >= config.hourly_follow_cap:
        oldest = _oldest_recent_follow(connection, hour_start_iso, current_iso)
        if oldest is not None:
            hourly_until = oldest + timedelta(hours=1)
            seconds = max(0, math.ceil((hourly_until - current).total_seconds()))
        else:
            seconds = 3600
        blockers.append(
            (
                seconds,
                f"Hourly cap reached ({hourly_used}/{config.hourly_follow_cap}). "
                "Wait for the rolling hour to clear.",
            )
        )

    if cooldown_remaining > 0:
        blockers.append(
            (
                cooldown_remaining,
                f"Cooldown active ({cooldown_remaining}s remaining).",
            )
        )

    max_wait = max((seconds for seconds, _reason in blockers), default=0)
    reasons = tuple(reason for _seconds, reason in blockers)
    next_follow_at = current + timedelta(seconds=max_wait) if max_wait else current

    return FollowAllowance(
        can_follow=not blockers,
        daily_used=daily_used,
        hourly_used=hourly_used,
        daily_cap=config.daily_follow_cap,
        hourly_cap=config.hourly_follow_cap,
        cooldown_remaining_seconds=cooldown_remaining,
        retry_after_seconds=max_wait,
        next_follow_at=next_follow_at,
        daily_reset_at=day_end,
        reasons=reasons,
    )
