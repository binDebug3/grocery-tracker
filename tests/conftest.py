"""Shared fixtures for tracker request tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from grocery_tracker import app
from grocery_tracker.data import item_rules, store


@pytest.fixture
def tracker_receipt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Create a tracker, receipt, and protected photo for HTTP tests.

    Parameters
    ----------
    tmp_path : Path
        Isolated grocery data directory.
    monkeypatch : pytest.MonkeyPatch
        Request environment and application configuration overrides.

    Returns
    -------
    str
        Receipt identifier.
    """
    monkeypatch.setattr(app, "DATA_DIR", tmp_path)
    monkeypatch.setenv("GROCERY_AUTH_PROXY", "127.0.0.1")
    monkeypatch.setenv("GROCERY_ADMIN_SUBJECT", "admin")
    with store.connect(tmp_path, initial_owner="admin") as connection:
        receipt = store.create_receipt(connection, "images/receipt.jpg", None)
        item_rules.create_rule(
            connection,
            {
                "match_text": "secret",
                "name": "Secret label",
                "category": "Secret group",
            },
        )
    photo = tmp_path / "images" / "receipt.jpg"
    photo.parent.mkdir()
    photo.write_bytes(b"receipt photo")
    return receipt
