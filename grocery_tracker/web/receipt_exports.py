"""Download confirmed receipt comparisons for the authorized tracker."""

from __future__ import annotations

import json
import sqlite3
from contextlib import ExitStack, closing
from http import HTTPStatus
from io import BytesIO
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryFile
from typing import TYPE_CHECKING, Any, BinaryIO
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from grocery_tracker.data import store

if TYPE_CHECKING:
    from grocery_tracker.app import GroceryHandler


def download_receipt_comparisons(
    handler: GroceryHandler,
    connection: sqlite3.Connection,
    data_dir: Path,
    tracker_id: str,
    payload: dict[str, Any],
) -> None:
    """Write a JSON comparison or a ZIP archive to the download response.

    Parameters
    ----------
    handler : GroceryHandler
        Handler for the authenticated request.
    connection : sqlite3.Connection
        Open grocery database.
    data_dir : Path
        Persistent service data directory.
    tracker_id : str
        Authorized tracker.
    payload : dict
        Explicit receipt selection and download options.
    """
    ids = payload.get("receipt_ids")
    if "receipt_ids" not in payload or (
        ids is not None
        and (
            not isinstance(ids, list)
            or not ids
            or any(not isinstance(value, str) or not value for value in ids)
        )
    ):
        raise ValueError("Select receipts or request all confirmed receipts")
    selected = list(dict.fromkeys(ids)) if ids is not None else None
    photos = payload.get("include_photos", False)
    single = payload.get("single", False)
    if not isinstance(photos, bool) or not isinstance(single, bool):
        raise TypeError("Invalid comparison download options")
    if single and (selected is None or len(selected) != 1):
        raise ValueError("A single comparison requires exactly one receipt")

    rows = store.receipt_comparisons(connection, tracker_id, selected)
    if single and not photos:
        entry = next(rows, None)
        rows.close()
        if entry is None:
            handler.send_json(
                HTTPStatus.NOT_FOUND,
                {"error": "Confirmed receipt unavailable"},
            )
            return
        _send_download(
            handler,
            BytesIO(store.to_json(entry[0])),
            "receipt-comparison.json",
            "application/json",
        )
        return

    images = (data_dir / "images").resolve()
    with closing(rows), ExitStack() as archive_files:
        count = 0
        try:
            # The container root is read-only, so spool on its data volume.
            body = archive_files.enter_context(TemporaryFile(dir=data_dir))
            with ZipFile(body, "w", compression=ZIP_DEFLATED) as archive:
                for count, (comparison, relative_photo) in enumerate(rows, 1):
                    folder = f"receipt-{count:04d}"
                    if photos:
                        photo = (data_dir / relative_photo).resolve()
                        comparison["receipt_photo"] = None
                        if photo.parent == images and photo.is_file():
                            member = f"receipt{photo.suffix}"
                            archive.write(
                                photo, f"{folder}/{member}", ZIP_STORED
                            )
                            comparison["receipt_photo"] = member
                    archive.writestr(
                        f"{folder}/comparison.json",
                        json.dumps(comparison, ensure_ascii=False, indent=2),
                    )
        except OSError as error:
            handler.log_error("Receipt comparison ZIP failed: %s", error)
            handler.send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": "The server could not prepare the export archive."},
            )
            return
        if not count or (selected is not None and count != len(selected)):
            handler.send_json(
                HTTPStatus.NOT_FOUND,
                {"error": "One or more confirmed receipts are unavailable"},
            )
            return
        _send_download(
            handler, body, "receipt-comparisons.zip", "application/zip"
        )


def _send_download(
    handler: GroceryHandler,
    body: BinaryIO,
    filename: str,
    content_type: str,
) -> None:
    """Send an attachment from a seekable binary stream.

    Parameters
    ----------
    handler : GroceryHandler
        Active HTTP request handler.
    body : BinaryIO
        Complete JSON or ZIP response body.
    filename : str
        Suggested attachment name.
    content_type : str
        MIME type of the download.
    """
    length = body.seek(0, 2)
    body.seek(0)
    handler.send_response(HTTPStatus.OK)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(length))
    handler.send_header(
        "Content-Disposition", f'attachment; filename="{filename}"'
    )
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.end_headers()
    try:
        copyfileobj(body, handler.wfile)
    except (BrokenPipeError, ConnectionResetError):
        return
