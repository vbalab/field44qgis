# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The strike readings' review walk (C4.6, editor kind ``readings``): which reading comes next, how many are reviewed,
and the review marks as ``op`` entries. Adding, moving, turning and deleting a reading are QGIS's own tools on the
layer (a turn is the plain field ``azimuth_deg``, which QGIS's Rotate Point Symbols tool writes); a new reading takes
the panel's azimuth and dip (:func:`new_values`). Nothing here imports QGIS."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, NamedTuple

from .edits import op_entries

__all__ = ["Progress", "Reading", "new_values", "next_unreviewed", "progress", "readings", "review", "review_all"]


class Reading(NamedTuple):
    """One reading: its server id, whether it is reviewed, its down-dip azimuth (clockwise from image-up) and dip."""

    id: int
    reviewed: bool
    azimuth_deg: float | None
    dip_deg: float | None


class Progress(NamedTuple):
    """How far the review is: ``reviewed`` of ``total``."""

    reviewed: int
    total: int


def _number(value: Any) -> float | None:  # noqa: ANN401 - a property's value
    try:
        return None if value is None or isinstance(value, bool) else float(value)
    except (TypeError, ValueError):
        return None


def readings(features: Iterable[Mapping[str, Any]]) -> list[Reading]:
    """The readings of a layer's features, by id."""
    out = []
    for f in features:
        props = f.get("properties") or {}
        if isinstance(f.get("id"), int):
            out.append(
                Reading(
                    id=int(f["id"]),
                    reviewed=bool(props.get("reviewed")),
                    azimuth_deg=_number(props.get("azimuth_deg")),
                    dip_deg=_number(props.get("dip_deg")),
                )
            )
    return sorted(out, key=lambda r: r.id)


def progress(rows: Iterable[Reading]) -> Progress:
    """Reviewed of all."""
    rows = list(rows)
    return Progress(sum(1 for r in rows if r.reviewed), len(rows))


def next_unreviewed(rows: Iterable[Reading], after: int | None = None) -> int | None:
    """The next reading not reviewed after ``after`` (by id, from the start again past the last), or None: all are."""
    todo = [r.id for r in rows if not r.reviewed]
    if not todo:
        return None
    if after is None:
        return todo[0]
    later = [sid for sid in todo if sid > after]
    return later[0] if later else todo[0]


def review(ids: Iterable[int], *, reviewed: bool = True, draft: Mapping[str, Any] | None = None) -> list[dict]:
    """Mark readings Reviewed (or take the mark back): ``review`` entries."""
    return op_entries("review", ids, draft=draft, reviewed=bool(reviewed))


def review_all() -> list[dict]:
    """Every reading not reviewed yet, as ONE entry (one Undo takes it back)."""
    return op_entries("review_all")


def new_values(azimuth_deg: float, dip_deg: float) -> dict[str, float]:
    """The attributes a new reading takes from the panel (azimuth kept in [0, 360), as the server keeps it)."""
    return {"azimuth_deg": round(float(azimuth_deg) % 360.0, 2) + 0.0, "dip_deg": round(float(dip_deg), 2) + 0.0}
