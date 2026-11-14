"""Coordinate receipt processing through a durable Temporal workflow."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import suppress
from datetime import timedelta
from pathlib import Path

import ocr
import store
from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.common import WorkflowIDConflictPolicy
from temporalio.exceptions import TemporalError
from temporalio.worker import Worker

DATA_DIR = Path(
    os.environ.get("GROCERY_DATA_DIR", Path(__file__).resolve().parent / "data")
)
LOGGER = logging.getLogger(__name__)


@activity.defn
async def prepare_receipt(receipt_id: str) -> str:
    """Verify the stored source before further processing.

    Parameters
    ----------
    receipt_id : str
        Receipt identifier.

    Returns
    -------
    str
        Receipt identifier for the next stage.
    """
    with store.connect(DATA_DIR) as connection:
        receipt = store.get_receipt(connection, receipt_id)
        if receipt is None:
            raise ValueError("Receipt no longer exists")
        source = DATA_DIR / receipt["receipt_image"]
        if not source.is_file():
            raise FileNotFoundError("Original receipt image is missing")
        connection.execute(
            "UPDATE receipts SET status='processing' WHERE id=? AND status='uploaded'",
            (receipt_id,),
        )
    return receipt_id


@activity.defn
async def extract_receipt_text(receipt_id: str) -> str:
    """Recognize source text and save evidence for review.

    Parameters
    ----------
    receipt_id : str
        Receipt identifier.

    Returns
    -------
    str
        Receipt identifier for the next stage.
    """
    with store.connect(DATA_DIR) as connection:
        receipt = store.get_receipt(connection, receipt_id)
        if receipt is None:
            raise ValueError("Receipt no longer exists")
        source = DATA_DIR / receipt["receipt_image"]
    try:
        engine_version, lines = await asyncio.to_thread(ocr.extract_lines, source)
        error = ""
    except (ImportError, OSError, RuntimeError, TypeError, ValueError) as failure:
        engine_version, lines = "unknown", []
        error = type(failure).__name__
    with store.connect(DATA_DIR) as connection:
        store.save_ocr_result(
            connection, receipt_id, "rapidocr", engine_version, lines, error
        )
    return receipt_id


@activity.defn
async def request_review(receipt_id: str) -> None:
    """Mark a receipt ready for manual review after OCR.

    Parameters
    ----------
    receipt_id : str
        Receipt identifier.

    Returns
    -------
    None
        Review state is persisted.
    """
    with store.connect(DATA_DIR) as connection:
        connection.execute(
            "UPDATE receipts SET status='needs_review' WHERE id=? "
            "AND status!='confirmed'",
            (receipt_id,),
        )


@workflow.defn
class ReceiptWorkflow:
    """Persist each receipt's processing steps in Temporal."""

    @workflow.run
    async def run(self, receipt_id: str) -> None:
        """Prepare an upload and hand it to review.

        Parameters
        ----------
        receipt_id : str
            Receipt identifier.

        Returns
        -------
        None
            The workflow completes after review is requested.
        """
        await workflow.execute_activity(
            prepare_receipt,
            receipt_id,
            start_to_close_timeout=timedelta(seconds=30),
        )
        await workflow.execute_activity(
            extract_receipt_text,
            receipt_id,
            start_to_close_timeout=timedelta(minutes=5),
        )
        await workflow.execute_activity(
            request_review,
            receipt_id,
            start_to_close_timeout=timedelta(seconds=30),
        )


async def reconcile_uploads(client: Client) -> None:
    """Queue receipts saved while Temporal was unavailable.

    Parameters
    ----------
    client : Client
        Connected Temporal client.
    """
    while True:
        with store.connect(DATA_DIR) as connection:
            receipt_ids = store.list_uploaded_receipt_ids(connection)
        for receipt_id in receipt_ids:
            try:
                await client.start_workflow(
                    ReceiptWorkflow.run,
                    receipt_id,
                    id=f"grocery-receipt-{receipt_id}",
                    task_queue="grocery-receipts",
                    id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
                )
            except (OSError, TemporalError) as error:
                LOGGER.warning("Could not queue saved receipt: %s", error)
                break
        await asyncio.sleep(60)


async def serve() -> None:
    """Connect to Temporal and process receipt workflows.

    Returns
    -------
    None
        The worker runs until stopped.
    """
    address = os.environ.get("GROCERY_TEMPORAL_ADDRESS", "127.0.0.1:7233")
    client = await Client.connect(address)
    worker = Worker(
        client,
        task_queue="grocery-receipts",
        workflows=[ReceiptWorkflow],
        activities=[prepare_receipt, extract_receipt_text, request_review],
        max_concurrent_activities=1,
    )
    reconciler = asyncio.create_task(reconcile_uploads(client))
    try:
        await worker.run()
    finally:
        reconciler.cancel()
        with suppress(asyncio.CancelledError):
            await reconciler


if __name__ == "__main__":
    asyncio.run(serve())
