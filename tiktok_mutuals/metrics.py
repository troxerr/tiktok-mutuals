"""Aggregate metrics for the dashboard, audit, and niche performance."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .db import database_session, load_settings
from .utils import aware_now, local_day_bounds, to_utc_iso


@dataclass(frozen=True, slots=True)
class NichePerformance:
    niche_tag: str
    followed: int
    mutuals: int
    pending: int
    unfollowed: int

    @property
    def follow_back_rate(self) -> float:
        if self.followed == 0:
            return 0.0
        return self.mutuals / self.followed * 100.0

    @property
    def rank_score(self) -> float:
        """Smoothed rate keeps a single lucky follow from dominating the ranking."""

        return (self.mutuals + 1.0) / (self.followed + 2.0)


@dataclass(frozen=True, slots=True)
class DashboardMetrics:
    total_followed: int
    confirmed_mutuals: int
    follow_back_rate: float
    queued: int
    pending: int
    pending_due: int
    pending_recent: int
    unfollowed: int
    skipped: int
    blocked: int
    today_follows: int
    daily_cap: int
    hourly_cap: int
    audit_after_hours: int
    best_niche: NichePerformance | None
    niche_performance: tuple[NichePerformance, ...]

    @property
    def mutual_targets_remaining(self) -> int:
        return max(0, self.total_followed - self.confirmed_mutuals)


def _niche_performance(connection: sqlite3.Connection) -> tuple[NichePerformance, ...]:
    rows = connection.execute(
        """
        SELECT
            niche_tag,
            COUNT(*) AS followed,
            SUM(CASE WHEN workflow_state = 'mutual' THEN 1 ELSE 0 END) AS mutuals,
            SUM(CASE WHEN workflow_state = 'pending' THEN 1 ELSE 0 END) AS pending,
            SUM(CASE WHEN workflow_state = 'unfollowed' THEN 1 ELSE 0 END) AS unfollowed
        FROM accounts
        WHERE date_followed IS NOT NULL
        GROUP BY niche_tag COLLATE NOCASE
        ORDER BY followed DESC, niche_tag ASC
        """
    ).fetchall()
    return tuple(
        NichePerformance(
            niche_tag=row["niche_tag"],
            followed=int(row["followed"]),
            mutuals=int(row["mutuals"] or 0),
            pending=int(row["pending"] or 0),
            unfollowed=int(row["unfollowed"] or 0),
        )
        for row in rows
    )


def get_dashboard_metrics(
    db_path: Path | str | None = None,
    *,
    now: datetime | None = None,
) -> DashboardMetrics:
    current = aware_now(now)
    with database_session(db_path) as connection:
        settings = load_settings(connection)
        cutoff_iso = to_utc_iso(
            current - timedelta(hours=settings.audit_after_hours)
        )
        day_start, day_end, _ = local_day_bounds(current)
        row = connection.execute(
            """
            SELECT
                SUM(CASE WHEN date_followed IS NOT NULL THEN 1 ELSE 0 END)
                    AS total_followed,
                SUM(CASE WHEN workflow_state = 'mutual' THEN 1 ELSE 0 END)
                    AS confirmed_mutuals,
                SUM(CASE WHEN workflow_state = 'queued' AND is_blocked = 0
                    THEN 1 ELSE 0 END) AS queued,
                SUM(CASE WHEN workflow_state = 'pending' AND is_blocked = 0
                    THEN 1 ELSE 0 END) AS pending,
                SUM(CASE WHEN workflow_state = 'pending' AND is_blocked = 0
                    AND date_followed <= ? THEN 1 ELSE 0 END) AS pending_due,
                SUM(CASE WHEN workflow_state = 'unfollowed' THEN 1 ELSE 0 END)
                    AS unfollowed,
                SUM(CASE WHEN workflow_state = 'skipped' AND is_blocked = 0
                    THEN 1 ELSE 0 END) AS skipped,
                SUM(CASE WHEN is_blocked = 1 THEN 1 ELSE 0 END) AS blocked
            FROM accounts
            """,
            (cutoff_iso,),
        ).fetchone()
        today_row = connection.execute(
            """
            SELECT COUNT(*) AS count
            FROM follow_events
            WHERE event_type = 'follow'
              AND occurred_at >= ?
              AND occurred_at < ?
            """,
            (to_utc_iso(day_start), to_utc_iso(day_end)),
        ).fetchone()
        niches = _niche_performance(connection)

    total_followed = int(row["total_followed"] or 0)
    mutuals = int(row["confirmed_mutuals"] or 0)
    pending = int(row["pending"] or 0)
    pending_due = int(row["pending_due"] or 0)
    eligible = [item for item in niches if item.followed >= 3]
    candidates = eligible or [item for item in niches if item.followed > 0]
    best_niche = (
        max(candidates, key=lambda item: (item.rank_score, item.followed, item.mutuals))
        if candidates
        else None
    )

    return DashboardMetrics(
        total_followed=total_followed,
        confirmed_mutuals=mutuals,
        follow_back_rate=(mutuals / total_followed * 100.0) if total_followed else 0.0,
        queued=int(row["queued"] or 0),
        pending=pending,
        pending_due=pending_due,
        pending_recent=max(0, pending - pending_due),
        unfollowed=int(row["unfollowed"] or 0),
        skipped=int(row["skipped"] or 0),
        blocked=int(row["blocked"] or 0),
        today_follows=int(today_row["count"] or 0),
        daily_cap=settings.daily_follow_cap,
        hourly_cap=settings.hourly_follow_cap,
        audit_after_hours=settings.audit_after_hours,
        best_niche=best_niche,
        niche_performance=niches,
    )


def recent_follow_events(
    db_path: Path | str | None = None,
    *,
    limit: int = 10,
) -> list[sqlite3.Row]:
    with database_session(db_path) as connection:
        return connection.execute(
            """
            SELECT
                e.event_type,
                e.occurred_at,
                e.note,
                a.username,
                a.niche_tag
            FROM follow_events AS e
            JOIN accounts AS a ON a.id = e.account_id
            ORDER BY e.occurred_at DESC, e.id DESC
            LIMIT ?
            """,
            (max(1, limit),),
        ).fetchall()
