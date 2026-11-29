"""Settings, do-not-follow controls, database editing, and export."""

from __future__ import annotations

import csv
import io
from pathlib import Path

import streamlit as st

from ..accounts import (
    Account,
    get_account_by_username,
    list_accounts,
    add_targets,
    requeue_skipped,
    set_blocked,
    update_account_details,
)
from ..config import (
    AUDIT_MAX_HOURS,
    AUDIT_MIN_HOURS,
    AppSettings,
    DEFAULT_SETTINGS,
    SettingsError,
    get_database_path,
)
from ..db import database_session, load_settings, save_settings
from ..importer import parse_targets
from ..utils import format_local, format_short_local
from .common import flash, format_timestamp, perform_action


def _load(db_path: Path | str | None) -> AppSettings:
    with database_session(db_path) as connection:
        return load_settings(connection)


def _settings_section(db_path: Path | str | None) -> None:
    current = _load(db_path)
    st.subheader("Safe pacing settings")
    st.caption(
        "The app enforces these caps when you log a follow. They are deliberately "
        "local and conservative; TikTok may still apply its own undocumented limits."
    )
    with st.form("pacing_settings"):
        one, two = st.columns(2)
        daily = one.slider(
            "Daily follow cap",
            min_value=30,
            max_value=50,
            value=int(current.daily_follow_cap),
            help="Accepted range is 30–50. 40 is the conservative default.",
        )
        hourly = two.slider(
            "Hourly follow cap",
            min_value=1,
            max_value=10,
            value=int(current.hourly_follow_cap),
            help="Never log more than this many follows in any rolling hour.",
        )
        three, four = st.columns(2)
        cooldown = three.number_input(
            "Minimum seconds between follows",
            min_value=30,
            max_value=900,
            value=int(current.cooldown_seconds),
            step=15,
            help="Longer cooldowns are safer. 90 seconds is the default.",
        )
        audit_hours = four.number_input(
            "Audit window (hours)",
            min_value=AUDIT_MIN_HOURS,
            max_value=AUDIT_MAX_HOURS,
            value=int(current.audit_after_hours),
            step=6,
            help="How long to wait before checking whether a follow became mutual.",
        )
        saved = st.form_submit_button(
            "Save pacing settings", type="primary", width="stretch"
        )
    if saved:
        try:
            new_settings = AppSettings(
                daily_follow_cap=int(daily),
                hourly_follow_cap=int(hourly),
                cooldown_seconds=int(cooldown),
                audit_after_hours=int(audit_hours),
            ).validated()
            with database_session(db_path, write=True) as connection:
                save_settings(connection, new_settings)
        except SettingsError as exc:
            st.error(str(exc))
        else:
            flash("Pacing settings saved. They apply immediately.", "success")
            st.rerun()

    if st.button(
        "Restore conservative defaults",
        width="content",
        help="Daily 40 · hourly 10 · 90s cooldown · 72h audit.",
    ):
        with database_session(db_path, write=True) as connection:
            save_settings(connection, DEFAULT_SETTINGS)
        flash("Conservative defaults restored.", "success")
        st.rerun()

    st.info(
        "A follow is only counted when you press Followed. Opening profiles, skipping, "
        "or confirming an existing mutual does not consume your cap."
    )


def _do_not_follow_section(db_path: Path | str | None) -> None:
    st.divider()
    st.subheader("Do-not-follow list")
    st.caption(
        "Blocked accounts are excluded from the queue, the audit, and every future "
        "import. Blocking protects a mutual relationship: confirmed mutuals must be "
        "handled in the app manually."
    )

    with st.form("do_not_follow_form"):
        text = st.text_area(
            "Add handles or profile URLs to never follow",
            height=100,
            placeholder="someone_i_should_not_follow\nhttps://www.tiktok.com/@another_account",
        )
        reason = st.text_input(
            "Reason (optional)", placeholder="competitor, spam, personal request…"
        )
        submitted = st.form_submit_button(
            "Add to do-not-follow", width="stretch"
        )

    if submitted:
        parsed = parse_targets(text)
        if not parsed.targets:
            st.warning("No valid TikTok usernames were found.")
        else:
            blocked: list[str] = []
            skipped_mutuals: list[str] = []
            for target in parsed.targets:
                existing = get_account_by_username(target.username, db_path)
                if existing is None:
                    add_targets([target], db_path, source="do-not-follow")
                    existing = get_account_by_username(target.username, db_path)
                if existing is None:
                    continue
                try:
                    set_blocked(existing.id, True, db_path, reason=reason)
                except Exception as exc:  # InvalidTransition has a useful message
                    skipped_mutuals.append(f"@{target.username}: {exc}")
                else:
                    blocked.append(target.username)
            if blocked:
                flash(
                    f"Marked {len(blocked)} account"
                    f"{'s' if len(blocked) != 1 else ''} do not follow.",
                    "success",
                )
            if skipped_mutuals:
                flash(" ".join(skipped_mutuals), "warning")
            st.rerun()

    accounts = list_accounts(db_path)
    blocked_accounts = [
        account for account in accounts if account.is_blocked
    ]
    if not blocked_accounts:
        st.caption("No accounts are blocked yet.")
        return

    st.markdown(f"**{len(blocked_accounts)} blocked**")
    for account in blocked_accounts[:100]:
        with st.container(border=True):
            left, right = st.columns([5, 1])
            with left:
                st.markdown(
                    f"**@{account.username}** · `{account.state_label}`"
                    + (f" · {format_short_local(account.updated_at)}" if account.updated_at else "")
                )
                if account.blocked_reason:
                    st.caption(f"Reason: {account.blocked_reason}")
                else:
                    st.caption("No reason recorded.")
            if right.button(
                "Unblock",
                key=f"unblock_{account.id}",
                width="stretch",
            ):
                perform_action(
                    lambda account_id=account.id: set_blocked(
                        account_id, False, db_path
                    ),
                    f"Unblocked @{account.username}. They can be imported again.",
                )
    if len(blocked_accounts) > 100:
        st.caption("Only the first 100 blocked accounts are shown.")


def _table_rows(accounts: list[Account]) -> list[dict[str, object]]:
    return [
        {
            "Username": f"@{account.username}",
            "State": account.state_label,
            "Niche": account.niche_tag,
            "Priority": account.priority,
            "Followed": format_short_local(account.date_followed),
            "Last checked": format_short_local(account.last_checked),
            "Notes": account.interaction_notes,
            "Blocked": "yes" if account.is_blocked else "",
        }
        for account in accounts
    ]


def _account_editor(account: Account, db_path: Path | str | None) -> None:
    st.markdown(f"#### Edit @{account.username}")
    st.markdown(
        f"`{account.state_label}` · followed {format_timestamp(account.date_followed)} "
        f"· last checked {format_timestamp(account.last_checked)}"
    )
    with st.form(f"edit_account_{account.id}"):
        niche = st.text_input(
            "Niche tag",
            value=account.niche_tag,
            key=f"manage_niche_{account.id}",
        )
        priority = st.slider(
            "Priority",
            min_value=0,
            max_value=100,
            value=int(account.priority),
            key=f"manage_priority_{account.id}",
        )
        notes = st.text_area(
            "Interaction notes",
            value=account.interaction_notes,
            height=90,
            key=f"manage_notes_{account.id}",
        )
        blocked = st.checkbox(
            "Do not follow",
            value=account.is_blocked,
            key=f"manage_blocked_{account.id}",
        )
        if blocked:
            reason = st.text_input(
                "Block reason",
                value=account.blocked_reason,
                key=f"manage_reason_{account.id}",
            )
        else:
            reason = ""
        save = st.form_submit_button(
            "Save account details", type="primary", width="stretch"
        )
    if save:
        try:
            update_account_details(
                account.id,
                db_path,
                niche_tag=niche,
                priority=int(priority),
                interaction_notes=notes,
            )
            if blocked != account.is_blocked:
                set_blocked(account.id, blocked, db_path, reason=reason)
        except Exception as exc:
            st.error(str(exc))
        else:
            flash(f"Updated @{account.username}.", "success")
            st.rerun()

    if account.workflow_state == "skipped":
        if st.button(
            "Move back to queue",
            key=f"requeue_{account.id}",
            width="stretch",
        ):
            perform_action(
                lambda: requeue_skipped(account.id, db_path),
                f"@{account.username} moved back into the queue.",
            )


def _database_section(db_path: Path | str | None) -> None:
    st.divider()
    st.subheader("Account database")
    accounts = list_accounts(db_path)
    if not accounts:
        st.info("The database is empty. Import targets to start your queue.")
        return

    filters = st.columns([1.2, 1.6])
    state = filters[0].selectbox(
        "View",
        options=[
            "All",
            "Queued",
            "Pending",
            "Mutual",
            "Unfollowed",
            "Skipped",
            "Blocked",
        ],
    )
    search = filters[1].text_input(
        "Search username or niche", placeholder="e.g. booktok"
    )

    if state == "Blocked":
        visible = [account for account in accounts if account.is_blocked]
        term = search.strip().lower()
        if term:
            visible = [
                account
                for account in visible
                if term in account.username.lower()
                or term in account.niche_tag.lower()
            ]
    elif state == "All":
        visible = [
            account
            for account in accounts
            if search.strip().lower() in account.username.lower()
            or search.strip().lower() in account.niche_tag.lower()
        ]
    else:
        target_state = state.lower()
        term = search.strip().lower()
        visible = [
            account
            for account in accounts
            if account.workflow_state == target_state
            and (
                not term
                or term in account.username.lower()
                or term in account.niche_tag.lower()
            )
        ]

    st.caption(f"Showing {len(visible)} of {len(accounts)} accounts.")
    if visible:
        st.dataframe(
            _table_rows(visible),
            hide_index=True,
            width="stretch",
            height=min(420, 56 + 35 * min(len(visible), 10)),
        )
        labels = {
            f"@{account.username}  ·  {account.state_label}  ·  #{account.id}": account
            for account in visible
        }
        selected_label = st.selectbox(
            "Select an account to edit", options=["—"] + list(labels.keys())
        )
        if selected_label != "—":
            _account_editor(labels[selected_label], db_path)
    else:
        st.caption("No accounts match this filter.")

    st.divider()
    st.subheader("Export")
    st.caption(
        "CSV export is a human-readable backup of every tracked field. Keep your "
        "SQLite database in the data/ directory for a full restore copy."
    )
    output = io.StringIO()
    fieldnames = [
        "username",
        "profile_url",
        "niche_tag",
        "date_followed",
        "follow_back_status",
        "last_checked",
        "interaction_notes",
        "workflow_state",
        "priority",
        "is_blocked",
        "blocked_reason",
        "source",
        "created_at",
        "updated_at",
    ]
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    for account in accounts:
        writer.writerow({field: getattr(account, field) for field in fieldnames})
    st.download_button(
        "Download accounts CSV",
        data=output.getvalue(),
        file_name="mutual-growth-accounts.csv",
        mime="text/csv",
        width="stretch",
    )
    effective_path = Path(db_path) if db_path is not None else get_database_path()
    st.caption(f"Active database: {effective_path}")


def render_manage_tab(db_path: Path | str | None = None) -> None:
    _settings_section(db_path)
    _do_not_follow_section(db_path)
    _database_section(db_path)
