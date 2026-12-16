# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""A gesture's native edits as a change-set's entries (C5.4's ``ChangeSetBuilder``; the entries of
``POST .../drafts/<d>/changes``), from the edit buffer's delta and the layer's declaration alone.

A :class:`Gesture` is what one edit command left in QGIS's edit buffer, read by the editor (``editing.layer``): the
features it added (each with a temporary id the reply maps to the rows the server made), the new geometries and the
changed attributes of rows the server knows (by their server ids) and the rows it deleted. :func:`entries` turns it
into ``add``, ``modify`` and ``delete`` entries in the plane, coordinates rounded to 0.01 px, as the layer's ``edits``
(``GET /api/v1/blocks``) takes them; an edit the declaration does not take (a layer read-only, a new feature where
nothing is added, an attribute no op sets) is :class:`NotAllowed`, which the editor answers by putting the gesture
back with a line of why: it never reaches the server. List actions are ``op`` entries (:func:`op_entries`), an op's
``ids`` cut at the most one op takes (``maxItems`` of its schema): 2,500 accepts are three ``accept`` entries of ONE
change-set, one history entry, one Undo.

Nothing here imports QGIS: the server's tests run it too.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NamedTuple

__all__ = [
    "DECIMALS",
    "Added",
    "Gesture",
    "NotAllowed",
    "entries",
    "ids_max",
    "op_entries",
    "rounded",
    "touched_ids",
]

#: The decimals a coordinate keeps on the wire (the plane's, ``frame.plane.decimals``).
DECIMALS = 2
#: The most ids one op takes when its schema says nothing (the structure drafts' ``MAX_IDS``).
_IDS_MAX = 1000


class NotAllowed(ValueError):
    """An edit the layer's declaration does not take: ``key`` the plugin's words for why, ``values`` their values."""

    def __init__(self, key: str, **values: Any) -> None:  # noqa: ANN401 - a word's values
        super().__init__(key)
        self.key = key
        self.values = values


class Added(NamedTuple):
    """A feature the gesture added: its temporary id, its geometry in the plane (GeoJSON), its attributes."""

    tmp: str
    geometry: Mapping[str, Any]
    properties: Mapping[str, Any]


class Gesture(NamedTuple):
    """What one edit command changed (the module docstring); rows by their server ids."""

    added: Sequence[Added] = ()
    geometry: Mapping[int, Mapping[str, Any]] = {}
    properties: Mapping[int, Mapping[str, Any]] = {}
    deleted: Sequence[int] = ()

    @property
    def empty(self) -> bool:
        """It changed nothing the server holds."""
        return not (self.added or self.geometry or self.properties or self.deleted)


def _round(value: Any) -> Any:  # noqa: ANN401 - a coordinate array at any depth
    if isinstance(value, (list, tuple)):  # noqa: UP038 - the plugin's Python may be 3.9
        return [_round(v) for v in value]
    return round(float(value), DECIMALS) + 0.0


def rounded(geometry: Mapping[str, Any]) -> dict[str, Any]:
    """``geometry`` (GeoJSON) with every coordinate at 0.01 (``-0.0`` as ``0.0``)."""
    return {"type": geometry.get("type"), "coordinates": _round(geometry.get("coordinates") or [])}


def _chunks(ids: Iterable[int], size: int) -> list[list[int]]:
    ordered = sorted({int(i) for i in ids})
    return [ordered[i : i + size] for i in range(0, len(ordered), max(1, size))]


def ids_max(draft: Mapping[str, Any] | None, op: str) -> int:
    """The most ids one ``op`` of ``draft`` (its catalogue entry) takes: its schema's ``ids.maxItems``."""
    spec = ((draft or {}).get("ops") or {}).get(op) or {}
    found = ((spec.get("properties") or {}).get("ids") or {}).get("maxItems")
    return int(found) if isinstance(found, int) and found > 0 else _IDS_MAX


def entries(layer: Mapping[str, Any], gesture: Gesture, *, draft: Mapping[str, Any] | None = None) -> list[dict]:
    """The change-set entries of ``gesture`` on ``layer`` (its catalogue entry), in the order the server applies them:
    adds, modifies, deletes (the module docstring).

    Args:
        layer: The feature layer's entry in the catalogue (``name``, ``edits``).
        gesture: The delta.
        draft: The draft's catalogue entry (its ops' schemas cut a delete's ids), or None.

    Raises:
        NotAllowed: An edit the declaration does not take.
    """
    name = str(layer.get("name"))
    edits = layer.get("edits") or None
    if gesture.empty:
        return []
    if not isinstance(edits, Mapping):
        raise NotAllowed("plugin.edit.read_only", layer=name)
    out: list[dict] = []
    add = edits.get("add") or None
    for a in gesture.added:
        if not isinstance(add, Mapping):
            raise NotAllowed("plugin.edit.no_add", layer=name)
        takes = add.get("props") or {}
        props = {k: v for k, v in a.properties.items() if k in takes and v is not None}
        entry: dict[str, Any] = {"layer": name, "tmp": a.tmp, "geometry": rounded(a.geometry)}
        if props:
            entry["properties"] = props
        out.append({"add": entry})
    settable = edits.get("properties") or {}
    for sid in sorted(set(gesture.geometry) | set(gesture.properties)):
        entry = {"layer": name, "id": int(sid)}
        if sid in gesture.geometry:
            if not edits.get("geometry"):
                raise NotAllowed("plugin.edit.no_reshape", layer=name)
            entry["geometry"] = rounded(gesture.geometry[sid])
        props = dict(gesture.properties.get(sid) or {})
        for field in props:
            if field not in settable:
                raise NotAllowed("plugin.edit.field", layer=name, field=field)
        if props:
            entry["properties"] = props
        out.append({"modify": entry})
    if gesture.deleted:
        delete = edits.get("delete") or None
        if not isinstance(delete, Mapping):
            raise NotAllowed("plugin.edit.no_delete", layer=name)
        for chunk in _chunks(gesture.deleted, ids_max(draft, str(delete.get("op") or ""))):
            out.append({"delete": {"layer": name, "ids": chunk}})
    return out


def op_entries(
    op: str, ids: Iterable[int] | None = None, *, draft: Mapping[str, Any] | None = None, **fields: Any
) -> list[dict]:  # noqa: ANN401 - an op's fields
    """``op`` as ``op`` entries: one, or (with ``ids``) one per cut of the ids at the op's ``maxItems`` (the module
    docstring); ``fields`` the op's other fields."""
    if ids is None:
        return [{"op": {"type": op, **fields}}]
    return [{"op": {"type": op, "ids": chunk, **fields}} for chunk in _chunks(ids, ids_max(draft, op))]


def touched_ids(changes: Sequence[Mapping[str, Any]]) -> frozenset[int]:
    """The server ids a change-set's entries name (a modify's, a delete's, an op's ``id``, ``ids``, ``a``, ``b``): the
    rows a conflict asks about (C5.4)."""
    out: set[int] = set()
    for entry in changes:
        for kind in ("modify", "delete", "op"):
            body = entry.get(kind)
            if not isinstance(body, Mapping):
                continue
            for field in ("id", "a", "b"):
                if isinstance(body.get(field), int):
                    out.add(int(body[field]))
            for i in body.get("ids") or ():
                if isinstance(i, int):
                    out.add(i)
    return frozenset(out)
