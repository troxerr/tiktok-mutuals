"""Shared Streamlit presentation helpers."""

from __future__ import annotations

import html
from datetime import datetime, timezone
from typing import Callable

import streamlit as st

from ..accounts import Account, AccountError
from ..config import APP_NAME, APP_TAGLINE, AppSettings
from ..metrics import DashboardMetrics
from ..rate_limiter import FollowAllowance, FollowBlocked
from ..utils import format_duration, format_local, format_short_local, parse_utc_iso

FLASH_KEY = "_mutual_growth_flash"

APP_CSS = """
<style>
:root {
    --ink: #161823;
    --muted: #6b7280;
    --line: #e7e7ec;
    --surface: #ffffff;
    --soft: #f7f7f9;
    --pink: #fe2c55;
    --teal: #0f9f98;
}
html, body, [class*="css"] {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}
.stApp {
    background:
        radial-gradient(circle at 8% 0%, rgba(254, 44, 85, 0.07), transparent 28rem),
        radial-gradient(circle at 96% 8%, rgba(37, 244, 238, 0.09), transparent 26rem),
        #fbfbfc;
}
.block-container {
    max-width: 1180px;
    padding-top: 2rem;
    padding-bottom: 5rem;
}
.hero {
    border: 1px solid var(--line);
    border-radius: 24px;
    padding: 2rem 2.2rem;
    background: rgba(255, 255, 255, 0.88);
    box-shadow: 0 20px 50px rgba(22, 24, 35, 0.05);
    margin-bottom: 1.35rem;
}
.hero-eyebrow {
    color: var(--pink);
    font-size: 0.72rem;
    font-weight: 800;
    letter-spacing: 0.13em;
    text-transform: uppercase;
    margin-bottom: 0.55rem;
}
.hero h1 {
    color: var(--ink);
    font-size: clamp(2rem, 4vw, 3rem);
    line-height: 1.03;
    letter-spacing: -0.055em;
    margin: 0;
}
.hero p {
    color: var(--muted);
    font-size: 1rem;
    margin: 0.7rem 0 0;
    max-width: 720px;
}
.hero-chips {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    margin-top: 1.15rem;
}
.hero-chip {
    background: var(--soft);
    border: 1px solid var(--line);
    border-radius: 999px;
    color: #4b5563;
    font-size: 0.74rem;
    font-weight: 650;
    padding: 0.28rem 0.66rem;
}
div[data-testid="stMetric"] {
    background: rgba(255, 255, 255, 0.9);
    border: 1px solid var(--line);
    border-radius: 18px;
    padding: 1rem 1.1rem;
    box-shadow: 0 8px 24px rgba(22, 24, 35, 0.035);
}
div[data-testid="stMetricLabel"] {
    color: var(--muted);
}
div[data-testid="stMetricValue"] {
    color: var(--ink);
    letter-spacing: -0.04em;
}
div[data-testid="stVerticalBlockBorderWrapper"] {
    background: rgba(255, 255, 255, 0.92);
    border-radius: 18px;
}
.stTabs [data-baseweb="tab-list"] {
    gap: 0.35rem;
    border-bottom: 1px solid var(--line);
}
.stTabs [data-baseweb="tab"] {
    border-radius: 10px 10px 0 0;
    font-weight: 650;
}
.stButton > button[kind="primary"] {
    border: 0;
    font-weight: 750;
}
.handle {
    color: var(--ink);
    font-size: 1.18rem;
    font-weight: 800;
    letter-spacing: -0.025em;
    margin: 0;
}
.meta {
    color: var(--muted);
    font-size: 0.79rem;
    margin-top: 0.22rem;
}
.pill {
    display: inline-block;
    border-radius: 999px;
    background: #f3f4f6;
    color: #4b5563;
    font-size: 0.69rem;
    font-weight: 700;
    padding: 0.16rem 0.54rem;
    margin-right: 0.32rem;
}
.pill-pink { background: #fff0f3; color: #d61f45; }
.pill-teal { background: #e9fbf9; color: #087a75; }
.pill-amber { background: #fff8e6; color: #9a6700; }
.rate-strip {
    border: 1px solid var(--line);
    border-radius: 18px;
    background: rgba(255, 255, 255, 0.92);
    padding: 1rem 1.1rem;
    margin-bottom: 1rem;
}
.small-note { color: var(--muted); font-size: 0.78rem; }
div[data-testid="stDataFrame"] {
    border: 1px solid var(--line);
    border-radius: 14px;
}
footer { visibility: hidden; }
</style>
"""


def inject_css() -> None:
    st.markdown(APP_CSS, unsafe_allow_html=True)


def render_hero() -> None:
    st.markdown(
        f"""
        <div class="hero">
            <div class="hero-eyebrow">Local-first · Human-in-the-loop</div>
            <h1>{html.escape(APP_NAME)}</h1>
            <p>{html.escape(APP_TAGLINE)} Open the profile in your own browser,
            perform the follow yourself, then log the outcome here.</p>
            <div class="hero-chips">
                <span class="hero-chip">No headless browser</span>
                <span class="hero-chip">No username/password access</span>
                <span class="hero-chip">SQLite on this machine</span>
                <span class="hero-chip">Hard safety caps</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def flash(message: str, kind: str = "success") -> None:
    st.session_state[FLASH_KEY] = (kind, message)


def render_flash() -> None:
    payload = st.session_state.pop(FLASH_KEY, None)
    if not payload:
        return
    kind, message = payload
    renderer = {
        "success": st.success,
        "warning": st.warning,
        "error": st.error,
        "info": st.info,
    }.get(kind, st.info)
    renderer(message)


def perform_action(action: Callable[[], object], success_message: str) -> None:
    """Run a domain action, surface its error, then rerun with a flash message."""

    try:
        action()
    except (AccountError, FollowBlocked) as exc:
        flash(str(exc), "error")
    except Exception as exc:  # pragma: no cover - defensive UI boundary
        flash(f"Unexpected error: {exc}", "error")
    else:
        flash(success_message, "success")
    st.rerun()


def render_metrics(metrics: DashboardMetrics) -> None:
    niche = metrics.best_niche
    best_value = niche.niche_tag if niche else "—"
    best_help = (
        f"{niche.mutuals}/{niche.followed} follow-backs in this niche."
        if niche
        else "Log some follows in a niche to see the leader."
    )
    columns = st.columns(4)
    columns[0].metric(
        "Total followed",
        f"{metrics.total_followed:,}",
        help="Accounts with a recorded follow, including mutuals confirmed from the queue.",
    )
    columns[1].metric(
        "Confirmed mutuals",
        f"{metrics.confirmed_mutuals:,}",
        help="Accounts you have explicitly confirmed follow you back.",
    )
    columns[2].metric(
        "Follow-back rate",
        f"{metrics.follow_back_rate:.1f}%",
        help="Confirmed mutuals divided by all recorded follows.",
    )
    columns[3].metric(
        "Best niche",
        best_value,
        delta=f"{niche.follow_back_rate:.0f}% follow-back" if niche else None,
        delta_color="off",
        help=best_help,
    )


def _countdown_body(next_iso: str) -> None:
    next_at = parse_utc_iso(next_iso)
    if next_at is None:
        return
    remaining = (next_at - datetime.now(timezone.utc)).total_seconds()
    if remaining <= 0:
        st.success("A follow slot is available. Refresh the page to reset the buttons.")
        return
    st.markdown(
        f"**Safety pause** · next follow slot in "
        f"<span style='font-variant-numeric: tabular-nums; font-weight: 750'>"
        f"{format_duration(remaining)}</span>",
        unsafe_allow_html=True,
    )
    st.progress(0.0, text="The limiter will open automatically when the window clears.")


_live_countdown = (
    st.fragment(run_every=1.0)(_countdown_body)
    if hasattr(st, "fragment")
    else _countdown_body
)


def render_pacing_panel(
    allowance: FollowAllowance,
    settings: AppSettings,
) -> None:
    with st.container(border=True):
        top = st.columns([1.3, 1.3, 1.4])
        top[0].metric(
            "Daily follows",
            f"{allowance.daily_used} / {allowance.daily_cap}",
            help="Counted from the local follow event ledger. Resets at local midnight.",
        )
        top[0].progress(allowance.daily_fraction)
        top[1].metric(
            "Rolling hour",
            f"{allowance.hourly_used} / {allowance.hourly_cap}",
            help="A strict rolling 60-minute window, not a clock hour.",
        )
        top[1].progress(allowance.hourly_fraction)
        with top[2]:
            if allowance.can_follow:
                st.success("Follow slot ready")
                st.caption(
                    f"{allowance.daily_remaining} left today · "
                    f"{allowance.hourly_remaining} left this hour"
                )
            else:
                st.error("Follow paused")
                st.caption(
                    f"Hard cap: {settings.daily_follow_cap}/day and "
                    f"{settings.hourly_follow_cap}/hour."
                )

        if not allowance.can_follow:
            st.warning(allowance.reason_text)
            if allowance.next_follow_at is not None:
                _live_countdown(allowance.next_follow_at.isoformat())
            st.caption(
                f"Daily reset: {format_short_local(allowance.daily_reset_at)} · "
                "Limits are enforced server-side in the local database."
            )
        elif allowance.warning:
            st.warning(allowance.warning)

        if st.button("Refresh limiter status", key="refresh_limiter", type="secondary"):
            st.rerun()


def state_pill(label: str, tone: str = "") -> str:
    tone_class = f" pill-{tone}" if tone else ""
    return f"<span class='pill{tone_class}'>{html.escape(label)}</span>"


def account_meta(account: Account) -> str:
    followed = (
        f"Followed {format_short_local(account.date_followed)}"
        if account.date_followed
        else f"Added {format_short_local(account.created_at)}"
    )
    return (
        f"<span class='meta'>{html.escape(followed)} · priority "
        f"{account.priority}</span>"
    )


def render_empty_state(title: str, body: str, icon: str = "🌱") -> None:
    st.markdown(
        f"""
        <div style="text-align:center; padding: 2.6rem 1rem; border: 1px dashed #d9d9e3;
                    border-radius: 18px; background: rgba(255,255,255,.65);">
            <div style="font-size: 2rem;">{icon}</div>
            <div style="font-weight: 800; color:#161823; margin-top:.35rem;">
                {html.escape(title)}
            </div>
            <div style="color:#6b7280; font-size:.9rem; margin-top:.25rem;">
                {html.escape(body)}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def pagination(
    total: int,
    page: int,
    page_size: int,
    key_prefix: str,
) -> int:
    """Render pagination and return the page to use for this rerun."""

    pages = max(1, (total + page_size - 1) // page_size)
    page = min(max(0, page), pages - 1)
    if pages <= 1:
        return page
    cols = st.columns([1, 3, 1])
    if cols[0].button("← Previous", key=f"{key_prefix}_prev", disabled=page <= 0):
        page -= 1
        st.session_state[f"{key_prefix}_page"] = page
        st.rerun()
    cols[1].caption(f"Page {page + 1} of {pages}")
    if cols[2].button("Next →", key=f"{key_prefix}_next", disabled=page >= pages - 1):
        page += 1
        st.session_state[f"{key_prefix}_page"] = page
        st.rerun()
    return page


def format_timestamp(value: str | None) -> str:
    return format_local(value)
