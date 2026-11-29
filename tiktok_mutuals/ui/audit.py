"""Pending follow-back audit, follow-back metrics, and niche leaders."""

from __future__ import annotations

import html
from pathlib import Path

import streamlit as st

from ..accounts import (
    Account,
    list_pending,
    mark_checked,
    mark_mutual,
    mark_unfollowed,
)
from ..metrics import get_dashboard_metrics, recent_follow_events
from ..utils import aware_now, humanize_age, format_short_local
from .common import (
    account_meta,
    pagination,
    perform_action,
    render_empty_state,
    state_pill,
)

PAGE_SIZE = 6


def _audit_card(account: Account, db_path: Path | str | None) -> None:
    waiting = humanize_age(account.date_followed)
    with st.container(border=True):
        header, badge = st.columns([5, 1])
        with header:
            st.markdown(
                f"<div class='handle'>@{html.escape(account.username)}</div>"
                f"<div class='meta'>"
                f"{state_pill(account.niche_tag, 'teal')}"
                f"{state_pill(f'waiting {waiting}', 'amber')}"
                f"</div>",
                unsafe_allow_html=True,
            )
        badge.caption("Due")
        st.markdown(account_meta(account), unsafe_allow_html=True)
        if account.interaction_notes:
            st.caption(f"Notes: {account.interaction_notes[:280]}")

        check_actions = st.columns(2)
        check_actions[0].link_button(
            "Open profile ↗",
            account.profile_url,
            key=f"audit_open_{account.id}",
            width="stretch",
        )
        if check_actions[1].button(
            "Log recheck",
            key=f"audit_checked_{account.id}",
            width="stretch",
            help="Open the profile above, check for a follow-back, then log the check.",
        ):
            perform_action(
                lambda: mark_checked(account.id, db_path),
                f"Recheck logged for @{account.username}. The account stays pending "
                "until you mark mutual or unfollow.",
            )

        actions = st.columns(2)
        if actions[0].button(
            "Mark mutual",
            key=f"audit_mutual_{account.id}",
            type="primary",
            width="stretch",
        ):
            perform_action(
                lambda: mark_mutual(account.id, db_path),
                f"Confirmed @{account.username} as a mutual. Nice.",
            )
        if actions[1].button(
            "Unfollow (non-mutual)",
            key=f"audit_unfollow_{account.id}",
            width="stretch",
        ):
            perform_action(
                lambda: mark_unfollowed(account.id, db_path),
                f"Marked @{account.username} unfollowed. Unfollow them in the TikTok "
                "app if you have not already.",
            )


def _niche_table(metrics) -> None:
    niches = list(metrics.niche_performance)
    if not niches:
        st.info("Follow a few accounts to build niche performance data.")
        return
    niches.sort(
        key=lambda item: (
            item.followed >= 3,
            item.rank_score,
            item.followed,
            item.mutuals,
        ),
        reverse=True,
    )
    rows = [
        {
            "Niche": item.niche_tag,
            "Followed": item.followed,
            "Mutuals": item.mutuals,
            "Follow-back %": round(item.follow_back_rate, 1),
            "Pending": item.pending,
            "Unfollowed": item.unfollowed,
        }
        for item in niches[:25]
    ]
    st.dataframe(
        rows,
        hide_index=True,
        width="stretch",
        column_config={
            "Niche": st.column_config.TextColumn("Niche", width="medium"),
            "Followed": st.column_config.NumberColumn("Followed", format="%d"),
            "Mutuals": st.column_config.NumberColumn("Mutuals", format="%d"),
            "Follow-back %": st.column_config.NumberColumn(
                "Follow-back %", format="%.1f%%", min_value=0, max_value=100
            ),
            "Pending": st.column_config.NumberColumn("Pending", format="%d"),
            "Unfollowed": st.column_config.NumberColumn("Unfollowed", format="%d"),
        },
    )
    if any(item.followed < 3 for item in niches):
        st.caption(
            "The headline best niche favors tags with at least 3 follows; "
            "small-sample tags remain in the table for transparency."
        )


def _activity_table() -> None:
    events = recent_follow_events(limit=15)
    if not events:
        st.caption("No follow or unfollow events logged yet.")
        return
    rows = [
        {
            "When": format_short_local(row["occurred_at"]),
            "Account": f"@{row['username']}",
            "Niche": row["niche_tag"],
            "Action": row["event_type"].title(),
        }
        for row in events
    ]
    st.dataframe(rows, hide_index=True, width="stretch")


def render_audit_tab(db_path: Path | str | None = None) -> None:
    now = aware_now()
    metrics = get_dashboard_metrics(db_path, now=now)
    due = list_pending(db_path, include_recent=False, now=now)
    all_pending = list_pending(db_path, include_recent=True, now=now)
    due_ids = {account.id for account in due}
    recent = [account for account in all_pending if account.id not in due_ids]

    st.subheader("Pending audit")
    st.caption(
        f"Accounts followed more than {metrics.audit_after_hours} hours ago that are "
        "still waiting on a follow-back. Mutuals are always protected from the "
        "unfollow action."
    )

    summary = st.columns(4)
    summary[0].metric("Awaiting audit", len(due))
    summary[1].metric("Too recent", len(recent))
    summary[2].metric(
        "Confirmed mutuals",
        metrics.confirmed_mutuals,
        help=f"{metrics.follow_back_rate:.1f}% of all recorded follows.",
    )
    summary[3].metric("Unfollowed", metrics.unfollowed)

    if not due:
        render_empty_state(
            "Nothing needs an audit",
            "Every pending account is inside the audit window, or you have cleared them.",
            "🫶",
        )
    else:
        page = int(st.session_state.get("audit_page", 0))
        visible = due[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]
        if not visible:
            st.session_state["audit_page"] = 0
            st.rerun()
        for account in visible:
            _audit_card(account, db_path)
        pagination(len(due), page, PAGE_SIZE, "audit")

    with st.expander(f"Pending but still inside the {metrics.audit_after_hours}h window"):
        if recent:
            st.caption(
                "These accounts are not due yet. Give the follow-back time to land."
            )
            for account in recent[:30]:
                st.markdown(
                    f"- **@{html.escape(account.username)}** · "
                    f"{humanize_age(account.date_followed)} old · "
                    f"`{html.escape(account.niche_tag)}`",
                    unsafe_allow_html=True,
                )
        else:
            st.caption("No recent pending accounts.")

    st.divider()
    st.subheader("Best performing niche tags")
    st.caption(
        "Follow-back rate by niche, ranked with a small-sample smoothing penalty. "
        "Use this to decide where the next batch of targets should come from."
    )
    _niche_table(metrics)

    st.divider()
    st.subheader("Recent activity")
    _activity_table()
