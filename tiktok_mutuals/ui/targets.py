"""Paste/CSV target discovery and queue import screen."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from ..accounts import AddTargetsResult, add_targets
from ..importer import (
    ParsedTargets,
    csv_template,
    merge_parsed_sources,
    parse_targets,
)
from .common import flash

REPORT_KEY = "_last_import_report"


def _import_report(
    parsed: ParsedTargets,
    result: AddTargetsResult,
) -> dict[str, object]:
    return {
        "added": result.added,
        "existing": result.existing,
        "blocked": result.blocked,
        "duplicates": [
            f"{'Line ' + str(issue.line_number) + ': ' if issue.line_number else ''}"
            f"{issue.reason}"
            for issue in parsed.duplicates
        ],
        "issues": [
            f"{'Line ' + str(issue.line_number) + ': ' if issue.line_number else ''}"
            f"{issue.reason} ({issue.raw})"
            for issue in parsed.issues
        ],
    }


def _render_report(report: dict[str, object]) -> None:
    added = list(report.get("added", []))
    existing = list(report.get("existing", []))
    blocked = list(report.get("blocked", []))
    duplicates = list(report.get("duplicates", []))
    issues = list(report.get("issues", []))

    with st.expander("Last import report", expanded=True):
        cols = st.columns(4)
        cols[0].metric("Added", len(added))
        cols[1].metric("Already stored", len(existing))
        cols[2].metric("Do not follow", len(blocked))
        cols[3].metric("Invalid / duplicates", len(duplicates) + len(issues))

        if added:
            st.success("Queued: " + ", ".join(f"@{name}" for name in added[:30]))
        if existing:
            st.caption(
                "Already in the database (not duplicated): "
                + ", ".join(f"@{name}" for name in existing[:30])
                + ("…" if len(existing) > 30 else "")
            )
        if blocked:
            st.caption(
                "Skipped because they are marked do not follow: "
                + ", ".join(f"@{name}" for name in blocked[:30])
                + ("…" if len(blocked) > 30 else "")
            )
        if duplicates or issues:
            st.warning("Some rows were ignored.")
            for item in [*duplicates, *issues][:25]:
                st.write(f"• {item}")
            if len(duplicates) + len(issues) > 25:
                st.caption("Only the first 25 ignored rows are shown.")


def render_targets_tab(db_path: Path | str | None = None) -> None:
    st.subheader("Add targets")
    st.caption(
        "Paste one handle or profile URL per line, paste a CSV, or upload a file. "
        "Usernames are normalized and deduplicated before they reach the queue."
    )

    left, right = st.columns([1.55, 1])
    with left:
        with st.form("add_targets_form", clear_on_submit=False):
            pasted = st.text_area(
                "Paste handles, profile URLs, or CSV text",
                height=190,
                placeholder=(
                    "@creator_one\n"
                    "https://www.tiktok.com/@creator_two\n"
                    "creator_three,booktok,60"
                ),
                help="Comma-separated rows can include niche and priority.",
            )
            upload = st.file_uploader(
                "…or upload a CSV",
                type=["csv", "txt"],
                help="UTF-8 CSV. Headers: username, profile_url, niche_tag, priority.",
            )
            cols = st.columns([1, 1])
            default_niche = cols[0].text_input(
                "Default niche tag",
                value="unspecified",
                help="Used when a row has no niche. Tags are normalized to lowercase.",
            )
            default_priority = cols[1].slider(
                "Default priority",
                min_value=0,
                max_value=100,
                value=50,
                help="Higher priority rises to the top of the queue.",
            )
            submitted = st.form_submit_button(
                "Add to queue", type="primary", width="stretch"
            )

        if submitted:
            chunks: list[str] = []
            source_parts: list[str] = []
            if pasted.strip():
                chunks.append(pasted)
                source_parts.append("paste")
            if upload is not None:
                try:
                    uploaded_text = upload.getvalue().decode("utf-8-sig")
                except UnicodeDecodeError:
                    flash("That file is not valid UTF-8 text or CSV.", "error")
                    st.rerun()
                chunks.append(uploaded_text)
                source_parts.append(f"csv:{upload.name}")
            if not chunks:
                st.warning("Add some text or choose a CSV first.")
            else:
                parsed = merge_parsed_sources(
                    [
                        parse_targets(
                            chunk,
                            default_niche=default_niche,
                            default_priority=default_priority,
                        )
                        for chunk in chunks
                    ]
                )
                if not parsed.targets:
                    st.session_state[REPORT_KEY] = _import_report(
                        parsed, AddTargetsResult(added=[], existing=[], blocked=[])
                    )
                    flash(
                        "No valid TikTok usernames were found. Check the import report.",
                        "warning",
                    )
                    st.rerun()
                result = add_targets(
                    parsed.targets,
                    db_path,
                    source=" + ".join(source_parts) or "manual paste",
                )
                st.session_state[REPORT_KEY] = _import_report(parsed, result)
                if result.added_count:
                    flash(
                        f"Added {result.added_count} target"
                        f"{'s' if result.added_count != 1 else ''} to the queue. "
                        f"Skipped {result.skipped_count} existing/blocked.",
                        "success",
                    )
                else:
                    flash(
                        "Nothing new was added. Every valid target was already stored "
                        "or blocked.",
                        "warning",
                    )
                st.rerun()

    with right:
        st.markdown("#### Import rules")
        st.markdown(
            """
            - `@handle`, bare handles, and `tiktok.com/@handle` links are accepted.
            - Existing accounts are never queued twice (case-insensitive).
            - Accounts marked **do not follow** are silently filtered out.
            - Priority `0–100` controls queue order; the oldest wins ties.
            - Duplicate rows inside one paste are collapsed.
            """
        )
        st.divider()
        st.markdown("#### CSV format")
        st.code(
            "username,profile_url,niche_tag,priority\n"
            "alice,https://www.tiktok.com/@alice,booktok,70\n"
            "bob,,fitnesstok,40",
            language="csv",
        )
        st.download_button(
            "Download CSV template",
            data=csv_template(),
            file_name="mutual-growth-targets.csv",
            mime="text/csv",
            width="stretch",
        )
        st.divider()
        st.caption(
            "No scraping or background browsing happens here. These rows are only "
            "candidates for your manual review."
        )

    report = st.session_state.get(REPORT_KEY)
    if report:
        _render_report(report)
