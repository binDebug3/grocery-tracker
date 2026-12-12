"""Handle receipt uploads, duplicate resolution, and lifecycle actions."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from grocery_tracker.data import store

if TYPE_CHECKING:
    from grocery_tracker.app import GroceryHandler


class CatalogQueue(Protocol):
    """Start catalog enrichment with an optional retry."""

    def __call__(self, receipt_id: str, retry: bool = False) -> None:
        """Submit one catalog lookup.

        Parameters
        ----------
        receipt_id : str
            Receipt awaiting catalog enrichment.
        retry : bool
            Whether to retry a failed lookup.
        """


def upload_receipt(
    handler: GroceryHandler,
    data_dir: Path,
    tracker_id: str,
    payload: dict[str, Any],
    queue_receipt: Callable[[str], None],
) -> None:
    """Save an uploaded receipt and start its workflow.

    Parameters
    ----------
    handler : GroceryHandler
        Current HTTP request and response writer.
    data_dir : Path
        Grocery database and image directory.
    tracker_id : str
        Tracker receiving the receipt.
    payload : dict[str, Any]
        Submitted receipt and grocery images.
    queue_receipt : Callable[[str], None]
        Callback that starts the receipt workflow.
    """
    encoded = payload.get("receipt_image")
    if not isinstance(encoded, str):
        raise ValueError("A receipt image is required")  # noqa: TRY004
    optional = payload.get("groceries_image")
    if optional is not None and not isinstance(optional, str):
        raise TypeError("Grocery photo must be an image")
    with closing(store.connect(data_dir)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        receipt_image = store.save_image(data_dir, encoded)
        existing = store.find_receipt_photo(connection, tracker_id, receipt_image)
        if existing and payload.get("allow_duplicate") is not True:
            connection.rollback()
            handler.send_json(
                HTTPStatus.CONFLICT,
                {
                    "code": "duplicate_photo",
                    "receipt_id": existing,
                    "error": "This photo is already in this tracker.",
                },
            )
            return
        grocery_image = (
            store.save_image(data_dir, optional) if optional is not None else None
        )
        receipt_id = store.create_receipt(
            connection, receipt_image, grocery_image, tracker_id
        )
    try:
        queue_receipt(receipt_id)
    except (OSError, RuntimeError, TimeoutError) as error:
        handler.log_error("Temporal start failed: %s", error)
        handler.send_json(
            HTTPStatus.ACCEPTED,
            {
                "id": receipt_id,
                "status": "uploaded",
                "warning": "Saved; processing is unavailable",
            },
        )
        return
    handler.send_json(HTTPStatus.CREATED, {"id": receipt_id})


def keep_duplicate(
    handler: GroceryHandler,
    data_dir: Path,
    tracker_id: str,
    receipt_id: str,
    payload: dict[str, Any],
) -> None:
    """Resolve a duplicate receipt pair.

    Parameters
    ----------
    handler : GroceryHandler
        Current HTTP request and response writer.
    data_dir : Path
        Grocery database and image directory.
    tracker_id : str
        Tracker containing both receipts.
    receipt_id : str
        Receipt under review.
    payload : dict[str, Any]
        Request identifying the other receipt.
    """
    other = payload.get("receipt_id")
    if not isinstance(other, str):
        raise TypeError("Choose a receipt to compare")
    with closing(store.connect(data_dir)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        saved = store.keep_duplicate_receipts(connection, tracker_id, receipt_id, other)
    handler.send_json(
        HTTPStatus.OK if saved else HTTPStatus.NOT_FOUND,
        {"status": "kept"} if saved else {"error": "Receipt pair unavailable"},
    )


def restore_receipt(
    handler: GroceryHandler,
    data_dir: Path,
    tracker_id: str,
    receipt_id: str,
) -> None:
    """Restore a receipt to the active tracker.

    Parameters
    ----------
    handler : GroceryHandler
        Current HTTP request and response writer.
    data_dir : Path
        Grocery database and image directory.
    tracker_id : str
        Tracker containing the receipt.
    receipt_id : str
        Trashed receipt to restore.
    """
    with closing(store.connect(data_dir)) as connection, connection:
        restored = store.set_receipt_trashed(
            connection, receipt_id, False, tracker_id=tracker_id
        )
    handler.send_json(
        HTTPStatus.OK if restored else HTTPStatus.NOT_FOUND,
        {"status": "restored"} if restored else {"error": "Receipt not found"},
    )


def start_catalog(
    handler: GroceryHandler,
    data_dir: Path,
    receipt_id: str,
    queue_catalog: CatalogQueue,
) -> None:
    """Start catalog enrichment for a reviewed OCR result.

    Parameters
    ----------
    handler : GroceryHandler
        Current HTTP request and response writer.
    data_dir : Path
        Grocery database and image directory.
    receipt_id : str
        Receipt ready for enrichment.
    queue_catalog : CatalogQueue
        Callback that starts the catalog workflow.
    """
    with closing(store.connect(data_dir)) as connection, connection:
        receipt = store.get_receipt(connection, receipt_id)
    if receipt is None:
        handler.send_json(HTTPStatus.NOT_FOUND, {"error": "Receipt not found"})
        return
    if receipt["status"] != "needs_review" or not receipt["suggestions"]:
        handler.send_json(HTTPStatus.CONFLICT, {"error": "OCR is not ready"})
        return
    if receipt["catalog_status"] == "complete":
        handler.send_json(HTTPStatus.OK, {"status": "complete"})
        return
    try:
        queue_catalog(receipt_id, retry=receipt["catalog_status"] == "failed")
    except (OSError, RuntimeError, TimeoutError) as error:
        handler.log_error("Catalog workflow start failed: %s", error)
        handler.send_json(
            HTTPStatus.SERVICE_UNAVAILABLE,
            {"error": "Name lookup is temporarily unavailable"},
        )
        return
    handler.send_json(HTTPStatus.ACCEPTED, {"status": "processing"})
