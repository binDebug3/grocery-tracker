"""Verify confirmed comparison downloads and tracker isolation."""

from __future__ import annotations

import csv
import json
import tempfile
from http.server import HTTPServer
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any, NamedTuple
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from grocery_tracker import app
from grocery_tracker.data import store
from grocery_tracker.receipts.receipt_parser import PARSER_VERSION
from grocery_tracker.web import receipt_exports
from grocery_tracker.web.accounts import Account, create_tracker


class ExportReceipts(NamedTuple):
    """Name the receipts and original OCR used in export assertions."""

    receipt_id: str
    legacy: str
    foreign: str
    trashed: str
    draft: str
    ocr: list[str]


@pytest.fixture
def export_receipts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ExportReceipts:
    """Seed reviewed, unavailable, and legacy receipts for export tests.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary receipt database and image directory.
    monkeypatch : pytest.MonkeyPatch
        Local-mode configuration for the HTTP handler.

    Returns
    -------
    ExportReceipts
        Receipt identifiers and original OCR text.
    """
    monkeypatch.setattr(app, "DATA_DIR", tmp_path)
    monkeypatch.delenv("GROCERY_AUTH_PROXY", raising=False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "unavailable-temp"))
    image = tmp_path / "images" / "receipt.jpg"
    image.parent.mkdir()
    image.write_bytes(b"original photo")
    with store.connect(tmp_path) as connection:
        photo = "images/receipt.jpg"
        owner = Account("local", "local@example.invalid", True)
        other = create_tracker(connection, owner, "Another household")
        connection.commit()
        receipt_id = store.create_receipt(connection, photo, None)
        ocr = ["Smith's", "MILK 2.49 B", "TOTAL 2.49"]
        store.save_ocr_result(
            connection,
            receipt_id,
            "test",
            "1",
            [{"text": text} for text in ocr],
        )
        store.save_ocr_result(
            connection,
            receipt_id,
            "test",
            "2",
            [{"text": "A later OCR attempt"}],
        )
        review = {
            "merchant": "Smith's",
            "total_cents": 249,
            "items": [{"name": "Whole milk", "category": "Dairy", "price_cents": 249}],
        }
        assert store.save_review(connection, receipt_id, review)
        legacy = store.create_receipt(connection, "images/missing.jpg", None)
        assert store.save_review(connection, legacy, review)
        with connection:
            connection.execute(
                "DELETE FROM receipt_parse_comparisons WHERE receipt_id = ?",
                (legacy,),
            )
        foreign = store.create_receipt(connection, photo, None, other)
        assert store.save_review(connection, foreign, review)
        trashed = store.create_receipt(connection, photo, None)
        assert store.save_review(connection, trashed, review)
        assert store.set_receipt_trashed(connection, trashed, True)
        draft = store.create_receipt(connection, photo, None)
    return ExportReceipts(receipt_id, legacy, foreign, trashed, draft, ocr)


def request(
    payload: dict[str, Any], endpoint: str = "receipt-comparisons"
) -> tuple[bytes, bytes]:
    """Send a comparison request through the real HTTP handler.

    Parameters
    ----------
    payload : dict
        Receipt selection and optional photo preference.
    endpoint : str
        Download API resource.

    Returns
    -------
    tuple of bytes
        HTTP headers and response body.
    """
    body = json.dumps(payload).encode()
    incoming = (
        f"POST /api/{endpoint}?tracker=legacy HTTP/1.0\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n\r\n"
    ).encode() + body
    output = BytesIO()
    socket = Mock()
    socket.makefile.return_value = BytesIO(incoming)
    socket.sendall.side_effect = output.write
    app.GroceryHandler(socket, ("127.0.0.1", 1234), Mock(spec=HTTPServer))
    headers, data = output.getvalue().split(b"\r\n\r\n", 1)
    return headers, data


def test_receipt_comparison_contents(export_receipts: ExportReceipts) -> None:
    """Export the original parse, saved review, OCR, and optional photo.

    Parameters
    ----------
    export_receipts : ExportReceipts
        Seeded receipt identifiers and original OCR text.
    """
    receipt_id = export_receipts.receipt_id
    ocr = export_receipts.ocr
    headers, data = request({"receipt_ids": [receipt_id], "single": True})
    assert b"200 OK" in headers
    assert b'attachment; filename="receipt-comparison.json"' in headers
    comparison = json.loads(data)
    assert comparison["parser_version"] == PARSER_VERSION
    assert comparison["original_parse"]["items"][0]["name"] == "MILK"
    assert comparison["corrected_receipt"]["items"][0]["name"] == "Whole milk"
    assert comparison["ocr_text"] == "\n".join(ocr)
    assert "receipt_photo" not in comparison

    headers, data = request({"receipt_ids": [receipt_id], "include_photos": True})
    assert b'attachment; filename="receipt-comparisons.zip"' in headers
    with ZipFile(BytesIO(data)) as archive:
        assert archive.read("receipt-0001/receipt.jpg") == b"original photo"
        selected = json.loads(archive.read("receipt-0001/comparison.json"))
        assert selected["receipt_id"] == receipt_id
        assert selected["receipt_photo"] == "receipt.jpg"


def test_receipt_comparison_selection(export_receipts: ExportReceipts) -> None:
    """Export legacy records and reject unavailable or empty selections.

    Parameters
    ----------
    export_receipts : ExportReceipts
        Seeded receipt identifiers and original OCR text.
    """
    receipt_id, legacy, foreign, trashed, draft, _ = export_receipts
    headers, data = request({"receipt_ids": None})
    assert b"200 OK" in headers
    with ZipFile(BytesIO(data)) as archive:
        assert len(archive.namelist()) == 2
        records = []
        for name in archive.namelist():
            assert name.endswith("/comparison.json")
            records.append(json.loads(archive.read(name)))
        exported = {record["receipt_id"]: record for record in records}
        assert set(exported) == {receipt_id, legacy}
        assert exported[legacy]["original_parse"] is None
        assert exported[legacy]["ocr_text"] is None
        assert exported[legacy]["parser_version"] is None
        items = exported[legacy]["corrected_receipt"]["items"]
        assert items[0]["name"] == "Whole milk"

    for unavailable in (foreign, trashed, draft):
        headers, _ = request({"receipt_ids": [receipt_id, unavailable]})
        assert b"404 Not Found" in headers
    headers, _ = request({"receipt_ids": []})
    assert b"400 Bad Request" in headers


def test_purchase_history_export(export_receipts: ExportReceipts) -> None:
    """Export scoped purchase history as CSV.

    Parameters
    ----------
    export_receipts : ExportReceipts
        Seeded receipt identifiers and original OCR text.
    """
    receipt_id, legacy, foreign, *_ = export_receipts
    headers, data = request({"receipt_ids": None}, "purchase-history")
    assert b'attachment; filename="purchase-history.csv"' in headers
    rows = list(csv.DictReader(StringIO(data.decode())))
    assert {row["receipt_id"] for row in rows} == {receipt_id, legacy}
    assert all(row["item"] == "Whole milk" for row in rows)
    assert all(row["amount_paid"] == "2.49" for row in rows)
    headers, data = request({"receipt_ids": [receipt_id]}, "purchase-history")
    assert b"200 OK" in headers
    assert [row["receipt_id"] for row in csv.DictReader(StringIO(data.decode()))] == [
        receipt_id
    ]
    headers, _ = request({"receipt_ids": [foreign]}, "purchase-history")
    assert b"404 Not Found" in headers


def test_receipt_export_handles_temporary_file_failure(
    export_receipts: ExportReceipts, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report an archive failure when the temporary file cannot be created.

    Parameters
    ----------
    export_receipts : ExportReceipts
        Seeded receipt identifiers and original OCR text.
    tmp_path : Path
        Temporary receipt database and image directory.
    monkeypatch : pytest.MonkeyPatch
        Override for the archive temporary file opener.
    """
    receipt_id = export_receipts.receipt_id
    failure = Mock(side_effect=OSError("Disk full"))
    monkeypatch.setattr(receipt_exports, "TemporaryFile", failure)
    headers, data = request({"receipt_ids": [receipt_id]})
    failure.assert_called_once_with(dir=tmp_path)
    assert b"500 Internal Server Error" in headers
    assert json.loads(data)["error"] == (
        "The server could not prepare the export archive."
    )
