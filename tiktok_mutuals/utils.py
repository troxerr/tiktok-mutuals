"""Small date/time and display helpers shared by the domain and UI layers."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone


def aware_now(now: datetime | None = None) -> datetime:
    """Return a timezone-aware datetime in UTC.

    Naive values are interpreted in the machine's local timezone. Tests and
    callers can pass an aware datetime to make time-dependent behavior exact.
    """

    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.astimezone()
    return now.astimezone(timezone.utc)


def to_utc_iso(value: datetime) -> str:
    """Serialize a datetime as a sortable, UTC ISO-8601 string."""

    return (
        aware_now(value)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def parse_utc_iso(value: str | None) -> datetime | None:
    """Parse a stored timestamp. Invalid or empty values safely return ``None``."""

    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def local_day_bounds(now: datetime | None = None) -> tuple[datetime, datetime, date]:
    """Return UTC start/end instants for the user's local calendar day."""

    local_now = aware_now(now).astimezone()
    local_start = datetime.combine(local_now.date(), time.min, tzinfo=local_now.tzinfo)
    local_end = local_start + timedelta(days=1)
    return (
        local_start.astimezone(timezone.utc),
        local_end.astimezone(timezone.utc),
        local_now.date(),
    )


def format_local(value: str | datetime | None, *, fallback: str = "—") -> str:
    """Format an ISO timestamp or datetime in the machine's local timezone."""

    if value is None:
        return fallback
    parsed = parse_utc_iso(value) if isinstance(value, str) else aware_now(value)
    if parsed is None:
        return fallback
    return parsed.astimezone().strftime("%b %d, %Y · %I:%M %p").replace(" 0", " ")


def format_short_local(value: str | datetime | None, *, fallback: str = "—") -> str:
    if value is None:
        return fallback
    parsed = parse_utc_iso(value) if isinstance(value, str) else aware_now(value)
    if parsed is None:
        return fallback
    return parsed.astimezone().strftime("%b %d, %I:%M %p").replace(" 0", " ")


def format_duration(seconds: float) -> str:
    """Format seconds as a compact countdown (e.g. ``1h 04m`` or ``02:15``)."""

    total = max(0, int(round(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes:02d}:{secs:02d}"


def age_in_hours(value: str | datetime | None, now: datetime | None = None) -> float:
    parsed = parse_utc_iso(value) if isinstance(value, str) else value
    if parsed is None:
        return 0.0
    parsed = aware_now(parsed)
    return max(0.0, (aware_now(now) - parsed).total_seconds() / 3600)


def humanize_age(value: str | datetime | None, now: datetime | None = None) -> str:
    hours = age_in_hours(value, now)
    if hours < 1:
        minutes = max(1, int(hours * 60))
        return f"{minutes}m"
    if hours < 24:
        return f"{int(hours)}h"
    days = int(hours // 24)
    remaining_hours = int(hours % 24)
    return f"{days}d {remaining_hours}h" if remaining_hours else f"{days}d"
