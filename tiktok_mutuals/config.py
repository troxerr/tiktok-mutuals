"""Application-wide constants and validated settings."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path

APP_NAME = "Mutual Growth"
APP_TAGLINE = "A safe, human-in-the-loop TikTok follow-for-follow desk."

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "data" / "mutuals.db"

DAILY_CAP_MIN = 30
DAILY_CAP_MAX = 50
HOURLY_CAP_MIN = 1
HOURLY_CAP_MAX = 10
COOLDOWN_MIN_SECONDS = 30
COOLDOWN_MAX_SECONDS = 900
AUDIT_MIN_HOURS = 24
AUDIT_MAX_HOURS = 168
PRIORITY_MIN = 0
PRIORITY_MAX = 100

DEFAULT_NICHE = "unspecified"
MAX_NOTE_LENGTH = 2_000
MAX_NICHE_LENGTH = 50

TIKTOK_PROFILE_TEMPLATE = "https://www.tiktok.com/@{username}"


class SettingsError(ValueError):
    """Raised when a settings value would weaken the safety limits."""


@dataclass(frozen=True, slots=True)
class AppSettings:
    """User-configurable limits. Defaults intentionally sit inside safe ranges."""

    daily_follow_cap: int = 40
    hourly_follow_cap: int = 10
    cooldown_seconds: int = 90
    audit_after_hours: int = 72

    def validated(self) -> "AppSettings":
        errors: list[str] = []
        if not DAILY_CAP_MIN <= self.daily_follow_cap <= DAILY_CAP_MAX:
            errors.append(
                f"Daily cap must be between {DAILY_CAP_MIN} and {DAILY_CAP_MAX}."
            )
        if not HOURLY_CAP_MIN <= self.hourly_follow_cap <= HOURLY_CAP_MAX:
            errors.append(
                f"Hourly cap must be between {HOURLY_CAP_MIN} and {HOURLY_CAP_MAX}."
            )
        if not COOLDOWN_MIN_SECONDS <= self.cooldown_seconds <= COOLDOWN_MAX_SECONDS:
            errors.append(
                "Cooldown must be between "
                f"{COOLDOWN_MIN_SECONDS} and {COOLDOWN_MAX_SECONDS} seconds."
            )
        if not AUDIT_MIN_HOURS <= self.audit_after_hours <= AUDIT_MAX_HOURS:
            errors.append(
                f"Audit window must be between {AUDIT_MIN_HOURS} and "
                f"{AUDIT_MAX_HOURS} hours."
            )
        if errors:
            raise SettingsError(" ".join(errors))
        return self

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


DEFAULT_SETTINGS = AppSettings()


def get_database_path() -> Path:
    """Return the SQLite path, allowing an environment override for backups/tests."""

    configured = os.environ.get("TIKTOK_MUTUALS_DB", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return DEFAULT_DATABASE_PATH
