"""Tests for the interactive terminal follow session."""

from __future__ import annotations

from pathlib import Path

from follow_session import main
from tiktok_mutuals.accounts import add_targets, get_account_by_username
from tiktok_mutuals.importer import Target


def _target(username: str) -> Target:
    return Target(
        username=username,
        profile_url=f"https://www.tiktok.com/@{username}",
        niche_tag="booktok",
        priority=90,
    )


def test_session_logs_a_manual_follow(db_path: Path, monkeypatch) -> None:
    add_targets([_target("reader.one")], db_path)
    monkeypatch.setattr("builtins.input", lambda _prompt="": "f")

    code = main(["--db", str(db_path), "--no-open", "--limit", "1"])

    assert code == 0
    account = get_account_by_username("reader.one", db_path)
    assert account is not None
    assert account.workflow_state == "pending"
    assert account.follow_back_status == "pending"


def test_session_skips_without_consuming_a_slot(db_path: Path, monkeypatch) -> None:
    add_targets([_target("reader.two")], db_path)
    answers = iter(["s", "q"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(answers))

    code = main(["--db", str(db_path), "--no-open"])

    assert code == 0
    account = get_account_by_username("reader.two", db_path)
    assert account is not None
    assert account.workflow_state == "skipped"
