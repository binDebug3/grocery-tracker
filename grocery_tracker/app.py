"""Serve the local grocery receipt prototype and its JSON API."""

from __future__ import annotations

import argparse
import asyncio
import base64
import binascii
import json
import os
import re
import socket
import sqlite3
import uuid
from collections.abc import Callable
from contextlib import closing
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from grocery_tracker.data import item_rules, store
from grocery_tracker.web import accounts
from grocery_tracker.web.ai_requests import (
    review_with_ai,
    suggest_merges_with_ai,
)
from grocery_tracker.web.receipt_exports import (
    download_purchase_history,
    download_receipt_comparisons,
)
from grocery_tracker.web.tracker_requests import manage_trackers

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("GROCERY_DATA_DIR", ROOT / "data"))
STATIC_DIR = ROOT / "static"
MAX_REQUEST_BYTES = 42 * 1024 * 1024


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


class GroceryHandler(BaseHTTPRequestHandler):
    """Handle local static pages and receipt API requests."""

    def account(self) -> accounts.Account | None:
        """Identify a request from the configured proxy or local development."""
        proxy = os.environ.get("GROCERY_AUTH_PROXY")
        if not proxy:
            return accounts.Account("local", "local@example.invalid", True)
        try:
            addresses = {info[4][0] for info in socket.getaddrinfo(proxy, None)}
        except socket.gaierror:
            return None
        if self.client_address[0] not in addresses:
            return None
        headers = self.headers.get_all("Authorization", [])
        if len(headers) != 1 or not headers[0].startswith("Bearer "):
            return None
        # The trusted proxy verifies and replaces the OIDC ID token.
        try:
            encoded = headers[0][7:].split(".")[1]
            claims = json.loads(
                base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
            )
        except (IndexError, ValueError, binascii.Error):
            return None
        if not isinstance(claims, dict):
            return None
        subject, email = claims.get("sub"), claims.get("email")
        if not isinstance(subject, str) or not subject:
            return None
        if not isinstance(email, str) or not email.strip():
            return None
        name = claims.get("name")
        return accounts.Account(
            subject,
            email.strip().casefold(),
            subject == os.environ.get("GROCERY_ADMIN_SUBJECT"),
            name.strip() if isinstance(name, str) else "",
        )

    def receipt_route(self, path: str) -> tuple[str, str] | None:
        """Match a receipt route for the current HTTP method.

        Parameters
        ----------
        path : str
            Request path without a query string.

        Returns
        -------
        tuple[str, str] or None
            Receipt ID and action, or None for an unsupported route.
        """
        match = re.fullmatch(r"/api/receipts/([\w-]+)(?:/([a-z-]+))?", path, re.ASCII)
        if match is None:
            return None
        receipt_id, action = match[1], match[2] or ""
        actions = {
            "GET": {""},
            "PUT": {"", "draft"},
            "POST": {
                "ai-review",
                "keep-duplicate",
                "restore",
                "catalog",
                "address-suggestions",
            },
            "DELETE": {""},
        }
        return (receipt_id, action) if action in actions[self.command] else None

    def tracker_access(
        self, connection: sqlite3.Connection, path: str, receipt_id: str | None = None
    ) -> str | None:
        """Authorize the selected tracker and any requested receipt or photo."""
        account = self.account()
        if account is None:
            self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Sign in required"})
            return None
        tracker_id = parse_qs(urlsplit(self.path).query).get("tracker", [""])[0]
        if not tracker_id and not os.environ.get("GROCERY_AUTH_PROXY"):
            tracker_id = store.DEFAULT_TRACKER
        allowed = accounts.membership(connection, account, tracker_id) is not None
        if allowed and receipt_id is not None:
            allowed = (
                connection.execute(
                    "SELECT 1 FROM receipts WHERE id = ? AND tracker_id = ?",
                    (receipt_id, tracker_id),
                ).fetchone()
                is not None
            )
        if allowed and path.startswith("/images/"):
            relative = path.lstrip("/")
            allowed = (
                connection.execute(
                    "SELECT 1 FROM receipts WHERE tracker_id = ? "
                    "AND (receipt_image = ? OR groceries_image = ?)",
                    (tracker_id, relative, relative),
                ).fetchone()
                is not None
            )
        if not allowed:
            self.send_json(
                HTTPStatus.NOT_FOUND, {"error": "Tracker or resource unavailable"}
            )
            return None
        return tracker_id

    def send_json(self, status: HTTPStatus, value: Any) -> None:
        """Send a JSON response.

        Parameters
        ----------
        status : HTTPStatus
            HTTP response status.
        value : Any
            JSON-serializable response value.
        """
        body = store.to_json(value)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict[str, Any]:
        """Read a bounded JSON request body.

        Returns
        -------
        dict[str, Any]
            Parsed request object.
        """
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Expected application/json")
        length = int(self.headers.get("Content-Length", "0"))
        if length < 1 or length > MAX_REQUEST_BYTES:
            raise ValueError("Request is empty or too large")
        value = json.loads(self.rfile.read(length))
        if not isinstance(value, dict):
            raise TypeError("Request must be a JSON object")
        return value

    def do_GET(self) -> None:
        """Serve static files, receipts, rules, and original images.

        Returns
        -------
        None
            Response is written to the client.
        """
        path = urlsplit(self.path).path
        if path == "/api/trackers" or path.startswith("/api/trackers/"):
            with closing(store.connect(DATA_DIR)) as connection:
                manage_trackers(self, connection, path, {})
            return
        route = self.receipt_route(path)
        if path.startswith("/api/receipts/") and route is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        receipt_id = route[0] if route else None
        if path.startswith(("/api/", "/images/")):
            with closing(store.connect(DATA_DIR)) as connection:
                tracker_id = self.tracker_access(connection, path, receipt_id)
                if tracker_id is None:
                    return
                if path == "/api/receipt-line-search":
                    query = parse_qs(urlsplit(self.path).query).get("q", [""])[0]
                    self.send_json(
                        HTTPStatus.OK,
                        store.search_receipt_lines(connection, tracker_id, query),
                    )
                    return
                collections: dict[str, Callable[[sqlite3.Connection, str], Any]] = {
                    "/api/receipts": store.list_receipts,
                    "/api/insights": store.list_insight_purchases,
                    "/api/insights/history-links": store.list_purchase_history_links,
                    "/api/rules": item_rules.list_rules,
                    "/api/learned-rules": item_rules.list_learned_rules,
                    "/api/categories": item_rules.list_categories,
                    "/api/archived-categories": item_rules.list_archived_categories,
                    "/api/rule-suggestions": item_rules.list_rule_suggestions,
                }
                if path in collections:
                    self.send_json(
                        HTTPStatus.OK, collections[path](connection, tracker_id)
                    )
                    return
                if receipt_id is not None:
                    receipt = store.get_receipt(connection, receipt_id)
                    if receipt is not None:
                        receipt["duplicate_matches"] = store.duplicate_receipts(
                            connection, receipt
                        )
                    self.send_json(
                        HTTPStatus.OK if receipt else HTTPStatus.NOT_FOUND,
                        receipt if receipt else {"error": "Receipt not found"},
                    )
                    return
                if path.startswith("/images/"):
                    filename = path.removeprefix("/images/")
                    if "/" not in filename and not filename.startswith("."):
                        self.send_file(DATA_DIR / "images" / filename)
                        return
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "Resource not found"})
            return
        name = "index.html" if path == "/" else path.removeprefix("/")
        if "/" in name or name.startswith("."):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self.send_file(STATIC_DIR / name)

    def send_file(self, path: Path) -> None:
        """Serve a file from an already restricted directory.

        Parameters
        ----------
        path : Path
            File to serve.
        """
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        content_type = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
            ".jpg": "image/jpeg",
            ".png": "image/png",
            ".heic": "image/heic",
        }.get(path.suffix, "application/octet-stream")
        body = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        """Accept new receipt uploads and explicit rules.

        Returns
        -------
        None
            Response is written to the client.
        """
        try:
            payload = self.read_json()
            path = urlsplit(self.path).path
            route = self.receipt_route(path)
            if path.startswith("/api/receipts/") and route is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            receipt_id, action = route or ("", "")
            if action == "ai-review":
                review_with_ai(self, DATA_DIR, receipt_id, payload)
                return
            if path == "/api/insights/merge-suggestions":
                suggest_merges_with_ai(self, DATA_DIR, path, payload)
                return
            with closing(store.connect(DATA_DIR)) as connection:
                if path == "/api/trackers" or path.startswith("/api/trackers/"):
                    manage_trackers(self, connection, path, payload)
                    return
                tracker_id = self.tracker_access(connection, path, receipt_id or None)
                if tracker_id is None:
                    return
                if action == "address-suggestions":
                    self.send_json(
                        HTTPStatus.OK,
                        store.suggest_receipt_addresses(
                            connection, tracker_id, receipt_id, payload
                        ),
                    )
                    return
                if path == "/api/insights/history-links":
                    self.send_json(
                        HTTPStatus.OK,
                        store.change_purchase_history_links(
                            connection, tracker_id, payload
                        ),
                    )
                    return
                if path == "/api/purchase-history":
                    download_purchase_history(self, connection, tracker_id, payload)
                    return
                if path == "/api/receipt-comparisons":
                    download_receipt_comparisons(
                        self, connection, DATA_DIR, tracker_id, payload
                    )
                    return
                if path == "/api/receipts" and payload.get("manual") is True:
                    if "receipt_image" in payload or "groceries_image" in payload:
                        raise ValueError(
                            "Manual receipts cannot include uploaded images"
                        )
                    new_id = store.create_receipt(connection, None, None, tracker_id)
                    self.send_json(HTTPStatus.CREATED, {"id": new_id})
                    return
            if path == "/api/receipts":
                encoded = payload.get("receipt_image")
                if not isinstance(encoded, str):
                    raise ValueError("A receipt image is required")
                optional = payload.get("groceries_image")
                if optional is not None and not isinstance(optional, str):
                    raise TypeError("Grocery photo must be an image")
                with closing(store.connect(DATA_DIR)) as connection, connection:
                    connection.execute("BEGIN IMMEDIATE")
                    receipt_image = store.save_image(DATA_DIR, encoded)
                    existing = store.find_receipt_photo(
                        connection, tracker_id, receipt_image
                    )
                    if existing and payload.get("allow_duplicate") is not True:
                        connection.rollback()
                        self.send_json(
                            HTTPStatus.CONFLICT,
                            {
                                "code": "duplicate_photo",
                                "receipt_id": existing,
                                "error": "This photo is already in this tracker.",
                            },
                        )
                        return
                    grocery_image = (
                        store.save_image(DATA_DIR, optional)
                        if optional is not None
                        else None
                    )
                    receipt_id = store.create_receipt(
                        connection, receipt_image, grocery_image, tracker_id
                    )
                try:
                    queue_receipt(receipt_id)
                except (OSError, RuntimeError, TimeoutError) as error:
                    self.log_error("Temporal start failed: %s", error)
                    self.send_json(
                        HTTPStatus.ACCEPTED,
                        {
                            "id": receipt_id,
                            "status": "uploaded",
                            "warning": "Saved; processing is unavailable",
                        },
                    )
                    return
                self.send_json(HTTPStatus.CREATED, {"id": receipt_id})
                return
            if path == "/api/rules":
                with closing(store.connect(DATA_DIR)) as connection, connection:
                    rule_id = item_rules.create_rule(connection, payload, tracker_id)
                self.send_json(HTTPStatus.CREATED, {"id": rule_id})
                return
            if action == "keep-duplicate":
                other = payload.get("receipt_id")
                if not isinstance(other, str):
                    raise TypeError("Choose a receipt to compare")
                with closing(store.connect(DATA_DIR)) as connection, connection:
                    connection.execute("BEGIN IMMEDIATE")
                    saved = store.keep_duplicate_receipts(
                        connection, tracker_id, receipt_id, other
                    )
                self.send_json(
                    HTTPStatus.OK if saved else HTTPStatus.NOT_FOUND,
                    {"status": "kept"}
                    if saved
                    else {"error": "Receipt pair unavailable"},
                )
                return
            if action == "restore":
                with closing(store.connect(DATA_DIR)) as connection, connection:
                    restored = store.set_receipt_trashed(
                        connection, receipt_id, False, tracker_id=tracker_id
                    )
                self.send_json(
                    HTTPStatus.OK if restored else HTTPStatus.NOT_FOUND,
                    {"status": "restored"}
                    if restored
                    else {"error": "Receipt not found"},
                )
                return
            if action == "catalog":
                with closing(store.connect(DATA_DIR)) as connection, connection:
                    receipt = store.get_receipt(connection, receipt_id)
                if receipt is None:
                    self.send_json(HTTPStatus.NOT_FOUND, {"error": "Receipt not found"})
                    return
                if receipt["status"] != "needs_review" or not receipt["suggestions"]:
                    self.send_json(HTTPStatus.CONFLICT, {"error": "OCR is not ready"})
                    return
                if receipt["catalog_status"] == "complete":
                    self.send_json(HTTPStatus.OK, {"status": "complete"})
                    return
                try:
                    queue_catalog(
                        receipt_id, retry=receipt["catalog_status"] == "failed"
                    )
                except (OSError, RuntimeError, TimeoutError) as error:
                    self.log_error("Catalog workflow start failed: %s", error)
                    self.send_json(
                        HTTPStatus.SERVICE_UNAVAILABLE,
                        {"error": "Name lookup is temporarily unavailable"},
                    )
                    return
                self.send_json(HTTPStatus.ACCEPTED, {"status": "processing"})
                return
            self.send_error(HTTPStatus.NOT_FOUND)
        except (TypeError, ValueError, json.JSONDecodeError, sqlite3.Error) as error:
            self.send_json(
                HTTPStatus.BAD_REQUEST,
                {
                    "error": "Database operation failed"
                    if isinstance(error, sqlite3.Error)
                    else str(error)
                },
            )

    def do_PUT(self) -> None:
        """Save a human-reviewed receipt.

        Returns
        -------
        None
            Response is written to the client.
        """
        path = urlsplit(self.path).path
        route = self.receipt_route(path)
        if (
            path
            not in {"/api/insights/items", "/api/insights/price-details", "/api/rules"}
            and route is None
        ):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        receipt_id, action = route or ("", "")
        try:
            payload = self.read_json()
            with closing(store.connect(DATA_DIR)) as connection:
                tracker_id = self.tracker_access(connection, path, receipt_id or None)
                if tracker_id is None:
                    return
                if path == "/api/rules":
                    with connection:
                        changed = item_rules.change_rule(
                            connection, tracker_id, payload
                        )
                    self.send_json(
                        HTTPStatus.OK if changed else HTTPStatus.NOT_FOUND,
                        {"status": "saved"}
                        if changed
                        else {"error": "Rule is unavailable"},
                    )
                    return
                if path == "/api/insights/price-details":
                    item_id = str(payload.get("item_id", ""))
                    available = connection.execute(
                        "SELECT items.id FROM items JOIN receipts ON "
                        "receipts.id = items.receipt_id WHERE items.id = ? "
                        "AND receipts.tracker_id = ? AND receipts.deleted_at IS NULL",
                        (item_id, tracker_id),
                    ).fetchone()
                    if available is None:
                        self.send_json(
                            HTTPStatus.NOT_FOUND, {"error": "Item unavailable"}
                        )
                        return
                    details = payload.get("details", {})
                    if not isinstance(details, dict):
                        raise ValueError("Details must be an object")
                    allowed = {"variant", "quantity", "unit", "county", "confirmed"}
                    if set(details) - allowed or any(
                        not isinstance(value, (str, bool)) or len(str(value)) > 300
                        for value in details.values()
                    ):
                        raise ValueError("Invalid comparison details")
                    if details.get("confirmed") is True:
                        quantity = float(str(details.get("quantity", "0")))
                        if not 0 < quantity < 1_000_000:
                            raise ValueError("Quantity must be positive and finite")
                        if not all(
                            str(details.get(key, "")).strip()
                            for key in ("variant", "unit", "county")
                        ):
                            raise ValueError("Variant, unit and county are required")
                    with connection:
                        connection.execute(
                            "INSERT INTO price_details VALUES (?, ?) ON CONFLICT(item_id) "
                            "DO UPDATE SET details = excluded.details",
                            (item_id, json.dumps(details)),
                        )
                    self.send_json(HTTPStatus.OK, {"status": "saved"})
                    return
                if path == "/api/insights/items":
                    store.update_insight_items(connection, tracker_id, payload)
                    self.send_json(
                        HTTPStatus.OK,
                        {
                            "status": "updated",
                            "history_links": store.list_purchase_history_links(
                                connection, tracker_id
                            ),
                        },
                    )
                    return
                if action == "draft":
                    saved = store.save_review_draft(
                        connection, receipt_id, payload, tracker_id=tracker_id
                    )
                    self.send_json(
                        HTTPStatus.OK if saved else HTTPStatus.CONFLICT,
                        {"status": "saved"}
                        if saved
                        else {"error": "Receipt is unavailable for draft review"},
                    )
                    return
                if type(payload.get("revision")) is not int or payload["revision"] < 0:
                    raise ValueError("Reload the receipt before saving.")
                saved = store.save_review(
                    connection, receipt_id, payload, tracker_id=tracker_id
                )
            self.send_json(
                HTTPStatus.OK if saved else HTTPStatus.NOT_FOUND,
                {"status": "confirmed"} if saved else {"error": "Receipt not found"},
            )
        except store.ReviewConflict as error:
            self.send_json(HTTPStatus.CONFLICT, {"error": str(error)})
        except (TypeError, ValueError, json.JSONDecodeError, sqlite3.Error) as error:
            self.send_json(
                HTTPStatus.BAD_REQUEST,
                {
                    "error": "Database operation failed"
                    if isinstance(error, sqlite3.Error)
                    else str(error)
                },
            )

    def do_DELETE(self) -> None:
        """Move one receipt to recoverable trash.

        Returns
        -------
        None
            Response is written to the client.
        """
        path = urlsplit(self.path).path
        route = self.receipt_route(path)
        if route is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        receipt_id, _ = route
        with closing(store.connect(DATA_DIR)) as connection, connection:
            tracker_id = self.tracker_access(connection, path, receipt_id)
            if tracker_id is None:
                return
            trashed = store.set_receipt_trashed(
                connection, receipt_id, True, tracker_id=tracker_id
            )
        self.send_json(
            HTTPStatus.OK if trashed else HTTPStatus.NOT_FOUND,
            {"status": "trashed"} if trashed else {"error": "Receipt not found"},
        )


def main() -> None:
    """Run the grocery prototype server.

    Returns
    -------
    None
        The server runs until interrupted.
    """
    parser = argparse.ArgumentParser(description="Local grocery receipt prototype")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    proxy = os.environ.get("GROCERY_AUTH_PROXY")
    admin = os.environ.get("GROCERY_ADMIN_SUBJECT")
    if proxy and not admin:
        parser.error("Proxy authentication requires GROCERY_ADMIN_SUBJECT")
    if (
        not proxy
        and args.host != "127.0.0.1"
        and os.environ.get("GROCERY_LOCAL_MODE") != "1"
    ):
        parser.error(
            "Network service requires proxy authentication or explicit local mode"
        )
    with closing(store.connect(DATA_DIR, initial_owner=admin)):
        pass
    server = ThreadingHTTPServer((args.host, args.port), GroceryHandler)
    print(f"Grocery prototype listening on {args.host}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
