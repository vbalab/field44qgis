# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The legend's Stage 2 without Qt (C4.3): its entries as the site's review lists them, the ops its widgets send, the
status card while the reading Run works, the patch atlas's crops, the Clear's question.

**The entries** are the server's join of the symbols, their descriptions and their reviews (the block's ``review``
layer, ``GET .../layers/review``, the very read the site's page makes), in the legend's reading order: an entry is
complete once its symbol belongs to a description; only a complete entry takes a text and the Reviewed mark (a class
and an index may be set on any). A review op's reply carries the touched entries again (its ``extra``), so the list is
patched in place; any other move of the drafts reads the layer again.

**The ops** are the drafts' own (``pairs``: ``link``, ``detach``, ``delete``; ``review``: ``set_text``,
``set_index``, ``set_class``, ``review``, ``review_all``); boxes are drawn natively and the layer's declared edits make
``add_symbol``, ``add_description`` and ``set_box`` of them (``core.edits``).

**The status card** (the site's while the reading Run works, ``legend.agent.*``): what it does (starting, waiting in
line, at work, stopping), its two parts (``stage_2`` the boxes and links, ``stage_3`` the texts, classes and indices:
the job's ``code``), the job's own clock, what has arrived. Words are the server's; the plugin never names who reads.

Nothing here imports QGIS: the server's tests run it too.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NamedTuple

from .edits import op_entries
from .panel import duration
from .words import Words

__all__ = [
    "Card",
    "Entry",
    "LiveJob",
    "agent_card",
    "atlas_rect",
    "by_class",
    "clear_question",
    "detach",
    "entries",
    "left_to_fix",
    "link",
    "next_entry",
    "patched",
    "review",
    "review_all",
    "set_class",
    "set_index",
    "set_text",
    "took",
]

#: The job states that are still going.
_LIVE = ("queued", "running")
#: A wait shorter than this is not said apart (the site's step cards).
_WAIT_SAID_S = 5.0


class Entry(NamedTuple):
    """One symbol as the review lists it (the ``review`` layer's ``entries[]``, ``ReviewEntry`` on the server).

    Attributes:
        symbol_id: The symbol's row (the entry's id in every op).
        description_id: Its description's row, or None (unresolved).
        complete: It belongs to a description.
        text: Its text as shown (the person's, else its description's caption), or None.
        text_manual: The text is a person's.
        cls: Its class, or None.
        printed: Its printed index as shown, or None.
        reviewed: It reads Reviewed.
        reading_index: Its place in the legend's reading order.
        box: The symbol's box on the legend's picture, px.
        caption_stale: Its caption was read in another box than its description's now.
    """

    symbol_id: int
    description_id: int | None
    complete: bool
    text: str | None
    text_manual: bool
    cls: str | None
    printed: str | None
    reviewed: bool
    reading_index: int
    box: tuple[int, ...]
    caption_stale: bool = False


def _entry(raw: Mapping[str, Any]) -> Entry:
    description = raw.get("description_id")
    return Entry(
        symbol_id=int(raw["symbol_id"]),
        description_id=int(description) if isinstance(description, int) else None,
        complete=bool(raw.get("complete")),
        text=raw.get("text") if isinstance(raw.get("text"), str) else None,
        text_manual=bool(raw.get("text_manual")),
        cls=raw.get("cls") if isinstance(raw.get("cls"), str) else None,
        printed=raw.get("index") if isinstance(raw.get("index"), str) else None,
        reviewed=bool(raw.get("reviewed")),
        reading_index=int(raw.get("reading_index") or 0),
        box=tuple(int(v) for v in raw.get("box") or ()),
        caption_stale=bool(raw.get("caption_stale")),
    )


def entries(layer: Mapping[str, Any]) -> list[Entry]:
    """The entries of the ``review`` layer's payload, in reading order."""
    out = [_entry(e) for e in layer.get("entries") or () if isinstance(e, Mapping) and "symbol_id" in e]
    return sorted(out, key=lambda e: (e.reading_index, e.symbol_id))


def patched(current: Sequence[Entry], extra: Iterable[Any]) -> list[Entry]:
    """``current`` with the entries a review op's reply carries (its ``extra``: one per change, each with its
    ``entries``) put in place."""
    fresh: dict[int, Entry] = {}
    for item in extra:
        if not isinstance(item, Mapping):
            continue
        for raw in item.get("entries") or ():
            if isinstance(raw, Mapping) and "symbol_id" in raw:
                e = _entry(raw)
                fresh[e.symbol_id] = e
    return [fresh.get(e.symbol_id, e) for e in current]


def by_class(rows: Sequence[Entry], classes: Sequence[str]) -> list[tuple[str | None, list[Entry]]]:
    """The entries by class, in the picker's order (``classes``, the layer's), then those without one; a class with
    no entry is left out."""
    out: list[tuple[str | None, list[Entry]]] = []
    for cls in [*classes, None]:
        found = [e for e in rows if e.cls == cls]
        if found:
            out.append((cls, found))
    return out


def left_to_fix(rows: Sequence[Entry]) -> list[Entry]:
    """What is left to fix, in reading order: an entry without a description, without a class, or without a text."""
    return [e for e in rows if not e.complete or e.cls is None or not e.text]


def next_entry(rows: Sequence[Entry], after: int | None = None) -> int | None:
    """The next complete entry not reviewed after ``after`` (a symbol id) in reading order, from the start again
    when there is none after it; None when every complete entry is Reviewed."""
    todo = [e for e in rows if e.complete and not e.reviewed]
    if not todo:
        return None
    at = next((i for i, e in enumerate(rows) if e.symbol_id == after), None)
    if at is not None:
        later = [e for e in rows[at + 1 :] if e.complete and not e.reviewed]
        if later:
            return later[0].symbol_id
    return todo[0].symbol_id


# ---- the ops -----------------------------------------------------------------------------------------------------------


def link(symbol_ids: Iterable[int], description_id: int) -> list[dict]:
    """The symbols given to a description (the Link tool's click)."""
    return op_entries("link", symbol_ids=sorted({int(i) for i in symbol_ids}), description_id=int(description_id))


def detach(symbol_ids: Iterable[int]) -> list[dict]:
    """The symbols left without a description."""
    return op_entries("detach", symbol_ids=sorted({int(i) for i in symbol_ids}))


def set_text(symbol_id: int, text: str) -> list[dict]:
    """An entry's own text."""
    return op_entries("set_text", symbol_id=int(symbol_id), text=text)


def set_index(symbol_id: int, index: str) -> list[dict]:
    """An entry's own index ("" for none)."""
    return op_entries("set_index", symbol_id=int(symbol_id), index=index)


def set_class(symbol_ids: Iterable[int], cls: str | None) -> list[dict]:
    """The entries' class (None: none)."""
    return op_entries("set_class", symbol_ids=sorted({int(i) for i in symbol_ids}), cls=cls)


def review(symbol_ids: Iterable[int], *, reviewed: bool = True) -> list[dict]:
    """The Reviewed mark set (or cleared) on the entries."""
    return op_entries("review", symbol_ids=sorted({int(i) for i in symbol_ids}), reviewed=reviewed)


def review_all() -> list[dict]:
    """Every complete entry not reviewed yet, Reviewed (one Undo takes it back)."""
    return op_entries("review_all")


# ---- the reading Run's card --------------------------------------------------------------------------------------------


class LiveJob(NamedTuple):
    """What the card reads off the Run's job (a ``JobView``): its state, code, phase and clock."""

    state: str
    code: str
    phase: str
    done: int
    elapsed_s: float
    waited_s: float
    queue: Mapping[str, Any]

    @classmethod
    def of(cls, job: Mapping[str, Any] | None) -> LiveJob | None:
        """The job's facts (None for none)."""
        if not isinstance(job, Mapping):
            return None
        queue = job.get("queue")
        return cls(
            state=str(job.get("state") or ""),
            code=str(job.get("code") or ""),
            phase=str(job.get("phase") or ""),
            done=int(job.get("done") or 0),
            elapsed_s=float(job.get("elapsed_s") or 0.0),
            waited_s=float(job.get("waited_s") or 0.0),
            queue=queue if isinstance(queue, Mapping) else {},
        )

    @property
    def live(self) -> bool:
        """It still goes."""
        return self.state in _LIVE


class Card(NamedTuple):
    """The status card (the module docstring).

    Attributes:
        title: What it does now.
        clock: The job's own time (its wait while it waits).
        steps: The two parts, each ``(words, "done" | "now" | "later")``.
        so_far: What has arrived ("" before anything).
        hint: The line under it ("" while it waits).
    """

    title: str
    clock: str
    steps: tuple[tuple[str, str], ...]
    so_far: str
    hint: str


def agent_card(
    job: LiveJob | None,
    words: Words,
    *,
    symbols: int = 0,
    descriptions: int = 0,
    texts: int = 0,
    stopping: bool = False,
) -> Card:
    """The card for the Run's job as last read (``symbols``, ``descriptions``, ``texts``: what Stage 2 holds now)."""
    queue = job.queue if job is not None else {}
    waiting = job is None or job.state == "queued" or str(queue.get("status") or "") in ("preparing", "queued",
                                                                                         "resources")  # fmt: skip
    stopping = stopping or (job is not None and job.live and job.code == "stopping")
    if stopping:
        title = words.t("legend.agent.stopping")
    elif job is None:
        title = words.t("legend.agent.starting")
    elif waiting and queue.get("position"):
        title = words.t("legend.agent.position", n=queue.get("position"))
    elif waiting:
        title = words.t("legend.agent.queued")
    else:
        title = words.t("legend.agent.at_work")
    clock = duration((job.waited_s if waiting else job.elapsed_s) if job is not None else 0.0)
    part = 0 if waiting else (3 if job is not None and job.code == "stage_3" else 2)
    steps = tuple(
        (words.t(f"legend.agent.step_{p}"), "done" if part > p else "now" if part == p else "later") for p in (2, 3)
    )
    so_far = ""
    saved = job is not None and job.phase == "agent" and job.done > 0
    if saved and (symbols or descriptions):
        so_far = words.t("legend.agent.so_far", s=symbols, d=descriptions)
        if part == 3 and texts:
            so_far += words.t("legend.agent.so_far_texts", n=texts)
    elif not waiting:
        so_far = words.t("legend.agent.first_soon")
    return Card(title, clock, steps, so_far, "" if waiting else words.t("legend.agent.card_hint"))


def took(job: LiveJob | None, words: Words) -> str:
    """How long an ended Run worked ("" while it works, or before any): its wait said apart when it waited."""
    if job is None or job.live or job.elapsed_s <= 0:
        return ""
    if job.waited_s >= _WAIT_SAID_S:
        return words.t("legend.agent.waited_took", wait=duration(job.waited_s), dur=duration(job.elapsed_s))
    return words.t("legend.agent.took", dur=duration(job.elapsed_s))


# ---- the patch atlas, the Clear ----------------------------------------------------------------------------------------


def atlas_rect(atlas: Mapping[str, Any], box: Sequence[int]) -> tuple[int, int, int, int] | None:
    """Where the box's own pixels are in the patch atlas (``GET .../layers/patches``: ``tiles`` by ``"x0,y0,x1,y1"``):
    ``(x, y, w, h)`` in the atlas, or None (no such box, no atlas)."""
    if len(box) != 4 or not atlas.get("atlas"):
        return None
    found = (atlas.get("tiles") or {}).get(",".join(str(int(v)) for v in box))
    if not isinstance(found, (list, tuple)) or len(found) != 4:  # noqa: UP038 - the plugin's Python may be 3.9
        return None
    x, y, w, h = (int(v) for v in found)
    return (x, y, w, h) if w > 0 and h > 0 else None


def clear_question(view: Mapping[str, Any], words: Words) -> tuple[str, str, str]:
    """The Clear's question as the site asks it: ``(title, body, the button's words)`` from the drafts' counts."""
    drafts = view.get("drafts") or {}

    def counts(draft: str) -> Mapping[str, Any]:
        found = (drafts.get(draft) or {}).get("counts")
        return found if isinstance(found, Mapping) else {}

    pairs = counts("pairs").get("by_kind") or {}
    body = words.t(
        "legend.clear.body",
        s=int(pairs.get("symbol") or 0),
        d=int(pairs.get("description") or 0),
        n=int(counts("tree").get("total") or 0),
    )
    hand = int(counts("pairs").get("hand") or 0) + int(counts("pairs").get("edited") or 0)
    lines = [body]
    if hand:
        lines.append(words.t("legend.clear.hand.pairs", n=hand))
    tree = int(counts("tree").get("hand") or 0) + int(counts("tree").get("edited") or 0)
    if tree:
        lines.append(words.t("legend.clear.hand.tree", n=tree))
    lines.append(words.t("legend.clear.undo"))
    return words.t("legend.clear.dlg_title"), "\n".join(lines), words.t("legend.clear.ok")
