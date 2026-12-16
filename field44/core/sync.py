# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""One draft's working copy kept in step with the server (C5.4's ``DraftSync``): change-sets sent one at a time, in
order, each at the rev the one before returned; the replies written into the local copy; a refusal, a conflict, a
lock and an outage each handled the one way the plan gives.

**Always: working copy = the server's rows at a known rev + the change-sets not yet acknowledged.** A gesture is
written locally at once (QGIS's edit buffer, committed to the working copy) and queued here with its before-image
(:class:`Before`: each row it touched as it was, and the temporary ids of what it added) and its shapes (the features
as the person left them). Then:

| state | means | leaves by |
|---|---|---|
| ``synced`` | the local copy is the server's at :attr:`DraftSync.rev` | a gesture |
| ``pending`` | change-sets queued or in flight (:attr:`DraftSync.waiting`) | each reply; a refusal |
| ``refused`` | the server refused a set: it and every set queued after it are put back from their before-images, newest first | at once, to synced |
| ``conflict`` | 409 ``draft_changed``: the draft moved elsewhere | ``GET .../changes?since=`` (else the draft's layers read whole); the sets that touch no row the other side changed are sent again at the new rev; the others' shapes go to the scratch layer and their rows back to the server's |
| ``locked`` | a Run holds the draft (409 ``run_in_progress``, the view's ``locked``) | the queue waits; the editor is off; back when the job ends |
| ``offline`` | no answer | the same set again under the same ``Idempotency-Key`` (the server answers a repeat once); at :data:`MAX_WAITING` waiting the editor stops taking gestures |

**The journal** (``core.journal``, fork F4): every move of the queue is written to disk with the rev the queue goes
at, so a QGIS that quits or crashes with sets unsent loses none: :meth:`DraftSync.resume` queues them again the next
time the draft's editor opens (its layer read fresh), from that rev and under their own keys, through the rules above (a
draft moved meanwhile is a conflict).

Undo and Redo go through the same queue (``.../undo?reply=features&frame=plane``): the server's history is the only
one (C5.5). A reply's ``features`` are written into the local copy: per layer of the draft's rows ``{upsert, delete}``
(an add's rows under their server ids, the gesture's temporary features dropped), ``{reload: true}`` read again.

The network calls run where :class:`DraftSync`'s ``run`` puts them (a QGIS task; the tests call them in line); every
other method runs on the main thread. Nothing here imports QGIS.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Mapping, Sequence
from typing import Any, NamedTuple

from ..geoved_client import ApiError, Client, TransportError, new_key
from .edits import touched_ids
from .journal import Journal, Saved

__all__ = [
    "CONFLICT",
    "LOCKED",
    "MAX_WAITING",
    "OFFLINE",
    "PENDING",
    "REFUSED",
    "SYNCED",
    "Before",
    "DraftSync",
    "LocalCopy",
    "MemoryCopy",
    "Pending",
]

SYNCED, PENDING, REFUSED, CONFLICT, LOCKED, OFFLINE = "synced", "pending", "refused", "conflict", "locked", "offline"
#: How many sets may wait while the server does not answer before the editor stops taking gestures.
MAX_WAITING = 20
#: The codes that say a Run holds the draft.
_LOCK_CODES = ("run_in_progress", "draft_locked")
#: The statuses that say the server is not there now (an outage, a restart).
_GONE = (502, 503, 504)


class Before(NamedTuple):
    """A gesture's before-image: each row it touched as it was (a GeoJSON feature with its server id, None for a row
    that was not there), per layer, and the temporary ids of the features it added."""

    rows: Mapping[str, Mapping[int, Mapping[str, Any] | None]] = {}
    tmps: Sequence[str] = ()


class Pending(NamedTuple):
    """One change-set (or an Undo, a Redo) not yet acknowledged.

    Attributes:
        kind: ``changes``, ``undo`` or ``redo``.
        changes: The entries (``changes`` only).
        before: Its before-image.
        shapes: The features as the person left them (the scratch layer keeps them when the set cannot be sent).
        key: Its ``Idempotency-Key`` (the same on every retry of this body).
        touches: The server ids its entries name.
    """

    kind: str
    changes: Sequence[Mapping[str, Any]] = ()
    before: Before = Before()
    shapes: Sequence[Mapping[str, Any]] = ()
    key: str = ""
    touches: frozenset[int] = frozenset()

    def to_json(self) -> dict[str, Any]:
        """The set as the journal keeps it (row ids as text: JSON's keys)."""
        rows = {n: {str(sid): row for sid, row in r.items()} for n, r in self.before.rows.items()}
        return {
            "kind": self.kind,
            "changes": list(self.changes),
            "before": {"rows": rows, "tmps": list(self.before.tmps)},
            "shapes": list(self.shapes),
            "key": self.key,
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> Pending:
        """A set the journal kept (:meth:`to_json`).

        Raises:
            ValueError: Not one.
        """
        kind = str(data.get("kind"))
        if kind not in ("changes", "undo", "redo") or not isinstance(data.get("key"), str):
            raise ValueError(f"not a journal's set: {kind!r}")
        before = data.get("before") or {}
        rows = {
            str(n): {int(sid): row for sid, row in (r or {}).items()} for n, r in (before.get("rows") or {}).items()
        }
        changes = list(data.get("changes") or ())
        return cls(
            kind,
            changes,
            Before(rows, [str(t) for t in before.get("tmps") or ()]),
            tuple(data.get("shapes") or ()),
            str(data["key"]),
            touched_ids(changes),
        )


class LocalCopy:
    """What :class:`DraftSync` asks of the working copy (``editing.layer.LayerCopy`` in QGIS; a dict in the tests)."""

    def apply(self, features: Mapping[str, Any], *, tmps: Sequence[str] = ()) -> None:
        """Write a reply's ``features`` (per layer ``{upsert, delete}`` or ``{reload: true}``), dropping the local
        features added under ``tmps`` (their rows arrive in ``upsert``)."""
        raise NotImplementedError

    def restore(self, before: Before) -> None:
        """Put the rows of ``before`` back as they were and drop its ``tmps``' features."""
        raise NotImplementedError

    def replace(self, layer: str, collection: Mapping[str, Any]) -> None:
        """The layer read whole again (a FeatureCollection in the plane)."""
        raise NotImplementedError

    def row(self, layer: str, sid: int) -> Mapping[str, Any] | None:
        """The local copy's row ``sid`` of ``layer`` (a GeoJSON feature), or None."""
        raise NotImplementedError

    def keep(self, shapes: Sequence[Mapping[str, Any]]) -> None:
        """Keep shapes that could not be sent in the scratch layer «Unsaved edits» (nothing drawn is lost silently)."""
        raise NotImplementedError


class MemoryCopy(LocalCopy):
    """A working copy in memory: ``rows[layer][id]`` (GeoJSON features) and ``tmp[tmp]`` (local features not yet the
    server's); the derived layers a reply says to read again are noted in ``reloads``, the scratch layer is ``kept``.
    The server's tests drive the editors' logic on it; the plugin uses it for nothing QGIS shows."""

    def __init__(self, rows: Mapping[str, Mapping[int, Mapping[str, Any]]] | None = None) -> None:
        self.rows: dict[str, dict[int, Mapping[str, Any]]] = {n: dict(r) for n, r in (rows or {}).items()}
        self.tmp: dict[str, Mapping[str, Any]] = {}
        self.kept: list[Mapping[str, Any]] = []
        self.reloads: list[str] = []

    def apply(self, features: Mapping[str, Any], *, tmps: Sequence[str] = ()) -> None:
        """See :meth:`LocalCopy.apply`."""
        for t in tmps:
            self.tmp.pop(t, None)
        for name, layer in features.items():
            if not isinstance(layer, Mapping):
                continue
            if layer.get("reload"):
                self.reloads.append(name)
                continue
            rows = self.rows.setdefault(name, {})
            for f in layer.get("upsert") or ():
                rows[int(f["id"])] = f
            for sid in layer.get("delete") or ():
                rows.pop(int(sid), None)

    def restore(self, before: Before) -> None:
        """See :meth:`LocalCopy.restore`."""
        for t in before.tmps:
            self.tmp.pop(t, None)
        for name, rows in before.rows.items():
            mine = self.rows.setdefault(name, {})
            for sid, was in rows.items():
                if was is None:
                    mine.pop(sid, None)
                else:
                    mine[sid] = was

    def replace(self, layer: str, collection: Mapping[str, Any]) -> None:
        """See :meth:`LocalCopy.replace`."""
        self.rows[layer] = {int(f["id"]): f for f in collection.get("features") or () if isinstance(f.get("id"), int)}

    def row(self, layer: str, sid: int) -> Mapping[str, Any] | None:
        """See :meth:`LocalCopy.row`."""
        return self.rows.get(layer, {}).get(sid)

    def keep(self, shapes: Sequence[Mapping[str, Any]]) -> None:
        """See :meth:`LocalCopy.keep`."""
        self.kept.extend(shapes)


def _same(a: Mapping[str, Any] | None, b: Mapping[str, Any] | None) -> bool:
    """Two features hold the same row (geometry and properties; ``role`` is the server's styling of them)."""
    if a is None or b is None:
        return a is b
    props_a = {k: v for k, v in (a.get("properties") or {}).items() if k != "role"}
    props_b = {k: v for k, v in (b.get("properties") or {}).items() if k != "role"}
    return a.get("geometry") == b.get("geometry") and props_a == props_b


class DraftSync:
    """One draft's sync (the module docstring).

    Args:
        api: The signed-in client.
        map_id: The map.
        block: The block.
        draft: The draft.
        rows_layers: The feature layers of the draft's rows (the ones a reply upserts).
        rev: The rev the local copy was read at.
        local: The working copy.
        run: ``run(fn, done, failed)``: ``fn()`` off the main thread, its result to ``done`` or its exception to
            ``failed`` on the main thread.
        read: ``read(layer)``: the layer read whole in the plane (called inside ``fn``s).
        changed: Called on the main thread after every move of :attr:`state`, :attr:`waiting` or :attr:`rev`.
        refused: Called with the error of a refused set (the editor says it).
        retry: ``retry(callback)``: call back later (offline): a timer in QGIS.
        journal: Where the waiting sets are kept on disk (``core.journal``), or None.
        answered: Called on the main thread with each reply once its rows are written (an editor reads what else it
            carries: a review op's entries, the tree's facts, in ``extra``).
    """

    def __init__(
        self,
        api: Client,
        map_id: str,
        block: str,
        draft: str,
        rows_layers: Sequence[str],
        rev: int,
        local: LocalCopy,
        *,
        run: Callable[[Callable[[], Any], Callable[[Any], None], Callable[[BaseException], None]], None],
        read: Callable[[str], Mapping[str, Any]],
        changed: Callable[[], None] = lambda: None,
        refused: Callable[[BaseException], None] = lambda _e: None,
        retry: Callable[[Callable[[], None]], None] = lambda _c: None,
        journal: Journal | None = None,
        answered: Callable[[Mapping[str, Any]], None] = lambda _r: None,
    ) -> None:
        self.api, self.map_id, self.block, self.draft = api, map_id, block, draft
        self._answered = answered
        self.journal = journal
        self.rows_layers = tuple(rows_layers)
        self.rev = int(rev)
        self.local = local
        self._run, self._read = run, read
        self._changed, self._refused, self._retry = changed, refused, retry
        self.queue: deque[Pending] = deque()
        self.in_flight = False
        self.state = SYNCED
        self.locked = False
        self.last_error: BaseException | None = None
        self.can_undo = False
        self.can_redo = False

    # ---- what the editor asks -----------------------------------------------------------------------------------

    @property
    def waiting(self) -> int:
        """How many sets are not acknowledged yet."""
        return len(self.queue)

    @property
    def accepting(self) -> bool:
        """The editor may take a gesture (not locked, and not :data:`MAX_WAITING` waiting)."""
        return not self.locked and self.waiting < MAX_WAITING

    @property
    def idle(self) -> bool:
        """Nothing waits and nothing is in flight."""
        return not self.queue and not self.in_flight

    def submit(
        self,
        changes: Sequence[Mapping[str, Any]],
        *,
        before: Before = Before(),
        shapes: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        """Queue one gesture's change-set (already written locally)."""
        if not changes:
            return
        changes = list(changes)
        self.queue.append(
            Pending("changes", changes, before, tuple(shapes), new_key(), touched_ids(changes)),
        )
        self._persist()
        self._pump()

    def undo(self, *, redo: bool = False) -> None:
        """Undo (or Redo) the draft's last entry on the server; the reply's features written locally."""
        self.queue.append(Pending("redo" if redo else "undo", key=new_key()))
        self._persist()
        self._pump()

    def resume(self) -> int:
        """Queue again what the journal kept from an earlier session (the module docstring), from the rev it was built
        at; how many sets. A set the journal holds that this plugin cannot read is dropped (logged by the caller)."""
        saved = None if self.journal is None else self.journal.load()
        if saved is None or not self.idle:
            return 0
        sets: list[Pending] = []
        for data in saved.sets:
            try:
                sets.append(Pending.from_json(data))
            except (ValueError, TypeError, AttributeError):
                continue
        if not sets:
            self._persist()
            return 0
        self.rev = int(saved.rev)
        self.queue.extend(sets)
        self._persist()
        self._set(PENDING)
        self._pump()
        return len(sets)

    def set_locked(self, locked: bool) -> None:
        """A Run holds the draft (the queue waits), or it ended (the queue goes on)."""
        if locked == self.locked:
            return
        self.locked = locked
        self._set(LOCKED if locked else (PENDING if self.queue else SYNCED))
        self._pump()

    def resync(self, *, done: Callable[[], None] | None = None) -> None:
        """Bring the local copy to the server's head (the draft moved elsewhere: a Run, the website): its rows since
        :attr:`rev`, else the layers read whole. Only when nothing is waiting (a set in flight meets the move
        itself)."""
        if not self.idle:
            return
        self.in_flight = True
        self._run(lambda: self._fetch_since(self.rev), lambda got: self._synced(got, done), self._resync_failed)

    # ---- the queue ------------------------------------------------------------------------------------------------

    def _set(self, state: str) -> None:
        self.state = state
        self._changed()

    def _persist(self) -> None:
        """Write the queue to the journal (the module docstring): the rev its first set goes at, every set."""
        if self.journal is not None:
            self.journal.save(Saved(self.rev, [p.to_json() for p in self.queue]))

    def _pump(self) -> None:
        if self.in_flight or self.locked or not self.queue:
            if not self.in_flight and not self.queue and not self.locked and self.state == PENDING:
                self._set(SYNCED)
            return
        pending, rev = self.queue[0], self.rev
        self.in_flight = True
        if self.state != OFFLINE:
            self._set(PENDING)
        self._run(lambda: self._send(pending, rev), self._acked, self._failed)

    def _send(self, pending: Pending, rev: int) -> Any:  # noqa: ANN401 - a reply
        """The call (off the main thread)."""
        path = (self.map_id, self.block, self.draft)
        if pending.kind == "changes":
            body = {"rev": rev, "frame": "plane", "changes": list(pending.changes)}
            return self.api.drafts_changes(*path, json=body, idempotency_key=pending.key)
        call = self.api.drafts_redo if pending.kind == "redo" else self.api.drafts_undo
        return call(*path, json={"rev": rev}, query={"reply": "features", "frame": "plane"})

    def _acked(self, reply: Mapping[str, Any]) -> None:
        self.in_flight = False
        pending = self.queue.popleft() if self.queue else Pending("changes")
        self.rev = int(reply.get("rev", self.rev))
        self._persist()
        self.can_undo = bool(reply.get("can_undo"))
        self.can_redo = bool(reply.get("can_redo"))
        features = reply.get("features") or {}
        reload = [n for n in self.rows_layers if (features.get(n) or {}).get("reload") is True]
        self.local.apply(features, tmps=pending.before.tmps)
        self.last_error = None
        self._answered(reply)
        if reload:  # a change too large to carry: those layers read whole before the next set goes
            self.in_flight = True
            self._run(lambda: {n: self._read(n) for n in reload}, self._reloaded, self._resync_failed)
            return
        self._set(PENDING if self.queue else SYNCED)
        self._pump()

    def _reloaded(self, collections: Mapping[str, Mapping[str, Any]]) -> None:
        self.in_flight = False
        for name, collection in collections.items():
            self.local.replace(name, collection)
        self._set(PENDING if self.queue else SYNCED)
        self._pump()

    def _failed(self, error: BaseException) -> None:
        self.in_flight = False
        self.last_error = error
        if isinstance(error, TransportError) or (isinstance(error, ApiError) and error.status in _GONE):
            self._set(OFFLINE)  # the same set again later, under the same key
            self._retry(self._pump)
            return
        if isinstance(error, ApiError) and error.code == "draft_changed":
            self._set(CONFLICT)
            self.in_flight = True
            self._run(lambda: self._fetch_since(self.rev), self._conflict, self._resync_failed)
            return
        self._put_back(list(self.queue))
        self.queue.clear()
        self._persist()
        if isinstance(error, ApiError) and error.code in _LOCK_CODES:
            self.locked = True
            self._set(LOCKED)
        else:
            self._set(REFUSED)
            self._set(SYNCED)
        self._refused(error)

    def _put_back(self, sets: Sequence[Pending]) -> None:
        """Every set's before-image, newest first: the local copy as it was before the oldest of them."""
        for pending in reversed(sets):
            self.local.restore(pending.before)

    # ---- the draft moved elsewhere --------------------------------------------------------------------------------

    def _fetch_since(self, rev: int) -> tuple[Mapping[str, Any], dict[str, Mapping[str, Any]] | None]:
        """``GET .../changes?since=`` and, when it says ``reload``, the draft's layers read whole (off the main
        thread)."""
        since = self.api.drafts_since(self.map_id, self.block, self.draft, query={"since": rev, "frame": "plane"})
        if since.get("reload"):
            return since, {n: self._read(n) for n in self.rows_layers}
        return since, None

    def _touched(self, since: Mapping[str, Any], whole: Mapping[str, Mapping[str, Any]] | None) -> frozenset[int]:
        """The rows the other side changed: the ids its rows answer names, else (read whole) the rows a waiting set
        names that are no longer what its before-image holds."""
        if whole is None:
            out: set[int] = set()
            for name in self.rows_layers:
                layer = (since.get("features") or {}).get(name) or {}
                out.update(int(f["id"]) for f in layer.get("upsert") or () if isinstance(f.get("id"), int))
                out.update(int(i) for i in layer.get("delete") or ())
            return frozenset(out)
        now: dict[int, Mapping[str, Any]] = {}
        for collection in whole.values():
            for f in collection.get("features") or ():
                if isinstance(f.get("id"), int):
                    now[int(f["id"])] = f
        moved: set[int] = set()
        for pending in self.queue:
            for rows in pending.before.rows.values():
                for sid, was in rows.items():
                    if not _same(now.get(sid), was):
                        moved.add(sid)
        return frozenset(moved)

    def _bring(self, since: Mapping[str, Any], whole: Mapping[str, Mapping[str, Any]] | None) -> None:
        self.rev = int(since.get("rev", self.rev))
        if whole is not None:
            for name, collection in whole.items():
                self.local.replace(name, collection)
        elif since.get("features"):
            self.local.apply(since["features"])

    def _conflict(self, got: tuple[Mapping[str, Any], dict[str, Mapping[str, Any]] | None]) -> None:
        """Fork F7's default (the module docstring's ``conflict`` row)."""
        self.in_flight = False
        since, whole = got
        touched = self._touched(since, whole)
        waiting = list(self.queue)
        self.queue.clear()
        dropped = [p for p in waiting if p.kind != "changes" or p.touches & touched]
        kept = [p for p in waiting if p not in dropped]
        if whole is None:
            self._put_back(dropped)  # their rows back as they were: the other side's change lands on them next
        self._bring(since, whole)
        for p in dropped:
            if p.shapes:
                self.local.keep(p.shapes)
        for p in kept:  # a new key: the same body at another rev is another request
            self.queue.append(p._replace(key=new_key()))
        self._persist()
        self._set(PENDING if self.queue else SYNCED)
        self._pump()

    def _synced(self, got: tuple[Mapping[str, Any], dict[str, Mapping[str, Any]] | None], done: Any) -> None:  # noqa: ANN401
        self.in_flight = False
        since, whole = got
        self._bring(since, whole)
        self._set(PENDING if self.queue else SYNCED)
        if done is not None:
            done()
        self._pump()

    def _resync_failed(self, error: BaseException) -> None:
        self.in_flight = False
        self.last_error = error
        if isinstance(error, TransportError):
            self._set(OFFLINE)
            self._retry(self._pump)
            return
        self._refused(error)
        self._set(PENDING if self.queue else SYNCED)
        self._pump()
