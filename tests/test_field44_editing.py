# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The editors' decisions without QGIS (P5.2): a gesture's entries, the draft's sync (a reply written, a refusal put
back, a conflict resent or kept aside, an outage retried under the same key, a lock), the review lists and decisions,
the readings' walk."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import pytest
from field44.core import classes as cl
from field44.core import readings as rd
from field44.core import review as rv
from field44.core.edits import Added, Gesture, NotAllowed, entries, op_entries, touched_ids
from field44.core.journal import FileJournal, journal_path, waiting
from field44.core.sync import CONFLICT, LOCKED, OFFLINE, SYNCED, Before, DraftSync, MemoryCopy
from field44.geoved_client import ApiError

LINES = {
    "name": "lines",
    "edits": {
        "draft": "lines",
        "add": {"op": "add", "geometry": ["points"]},
        "geometry": {"op": "set", "geometry": ["points"], "id": "id"},
        "properties": {},
        "delete": {"op": "reject", "ids": "ids"},
    },
}
READINGS = {
    "name": "readings",
    "edits": {
        "draft": "readings",
        "add": {"op": "add", "geometry": ["x", "y"], "props": {"azimuth_deg": "azimuth_deg", "dip_deg": "dip_deg"}},
        "geometry": {"op": "set", "geometry": ["x", "y"], "id": "id"},
        "properties": {"azimuth_deg": {}, "dip_deg": {}, "reviewed": {}},
        "delete": {"op": "delete", "ids": "ids"},
    },
}
DRAFT = {
    "ops": {"accept": {"properties": {"ids": {"maxItems": 1000}}}, "reject": {"properties": {"ids": {"maxItems": 2}}}}
}


def _line(*xy: float) -> dict[str, Any]:
    return {"type": "LineString", "coordinates": [[xy[i], xy[i + 1]] for i in range(0, len(xy), 2)]}


def _f(sid: int, geometry: Mapping[str, Any], **props: Any) -> dict[str, Any]:
    return {"type": "Feature", "id": sid, "geometry": dict(geometry), "properties": props}


def test_a_gesture_becomes_the_entries_its_layer_takes() -> None:
    g = Gesture(
        added=[Added("t1", _line(1.004, -2.0, 3.0, -4.006), {"kind": None})],
        geometry={7: _line(0.0, -0.001, 5.0, -5.0)},
        deleted=[9, 3, 4],
    )
    got = entries(LINES, g, draft=DRAFT)
    assert got[0] == {"add": {"layer": "lines", "tmp": "t1", "geometry": _line(1.0, -2.0, 3.0, -4.01)}}
    assert got[1] == {"modify": {"layer": "lines", "id": 7, "geometry": _line(0.0, 0.0, 5.0, -5.0)}}
    assert [e["delete"]["ids"] for e in got[2:]] == [[3, 4], [9]], "cut at the delete op's maxItems"
    with pytest.raises(NotAllowed) as caught:
        entries(LINES, Gesture(properties={7: {"kind": "rejected"}}))
    assert caught.value.key == "plugin.edit.field" and caught.value.values["field"] == "kind"
    with pytest.raises(NotAllowed):
        entries({"name": "nodes", "edits": None}, Gesture(deleted=[1]))
    point = {"type": "Point", "coordinates": [3.0, -4.0]}
    add = entries(READINGS, Gesture(added=[Added("a", point, {"azimuth_deg": 45.0, "dip_deg": None, "x": 1})]))
    assert add == [{"add": {"layer": "readings", "tmp": "a", "geometry": point, "properties": {"azimuth_deg": 45.0}}}]
    assert entries(READINGS, Gesture(properties={5: {"reviewed": True}})) == [
        {"modify": {"layer": "readings", "id": 5, "properties": {"reviewed": True}}}
    ]
    accepts = rv.decision("accept", range(1, 2501), draft=DRAFT)
    assert [len(e["op"]["ids"]) for e in accepts] == [1000, 1000, 500], "2,500 accepts: three entries of ONE set"
    assert touched_ids(accepts + got) == frozenset(range(1, 2501)) | {7, 3, 4, 9}
    assert op_entries("split", id=4, x=1.0, y=-2.0) == [{"op": {"type": "split", "id": 4, "x": 1.0, "y": -2.0}}]


class Copy(MemoryCopy):
    """The memory copy, typed for the tests."""


class Api:
    """The draft's routes, answered from a script: each call pops its next answer (a value, or an exception)."""

    def __init__(self, **script: list[Any]) -> None:
        self.script = script
        self.calls: list[tuple[str, Any, Any]] = []

    def _answer(self, name: str, kw: Mapping[str, Any]) -> Any:  # noqa: ANN401
        self.calls.append((name, kw.get("json"), kw.get("idempotency_key") or kw.get("query")))
        answer = self.script[name].pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer(kw) if callable(answer) else answer

    def __getattr__(self, name: str) -> Callable[..., Any]:
        return lambda *_path, **kw: self._answer(name, kw)


def _sync(
    api: Api, copy: Copy, *, rev: int = 5, reads: Mapping[str, Any] | None = None, journal: Any = None
) -> tuple[DraftSync, list]:
    refused: list[BaseException] = []
    retries: list[Callable[[], None]] = []

    def run(fn: Callable[[], Any], done: Callable[[Any], None], failed: Callable[[BaseException], None]) -> None:
        try:
            result = fn()
        except Exception as err:  # noqa: BLE001 - handed to failed, as a task does
            failed(err)
            return
        done(result)

    sync = DraftSync(api, "m", "faults", "lines", ["lines"], rev, copy, run=run, read=lambda n: (reads or {})[n],
                     refused=refused.append, retry=retries.append, journal=journal)  # fmt: skip
    sync.retries = retries  # type: ignore[attr-defined]
    return sync, refused


def _reply(rev: int, upsert: Sequence[Any] = (), delete: Sequence[int] = ()) -> dict[str, Any]:
    return {"rev": rev, "can_undo": True, "can_redo": False,
            "features": {"lines": {"upsert": list(upsert), "delete": list(delete)}, "nodes": {"reload": True}}}  # fmt: skip


def test_the_sync_writes_replies_puts_refusals_back_and_retries_an_outage_under_its_key() -> None:
    a = _f(1, _line(0, 0, 1, -1), role="suggestion")
    copy = Copy({"lines": {1: a}})
    made = _f(9, _line(5, -5, 6, -6), role="drawn")
    gone = ApiError(503, "unavailable", "restarting")
    api = Api(drafts_changes=[_reply(6, [made]), gone, _reply(7, [{**a, "properties": {"role": "rejected"}}]),
                              ApiError(400, "bad_change", "no", {"change": 0})])  # fmt: skip
    sync, refused = _sync(api, copy)
    copy.tmp["t1"] = {"geometry": made["geometry"]}  # the gesture is written locally first
    sync.submit([{"add": {"layer": "lines", "tmp": "t1", "geometry": made["geometry"]}}], before=Before({}, ["t1"]))
    assert sync.rev == 6 and copy.rows["lines"][9] == made and copy.tmp == {} and sync.state == SYNCED
    assert copy.reloads == ["nodes"], "a derived layer is read again"
    sync.submit([{"delete": {"layer": "lines", "ids": [1]}}], before=Before({"lines": {1: a}}))
    assert sync.state == OFFLINE and sync.waiting == 1 and len(sync.retries) == 1  # type: ignore[attr-defined]
    sync.retries[0]()  # type: ignore[attr-defined]  # the timer fires: the same body under the same key
    (_, body1, key1), (_, body2, key2) = api.calls[1], api.calls[2]
    assert (
        (body1, key1) == (body2, key2) and sync.rev == 7 and copy.rows["lines"][1]["properties"]["role"] == "rejected"
    )
    moved = _f(9, _line(5, -5, 7, -7), role="drawn")
    copy.rows["lines"][9] = moved
    sync.submit([{"modify": {"layer": "lines", "id": 9, "geometry": moved["geometry"]}}],
                before=Before({"lines": {9: made}}))  # fmt: skip
    assert copy.rows["lines"][9] == made and sync.state == SYNCED, "refused: the shape is put back"
    assert isinstance(refused[0], ApiError) and refused[0].code == "bad_change" and sync.rev == 7


def test_a_conflict_resends_the_untouched_and_keeps_the_rest_aside_and_a_lock_holds_the_queue() -> None:
    a, b = _f(1, _line(0, 0, 1, -1), role="accepted"), _f(2, _line(2, -2, 3, -3), role="accepted")
    copy = Copy({"lines": {1: a, 2: b}})
    theirs = _f(1, _line(0, 0, 9, -9), role="accepted")
    stale = ApiError(409, "draft_changed", "moved", {"rev": 8})
    since = {"rev": 8, "since": 5, "reload": False, "features": {"lines": {"upsert": [theirs], "delete": []}}}
    api = Api(drafts_changes=[stale, _reply(9, [_f(2, _line(2, -2, 4, -4), role="accepted")])],
              drafts_since=[since])  # fmt: skip
    sync, _refused = _sync(api, copy)
    sync.locked = True
    mine_a = _f(1, _line(0, 0, 1, -2), role="accepted")
    mine_b = _f(2, _line(2, -2, 4, -4), role="accepted")
    copy.rows["lines"][1] = mine_a
    sync.submit([{"modify": {"layer": "lines", "id": 1, "geometry": mine_a["geometry"]}}],
                before=Before({"lines": {1: a}}), shapes=[mine_a])  # fmt: skip
    copy.rows["lines"][2] = mine_b
    sync.submit([{"modify": {"layer": "lines", "id": 2, "geometry": mine_b["geometry"]}}],
                before=Before({"lines": {2: b}}), shapes=[mine_b])  # fmt: skip
    assert api.calls == [] and sync.waiting == 2, "locked: nothing is sent"
    sync.set_locked(False)
    assert sync.state == SYNCED and sync.rev == 9
    assert copy.rows["lines"][1] == theirs, "the other side's row wins; mine is kept aside"
    assert copy.kept == [mine_a] and copy.rows["lines"][2]["geometry"] == mine_b["geometry"]
    sent = [c for c in api.calls if c[0] == "drafts_changes"]
    assert sent[1][1]["rev"] == 8 and sent[1][2] != sent[0][2], "resent at the new rev under a new key"
    assert [c[0] for c in api.calls] == ["drafts_changes", "drafts_since", "drafts_changes"]
    assert sent[1][1]["changes"][0]["modify"]["id"] == 2
    held = Api(drafts_changes=[ApiError(409, "run_in_progress", "a Run")])
    locked, refused = _sync(held, Copy({"lines": {1: a}}))
    locked.submit([{"delete": {"layer": "lines", "ids": [1]}}], before=Before({"lines": {1: a}}))
    assert locked.state == LOCKED and locked.locked and refused and locked.local.rows["lines"][1] == a  # type: ignore[attr-defined]
    whole = {"lines": {"features": [theirs, b]}}
    reload = Api(drafts_changes=[stale, _reply(9)], drafts_since=[{"rev": 8, "since": 5, "reload": True}])
    copy2 = Copy({"lines": {1: a, 2: b}})
    sync2, _ = _sync(reload, copy2, reads=whole)
    sync2.submit([{"modify": {"layer": "lines", "id": 1, "geometry": mine_a["geometry"]}}],
                 before=Before({"lines": {1: a}}), shapes=[mine_a])  # fmt: skip
    assert sync2.state == SYNCED and copy2.kept == [mine_a] and copy2.rows["lines"][1] == theirs
    assert [c[0] for c in reload.calls] == ["drafts_changes", "drafts_since"], "read whole: row 1 moved, nothing sent"
    assert sync2.state != CONFLICT


def test_the_journal_keeps_unsent_sets_across_a_quit_and_the_next_open_sends_them(tmp_path: Any) -> None:  # noqa: ANN401
    """Two gestures made while the server does not answer: the journal on disk holds both with their keys and the rev;
    QGIS "quits" (the sync is dropped); the next open reads the layer fresh and sends both again from that rev, under
    the SAME keys, and the journal is gone once they are taken. A journal whose draft moved elsewhere meanwhile goes
    through the conflict's rules: the set of an untouched row is sent, the other kept aside."""
    a, b = _f(1, _line(0, 0, 1, -1), role="accepted"), _f(2, _line(2, -2, 3, -3), role="accepted")
    path = journal_path(tmp_path, "faults", "lines")
    down = ApiError(502, "unavailable", "restarting")
    first = Api(drafts_changes=[down, down])
    sync, _ = _sync(first, Copy({"lines": {1: a, 2: b}}), journal=FileJournal(path))
    mine_a = _f(1, _line(0, 0, 1, -2), role="accepted")
    sync.submit([{"modify": {"layer": "lines", "id": 1, "geometry": mine_a["geometry"]}}],
                before=Before({"lines": {1: a}}), shapes=[mine_a])  # fmt: skip
    sync.submit([{"delete": {"layer": "lines", "ids": [2]}}], before=Before({"lines": {2: b}}))
    assert sync.state == OFFLINE and path.is_file() and waiting(tmp_path) == {"faults": 2}
    keys = [p.key for p in sync.queue]
    del sync  # QGIS quits: nothing of the session is left but the files

    fresh = Copy({"lines": {1: a, 2: b}})  # the layer read again at the next open
    rows = Api(drafts_changes=[_reply(6, [mine_a]), _reply(7, [], [2])])
    again, refused = _sync(rows, fresh, rev=5, journal=FileJournal(path))
    assert again.resume() == 2 and not refused
    sent = [c for c in rows.calls if c[0] == "drafts_changes"]
    assert [c[2] for c in sent] == keys, "each set again under its own key: the server answers a repeat once"
    assert [c[1]["rev"] for c in sent] == [5, 6] and again.rev == 7 and again.state == SYNCED
    assert fresh.rows["lines"] == {1: mine_a} and not path.exists() and waiting(tmp_path) == {}

    sync3, _ = _sync(Api(drafts_changes=[down, down]), Copy({"lines": {1: a, 2: b}}), journal=FileJournal(path))
    sync3.submit([{"modify": {"layer": "lines", "id": 1, "geometry": mine_a["geometry"]}}],
                 before=Before({"lines": {1: a}}), shapes=[mine_a])  # fmt: skip
    mine_b = _f(2, _line(2, -2, 5, -5), role="accepted")
    sync3.submit([{"modify": {"layer": "lines", "id": 2, "geometry": mine_b["geometry"]}}],
                 before=Before({"lines": {2: b}}), shapes=[mine_b])  # fmt: skip
    del sync3
    theirs = _f(1, _line(0, 0, 9, -9), role="accepted")  # the website moved row 1 meanwhile
    since = {"rev": 6, "since": 5, "reload": False, "features": {"lines": {"upsert": [theirs], "delete": []}}}
    moved = Api(drafts_changes=[ApiError(409, "draft_changed", "moved", {"rev": 6}), _reply(7, [mine_b])],
                drafts_since=[since])  # fmt: skip
    copy4 = Copy({"lines": {1: theirs, 2: b}})
    sync4, _ = _sync(moved, copy4, rev=6, journal=FileJournal(path))
    assert sync4.resume() == 2 and sync4.state == SYNCED and sync4.rev == 7
    assert copy4.rows["lines"] == {1: theirs, 2: mine_b} and copy4.kept == [mine_a] and not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"format": "other"}', encoding="utf-8")
    assert FileJournal(path).load() is None and waiting(tmp_path) == {}, "a file of another format is left alone"


def test_the_review_lists_and_the_readings_walk() -> None:
    feats = [
        _f(1, _line(0, 0, 1, 1), role="suggestion", score=0.4),
        _f(2, _line(0, 0, 1, 1), role="reshaped", score=0.9),
        _f(3, _line(0, 0, 1, 1), role="suggestion", score=0.4),
        _f(4, _line(0, 0, 1, 1), role="drawn", at="2026-12-15T10:00:02"),
        _f(5, _line(0, 0, 1, 1), role="accepted", at="2026-12-15T10:00:01"),
        _f(6, _line(0, 0, 1, 1), role="rejected", removed=True),
        _f(7, _line(0, 0, 1, 1), role="junction"),
    ]
    got = rv.lists(feats)
    assert [r.id for r in got.suggestion] == [2, 1, 3] and [r.id for r in got.accepted] == [4, 5]
    assert [r.id for r in got.rejected] == [6] and got.find(7) is None
    assert rv.actions_for(got.accepted[0]) == ("delete",) and rv.actions_for(got.rejected[0]) == (
        "accept_back",
        "wrong",
    )
    assert rv.next_row(got, rv.SUGGESTED, [1]) == 3 and rv.next_row(got, rv.SUGGESTED, [3]) == 1
    assert rv.next_row(got, rv.SUGGESTED, [2, 1, 3]) is None
    assert rv.decision("wrong", [5]) == [{"op": {"type": "reject", "ids": [5]}}]
    assert rv.decision("accept_all", []) == [{"op": {"type": "accept_all"}}]
    points = [_f(i, {"type": "Point", "coordinates": [i, -i]}, reviewed=i in (2, 3), azimuth_deg=10.0 * i)
              for i in (1, 2, 3, 4)]  # fmt: skip
    rows = rd.readings(points)
    assert rd.progress(rows) == (2, 4) and rd.next_unreviewed(rows) == 1 and rd.next_unreviewed(rows, after=1) == 4
    assert rd.next_unreviewed(rows, after=4) == 1
    assert rd.review([4, 1]) == [{"op": {"type": "review", "ids": [1, 4], "reviewed": True}}]
    assert rd.review_all() == [{"op": {"type": "review_all"}}] and rd.new_values(-30.0, 12.345) == {
        "azimuth_deg": 330.0,
        "dip_deg": 12.35,
    }


def test_the_classes_palette_inspector_and_walk_read_the_declared_layers() -> None:
    """The palette is the entries layer by column, then the draft's water; a polygon's candidates arrive as the
    GeoJSON file kept them (JSON text); decisions are op entries cut at the op's maxItems; the walk skips the
    unclassified and the reviewed."""
    entries = [{"id": 7, "properties": {"entry_id": 7, "idx": 1, "color": "#aa0000", "text": "limestone", "index": "J2"}},
               {"id": 3, "properties": {"entry_id": 3, "idx": 0, "color": "#00aa00", "text": "sand", "index": "Q"}}]  # fmt: skip
    got = cl.palette(entries, {"water": {"entry_id": -1, "color": "#0000ff"}})
    assert [e.entry_id for e in got] == [3, 7, -1] and got[2].color == "#0000ff"
    assert [e.entry_id for e in cl.match(got, "j2")] == [7] and len(cl.match(got, " ")) == 3
    rows = cl.areas([
        {"id": 2, "properties": {"assignment": "symbol", "entry_id": 7, "reviewed": True, "top": "[[7, 0.9], [3, 0.1]]"}},
        {"id": 1, "properties": {"assignment": "unclassified", "entry_id": None}},
        {"id": 5, "properties": {"assignment": "none", "entry_id": None, "inherited": True, "parent": 2}},
        {"id": 4, "properties": {"assignment": "symbol", "entry_id": 3, "top": [[3, 0.6]]}},
    ])  # fmt: skip
    assert [a.id for a in rows] == [1, 2, 4, 5] and rows[1].top == ((7, 0.9), (3, 0.1)) and rows[3].parent == 2
    assert cl.counts(rows) == cl.Counts(n=4, assigned=2, none=1, unclassified=1, reviewed=1)
    assert (
        cl.next_unreviewed(rows) == 4
        and cl.next_unreviewed(rows, after=4) == 5
        and cl.next_unreviewed(rows, after=5) == 4
    )
    draft = {"ops": {"assign": {"properties": {"polygon_ids": {"maxItems": 2}}}}}
    assert cl.assign([5, 1, 4], 7, draft=draft) == [{"op": {"type": "assign", "polygon_ids": [1, 4], "entry_id": 7}},
                                                    {"op": {"type": "assign", "polygon_ids": [5], "entry_id": 7}}]  # fmt: skip
    assert cl.assign([1], None) == [{"op": {"type": "assign", "polygon_ids": [1], "entry_id": None}}]
    assert cl.review([2]) == [{"op": {"type": "review", "polygon_ids": [2], "reviewed": True}}]
    assert cl.reset([2]) == [{"op": {"type": "reset", "polygon_ids": [2]}}] and cl.review_all() == [
        {"op": {"type": "review_all"}}
    ]
