# geoved_client, the API client of a field44 server (vendored into the field44 QGIS plugin).
# Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""What the client knows of one route (its table, ``_routes.py``, is generated from the server's registry)."""

from __future__ import annotations

from typing import NamedTuple

__all__ = ["RouteSpec"]


class RouteSpec(NamedTuple):
    """One route of the API.

    Attributes:
        method: Its HTTP method.
        path: Its path template (``/api/v1/maps/{map_id}``).
        kind: What kind of request it is (``read``, ``write``, ``run``, ``upload``, ``tile``, ``download`` ...).
        scope: The key scope it needs (``maps:read`` ...).
        idempotent: It takes an ``Idempotency-Key``.
        page_items: The reply member it pages (``maps``), or None: it pages nothing.
        page_next: The reply member holding the next page's cursor, or None.
        wide: Its path variables that may hold ``/`` (sent unescaped).
    """

    method: str
    path: str
    kind: str
    scope: str
    idempotent: bool = False
    page_items: str | None = None
    page_next: str | None = None
    wide: tuple[str, ...] = ()
