"""Coordinate receipt processing through a durable Temporal workflow."""

from __future__ import annotations

import asyncio
import os
from datetime import timedelta
from pathlib import Path

import store
from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.worker import Worker

DATA_DIR = Path(
    os.environ.get("GROCERY_DATA_DIR", Path(__file__).resolve().parent / "data")
)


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
async def request_review(receipt_id: str) -> None:
    """Mark a receipt ready for manual review until OCR is connected.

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
            request_review,
            receipt_id,
            start_to_close_timeout=timedelta(seconds=30),
        )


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
        activities=[prepare_receipt, request_review],
    )
    await worker.run()


if __name__ == "__main__":
    asyncio.run(serve())
