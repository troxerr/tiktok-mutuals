"""Workflow transition, deduplication, and audit tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tiktok_mutuals.accounts import (
    InvalidTransition,
    add_targets,
    get_account,
    get_account_by_username,
    list_accounts,
    list_pending,
    list_queue,
    mark_checked,
    mark_followed,
    mark_mutual,
    mark_skipped,
    mark_unfollowed,
    requeue_skipped,
    set_blocked,
    update_account_details,
)
from tiktok_mutuals.importer import Target
from tiktok_mutuals.rate_limiter import FollowBlocked

NOW = datetime(2026, 6, 15, 12, 0, tzinfo=timezone.utc)


def _target(username: str, niche: str = "booktok", priority: int = 50) -> Target:
    return Target(
        username=username,
        profile_url=f"https://www.tiktok.com/@{username}",
        niche_tag=niche,
        priority=priority,
    )


def test_add_targets_deduplicates_within_batch_and_database(db_path: Path) -> None:
    result = add_targets(
        [_target("Alice"), _target("alice"), _target("bob", priority=90)],
        db_path,
        now=NOW,
    )
    assert result.added == ["Alice", "bob"]
    assert len(list_queue(db_path)) == 2

    again = add_targets([_target("ALICE")], db_path, now=NOW)
    assert again.added == []
    assert again.existing == ["ALICE"]
    assert len(list_queue(db_path)) == 2


def test_do_not_follow_accounts_are_filtered(db_path: Path) -> None:
    add_targets([_target("alice")], db_path, now=NOW)
    account = get_account_by_username("alice", db_path)
    assert account is not None
    set_blocked(account.id, True, db_path, reason="personal request")

    result = add_targets([_target("alice")], db_path, now=NOW)
    assert result.added == []
    assert result.blocked == ["alice"]
    assert list_queue(db_path) == []

    with pytest.raises(InvalidTransition):
        mark_followed(account.id, db_path, now=NOW)


def test_priority_controls_queue_order(db_path: Path) -> None:
    add_targets(
        [_target("low", priority=10), _target("high", priority=90)],
        db_path,
        now=NOW,
    )
    assert [account.username for account in list_queue(db_path)] == ["high", "low"]


def test_follow_skip_and_requeue(db_path: Path) -> None:
    add_targets([_target("alice"), _target("bob")], db_path, now=NOW)
    alice = get_account_by_username("alice", db_path)
    bob = get_account_by_username("bob", db_path)
    assert alice is not None and bob is not None

    followed = mark_followed(alice.id, db_path, now=NOW)
    assert followed.workflow_state == "pending"
    assert followed.follow_back_status == "pending"
    assert followed.date_followed is not None
    assert followed.last_checked is not None

    skipped = mark_skipped(bob.id, db_path, now=NOW)
    assert skipped.workflow_state == "skipped"

    requeued = requeue_skipped(bob.id, db_path)
    assert requeued.workflow_state == "queued"


def test_cooldown_blocks_immediate_second_follow(db_path: Path) -> None:
    add_targets([_target("alice"), _target("bob")], db_path, now=NOW)
    alice = get_account_by_username("alice", db_path)
    bob = get_account_by_username("bob", db_path)
    assert alice is not None and bob is not None

    mark_followed(alice.id, db_path, now=NOW)
    with pytest.raises(FollowBlocked) as error:
        mark_followed(
            bob.id,
            db_path,
            now=NOW + timedelta(seconds=30),
        )
    assert "Cooldown active" in str(error.value)


def test_mutual_confirmation_and_unfollow_protection(db_path: Path) -> None:
    add_targets([_target("alice")], db_path, now=NOW)
    alice = get_account_by_username("alice", db_path)
    assert alice is not None

    mark_followed(alice.id, db_path, now=NOW)
    mutual = mark_mutual(alice.id, db_path, now=NOW + timedelta(hours=4))
    assert mutual.workflow_state == "mutual"
    assert mutual.follow_back_status == "mutual"
    assert mutual.date_followed is not None

    with pytest.raises(InvalidTransition):
        mark_unfollowed(alice.id, db_path, now=NOW + timedelta(hours=5))
    with pytest.raises(InvalidTransition):
        set_blocked(alice.id, True, db_path)


def test_mark_mutual_from_queue_preserves_a_follow_date(db_path: Path) -> None:
    add_targets([_target("alice")], db_path, now=NOW)
    alice = get_account_by_username("alice", db_path)
    assert alice is not None

    mutual = mark_mutual(alice.id, db_path, now=NOW)
    assert mutual.workflow_state == "mutual"
    assert mutual.date_followed is not None


def test_details_and_last_checked_update(db_path: Path) -> None:
    add_targets([_target("alice")], db_path, now=NOW)
    alice = get_account_by_username("alice", db_path)
    assert alice is not None

    updated = update_account_details(
        alice.id,
        db_path,
        niche_tag="  Slow   Living ",
        priority=87,
        interaction_notes="  Replied to my comment.  ",
    )
    assert updated.niche_tag == "slow living"
    assert updated.priority == 87
    assert updated.interaction_notes == "Replied to my comment."

    checked = mark_checked(alice.id, db_path, now=NOW)
    assert checked.last_checked is not None
    assert checked.interaction_notes == "Replied to my comment."


def test_pending_audit_window(db_path: Path) -> None:
    add_targets([_target("old", niche="booktok"), _target("new", niche="fitnesstok")], db_path, now=NOW)
    old = get_account_by_username("old", db_path)
    new = get_account_by_username("new", db_path)
    assert old is not None and new is not None

    mark_followed(old.id, db_path, now=NOW - timedelta(hours=120))
    mark_followed(new.id, db_path, now=NOW - timedelta(hours=2))

    all_pending = list_pending(db_path, include_recent=True, now=NOW)
    due = list_pending(db_path, include_recent=False, now=NOW)
    assert [account.username for account in all_pending] == ["old", "new"]
    assert [account.username for account in due] == ["old"]


def test_accounts_reject_unknown_id(db_path: Path) -> None:
    from tiktok_mutuals.accounts import AccountNotFound

    with pytest.raises(AccountNotFound):
        get_account(9999, db_path)
    assert list_accounts(db_path) == []
