"""Send in-process HTTP requests with a simulated proxy identity."""

from __future__ import annotations

import base64
import json
from http.server import HTTPServer
from io import BytesIO
from typing import Any
from unittest.mock import Mock

from grocery_tracker import app


def tracker_request(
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
    claims = json.dumps({"sub": subject, "email": email or f"{subject}@example.test"})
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
