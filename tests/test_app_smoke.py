"""End-to-end smoke tests that the Streamlit app boots and renders real data."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from streamlit.testing.v1 import AppTest

from tiktok_mutuals.accounts import add_targets, mark_followed, mark_mutual, set_blocked
from tiktok_mutuals.accounts import get_account_by_username
from tiktok_mutuals.db import initialize_database
from tiktok_mutuals.importer import Target
from tiktok_mutuals.utils import aware_now

ROOT = Path(__file__).resolve().parents[1]


def test_streamlit_app_boots_without_exceptions(
    monkeypatch, tmp_path: Path
) -> None:
    database = tmp_path / "app-smoke.db"
    monkeypatch.setenv("TIKTOK_MUTUALS_DB", str(database))

    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30)
    app.run()

    assert not app.exception
    assert database.exists()
    assert len(app.metric) >= 4


def test_streamlit_app_renders_queue_audit_and_manage_with_data(
    monkeypatch, tmp_path: Path
) -> None:
    database = tmp_path / "app-data-smoke.db"
    initialize_database(database)
    add_targets(
        [
            Target("pending_one", "https://www.tiktok.com/@pending_one", "booktok", 70),
            Target("queued_one", "https://www.tiktok.com/@queued_one", "fitnesstok", 60),
            Target("mutual_one", "https://www.tiktok.com/@mutual_one", "booktok", 50),
            Target("blocked_one", "https://www.tiktok.com/@blocked_one", "spam", 10),
        ],
        database,
    )
    pending = get_account_by_username("pending_one", database)
    mutual = get_account_by_username("mutual_one", database)
    blocked = get_account_by_username("blocked_one", database)
    assert pending and mutual and blocked
    mark_followed(
        pending.id,
        database,
        now=aware_now() - timedelta(hours=80),
    )
    mark_mutual(mutual.id, database)
    set_blocked(blocked.id, True, database, reason="smoke test")

    monkeypatch.setenv("TIKTOK_MUTUALS_DB", str(database))
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30)
    app.run()

    assert not app.exception
    assert len(app.metric) >= 8
    rendered = "\n".join(block.value for block in app.markdown)
    assert "pending_one" in rendered
    assert "queued_one" in rendered
    assert any("Best performing niche tags" in item.value for item in app.subheader)
