"""Tests for the offline auto-follow simulator."""

from __future__ import annotations

from pathlib import Path

from demo_auto_follow import DEMO_PROFILES, review_profile, run_demo
from tiktok_mutuals.accounts import list_accounts


def test_strong_profile_is_recommended() -> None:
    review = review_profile(DEMO_PROFILES[0])
    assert review.score == 100
    assert review.verdict == "STRONG FIT"
    assert any("F4F" in reason for reason in review.reasons)


def test_brand_and_inactive_profiles_are_skipped() -> None:
    brand = review_profile(next(p for p in DEMO_PROFILES if p.is_brand))
    inactive = review_profile(
        next(p for p in DEMO_PROFILES if p.username == "inactive.clip.vault")
    )
    assert brand.verdict == "SKIP"
    assert brand.score < 60
    assert inactive.verdict == "SKIP"
    assert inactive.score < 60


def test_demo_follows_high_fit_and_skips_the_rest(tmp_path: Path) -> None:
    db_path = tmp_path / "demo.db"
    result = run_demo(db_path)

    assert result.followed == 3
    assert result.skipped == 3
    assert result.queue_remaining == 0
    assert result.metrics.total_followed == 3
    assert result.metrics.confirmed_mutuals == 0

    accounts = list_accounts(db_path)
    states = {account.username: account.workflow_state for account in accounts}
    assert states["demo.clip.circle"] == "pending"
    assert states["sample.streamer.clips"] == "pending"
    assert states["mock.vtuber.clips"] == "pending"
    assert states["inactive.clip.vault"] == "skipped"
    assert states["demo.brand.network"] == "skipped"
    assert states["private.clip.diary"] == "skipped"
