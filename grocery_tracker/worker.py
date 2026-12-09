"""Coordinate receipt processing through a durable Temporal workflow."""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import time
from contextlib import suppress
from pathlib import Path

from temporalio import activity
from temporalio.api.enums.v1 import TaskQueueType
from temporalio.api.taskqueue.v1 import TaskQueue
from temporalio.api.workflowservice.v1 import DescribeTaskQueueRequest
from temporalio.client import Client
from temporalio.common import WorkflowIDConflictPolicy
from temporalio.exceptions import TemporalError
from temporalio.worker import Worker

from grocery_tracker.data import catalog, store
from grocery_tracker.receipts import ocr
from grocery_tracker.receipts.receipt_workflow import (
    CatalogWorkflow,
    ReceiptWorkflow,
)

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("GROCERY_DATA_DIR", ROOT / "data"))
LOGGER = logging.getLogger(__name__)
TEMPORAL_ADDRESS = os.environ.get("GROCERY_TEMPORAL_ADDRESS", "127.0.0.1:7233")
TASK_QUEUE = "grocery-receipts"


async def is_polling() -> bool:
    """Check whether Temporal recently saw this container poll for workflows.

    Returns
    -------
    bool
        Whether this container polled the receipt queue in the last three minutes.
    """
    client = await Client.connect(TEMPORAL_ADDRESS)
    response = await client.workflow_service.describe_task_queue(
        DescribeTaskQueueRequest(
            namespace=client.namespace,
            task_queue=TaskQueue(name=TASK_QUEUE),
            task_queue_type=TaskQueueType.TASK_QUEUE_TYPE_WORKFLOW,
        )
    )
    # The SDK identifies workers with a PID followed by the container hostname.
    hostname = socket.gethostname()
    cutoff = time.time() - 180
    return any(
        poller.identity.partition("@")[2] == hostname
        and poller.last_access_time.seconds >= cutoff
        for poller in response.pollers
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


@activity.defn
async def enrich_catalog(receipt_id: str) -> None:
    """Check a local product index without uploading receipt content.

    Parameters
    ----------
    receipt_id : str
        Receipt awaiting name suggestions.
    """
    await asyncio.to_thread(
        catalog.enrich_receipt,
        DATA_DIR,
        receipt_id,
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
                    task_queue=TASK_QUEUE,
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
    client = await Client.connect(TEMPORAL_ADDRESS)
    worker = Worker(
        client,
        task_queue=TASK_QUEUE,
        workflows=[ReceiptWorkflow, CatalogWorkflow],
        activities=[
            prepare_receipt,
            extract_receipt_text,
            request_review,
            enrich_catalog,
        ],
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
