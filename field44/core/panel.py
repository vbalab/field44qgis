# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The generic block panel's model: what the dock shows for ANY block, from the server's declarations alone.

Built from the block's entry in the catalogue (``GET /api/v1/blocks``), its view on a map (``GET .../blocks/<b>``) and
the words: the steps in order with their state, why one is blocked, each setting as a control, picks, notes, the Run
or Run again with its live job (progress, queue, Stop), the drafts' Undo and Redo, and ✓ Confirm with its line. No
block id, setting name or step name is written here: a block the plugin was never built for gets the same panel on the
day the server ships it. A stage whose tools edit a draft says that its editing is on the website, unless its step
declares an editor kind this plugin draws (:data:`EDITOR_KINDS`: P5.2's review lines and readings).

Word keys are the site's (``web/static/kit``): a step's ``<block>.<step>.title`` / ``.desc`` / ``.label``, a
setting's ``<block>.<step>.set.<name>`` (``.hint``, ``.<choice>``), a pick's ``<block>.<step>.pick.<name>``, a phase's
or a progress code's ``<block>.<step>.<kind>.<name>``, ``<block>.<kind>.<name>``, ``kit.<kind>.<name>``, a note's
``<block>.note.<code>``, a block's ``block.<id>`` and ``confirm.<id>``, the chips' ``kit.status.<state>`` and
``kit.state.<state>``.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Any, NamedTuple

from .words import Words

__all__ = [
    "EDITOR_KINDS",
    "LIVE",
    "VIEWER_KINDS",
    "BlockModel",
    "ConfirmModel",
    "DraftModel",
    "Editable",
    "JobModel",
    "PickModel",
    "SettingModel",
    "StepModel",
    "block_model",
    "coerce",
    "confirm_held",
    "duration",
    "editable_layers",
    "editors_of",
    "live_line",
    "run_settings",
    "stage_label",
]

#: The job states that are still going.
LIVE = ("queued", "running")
#: The editor kinds (a step's declared ``editor``) this plugin draws itself: every other editing stage is on the
#: website (``ui.editors.EDITORS`` draws these; a test holds the two equal). 0.2: the review lines and the readings;
#: 0.3: Restore's viewer, the map frame's areas, the polygons' level rasters, borders and classes; 0.4: the legend's
#: areas, symbols and descriptions with their entries, and its tree; 0.5: georeferencing's control points.
EDITOR_KINDS = frozenset(
    {
        "review_lines",
        "readings",
        "viewer",
        "mask_area",
        "level_rasters",
        "partition",
        "classes",
        "legend_areas",
        "legend_pairs",
        "legend_tree",
        "control_points",
    }
)
#: The kinds that only show a step's results (no draft).
VIEWER_KINDS = frozenset({"viewer", "level_rasters"})
#: The step kinds that have a ▶ Run.
_RUNS = ("run", "run_edit")


class SettingModel(NamedTuple):
    """One setting as a control (the server's ``SettingSpec``)."""

    name: str
    kind: str  # float | int | choice | bool | text
    label: str
    hint: str
    value: Any
    default: Any
    lo: float | None
    hi: float | None
    step: float | None
    unit: str
    choices: tuple[tuple[str, str], ...]  # (value, label)
    nda: bool
    max_len: int | None
    #: The live "k of n pass" line's facts (C3.5's ``live_count``): the last Run's histogram, its total and the word's
    #: key; None for a setting without one, or before a Run.
    live: tuple[tuple[int, ...], int, str] | None = None


class PickModel(NamedTuple):
    """One choice over a finished result."""

    name: str
    label: str
    choices: tuple[tuple[str, str], ...]
    value: str


class JobModel(NamedTuple):
    """A step's newest job.

    Attributes:
        job_id: Its id (opaque text: the server's public id of the job).
        state: ``queued`` | ``running`` | ``done`` | ``failed``.
        live: Still going (Stop applies).
        fraction: 0..1.
        line: What it does now (a phase, a code, its place in the queue), or how it ended.
        failed: Its error's words when it failed, else "".
        error_code: Its error code when it failed, else "".
    """

    job_id: str
    state: str
    live: bool
    fraction: float
    line: str
    failed: str
    error_code: str


class StepModel(NamedTuple):
    """One step (stage) of the panel."""

    id: str
    title: str
    desc: str
    kind: str
    state: str
    state_word: str
    blocked: str
    can_run: bool
    run_label: str
    settings: tuple[SettingModel, ...]
    picks: tuple[PickModel, ...]
    notes: tuple[str, ...]
    job: JobModel | None
    edits: tuple[str, ...]
    edit_note: str
    confirm: bool
    agent: Mapping[str, Any] | None = None
    attempt: str = ""
    #: The settings the last Run used (the view's ``settings.values``), or {} before any Run.
    stored: Mapping[str, Any] = {}


class DraftModel(NamedTuple):
    """A draft's history buttons."""

    id: str
    rev: int
    can_undo: bool
    can_redo: bool
    locked: bool


class ConfirmModel(NamedTuple):
    """The block's ✓ Confirm.

    Attributes:
        step: The step that holds it.
        label: The button's words.
        line: Its state ("not confirmed yet", "changed since", "outdated", when it was confirmed).
        enabled: It may be pressed now (no Run going).
        empty: The block may be confirmed as empty (the catalogue's ``confirm_empty``).
        settings_of: The step whose settings the Confirm carries (``confirm_settings``), or "".
        gate: When the Confirm needs a current Run (the catalogue's ``confirm_gate``: ``{when, word}``), or None.
        ready: The server's word for the stored settings (the step view's ``confirm_ready``; True when it says none).
    """

    step: str
    label: str
    line: str
    enabled: bool
    empty: bool
    settings_of: str
    gate: Mapping[str, Any] | None = None
    ready: bool = True


class BlockModel(NamedTuple):
    """Everything the generic panel shows for one block on one map."""

    id: str
    title: str
    chip: str
    chip_word: str
    needs: str
    steps: tuple[StepModel, ...]
    drafts: tuple[DraftModel, ...]
    confirm: ConfirmModel | None
    live_job: JobModel | None
    features: tuple[Mapping[str, Any], ...]
    inputs: tuple[str, ...]


def _member(data: Mapping[str, Any], dotted: str) -> Any:  # noqa: ANN401 - any JSON value
    """``data``'s value at the dotted path (``extras.agent``), or None."""
    value: Any = data
    for part in dotted.split(".") if dotted else ():
        if not isinstance(value, Mapping):
            return None
        value = value.get(part)
    return value


def duration(seconds: float) -> str:
    """``65.2`` -> ``"1:05"`` (minutes and seconds; hours when it took that long): language-free."""
    s = max(0, int(round(float(seconds))))
    h, rest = divmod(s, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def stage_label(block: str, step: Mapping[str, Any], words: Words) -> str:
    """A step's name as the site gives it: "Stage 2 · Clean-up", its own label ("Mask"), or its title alone."""
    sid, label = str(step.get("id", "")), str(step.get("label", ""))
    title = words.first(f"{block}.{sid}.title", default="")
    if label == "":
        return title or sid
    if label.isdigit():
        stage = words.t("kit.stage", n=label)
        return f"{stage} · {title}" if title else stage
    own = words.first(f"{block}.{sid}.label", default=label)
    return f"{own} · {title}" if title and title != own else own


def _word(block: str, step: str, kind: str, name: str, words: Words) -> str:
    return words.first(f"{block}.{step}.{kind}.{name}", f"{block}.{kind}.{name}", f"kit.{kind}.{name}", default=name)


def _block_title(block: str, words: Words) -> str:
    return words.first(f"block.{block}", f"{block}.title", default=block)


def _setting(
    block: str,
    step: str,
    spec: Mapping[str, Any],
    value: Any,  # noqa: ANN401 - a setting's value
    default: Any,  # noqa: ANN401 - as value
    words: Words,
    result: Mapping[str, Any] | None = None,
) -> SettingModel:
    name = str(spec.get("name"))
    base = f"{block}.{step}.set.{name}"
    choices = tuple((str(c), words.first(f"{base}.{c}", default=str(c))) for c in spec.get("choices") or ())
    live = None
    count = spec.get("live_count")
    if isinstance(count, Mapping) and isinstance(result, Mapping):
        hist = result.get(str(count.get("histogram")))
        total = result.get(str(count.get("total")))
        if isinstance(hist, list) and hist and isinstance(total, int):
            counts = tuple(int(n) if isinstance(n, (int, float)) else 0 for n in hist)  # noqa: UP038 - Python 3.9
            live = (counts, int(total), f"{block}.{count.get('word')}")
    return SettingModel(
        name=name,
        kind=str(spec.get("kind")),
        label=words.first(base, default=name),
        hint=words.first(f"{base}.hint", default=""),
        value=default if value is None else value,
        default=default,
        lo=spec.get("lo"),
        hi=spec.get("hi"),
        step=spec.get("step"),
        unit=str(spec.get("unit") or ""),
        choices=choices,
        nda=bool(spec.get("nda", False)),
        max_len=spec.get("max_len"),
        live=live,
    )


def live_line(setting: SettingModel, value: Any, words: Words) -> str:  # noqa: ANN401 - a control's value
    """The live line under a cut while it is being set (C3.5's ``live_count``, the site's own count): how many of the
    last Run's candidates pass ``value``; "" for a setting without one."""
    if setting.live is None:
        return ""
    counts, total, key = setting.live
    try:
        at = max(0, min(len(counts), int(round(float(value) * len(counts)))))
    except (TypeError, ValueError):
        return ""
    return words.t(key, k=sum(counts[at:]), n=total)


def _job(block: str, job: Mapping[str, Any], words: Words) -> JobModel:
    state = str(job.get("state"))
    step = str(job.get("step", ""))
    live = state in LIVE
    line = ""
    failed = ""
    if state == "queued":
        queue = job.get("queue") or {}
        reason = queue.get("reason") if isinstance(queue, Mapping) else None
        position = queue.get("position") if isinstance(queue, Mapping) else None
        if reason:
            line = words.first(f"kit.wait.{reason}", default=words.t("kit.code.queued"))
        elif position:
            line = words.t("kit.queue_position", n=position)
        else:
            line = words.t("kit.code.queued")
    elif state == "running":
        parts = []
        if job.get("phase"):
            parts.append(_word(block, step, "phase", str(job["phase"]), words))
        if job.get("code") and job.get("code") != "queued":
            parts.append(_word(block, step, "code", str(job["code"]), words))
        line = " · ".join(parts) or words.t("kit.phase.work")
    elif state == "done":
        line = words.t("kit.ran_in", dur=duration(float(job.get("elapsed_s") or 0.0)))
    elif state == "failed":
        code = str(job.get("error_code") or "")
        failed = words.first(f"err.{code}", default=str(job.get("error") or code))
        line = failed
    return JobModel(
        job_id=str(job.get("job_id") or ""),
        state=state,
        live=live,
        fraction=float(job.get("fraction") or 0.0),
        line=line,
        failed=failed,
        error_code=str(job.get("error_code") or "") if state == "failed" else "",
    )


def _blocked(block: str, reason: Mapping[str, Any] | None, steps: Mapping[str, Mapping[str, Any]], words: Words) -> str:
    if not reason:
        return ""
    code = str(reason.get("code", ""))
    if code == "needs_input" and isinstance(reason.get("blocks"), list):
        names = ", ".join(_block_title(str(b), words) for b in reason["blocks"])
        return words.t("kit.why.needs", blocks=names)
    if code == "needs_step" and reason.get("step") in steps:
        return words.t("kit.why.after", stage=stage_label(block, steps[str(reason["step"])], words))
    return words.first(f"err.{code}", "kit.why.blocked", default=str(reason.get("error", code)))


def _notes(block: str, notes: Sequence[Mapping[str, Any]], words: Words) -> tuple[str, ...]:
    out = []
    for note in notes or ():
        code = str(note.get("code", ""))
        args = note.get("args") or {}
        values = dict(args) if isinstance(args, Mapping) else {}
        text = words.first(f"{block}.note.{code}", f"kit.note.{code}", default="", **values)
        if text:
            out.append(text)
    return tuple(out)


def block_model(
    entry: Mapping[str, Any],
    view: Mapping[str, Any],
    words: Words,
    *,
    editors: Collection[str] = (),
) -> BlockModel:
    """The panel of one block (the module docstring).

    Args:
        entry: The block's entry in the catalogue.
        view: Its view on the map (``BlockView``).
        words: The words.
        editors: More drafts whose editing this plugin does itself (a step declaring a known editor kind is one).
    """
    block = str(entry.get("id") or view.get("block"))
    steps_v = [s for s in view.get("steps") or () if isinstance(s, Mapping)]
    by_id = {str(s.get("id")): s for s in steps_v}
    declared = {str(s.get("id")): s.get("editor") for s in entry.get("steps") or () if isinstance(s, Mapping)}
    # a draft that takes no op (a Run's own record: georeferencing's selection) is edited nowhere: no "on the website"
    no_ops = {str(d.get("id")) for d in entry.get("drafts") or () if isinstance(d, Mapping) and d.get("ops") == {}}
    agents = {str(s.get("id")): s.get("agent") for s in entry.get("steps") or () if isinstance(s, Mapping)}
    live = next((s.get("job") for s in steps_v if (s.get("job") or {}).get("state") in LIVE), None)
    live_job = _job(block, live, words) if isinstance(live, Mapping) else None
    status = view.get("status") or {}
    chip = str(status.get("state", ""))
    steps: list[StepModel] = []
    for s in steps_v:
        sid = str(s.get("id"))
        settings_v = s.get("settings") or {}
        values = settings_v.get("values") or {}
        defaults = settings_v.get("defaults") or {}
        result = s.get("result") if isinstance(s.get("result"), Mapping) else None
        settings = tuple(
            _setting(block, sid, spec, values.get(spec.get("name")), defaults.get(spec.get("name")), words, result)
            for spec in settings_v.get("schema") or ()
        )
        picks_v = s.get("picks") or {}
        picks = tuple(
            PickModel(
                name=str(p.get("name")),
                label=words.first(f"{block}.{sid}.pick.{p.get('name')}", default=str(p.get("name"))),
                choices=tuple(
                    (str(c), words.first(f"{block}.{sid}.pick.{p.get('name')}.{c}", default=str(c)))
                    for c in (picks_v.get("choices") or {}).get(p.get("name"), ())
                ),
                value=str((picks_v.get("values") or {}).get(p.get("name"), "")),
            )
            for p in picks_v.get("schema") or ()
        )
        kind = str(s.get("kind", ""))
        state = str(s.get("state", ""))
        job = s.get("job")
        agent = agents.get(sid) if isinstance(agents.get(sid), Mapping) else None
        told = _member(view, str(agent.get("state") or "")) if agent is not None else None
        # the newest attempt is kept after its end: only a live one is stopped (a server before ``live``: any is)
        live_attempt = isinstance(told, Mapping) and bool(told.get("live", True))
        attempt = str(told.get("attempt_id") or "") if isinstance(told, Mapping) and live_attempt else ""
        agent_ready = agent is not None and isinstance(told, Mapping) and bool(told.get("available", True))
        edits = tuple(str(d) for d in s.get("edits") or ())
        own_edits = [d for d in edits if d not in editors and d not in no_ops and declared.get(sid) not in EDITOR_KINDS]
        steps.append(
            StepModel(
                id=sid,
                title=stage_label(block, s, words),
                desc=words.first(f"{block}.{sid}.desc", default=""),
                kind=kind,
                state=state,
                state_word=words.first(f"kit.state.{state}", default=state),
                blocked=_blocked(block, s.get("blocked"), by_id, words) if state == "blocked" else "",
                can_run=(kind in _RUNS or (agent_ready and not attempt)) and state != "blocked" and live_job is None,
                run_label=words.t("kit.run") if state in ("ready", "blocked") else words.t("kit.run_again"),
                settings=settings,
                picks=picks,
                notes=_notes(block, s.get("notes") or (), words),
                job=_job(block, job, words) if isinstance(job, Mapping) else None,
                edits=edits,
                edit_note=words.t("plugin.panel.edit_on_site") if own_edits else "",
                confirm=bool(s.get("confirm")),
                agent=agent,
                attempt=attempt,
                stored=dict(values),
            )
        )
    drafts = tuple(
        DraftModel(
            id=str(d),
            rev=int(v.get("rev") or 0),
            can_undo=bool(v.get("can_undo")),
            can_redo=bool(v.get("can_redo")),
            locked=bool(v.get("locked")),
        )
        for d, v in (view.get("drafts") or {}).items()
        if isinstance(v, Mapping)
    )
    confirm_step = next((s for s in steps if s.confirm), None)
    confirm: ConfirmModel | None = None
    if confirm_step is not None:
        seen = view.get("confirm")
        if not seen:
            line = words.t("kit.confirm.none")
        elif seen.get("outdated"):
            names = ", ".join(_block_title(str(b), words) for b in seen["outdated"])
            line = words.t("kit.confirm.outdated", blocks=names)
        elif seen.get("changed"):
            line = words.t("kit.confirm.changed")
        else:
            line = f"{words.t('kit.confirm.at')} · {seen.get('at', '')}"
        raw_confirm = by_id.get(confirm_step.id) or {}
        gates = {str(x.get("id")): x.get("confirm_gate") for x in entry.get("steps") or () if isinstance(x, Mapping)}
        gate = gates.get(confirm_step.id)
        confirm = ConfirmModel(
            step=confirm_step.id,
            label=words.first(f"confirm.{block}", default=f"✓ {_block_title(block, words)}"),
            line=line,
            enabled=live_job is None and chip != "needs",
            empty=bool(entry.get("confirm_empty")),
            settings_of=confirm_step.id if raw_confirm.get("confirm_settings") else "",
            gate=gate if isinstance(gate, Mapping) else None,
            ready=raw_confirm.get("confirm_ready") is not False,
        )
    needs = status.get("needs") or ()
    inputs = tuple(
        f"{_block_title(str(i.get('block')), words)}: {words.first('kit.input.' + str(i.get('state')), default='')}"
        for i in view.get("inputs") or ()
        if isinstance(i, Mapping)
    )
    return BlockModel(
        id=block,
        title=_block_title(block, words),
        chip=chip,
        chip_word=words.first(f"kit.status.{chip}", default=chip),
        needs=words.t("kit.why.needs", blocks=", ".join(_block_title(str(b), words) for b in needs)) if needs else "",
        steps=tuple(steps),
        drafts=drafts,
        confirm=confirm,
        live_job=live_job,
        features=tuple(f for f in entry.get("features") or () if isinstance(f, Mapping)),
        inputs=inputs,
    )


def confirm_held(
    confirm: ConfirmModel, step: StepModel | None, settings: Mapping[str, Any] | None, words: Words
) -> str:
    """Why ✓ Confirm is held back now (the gate's word), or "": a Confirm carrying ``settings`` that hold the gate's
    ``when`` needs its step ``done`` at them (a current Run: the settings the panel sends are the stored ones); a
    Confirm carrying no settings goes by the server's ``confirm_ready`` (C3.5: told, not mirrored)."""
    gate = confirm.gate
    if gate is None:
        return ""
    word = words.t(str(gate.get("word") or "kit.why.blocked"))
    if settings is None:
        return "" if confirm.ready else word
    when = gate.get("when") or {}
    if not all(settings.get(k) == v for k, v in when.items()):
        return ""
    current = step is not None and step.state == "done" and all(step.stored.get(k) == v for k, v in settings.items())
    return "" if current else word


def coerce(setting: SettingModel, raw: Any) -> Any:  # noqa: ANN401 - a control's value, a setting's
    """``raw`` (what a control holds) as the setting's wire value.

    Raises:
        ValueError: Not a value of the setting (out of its bounds, not one of its choices, too long).
    """
    if setting.kind == "bool":
        return bool(raw)
    if setting.kind in ("float", "int"):
        number = float(raw)
        if (
            setting.lo is not None
            and number < float(setting.lo)
            or setting.hi is not None
            and number > float(setting.hi)
        ):
            raise ValueError(f"{setting.name}: {raw} is outside [{setting.lo}, {setting.hi}]")
        return int(round(number)) if setting.kind == "int" else number
    if setting.kind == "choice":
        if str(raw) not in {c for c, _ in setting.choices}:
            raise ValueError(f"{setting.name}: {raw!r} is not one of its choices")
        return str(raw)
    text = str(raw)
    if setting.max_len is not None and len(text) > int(setting.max_len):
        raise ValueError(f"{setting.name}: longer than {setting.max_len}")
    return text


def run_settings(step: StepModel, edited: Mapping[str, Any]) -> dict[str, Any]:
    """A Run's ``settings`` body: every setting of ``step``, the edited value where there is one, else its shown one.

    Raises:
        ValueError: A value that is not the setting's (:func:`coerce`).
    """
    return {
        s.name: coerce(s, edited.get(s.name, s.value)) for s in step.settings if s.value is not None or s.name in edited
    }


class Editable(NamedTuple):
    """One editor a block's step declares that this plugin draws (C4.0's ``editor.kind``).

    Attributes:
        kind: The editor kind.
        step: The step that declares it.
        draft: The draft it edits (its catalogue entry), or None (a viewer edits nothing).
        layer: The feature layer of the draft's rows that native edits change (``edits`` declared, ``draft`` the
            draft's, a geometry): QGIS's own tools edit its working copy; None: the editor sends op entries alone (a
            raster draft's areas, the classes' list actions, a draft of rows without geometry) and the block's layers
            stay read-only.
        feeding: The steps whose Runs feed the draft (a live one locks it).
        layers: Every such layer of the draft (:attr:`layer` the first): one draft may drive several (the legend's
            symbols and descriptions), each a working copy of its own under the draft's one queue.
    """

    kind: str
    step: str
    draft: Mapping[str, Any] | None
    layer: Mapping[str, Any] | None
    feeding: tuple[str, ...]
    layers: tuple[Mapping[str, Any], ...] = ()

    @property
    def draft_id(self) -> str:
        """The draft's id, "" for a viewer."""
        return "" if self.draft is None else str(self.draft.get("id"))

    @property
    def name(self) -> str:
        """The editor's name in a session: its layer's, else its draft's, else its step's."""
        if self.layer is not None:
            return str(self.layer.get("name"))
        return self.draft_id or f"{self.step}:{self.kind}"


def editors_of(entry: Mapping[str, Any]) -> list[Editable]:
    """The editors of a block (its catalogue entry) this plugin draws: one per step whose declared kind is one of
    :data:`EDITOR_KINDS` and per draft that step edits (a viewer kind, one for the step); a draft's rows layers with a
    geometry that declare ``edits`` for it are edited natively (:attr:`Editable.layers`)."""
    steps = [s for s in entry.get("steps") or () if isinstance(s, Mapping)]
    features = [f for f in entry.get("features") or () if isinstance(f, Mapping)]
    drafts = {str(d.get("id")): d for d in entry.get("drafts") or () if isinstance(d, Mapping)}
    out: list[Editable] = []
    for step in steps:
        kind = step.get("editor")
        if kind not in EDITOR_KINDS:
            continue
        sid = str(step.get("id"))
        if kind in VIEWER_KINDS:
            out.append(Editable(str(kind), sid, None, None, ()))
            continue
        for draft in step.get("edits") or ():
            if any(e.draft_id == draft for e in out):
                continue
            layers = tuple(
                f
                for f in features
                if f.get("draft") == draft
                and (f.get("edits") or {}).get("draft") == draft
                and f.get("geometry") not in (None, "none")
            )
            feeding = tuple(str(s.get("id")) for s in steps if s.get("feeds") == draft)
            first = layers[0] if layers else None
            out.append(Editable(str(kind), sid, drafts.get(str(draft), {"id": draft}), first, feeding, layers))
    return out


def editable_layers(entry: Mapping[str, Any]) -> list[Editable]:
    """The editors of :func:`editors_of` that edit a layer natively."""
    return [e for e in editors_of(entry) if e.layer is not None]
