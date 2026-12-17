# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The generic panel's model, the sign-in's reading and a layer's pages, over fakes (no server, no QGIS). The same code
over a real server's every block is the server's own test (``mapmaven/tests/clients/test_qgis_plugin.py``)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from field44.core.features import read_layer, write
from field44.core.panel import block_model, coerce, confirm_held, duration, live_line, run_settings
from field44.core.session import WrongClient, connect
from field44.core.words import Words
from field44.geoved_client import ApiError

WORDS = Words(
    "en",
    {
        "en": {
            "kit.stage": "Stage {n}", "kit.run": "▶ Run", "kit.run_again": "↻ Run again", "kit.stop": "Stop",
            "kit.state.ready": "ready", "kit.state.blocked": "blocked", "kit.state.done": "done",
            "kit.status.draft": "draft", "kit.why.needs": "Needs the confirmed {blocks} first.",
            "kit.why.after": "Run {stage} first.", "kit.queue_position": "Queued · #{n}", "kit.ran_in": "Ran in {dur}",
            "kit.confirm.none": "Not confirmed yet.", "kit.confirm.outdated": "Outdated: {blocks} changed since.",
            "kit.code.queued": "Queued", "block.blk": "Block", "block.frame": "Map frame", "confirm.blk": "✓ Confirm",
            "blk.a.title": "Levels", "blk.a.set.t": "threshold", "blk.a.set.mode.fast": "fast",
            "blk.phase.work": "Working on it", "blk.note.older": "From an earlier run ({n}).",
        }
    },
)  # fmt: skip
ENTRY = {"id": "blk", "confirm_empty": True, "features": [{"name": "lines", "geometry": "LineString"}]}


def _view(**over: Any) -> dict[str, Any]:  # noqa: ANN401
    settings = {
        "schema": [
            {"name": "t", "kind": "float", "lo": 0.0, "hi": 1.0, "step": 0.05, "choices": [], "unit": ""},
            {"name": "mode", "kind": "choice", "lo": None, "hi": None, "step": None, "choices": ["fast", "slow"],
             "unit": ""},
            {"name": "px", "kind": "int", "lo": 1, "hi": 50, "step": 1, "choices": [], "unit": "px"},
        ],
        "values": None,
        "defaults": {"t": 0.5, "mode": "fast", "px": 3},
    }  # fmt: skip
    steps = [
        {"id": "a", "label": "1", "kind": "run", "state": "ready", "blocked": None, "settings": settings, "picks": None,
         "job": None, "notes": [{"code": "older", "args": {"n": 2}}], "edits": [], "confirm": False},
        {"id": "b", "label": "2", "kind": "run_edit", "state": "blocked", "settings": {"schema": []},
         "blocked": {"code": "needs_step", "error": "run a", "step": "a"}, "picks": None, "job": None,
         "notes": [], "edits": ["lines"], "confirm": True, "confirm_settings": True},
    ]  # fmt: skip
    view = {
        "block": "blk", "status": {"state": "draft", "needs": []}, "steps": steps,
        "drafts": {"lines": {"rev": 4, "can_undo": True, "can_redo": False, "locked": False}},
        "confirm": {"seq": 1, "outdated": ["frame"], "changed": False}, "inputs": [],
    }  # fmt: skip
    view.update(over)
    return view


def test_the_panel_is_drawn_from_the_declarations_alone() -> None:
    m = block_model(ENTRY, _view(), WORDS)
    a, b = m.steps
    assert (m.title, m.chip_word, a.title, b.title) == ("Block", "draft", "Stage 1 · Levels", "Stage 2")
    assert a.can_run and a.run_label == "▶ Run" and not b.can_run and b.blocked == "Run Stage 1 · Levels first."
    assert [(s.name, s.value, s.kind) for s in a.settings] == [("t", 0.5, "float"), ("mode", "fast", "choice"),
                                                               ("px", 3, "int")]  # fmt: skip
    assert a.settings[1].choices == (("fast", "fast"), ("slow", "slow")) and a.settings[0].label == "threshold"
    assert a.notes == ("From an earlier run (2).",) and b.edit_note and not a.edit_note
    assert m.confirm is not None and m.confirm.step == "b" and m.confirm.settings_of == "b" and m.confirm.empty
    assert m.confirm.line == "Outdated: Map frame changed since." and m.confirm.enabled
    assert m.drafts[0].can_undo and m.features[0]["name"] == "lines"
    assert run_settings(a, {"t": 0.25}) == {"t": 0.25, "mode": "fast", "px": 3}
    with pytest.raises(ValueError, match="outside"):
        run_settings(a, {"t": 2.0})
    with pytest.raises(ValueError, match="choices"):
        coerce(a.settings[1], "nope")
    assert coerce(a.settings[2], 7.6) == 8 and duration(65.2) == "1:05" and duration(3725) == "1:02:05"


#: A job's id as the server names it: opaque text (its public id since the plugin's 0.6.0), never a number.
JOB = "0f3c9a6e1b2d4c5a8e7f6a5b4c3d2e1f"


def test_a_live_job_turns_run_into_stop_and_says_where_it_is() -> None:
    view = _view()
    view["steps"][0]["job"] = {"job_id": JOB, "step": "a", "state": "queued", "fraction": 0.0, "queue": {"position": 3}}
    m = block_model(ENTRY, view, WORDS)
    assert m.live_job is not None and m.live_job.line == "Queued · #3" and m.live_job.live
    assert m.live_job.job_id == JOB  # what Stop sends back, as the server named it
    assert not m.steps[0].can_run and m.confirm is not None and not m.confirm.enabled
    view["steps"][0]["job"] = {"job_id": JOB, "step": "a", "state": "running", "phase": "work", "fraction": 0.4}
    assert block_model(ENTRY, view, WORDS).steps[0].job.line == "Working on it"  # type: ignore[union-attr]
    view["steps"][0]["job"] = {"job_id": JOB, "step": "a", "state": "done", "elapsed_s": 75, "fraction": 1.0}
    done = block_model(ENTRY, view, WORDS)
    assert done.live_job is None and done.steps[0].job.line == "Ran in 1:15"  # type: ignore[union-attr]


class FakeApi:
    """The client's methods the sign-in and a layer read call, answering from a script."""

    def __init__(self, **answers: Any) -> None:  # noqa: ANN401
        self.answers = answers
        self.asked: list[tuple[str, Any]] = []

    def _answer(self, name: str, arg: Any = None) -> Any:  # noqa: ANN401
        self.asked.append((name, arg))
        found = self.answers[name]
        value = found.pop(0) if isinstance(found, list) else found
        if isinstance(value, Exception):
            raise value
        return value

    def meta_capabilities(self) -> Any:  # noqa: ANN401
        return self._answer("caps")

    def me_read(self) -> Any:  # noqa: ANN401
        return self._answer("me")

    def meta_blocks(self) -> Any:  # noqa: ANN401
        return self._answer("blocks")

    def meta_words(self, lang: str) -> Any:  # noqa: ANN401
        return self._answer("words", lang)

    def features_read(self, map_id: str, block: str, layer: str, *, query: dict[str, Any]) -> Any:  # noqa: ANN401
        return self._answer("features", dict(query))


CAPS = {"api": "1", "clients": {"qgis": "0.1.0"}, "limits": {"features_page": 5000}, "rasters": {"mode": "stream"}}
ME = {"user": {"username": "tester"}, "key": {"client": "qgis", "scopes": ["maps:read"]}}


def test_sign_in_reads_the_version_rules_first_and_refuses_another_programs_key() -> None:
    ok = FakeApi(caps=CAPS, me=ME, blocks={"blocks": [{"id": "frame"}]}, words={"words": {"k": "v"}})
    state = connect(ok)  # type: ignore[arg-type]
    assert state.verdict.ok and state.username == "tester" and list(state.blocks) == ["frame"]
    assert [a for a in ok.asked if a[0] == "words"] == [("words", "ru"), ("words", "en")]
    assert state.features_page == 5000 and state.raster_mode == "stream"
    too_old = ApiError(426, "upgrade_required", "old", {"minimum": "0.2.0"})
    old = connect(FakeApi(caps=too_old))  # type: ignore[arg-type]
    assert (old.verdict.state, old.verdict.minimum) == ("plugin_too_old", "0.2.0")
    no_me = connect(FakeApi(caps=CAPS, me=ApiError(404, "not_found", "no route")))  # type: ignore[arg-type]
    assert no_me.verdict.state == "server_too_old" and no_me.verdict.missing == ("GET /api/v1/me",)
    with pytest.raises(WrongClient) as wrong:
        connect(FakeApi(caps=CAPS, me={"user": {}, "key": {"client": "python"}}))  # type: ignore[arg-type]
    assert wrong.value.client == "python"
    with pytest.raises(ApiError):
        connect(FakeApi(caps=ApiError(401, "key_refused", "no")))  # type: ignore[arg-type]


def test_a_layer_is_read_page_by_page_and_again_when_it_moved(tmp_path: Path) -> None:
    feature = {"type": "Feature", "id": 1, "geometry": {"type": "Point", "coordinates": [1.0, -2.0]},
               "properties": {"kind": "line", "top": [[3, 0.5]]}}  # fmt: skip
    pages = [
        {"type": "FeatureCollection", "rev": 4, "features": [feature], "next": "c1"},
        ApiError(409, "draft_changed", "moved", {"rev": 5}),
        {"type": "FeatureCollection", "rev": 5, "features": [feature], "next": "c1"},
        {"features": [{**feature, "id": 2}], "next": None},
    ]
    api = FakeApi(features=pages)
    got = read_layer(api, "m", "b", "lines", page=500)  # type: ignore[arg-type]
    assert [f["id"] for f in got["features"]] == [1, 2] and got["rev"] == 5 and "next" not in got
    asked = [q for name, q in api.asked if name == "features"]
    assert [q["cursor"] for q in asked] == [None, "c1", None, "c1"] and {q["limit"] for q in asked} == {500}
    assert {q["frame"] for q in asked} == {"plane"}
    out = json.loads(write(got, tmp_path / "lines.geojson").read_text(encoding="utf-8"))
    assert out["features"][0]["properties"] == {"fid_server": 1, "kind": "line", "top": "[[3, 0.5]]"}
    with pytest.raises(InterruptedError):
        read_layer(FakeApi(features=pages[:1]), "m", "b", "l", page=5, cancelled=lambda: True)  # type: ignore[arg-type]


def test_a_declared_editor_and_a_declared_agent_are_the_panels() -> None:
    """A step whose declared editor kind the plugin draws edits its draft's layer here (no "on the website" line); a
    step with an agent offers ▶ Run while the agent is free, Stop while its attempt is live."""
    from field44.core.panel import EDITOR_KINDS, editable_layers, editors_of

    lines = {"name": "lines", "geometry": "LineString", "draft": "lines", "edits": {"draft": "lines"}}
    entry = {
        "id": "blk",
        "steps": [{"id": "a", "feeds": "lines"}, {"id": "b", "editor": "review_lines", "edits": ["lines"]},
                  {"id": "c", "agent": {"run": "blocks.agent.run", "state": "extras.agent"}, "edits": []}],
        "features": [{"name": "nodes", "draft": "lines", "edits": None}, lines],
        "drafts": [{"id": "lines", "rules": {"snap": {"vertex": 10}}}],
    }  # fmt: skip
    (found,) = editable_layers(entry)
    assert (found.kind, found.layer["name"], found.feeding) == ("review_lines", "lines", ("a",))
    assert "review_lines" in EDITOR_KINDS and not editable_layers({**entry, "steps": [{"id": "b", "editor": "an_unknown",
                                                                                         "edits": ["lines"]}]})  # fmt: skip
    # one draft that drives two layers (the legend's symbols and descriptions): one editor, both layers; a draft's
    # rows without geometry are edited by ops alone (the entries' inspector)
    boxes = [{"name": n, "geometry": "Polygon", "draft": "pairs", "edits": {"draft": "pairs"}} for n in ("s", "d")]
    pairs = {"id": "lg", "steps": [{"id": "p", "editor": "legend_pairs", "edits": ["pairs"]},
                                   {"id": "q", "editor": "legend_pairs", "edits": ["review"]}],
             "features": [*boxes, {"name": "entries", "geometry": "none", "draft": "review", "edits": {"draft": "review"}}],
             "drafts": [{"id": "pairs"}, {"id": "review"}]}  # fmt: skip
    two, ops = editors_of(pairs)
    assert [f["name"] for f in two.layers] == ["s", "d"] and two.layer == boxes[0] and two.name == "s"
    assert ops.layer is None and ops.layers == () and ops.name == "review"
    areas = {"name": "areas", "draft": "lines", "edits": {"draft": "classes"}}
    mixed = {
        "id": "blk",
        "steps": [{"id": "v", "editor": "viewer", "edits": []}, {"id": "c", "editor": "classes", "edits": ["classes"]},
                  {"id": "m", "editor": "mask_area", "edits": ["mask"], "feeds": "mask"}],
        "features": [areas, {"name": "outline", "draft": "mask", "edits": None}],
        "drafts": [{"id": "classes"}, {"id": "mask"}],
    }  # fmt: skip
    got = [(e.kind, e.step, e.draft_id, e.layer, e.feeding, e.name) for e in editors_of(mixed)]
    assert got == [("viewer", "v", "", None, (), "v:viewer"), ("classes", "c", "classes", None, (), "classes"),
                   ("mask_area", "m", "mask", None, ("m",), "mask")], "op-only editors keep their layers read-only"  # fmt: skip
    agent_step = {"id": "c", "label": "3", "kind": "edit", "state": "ready", "settings": {"schema": []}, "picks": None,
                  "job": None, "notes": [], "edits": [], "confirm": False}  # fmt: skip
    free = block_model(
        entry, _view(steps=[*_view()["steps"], agent_step], extras={"agent": {"available": True}}), WORDS
    )
    by_id = {s.id: s for s in free.steps}
    assert by_id["b"].edit_note == "" and by_id["c"].agent is not None and by_id["c"].can_run
    busy = block_model(
        entry, _view(steps=[agent_step], extras={"agent": {"available": True, "attempt_id": "x1"}}), WORDS
    )
    assert busy.steps[0].attempt == "x1" and not busy.steps[0].can_run
    ended = block_model(  # the newest attempt is kept after its end: told not live, ▶ Run again, no Stop
        entry,
        _view(steps=[agent_step], extras={"agent": {"available": True, "attempt_id": "x1", "live": False}}),
        WORDS,
    )
    assert ended.steps[0].attempt == "" and ended.steps[0].can_run


def test_the_told_rules_hold_the_confirm_and_count_the_cut_live() -> None:
    """C3.5: a cut's ``live_count`` counts the last Run's candidates passing the value being set (the site's own
    count); a step's ``confirm_gate`` holds ✓ Confirm back while the settings it carries need a current Run, and the
    server's ``confirm_ready`` decides when it carries none."""
    words = Words("en", {"en": {**WORDS._server["en"], "blk.cut_pass": "{k} of {n} pass", "g.first": "Run first."}})
    view = _view()
    a = view["steps"][0]
    a["settings"]["schema"][0]["live_count"] = {"histogram": "scores", "total": "candidates", "word": "cut_pass"}
    a["result"] = {"scores": [5, 0, 1, 2, 3], "candidates": 11}
    view["steps"][1].update(state="done", settings={"schema": [], "values": {"on": True}}, confirm_ready=False)
    entry = {**ENTRY, "steps": [{"id": "a"}, {"id": "b", "confirm_gate": {"when": {"on": True}, "word": "g.first"}}]}
    m = block_model(entry, view, words)
    cut = m.steps[0].settings[0]
    assert live_line(cut, 0.0, words) == "11 of 11 pass" and live_line(cut, 0.6, words) == "5 of 11 pass"
    assert live_line(cut, 1.0, words) == "0 of 11 pass" and live_line(m.steps[0].settings[1], "fast", words) == ""
    c = m.confirm
    assert c is not None and c.gate == {"when": {"on": True}, "word": "g.first"} and not c.ready
    b = m.steps[1]
    assert confirm_held(c, b, {"on": False}, words) == "", "off: no Run needed"
    assert confirm_held(c, b, {"on": True}, words) == "", "on, and the step is done at those settings"
    assert confirm_held(c, b._replace(state="stale"), {"on": True}, words) == "Run first."
    assert confirm_held(c, b._replace(stored={"on": False}), {"on": True}, words) == "Run first.", "a setting moved"
    assert confirm_held(c, b, None, words) == "Run first.", "no settings carried: the server's word"
    assert confirm_held(c._replace(gate=None), b, None, words) == ""
