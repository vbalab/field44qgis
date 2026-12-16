# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The legend's editors without QGIS (C6.1 tier 2, P5.4): Stage 2's entries, the status card of its reading Run, the
patch atlas's crops and the Clear's question (``core.legend``); Stage 3's tree, what a drop may do, the inspector's
form from the vocabulary and the ops (``core.tree``)."""

from __future__ import annotations

import base64
from typing import Any

import pytest
from field44.core import legend as lg
from field44.core import tree as tr
from field44.core.words import Words

WORDS = Words(
    "en",
    {
        "en": {
            "legend.agent.starting": "Starting",
            "legend.agent.queued": "Waiting in line",
            "legend.agent.position": "Waiting · #{n} in line",
            "legend.agent.at_work": "Working",
            "legend.agent.stopping": "Stopping…",
            "legend.agent.step_2": "Symbols",
            "legend.agent.step_3": "Texts",
            "legend.agent.so_far": "So far: symbols {s} · descriptions {d}",
            "legend.agent.so_far_texts": " · texts read {n}",
            "legend.agent.first_soon": "Soon.",
            "legend.agent.card_hint": "They appear as they arrive.",
            "legend.agent.took": "Ran in {dur}",
            "legend.agent.waited_took": "Waited {wait} · ran in {dur}",
            "legend.clear.dlg_title": "Start over?",
            "legend.clear.body": "Delete {s} symbols and {d} descriptions and the tree ({n}).",
            "legend.clear.hand.pairs": "by hand: {n}",
            "legend.clear.hand.tree": "tree by hand: {n}",
            "legend.clear.undo": "Undo brings it back.",
            "legend.clear.ok": "Delete",
            "legend.tree.section.rocks": "Rocks",
            "legend.tree.no_caption": "no caption",
        }
    },
)


def _entry(sid: int, i: int, **kw: Any) -> dict[str, Any]:  # noqa: ANN401
    return {"symbol_id": sid, "description_id": kw.get("d"), "complete": kw.get("d") is not None,
            "text": kw.get("text"), "cls": kw.get("cls"), "index": kw.get("index"), "reviewed": kw.get("r", False),
            "reading_index": i, "box": [100, 12 + 16 * i, 112, 20 + 16 * i]}  # fmt: skip


def test_the_entries_are_the_reviews_lists_walked_and_patched_by_a_reply() -> None:
    layer = {"classes": ["polygon", "fault"], "entries": [
        _entry(7, 2, d=8, text="Sands", cls="polygon"), _entry(3, 0, d=4, text="Clays", cls="polygon", r=True),
        _entry(5, 1), _entry(9, 3, d=10, cls="fault")]}  # fmt: skip
    rows = lg.entries(layer)
    assert [e.symbol_id for e in rows] == [3, 5, 7, 9], "the legend's reading order"
    assert [(c, [e.symbol_id for e in es]) for c, es in lg.by_class(rows, layer["classes"])] == [
        ("polygon", [3, 7]), ("fault", [9]), (None, [5])]  # fmt: skip
    assert [e.symbol_id for e in lg.left_to_fix(rows)] == [5, 9], "no description; no text"
    assert lg.next_entry(rows) == 7 and lg.next_entry(rows, after=7) == 9 and lg.next_entry(rows, after=9) == 7
    patched = lg.patched(rows, [{"entries": [_entry(7, 2, d=8, text="Sands", cls="polygon", r=True)]}])
    assert next(e for e in patched if e.symbol_id == 7).reviewed and lg.next_entry(patched) == 9
    assert lg.next_entry([e._replace(reviewed=True) for e in patched]) is None
    assert lg.link([5, 5, 2], 8) == [{"op": {"type": "link", "symbol_ids": [2, 5], "description_id": 8}}]
    assert lg.set_class([9], None) == [{"op": {"type": "set_class", "symbol_ids": [9], "cls": None}}]
    assert lg.review([3], reviewed=False)[0]["op"] == {"type": "review", "symbol_ids": [3], "reviewed": False}


def test_the_reading_runs_card_says_what_it_does_and_what_arrived() -> None:
    queued = lg.LiveJob.of({"state": "queued", "queue": {"position": 2}, "waited_s": 65})
    card = lg.agent_card(queued, WORDS)
    assert (card.title, card.clock, card.hint, card.so_far) == ("Waiting · #2 in line", "1:05", "", "")
    assert [s for _w, s in card.steps] == ["later", "later"]
    texts = lg.LiveJob.of({"state": "running", "code": "stage_3", "phase": "agent", "done": 2, "elapsed_s": 600.4})
    card = lg.agent_card(texts, WORDS, symbols=4, descriptions=5, texts=3)
    assert card.title == "Working" and card.clock == "10:00" and [s for _w, s in card.steps] == ["done", "now"]
    assert card.so_far == "So far: symbols 4 · descriptions 5 · texts read 3" and card.hint
    first = lg.agent_card(lg.LiveJob.of({"state": "running", "phase": "agent"}), WORDS)
    assert first.so_far == "Soon." and [s for _w, s in first.steps] == ["now", "later"]
    assert lg.agent_card(texts, WORDS, stopping=True).title == "Stopping…"
    assert lg.agent_card(None, WORDS).title == "Starting"
    ended = lg.LiveJob.of({"state": "done", "elapsed_s": 75, "waited_s": 12})
    assert lg.took(ended, WORDS) == "Waited 0:12 · ran in 1:15" and lg.took(texts, WORDS) == ""


def test_the_atlas_crops_and_the_clears_question() -> None:
    atlas = {"atlas": "data:image/jpeg;base64,AA==", "size": [300, 40], "tiles": {"100,12,112,20": [10, 0, 24, 16]}}
    assert lg.atlas_rect(atlas, [100, 12, 112, 20]) == (10, 0, 24, 16)
    assert (
        lg.atlas_rect(atlas, [1, 2, 3, 4]) is None
        and lg.atlas_rect({**atlas, "atlas": None}, [100, 12, 112, 20]) is None
    )
    view = {"drafts": {"pairs": {"counts": {"by_kind": {"symbol": 3, "description": 2}, "hand": 1, "edited": 1}},
                       "tree": {"counts": {"total": 9, "hand": 2}}}}  # fmt: skip
    title, body, ok = lg.clear_question(view, WORDS)
    assert (title, ok) == ("Start over?", "Delete")
    assert body.splitlines() == ["Delete 3 symbols and 2 descriptions and the tree (9).", "by hand: 2",
                                 "tree by hand: 2", "Undo brings it back."]  # fmt: skip


VOCABULARY: dict[str, Any] = {
    "classes": ["polygon", "fault"],
    "class_fields": {"polygon": ["index", "name", "rank", "body_kind"], "fault": ["name", "fault_kind"]},
    "other_fields": ["name"],
    "choices": {"body_kind": ["layered", "intrusive"], "fault_kind": ["normal", "thrust"]},
    "ranks": [["svita", "свита", "suite"]],
    "text_limits": {"name": 200},
    "group_kinds": ["series", "heading"],
    "scale": [["J", "system", "J", "Юра", "Jurassic", 201.4, 145.0], ["K", "system", "K", "Мел", "Cretaceous", 145, 66]],
    "parents": {"section": [], "interval": ["section", "interval"], "group": ["section", "group"],
                "entry": ["section", "group"]},
}  # fmt: skip


def _row(sid: int, kind: str, key: str, parent: str | None, order: float, **props: Any) -> dict[str, Any]:  # noqa: ANN401
    return {"feature_id": sid, "kind": kind, "origin": "model", "reviewed": props.pop("reviewed", False),
            "props": {"key": key, "parent": parent, "order": order, **props}}  # fmt: skip


def _model() -> tr.TreeModel:
    rows = [
        _row(1, "section", "section:rocks", None, 0, section="rocks"),
        _row(2, "section", "section:signs", None, 1, section="signs"),
        _row(3, "interval", "interval:J", "section:rocks", 0, older="J", younger="J", label=None),
        _row(4, "group", "group:9", "section:rocks", 1, group="series", label="Kolyma series"),
        _row(5, "entry", "entry:11", "group:9", 0, cls="polygon", text="Sands", fields={"index": "J2kl"},
             symbol={"source": "stage2", "symbol_id": 11, "box": [100, 12, 112, 20]}),
        _row(6, "entry", "entry:12", "section:rocks", 2, cls="polygon", text=None, fields={}, reviewed=True),
        _row(7, "entry", "entry:13", "section:signs", 0, cls="fault", text="Faults", fields={"fault_kind": "thrust"}),
    ]  # fmt: skip
    facts = {"entry:11": {"band": "interval:J", "printed_index": "J₂kl", "issues": []},
             "entry:12": {"band": None, "issues": ["no_caption", "no_age"]}, "group:9": {"issues": []}}  # fmt: skip
    return tr.TreeModel.of_layer({"rows": rows, "facts": {"nodes": facts}, "vocabulary": VOCABULARY, "images": {}})


def test_the_tree_model_walks_refuses_a_bad_drop_and_moves() -> None:
    model = _model()
    assert [(n.id, d) for n, d in model.walk()] == [(1, 0), (3, 1), (4, 1), (5, 2), (6, 1), (2, 0), (7, 1)]
    assert [n.id for n in model.printed()] == [5, 6, 7], "the entries by their bands: J first, then in none"
    assert model.refusal([5], 3) == "plugin.tree.no_drop", "an entry under an age bracket: the vocabulary says no"
    assert model.refusal([4], 5) == "plugin.tree.no_drop", "a group under an entry"
    assert model.refusal([1], 2) == "legend.tree.flash.section_stays"
    assert model.refusal([4], 4) == "plugin.tree.no_drop" and model.refusal([1, 4], 2) is not None
    assert model.refusal([5], 2) is None and model.refusal([3], 1) is None
    with pytest.raises(ValueError, match="plugin.tree.no_drop"):
        model.move([6], 3)
    assert model.move([7, 6], 4, after=5) == [{"op": {"type": "move", "ids": [7, 6], "parent": 4, "after": 5}}]
    assert tr.move([5], 1, before=6)[0]["op"] == {"type": "move", "ids": [5], "parent": 1, "before": 6}
    assert model.next_with(None, check=True) == 6 and model.next_with(6, check=True) == 6
    assert model.next_with(None, check=False) == 3 and model.next_with(5, check=False) == 7
    assert tr.title(model.by_id[5], model, WORDS) == "J₂kl Sands" and tr.title(model.by_id[1], model, WORDS) == "Rocks"
    assert tr.title(model.by_id[3], model, WORDS) == "J" and tr.title(model.by_id[6], model, WORDS) == "no caption"
    # a reply's rows and facts patch the model
    moved = {"upsert": [{"type": "Feature", "id": 6, "geometry": None, "properties": {
        "kind": "entry", "origin": "model", "edited": False, "reviewed": True, "key": "entry:12", "parent": "group:9",
        "order": 1.0, "cls": "polygon", "fields": {}}}], "delete": [7]}  # fmt: skip
    after = model.patched(moved, [{"facts": {"nodes": {"entry:12": {"issues": []}}}}])
    assert [n.id for n in after.children("group:9")] == [5, 6] and 7 not in after.by_id
    assert after.issues(after.by_id[6]) == [] and after.next_with(None, check=True) is None
    assert not tr.TreeModel(()).parents_of("entry") and _model().parents_of("entry") == ("section", "group")


def test_the_inspectors_form_is_the_vocabularys_and_sends_one_set() -> None:
    model = _model()
    entry = model.by_id[5]
    fields = {f.name: f for f in tr.form(entry, VOCABULARY)}
    assert list(fields) == ["cls", "text", "index", "name", "rank", "body_kind", "older", "younger", "letter", "part"]
    assert fields["body_kind"].choices == ((None, ""), ("layered", "legend.tree.choice.body_kind.layered"),
                                           ("intrusive", "legend.tree.choice.body_kind.intrusive"))  # fmt: skip
    assert [c for c, _w in fields["rank"].choices] == [None, "svita"] and fields["name"].max_len == 200
    assert fields["index"].value == "J2kl" and fields["index"].field and not fields["cls"].field
    assert [c for c, _w in fields["older"].choices] == [None, "J", "K"]
    fault = {f.name for f in tr.form(model.by_id[7], VOCABULARY)}
    assert {"name", "fault_kind"} <= fault and "body_kind" not in fault
    assert [f.name for f in tr.form(model.by_id[4], VOCABULARY)] == ["label", "group", "family"]
    assert [f.name for f in tr.form(model.by_id[3], VOCABULARY)] == ["label", "older", "younger"]
    assert tr.set_node(entry, {"text": "Sands", "index": "J2kl"}) == [], "nothing changed"
    assert tr.set_node(entry, {"body_kind": "intrusive", "text": ""}) == [
        {"op": {"type": "set", "id": 5, "text": None, "fields": {"body_kind": "intrusive"}}}]  # fmt: skip
    assert tr.set_node(entry, {"older": "J", "younger": "K", "letter": "a"})[0]["op"] == {
        "type": "set", "id": 5, "age": {"older": "J", "younger": "K"}, "variant": {"letter": "a", "part": None}}  # fmt: skip
    assert tr.set_node(model.by_id[3], {"older": "K"})[0]["op"]["age"] == {"older": "K", "younger": "J"}


def test_the_add_dialogs_ops() -> None:
    assert tr.add_group(1, "Upper", group="series", after=4)[0]["op"] == {
        "type": "add_group", "parent": 1, "after": 4, "label": "Upper", "group": "series"}  # fmt: skip
    assert tr.add_interval(1, "J", "K")[0]["op"] == {"type": "add_interval", "parent": 1, "older": "J", "younger": "K"}
    boxed = tr.add_entry(4, "polygon", tr.symbol_box([10.004, -20.0, 22.5, -12.0]), text="Sands")[0]["op"]
    assert boxed["symbol"] == {"source": "box", "box": [10.0, -20.0, 22.5, -12.0]} and boxed["text"] == "Sands"
    assert tr.symbol_box([0, -1, 2, 0], on_sheet=True)["source"] == "sheet"
    upload = tr.symbol_upload(b"\x89PNG..")
    assert upload == {"source": "upload", "png": base64.b64encode(b"\x89PNG..").decode("ascii")}
    assert tr.delete([6, 5])[0]["op"] == {"type": "delete", "ids": [5, 6]}
    assert tr.review([5], reviewed=False)[0]["op"] == {"type": "review", "ids": [5], "reviewed": False}
