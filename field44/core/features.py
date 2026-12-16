# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""A block's feature layer, read whole in the plane (``GET .../blocks/<b>/features/<layer>?frame=plane``).

Pages are asked at the server's declared size (``limits.features_page``) and followed by their ``next`` cursor until
it is null, never further; a layer that moved between pages (409 ``draft_changed``) is read again from the start, a
few times at most. The result is one GeoJSON FeatureCollection (its ``rev``, ``key`` and ``replace_whole`` kept),
written to a file by :func:`write` for QGIS to open: the plane's numbers are the layer's coordinates, the plugin sets
the pixel system on it (no system is in the file).
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from ..geoved_client import ApiError, Client

__all__ = ["RESTARTS", "read_layer", "write"]

#: How many times a layer that moved between pages is read again before the move is reported.
RESTARTS = 3


def read_layer(
    client: Client,
    map_id: str,
    block: str,
    layer: str,
    *,
    page: int,
    source: str | None = None,
    key: str | None = None,
    cancelled: Callable[[], bool] = lambda: False,
) -> dict[str, Any]:
    """Every feature of the layer in the plane, as one FeatureCollection (the module docstring).

    Args:
        client: The signed-in client.
        map_id: The map.
        block: The block.
        layer: The feature layer.
        page: The page size (the capabilities' ``limits.features_page`` or less).
        source: ``draft`` or ``result`` (None: the layer's first).
        key: A result's key (``source=result``).
        cancelled: Asked between pages: True stops the read (it then raises :class:`InterruptedError`).

    Raises:
        ApiError: A page was refused (a move kept on past :data:`RESTARTS` re-reads included).
        InterruptedError: ``cancelled`` said so.
    """
    for attempt in range(RESTARTS + 1):
        features: list[Any] = []
        first: Mapping[str, Any] | None = None
        cursor: str | None = None
        try:
            while True:
                if cancelled():
                    raise InterruptedError(f"reading {block}/{layer} was cancelled")
                query = {"frame": "plane", "limit": page, "cursor": cursor, "source": source, "key": key}
                answer = client.features_read(map_id, block, layer, query=query)
                if first is None:
                    first = answer
                features.extend(answer.get("features") or ())
                cursor = answer.get("next")
                if not cursor:
                    break
        except ApiError as err:
            if err.code == "draft_changed" and attempt < RESTARTS:
                continue
            raise
        head = dict(first or {})
        head["features"] = features
        head["numberReturned"] = len(features)
        head.pop("next", None)
        return head
    raise AssertionError("unreachable")  # the loop returns or raises


def write(collection: Mapping[str, Any], path: Path) -> Path:
    """Write ``collection`` as a GeoJSON file at ``path`` (atomically: a reader never sees half of it); ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": f.get("id"),
                "geometry": f.get("geometry"),
                "properties": {"fid_server": f.get("id"), **_flat(f.get("properties") or {})},
            }
            for f in collection.get("features") or ()
        ],
    }
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    os.replace(part, path)
    return path


def _flat(props: Mapping[str, Any]) -> dict[str, Any]:
    """Properties a GeoJSON reader takes as fields: a list or an object becomes its JSON text."""
    return {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v for k, v in props.items()}
