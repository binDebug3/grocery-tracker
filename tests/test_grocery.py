"""Verify receipt persistence, human corrections, and store-specific rules."""

from __future__ import annotations

import base64
import json
import sqlite3
from email.message import Message
from http.server import HTTPServer
from io import BytesIO
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, Mock
from urllib.error import HTTPError, URLError

import pytest
import yaml

from grocery_tracker import app
from grocery_tracker.data import item_rules, store
from grocery_tracker.receipts import receipt_ai
from grocery_tracker.receipts.receipt_parser import parse_lines


def test_ai_chat_allows_a_cold_model_load(monkeypatch: pytest.MonkeyPatch) -> None:
    """Allow inference after a local model takes a minute to load.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture replacing the HTTP transport without waiting on a live model.
    """
    response = MagicMock()
    response.__enter__.return_value.read.return_value = (
        b'{"choices":[{"message":{"content":"ready"}}]}'
    )
    opener = Mock()
    opener.open.return_value = response
    monkeypatch.setattr(receipt_ai, "build_opener", Mock(return_value=opener))

    assert receipt_ai.chat("http://127.0.0.1/v1/chat/completions", {}) == "ready"
    assert opener.open.call_args.kwargs["timeout"] > 60


def test_ai_enriches_a_balanced_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Expand printed names and fill categories while preserving saved choices.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture setting the provider's optional receipt reasoning control.
    """
    monkeypatch.setenv("GROCERY_AI_RECEIPT_REASONING_EFFORT", "none")
    lines = [
        {"text": text}
        for text in (
            "WALMART",
            "02/25/2026",
            "WT BROCCOLI 3.85",
            "MILK 2.00",
            "TOTAL 5.85",
        )
    ]
    parsed = parse_lines(lines)
    broccoli, milk = parsed["items"]
    milk.update(name="Whole milk", name_source="remembered", category="Dairy")
    receipt = {
        "status": "needs_review",
        "deleted_at": None,
        "suggestions": parsed,
        "ocr": {"lines": lines},
    }
    check = receipt_ai.prepare_check(receipt, "fixture", ["Vegetables", "Dairy"])
    assert check is not None
    assert check["body"]["reasoning_effort"] == "none"
    prompt = json.loads(check["body"]["messages"][1]["content"])
    assert prompt["issues"] == []
    assert prompt["categories"] == ["Vegetables", "Dairy"]
    broccoli_line = broccoli["source_rows"][0]
    milk_line = milk["source_rows"][0]
    candidates = [
        (0, "name", "Broccoli", milk_line),
        (0, "category", "Invented category", broccoli_line),
        (0, "name", "Broccoli", broccoli_line),
        (0, "category", "Vegetables", broccoli_line),
        (1, "name", "Milk", milk_line),
        (1, "category", "Vegetables", milk_line),
    ]
    raw = json.dumps(
        {
            "suggestions": [
                {"row": row, "field": field, "value": value, "line_ids": [line]}
                for row, field, value, line in candidates
            ],
        }
    )
    assert [
        (proposal["field"], proposal["value"])
        for proposal in receipt_ai.read_suggestions(raw, check)
    ] == [("name", "Broccoli"), ("category", "Vegetables")]


def test_ocr_suggestions_prefill_without_confirming(tmp_path: Path) -> None:
    """Offer item and header details while preserving review authority.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    lines = [
        {"text": text}
        for text in [
            "TEST GROCERY",
            "123 SAMPLE STREET",
            "BOISE ID 83702",
            "MILK 2.39",
            "APPLES 4.50",
            "SUBTOTAL 6.89",
            "TAX 0.00",
            "TOTAL 6.89",
            "VISA 6.89",
            "11/14/2026",
        ]
    ]
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/sample.jpg", None)
        store.save_ocr_result(connection, receipt_id, "rapidocr", "3.10", lines)
        receipt = store.get_receipt(connection, receipt_id)
    assert receipt is not None
    assert receipt["status"] == "uploaded"
    assert receipt["merchant"] == ""
    assert receipt["items"] == []
    assert receipt["suggestions"]["merchant"] == "TEST GROCERY"
    assert receipt["suggestions"]["purchased_at"] == "2026-11-14"
    assert receipt["suggestions"]["zip_code"] == "83702"
    assert receipt["suggestions"]["total_cents"] == 689
    assert receipt["suggestions"]["subtotal_cents"] == 689
    assert receipt["suggestions"]["tax_cents"] == 0
    assert [item["name"] for item in receipt["suggestions"]["items"]] == [
        "MILK",
        "APPLES",
    ]


def test_ocr_suggestions_skip_ambiguous_payment_lines() -> None:
    """Keep payment metadata out of proposed purchases."""
    suggestions = parse_lines(
        [
            {"text": text}
            for text in [
                "MARKET",
                "CARD 1234",
                "MILK 2.39",
                "TOTAL 2.39",
                "VISA 2.39",
                "CHANGE 0.00",
            ]
        ]
    )
    assert len(suggestions["items"]) == 1
    assert suggestions["items"][0]["name"] == "MILK"


def test_ocr_surfaces_named_items_with_unreadable_prices() -> None:
    """Preserve named coded products even when price lines are unusable."""
    suggestions = parse_lines(
        [
            {"text": "MARKET"},
            {"text": "COHO SALMON"},
            {"text": "194346122120 F"},
            {"text": ".87 R"},
            {"text": "CHICKEN BREAST 261638000000 F 2.91"},
            {"text": "BUBBAGEL"},
            {"text": "039217118140 F"},
            {"text": "GREAT VALUE"},
            {"text": "643126040110F"},
            {"text": "SUBTOTAL 11.78"},
        ]
    )
    assert [
        (item["raw_name"], item["price_cents"]) for item in suggestions["items"]
    ] == [
        ("COHO SALMON", None),
        ("CHICKEN BREAST", 291),
        ("BUBBAGEL", None),
    ]
    assert suggestions["items"][0]["source_rows"] == [1, 2]
    assert suggestions["items"][1]["source_text"] == [
        "CHICKEN BREAST 261638000000 F 2.91"
    ]


def test_ocr_keeps_multiline_missing_items_in_receipt_order() -> None:
    """Keep unpriced named code pairs between their priced neighbors."""
    suggestions = parse_lines(
        [
            {"text": text}
            for text in [
                "MARKET",
                "HAM 3.97 R",
                "COHO SALMON",
                "194346122120 F",
                ".87 R",
                "CHICKEN BREAST 2.91 R",
                "BUBBAGEL",
                "039217118140 F",
                "MILK 1.92 R",
                "SUBTOTAL 8.80",
            ]
        ]
    )
    assert [item["raw_name"] for item in suggestions["items"]] == [
        "HAM",
        "COHO SALMON",
        "CHICKEN BREAST",
        "BUBBAGEL",
        "MILK",
    ]


def test_ocr_suggestions_join_walmart_item_rows() -> None:
    """Pair separated item names and prices using OCR positions."""

    def line(text: str, x: int, y: int, confidence: float = 0.98) -> dict[str, object]:
        """Build one positioned OCR line.

        Parameters
        ----------
        text : str
            Recognized text.
        x : int
            Horizontal position.
        y : int
            Vertical position.
        confidence : float
            OCR score for the text box.

        Returns
        -------
        dict[str, object]
            Text and a four-point box.
        """
        return {
            "text": text,
            "confidence": confidence,
            "box": [[x, y], [x + 20, y], [x + 20, y + 8], [x, y + 8]],
        }

    suggestions = parse_lines(
        [
            line("Give us feedback @ survey.walmart.com", 10, 0),
            line("Walmart", 10, 40),
            line("1206 N CANYON CREEK PKWY", 10, 80),
            line("SPANISH FORK UT 84660", 10, 120),
            line("GV ELBOW 16", 10, 200),
            line("078742209970 F", 130, 200),
            line("1.36", 300, 200),
            line("GV CK SHP16Z", 10, 255),
            line("3.58", 300, 255, 0.72),
            line("ZUCCHINI", 10, 310),
            line("000000040670 F", 130, 310),
            line("0.78 1b. @ 1.00 1b. / 1.52", 10, 365),
            line("1.19", 300, 365),
            line("SUBTOTAL", 10, 420),
            line("6.13", 300, 420),
            line("TOTAL", 10, 475),
            line("6.29", 300, 475),
        ]
    )
    assert suggestions["merchant"] == "Walmart"
    assert suggestions["street"] == "1206 N CANYON CREEK PKWY"
    assert suggestions["city"] == "SPANISH FORK"
    assert suggestions["total_cents"] == 629
    assert [item["name"] for item in suggestions["items"]] == [
        "GV ELBOW 16",
        "GV CK SHP16Z",
        "ZUCCHINI",
    ]
    assert suggestions["items"][-1]["quantity"] == "0.78"
    assert suggestions["items"][-1]["unit"] == "lb"
    assert suggestions["items"][0]["ocr_confidence"] == 0.98
    assert suggestions["items"][1]["ocr_confidence"] == 0.72
    assert suggestions["items"][0]["item_code"] == "078742209970"
    assert suggestions["items"][1]["item_code"] == ""
    assert suggestions["items"][2]["item_code"] == "000000040670"


def test_ocr_suggestions_handle_offset_summary_and_directional_address() -> None:
    """Read a receipt whose summary amounts appear above their labels."""

    def line(text: str, x: int, y: int) -> dict[str, object]:
        """Build a positioned OCR result.

        Parameters
        ----------
        text : str
            Recognized text.
        x : int
            Left edge.
        y : int
            Top edge.

        Returns
        -------
        dict[str, object]
            Text and four-point box.
        """
        return {
            "text": text,
            "box": [[x, y], [x + 20, y], [x + 20, y + 12], [x, y + 12]],
        }

    suggestions = parse_lines(
        [
            line("Waimart", 1779, 0),
            line("Neighborhood Market", 1747, 93),
            line("898 S 2550 E", 1906, 238),
            line("SPANISH F0RK UT 84660", 1723, 313),
            line("BANANAS", 1488, 3449),
            line("1.41 R", 2600, 3511),
            line("108.79", 2618, 3598),
            line("SUBTOTAL", 2182, 3638),
            line("1.20", 2682, 3654),
            line("7.4500 %", 2178, 3704),
            line("2.72", 2672, 3715),
            line("TAX1", 1920, 3735),
            line("3.0000 %", 2169, 3768),
            line("112.71", 2598, 3780),
            line("TAX2", 1920, 3805),
            line("TOTAL", 2284, 3827),
            line("112.71", 2590, 3834),
        ]
    )
    assert suggestions["street"] == "898 S 2550 E"
    assert suggestions["city"] == "SPANISH FORK"
    assert suggestions["state"] == "UT"
    assert suggestions["zip_code"] == "84660"
    assert suggestions["subtotal_cents"] == 10879
    assert suggestions["tax_cents"] == 392
    assert suggestions["total_cents"] == 11271


def test_confirmed_categories_follow_store_codes_and_printed_names(
    tmp_path: Path,
) -> None:
    """Reuse confirmed categories on repeat items, without cross-store matches.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/first.jpg", None)
        store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Walmart",
                "items": [
                    {
                        "raw_name": "GV ELBOW 16",
                        "item_code": "078742209970",
                        "name": "Elbow pasta",
                        "category": "Pasta",
                        "price_cents": 136,
                    },
                    {
                        "raw_name": "APPLES",
                        "name": "Apples",
                        "category": "Fruit",
                        "price_cents": 200,
                    },
                ],
            },
        )
        assert "Pasta" in item_rules.list_categories(connection)
        assert (
            item_rules.category_for_item(
                connection, "walmart", "078742209970", "DIFFERENT LABEL"
            )
            == "Pasta"
        )
        assert (
            item_rules.category_for_item(connection, "Walmart", "", "apples") == "Fruit"
        )
        assert (
            item_rules.category_for_item(
                connection, "Other store", "078742209970", "GV ELBOW 16"
            )
            is None
        )

        repeat_id = store.create_receipt(connection, "images/repeat.jpg", None)
        store.save_ocr_result(
            connection,
            repeat_id,
            "rapidocr",
            "1",
            [
                {"text": "Walmart"},
                {"text": "GV ELBOW 16 078742209970 F 1.36"},
                {"text": "APPLES 2.00"},
                {"text": "TOTAL 3.36"},
            ],
        )
        receipt = store.get_receipt(connection, repeat_id)
        assert receipt is not None
        assert [item["category"] for item in receipt["suggestions"]["items"]] == [
            "Pasta",
            "Fruit",
        ]
        store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Walmart",
                "items": [
                    {
                        "raw_name": "GV ELBOW 16",
                        "item_code": "078742209970",
                        "name": "Elbow pasta",
                        "category": "Grains",
                        "price_cents": 136,
                    }
                ],
            },
        )
        assert (
            item_rules.category_for_item(
                connection, "Walmart", "078742209970", "GV ELBOW 16"
            )
            == "Grains"
        )


def test_existing_categories_are_migrated_once(tmp_path: Path) -> None:
    """Preserve categories from confirmed receipts when upgrading storage.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/old.jpg", None)
        store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Market",
                "items": [
                    {
                        "raw_name": "CHEESE",
                        "name": "Cheese",
                        "category": "Dairy",
                        "price_cents": 300,
                    }
                ],
            },
        )
        connection.execute("DROP TABLE item_categories")
        connection.execute("ALTER TABLE items DROP COLUMN item_code")
        connection.execute("PRAGMA user_version = 0")
    with store.connect(tmp_path) as connection:
        assert (
            item_rules.category_for_item(connection, "Market", "", "CHEESE") == "Dairy"
        )
        receipt = store.get_receipt(connection, receipt_id)
        assert receipt is not None
        assert receipt["items"][0]["item_code"] == ""
        store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Market",
                "items": [
                    {
                        "raw_name": "CHEESE 2",
                        "item_code": "123456789012",
                        "name": "Cheese",
                        "category": "Dairy",
                        "price_cents": 350,
                    }
                ],
            },
        )
        migrated = store.get_receipt(connection, receipt_id)
        assert migrated is not None
        assert migrated["items"][0]["item_code"] == "123456789012"
        assert migrated["items"][0]["category"] == "Dairy"


def test_receipt_preserves_original_and_review(tmp_path: Path) -> None:
    """Confirm that review changes records without changing source images.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    image = b"\xff\xd8\xffsample-image"
    original = store.save_image(tmp_path, base64.b64encode(image).decode())
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, original, None)
        assert store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Smith's",
                "purchased_at": "2025-04-12",
                "city": "Provo",
                "state": "UT",
                "zip_code": "84601",
                "total_cents": 3017,
                "tax_cents": 12,
                "items": [
                    {
                        "raw_name": "DOLE BANANAS",
                        "name": "Bananas",
                        "category": "Fruit",
                        "quantity": "2.67",
                        "unit": "lb",
                        "price_cents": 147,
                    }
                ],
            },
        )
        receipt = store.get_receipt(connection, receipt_id)
    assert receipt is not None
    assert receipt["status"] == "confirmed"
    assert receipt["items"][0]["quantity"] == "2.67"
    assert receipt["tax_cents"] == 12
    assert (tmp_path / original).read_bytes() == image


def test_existing_receipt_database_adds_tax_without_losing_data(tmp_path: Path) -> None:
    """Upgrade existing receipt storage while retaining the saved rows.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/old.jpg", None)
    with sqlite3.connect(tmp_path / "grocery.sqlite") as connection:
        connection.execute("ALTER TABLE receipts DROP COLUMN tax_cents")
        connection.execute("PRAGMA user_version = 0")
    with store.connect(tmp_path) as connection:
        receipt = store.get_receipt(connection, receipt_id)
        assert receipt is not None
        assert receipt["tax_cents"] is None
        assert receipt["receipt_image"] == "images/old.jpg"


def test_rule_suggestions_include_ocr_and_saved_labels(tmp_path: Path) -> None:
    """Offer prior stores and purchase names for substring rule matching.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/sample.jpg", None)
        store.save_ocr_result(
            connection,
            receipt_id,
            "rapidocr",
            "3.10",
            [{"text": "Walmart"}, {"text": "GV MILK 2.39"}, {"text": "TOTAL 2.39"}],
        )
        item_rules.create_rule(
            connection,
            {
                "merchant": "Walmart",
                "match_text": "GV MILK",
                "name": "Milk",
                "category": "Dairy",
            },
        )
        suggestions = item_rules.list_rule_suggestions(connection)
    assert "Walmart" in suggestions["merchant"]
    assert "GV MILK" in suggestions["match_text"]
    assert "Milk" in suggestions["name"]


def test_invalid_review_does_not_erase_items(tmp_path: Path) -> None:
    """Reject invalid replacement data before touching confirmed items.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/sample.jpg", None)
        store.save_review(
            connection,
            receipt_id,
            {
                "items": [{"name": "Milk", "price_cents": 200}],
            },
        )
        with pytest.raises(ValueError, match="price"):
            store.save_review(
                connection,
                receipt_id,
                {
                    "items": [{"name": "Milk", "price_cents": -1}],
                },
            )
        receipt = store.get_receipt(connection, receipt_id)
    assert receipt is not None
    assert receipt["items"][0]["name"] == "Milk"


def test_ocr_rerun_preserves_confirmed_purchase(tmp_path: Path) -> None:
    """Keep machine-read evidence separate from a corrected purchase.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/sample.jpg", None)
        store.save_ocr_result(
            connection,
            receipt_id,
            "rapidocr",
            "3.10.0",
            [{"text": "BANANAS 1.47", "confidence": 0.93, "box": []}],
        )
        store.save_review(
            connection,
            receipt_id,
            {"items": [{"name": "Bananas", "price_cents": 147}]},
        )
        store.save_ocr_result(connection, receipt_id, "rapidocr", "3.10.0", [])
        receipt = store.get_receipt(connection, receipt_id)
        run_count = connection.execute(
            "SELECT COUNT(*) FROM ocr_results WHERE receipt_id = ?", (receipt_id,)
        ).fetchone()[0]
    assert receipt is not None
    assert receipt["status"] == "confirmed"
    assert receipt["items"][0]["name"] == "Bananas"
    assert receipt["ocr"]["lines"] == []
    assert run_count == 2


def test_reconciliation_finds_only_saved_uploads(tmp_path: Path) -> None:
    """Retry an upload after processing was unavailable.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        pending_id = store.create_receipt(connection, "images/pending.jpg", None)
        confirmed_id = store.create_receipt(connection, "images/confirmed.jpg", None)
        store.save_review(connection, confirmed_id, {"items": []})
        pending = store.list_uploaded_receipt_ids(connection)
    assert pending == [pending_id]


def test_store_rule_beats_shared_rule(tmp_path: Path) -> None:
    """Prefer a merchant-specific match over a shared text rule.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        item_rules.create_rule(
            connection,
            {
                "merchant": "",
                "match_text": "APPLES",
                "name": "Apples",
                "category": "Fruit",
            },
        )
        item_rules.create_rule(
            connection,
            {
                "merchant": "Smith's",
                "match_text": "APPLES HONEYCRISP",
                "name": "Honeycrisp apples",
                "category": "Fruit",
            },
        )
        match = item_rules.match_rule(connection, "Smith's", "APPLES HONEYCRISP")
    assert match is not None
    assert match["name"] == "Honeycrisp apples"


def test_insights_include_only_confirmed_purchases(tmp_path: Path) -> None:
    """Keep unfinished receipts out of spending and price analysis.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        store.create_receipt(connection, "images/pending.jpg", None)
        confirmed_id = store.create_receipt(connection, "images/confirmed.jpg", None)
        store.save_review(
            connection,
            confirmed_id,
            {
                "merchant": "Smith's",
                "purchased_at": "2025-04-12",
                "city": "Provo",
                "total_cents": 147,
                "items": [
                    {
                        "name": "Bananas",
                        "category": "Fruit",
                        "quantity": "2.67",
                        "unit": "lb",
                        "price_cents": 147,
                    }
                ],
            },
        )
        purchases = store.list_insight_purchases(connection)
    assert len(purchases) == 1
    assert purchases[0]["id"] == confirmed_id
    assert purchases[0]["items"][0]["unit"] == "lb"


def test_grocery_compose_limits_published_services() -> None:
    """Publish loopback by default and replace that port for OIDC."""
    root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load((root / "compose.yml").read_text())
    auth = yaml.load((root / "compose.auth.yml").read_text(), Loader=yaml.BaseLoader)
    services = config["services"]
    grocery = services["grocery"]
    assert grocery["ports"] == ["127.0.0.1:${GROCERY_LOCAL_PORT:-8765}:8765"]
    assert grocery["environment"]["GROCERY_LOCAL_MODE"] == "1"
    assert "GROCERY_AUTH_PROXY" not in grocery["environment"]
    assert "oauth2-proxy" not in services
    secured_grocery = auth["services"]["grocery"]
    assert secured_grocery["ports"] == []
    assert secured_grocery["networks"] == ["backend"]
    assert secured_grocery["environment"]["GROCERY_LOCAL_MODE"] == "0"
    assert secured_grocery["environment"]["GROCERY_AUTH_PROXY"] == "oauth2-proxy"
    assert config["networks"]["backend"]["internal"] is True
    proxy = auth["services"]["oauth2-proxy"]
    assert proxy["build"] == {"context": ".", "dockerfile": "Dockerfile.proxy"}
    probe = proxy["healthcheck"]["test"]
    assert probe[:3] == ["CMD", "/usr/local/bin/busybox", "wget"]
    proxy_dockerfile = Path(__file__).resolve().parents[1] / "Dockerfile.proxy"
    assert f"COPY --from=probe /bin/busybox {probe[1]}" in proxy_dockerfile.read_text()
    for service in (grocery, services["ocr-worker"], proxy):
        build = service["build"]
        assert build["context"] == "."
        assert (Path(__file__).resolve().parents[1] / build["dockerfile"]).is_file()
    assert proxy["ports"] == [
        "${GROCERY_BIND_IP:?Set the proxy listener address}:${GROCERY_PORT:-8877}:4180"
    ]
    assert proxy["environment"]["OAUTH2_PROXY_PROVIDER"] == "oidc"
    assert proxy["environment"]["OAUTH2_PROXY_REDIRECT_URL"] == (
        "${GROCERY_OIDC_REDIRECT_URL:?Set the HTTPS OIDC callback URL}"
    )
    assert proxy["environment"]["OAUTH2_PROXY_EMAIL_DOMAINS"] == (
        "${GROCERY_OIDC_EMAIL_DOMAINS:-*}"
    )
    assert proxy["environment"]["OAUTH2_PROXY_CODE_CHALLENGE_METHOD"] == "S256"
    assert proxy["environment"]["OAUTH2_PROXY_COOKIE_SECURE"] == "true"
    assert proxy["environment"]["OAUTH2_PROXY_UPSTREAMS"] == ("http://grocery:8765/")
    timeout = proxy["environment"]["OAUTH2_PROXY_UPSTREAM_TIMEOUT"]
    assert timeout.endswith("s")
    assert int(timeout[:-1]) > receipt_ai.PROVIDER_TIMEOUT_SECONDS
    for name in ("ocr-worker", "temporal", "temporal-db"):
        assert "ports" not in services[name]
        assert services[name]["networks"] == ["backend"]
    assert services["grocery"]["environment"]["GROCERY_TEMPORAL_ADDRESS"] == (
        "temporal:7233"
    )
    assert services["ocr-worker"]["volumes"] == ["grocery_data:/data"]
    assert services["temporal-db"]["volumes"] == [
        "temporal_data:/var/lib/postgresql/data"
    ]


def test_tracker_migration_preserves_legacy_history(tmp_path: Path) -> None:
    """Import legacy grocery records once and keep their existing identifiers."""
    with store.connect(tmp_path) as connection:
        receipt = store.create_receipt(connection, "images/receipt.jpg", None)
        store.save_review(
            connection,
            receipt,
            {
                "merchant": "Market",
                "total_cents": 350,
                "items": [
                    {
                        "raw_name": "APP",
                        "name": "Apple",
                        "remember_name": True,
                        "category": "Fruit",
                        "price_cents": 350,
                    }
                ],
            },
        )
        rule = item_rules.create_rule(
            connection,
            {
                "match_text": "APPLE",
                "name": "Apple",
                "category": "Fruit",
            },
        )
        pending = store.create_receipt(connection, "images/pending.jpg", None)
        store.save_review_draft(
            connection, pending, {"merchant": "Draft Market", "items": []}
        )
        store.save_ocr_result(connection, pending, "ocr", "1", [{"text": "MILK 2.00"}])
        store.set_receipt_trashed(connection, pending, True)
        for table in ("receipts", "rules"):
            connection.execute("DROP INDEX IF EXISTS receipts_tracker")
            connection.execute(f"ALTER TABLE {table} DROP COLUMN tracker_id")
        for table, value in (("item_names", "name"), ("item_categories", "category")):
            connection.execute(f"ALTER TABLE {table} RENAME TO current_{table}")
            connection.execute(
                f"CREATE TABLE {table} (merchant TEXT, item_key TEXT, {value} TEXT, "
                "PRIMARY KEY (merchant, item_key))"
            )
            connection.execute(
                f"INSERT INTO {table} SELECT merchant, item_key, {value} "
                f"FROM current_{table}"
            )
            connection.execute(f"DROP TABLE current_{table}")
        connection.execute("DROP TABLE tracker_invites")
        connection.execute("DROP TABLE tracker_members")
        connection.execute("DROP TABLE trackers")
        connection.execute("DROP TRIGGER receipt_revision_after_item_edit")
        connection.execute("ALTER TABLE receipts DROP COLUMN revision")
        connection.execute("PRAGMA user_version = 0")

    for configured_admin in ("owner-subject", "different-admin"):
        with store.connect(tmp_path, initial_owner=configured_admin) as connection:
            assert [
                tuple(row)
                for row in connection.execute(
                    "SELECT tracker_id, user_id, role FROM tracker_members"
                )
            ] == [("legacy", "owner-subject", "owner")]
            assert [
                purchase["total_cents"]
                for purchase in store.list_insight_purchases(connection)
            ] == [350]
            assert item_rules.list_rules(connection)[0]["id"] == rule
            assert item_rules.name_for_item(connection, "Market", "", "APP") == "Apple"
            assert (
                item_rules.category_for_item(connection, "Market", "", "APP") == "Fruit"
            )
            confirmed = store.get_receipt(connection, receipt)
            assert confirmed and confirmed["receipt_image"] == "images/receipt.jpg"
            assert confirmed["revision"] == 0
            trashed = store.get_receipt(connection, pending)
            assert trashed and trashed["deleted_at"]
            assert trashed["ocr"]["lines"] == [{"text": "MILK 2.00"}]
            assert (
                connection.execute("SELECT receipt_id FROM review_drafts").fetchone()[0]
                == pending
            )


def test_tracker_invites_and_route_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Isolate signed-in accounts before and after sharing the same tracker."""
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

    def request(
        subject: str,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        email: str | None = None,
    ) -> tuple[int, bytes]:
        """Send a request from the simulated trusted reverse proxy.

        Parameters
        ----------
        subject : str
            Stable account identifier supplied by the configured issuer.
        method : str
            HTTP method for the request.
        path : str
            Request path and optional query string.
        payload : dict[str, Any] or None
            Optional JSON request body.
        email : str or None
            Email claim to simulate, or a fixture derived from the subject.

        Returns
        -------
        tuple[int, bytes]
            HTTP response status and raw response body.
        """
        claims = json.dumps(
            {"sub": subject, "email": email or f"{subject}@example.test"}
        )
        encoded = base64.urlsafe_b64encode(claims.encode()).decode().rstrip("=")
        body = json.dumps(payload).encode() if payload is not None else b""
        auth = f"Authorization: Bearer mock.{encoded}.signature\r\n" if subject else ""
        incoming = (
            f"{method} {path} HTTP/1.0\r\n{auth}"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
        ).encode() + body
        output = BytesIO()
        socket = Mock()
        socket.makefile.return_value = BytesIO(incoming)
        socket.sendall.side_effect = output.write
        app.GroceryHandler(socket, ("127.0.0.1", 1234), Mock(spec=HTTPServer))
        headers, response = output.getvalue().split(b"\r\n\r\n", 1)
        return int(headers.split(b" ", 2)[1]), response

    receipt_path = f"/api/receipts/{receipt}?tracker=legacy"
    draft_path = f"/api/receipts/{receipt}/draft?tracker=legacy"
    photo_path = "/images/receipt.jpg?tracker=legacy"
    line_search = "/api/receipt-line-search?q=apple&tracker=legacy"
    history_links = "/api/insights/history-links?tracker=legacy"
    assert request("guest", "GET", line_search)[0] == 404
    assert request("guest", "POST", history_links, {})[0] == 404
    assert request("admin", "GET", line_search) == (200, b"[]")
    assert request("admin", "GET", history_links) == (200, b"{}")
    assert request("", "GET", receipt_path)[0] == 401
    assert request("guest", "GET", receipt_path)[0] == 404
    assert request("guest", "GET", photo_path)[0] == 404
    assert request("guest", "GET", "/api/trackers")[1].find(b"legacy") == -1
    status, data = request("admin", "GET", "/api/trackers/legacy/access")
    assert status == 200
    assert json.loads(data)["members"][0]["label"] == "admin@example.test"
    status, data = request("guest", "POST", "/api/trackers", {"name": "Private"})
    assert status == 201
    private = json.loads(data)["id"]
    assert request("guest", "GET", f"/api/rules?tracker={private}") == (200, b"[]")
    assert request("admin", "GET", f"/api/receipts?tracker={private}")[0] == 200
    assert (
        request("guest", "GET", f"/api/categories?tracker={private}")[1].find(
            b"Secret group"
        )
        == -1
    )
    status, data = request(
        "admin",
        "POST",
        "/api/trackers/legacy/invite",
        {
            "email": "guest@example.test",
        },
    )
    assert status == 200
    token = json.loads(data)["token"]
    assert (
        request("guest", "GET", f"/api/receipts/{receipt}?tracker={private}")[0] == 404
    )
    assert request("guest", "GET", f"/images/receipt.jpg?tracker={private}")[0] == 404
    accept = "/api/trackers/accept"
    assert request("wrong", "POST", accept, {"token": token})[0] == 404
    assert request("guest", "POST", accept, {"token": token})[0] == 200
    assert request("guest", "POST", accept, {"token": token})[0] == 404
    assert request("guest", "GET", receipt_path)[0] == 200
    # Linked sign-in methods retain the broker's subject, even if its email changes.
    assert request("guest", "GET", receipt_path, email="linked@example.test")[0] == 200
    assert (
        request("unlinked", "GET", receipt_path, email="guest@example.test")[0] == 404
    )
    status, response = request(
        "admin", "GET", "/api/trackers", email="linked-admin@example.test"
    )
    assert status == 200
    assert {tracker["role"] for tracker in json.loads(response)["trackers"]} == {
        "admin"
    }
    assert (
        request("unlinked", "GET", receipt_path, email="admin@example.test")[0] == 404
    )
    assert request("guest", "GET", photo_path) == (200, b"receipt photo")
    ai_draft = {
        "merchant": "Shared",
        "items": [{"category": "Vegetables", "category_predicted": True}],
    }
    assert request("guest", "PUT", draft_path, ai_draft)[0] == 200
    assert json.loads(request("guest", "GET", receipt_path)[1])["draft"]["payload"] == (
        ai_draft
    )
    monkeypatch.setenv(
        "GROCERY_AI_API_URL", "https://example.invalid/v1/chat/completions"
    )
    monkeypatch.setenv("GROCERY_AI_MODEL", "fixture-model")
    mock_chat = Mock(
        return_value=' ```json\n{"suggestions": ['
        '{"row": null, "field": "purchased_at", "value": "2026-12-02", "line_ids": [1]},'
        '{"row": null, "field": "total_cents", "value": 99999, "line_ids": [2]}'
        "]}\n``` "
    )
    monkeypatch.setattr(receipt_ai, "chat", mock_chat)
    with store.connect(tmp_path) as connection:
        store.save_ocr_result(
            connection,
            receipt,
            "fixture",
            "1",
            [
                {"text": line}
                for line in (
                    "MARKET",
                    "DATE 12/O2/2026",
                    "TOTAL 3.85",
                    "VISA 4111 1111 1111 1111",
                )
            ],
        )
        connection.execute(
            "UPDATE receipts SET status = 'needs_review' WHERE id = ?", (receipt,)
        )
    ai_settings = "/api/trackers/legacy/ai-settings"
    ai_review = f"/api/receipts/{receipt}/ai-review?tracker=legacy"
    assert json.loads(request("admin", "GET", ai_settings)[1])["enabled"] is False
    assert json.loads(request("guest", "POST", ai_review, {})[1])["status"] == "skipped"
    assert (
        request("guest", "POST", ai_settings, {"enabled": True, "preview": True})[0]
        == 404
    )
    assert (
        request("admin", "POST", ai_settings, {"enabled": True, "preview": True})[0]
        == 200
    )
    assert (
        request(
            "guest",
            "POST",
            ai_review.replace("tracker=legacy", f"tracker={private}"),
            {},
        )[0]
        == 404
    )
    preview = json.loads(request("guest", "POST", ai_review, {})[1])
    assert preview["status"] == "preview"
    assert "4111" not in json.dumps(preview["body"])
    assert (
        json.loads(request("guest", "POST", ai_review, {"approval": "stale"})[1])[
            "status"
        ]
        == "preview"
    )
    mock_chat.assert_not_called()
    checked = json.loads(
        request("guest", "POST", ai_review, {"approval": preview["approval"]})[1]
    )
    assert checked["status"] == "checked"
    assert [suggestion["value"] for suggestion in checked["suggestions"]] == [
        "2026-12-02"
    ]
    mock_chat.assert_called_once_with(preview["destination"], preview["body"])
    assert (
        request("admin", "POST", ai_settings, {"enabled": True, "preview": False})[0]
        == 200
    )
    mock_chat.side_effect = TimeoutError
    failure = json.loads(request("guest", "POST", ai_review, {})[1])
    assert failure["status"] == "unavailable"
    assert "timed out" in failure["message"]
    ai_test = "/api/trackers/legacy/test-ai"
    for failure, message in (
        (URLError(TimeoutError()), "timed out"),
        (URLError(ConnectionRefusedError()), "could not connect"),
        (
            HTTPError("https://example.invalid", 404, "Missing", Message(), None),
            "HTTP 404",
        ),
        (ValueError("invalid response"), "usable answer"),
    ):
        mock_chat.side_effect = failure
        status, body = request("admin", "POST", ai_test, {})
        assert status == 503
        assert message in json.loads(body)["error"]
    mock_chat.side_effect = None
    mock_chat.return_value = "ready"
    monkeypatch.setenv("GROCERY_AI_MODEL", "gemma4:12b-it-q4_K_M")
    monkeypatch.delenv("GROCERY_AI_RECEIPT_REASONING_EFFORT", raising=False)
    assert request("admin", "POST", ai_test, {}) == (200, b'{"status":"ready"}')
    probe = mock_chat.call_args.args[1]
    assert probe["reasoning_effort"] == "none"
    assert probe["max_tokens"] > 32
    with store.connect(tmp_path) as connection:
        pending = store.get_receipt(connection, receipt)
        assert (
            pending
            and pending["status"] == "needs_review"
            and pending["purchased_at"] == ""
        )
    purchase = {
        "revision": pending["revision"],
        "merchant": "Market",
        "total_cents": 385,
        "items": [
            {"name": "APPLES", "item_code": "4131", "price_cents": 185},
            {"name": "APPLES", "price_cents": 200},
        ],
    }
    malformed = f"/api/receipts/{receipt}/unexpected?tracker=legacy"
    assert request("admin", "PUT", malformed, purchase)[0] == 404
    wrong_tracker = f"/api/receipts/{receipt}?tracker={private}"
    assert request("guest", "PUT", wrong_tracker, purchase)[0] == 404
    assert request("admin", "PUT", receipt_path, purchase)[0] == 200
    assert request("guest", "PUT", receipt_path, {**purchase, "items": []})[0] == 409
    insights_path = "/api/insights?tracker=legacy"
    edit_path = "/api/insights/items?tracker=legacy"
    saved = json.loads(request("guest", "GET", insights_path)[1])[0]
    assert len(saved["items"]) == 2
    ids = [item["id"] for item in saved["items"]]
    category_edit = {"item_ids": ids[:1], "field": "category", "value": "Fruit"}
    rename = {"item_ids": ids, "field": "name", "value": "Honeycrisp apples"}
    assert request("", "PUT", edit_path, rename)[0] == 401
    assert (
        request("guest", "PUT", f"/api/insights/items?tracker={private}", rename)[0]
        == 400
    )
    assert (
        request("guest", "PUT", edit_path, {**rename, "item_ids": [ids[0], "unknown"]})[
            0
        ]
        == 400
    )
    assert json.loads(request("guest", "GET", insights_path)[1])[0] == saved
    editor = json.loads(request("admin", "GET", receipt_path)[1])
    assert request("guest", "PUT", edit_path, category_edit)[0] == 200
    stale = {**purchase, "revision": editor["revision"]}
    assert request("admin", "PUT", receipt_path, stale)[0] == 409
    assert request("guest", "PUT", edit_path, rename)[0] == 200
    updated = json.loads(request("guest", "GET", insights_path)[1])[0]
    assert updated["total_cents"] == 385
    assert [
        (
            item["id"],
            item["raw_name"],
            item["name"],
            item["price_cents"],
            item["category"],
        )
        for item in updated["items"]
    ] == [
        (ids[0], "APPLES", "Honeycrisp apples", 185, "Fruit"),
        (ids[1], "APPLES", "Honeycrisp apples", 200, "Uncategorized"),
    ]
    with store.connect(tmp_path) as connection:
        assert (
            item_rules.category_for_item(connection, "Market", "4131", "APPLES")
            == "Fruit"
        )
        assert item_rules.name_for_item(connection, "Market", "9999", "APPLES") == (
            "Honeycrisp apples"
        )
        assert item_rules.name_for_item(
            connection, "Market", "4131", "CHANGED LABEL"
        ) == ("Honeycrisp apples")
        assert (
            item_rules.name_for_item(connection, "Market", "4131", "APPLES", private)
            is None
        )
    learned = json.loads(
        request("guest", "GET", "/api/learned-rules?tracker=legacy")[1]
    )
    assert {item["item_key"] for item in learned["name"]} == {
        "code:4131",
        "text:apples",
    }
    assert learned["category"][0]["value"] == "Fruit"
    archive_path = "/api/trackers/legacy/archive-category"
    assert request("guest", "POST", archive_path, {"name": "Fruit"})[0] == 404
    assert request("admin", "POST", archive_path, {"name": "Fruit"})[0] == 200
    assert "Fruit" not in json.loads(
        request("guest", "GET", "/api/categories?tracker=legacy")[1]
    )
    assert "Fruit" in json.loads(
        request("guest", "GET", f"/api/categories?tracker={private}")[1]
    )
    assert json.loads(request("guest", "GET", insights_path)[1])[0] == updated
    assert (
        request(
            "admin", "POST", "/api/trackers/legacy/restore-category", {"name": "Fruit"}
        )[0]
        == 200
    )
    assert "Fruit" in json.loads(
        request("guest", "GET", "/api/categories?tracker=legacy")[1]
    )
    counts_path = "/api/trackers/legacy/category-counts"
    assert request("guest", "GET", counts_path)[0] == 404
    assert json.loads(request("admin", "GET", counts_path)[1])["Fruit"] == 1
    assert (
        request("admin", "POST", archive_path, {"name": "Fruit", "expected_count": 2})[
            0
        ]
        == 400
    )
    assert json.loads(request("guest", "GET", insights_path)[1])[0] == updated
    assert (
        request("admin", "POST", archive_path, {"name": "Fruit", "expected_count": 1})[
            0
        ]
        == 200
    )
    moved = json.loads(request("guest", "GET", insights_path)[1])[0]
    assert [item["category"] for item in moved["items"]] == ["Uncategorized"] * 2
    assert moved["total_cents"] == updated["total_cents"]
    rule_path = "/api/rules?tracker=legacy"
    explicit = {
        "merchant": "Market",
        "match_text": "MILK",
        "name": "Milk",
        "category": "Dairy",
    }
    status, response = request("guest", "POST", rule_path, explicit)
    assert status == 201
    identity = {"kind": "explicit", "id": json.loads(response)["id"]}
    assert (
        request(
            "guest",
            "PUT",
            f"/api/rules?tracker={private}",
            {**identity, "action": "delete"},
        )[0]
        == 404
    )
    assert (
        request(
            "guest",
            "PUT",
            rule_path,
            {**identity, **explicit, "action": "update", "name": "Whole milk"},
        )[0]
        == 200
    )
    assert any(
        rule["name"] == "Whole milk"
        for rule in json.loads(request("guest", "GET", rule_path)[1])
    )
    assert (
        request("guest", "PUT", rule_path, {**identity, "action": "delete"})[0] == 200
    )
    learned_rule = {"kind": "name", "merchant": "market", "item_key": "code:4131"}
    assert (
        request(
            "guest",
            "PUT",
            rule_path,
            {**learned_rule, "action": "update", "value": "Apple"},
        )[0]
        == 200
    )
    with store.connect(tmp_path) as connection:
        assert item_rules.name_for_item(connection, "Market", "4131", "") == "Apple"
    assert (
        request("guest", "PUT", rule_path, {**learned_rule, "action": "delete"})[0]
        == 200
    )
    with store.connect(tmp_path) as connection:
        assert item_rules.name_for_item(connection, "Market", "4131", "") is None
        assert (
            item_rules.name_for_item(connection, "Market", "", "APPLES")
            == "Honeycrisp apples"
        )
    # A recommendation must remain tied to a real pair in the selected tracker.
    with store.connect(tmp_path) as connection:
        for tracker_id, name in (
            ("legacy", "Honeycrisp apple"),
            (private, "Private produce"),
        ):
            alias = store.create_receipt(
                connection, "images/alias.jpg", None, tracker_id
            )
            assert store.save_review(
                connection,
                alias,
                {
                    "merchant": "Fixture Merchant",
                    "items": [{"name": name, "price_cents": 200}],
                },
            )
    ai_merge = "/api/insights/merge-suggestions?tracker=legacy"
    assert (
        request("admin", "POST", ai_settings, {"enabled": True, "preview": True})[0]
        == 200
    )
    assert request("outsider", "POST", ai_merge, {})[0] == 404
    mock_chat.reset_mock(side_effect=True)
    mock_chat.return_value = json.dumps(
        {
            "suggestions": [
                {"id": 0, "reason": "Singular and plural forms"},
                {"id": 1, "reason": "Unknown pair"},
                {"id": 0, "reason": "Repeat"},
            ]
        }
    )
    merge_preview = json.loads(request("guest", "POST", ai_merge, {})[1])
    assert merge_preview["status"] == "preview"
    preview_data = json.loads(merge_preview["body"]["messages"][1]["content"])
    assert preview_data == [
        {
            "id": 0,
            "items": ["Honeycrisp apple", "Honeycrisp apples"],
            "unit": "each",
            "signal": "similar names",
        }
    ]
    mock_chat.assert_not_called()
    reviewed = json.loads(
        request("guest", "POST", ai_merge, {"approval": merge_preview["approval"]})[1]
    )
    assert [suggestion["items"] for suggestion in reviewed["suggestions"]] == [
        ["Honeycrisp apple", "Honeycrisp apples"],
    ]
    assert json.loads(
        request("guest", "POST", ai_merge, {"known": reviewed["revision"]})[1]
    ) == {"status": "unchanged"}
    assert json.loads(request("admin", "POST", ai_merge, {})[1]) == reviewed
    mock_chat.assert_called_once()
    saved_names = {
        item["name"]
        for entry in json.loads(request("guest", "GET", insights_path)[1])
        for item in entry["items"]
    }
    assert saved_names == {"Honeycrisp apple", "Honeycrisp apples"}
    with store.connect(tmp_path) as connection:
        connection.execute(
            "UPDATE items SET price_cents = 225 WHERE name = 'Honeycrisp apple'"
        )
    assert json.loads(request("guest", "POST", ai_merge, {})[1]) == reviewed
    mock_chat.assert_called_once()
    with store.connect(tmp_path) as connection:
        connection.execute(
            "UPDATE items SET name = 'Honeycrisp apples bag' "
            "WHERE name = 'Honeycrisp apple'"
        )
    changed = json.loads(request("guest", "POST", ai_merge, {})[1])
    assert changed["status"] == "preview"
    assert changed["approval"] != reviewed["revision"]
    mock_chat.assert_called_once()
    mock_chat.return_value = '{"suggestions": []}'
    new_result = json.loads(
        request("guest", "POST", ai_merge, {"approval": changed["approval"]})[1]
    )
    assert new_result["status"] == "checked"
    assert new_result["suggestions"] == []
    assert json.loads(request("admin", "POST", ai_merge, {})[1]) == new_result
    assert mock_chat.call_count == 2
    upload_path = "/api/receipts?tracker=legacy"
    image = base64.b64encode(b"\xff\xd8\xfffixture").decode()
    queue = Mock()
    monkeypatch.setattr(app, "queue_receipt", queue)
    manual_status, manual_data = request("guest", "POST", upload_path, {"manual": True})
    assert manual_status == 201
    manual_id = json.loads(manual_data)["id"]
    manual_path = f"/api/receipts/{manual_id}"
    manual = json.loads(request("guest", "GET", f"{manual_path}?tracker=legacy")[1])
    assert manual["status"] == "needs_review"
    assert not manual["receipt_image"]
    assert manual["ocr"] is None
    assert manual["items"] == []
    assert (
        request("guest", "PUT", f"{manual_path}/draft?tracker=legacy", {"items": []})[0]
        == 200
    )
    assert (
        request(
            "guest",
            "PUT",
            f"{manual_path}?tracker=legacy",
            {"revision": manual["revision"], "merchant": "Manual entry", "items": []},
        )[0]
        == 200
    )
    assert (
        request("guest", "POST", upload_path, {"manual": True, "receipt_image": image})[
            0
        ]
        == 400
    )
    queue.assert_not_called()
    first_status, first_data = request(
        "guest", "POST", upload_path, {"receipt_image": image}
    )
    assert first_status == 201
    first_upload = json.loads(first_data)["id"]
    conflict_status, conflict_data = request(
        "guest", "POST", upload_path, {"receipt_image": image, "name": "renamed.jpg"}
    )
    assert conflict_status == 409
    assert json.loads(conflict_data)["receipt_id"] == first_upload
    assert queue.call_count == 1
    assert (
        request(
            "guest",
            "POST",
            upload_path,
            {"receipt_image": image, "allow_duplicate": True},
        )[0]
        == 201
    )
    private_upload = f"/api/receipts?tracker={private}"
    assert request("guest", "POST", private_upload, {"receipt_image": image})[0] == 201
    duplicate_path = f"/api/receipts/{receipt}/keep-duplicate?tracker=legacy"
    with store.connect(tmp_path) as connection:
        duplicate = store.create_receipt(connection, "images/second-scan.jpg", None)
        other_tracker = store.create_receipt(
            connection, "images/cross-tracker.jpg", None, private
        )
        for identifier in (duplicate, other_tracker, receipt):
            assert store.save_review(
                connection,
                identifier,
                {
                    "merchant": "Fixture Market",
                    "purchased_at": "2026-12-02",
                    "total_cents": 385,
                },
            )
    matches = json.loads(request("guest", "GET", receipt_path)[1])["duplicate_matches"]
    assert [match["id"] for match in matches] == [duplicate]
    assert (
        request("guest", "POST", duplicate_path, {"receipt_id": other_tracker})[0]
        == 404
    )
    assert request("guest", "POST", duplicate_path, {"receipt_id": duplicate})[0] == 200
    assert (
        json.loads(request("guest", "GET", receipt_path)[1])["duplicate_matches"] == []
    )
    reverse_path = f"/api/receipts/{duplicate}?tracker=legacy"
    assert (
        json.loads(request("guest", "GET", reverse_path)[1])["duplicate_matches"] == []
    )
    assert (
        request(
            "guest",
            "POST",
            "/api/trackers/legacy/invite",
            {
                "email": "other@example.test",
            },
        )[0]
        == 404
    )
    assert (
        request(
            "admin",
            "POST",
            "/api/trackers/legacy/remove-member",
            {
                "id": "guest",
            },
        )[0]
        == 200
    )
    assert request("guest", "GET", photo_path)[0] == 404
    assert request("guest", "GET", "/api/insights?tracker=legacy")[0] == 404
    assert request("guest", "PUT", draft_path, {"merchant": "Removed"})[0] == 404
    assert request("guest", "PUT", edit_path, rename)[0] == 404


def test_reams_ocr_suggestions_reconcile_split_receipt_rows() -> None:
    """Recover flagged prices, codes, weights, and separately read totals."""
    lines = [
        {"text": text, "confidence": 0.9}
        for text in """
Springyille
Market
REAMS SPRINGVILLE
759 EAST 400 SOUTH
SPRINGVILLE, UT 84663
Grocery
DILL PICKLES
3.19 TF
3680059803
WHITE VINEGAR
1.89 TF
3680050219
GRAHAM CEREAL
5.89 TF
4240038989
Produce
HONEYCRISP APPLES
3.47 TF
3283
1.941b @ 1.79 /1b
BANANA
1.64 TF
64312604011 2.371b @.69 /1b
BABY CARROTS
2.99 TF
19830602528
CUCUMBER HOT HOUSE
4.98 TF
81642601033
202.49
4.49 TF
LIVING LETTUCE
85001838538
LIMES
.78 TF
4048
20.39
SQUASH ZUCCHINI
1.10 TF
4067
1.861b 0 .59 /1b
General Merchandise- HR
9V BATTERIES
11.99 T
3980003678
SUBTOTAL 13
42.41
TAX
1.78
TOTAL
44.19
DUE
44.19
""".strip().splitlines()
    ]
    suggestions = parse_lines(lines)
    assert suggestions["merchant"] == "REAMS SPRINGVILLE"
    assert suggestions["street"] == "759 EAST 400 SOUTH"
    assert suggestions["purchased_at"] == ""
    assert suggestions["subtotal_cents"] == 4241
    assert suggestions["tax_cents"] == 178
    assert suggestions["total_cents"] == 4419
    items = suggestions["items"]
    assert [item["price_cents"] for item in items] == [
        319,
        189,
        589,
        347,
        164,
        299,
        498,
        449,
        78,
        110,
        1199,
    ]
    assert items[7]["raw_name"] == "LIVING LETTUCE"
    assert items[7]["source_text"] == ["4.49 TF", "LIVING LETTUCE", "85001838538"]
    assert items[8]["raw_name"] == "LIMES"
    assert items[8]["item_code"] == "4048"
    assert [
        (item["quantity"], item["unit"]) for item in items if item["unit"] == "lb"
    ] == [("1.94", "lb"), ("2.37", "lb"), ("1.86", "lb")]

    # The same structure can be recovered without a Reams merchant header.
    lines[:3] = [{"text": "SAMPLE MARKET", "confidence": 0.9}]
    other_store = parse_lines(lines)
    assert other_store["merchant"] == "SAMPLE MARKET"
    assert [item["price_cents"] for item in other_store["items"]] == [
        item["price_cents"] for item in items
    ]

    # Matching summary arithmetic alone does not validate a wrong item price.
    next(line for line in lines if line["text"] == "3.19 TF")["text"] = "3.29 TF"
    unmatched = parse_lines(lines)
    assert not any(item["price_cents"] == 329 for item in unmatched["items"])
    assert all(item["unit"] != "lb" for item in unmatched["items"])


def test_costco_checkout_saves_short_codes(tmp_path: Path) -> None:
    """Keep Costco codes and count the printed purchase tax once.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    texts = [
        "COSTCO",
        "WHOLESALE",
        "Spanish Fork #1118",
        "273 East 1000 North",
        "Spanish Fork, UT 84660",
        "SELF-CHECKOUT",
        "87745 ROTISSERIE 4.99 A",
        "E 990551 BASIL PESTO",
        "9.99 E",
        "E 4.69 E",
        "1801 MANDARINS",
        "E 1909722 AP MUFFIN 6.99 E",
        "E 1627770 CLASSIC BLUE 19.89 E",
        "SUBTOTAL 46.55",
        "TAX 1.62",
        "**** TOTAL",
        "48. 17",
        "AMOUNT: $48.17",
        "A 7.45% TAX 0.37",
        "E 3.00% TAX 1.25",
        "TOTAL TAX 1.62",
        "TOTAL NUMBER OF ITEMS SOLD - 5",
        "10/16/2026 09:45 1118 203 15 703",
    ]
    parsed = parse_lines([{"text": value} for value in texts])
    assert parsed["merchant"] == "Costco"
    assert parsed["street"] == "273 East 1000 North"
    assert parsed["purchased_at"] == "2026-10-16"
    assert parsed["subtotal_cents"] == 4655
    assert parsed["tax_cents"] == 162
    assert parsed["total_cents"] == 4817
    items = parsed["items"]
    parsed_item_details = [
        (item["item_code"], item["name"], item["price_cents"])
        for item in parsed["items"]
    ]
    assert parsed_item_details == [
        ("87745", "ROTISSERIE", 499),
        ("990551", "BASIL PESTO", 999),
        ("1801", "MANDARINS", 469),
        ("1909722", "AP MUFFIN", 699),
        ("1627770", "CLASSIC BLUE", 1989),
    ]
    assert items[1]["source_text"] == ["E 990551 BASIL PESTO", "9.99 E"]
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/shop.jpg", None)
        assert store.save_review(connection, receipt_id, parsed)
        receipt = store.get_receipt(connection, receipt_id)
        assert receipt is not None
        assert [item["item_code"] for item in receipt["items"]] == [
            item["item_code"] for item in items
        ]


def test_costco_tilted_rows_preserve_missing_prices_for_review() -> None:
    """Read detached prices above their labels on a tilted Costco receipt."""
    texts = [
        "COSTCO WHOLESALE",
        "1909722 AP MUFFIN",
        "19.89 E",
        "1627770 CLASSIC BLUE",
        "26.88",
        "SUBTOTAL",
        "0.81",
        "TRX",
        "27.69",
        "TOTAL",
    ]
    parsed = parse_lines([{"text": text} for text in texts])
    assert [item["price_cents"] for item in parsed["items"]] == [None, 1989]
    assert parsed["subtotal_cents"] == 2688
    assert parsed["tax_cents"] == 81
    assert parsed["total_cents"] == 2769


def test_receipt_parser_combines_quantity_rows_and_skips_savings() -> None:
    """Treat a quantity detail as part of the preceding coded purchase."""
    suggestions = parse_lines(
        [
            {"text": text}
            for text in (
                "WALMART",
                "CUCUMBER 000000004062",
                "2 at 1 for 0.98 1.96",
                "SC YOU SAVED 1.00",
                "SUBTOTAL 1.96",
                "TAX 0.10",
                "TOTAL 2.06",
                "FRESHVALUES SAVINGS 1.78",
                "TOTAL TAVINGS (3 PERCENT) 1.78",
            )
        ]
    )
    (item,) = suggestions["items"]
    assert item["raw_name"] == "CUCUMBER"
    assert item["item_code"] == "000000004062"
    assert item["quantity"] == "2"
    assert item["price_cents"] == 196
    assert item["source_rows"] == [1, 2]
    assert suggestions["total_cents"] == 206


@pytest.mark.parametrize("has_alternative", [True, False])
def test_receipt_parser_rechecks_total_below_item_sum(has_alternative: bool) -> None:
    """Recover a supported printed total and leave an unresolved mismatch.

    Parameters
    ----------
    has_alternative : bool
        Whether the OCR also includes a viable printed total on a split line.
    """
    texts = ["MARKET", "MILK 5.00", "SUBTOTAL 5.00", "TAX 0.25", "TOTAL 1.00"]
    if has_alternative:
        texts.extend(["GRAND TOTAL", "5.25"])
    suggestions = parse_lines([{"text": text} for text in texts])
    assert suggestions["total_cents"] == (525 if has_alternative else 100)


def test_ocr_recovers_wrapped_header_and_standalone_item_price() -> None:
    """Read split address fields and keep a coded item with a sub-dollar price."""
    suggestions = parse_lines(
        [
            {"text": text}
            for text in (
                "SMITH’S",
                "123 W",
                "400 N",
                "SAMPLE CITY",
                "UT 84000",
                "CARROTS 000000004094",
                ".89 F",
                "GROCERIES 72.01",
                "BABY CARROTS 012345678910",
                "TOTAL:$74.18",
            )
        ]
    )
    assert suggestions["street"] == "123 W 400 N"
    assert suggestions["city"] == "SAMPLE CITY"
    assert suggestions["zip_code"] == "84000"
    assert suggestions["total_cents"] == 7418
    assert [
        (item["raw_name"], item["price_cents"]) for item in suggestions["items"]
    ] == [
        ("CARROTS", 89),
        ("GROCERIES", 7201),
        ("BABY CARROTS", None),
    ]
    assert suggestions["items"][2]["needs_price"]


def test_category_history_recovers_missing_code_and_store_punctuation(
    tmp_path: Path,
) -> None:
    """Reuse a unique category from earlier confirmed items in the same store.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/first.jpg", None)
        payload: dict[str, Any] = {
            "merchant": "Smithis",
            "items": [
                {
                    "raw_name": "BABY CARROTS",
                    "name": "Baby carrots",
                    "item_code": "012345678901",
                    "category": "Vegetables",
                    "price_cents": 200,
                },
            ],
        }
        assert store.save_review(connection, receipt_id, payload)
        assert item_rules.category_for_item(
            connection, "SMITH’S", "", "Baby   Carrots"
        ) == ("Vegetables")
        assert item_rules.category_for_item(
            connection, "SMITHS", "012345678901", "CARROTS"
        ) == ("Vegetables")
        receipt_id = store.create_receipt(connection, "images/uncat.jpg", None)
        uncategorized = {
            **payload["items"][0],
            "category": "Uncategorized",
        }
        assert store.save_review(
            connection, receipt_id, {**payload, "items": [uncategorized]}
        )
        assert (
            item_rules.category_for_item(connection, "SMITH’S", "", "BABY CARROTS")
            == "Vegetables"
        )
        assert (
            item_rules.category_for_item(connection, "Other store", "", "BABY CARROTS")
            is None
        )
        receipt_id = store.create_receipt(connection, "images/second.jpg", None)
        payload["items"][0]["item_code"] = "012345678902"
        payload["items"][0]["category"] = "Other"
        assert store.save_review(connection, receipt_id, payload)
        assert (
            item_rules.category_for_item(connection, "SMITH’S", "", "BABY CARROTS")
            is None
        )


def test_confirm_review_accepts_parsed_produce_code(tmp_path: Path) -> None:
    """Keep short produce codes through confirmation and category lookup.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/produce.jpg", None)
        assert store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Market",
                "items": [
                    {
                        "name": "Carrots",
                        "item_code": "4094",
                        "category": "Vegetables",
                        "price_cents": 89,
                    },
                ],
            },
        )
        receipt = store.get_receipt(connection, receipt_id)
        assert receipt is not None
        assert receipt["items"][0]["item_code"] == "4094"
        assert item_rules.category_for_item(connection, "Market", "4094", "CRT") == (
            "Vegetables"
        )


def test_smiths_ocr_replays_reported_receipt(tmp_path: Path) -> None:
    """Recover the printed balance, address, and eighteen purchase rows.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    source = """
Smithis
FRESH
FOR
EVERYONE.
350 North Freedom BIvd.
TOT RCE NDL
FV
3.99 B
GM CHEX CEREAL
4.99 B
CHEERIOS APL CINM
4.99 B
SC
YOU SAVED
1.00
LACHY BN SPR
1.69 B
SMITH RF MILK
2.39 B
KRO GRND BF
7.29 B
KRO GRND BF
7.29 B
2.89 (2.90) 1b @ 0.55 /1b
WT
DOLÉ BANANAS
1.59 B
2.65 (2.66) 1b @ 3.29 /1b
IM
APPLES HONEYCRISP FV
8.72 5
DRIS RASPBRY
FV
3.49 B
BFR DONUTS
5.00 B
SC
YOU SAVED
1.99
STO CRT BABY ORGNCFV
1.93 5
KRO PEPPERS TRI
3.99 B
CUCUMBERS
0.79 B
0.85 (1.03) 1b @ 2.19 /1b
WT
BROCCOLI
1.86
KRO PEANUTS
FV
2.29
BLK FRST HM SLCD
4.49
FRANZ BAGELS
FV
5.29
TAX
2.16
**** BALANCE
74.29
Provo UT 84601
CHANGE
0.00
TOTAL NUMBER OF ITENS SOLD
18
FreshValues Savings
$2.99
Total Savings (3 Percent)
2.99
09/11/26 02:39pm 136 515 110 999999515
""".strip().splitlines()
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/smiths.jpg", None)
        store.save_ocr_result(
            connection, receipt_id, "rapidocr", "1", [{"text": text} for text in source]
        )
        receipt = store.get_receipt(connection, receipt_id)
    assert receipt is not None
    suggestions = receipt["suggestions"]
    assert suggestions["merchant"] == "Smith's"
    assert suggestions["street"] == "350 North Freedom Blvd."
    assert suggestions["city"] == "Provo"
    assert suggestions["total_cents"] == 7429
    assert suggestions["tax_cents"] == 216
    assert len(suggestions["items"]) == 18
    carrot = next(
        item for item in suggestions["items"] if "CRT BABY" in item["raw_name"]
    )
    assert carrot["name"] == "Organic baby carrots"
    assert carrot["price_cents"] == 193
    assert carrot["source_text"] == ["STO CRT BABY ORGNCFV", "1.93 5"]
    assert sum(item["price_cents"] for item in suggestions["items"]) == 7207


def test_smiths_recovery_keeps_order_prices_and_learned_categories(
    tmp_path: Path,
) -> None:
    """Recover Smith's labels with damaged amounts and normalized memory.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated database directory.
    """
    rows = [
        "Smith's",
        "PRSL GNOCCHI",
        "1.99 B",
        "SMITH RF MILK",
        "2.49 8",
        "UT",
        "ZUCCHINI",
        "1.61 B",
        "CELERY 14998",
        "KRO PEPPERS TRI",
        "3.9",
        "B",
        "BARS BCON",
        "FV",
        "398",
        "KRO CARROTS",
        "2.29",
        "TAX",
        "0.20",
        "**** BALANCE",
        "15.75",
    ]
    with store.connect(tmp_path) as connection:
        tracker = store.DEFAULT_TRACKER
        connection.execute(
            "INSERT INTO item_categories VALUES (?, ?, ?, ?)",
            (tracker, "smith's", "text:wt zucchini", "Vegetables"),
        )
        for name, category in (
            ("SMITH RF MILK", "Dairy"),
            ("KRO PEPPERS TRI FV", "Vegetables"),
            ("CARROTS", "Vegetables"),
        ):
            item_rules.remember_item_category(
                connection, tracker, "Smiths", name, None, category
            )
        receipt_id = store.create_receipt(connection, "images/smiths.jpg", None)
        store.save_ocr_result(
            connection, receipt_id, "rapidocr", "1", [{"text": text} for text in rows]
        )
        receipt = store.get_receipt(connection, receipt_id)
    assert receipt is not None
    assert [
        (item["raw_name"], item["price_cents"], item["category"])
        for item in receipt["suggestions"]["items"]
    ] == [
        ("PRSL GNOCCHI", 199, "Uncategorized"),
        ("SMITH RF MILK", 249, "Dairy"),
        ("UT ZUCCHINI", 161, "Vegetables"),
        ("CELERY", None, "Uncategorized"),
        ("KRO PEPPERS TRI", None, "Vegetables"),
        ("BARS BCON FV", None, "Uncategorized"),
        ("KRO CARROTS", 229, "Vegetables"),
    ]


@pytest.mark.parametrize(
    "discount_rows",
    [
        ["UHC Tix 80 Msg 0.01-"],
        ["UHC Tix 80 Msg", "-.01"],
    ],
)
def test_smiths_one_cent_uhc_discount(discount_rows: list[str]) -> None:
    """Apply a printed penny discount while retaining its OCR evidence.

    Parameters
    ----------
    discount_rows : list of str
        Combined or split OCR rows for the printed Smith's discount.
    """
    rows = ["Smith's", "MILK 2.49 B", *discount_rows, "TOTAL 2.48"]
    parsed = parse_lines([{"text": text} for text in rows])
    assert parsed["total_cents"] == 248
    assert len(parsed["items"]) == 1
    item = parsed["items"][0]
    assert item["price_cents"] == 248
    assert item["source_text"] == ["MILK 2.49 B", *discount_rows]


def test_parse_comparison_migrates_and_preserves_initial_output(tmp_path: Path) -> None:
    """Keep the first automatic suggestions and the latest review distinctly.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory containing a version-one database and test receipts.
    """
    with store.connect(tmp_path) as connection:
        connection.execute("DROP TABLE receipt_parse_comparisons")
        connection.execute("DROP TABLE archived_categories")
        connection.execute("PRAGMA user_version = 1")
    first_lines = [{"text": "MILK 2.00"}]
    with store.connect(tmp_path) as connection:
        receipt = store.create_receipt(connection, "images/receipt.jpg", None)
        item_rules.remember_item_category(
            connection, store.DEFAULT_TRACKER, "MILK 2.00", "MILK", None, "Dairy"
        )
        store.save_ocr_result(connection, receipt, "test-ocr", "1", first_lines)
        store.save_ocr_result(
            connection, receipt, "test-ocr", "2", [{"text": "EGGS 3.00"}]
        )
        review: dict[str, Any] = {
            "merchant": "Test Market",
            "total_cents": 250,
            "items": [{"name": "Whole milk", "price_cents": 250}],
        }
        assert store.save_review(connection, receipt, review)
        review["items"][0]["name"] = "Organic whole milk"
        assert store.save_review(connection, receipt, review)
        comparison = connection.execute(
            "SELECT * FROM receipt_parse_comparisons WHERE receipt_id = ?",
            (receipt,),
        ).fetchone()
        assert comparison["parser_version"]
        initial = json.loads(comparison["initial_parse_json"])
        assert initial["items"][0]["raw_name"] == "MILK"
        assert initial["items"][0]["category"] == "Dairy"
        assert json.loads(comparison["final_review_json"])["items"][0]["name"] == (
            "Organic whole milk"
        )


def test_category_move_keeps_custom_label_restorable(tmp_path: Path) -> None:
    """Restore a moved custom category even after its only rule was deleted.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary directory for the grocery SQLite database.
    """
    with store.connect(tmp_path) as connection:
        receipt = store.create_receipt(connection, "images/receipt.jpg", None)
        assert store.save_review(
            connection,
            receipt,
            {
                "merchant": "Market",
                "items": [
                    {"name": "Tea", "category": "Hot drinks", "price_cents": 300}
                ],
            },
        )
        assert item_rules.change_rule(
            connection,
            store.DEFAULT_TRACKER,
            {
                "kind": "category",
                "action": "delete",
                "merchant": "market",
                "item_key": "text:tea",
            },
        )
        connection.execute("DROP TABLE restored_categories")
        connection.execute("PRAGMA user_version = 2")
    with store.connect(tmp_path) as connection:
        item_rules.set_category_archived(
            connection, store.DEFAULT_TRACKER, "Hot drinks", True, expected_count=1
        )
        assert "Hot drinks" not in item_rules.list_categories(connection)
        item_rules.set_category_archived(
            connection, store.DEFAULT_TRACKER, "Hot drinks", False
        )
        assert "Hot drinks" in item_rules.list_categories(connection)
        restored = store.get_receipt(connection, receipt)
        assert restored is not None
        assert restored["items"][0]["category"] == "Uncategorized"


def test_merge_shortlist_scopes_codes_and_units() -> None:
    """Budget the merge answer and scope candidates by store codes and units."""
    check = receipt_ai.prepare_merges(
        [
            {
                "merchant": "Sample Market",
                "items": [
                    {"name": "POM 12 OZ", "unit": "each", "item_code": "4131"},
                    {"name": "Pomegranate juice", "unit": "each", "item_code": "4131"},
                    {"name": "Pomegranate juice", "unit": "lb", "item_code": "4131"},
                ],
            },
            {
                "merchant": "Other Market",
                "items": [{"name": "Tea", "unit": "each", "item_code": "4131"}],
            },
        ],
        "fixture",
    )
    assert check is not None
    assert check["body"]["max_tokens"] == 10_000
    assert check["pairs"] == [
        {
            "id": 0,
            "items": ["POM 12 OZ", "Pomegranate juice"],
            "unit": "each",
            "signal": "same store item code",
        }
    ]


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        (["APPLES 1.25 LBS @ $2.99 / LB 3.74"], ("1.25", "lb", 374)),
        (["APPLES", "0,50 kg @ $8.00/kg 4.00"], ("0.50", "kg", 400)),
        (["APPLES", "0.50 kg @ $8.00/kg", "4.00"], ("0.50", "kg", 400)),
        (["APPLES 4.00", "0.50 kg @ $8.00/kg"], ("0.50", "kg", 400)),
        (["APPLES 0.05 kg @ $8.00/kg 4.00"], ("", "kg", 400)),
    ],
)
def test_ocr_weight_and_rate_agree_with_line_price(
    rows: list[str], expected: tuple[str, str, int]
) -> None:
    """Recover supported weights and leave mismatches available for review.

    Parameters
    ----------
    rows : list[str]
        Printed fragments for the same produce line.
    expected : tuple[str, str, int]
        Expected quantity, unit, and printed cents.
    """
    receipt = parse_lines([{"text": text} for text in ["MARKET", *rows, "TOTAL 4.00"]])
    (item,) = receipt["items"]
    assert item["name"] == "APPLES"
    assert (item["quantity"], item["unit"], item["price_cents"]) == expected


def test_insights_preserves_measured_quantities_and_normalizes_prices(
    tmp_path: Path,
) -> None:
    """Compare weight units while keeping each counts and missing weights distinct.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated grocery database directory.
    """
    units = [
        ("1", "lb", 1.0, "lb"),
        ("16", "oz", 1.0, "lb"),
        ("0.45359237", "kg", 1.0, "lb"),
        ("453.59237", "grams", 1.0, "lb"),
        ("2", "each", 2.0, "each"),
        ("3", "fl oz", 3.0, "fl oz"),
        ("", "kg", None, "lb"),
    ]
    with store.connect(tmp_path) as connection:
        receipt = store.create_receipt(connection, "images/weights.jpg", None)
        assert store.save_review(
            connection,
            receipt,
            {
                "items": [
                    {
                        "name": "Apples",
                        "quantity": quantity,
                        "unit": unit,
                        "price_cents": 300,
                    }
                    for quantity, unit, _, _ in units
                ],
            },
        )
        (purchase,) = store.list_insight_purchases(connection)
        for item, (quantity, unit, comparable, basis) in zip(
            purchase["items"], units, strict=True
        ):
            assert (item["quantity"], item["unit"]) == (quantity, unit)
            assert item["comparison_unit"] == basis
            assert item["comparison_quantity"] == pytest.approx(comparable)


def test_duplicate_receipts_matches_pending_ocr_and_ignores_trash(
    tmp_path: Path,
) -> None:
    """Match both parsed and reviewed receipts and ignore unavailable candidates.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the fixture database.
    """
    with store.connect(tmp_path) as connection:
        original = store.create_receipt(connection, "images/a.jpg", None)
        archived = store.create_receipt(connection, "images/b.jpg", None)
        other = store.create_receipt(connection, "images/c.jpg", None)
        parsed = store.create_receipt(connection, "images/d.jpg", None)
        for identifier, name in (
            (original, "Fixture's Market"),
            (archived, "Fixtures Market"),
            (other, "Other Market"),
        ):
            assert store.save_review(
                connection,
                identifier,
                {"merchant": name, "purchased_at": "2026-12-02", "total_cents": 385},
            )
        store.set_receipt_trashed(connection, archived, True)
        store.save_ocr_result(
            connection,
            parsed,
            "fixture",
            "1",
            [
                {"text": line}
                for line in ("FIXTURES MARKET", "12/02/2026", "MILK 3.85", "TOTAL 3.85")
            ],
        )
        connection.execute(
            "UPDATE receipts SET status = 'needs_review' WHERE id = ?", (parsed,)
        )
        new_receipt = store.get_receipt(connection, parsed)
        assert new_receipt is not None
        assert [
            row["id"] for row in store.duplicate_receipts(connection, new_receipt)
        ] == [original]
        saved = store.get_receipt(connection, original)
        assert saved is not None
        assert [row["id"] for row in store.duplicate_receipts(connection, saved)] == [
            parsed
        ]
        assert (
            store.find_receipt_photo(connection, store.DEFAULT_TRACKER, "images/b.jpg")
            is None
        )


def test_linked_history_and_line_search(tmp_path: Path) -> None:
    """Keep linked identities and receipt line matches scoped to the tracker.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, None, None)
        store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Market",
                "items": [
                    {
                        "name": "Zucchini",
                        "raw_name": "ZUC EACH",
                        "item_code": "0478",
                        "quantity": "1",
                        "unit": "each",
                        "price_cents": 249,
                    },
                    {
                        "name": "Squash",
                        "raw_name": "SQUASH LB",
                        "quantity": "2",
                        "unit": "lb",
                        "price_cents": 462,
                    },
                ],
            },
        )
        connection.execute("INSERT INTO trackers (id, name) VALUES ('other', 'Other')")
        connection.commit()
        each = ["zucchini", "each"]
        weight = ["squash", "lb"]
        payload = {
            "action": "link",
            "source": each,
            "target": weight,
            "members": [each, weight],
        }
        assert (
            store.list_purchase_history_links(connection, store.DEFAULT_TRACKER) == {}
        )
        with pytest.raises(ValueError, match="unavailable"):
            store.change_purchase_history_links(connection, "other", payload)
        links = store.change_purchase_history_links(
            connection, store.DEFAULT_TRACKER, payload
        )
        group_id = next(iter(links))
        assert links[group_id] == [each, weight]
        assert store.list_purchase_history_links(connection, "other") == {}
        for query in ("Zucchini", "ZUC EACH", "0478", "$2.49", "2.49"):
            assert store.search_receipt_lines(
                connection, store.DEFAULT_TRACKER, query
            ) == [receipt_id]
            assert store.search_receipt_lines(connection, "other", query) == []

        purchase = store.list_insight_purchases(connection)[0]
        item = next(item for item in purchase["items"] if item["name"] == "Squash")
        assert item["comparison_unit"] == "lb"
        store.update_insight_items(
            connection,
            store.DEFAULT_TRACKER,
            {"field": "name", "item_ids": [item["id"]], "value": "Zucchini"},
        )

    with store.connect(tmp_path) as connection:
        weight = ["zucchini", "lb"]
        assert store.list_purchase_history_links(connection, store.DEFAULT_TRACKER) == {
            group_id: [each, weight]
        }
        assert (
            store.change_purchase_history_links(
                connection,
                store.DEFAULT_TRACKER,
                {
                    "action": "unlink",
                    "source": each,
                    "target": weight,
                    "members": [each, weight],
                },
            )
            == {}
        )


def test_receipt_batch_price_and_payment_regressions() -> None:
    """Reconcile detached prices and exclude damaged payment labels."""
    walmart = parse_lines(
        [
            {"text": row}
            for row in (
                "Walmart",
                "5.72",
                "COOKIES 072830081050 F",
                "1.97",
                "MILK 078742352010 F",
                "2.50",
                "POPCORN 028400637690 F",
                "APPLE 847473001110 F",
                "2.02 1b. @ 1.00 1b. / 1.88 3.80",
                "13.99",
                "SUBTOTAL",
                "TAX",
                "0.42",
                "TOTAL",
                "14.41",
            )
        ]
    )
    assert [item["price_cents"] for item in walmart["items"]] == [572, 197, 250, 380]
    assert walmart["items"][0]["source_text"] == ["5.72", "COOKIES 072830081050 F"]

    costco = parse_lines(
        [
            {"text": row}
            for row in (
                "COSTCO",
                "20.99 A",
                "6262016 BATH TISSUE",
                "8.99 E",
                "E",
                "41114 BUTTER",
                "13.99 E",
                "E",
                "1440704 PIZZA",
                "43.97",
                "SUBTOTAL",
                "TAX",
                "2.25",
                "TOTAL",
                "46.22",
            )
        ]
    )
    assert [item["price_cents"] for item in costco["items"]] == [2099, 899, 1399]
    assert costco["subtotal_cents"] == 4397

    smiths = parse_lines(
        [
            {"text": row}
            for row in (
                "Smiths",
                "BEANS 1.00 B",
                "TAX",
                "0.03",
                "ALA ***",
                "1.03",
                "REF#:013304 TOTAL: 1.03",
                "USIA",
                "1.03",
                "CHANGE",
                "0.00",
            )
        ]
    )
    assert [item["raw_name"] for item in smiths["items"]] == ["BEANS"]
    assert smiths["total_cents"] == 103
