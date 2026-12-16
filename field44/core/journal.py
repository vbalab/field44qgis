# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The journal of a draft's change-sets not yet acknowledged, kept on disk beside the working copy (C5.4's
``geoved_journal``, fork F4: the working copy survives a crash).

:class:`~field44.core.sync.DraftSync` writes it whenever its queue moves (a gesture queued, a reply, a refusal, a
conflict): the rev the queue was built at and every waiting set with its body, its ``Idempotency-Key``, its
before-image and its shapes. QGIS quitting, or crashing, with edits unsent loses nothing: the next time the block is
opened its layer is read fresh and the journal's sets are sent again from that rev, each under its own key (the server
answers a repeat of a set it already took with its first reply), through the rules every set goes by: a draft moved
elsewhere meanwhile is a conflict (``GET .../changes?since=``), whose sets of untouched rows are sent again and whose
others are kept as shapes in «Unsaved edits».

One file per draft, ``<draft>.journal.json`` in the block's folder of the map's working folder, written whole and
atomically (a reader never sees half of one), deleted once the queue is empty. Sign-out deletes the working folder,
journals included (F4). Nothing here imports QGIS.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

__all__ = ["FORMAT", "SUFFIX", "FileJournal", "Journal", "Saved", "journal_path", "waiting"]

#: The file's format; a file of another is ignored (and kept, for a person to look at).
FORMAT = "field44-journal/1"
#: A journal's file name suffix.
SUFFIX = ".journal.json"


class Saved(NamedTuple):
    """What a journal holds: the rev its first set goes at, and the sets (each a JSON object, ``DraftSync``'s)."""

    rev: int
    sets: Sequence[Mapping[str, Any]]


class Journal:
    """Where a draft's waiting sets are kept (:class:`FileJournal`; nothing at all in a test that needs none)."""

    def save(self, saved: Saved) -> None:
        """Keep ``saved`` (no set: forget the journal)."""

    def load(self) -> Saved | None:
        """What was kept, or None."""
        return None


class FileJournal(Journal):
    """A journal in one JSON file (the module docstring).

    Args:
        path: The file (``<map folder>/<block>/<draft>.journal.json``).
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def save(self, saved: Saved) -> None:
        """See :meth:`Journal.save` (atomic: the file is replaced whole)."""
        if not saved.sets:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        body = {"format": FORMAT, "rev": int(saved.rev), "sets": [dict(s) for s in saved.sets]}
        part = self.path.with_name(self.path.name + ".part")
        part.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        os.replace(part, self.path)

    def load(self) -> Saved | None:
        """See :meth:`Journal.load`: None for no file, or one this plugin cannot read (left in place)."""
        try:
            body = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(body, dict) or body.get("format") != FORMAT or not isinstance(body.get("sets"), list):
            return None
        sets = [s for s in body["sets"] if isinstance(s, dict)]
        return Saved(int(body.get("rev") or 0), sets) if sets else None


def journal_path(map_dir: Path, block: str, draft: str) -> Path:
    """The journal file of ``block``'s ``draft`` in the map's working folder."""
    return map_dir / block / f"{draft}{SUFFIX}"


def waiting(map_dir: Path) -> dict[str, int]:
    """Per block, how many sets wait in the map's journals (a map opened again says so)."""
    out: dict[str, int] = {}
    if not map_dir.is_dir():
        return out
    for path in sorted(map_dir.glob(f"*/*{SUFFIX}")):
        found = FileJournal(path).load()
        if found is not None:
            out[path.parent.name] = out.get(path.parent.name, 0) + len(found.sets)
    return out
