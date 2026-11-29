"""Metric aggregation and niche ranking tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tiktok_mutuals.accounts import (
    add_targets,
    get_account_by_username,
    mark_followed,
    mark_mutual,
    mark_unfollowed,
)
from tiktok_mutuals.importer import Target
from tiktok_mutuals.metrics import get_dashboard_metrics


def _target(username: str, niche: str) -> Target:
    return Target(
        username=username,
        profile_url=f"https://www.tiktok.com/@{username}",
        niche_tag=niche,
        priority=50,
    )


def test_follow_back_metrics_and_niche_ranking(db_path: Path) -> None:
    now = datetime(2026, 6, 15, 12, 0, tzinfo=timezone.utc)
    add_targets(
        [
            _target("alice", "booktok"),
            _target("bob", "booktok"),
            _target("carol", "fitnesstok"),
            _target("dave", "booktok"),
        ],
        db_path,
        now=now,
    )

    alice = get_account_by_username("alice", db_path)
    bob = get_account_by_username("bob", db_path)
    carol = get_account_by_username("carol", db_path)
    dave = get_account_by_username("dave", db_path)
    assert alice and bob and carol and dave

    mark_followed(alice.id, db_path, now=now - timedelta(hours=101))
    mark_followed(dave.id, db_path, now=now - timedelta(hours=100))
    mark_followed(bob.id, db_path, now=now - timedelta(hours=99))
    mark_followed(carol.id, db_path, now=now - timedelta(hours=10))
    mark_mutual(alice.id, db_path, now=now - timedelta(hours=90))
    mark_unfollowed(dave.id, db_path, now=now - timedelta(hours=90))

    metrics = get_dashboard_metrics(db_path, now=now)

    assert metrics.total_followed == 4
    assert metrics.confirmed_mutuals == 1
    assert metrics.follow_back_rate == 25.0
    assert metrics.pending == 2
    assert metrics.pending_due == 1
    assert metrics.pending_recent == 1
    assert metrics.unfollowed == 1
    assert metrics.queued == 0
    assert metrics.best_niche is not None
    assert metrics.best_niche.niche_tag == "booktok"
    assert metrics.best_niche.followed == 3
    assert metrics.best_niche.mutuals == 1
    assert metrics.best_niche.follow_back_rate == pytest.approx(100.0 / 3.0)

    performance = {item.niche_tag: item for item in metrics.niche_performance}
    assert performance["booktok"].pending == 1
    assert performance["booktok"].unfollowed == 1
    assert performance["fitnesstok"].followed == 1
    assert performance["fitnesstok"].mutuals == 0
