"""Submit receipt and catalog workflows to Temporal."""

from __future__ import annotations

import asyncio
import os
import uuid


def queue_receipt(receipt_id: str) -> None:
    """Start receipt processing in Temporal when configured.

    Parameters
    ----------
    receipt_id : str
        Receipt to process.
    """
    address = os.environ.get("GROCERY_TEMPORAL_ADDRESS")
    if not address:
        return

    async def start() -> None:
        """Start one durable workflow.

        Returns
        -------
        None
            The workflow is started asynchronously.
        """
        from temporalio.client import Client
        from temporalio.common import WorkflowIDConflictPolicy
        from temporalio.exceptions import TemporalError

        from grocery_tracker.receipts.receipt_workflow import ReceiptWorkflow

        try:
            client = await Client.connect(address)
            await client.start_workflow(
                ReceiptWorkflow.run,
                receipt_id,
                id=f"grocery-receipt-{receipt_id}",
                task_queue="grocery-receipts",
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )
        except TemporalError as error:
            raise RuntimeError("Temporal request failed") from error

    asyncio.run(start())


def queue_catalog(receipt_id: str, retry: bool = False) -> None:
    """Start a durable product-code lookup for a saved receipt.

    Parameters
    ----------
    receipt_id : str
        Receipt awaiting name suggestions.
    retry : bool
        Whether a previous lookup failed and needs a fresh workflow ID.
    """
    address = os.environ.get("GROCERY_TEMPORAL_ADDRESS")
    if not address:
        raise RuntimeError("Catalog lookup requires Temporal")

    async def start() -> None:
        """Submit one idempotent catalog workflow."""
        from temporalio.client import Client
        from temporalio.common import WorkflowIDConflictPolicy
        from temporalio.exceptions import TemporalError

        from grocery_tracker.receipts.receipt_workflow import CatalogWorkflow

        try:
            client = await Client.connect(address)
            suffix = f"-{uuid.uuid4().hex[:8]}" if retry else ""
            await client.start_workflow(
                CatalogWorkflow.run,
                receipt_id,
                id=f"grocery-catalog-{receipt_id}{suffix}",
                task_queue="grocery-receipts",
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )
        except TemporalError as error:
            raise RuntimeError("Temporal catalog request failed") from error

    asyncio.run(start())
