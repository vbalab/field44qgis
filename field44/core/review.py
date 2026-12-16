# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The review lines' lists and decisions (C4.5, editor kind ``review_lines``: the faults, the dykes and every block
of the kind), from the rows' style roles alone: the plugin names none of the blocks.

Three lists, as the site's (``static/blocks/review``): **Suggested** (roles ``suggestion`` and ``reshaped``, the best
score first), **Accepted** (``accepted`` and ``drawn``, the newest first) and **Rejected** (``rejected``, the newest
first). A decision is an ``op`` entry of a change-set, never a geometry edit: Accept (``accept``), Wrong (``reject``:
a negative example; a line drawn by hand is deleted), Remove (``remove``: no example), Accept back (``accept`` of a
rejected line), Delete (a drawn line: ``reject``, which deletes it); Accept all (``accept_all``) and Clear and start
over (``clear``) are one entry each. A native Delete of a line is Wrong (F14): the layer's declaration maps
``delete`` to ``reject``. After a decision the selection moves to the next row of the list it was in (the site's).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NamedTuple

from .edits import op_entries

__all__ = [
    "ACCEPTED",
    "ACTIONS",
    "LISTS",
    "REJECTED",
    "SUGGESTED",
    "LineRow",
    "Lists",
    "actions_for",
    "decision",
    "lists",
    "next_row",
]

SUGGESTED, ACCEPTED, REJECTED = "suggestion", "accepted", "rejected"
#: The lists in the panel's order (their words are the server's ``<block>.list.<name>``).
LISTS = (SUGGESTED, ACCEPTED, REJECTED)
#: Which list a role's row is in.
_LIST_OF = {"suggestion": SUGGESTED, "reshaped": SUGGESTED, "accepted": ACCEPTED, "drawn": ACCEPTED,
            "rejected": REJECTED}  # fmt: skip
#: A decision's op type.
ACTIONS = {
    "accept": "accept",
    "accept_back": "accept",
    "wrong": "reject",
    "delete": "reject",
    "remove": "remove",
}


class LineRow(NamedTuple):
    """One row of a list."""

    id: int
    list: str
    role: str
    score: float | None
    length_px: float | None
    removed: bool
    at: str


class Lists(NamedTuple):
    """The three lists, each in its order."""

    suggestion: tuple[LineRow, ...]
    accepted: tuple[LineRow, ...]
    rejected: tuple[LineRow, ...]

    def of(self, name: str) -> tuple[LineRow, ...]:
        """The list ``name``."""
        return tuple(getattr(self, name, ()))

    def find(self, sid: int) -> LineRow | None:
        """The row ``sid`` in whichever list holds it."""
        return next((r for name in LISTS for r in self.of(name) if r.id == sid), None)


def _number(value: Any) -> float | None:  # noqa: ANN401 - a property's value
    try:
        return None if value is None or isinstance(value, bool) else float(value)
    except (TypeError, ValueError):
        return None


def lists(features: Iterable[Mapping[str, Any]]) -> Lists:
    """The lists of a lines layer's features (``{id, properties: {role, score, length_px, removed, at}}``)."""
    out: dict[str, list[LineRow]] = {name: [] for name in LISTS}
    for f in features:
        props = f.get("properties") or {}
        role = str(props.get("role") or "")
        name = _LIST_OF.get(role)
        sid = f.get("id")
        if name is None or not isinstance(sid, int):
            continue
        out[name].append(
            LineRow(
                id=sid,
                list=name,
                role=role,
                score=_number(props.get("score")),
                length_px=_number(props.get("length_px")),
                removed=bool(props.get("removed")),
                at=str(props.get("at") or ""),
            )
        )
    best = sorted(out[SUGGESTED], key=lambda r: (-(r.score if r.score is not None else -1.0), r.id))
    newest = lambda rows: sorted(rows, key=lambda r: (r.at, r.id), reverse=True)  # noqa: E731 - a sort key
    return Lists(tuple(best), tuple(newest(out[ACCEPTED])), tuple(newest(out[REJECTED])))


def actions_for(row: LineRow) -> tuple[str, ...]:
    """The decisions a row offers (its row's buttons): a suggestion Accept, Wrong, Remove; an accepted line Wrong and
    Remove (Delete for one drawn by hand); a rejected one Accept back, and Wrong or Remove for the other mark."""
    if row.list == SUGGESTED:
        return ("accept", "wrong", "remove")
    if row.list == ACCEPTED:
        return ("delete",) if row.role == "drawn" else ("wrong", "remove")
    return ("accept_back", "remove") if not row.removed else ("accept_back", "wrong")


def decision(action: str, ids: Iterable[int], *, draft: Mapping[str, Any] | None = None) -> list[dict]:
    """A decision on rows as ``op`` entries (cut at the op's ``maxItems``; the module docstring)."""
    if action == "accept_all":
        return op_entries("accept_all")
    if action == "clear":
        return op_entries("clear")
    return op_entries(ACTIONS[action], ids, draft=draft)


def next_row(before: Lists, list_name: str, decided: Sequence[int]) -> int | None:
    """The row to select after a decision on ``decided`` in ``list_name`` (the lists as they were): the first row
    after the last decided one that was not decided, else the one before the first, else None."""
    rows = [r.id for r in before.of(list_name)]
    gone = set(decided)
    at = [i for i, sid in enumerate(rows) if sid in gone]
    if not at:
        return None
    after = [sid for sid in rows[at[-1] + 1 :] if sid not in gone]
    if after:
        return after[0]
    earlier = [sid for sid in rows[: at[0]] if sid not in gone]
    return earlier[-1] if earlier else None
