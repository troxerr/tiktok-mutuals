"""Account records, queue prioritization, and guarded workflow transitions."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Sequence

from .config import (
    MAX_NICHE_LENGTH,
    MAX_NOTE_LENGTH,
    PRIORITY_MAX,
    PRIORITY_MIN,
)
from .db import database_session, load_settings
from .importer import Target, build_profile_url, clean_niche, extract_username
from .rate_limiter import FollowAllowance, FollowBlocked, check_follow_allowance
from .utils import aware_now, to_utc_iso

STATE_ORDER = ("queued", "pending", "mutual", "unfollowed", "skipped")
STATE_LABELS = {
    "queued": "Queued",
    "pending": "Pending",
    "mutual": "Mutual",
    "unfollowed": "Unfollowed",
    "skipped": "Skipped",
}


class AccountError(RuntimeError):
    """Base class for user-facing workflow errors."""


class AccountNotFound(AccountError):
    pass


class InvalidTransition(AccountError):
    pass


@dataclass(frozen=True, slots=True)
class Account:
    id: int
    username: str
    profile_url: str
    niche_tag: str
    date_followed: str | None
    follow_back_status: str | None
    last_checked: str | None
    interaction_notes: str
    workflow_state: str
    is_blocked: bool
    blocked_reason: str
    priority: int
    source: str
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Account":
        return cls(
            id=int(row["id"]),
            username=row["username"],
            profile_url=row["profile_url"],
            niche_tag=row["niche_tag"],
            date_followed=row["date_followed"],
            follow_back_status=row["follow_back_status"],
            last_checked=row["last_checked"],
            interaction_notes=row["interaction_notes"],
            workflow_state=row["workflow_state"],
            is_blocked=bool(row["is_blocked"]),
            blocked_reason=row["blocked_reason"],
            priority=int(row["priority"]),
            source=row["source"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @property
    def handle(self) -> str:
        return f"@{self.username}"

    @property
    def state_label(self) -> str:
        return STATE_LABELS.get(self.workflow_state, self.workflow_state.title())


@dataclass(slots=True)
class AddTargetsResult:
    added: list[str]
    existing: list[str]
    blocked: list[str]

    @property
    def added_count(self) -> int:
        return len(self.added)

    @property
    def existing_count(self) -> int:
        return len(self.existing)

    @property
    def blocked_count(self) -> int:
        return len(self.blocked)

    @property
    def skipped_count(self) -> int:
        return self.existing_count + self.blocked_count


def _get_row(connection: sqlite3.Connection, account_id: int) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM accounts WHERE id = ?", (account_id,)
    ).fetchone()
    if row is None:
        raise AccountNotFound("That account is no longer in the local database.")
    return row


def get_account(account_id: int, db_path: Path | str | None = None) -> Account:
    with database_session(db_path) as connection:
        return Account.from_row(_get_row(connection, account_id))


def get_account_by_username(
    username: str, db_path: Path | str | None = None
) -> Account | None:
    with database_session(db_path) as connection:
        row = connection.execute(
            "SELECT * FROM accounts WHERE username = ? COLLATE NOCASE", (username,)
        ).fetchone()
    return Account.from_row(row) if row else None


def list_queue(
    db_path: Path | str | None = None,
    *,
    limit: int | None = None,
    offset: int = 0,
) -> list[Account]:
    sql = """
        SELECT *
        FROM accounts
        WHERE workflow_state = 'queued' AND is_blocked = 0
        ORDER BY priority DESC, created_at ASC, id ASC
    """
    parameters: list[object] = []
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        parameters.extend((max(1, limit), max(0, offset)))
    with database_session(db_path) as connection:
        rows = connection.execute(sql, parameters).fetchall()
    return [Account.from_row(row) for row in rows]


def count_queue(db_path: Path | str | None = None) -> int:
    with database_session(db_path) as connection:
        row = connection.execute(
            """
            SELECT COUNT(*) AS count
            FROM accounts
            WHERE workflow_state = 'queued' AND is_blocked = 0
            """
        ).fetchone()
    return int(row["count"]) if row else 0


def list_accounts(
    db_path: Path | str | None = None,
    *,
    workflow_states: Sequence[str] | None = None,
    include_blocked: bool = True,
    search: str = "",
) -> list[Account]:
    clauses: list[str] = []
    parameters: list[object] = []
    if workflow_states:
        placeholders = ", ".join("?" for _ in workflow_states)
        clauses.append(f"workflow_state IN ({placeholders})")
        parameters.extend(workflow_states)
    if not include_blocked:
        clauses.append("is_blocked = 0")
    if search.strip():
        clauses.append("(username LIKE ? OR niche_tag LIKE ?)")
        term = f"%{search.strip()}%"
        parameters.extend((term, term))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT *
        FROM accounts
        {where}
        ORDER BY
            CASE workflow_state
                WHEN 'pending' THEN 0
                WHEN 'queued' THEN 1
                WHEN 'mutual' THEN 2
                WHEN 'unfollowed' THEN 3
                ELSE 4
            END,
            updated_at DESC,
            username ASC
    """
    with database_session(db_path) as connection:
        rows = connection.execute(sql, parameters).fetchall()
    return [Account.from_row(row) for row in rows]


def list_pending(
    db_path: Path | str | None = None,
    *,
    include_recent: bool = True,
    now: datetime | None = None,
) -> list[Account]:
    current = aware_now(now)
    clauses = "workflow_state = 'pending' AND is_blocked = 0"
    parameters: list[object] = []
    if not include_recent:
        with database_session(db_path) as connection:
            hours = load_settings(connection).audit_after_hours
        cutoff = to_utc_iso(current - timedelta(hours=hours))
        clauses += " AND date_followed <= ?"
        parameters.append(cutoff)
    with database_session(db_path) as connection:
        rows = connection.execute(
            f"""
            SELECT *
            FROM accounts
            WHERE {clauses}
            ORDER BY date_followed ASC, id ASC
            """,
            parameters,
        ).fetchall()
    return [Account.from_row(row) for row in rows]


def add_targets(
    targets: Iterable[Target],
    db_path: Path | str | None = None,
    *,
    source: str = "manual paste",
    now: datetime | None = None,
) -> AddTargetsResult:
    """Insert new targets while filtering existing and blocked accounts."""

    unique_targets: dict[str, Target] = {}
    for target in targets:
        valid_username = extract_username(target.username)
        if valid_username:
            unique_targets.setdefault(valid_username.casefold(), target)
    if not unique_targets:
        return AddTargetsResult(added=[], existing=[], blocked=[])

    current = aware_now(now)
    now_iso = to_utc_iso(current)
    added: list[str] = []
    existing: list[str] = []
    blocked: list[str] = []

    with database_session(db_path, write=True) as connection:
        lookup: dict[str, bool] = {}
        usernames = list(unique_targets.keys())
        for start in range(0, len(usernames), 500):
            batch = usernames[start : start + 500]
            placeholders = ", ".join("?" for _ in batch)
            rows = connection.execute(
                f"""
                SELECT username, is_blocked
                FROM accounts
                WHERE username IN ({placeholders})
                """,
                batch,
            ).fetchall()
            for row in rows:
                lookup[row["username"].casefold()] = bool(row["is_blocked"])

        for key, target in unique_targets.items():
            if key in lookup:
                (blocked if lookup[key] else existing).append(target.username)
                continue
            username = extract_username(target.username)
            if not username:
                continue
            cursor = connection.execute(
                """
                INSERT INTO accounts (
                    username, profile_url, niche_tag, workflow_state,
                    priority, source, created_at, updated_at
                )
                VALUES (?, ?, ?, 'queued', ?, ?, ?, ?)
                ON CONFLICT(username) DO NOTHING
                """,
                (
                    username,
                    build_profile_url(username),
                    clean_niche(target.niche_tag),
                    max(PRIORITY_MIN, min(PRIORITY_MAX, int(target.priority))),
                    source.strip()[:100] or "manual paste",
                    now_iso,
                    now_iso,
                ),
            )
            if cursor.rowcount == 1:
                added.append(username)
            else:
                existing.append(username)

    return AddTargetsResult(added=added, existing=existing, blocked=blocked)


def _next_retry(allowance: FollowAllowance) -> str:
    if allowance.next_follow_at is None:
        return ""
    return allowance.next_follow_at.astimezone().strftime("%I:%M %p").lstrip("0")


def mark_followed(
    account_id: int,
    db_path: Path | str | None = None,
    *,
    now: datetime | None = None,
) -> Account:
    """Record a manual follow and consume one rate-limited slot."""

    current = aware_now(now)
    now_iso = to_utc_iso(current)
    with database_session(db_path, write=True) as connection:
        row = _get_row(connection, account_id)
        account = Account.from_row(row)
        if account.is_blocked:
            raise InvalidTransition(
                f"{account.handle} is on your do-not-follow list. Unblock it first."
            )
        if account.workflow_state == "pending":
            raise InvalidTransition(f"{account.handle} is already marked followed.")
        if account.workflow_state == "mutual":
            raise InvalidTransition(f"{account.handle} is already marked mutual.")
        if account.workflow_state == "unfollowed":
            raise InvalidTransition(
                f"{account.handle} was unfollowed. Requeueing is not available in this "
                "version."
            )
        if account.workflow_state != "queued":
            raise InvalidTransition(
                f"{account.handle} is not in the active follow queue."
            )

        allowance = check_follow_allowance(connection, now=current)
        if not allowance.can_follow:
            message = "Follow paused by the safety limiter. " + allowance.reason_text
            retry = _next_retry(allowance)
            if retry:
                message += f" Next slot around {retry}."
            raise FollowBlocked(message.strip(), allowance)

        connection.execute(
            """
            UPDATE accounts
            SET workflow_state = 'pending',
                follow_back_status = 'pending',
                date_followed = ?,
                last_checked = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (now_iso, now_iso, now_iso, account_id),
        )
        connection.execute(
            """
            INSERT INTO follow_events (account_id, event_type, occurred_at, note)
            VALUES (?, 'follow', ?, 'Recorded manually in the local dashboard')
            """,
            (account_id, now_iso),
        )
        updated = _get_row(connection, account_id)
    return Account.from_row(updated)


def mark_skipped(
    account_id: int,
    db_path: Path | str | None = None,
    *,
    now: datetime | None = None,
) -> Account:
    now_iso = to_utc_iso(aware_now(now))
    with database_session(db_path, write=True) as connection:
        account = Account.from_row(_get_row(connection, account_id))
        if account.is_blocked:
            raise InvalidTransition(f"{account.handle} is blocked.")
        if account.workflow_state == "skipped":
            return account
        if account.workflow_state != "queued":
            raise InvalidTransition(f"{account.handle} is not in the active queue.")
        connection.execute(
            """
            UPDATE accounts
            SET workflow_state = 'skipped',
                last_checked = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (now_iso, now_iso, account_id),
        )
        updated = _get_row(connection, account_id)
    return Account.from_row(updated)


def mark_mutual(
    account_id: int,
    db_path: Path | str | None = None,
    *,
    now: datetime | None = None,
) -> Account:
    """Confirm a mutual relationship.

    Marking a never-followed queue item as mutual records the best-known follow
    date without consuming a rate-limit slot, because no new follow happened in
    the app. Pending items keep their original follow date.
    """

    now_iso = to_utc_iso(aware_now(now))
    with database_session(db_path, write=True) as connection:
        account = Account.from_row(_get_row(connection, account_id))
        if account.is_blocked:
            raise InvalidTransition(f"{account.handle} is blocked.")
        if account.workflow_state == "mutual":
            return account
        if account.workflow_state not in {"queued", "skipped", "pending"}:
            raise InvalidTransition(
                f"{account.handle} cannot be marked mutual from "
                f"{account.state_label.lower()}."
            )
        connection.execute(
            """
            UPDATE accounts
            SET workflow_state = 'mutual',
                follow_back_status = 'mutual',
                date_followed = COALESCE(date_followed, ?),
                last_checked = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (now_iso, now_iso, now_iso, account_id),
        )
        updated = _get_row(connection, account_id)
    return Account.from_row(updated)


def mark_unfollowed(
    account_id: int,
    db_path: Path | str | None = None,
    *,
    now: datetime | None = None,
    note: str = "Marked as non-mutual after audit; unfollow manually.",
) -> Account:
    """Record a manual unfollow for a pending, non-mutual account."""

    now_iso = to_utc_iso(aware_now(now))
    with database_session(db_path, write=True) as connection:
        account = Account.from_row(_get_row(connection, account_id))
        if account.is_blocked:
            raise InvalidTransition(f"{account.handle} is blocked.")
        if account.workflow_state == "unfollowed":
            return account
        if account.workflow_state != "pending":
            raise InvalidTransition(
                f"{account.handle} can only be unfollowed from Pending. "
                "Mutuals are protected."
            )
        connection.execute(
            """
            UPDATE accounts
            SET workflow_state = 'unfollowed',
                follow_back_status = 'unfollowed',
                last_checked = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (now_iso, now_iso, account_id),
        )
        connection.execute(
            """
            INSERT INTO follow_events (account_id, event_type, occurred_at, note)
            VALUES (?, 'unfollow', ?, ?)
            """,
            (account_id, now_iso, note[:MAX_NOTE_LENGTH]),
        )
        updated = _get_row(connection, account_id)
    return Account.from_row(updated)


def mark_checked(
    account_id: int,
    db_path: Path | str | None = None,
    *,
    now: datetime | None = None,
) -> Account:
    now_iso = to_utc_iso(aware_now(now))
    with database_session(db_path, write=True) as connection:
        _get_row(connection, account_id)
        connection.execute(
            "UPDATE accounts SET last_checked = ?, updated_at = ? WHERE id = ?",
            (now_iso, now_iso, account_id),
        )
        updated = _get_row(connection, account_id)
    return Account.from_row(updated)


def set_blocked(
    account_id: int,
    blocked: bool,
    db_path: Path | str | None = None,
    *,
    reason: str = "",
) -> Account:
    now_iso = to_utc_iso(aware_now())
    with database_session(db_path, write=True) as connection:
        account = Account.from_row(_get_row(connection, account_id))
        if blocked and account.workflow_state == "mutual":
            raise InvalidTransition(
                f"{account.handle} is a confirmed mutual. Blocking is disabled so a "
                "real relationship is not overwritten by mistake."
            )
        connection.execute(
            """
            UPDATE accounts
            SET is_blocked = ?,
                blocked_reason = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (1 if blocked else 0, reason.strip()[:300] if blocked else "", now_iso, account_id),
        )
        updated = _get_row(connection, account_id)
    return Account.from_row(updated)


def requeue_skipped(
    account_id: int,
    db_path: Path | str | None = None,
) -> Account:
    now_iso = to_utc_iso(aware_now())
    with database_session(db_path, write=True) as connection:
        account = Account.from_row(_get_row(connection, account_id))
        if account.workflow_state != "skipped":
            raise InvalidTransition("Only skipped accounts can be requeued.")
        if account.is_blocked:
            raise InvalidTransition("Unblock this account before requeueing it.")
        connection.execute(
            """
            UPDATE accounts
            SET workflow_state = 'queued',
                follow_back_status = NULL,
                date_followed = NULL,
                updated_at = ?
            WHERE id = ?
            """,
            (now_iso, account_id),
        )
        updated = _get_row(connection, account_id)
    return Account.from_row(updated)


def update_account_details(
    account_id: int,
    db_path: Path | str | None = None,
    *,
    niche_tag: str | None = None,
    priority: int | None = None,
    interaction_notes: str | None = None,
) -> Account:
    now_iso = to_utc_iso(aware_now())
    updates: list[str] = []
    values: list[object] = []
    if niche_tag is not None:
        niche = clean_niche(niche_tag)
        updates.append("niche_tag = ?")
        values.append(niche[:MAX_NICHE_LENGTH])
    if priority is not None:
        updates.append("priority = ?")
        values.append(max(PRIORITY_MIN, min(PRIORITY_MAX, int(priority))))
    if interaction_notes is not None:
        updates.append("interaction_notes = ?")
        values.append(interaction_notes.strip()[:MAX_NOTE_LENGTH])
    if not updates:
        return get_account(account_id, db_path)
    updates.append("updated_at = ?")
    values.append(now_iso)
    values.append(account_id)
    with database_session(db_path, write=True) as connection:
        _get_row(connection, account_id)
        connection.execute(
            f"UPDATE accounts SET {', '.join(updates)} WHERE id = ?", values
        )
        updated = _get_row(connection, account_id)
    return Account.from_row(updated)


def bump_priority(
    account_id: int,
    db_path: Path | str | None = None,
    *,
    amount: int = 10,
) -> Account:
    with database_session(db_path, write=True) as connection:
        account = Account.from_row(_get_row(connection, account_id))
        new_priority = max(
            PRIORITY_MIN, min(PRIORITY_MAX, account.priority + int(amount))
        )
    return update_account_details(account_id, db_path, priority=new_priority)


def reset_database(db_path: Path | str | None = None) -> None:
    """Destructive test helper; not exposed in the UI."""

    path = Path(db_path) if db_path is not None else None
    with database_session(path, write=True) as connection:
        connection.execute("DELETE FROM follow_events")
        connection.execute("DELETE FROM accounts")
