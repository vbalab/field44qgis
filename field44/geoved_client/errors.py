# geoved_client, the API client of a field44 server (vendored into the field44 QGIS plugin).
# Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""What the client raises: the server's refusals (:class:`ApiError`), no answer at all (:class:`TransportError`), a job
that ended failed (:class:`JobFailed`)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

__all__ = ["ApiError", "GeovedError", "JobFailed", "TransportError"]

#: The most characters of a body that is not the API's error a message quotes.
_QUOTE_CHARS = 200


class GeovedError(Exception):
    """Anything this client raises on purpose."""


class TransportError(GeovedError):
    """No answer: the server could not be reached, or did not answer in time."""


class ApiError(GeovedError):
    """The server refused: its error ``{error, code, ...extra}``.

    Args:
        status: The HTTP status (200 for one file of an upload the server refused on its own line).
        code: The machine-readable code (``scope_missing``, ``unknown_map``, ...): what a caller branches on.
        message: The server's human half.
        extra: The error's other members (``{"minimum": "0.1.0"}`` ...).
    """

    def __init__(self, status: int, code: str, message: str, extra: Mapping[str, Any] | None = None) -> None:
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.extra: dict[str, Any] = dict(extra or {})

    @classmethod
    def from_reply(cls, status: int, body: bytes) -> ApiError:
        """The refusal a reply's body says (a body that is not the API's error is code ``http``)."""
        try:
            data = json.loads(body.decode("utf-8")) if body else None
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("code"), str):
            extra = {k: v for k, v in data.items() if k not in ("error", "code")}
            return cls(status, data["code"], str(data.get("error", "")), extra)
        text = body[:_QUOTE_CHARS].decode("utf-8", "replace")
        return cls(status, "http", text or f"HTTP {status}")


class JobFailed(GeovedError):
    """A job (a Run, the download's build) ended ``failed``.

    Args:
        job: The job as the server last showed it (``JobView``).
    """

    def __init__(self, job: Mapping[str, Any]) -> None:
        self.job: dict[str, Any] = dict(job)
        self.code = str(job.get("error_code") or "failed")
        self.message = str(job.get("error") or "")
        super().__init__(f"job {job.get('job_id')} failed: {self.code}: {self.message}")
