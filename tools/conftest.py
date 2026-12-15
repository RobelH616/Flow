"""Shared test settings: the Obsidian layer's background sync is off (tests call obsidian_sync.sync directly)."""
import os

os.environ.setdefault("OBSIDIAN_SYNC_OFF", "1")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _flow_present():
    """Tests act as a student at a card: Flow's presence gate (no generation after 10 min idle) is open."""
    try:
        from flow import spend
        spend.touch()
    except Exception:
        pass
    yield
