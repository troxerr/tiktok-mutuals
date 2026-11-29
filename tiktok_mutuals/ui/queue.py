"""Today's prioritized, rate-limited follow queue."""

from __future__ import annotations

import html
from pathlib import Path

import streamlit as st

from ..accounts import (
    Account,
    count_queue,
    list_queue,
    mark_followed,
    mark_mutual,
    mark_skipped,
)
from ..config import AppSettings
from ..db import database_session
from ..rate_limiter import check_follow_allowance
from ..utils import aware_now
from .common import (
    account_meta,
    format_timestamp,
    pagination,
    perform_action,
    render_empty_state,
    render_pacing_panel,
    state_pill,
)

PAGE_SIZE = 8


def _queue_card(account: Account, db_path: Path | str | None) -> None:
    with st.container(border=True):
        header, priority = st.columns([5, 1])
        with header:
            st.markdown(
                f"<div class='handle'>@{html.escape(account.username)}</div>"
                f"<div class='meta'>"
                f"{state_pill(account.niche_tag, 'teal')}"
                f"{state_pill(f'Priority {account.priority}', 'pink' if account.priority >= 50 else '')}"
                f"</div>",
                unsafe_allow_html=True,
            )
        priority.caption("Queued")
        st.markdown(account_meta(account), unsafe_allow_html=True)
        if account.interaction_notes:
            st.caption(f"Notes: {account.interaction_notes[:280]}")

        buttons = st.columns(4)
        buttons[0].link_button(
            "Open profile ↗",
            account.profile_url,
            key=f"queue_open_{account.id}",
            width="stretch",
        )
        if buttons[1].button(
            "Followed",
            key=f"queue_followed_{account.id}",
            type="primary",
            width="stretch",
        ):
            perform_action(
                lambda: mark_followed(account.id, db_path),
                f"Logged @{account.username} as followed. The limiter recorded one slot.",
            )
        if buttons[2].button(
            "Skip",
            key=f"queue_skip_{account.id}",
            width="stretch",
        ):
            perform_action(
                lambda: mark_skipped(account.id, db_path),
                f"Skipped @{account.username}. You can requeue them from Manage.",
            )
        if buttons[3].button(
            "Already mutual",
            key=f"queue_mutual_{account.id}",
            width="stretch",
        ):
            perform_action(
                lambda: mark_mutual(account.id, db_path),
                f"Confirmed @{account.username} as a mutual.",
            )


def render_queue_tab(
    settings: AppSettings,
    db_path: Path | str | None = None,
) -> None:
    now = aware_now()
    with database_session(db_path) as connection:
        allowance = check_follow_allowance(connection, now=now, settings=settings)

    total = count_queue(db_path)
    st.subheader("Today's queue")
    st.caption(
        f"{total} account{'s' if total != 1 else ''} waiting. Follow manually in "
        "your browser, then use the matching quick action. "
        f"Audit window: {settings.audit_after_hours}h."
    )
    render_pacing_panel(allowance, settings)

    page = int(st.session_state.get("queue_page", 0))
    queue = list_queue(db_path, limit=PAGE_SIZE, offset=page * PAGE_SIZE)
    if not queue:
        if total:
            st.session_state["queue_page"] = 0
            st.rerun()
        render_empty_state(
            "The queue is clear",
            "Add handles in the Add targets tab, or requeue a skipped account.",
            "✅",
        )
        return

    for account in queue:
        _queue_card(account, db_path)

    page = pagination(total, page, PAGE_SIZE, "queue")
    st.caption(
        f"Last page load: {format_timestamp(now.isoformat())}. "
        "The limiter re-checks on every action, even if this page is stale."
    )
