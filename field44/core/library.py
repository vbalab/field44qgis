# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The map list: the account's map sheets by their place (``GET /api/v1/library/maps``), page by page.

The server groups the maps (an участок of the server's folder tree, «no участок», a library folder, the root) and pages the list at the size
the plugin asks, ``limit`` and ``cursor`` alone (never another paging argument: the server shows a trap row to a
request that asks beyond the clients' paging, and the shared client drops any row flagged ``c``). A page is fetched
when the person asks for more, never all at once. Search filters what is loaded, by name and place.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NamedTuple

__all__ = ["PAGE", "Group", "Library", "MapRow", "grouped", "search"]

#: Maps asked per page.
PAGE = 100


class MapRow(NamedTuple):
    """One map sheet of the list.

    Attributes:
        map_id: Its id.
        name: Its name.
        group: Its group's key.
        place: Where it lies (``участок / проект / папка``), "" at the root.
        width_px: The sheet's width.
        height_px: Its height.
    """

    map_id: str
    name: str
    group: str
    place: str
    width_px: int
    height_px: int


class Group(NamedTuple):
    """A group of the list: ``kind`` ``site`` | ``none`` | ``folder`` | ``root``."""

    key: str
    kind: str
    name: str


class Library(NamedTuple):
    """What is loaded of the list: its groups (whole), its rows (the pages read so far) and the next page's cursor
    (None at the end)."""

    groups: tuple[Group, ...]
    rows: tuple[MapRow, ...]
    next: str | None

    @classmethod
    def empty(cls) -> Library:
        """Nothing read yet."""
        return cls(groups=(), rows=(), next=None)

    def add_page(self, page: Mapping[str, Any]) -> Library:
        """This list with one more page of the reply (its groups replace the ones known)."""
        groups = tuple(
            Group(key=str(g.get("key")), kind=str(g.get("kind", "")), name=str(g.get("name") or ""))
            for g in page.get("groups") or ()
            if isinstance(g, Mapping)
        )
        known = {r.map_id for r in self.rows}
        rows = list(self.rows)
        for m in page.get("maps") or ():
            if not isinstance(m, Mapping) or m.get("c") == 1 or str(m.get("map_id")) in known:
                continue
            rows.append(
                MapRow(
                    map_id=str(m.get("map_id")),
                    name=str(m.get("name") or m.get("map_id")),
                    group=str(m.get("group") or ""),
                    place=" / ".join(str(p) for p in m.get("path") or ()),
                    width_px=int(m.get("width_px") or 0),
                    height_px=int(m.get("height_px") or 0),
                )
            )
        cursor = page.get("next")
        return Library(groups=groups or self.groups, rows=tuple(rows), next=str(cursor) if cursor else None)


def search(rows: Iterable[MapRow], text: str) -> list[MapRow]:
    """The rows whose name or place holds every word of ``text`` (case ignored)."""
    words = [w for w in text.casefold().split() if w]
    return [r for r in rows if all(w in f"{r.name} {r.place}".casefold() for w in words)]


def grouped(rows: Sequence[MapRow], groups: Sequence[Group]) -> list[tuple[Group, list[MapRow]]]:
    """The rows under their groups, in the server's group order (a row of an unknown group under one of its own)."""
    out: dict[str, tuple[Group, list[MapRow]]] = {g.key: (g, []) for g in groups}
    for row in rows:
        if row.group not in out:
            out[row.group] = (Group(key=row.group, kind="", name=row.place), [])
        out[row.group][1].append(row)
    return [(g, found) for g, found in out.values() if found]
