# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The legend tree without Qt (C4.3 Stage 3): its nodes in order, what a drop may do, the inspector's form, the ops.

**The model** (:class:`TreeModel`) is the ``tree`` draft's rows (a section, an age bracket, a group or an entry each,
parented by key and ordered by ``order``), the server's derived facts of each node (``facts``: its band, its index's
print form, its checks) and the tree's vocabulary (``vocabulary``: the fields each class carries, the keys of every
choice, the scale, and which kind of node may sit under which, ``parents``), all read off the block's ``tree`` layer
(``GET .../layers/tree``, the site's own read); a change-set's reply patches the rows (its ``features.tree``) and its
facts (each op's ``extra.facts``).

**A drop** never leaves the widget when the vocabulary refuses it (:meth:`TreeModel.refusal`: a section stays, a kind
under a parent its ``parents`` do not name, a node into its own subtree), so the server is asked only what it can
take; anything else is the server's to refuse (its words shown).

**The form** is generated from the vocabulary, never written field by field (:func:`form`): an entry's class, caption,
the fields its class carries (a choice where the vocabulary lists keys, a text with its length otherwise), its age
range from the scale, its variant; an age bracket's label and range; a group's name, kind and sign family; a
section's heading.

**As printed** (:meth:`TreeModel.printed`): the entries flat, ordered by their bands (each age bracket in the tree's
order, then the entries in none), as the legend lays them out.

Nothing here imports QGIS: the server's tests run it too.
"""

from __future__ import annotations

import base64
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NamedTuple

from .edits import op_entries
from .words import Words

__all__ = [
    "ENTRY",
    "GROUP",
    "INTERVAL",
    "SECTION",
    "Field",
    "Node",
    "TreeModel",
    "add_entry",
    "add_group",
    "add_interval",
    "delete",
    "form",
    "move",
    "node_of",
    "reset",
    "review",
    "set_node",
    "symbol_box",
    "symbol_upload",
    "title",
]

SECTION, INTERVAL, GROUP, ENTRY = "section", "interval", "group", "entry"


def _map(value: Any) -> Mapping[str, Any]:  # noqa: ANN401 - any JSON value
    """``value`` when it is an object, else {}."""
    return value if isinstance(value, Mapping) else {}


class Node(NamedTuple):
    """One node of the tree (a row of the ``tree`` draft).

    Attributes:
        id: Its row's id (every op names it).
        key: Its key (``section:rocks``, ``entry:12``, ``new:<hex>``): a child names its parent's.
        kind: ``section``, ``interval``, ``group`` or ``entry``.
        parent: Its parent's key (None for a section).
        order: Its place among its siblings.
        origin: ``model`` (the build's) or ``hand`` (a person made it).
        reviewed: The Reviewed mark.
        props: The node's own fields (``label``, ``cls``, ``fields``, ``symbol``, ...).
    """

    id: int
    key: str
    kind: str
    parent: str | None
    order: float
    origin: str
    reviewed: bool
    props: Mapping[str, Any]


def node_of(raw: Mapping[str, Any]) -> Node | None:
    """A node of a ``tree`` row as the block's layer gives it (``{feature_id, kind, props, ...}``) or as a feature
    (``{id, properties}``), or None when it is neither."""
    if "feature_id" in raw:
        sid, kind, props = raw.get("feature_id"), raw.get("kind"), raw.get("props") or {}
        origin, reviewed = raw.get("origin"), raw.get("reviewed")
    else:
        props = dict(raw.get("properties") or {})
        sid, kind = raw.get("id"), props.pop("kind", None)
        origin, reviewed = props.pop("origin", None), props.pop("reviewed", None)
        props.pop("edited", None)
    if not isinstance(sid, int) or not isinstance(props, Mapping) or not isinstance(props.get("key"), str):
        return None
    parent = props.get("parent")
    return Node(
        id=sid,
        key=str(props["key"]),
        kind=str(kind),
        parent=parent if isinstance(parent, str) else None,
        order=float(props.get("order") or 0.0),
        origin=str(origin or "model"),
        reviewed=bool(reviewed),
        props=props,
    )


class TreeModel:
    """The tree as last read and patched (the module docstring).

    Args:
        nodes: The nodes.
        facts: ``key -> its facts`` (the layer's ``facts.nodes``).
        vocabulary: The tree's vocabulary.
        images: A new entry's own symbol's thumbnail by digest (PNG data URIs).
    """

    def __init__(
        self,
        nodes: Iterable[Node],
        facts: Mapping[str, Any] | None = None,
        vocabulary: Mapping[str, Any] | None = None,
        images: Mapping[str, str] | None = None,
    ) -> None:
        self.by_key: dict[str, Node] = {}
        for n in nodes:
            self.by_key.setdefault(n.key, n)
        self.by_id = {n.id: n for n in self.by_key.values()}
        self.facts: dict[str, Any] = dict(facts or {})
        self.vocabulary: Mapping[str, Any] = vocabulary or {}
        self.images: dict[str, str] = dict(images or {})
        kids: dict[str | None, list[Node]] = {}
        for n in self.by_key.values():
            kids.setdefault(n.parent, []).append(n)
        for siblings in kids.values():
            siblings.sort(key=lambda n: (n.order, n.id))
        self._kids = kids

    @classmethod
    def of_layer(cls, layer: Mapping[str, Any]) -> TreeModel:
        """The model of the block's ``tree`` layer payload (``{rows, facts, images, vocabulary}``)."""
        nodes = [n for n in (node_of(r) for r in layer.get("rows") or () if isinstance(r, Mapping)) if n is not None]
        facts = (layer.get("facts") or {}).get("nodes") if isinstance(layer.get("facts"), Mapping) else None
        return cls(nodes, facts, layer.get("vocabulary") or {}, layer.get("images") or {})

    def patched(self, features: Mapping[str, Any] | None, extra: Iterable[Any] = ()) -> TreeModel:
        """A new model with a reply's rows (``features``: ``{upsert, delete}`` of the ``tree`` layer) and its facts
        (the last change's ``extra.facts``) in place."""
        nodes = dict(self.by_id)
        if isinstance(features, Mapping):
            for sid in features.get("delete") or ():
                nodes.pop(int(sid), None)
            for raw in features.get("upsert") or ():
                found = node_of(raw) if isinstance(raw, Mapping) else None
                if found is not None:
                    nodes[found.id] = found
        facts = self.facts
        for item in extra:
            told = (item or {}).get("facts") if isinstance(item, Mapping) else None
            if isinstance(told, Mapping) and isinstance(told.get("nodes"), Mapping):
                facts = dict(told["nodes"])
        return TreeModel(nodes.values(), facts, self.vocabulary, self.images)

    # ---- reading ------------------------------------------------------------------------------------------------------

    def children(self, key: str | None) -> list[Node]:
        """The children of ``key`` (None: the sections), in order."""
        return list(self._kids.get(key, ()))

    def walk(self) -> list[tuple[Node, int]]:
        """Every node depth first in order, with its depth (a section 0)."""
        out: list[tuple[Node, int]] = []
        seen: set[str] = set()
        stack = [(n, 0) for n in reversed(self.children(None))]
        while stack:
            node, depth = stack.pop()
            if node.key in seen:
                continue
            seen.add(node.key)
            out.append((node, depth))
            stack.extend((c, depth + 1) for c in reversed(self.children(node.key)))
        return out

    def ancestors(self, key: str) -> list[Node]:
        """``key``'s ancestors, nearest first."""
        out: list[Node] = []
        seen = {key}
        node = self.by_key.get(key)
        while node is not None and node.parent is not None and node.parent not in seen:
            seen.add(node.parent)
            node = self.by_key.get(node.parent)
            if node is not None:
                out.append(node)
        return out

    def fact(self, node: Node) -> Mapping[str, Any]:
        """The node's derived facts ({} when the server told none)."""
        found = self.facts.get(node.key)
        return found if isinstance(found, Mapping) else {}

    def issues(self, node: Node) -> list[str]:
        """The node's checks (their codes)."""
        return [str(i) for i in self.fact(node).get("issues") or ()]

    def printed(self) -> list[Node]:
        """The entries as printed (the module docstring)."""
        order = [n for n, _ in self.walk()]
        entries = [n for n in order if n.kind == ENTRY]
        bands = [n.key for n in order if n.kind == INTERVAL]
        out: list[Node] = []
        placed: set[str] = set()
        for band in bands:
            for e in entries:
                if self.fact(e).get("band") == band and e.key not in placed:
                    out.append(e)
                    placed.add(e.key)
        out += [e for e in entries if e.key not in placed]
        return out

    def next_with(self, after: int | None, *, check: bool) -> int | None:
        """The next node after ``after`` (a row id) in the tree's order, from the start again when there is none
        after it: with a check (``check``), else not reviewed; None when there is none."""
        order = [n for n, _ in self.walk() if n.kind != SECTION]
        wanted = [n for n in order if (self.issues(n) if check else not n.reviewed)]
        if not wanted:
            return None
        at = next((i for i, n in enumerate(order) if n.id == after), None)
        if at is not None:
            later = [n for n in order[at + 1 :] if n in wanted]
            if later:
                return later[0].id
        return wanted[0].id

    # ---- what a drop may do -------------------------------------------------------------------------------------------

    def parents_of(self, kind: str) -> tuple[str, ...] | None:
        """The kinds of node a ``kind`` may sit under, as the vocabulary tells (None: it tells none)."""
        told = self.vocabulary.get("parents")
        if not isinstance(told, Mapping) or kind not in told:
            return None
        return tuple(str(k) for k in told[kind] or ())

    def refusal(self, ids: Sequence[int], parent: int) -> str | None:
        """Why the nodes ``ids`` may not go under ``parent`` (a word key), or None: they may (the module docstring)."""
        target = self.by_id.get(parent)
        if target is None or not ids:
            return "legend.tree.flash.select_first"
        for i in ids:
            node = self.by_id.get(i)
            if node is None:
                return "legend.tree.flash.select_first"
            if node.kind == SECTION:
                return "legend.tree.flash.section_stays"
            allowed = self.parents_of(node.kind)
            if allowed is not None and target.kind not in allowed:
                return "plugin.tree.no_drop"
            if target.key == node.key or node.key in {a.key for a in self.ancestors(target.key)}:
                return "plugin.tree.no_drop"
        return None

    def move(self, ids: Sequence[int], parent: int, *, after: int | None = None, before: int | None = None) -> list:
        """The ``move`` of ``ids`` under ``parent`` (after or before a sibling, else last).

        Raises:
            ValueError: The vocabulary refuses it (:meth:`refusal`'s word key).
        """
        why = self.refusal(ids, parent)
        if why is not None:
            raise ValueError(why)
        return move(ids, parent, after=after, before=before)


# ---- the form ----------------------------------------------------------------------------------------------------------


class Field(NamedTuple):
    """One control of the inspector's form.

    Attributes:
        name: The value's name in a ``set``: ``label``, ``cls``, ``text``, ``group``, ``family``, ``older``,
            ``younger``, ``letter``, ``part``, or a class field's (``index``, ``rank``, ...).
        kind: ``text`` or ``choice``.
        word: Its label's word key.
        choices: A choice's ``(value, word key or "")`` pairs, the first ``(None, ...)`` when it may be empty.
        max_len: A text's longest, or None.
        value: What the node holds now.
        field: It is one of the entry's class fields (sent under ``fields``).
    """

    name: str
    kind: str
    word: str
    choices: tuple[tuple[str | None, str], ...]
    max_len: int | None
    value: Any
    field: bool = False


def _scale(vocabulary: Mapping[str, Any]) -> tuple[tuple[str | None, str], ...]:
    out: list[tuple[str | None, str]] = [(None, "")]
    for row in vocabulary.get("scale") or ():
        if isinstance(row, (list, tuple)) and row:  # noqa: UP038 - the plugin's Python may be 3.9
            out.append((str(row[0]), ""))
    return tuple(out)


def form(node: Node, vocabulary: Mapping[str, Any]) -> list[Field]:
    """The inspector's form of ``node`` (the module docstring)."""
    p = node.props
    classes = [str(c) for c in vocabulary.get("classes") or ()]
    out = [Field("label", "text", "legend.tree.f.label", (), 400, p.get("label"))] if node.kind != ENTRY else []
    if node.kind == ENTRY:
        cls = p.get("cls") if isinstance(p.get("cls"), str) else None
        out.append(
            Field(
                "cls",
                "choice",
                "legend.tree.f.class",
                ((None, "legend.cls.none"), *((c, f"legend.cls.{c}") for c in classes)),
                None,
                cls,
            )  # fmt: skip
        )
        out.append(Field("text", "text", "legend.tree.f.caption", (), 4000, p.get("text")))
        carried = (vocabulary.get("class_fields") or {}).get(cls or "") or vocabulary.get("other_fields") or ()
        choices = vocabulary.get("choices") or {}
        limits = vocabulary.get("text_limits") or {}
        values = _map(p.get("fields"))
        for name in carried:
            word = f"legend.tree.field.{name}"
            if name == "rank":
                keys = [str(r[0]) for r in vocabulary.get("ranks") or () if isinstance(r, (list, tuple)) and r]  # noqa: UP038
                options = ((None, ""), *((k, "") for k in keys))
                out.append(Field(name, "choice", word, options, None, values.get(name), True))
            elif name in choices:
                options = ((None, ""), *((str(k), f"legend.tree.choice.{name}.{k}") for k in choices[name]))
                out.append(Field(name, "choice", word, options, None, values.get(name), True))
            else:
                limit = limits.get(name)
                out.append(Field(name, "text", word, (), int(limit) if limit else 400, values.get(name), True))
    if node.kind in (ENTRY, INTERVAL):
        scale = _scale(vocabulary)
        out.append(Field("older", "choice", "legend.tree.f.older", scale, None, p.get("older")))
        out.append(Field("younger", "choice", "legend.tree.f.younger", scale, None, p.get("younger")))
    if node.kind == ENTRY:
        variant = _map(p.get("variant"))
        out.append(Field("letter", "text", "legend.tree.f.letter", (), 4, variant.get("letter")))
        out.append(Field("part", "text", "legend.tree.f.part", (), 400, variant.get("part")))
    if node.kind == GROUP:
        kinds = tuple((str(g), f"legend.tree.group.{g}") for g in vocabulary.get("group_kinds") or ())
        out.append(Field("group", "choice", "legend.tree.f.kind", kinds, None, p.get("group")))
        families = ((None, ""), *((c, f"legend.tree.family.{c}") for c in classes))
        out.append(Field("family", "choice", "legend.tree.f.family", families, None, p.get("family")))
    return out


def set_node(node: Node, values: Mapping[str, Any]) -> list[dict]:
    """The ``set`` of the form's changed ``values`` (by :class:`Field` name; "" for an empty text) on ``node``: class
    fields under ``fields``, ``older``/``younger`` as the ``age`` (both or neither: None clears it), ``letter``/``part``
    as the ``variant``. [] when nothing changed."""
    body: dict[str, Any] = {}
    fields: dict[str, Any] = {}
    p = node.props
    for name, value in values.items():
        value = None if value == "" else value
        if name in ("older", "younger", "letter", "part"):
            continue
        if name in ("label", "cls", "text", "group", "family"):
            if value != p.get(name):
                body[name] = value
        elif value != _map(p.get("fields")).get(name):
            fields[name] = value
    if fields:
        body["fields"] = fields
    if "older" in values or "younger" in values:
        older = values.get("older", p.get("older")) or None
        younger = values.get("younger", p.get("younger")) or None
        if (older, younger) != (p.get("older"), p.get("younger")):
            body["age"] = None if older is None or younger is None else {"older": older, "younger": younger}
    if "letter" in values or "part" in values:
        was = _map(p.get("variant"))
        letter = values.get("letter", was.get("letter")) or None
        part = values.get("part", was.get("part")) or None
        if (letter, part) != (was.get("letter"), was.get("part")):
            body["variant"] = None if letter is None and part is None else {"letter": letter, "part": part}
    return op_entries("set", id=node.id, **body) if body else []


def title(node: Node, model: TreeModel, words: Words) -> str:
    """How a node reads in the tree: a section's heading or its name; a bracket's label or its codes; a group's name;
    an entry's index as printed and its name (or caption)."""
    p = node.props
    label = p.get("label") if isinstance(p.get("label"), str) and p.get("label") else None
    if node.kind == SECTION:
        return label or words.first(f"legend.tree.section.{p.get('section')}", default=str(p.get("section")))
    if node.kind == INTERVAL:
        codes = str(p.get("older") or "") + ("" if p.get("older") == p.get("younger") else f"–{p.get('younger')}")
        return label or codes
    if node.kind == GROUP:
        return label or words.first(f"legend.tree.group.{p.get('group')}", default=str(p.get("group") or ""))
    fields = _map(p.get("fields"))
    index = model.fact(node).get("printed_index") or fields.get("index") or ""
    name = fields.get("name") or p.get("text") or words.t("legend.tree.no_caption")
    return f"{index} {name}".strip()


# ---- the ops -----------------------------------------------------------------------------------------------------------


def _placed(parent: int, after: int | None, before: int | None) -> dict[str, Any]:
    out: dict[str, Any] = {"parent": int(parent)}
    if after is not None:
        out["after"] = int(after)
    elif before is not None:
        out["before"] = int(before)
    return out


def move(ids: Sequence[int], parent: int, *, after: int | None = None, before: int | None = None) -> list[dict]:
    """The nodes under ``parent`` (after or before a sibling, else last), in their order (one op: the order is the
    ids')."""
    return [{"op": {"type": "move", "ids": [int(i) for i in ids], **_placed(parent, after, before)}}]


def add_group(
    parent: int, label: str, *, group: str | None = None, family: str | None = None, after: int | None = None
) -> list[dict]:
    """A new group (a suite, a complex, a heading ...)."""
    body: dict[str, Any] = {**_placed(parent, after, None), "label": label}
    if group:
        body["group"] = group
    if family:
        body["family"] = family
    return op_entries("add_group", **body)


def add_interval(
    parent: int, older: str, younger: str, *, label: str | None = None, after: int | None = None
) -> list[dict]:
    """A new age bracket of the scale."""
    body: dict[str, Any] = {**_placed(parent, after, None), "older": older, "younger": younger}
    if label:
        body["label"] = label
    return op_entries("add_interval", **body)


def symbol_box(box: Sequence[float], *, on_sheet: bool = False) -> dict[str, Any]:
    """A new entry's symbol: a box drawn in the plane (``[X0, Y0, X1, Y1]``) on the legend's picture, or (``on_sheet``)
    on the sheet when the legend is read off a separate image; the server rounds it outward."""
    return {"source": "sheet" if on_sheet else "box", "box": [round(float(v), 2) + 0.0 for v in box]}


def symbol_upload(data: bytes) -> dict[str, Any]:
    """A new entry's symbol: an image file's bytes, sent as they are (the server reads and scales it)."""
    return {"source": "upload", "png": base64.b64encode(data).decode("ascii")}


def add_entry(
    parent: int,
    cls: str | None,
    symbol: Mapping[str, Any],
    *,
    text: str | None = None,
    fields: Mapping[str, str] | None = None,
    after: int | None = None,
) -> list[dict]:
    """A new entry with its printed symbol (:func:`symbol_box` or :func:`symbol_upload`)."""
    body: dict[str, Any] = {**_placed(parent, after, None), "cls": cls, "symbol": dict(symbol)}
    if text:
        body["text"] = text
    if fields:
        body["fields"] = dict(fields)
    return op_entries("add_entry", **body)


def delete(ids: Iterable[int]) -> list[dict]:
    """The nodes deleted (what is under one goes to its parent)."""
    return op_entries("delete", ids=sorted({int(i) for i in ids}))


def review(ids: Iterable[int], *, reviewed: bool = True) -> list[dict]:
    """The Reviewed mark set (or cleared)."""
    return op_entries("review", ids=sorted({int(i) for i in ids}), reviewed=reviewed)


def reset(ids: Iterable[int]) -> list[dict]:
    """The nodes as the build makes them now."""
    return op_entries("reset", ids=sorted({int(i) for i in ids}))
