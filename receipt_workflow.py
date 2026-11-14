"""Define the deterministic Temporal workflow for receipt processing."""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow


@workflow.defn
class ReceiptWorkflow:
    """Run receipt preparation, local OCR, and manual review handoff."""

    @workflow.run
    async def run(self, receipt_id: str) -> None:
        """Process one uploaded receipt.

        Parameters
        ----------
        receipt_id : str
            Receipt identifier.
        """
        await workflow.execute_activity(
            "prepare_receipt",
            receipt_id,
            start_to_close_timeout=timedelta(seconds=30),
        )
        await workflow.execute_activity(
            "extract_receipt_text",
            receipt_id,
            start_to_close_timeout=timedelta(minutes=5),
        )
        await workflow.execute_activity(
            "request_review",
            receipt_id,
            start_to_close_timeout=timedelta(seconds=30),
        )


@workflow.defn
class CatalogWorkflow:
    """Enrich saved OCR with public product names asynchronously."""

    @workflow.run
    async def run(self, receipt_id: str) -> None:
        """Look up product codes for one receipt.

        Parameters
        ----------
        receipt_id : str
            Receipt awaiting review.
        """
        await workflow.execute_activity(
            "enrich_catalog",
            receipt_id,
            start_to_close_timeout=timedelta(minutes=10),
        )
