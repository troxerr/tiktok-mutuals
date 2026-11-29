"""Streamlit entry point for the Mutual Growth TikTok follow-for-follow app."""

from __future__ import annotations

import streamlit as st

st.set_page_config(
    page_title="Mutual Growth · TikTok F4F",
    page_icon="🤝",
    layout="wide",
    initial_sidebar_state="expanded",
)

from datetime import datetime  # noqa: E402

from tiktok_mutuals.accounts import count_queue  # noqa: E402
from tiktok_mutuals.config import get_database_path  # noqa: E402
from tiktok_mutuals.db import (  # noqa: E402
    database_session,
    initialize_database,
    load_settings,
)
from tiktok_mutuals.metrics import get_dashboard_metrics  # noqa: E402
from tiktok_mutuals.ui.audit import render_audit_tab  # noqa: E402
from tiktok_mutuals.ui.common import (  # noqa: E402
    inject_css,
    render_flash,
    render_hero,
    render_metrics,
)
from tiktok_mutuals.ui.manage import render_manage_tab  # noqa: E402
from tiktok_mutuals.ui.queue import render_queue_tab  # noqa: E402
from tiktok_mutuals.ui.targets import render_targets_tab  # noqa: E402

DB_PATH = get_database_path()

try:
    initialize_database(DB_PATH)
except Exception as exc:  # pragma: no cover - startup boundary
    st.error(
        "The database could not be initialized. Check file permissions and the "
        f"TIKTOK_MUTUALS_DB setting. Details: {exc}"
    )
    st.stop()

inject_css()
with database_session(DB_PATH) as _connection:
    SETTINGS = load_settings(_connection)

render_hero()
render_flash()

metrics = get_dashboard_metrics(DB_PATH)
render_metrics(metrics)

today = datetime.now().astimezone().strftime("%A, %B %d")
st.caption(
    f"{today} · {count_queue(DB_PATH)} queued · {metrics.pending_due} awaiting audit · "
    f"hard limits: {SETTINGS.daily_follow_cap}/day, {SETTINGS.hourly_follow_cap}/hour, "
    f"{SETTINGS.cooldown_seconds}s cooldown"
)

with st.sidebar:
    st.markdown("### How this works")
    st.markdown(
        """
        1. Add handles or a CSV in **Add targets**.
        2. Open each profile in **Daily queue** and follow manually.
        3. Log the action so pacing and metrics stay accurate.
        4. Clear **Pending audit** after the follow-back window.
        """
    )
    st.divider()
    st.markdown("### Guardrails")
    st.markdown(
        f"""
        - **{SETTINGS.daily_follow_cap}** follows per local day
        - **{SETTINGS.hourly_follow_cap}** follows per rolling hour
        - **{SETTINGS.cooldown_seconds}s** minimum between follows
        - **{SETTINGS.audit_after_hours}h** pending audit window
        """
    )
    st.caption(
        "These limits are enforced inside the app. TikTok enforces its own limits "
        "and may change them without notice; stay well below both."
    )
    st.divider()
    st.markdown("### Manual by design")
    st.caption(
        "No headless browser, no password access, no automated follows. The browser "
        "opens the profile; you make every decision."
    )
    st.divider()
    st.caption(f"Database: `{DB_PATH}`")

queue_tab, targets_tab, audit_tab, manage_tab = st.tabs(
    ["Daily queue", "Add targets", "Pending audit", "Manage"]
)

with queue_tab:
    render_queue_tab(SETTINGS, DB_PATH)

with targets_tab:
    render_targets_tab(DB_PATH)

with audit_tab:
    render_audit_tab(DB_PATH)

with manage_tab:
    render_manage_tab(DB_PATH)
