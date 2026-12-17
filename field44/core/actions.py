# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The generic panel's actions as the server's block protocol takes them (C3.4), one function each, the same for every
block: ▶ Run (``POST .../steps/<s>/run {settings, replace?}`` under a fresh ``Idempotency-Key``: a retry never runs
twice), Stop (``POST .../jobs/<id>/stop``), a pick (``POST .../steps/<s>/pick {name, value}``), ✓ Confirm at the
drafts' revs the panel shows (``{revs, settings?}``, or ``{empty: true}``), Undo and Redo at the draft's rev. A Run
the server answers 409 ``replace_needed`` is asked of the person (keep, or replace the hand work too) and sent again
with ``replace``."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..geoved_client import Client, new_key

__all__ = ["confirm", "confirm_body", "pick", "redo", "run", "stop", "undo"]


def run(
    api: Client, map_id: str, block: str, step: str, settings: Mapping[str, Any], *, replace: str | None = None
) -> dict[str, Any]:
    """▶ Run ``step`` with ``settings``: its job (``JobView``), not waited for.

    Raises:
        ApiError: Refused (``replace_needed`` with ``counts`` and ``keep_refused``, ``run_in_progress`` ...).
    """
    body: dict[str, Any] = {"settings": dict(settings)}
    if replace is not None:
        body["replace"] = replace
    job: dict[str, Any] = api.blocks_run(map_id, block, step, json=body, idempotency_key=new_key())
    return job


def stop(api: Client, map_id: str, job_id: str) -> dict[str, Any]:
    """Stop a Run (``job_id``: its id, opaque text): the job as it is now (it ends at the server's next checkpoint)."""
    job: dict[str, Any] = api.jobs_stop(map_id, str(job_id))
    return job


def pick(api: Client, map_id: str, block: str, step: str, name: str, value: str) -> dict[str, Any]:
    """Choose ``value`` for the pick ``name`` over ``step``'s finished result: the block's new view."""
    view: dict[str, Any] = api.blocks_pick(map_id, block, step, json={"name": name, "value": value})
    return view


def confirm_body(
    view: Mapping[str, Any], *, settings: Mapping[str, Any] | None = None, empty: bool = False
) -> dict[str, Any]:
    """✓ Confirm's body: the revs of the drafts ``view`` shows (the server refuses 409 ``draft_changed`` when one
    moved since), with the confirm step's ``settings`` when it carries them; or ``{empty: true}``."""
    if empty:
        return {"empty": True}
    drafts = view.get("drafts") or {}
    body: dict[str, Any] = {"revs": {d: int((v or {}).get("rev") or 0) for d, v in drafts.items()}}
    if settings is not None:
        body["settings"] = dict(settings)
    return body


def confirm(
    api: Client,
    map_id: str,
    block: str,
    view: Mapping[str, Any],
    *,
    settings: Mapping[str, Any] | None = None,
    empty: bool = False,
) -> dict[str, Any]:
    """✓ Confirm ``block`` as ``view`` shows it (:func:`confirm_body`): the block's new view."""
    answer: dict[str, Any] = api.blocks_confirm(map_id, block, json=confirm_body(view, settings=settings, empty=empty))
    return answer


def _rev(view: Mapping[str, Any], draft: str) -> int:
    return int((((view.get("drafts") or {}).get(draft)) or {}).get("rev") or 0)


def undo(api: Client, map_id: str, block: str, view: Mapping[str, Any], draft: str) -> dict[str, Any]:
    """Undo the last edit of ``draft`` (the server's history, the only one): its ``OpReply``."""
    answer: dict[str, Any] = api.drafts_undo(map_id, block, draft, json={"rev": _rev(view, draft)})
    return answer


def redo(api: Client, map_id: str, block: str, view: Mapping[str, Any], draft: str) -> dict[str, Any]:
    """Redo what the last Undo of ``draft`` took back: its ``OpReply``."""
    answer: dict[str, Any] = api.drafts_redo(map_id, block, draft, json={"rev": _rev(view, draft)})
    return answer
