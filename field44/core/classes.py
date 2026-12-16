# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The polygon classes' palette, inspector and review walk (C4.4 Stage 5, editor kind ``classes``), from the layers
the server declares alone: the palette is the ``entries`` layer (the confirmed legend's polygon entries: ``entry_id``,
``idx``, ``color``, ``text``, ``index``, ``patch``) and the draft's told ``water``; each polygon is an ``areas``
feature with its class as the server resolves it (``assignment``, ``entry_id``, ``inherited``, ``reviewed``, ``top``:
the model's candidates as ``[entry_id, score]``). A class a polygon inherits arrives from the server; nothing here
derives one.

Every decision is an ``op`` entry of the draft (``assign {polygon_ids, entry_id}``: an entry, water, or null for no
matching symbol; ``reset``; ``review``; ``review_all``), the ids cut at the op's ``maxItems``: one gesture, one
change-set, one Undo. Nothing here imports QGIS.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NamedTuple

from .edits import ids_max

__all__ = [
    "Area",
    "Counts",
    "Entry",
    "areas",
    "assign",
    "counts",
    "match",
    "next_unreviewed",
    "palette",
    "reset",
    "review",
    "review_all",
]


class Entry(NamedTuple):
    """One palette row: an entry of the legend (``entry_id`` > 0), water (the draft's told id), or no matching symbol
    (``entry_id`` None)."""

    entry_id: int | None
    idx: int
    color: str
    text: str
    printed: str  # the printed index (the server's ``index``)
    patch: str


class Area(NamedTuple):
    """One polygon as the classes editor reads it."""

    id: int
    assignment: str  # symbol | none | unclassified
    entry_id: int | None
    inherited: bool
    reviewed: bool
    area_px: float
    top: tuple[tuple[int, float], ...]
    parent: int | None


class Counts(NamedTuple):
    """The review's counts (the site's ``polygons.classify.count``)."""

    n: int
    assigned: int
    none: int
    unclassified: int
    reviewed: int


def _json(value: Any) -> Any:  # noqa: ANN401 - a property as QGIS or the server gives it
    """A list or an object a GeoJSON file kept as its JSON text, read back."""
    if isinstance(value, str) and value[:1] in "[{":
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _int(value: Any) -> int | None:  # noqa: ANN401
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def palette(features: Iterable[Mapping[str, Any]], rules: Mapping[str, Any] | None = None) -> list[Entry]:
    """The palette: the ``entries`` layer's rows by ``idx``, then water when the draft tells it (``rules.water``)."""
    out = []
    for f in features:
        p = f.get("properties") or {}
        eid = _int(p.get("entry_id", f.get("id")))
        if eid is None:
            continue
        out.append(
            Entry(
                eid,
                _int(p.get("idx")) or 0,
                str(p.get("color") or ""),
                str(p.get("text") or ""),
                str(p.get("index") or ""),
                str(p.get("patch") or ""),
            )  # fmt: skip
        )
    out.sort(key=lambda e: (e.idx, e.entry_id or 0))
    water = (rules or {}).get("water")
    if isinstance(water, Mapping) and _int(water.get("entry_id")) is not None:
        out.append(Entry(_int(water.get("entry_id")), len(out), str(water.get("color") or ""), "", "", ""))
    return out


def match(entries: Sequence[Entry], text: str) -> list[Entry]:
    """The palette rows whose index or words hold ``text`` (case ignored; all for an empty one)."""
    wanted = text.strip().casefold()
    if not wanted:
        return list(entries)
    return [e for e in entries if wanted in e.printed.casefold() or wanted in e.text.casefold()]


def areas(features: Iterable[Mapping[str, Any]]) -> list[Area]:
    """The polygons of an ``areas`` layer's features, by id."""
    out = []
    for f in features:
        p = f.get("properties") or {}
        rid = _int(f.get("id")) if f.get("id") is not None else _int(p.get("polygon_id"))
        if rid is None:
            continue
        top = []
        for pair in _json(p.get("top")) or ():
            if isinstance(pair, (list, tuple)) and len(pair) == 2 and _int(pair[0]) is not None:  # noqa: UP038
                top.append((int(pair[0]), float(pair[1] or 0.0)))
        out.append(
            Area(
                id=rid,
                assignment=str(p.get("assignment") or "unclassified"),
                entry_id=_int(p.get("entry_id")),
                inherited=bool(p.get("inherited")),
                reviewed=bool(p.get("reviewed")),
                area_px=float(p.get("area_px") or 0.0),
                top=tuple(top),
                parent=_int(p.get("parent")),
            )
        )
    return sorted(out, key=lambda a: a.id)


def counts(rows: Iterable[Area]) -> Counts:
    """How many polygons, assigned an entry, with no matching symbol, unclassified and reviewed."""
    rows = list(rows)
    return Counts(
        n=len(rows),
        assigned=sum(1 for a in rows if a.assignment == "symbol"),
        none=sum(1 for a in rows if a.assignment == "none"),
        unclassified=sum(1 for a in rows if a.assignment == "unclassified"),
        reviewed=sum(1 for a in rows if a.reviewed),
    )


def next_unreviewed(rows: Sequence[Area], after: int | None = None) -> int | None:
    """The next polygon with a class that is not reviewed after ``after`` (by id, round again), or None (an
    unclassified one has nothing to review: the site's rule)."""
    todo = [a.id for a in rows if not a.reviewed and a.assignment != "unclassified"]
    if not todo:
        return None
    later = [i for i in todo if after is None or i > after]
    return later[0] if later else todo[0]


def _cut(op: str, ids: Iterable[int], draft: Mapping[str, Any] | None, **fields: Any) -> list[dict]:  # noqa: ANN401
    ordered = sorted({int(i) for i in ids})
    size = ids_max(draft, op) if draft is not None else 10_000
    spec = (((draft or {}).get("ops") or {}).get(op) or {}).get("properties") or {}
    most = (spec.get("polygon_ids") or {}).get("maxItems")
    size = int(most) if isinstance(most, int) and most > 0 else size
    return [{"op": {"type": op, "polygon_ids": ordered[i : i + size], **fields}} for i in range(0, len(ordered), size)]


def assign(ids: Iterable[int], entry_id: int | None, *, draft: Mapping[str, Any] | None = None) -> list[dict]:
    """The selected polygons take ``entry_id`` (an entry, water, or None: no matching symbol)."""
    return _cut("assign", ids, draft, entry_id=entry_id)


def reset(ids: Iterable[int], *, draft: Mapping[str, Any] | None = None) -> list[dict]:
    """The model's choice back on the selected polygons."""
    return _cut("reset", ids, draft)


def review(ids: Iterable[int], *, reviewed: bool = True, draft: Mapping[str, Any] | None = None) -> list[dict]:
    """The selected polygons Reviewed (or not)."""
    return _cut("review", ids, draft, reviewed=bool(reviewed))


def review_all() -> list[dict]:
    """Every polygon with a class Reviewed, as ONE entry."""
    return [{"op": {"type": "review_all"}}]
