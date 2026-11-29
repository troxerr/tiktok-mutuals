#!/usr/bin/env python3
"""Interactive terminal companion for the Daily queue.

This script removes the dashboard clicks, not the human decision. It opens the
next TikTok profile in your default browser, waits for you to review/follow it,
then records exactly the action you choose using the same SQLite ledger and
rate limiter as the Streamlit app.

It does not log in to TikTok, scrape profiles, or click Follow. Automating those
actions would violate TikTok's terms and put the account at risk.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from tiktok_mutuals.accounts import (
    Account,
    AccountError,
    add_targets,
    count_queue,
    list_queue,
    mark_followed,
    mark_mutual,
    mark_skipped,
)
from tiktok_mutuals.config import get_database_path
from tiktok_mutuals.db import (
    database_session,
    initialize_database,
    load_settings,
)
from tiktok_mutuals.importer import parse_targets
from tiktok_mutuals.rate_limiter import (
    FollowAllowance,
    FollowBlocked,
    check_follow_allowance,
)

RULE = "─" * 68


def _allowance(db_path: Path) -> FollowAllowance:
    with database_session(db_path) as connection:
        return check_follow_allowance(connection)


def _is_cooldown_only(allowance: FollowAllowance) -> bool:
    """True when the only blocker is the short gap between follows."""

    return (
        allowance.cooldown_remaining_seconds > 0
        and allowance.daily_used < allowance.daily_cap
        and allowance.hourly_used < allowance.hourly_cap
    )


def _print_pacing(allowance: FollowAllowance) -> None:
    print(
        f"Pacing: {allowance.daily_used}/{allowance.daily_cap} today  ·  "
        f"{allowance.hourly_used}/{allowance.hourly_cap} this hour  ·  "
        f"{allowance.daily_remaining} left today"
    )
    if allowance.warning:
        print(f"Warning: {allowance.warning}")


def _countdown(seconds: int) -> None:
    remaining = max(0, seconds)
    while remaining:
        minutes, secs = divmod(remaining, 60)
        print(f"\rCooldown: {minutes:02d}:{secs:02d} remaining ", end="", flush=True)
        time.sleep(1)
        remaining -= 1
    print("\rCooldown complete. Ready for the next follow.          ")


def _wait_or_exit(db_path: Path, *, wait: bool, limit: int | None) -> bool:
    """Return True when a follow slot is available, False when the session ends."""

    while True:
        allowance = _allowance(db_path)
        if allowance.can_follow:
            return True

        _print_pacing(allowance)
        print("Follow paused: " + " ".join(allowance.reasons))

        if not wait or not _is_cooldown_only(allowance):
            next_at = allowance.next_follow_at
            when = next_at.astimezone().strftime("%I:%M %p").lstrip("0") if next_at else "later"
            print(f"Session paused. Next allowed follow is around {when}.")
            if limit:
                print(f"Completed {limit} follow(s) this session.")
            return False

        _countdown(allowance.cooldown_remaining_seconds)


def _open_profile(account: Account, *, open_browser: bool) -> None:
    if not open_browser:
        return
    import webbrowser

    try:
        opened = webbrowser.open_new_tab(account.profile_url)
    except Exception:
        opened = False
    if not opened:
        print(f"Could not open a browser automatically. Open: {account.profile_url}")


def _show_account(account: Account) -> None:
    print(f"\n{RULE}")
    print(f"  {account.handle}   ·   {account.niche_tag}   ·   priority {account.priority}")
    print(f"  {account.profile_url}")
    if account.interaction_notes:
        notes = " ".join(account.interaction_notes.split())
        print(f"  Notes: {notes[:300]}")
    print(RULE)
    print("Review the profile in TikTok. Follow only if it is a real fit.")


def _prompt() -> str:
    print("\n  [f] Followed      log the follow and consume one slot")
    print("  [s] Skip          remove from the active queue")
    print("  [m] Already mutual")
    print("  [o] Reopen profile")
    print("  [q] Quit")
    while True:
        try:
            choice = input("Action: ").strip().lower()
        except EOFError:
            return "q"
        if choice in {"f", "followed"}:
            return "f"
        if choice in {"s", "skip"}:
            return "s"
        if choice in {"m", "mutual"}:
            return "m"
        if choice in {"o", "open"}:
            return "o"
        if choice in {"q", "quit", "exit"}:
            return "q"
        print("Choose f, s, m, o, or q.")


def _import_csv(path: Path, db_path: Path) -> None:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise SystemExit(f"Could not read {path}: {exc}") from exc

    parsed = parse_targets(text)
    for issue in parsed.issues[:5]:
        print(f"Ignored line {issue.line_number}: {issue.reason}")
    if len(parsed.issues) > 5:
        print(f"Ignored {len(parsed.issues) - 5} more invalid rows.")
    for duplicate in parsed.duplicates[:3]:
        print(f"Duplicate line {duplicate.line_number}: {duplicate.reason}")

    result = add_targets(
        parsed.targets,
        db_path,
        source=f"CSV import: {path.name}",
    )
    print(
        f"Import: {result.added_count} added, "
        f"{result.existing_count} already present, "
        f"{result.blocked_count} blocked."
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Open queued TikTok profiles one at a time and log your manual "
            "Follow/Skip/Mutual decisions."
        ),
        epilog=(
            "The follow itself stays manual. This tool only opens the profile "
            "and records the action with the app's safety limits."
        ),
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="SQLite file to use (default: data/mutuals.db or TIKTOK_MUTUALS_DB).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        metavar="N",
        help="Stop after N successful follows in this session.",
    )
    parser.add_argument(
        "--import-csv",
        type=Path,
        default=None,
        metavar="PATH",
        help="Import targets from a CSV before starting.",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="Do not open a browser; print the profile URL instead.",
    )
    parser.add_argument(
        "--no-wait",
        dest="wait",
        action="store_false",
        help="Exit when the cooldown is active instead of counting it down.",
    )
    parser.set_defaults(wait=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.limit is not None and args.limit < 1:
        print("--limit must be at least 1.", file=sys.stderr)
        return 2

    db_path = args.db.expanduser().resolve() if args.db else get_database_path()
    initialize_database(db_path)
    with database_session(db_path) as connection:
        settings = load_settings(connection)

    print("Mutual Growth · terminal follow session")
    print(f"Database: {db_path}")
    print(
        f"Limits: {settings.daily_follow_cap}/day, "
        f"{settings.hourly_follow_cap}/hour, "
        f"{settings.cooldown_seconds}s cooldown"
    )
    print("The follow is manual. This script opens the profile and logs your decision.")

    if args.import_csv:
        _import_csv(args.import_csv.expanduser().resolve(), db_path)

    followed = 0
    skipped = 0
    mutual = 0

    try:
        while True:
            if args.limit is not None and followed >= args.limit:
                print(f"\nFollow limit reached ({args.limit}).")
                break

            if not _wait_or_exit(db_path, wait=args.wait, limit=args.limit):
                break

            queued = list_queue(db_path, limit=1)
            if not queued:
                print("\nThe queue is empty. Add targets in the app or with --import-csv.")
                break

            account = queued[0]
            _print_pacing(_allowance(db_path))
            _show_account(account)
            _open_profile(account, open_browser=not args.no_open)

            action = _prompt()
            if action == "q":
                break
            if action == "o":
                _open_profile(account, open_browser=not args.no_open)
                continue
            if action == "s":
                try:
                    mark_skipped(account.id, db_path)
                except AccountError as exc:
                    print(f"Could not skip: {exc}")
                    continue
                skipped += 1
                print(f"Skipped {account.handle}.")
                continue
            if action == "m":
                try:
                    mark_mutual(account.id, db_path)
                except AccountError as exc:
                    print(f"Could not mark mutual: {exc}")
                    continue
                mutual += 1
                print(f"Marked {account.handle} mutual.")
                continue

            # action == "f"
            try:
                mark_followed(account.id, db_path)
            except FollowBlocked as exc:
                print(f"\nNot logged: {exc}")
                if not _wait_or_exit(db_path, wait=args.wait, limit=args.limit):
                    break
                # Return to the same account after the cooldown.
                continue
            except AccountError as exc:
                print(f"Could not log follow: {exc}")
                continue

            followed += 1
            print(f"Logged {account.handle} as followed ({followed} this session).")

    except KeyboardInterrupt:
        print("\nStopped.")

    remaining = count_queue(db_path)
    print(
        f"\nSession summary: {followed} followed, {skipped} skipped, "
        f"{mutual} mutual. Queue remaining: {remaining}."
    )
    if followed:
        print("Come back after the audit window and check Pending audit in the app.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
