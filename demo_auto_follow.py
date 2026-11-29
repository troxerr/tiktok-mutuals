#!/usr/bin/env python3
"""Offline auto-follow demonstration for Mutual Growth.

This is a sandbox, not a TikTok bot. It uses fictional profiles, reviews their
mock bios/stats, scores fit, and records follows in a throwaway SQLite database.
It never opens TikTok, logs in, scrapes a live profile, or clicks a real Follow
button.

The scoring and auto-follow flow is deliberately separated from any network or
browser code so it can be tested safely. The real app remains human-in-the-loop.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tiktok_mutuals.accounts import (
    add_targets,
    count_queue,
    list_queue,
    mark_followed,
    mark_skipped,
)
from tiktok_mutuals.config import AppSettings, PROJECT_ROOT, get_database_path
from tiktok_mutuals.db import (
    database_session,
    initialize_database,
    load_settings,
    save_settings,
)
from tiktok_mutuals.importer import Target
from tiktok_mutuals.metrics import DashboardMetrics, get_dashboard_metrics
from tiktok_mutuals.utils import aware_now

DEFAULT_DEMO_DB = PROJECT_ROOT / "data" / "auto_follow_demo.db"
DEMO_NICHE = "livestream clips"


@dataclass(frozen=True, slots=True)
class DemoProfile:
    """A fictional profile used only by the simulator."""

    username: str
    niche: str
    bio: str
    followers: int
    following: int
    posts_last_30d: int
    avg_views: int
    priority: int
    is_brand: bool = False
    is_private: bool = False


@dataclass(frozen=True, slots=True)
class FitReview:
    score: int
    verdict: str
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DemoResult:
    followed: int
    skipped: int
    queue_remaining: int
    metrics: DashboardMetrics
    database: Path


DEMO_PROFILES: tuple[DemoProfile, ...] = (
    DemoProfile(
        username="demo.clip.circle",
        niche="livestream clips",
        bio="Daily Kick + Twitch clips. F4F? Drop MUTUALS in the comments.",
        followers=18_400,
        following=15_200,
        posts_last_30d=22,
        avg_views=41_000,
        priority=95,
    ),
    DemoProfile(
        username="sample.streamer.clips",
        niche="streamer clips",
        bio="Twitch and Kick highlight editor. Follow back active creators. #teamwork",
        followers=42_000,
        following=31_000,
        posts_last_30d=18,
        avg_views=55_000,
        priority=90,
    ),
    DemoProfile(
        username="mock.vtuber.clips",
        niche="vtuber clips",
        bio="VTuber clip channel. MUTUALS welcome. Daily uploads.",
        followers=9_800,
        following=8_900,
        posts_last_30d=12,
        avg_views=14_000,
        priority=80,
    ),
    DemoProfile(
        username="inactive.clip.vault",
        niche="livestream clips",
        bio="Old clip archive. No F4F.",
        followers=21_000,
        following=2_100,
        posts_last_30d=0,
        avg_views=400,
        priority=70,
    ),
    DemoProfile(
        username="demo.brand.network",
        niche="energy drink",
        bio="Official energy drink. Tag us in your stream clips.",
        followers=180_000,
        following=80,
        posts_last_30d=30,
        avg_views=30_000,
        priority=50,
        is_brand=True,
    ),
    DemoProfile(
        username="private.clip.diary",
        niche="private",
        bio="Private clip diary. Follow back.",
        followers=3_200,
        following=3_000,
        posts_last_30d=4,
        avg_views=2_000,
        priority=40,
        is_private=True,
    ),
)


def _count(value: int) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"{value / 1_000:.1f}K"
    return str(value)


def _niche_keywords(target_niche: str) -> set[str]:
    words = re.split(r"[^a-z0-9]+", target_niche.lower())
    return {word for word in words if len(word) > 2}


def review_profile(
    profile: DemoProfile,
    *,
    target_niche: str = DEMO_NICHE,
    threshold: int = 60,
) -> FitReview:
    """Score a fictional profile with transparent, local heuristics."""

    score = 20
    reasons: list[str] = ["baseline +20"]
    haystack = f"{profile.niche} {profile.bio}".lower()

    matches = sorted(word for word in _niche_keywords(target_niche) if word in haystack)
    if matches:
        score += 15
        reasons.append(f"niche match ({', '.join(matches)}) +15")
    else:
        score -= 15
        reasons.append("no niche keyword match -15")

    if 1_000 <= profile.followers <= 100_000:
        score += 15
        reasons.append("target follower size +15")
    elif 100_000 < profile.followers <= 250_000:
        score += 5
        reasons.append("large account +5")
    elif profile.followers > 250_000:
        score -= 10
        reasons.append("too large to notice follows -10")
    else:
        score -= 15
        reasons.append("too small -15")

    ratio = profile.following / max(1, profile.followers)
    if ratio >= 0.70:
        score += 20
        reasons.append(f"follows-back signal ({ratio:.2f}) +20")
    elif ratio >= 0.30:
        score += 10
        reasons.append(f"healthy following ratio ({ratio:.2f}) +10")
    elif ratio < 0.10:
        score -= 10
        reasons.append(f"very low following ratio ({ratio:.2f}) -10")

    if profile.posts_last_30d >= 10:
        score += 20
        reasons.append("highly active +20")
    elif profile.posts_last_30d >= 3:
        score += 10
        reasons.append("recently active +10")
    elif profile.posts_last_30d == 0:
        score -= 20
        reasons.append("no posts in 30 days -20")

    f4f_signals = (
        "f4f",
        "follow for follow",
        "follow-for-follow",
        "mutual",
        "follow back",
        "teamwork",
    )
    if any(signal in haystack for signal in f4f_signals):
        score += 20
        reasons.append("F4F/mutual signal +20")

    if profile.followers:
        view_ratio = profile.avg_views / profile.followers
        if view_ratio >= 0.50:
            score += 10
            reasons.append("strong views relative to followers +10")
        elif view_ratio >= 0.20:
            score += 5
            reasons.append("decent views relative to followers +5")
        elif view_ratio < 0.05:
            score -= 5
            reasons.append("weak recent reach -5")

    if profile.is_brand:
        score -= 40
        reasons.append("brand account -40")
    if profile.is_private:
        score -= 40
        reasons.append("private account -40")

    bounded = max(0, min(100, score))
    if bounded >= 80:
        verdict = "STRONG FIT"
    elif bounded >= threshold:
        verdict = "GOOD FIT"
    else:
        verdict = "SKIP"
    return FitReview(score=bounded, verdict=verdict, reasons=tuple(reasons))


def _targets(profiles: tuple[DemoProfile, ...]) -> list[Target]:
    return [
        Target(
            username=profile.username,
            profile_url=f"https://www.tiktok.com/@{profile.username}",
            niche_tag=profile.niche,
            priority=profile.priority,
        )
        for profile in profiles
    ]


def _reset_files(path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)


def run_demo(
    db_path: Path,
    *,
    profiles: tuple[DemoProfile, ...] = DEMO_PROFILES,
    target_niche: str = DEMO_NICHE,
    threshold: int = 60,
    limit: int | None = None,
) -> DemoResult:
    """Run the offline scoring and auto-follow flow.

    The follow timestamps advance by 31 simulated seconds per follow. That
    exercises the real cooldown and caps without making the demo wait.
    """

    initialize_database(db_path)
    with database_session(db_path, write=True) as connection:
        save_settings(
            connection,
            AppSettings(
                daily_follow_cap=30,
                hourly_follow_cap=10,
                cooldown_seconds=30,
                audit_after_hours=72,
            ),
        )

    add_targets(_targets(profiles), db_path, source="offline auto-follow demo")
    queue = list_queue(db_path)
    by_username = {profile.username.casefold(): profile for profile in profiles}
    base = aware_now().replace(microsecond=0)
    followed = 0
    skipped = 0

    for account in queue:
        if limit is not None and followed >= limit:
            break
        profile = by_username.get(account.username.casefold())
        if profile is None:
            continue
        review = review_profile(profile, target_niche=target_niche, threshold=threshold)
        print(f"\n@{account.username}  ·  {profile.niche}")
        print(
            f"  {_count(profile.followers)} followers · "
            f"{_count(profile.following)} following · "
            f"{profile.posts_last_30d} posts/30d · "
            f"{_count(profile.avg_views)} avg views"
        )
        print(f"  Bio: {profile.bio}")
        print(f"  Review: {review.score}/100 · {review.verdict}")
        print("  Why: " + "; ".join(review.reasons))

        if review.score >= threshold:
            now = base + timedelta(seconds=31 * followed)
            mark_followed(account.id, db_path, now=now)
            followed += 1
            print("  → AUTO-FOLLOWED in the demo database (simulated)")
        else:
            now = base + timedelta(seconds=31 * followed + 1)
            mark_skipped(account.id, db_path, now=now)
            skipped += 1
            print("  → SKIPPED (below threshold)")

    metrics_at = base + timedelta(seconds=31 * max(1, followed) + 2)
    metrics = get_dashboard_metrics(db_path, now=metrics_at)
    return DemoResult(
        followed=followed,
        skipped=skipped,
        queue_remaining=count_queue(db_path),
        metrics=metrics,
        database=db_path,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Offline auto-follow demo using fictional profiles.",
        epilog=(
            "This is a simulation. It makes no TikTok requests and never clicks "
            "a real Follow button."
        ),
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DEMO_DB,
        help=f"Demo SQLite path (default: {DEFAULT_DEMO_DB}).",
    )
    parser.add_argument(
        "--target-niche",
        default=DEMO_NICHE,
        help=f"Niche used by the scorer (default: {DEMO_NICHE!r}).",
    )
    parser.add_argument(
        "--threshold",
        type=int,
        default=60,
        help="Minimum score to auto-follow (0-100, default 60).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        metavar="N",
        help="Stop after N auto-follows.",
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="Keep an existing custom demo database instead of starting clean.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not 0 <= args.threshold <= 100:
        print("--threshold must be between 0 and 100.", file=sys.stderr)
        return 2
    if args.limit is not None and args.limit < 1:
        print("--limit must be at least 1.", file=sys.stderr)
        return 2

    db_path = args.db.expanduser().resolve()
    live_db = get_database_path().expanduser().resolve()
    if db_path == live_db:
        print(
            "Refusing to run the demo against the live mutuals database. "
            "Use the default demo path or a separate --db file.",
            file=sys.stderr,
        )
        return 2

    if not args.keep:
        _reset_files(db_path)

    print("AUTO-FOLLOW DEMO · offline simulation")
    print("No TikTok requests, login, browser, scraping, or real follows.")
    print(f"Database: {db_path}")
    print(
        f"Target niche: {args.target_niche} · threshold: {args.threshold}/100 · "
        "cooldown: 30s simulated"
    )

    result = run_demo(
        db_path,
        target_niche=args.target_niche,
        threshold=args.threshold,
        limit=args.limit,
    )
    with database_session(db_path) as connection:
        settings = load_settings(connection)

    print(f"\n{'─' * 68}")
    print(
        f"Result: {result.followed} auto-followed, {result.skipped} skipped, "
        f"{result.queue_remaining} left in queue."
    )
    print(
        f"Metrics: {result.metrics.total_followed} total followed, "
        f"{result.metrics.confirmed_mutuals} mutuals, "
        f"{result.metrics.follow_back_rate:.1f}% follow-back rate."
    )
    if result.metrics.best_niche:
        best = result.metrics.best_niche
        print(
            f"Best niche: {best.niche_tag} "
            f"({best.followed} followed, {best.mutuals} mutuals)."
        )
    print(
        f"Settings: {settings.daily_follow_cap}/day, "
        f"{settings.hourly_follow_cap}/hour, {settings.cooldown_seconds}s cooldown."
    )
    print("This demo changed only the SQLite file above.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
