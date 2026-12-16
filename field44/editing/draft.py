# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""One draft edited from QGIS (C5.4, C5.5): what every editor shares, and the editor of a draft whose edits are ops
alone (:class:`OpsEditor`: the map frame's areas on its raster mask, the polygon classes' list actions).

A :class:`DraftEditor` holds the draft's sync (``core.sync.DraftSync``: one queue, the server's history the only one,
the journal on disk), runs its calls as QGIS tasks, says a refusal in the server's words, locks while a Run feeds the
draft (the view's ``locked``, or a live job of a feeding step), reads what moved elsewhere (``changes?since=``), and
tells the map session when the draft moved (:attr:`DraftEditor.replied`): the block's derived layers (the map frame's
outline, the polygons' areas) are read again then. A dry run (``?dry_run=1``) asks the server whether a change would
go, writing nothing (the polygons' Merge is enabled by it: the plugin has no copy of the rule).

:class:`OpsEditor` keeps no working copy: its layers stay the session's read-only ones, and each reply only says the
draft moved. ``editing.editor.LayerEditor`` adds the working copy QGIS edits natively.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from qgis.PyQt.QtCore import QObject, QTimer, pyqtSignal

from ..core import features as feats
from ..core.errors import describe
from ..core.journal import FileJournal, journal_path
from ..core.sync import LOCKED, Before, DraftSync, LocalCopy
from ..core.words import Words
from ..geoved_client import Client
from ..log import Log
from ..net.tasks import TaskRegistry

__all__ = ["RETRY_MS", "DraftEditor", "OpsEditor"]

#: How long an editor waits before sending again when the server did not answer, ms.
RETRY_MS = 5000


class _Derived(LocalCopy):
    """The local copy of an editor without a working copy: nothing to write; what could not be sent is kept aside."""

    def __init__(self, kept: Callable[[Sequence[Mapping[str, Any]]], None]) -> None:
        self._kept = kept

    def apply(self, features: Mapping[str, Any], *, tmps: Sequence[str] = ()) -> None:
        """Nothing local: the session reads the derived layers again (``replied``)."""

    def restore(self, before: Before) -> None:
        """Nothing was written locally."""

    def replace(self, layer: str, collection: Mapping[str, Any]) -> None:
        """No rows layer."""

    def row(self, layer: str, sid: int) -> Mapping[str, Any] | None:
        """No rows layer."""
        return None

    def keep(self, shapes: Sequence[Mapping[str, Any]]) -> None:
        """Shapes that could not be sent, to «Unsaved edits»."""
        self._kept(shapes)


class DraftEditor(QObject):
    """What every editor of a draft shares (the module docstring).

    Args:
        api: The signed-in client.
        tasks: Where the work runs.
        log: The log.
        words: The words of now.
        map_id: The map.
        block: The block.
        draft: The draft's id.
        draft_entry: Its catalogue entry (its ops' schemas, its told rules).
        feeding: The block's steps whose Runs feed the draft (a live job of one locks it).
        work_dir: The map's working folder (the journal's place).
        page: The features page size (a layer read again).
        name: The editor's name in the session (its layer's, else its draft's).
        kept: Keeps shapes that could not be sent (the session's «Unsaved edits»).
    """

    #: The rows or the sync state moved (the editor's widgets redraw).
    changed = pyqtSignal()
    #: A line for the person: why a gesture was put back, a refusal's words.
    said = pyqtSignal(str)
    #: The draft moved (a reply, an Undo, a resync): the session reads the block's derived layers again.
    replied = pyqtSignal()
    #: A reply of the server's, its rows written (a widget reads its ``extra``: a review op's entries, the tree's facts).
    answered = pyqtSignal(object)

    def __init__(
        self,
        *,
        api: Client,
        tasks: TaskRegistry,
        log: Log,
        words: Callable[[], Words],
        map_id: str,
        block: str,
        draft: str,
        draft_entry: Mapping[str, Any] | None,
        feeding: Sequence[str],
        work_dir: Path,
        page: int,
        name: str,
        kept: Callable[[Sequence[Mapping[str, Any]]], None],
    ) -> None:
        super().__init__()
        self.page = page
        self.api, self.tasks, self.log, self.words = api, tasks, log, words
        self.map_id, self.block, self.draft = map_id, block, draft
        self.draft_entry = draft_entry
        self.feeding = tuple(feeding)
        self.work_dir, self.name = work_dir, name
        self._kept = kept
        self.layer: Any = None
        self.path: Path | None = None
        self.sync: DraftSync | None = None
        #: A refusal's own key -> the word an editor says instead (the borders': "use Slice" for a drawn line).
        self.refusals: dict[str, str] = {}
        self.closed = False
        self._seen_rev: int | None = None

    # ---- the sync ---------------------------------------------------------------------------------------------------

    def _make_sync(self, rev: int, local: LocalCopy, rows_layers: Sequence[str]) -> DraftSync:
        self.sync = DraftSync(
            self.api, self.map_id, self.block, self.draft, list(rows_layers), rev, local,
            run=self._run, read=self._read, changed=self._sync_changed, refused=self._refused, retry=self._retry,
            journal=FileJournal(journal_path(self.work_dir, self.block, self.draft)), answered=self._answered,
        )  # fmt: skip
        self._seen_rev = int(rev)
        return self.sync

    def _resume(self) -> None:
        """Send what an earlier session left unsent (the journal), from its rev."""
        if self.sync is None:
            return
        resumed = self.sync.resume()
        if resumed:
            self.log.info(f"{self.block}/{self.name}: {resumed} unsent change-set(s) of an earlier session sent again")

    def _run(self, fn: Callable[[], Any], done: Callable[[Any], None], failed: Callable[[BaseException], None]) -> None:
        def guarded(result: Any) -> None:  # noqa: ANN401 - fn's
            if not self.closed:
                done(result)

        def failing(error: BaseException) -> None:
            if not self.closed:
                failed(error)

        self.tasks.start(f"field44: save {self.block}", lambda _t: fn(), done=guarded, failed=failing, hidden=True)

    def _read(self, layer: str) -> dict[str, Any]:
        return feats.read_layer(self.api, self.map_id, self.block, layer, page=self.page)

    def _answered(self, reply: Mapping[str, Any]) -> None:
        if not self.closed:
            self.answered.emit(reply)

    def layers(self) -> list[Any]:
        """The QGIS layers the editor holds in the project (its working copies; none for an editor of ops)."""
        return []

    def paths(self) -> list[Path]:
        """The files of its working copies (deleted when the block closes)."""
        return []

    def _retry(self, callback: Callable[[], None]) -> None:
        QTimer.singleShot(RETRY_MS, lambda: None if self.closed else callback())

    def _failed(self, error: BaseException) -> None:
        self.log.warning(f"{self.block}/{self.name}: {error}")
        self._say_error(error)

    def _refused(self, error: BaseException) -> None:
        self._say_error(error)
        self.changed.emit()

    def _say_error(self, error: BaseException) -> None:
        said = describe(error, self.words())
        self.said.emit("\n".join(x for x in (said.headline, said.detail) if x))

    def _sync_changed(self) -> None:
        sync = self.sync
        if sync is not None and sync.idle:
            self._history()
        if sync is not None and sync.rev != self._seen_rev:
            self._seen_rev = sync.rev
            self.replied.emit()
        self.changed.emit()

    # ---- what the widgets ask ---------------------------------------------------------------------------------------

    def decide(self, changes: Sequence[Mapping[str, Any]]) -> bool:
        """Send ``changes`` (op entries) as one change-set; False when the editor takes nothing now (locked, or too
        many waiting)."""
        if self.sync is None or not self.sync.accepting:
            self.said.emit(
                self.words().t("plugin.sync.locked" if self.sync and self.sync.locked else "plugin.sync.wait")
            )
            return False
        self.sync.submit(list(changes))
        return True

    def dry(self, changes: Sequence[Mapping[str, Any]], done: Callable[[BaseException | None], None]) -> None:
        """Ask the server whether ``changes`` would go now (``?dry_run=1``: nothing written): ``done(None)`` when it
        would, ``done(error)`` with its refusal otherwise (a network failure too)."""
        sync = self.sync
        if sync is None:
            return
        api, path, rev = self.api, (self.map_id, self.block, self.draft), sync.rev
        body = {"rev": rev, "frame": "plane", "changes": list(changes)}

        def run(_task: Any) -> None:  # noqa: ANN401 - a QgsTask
            api.drafts_changes(*path, json=body, query={"dry_run": "1"})

        def ok(_result: Any) -> None:  # noqa: ANN401
            if not self.closed:
                done(None)

        def refused(error: BaseException) -> None:
            if not self.closed:
                done(error)

        self.tasks.start(f"field44: check {self.block}", run, done=ok, failed=refused, hidden=True)

    def undo(self, *, redo: bool = False) -> None:
        """The server's Undo (or Redo) of the draft."""
        if self.sync is None:
            return
        if self.sync.locked:
            self.said.emit(self.words().t("plugin.sync.locked"))
            return
        self.sync.undo(redo=redo)

    def confirm_view(self, view: Mapping[str, Any]) -> dict[str, Any]:
        """``view`` with the draft at the rev the editor holds (a ✓ Confirm right after a reply)."""
        out = dict(view)
        drafts = {k: dict(v or {}) for k, v in (view.get("drafts") or {}).items()}
        if self.sync is not None and self.draft in drafts:
            drafts[self.draft]["rev"] = self.sync.rev
        out["drafts"] = drafts
        return out

    def line(self) -> str:
        """The sync line (C5.4's "shown" column)."""
        sync = self.sync
        if sync is None:
            return self.words().t("plugin.sync.loading")
        if sync.state == LOCKED:
            return self.words().t("plugin.sync.locked")
        if sync.state == "offline":
            return self.words().t("plugin.sync.offline", n=sync.waiting)
        if sync.waiting:
            return self.words().t("plugin.sync.saving", n=sync.waiting)
        return self.words().t("plugin.sync.saved")

    @property
    def editable(self) -> bool:
        """The editor takes a gesture now."""
        return self.sync is not None and self.sync.accepting and not self.closed

    # ---- the view (the poll) ----------------------------------------------------------------------------------------

    def on_view(self, view: Mapping[str, Any]) -> None:
        """The block's newest view: lock or unlock, read what moved elsewhere, take the history's buttons."""
        sync = self.sync
        if sync is None:
            return
        draft = (view.get("drafts") or {}).get(self.draft) or {}
        live = any(
            ((s or {}).get("job") or {}).get("state") in ("queued", "running")
            for s in view.get("steps") or ()
            if (s or {}).get("id") in self.feeding
        )
        locked = bool(draft.get("locked")) or live
        if locked != sync.locked:
            sync.set_locked(locked)
            self._lock(locked)
        rev = int(draft.get("rev") or 0)
        if not locked and sync.idle and rev > sync.rev:
            sync.resync(done=self._history)
        elif sync.idle and rev == sync.rev:
            can = (bool(draft.get("can_undo")), bool(draft.get("can_redo")))
            if can != (sync.can_undo, sync.can_redo):
                sync.can_undo, sync.can_redo = can
                self._history()
        self.changed.emit()

    def _lock(self, locked: bool) -> None:
        """A Run took the draft (or gave it back): an editor with a layer turns its editing off (on)."""

    def _history(self) -> None:
        """The server's history moved (its Undo and Redo): an editor with a layer rebuilds its proxies."""

    # ---- opening and closing ----------------------------------------------------------------------------------------

    def start(self, view: Mapping[str, Any], *, done: Callable[[DraftEditor], None] | None = None) -> None:
        """Open the editor at the draft's rev in ``view`` (an editor with a layer reads it first)."""
        rev = int(((view.get("drafts") or {}).get(self.draft) or {}).get("rev") or 0)
        self._make_sync(rev, _Derived(self._kept), ())
        self.on_view(view)
        self._resume()
        self.changed.emit()
        if done is not None:
            done(self)

    def close(self) -> None:
        """Stop (nothing is lost: what is queued waits in the journal)."""
        self.closed = True


class OpsEditor(DraftEditor):
    """The editor of a draft whose edits are ops alone (the module docstring)."""
