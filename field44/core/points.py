# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""Control points without Qt (C4.7, the ``control_points`` editor): the pairs a registration is fitted to, each a
place on the sheet and a place on the Earth, as the block's own layer gives them, the ops the editor sends, the Earth
view's features and the statistics and activity the step shows.

**The points** are the ``points`` draft's rows: a point's sheet position is its geometry, moved natively in Sheet view
(the layer's declared edits make ``move_image`` of a move, ``set_point`` of a typed role, use, note or coordinate,
``delete_points`` of a delete); a new pair needs both positions, so it is an op entry (``add_point``: the sheet's
place clicked, the Earth's typed). The block's own ``points`` layer (``GET .../layers/points``, the site's read) adds
what the rows do not hold: each pair's reference and predicted places on the Earth (EPSG:3857) and its residual.

**Seeding**: the draft is empty until Stage 1's points are copied into it (``reset_points``), which the site sends
when Stage 2 opens on a Stage 1 result whose points are not seeded yet (the view's ``stage1_ready``,
``points_seeded``); the plugin does the same, once, as one change-set.

**On the Earth** (looking, never editing: F2): the reference places as points, the predicted places as points and
the line between the two, labelled with the residual, all in EPSG:3857; each panel's registered GeoTIFF; the
confirmed layers from the download.

Nothing here imports QGIS: the server's tests run it too.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NamedTuple

from .edits import op_entries

__all__ = [
    "MERCATOR",
    "Panel",
    "Point",
    "activity",
    "add_pair",
    "delete",
    "earth_layers",
    "needs_seeding",
    "panels",
    "points",
    "registered",
    "reset",
    "statistics",
]

#: The Earth view's system: the registration's tiles and the pairs' Earth places are Web Mercator.
MERCATOR = "EPSG:3857"
#: The activity lines a step shows at most (the newest).
_ACTIVITY = 8


class Point(NamedTuple):
    """One pair (the block's ``points`` layer's ``points[]``).

    Attributes:
        id: Its row (every op names it).
        panel_id: The map panel it belongs to.
        obs_id: Its name.
        col: Its sheet column, px.
        row: Its sheet row, px.
        lon: Its Earth place's longitude in the panel's coordinate system.
        lat: Its latitude.
        role: ``fit`` or ``check``.
        enabled: It takes part in the fit.
        note: A person's note.
        reference: The Earth place in EPSG:3857, or None.
        predicted: Where the panel's model puts the sheet place, EPSG:3857, or None.
        residual_m: Their distance, m, or None.
        edited: A person moved or changed it.
    """

    id: int
    panel_id: str
    obs_id: str
    col: float
    row: float
    lon: float
    lat: float
    role: str
    enabled: bool
    note: str
    reference: tuple[float, float] | None
    predicted: tuple[float, float] | None
    residual_m: float | None
    edited: bool = False


class Panel(NamedTuple):
    """A map panel of the registration: its id, title, system and statistics."""

    panel_id: str
    title: str
    crs: str
    stats: Mapping[str, Any]
    files: Mapping[str, str]
    bounds_3857: tuple[float, float, float, float] | None


def _xy(value: Any) -> tuple[float, float] | None:  # noqa: ANN401 - a JSON value
    if isinstance(value, (list, tuple)) and len(value) == 2:  # noqa: UP038 - the plugin's Python may be 3.9
        try:
            return float(value[0]), float(value[1])
        except (TypeError, ValueError):
            return None
    return None


def points(layer: Mapping[str, Any]) -> list[Point]:
    """The pairs of the block's ``points`` layer payload (the rows the server knows: a row id above 0)."""
    out: list[Point] = []
    for raw in layer.get("points") or ():
        if not isinstance(raw, Mapping) or not isinstance(raw.get("id"), int) or int(raw["id"]) <= 0:
            continue
        residual = raw.get("residual_m")
        out.append(
            Point(
                id=int(raw["id"]),
                panel_id=str(raw.get("panel_id") or ""),
                obs_id=str(raw.get("obs_id") or ""),
                col=float(raw.get("col") or 0.0),
                row=float(raw.get("row") or 0.0),
                lon=float(raw.get("lon") or 0.0),
                lat=float(raw.get("lat") or 0.0),
                role="check" if raw.get("role") == "check" else "fit",
                enabled=bool(raw.get("enabled", True)),
                note=str(raw.get("note") or ""),
                reference=_xy(raw.get("reference_3857")),
                predicted=_xy(raw.get("predicted_3857")),
                residual_m=float(residual) if isinstance(residual, (int, float)) else None,  # noqa: UP038
                edited=bool(raw.get("edited")),
            )
        )
    return out


def panels(view: Mapping[str, Any]) -> list[Panel]:
    """The registration's panels as the block's view tells them (its ``extras.result``), with each file's address."""
    result = (view.get("extras") or {}).get("result")
    out: list[Panel] = []
    for raw in (result or {}).get("panels") or () if isinstance(result, Mapping) else ():
        if not isinstance(raw, Mapping):
            continue
        diagnostics = raw.get("diagnostics") if isinstance(raw.get("diagnostics"), Mapping) else {}
        stats = {k: raw.get(k) for k in ("fit_count", "check_count", "fit_rmse_m", "check_rmse_m", "check_max_m")}
        stats["model"] = diagnostics.get("model") if diagnostics else None
        files = {k: str(raw[k]) for k in ("geotiff_path", "report_path", "evidence_path", "controls_path")
                 if isinstance(raw.get(k), str)}  # fmt: skip
        bounds = raw.get("bounds_3857")
        box = tuple(float(v) for v in bounds) if isinstance(bounds, list) and len(bounds) == 4 else None
        out.append(
            Panel(
                panel_id=str(raw.get("id") or ""),
                title=str(raw.get("title") or raw.get("id") or ""),
                crs=str((diagnostics or {}).get("export_crs") or ""),
                stats=stats,
                files=files,
                bounds_3857=box,  # type: ignore[arg-type]  # four floats
            )
        )
    return out


def registered(view: Mapping[str, Any], map_id: str) -> list[tuple[str, str, str]]:
    """Each panel's registered GeoTIFF as ``(panel_id, result_key, artifact)``: the file the Earth view shows, read
    through the result's artifact route (its address in the view is ``/api/v1/maps/<m>/georeferencing/<key>/<file>``)."""
    prefix = f"/api/v1/maps/{map_id}/georeferencing/"
    out = []
    for panel in panels(view):
        path = panel.files.get("geotiff_path", "")
        if path.startswith(prefix) and "/" in path[len(prefix) :]:
            key, artifact = path[len(prefix) :].split("/", 1)
            out.append((panel.panel_id, key, artifact))
    return out


def needs_seeding(view: Mapping[str, Any], layer: Mapping[str, Any] | None = None) -> bool:
    """Whether Stage 2 opens on a Stage 1 result whose points are not in the draft yet (the site then sends
    ``reset_points``): the view's ``stage1_ready`` and not ``points_seeded``, no live Stage 1 (its points are a live
    preview), and the layer read says unseeded when it was read."""
    extras = view.get("extras") or {}
    live = any(((s or {}).get("job") or {}).get("state") in ("queued", "running") for s in view.get("steps") or ())
    if not extras.get("stage1_ready") or extras.get("points_seeded") or live:
        return False
    return layer is None or not (layer.get("seeded") or layer.get("live"))


def statistics(panel: Panel) -> list[tuple[str, str]]:
    """A panel's statistics as ``(word key, value)`` rows (the site's table): counts and errors in metres."""
    rows: list[tuple[str, str]] = []
    for key, word in (("fit_count", "georeferencing.fit_count"), ("check_count", "georeferencing.check_count")):
        if panel.stats.get(key) is not None:
            rows.append((word, str(panel.stats[key])))
    for key, word in (("fit_rmse_m", "georeferencing.fit_rmse"), ("check_rmse_m", "georeferencing.check_rmse"),
                      ("check_max_m", "georeferencing.check_max")):  # fmt: skip
        value = panel.stats.get(key)
        if isinstance(value, (int, float)):  # noqa: UP038
            rows.append((word, f"{float(value):.1f}"))
    if panel.stats.get("model"):
        rows.append(("georeferencing.model", str(panel.stats["model"])))
    return rows


def activity(view: Mapping[str, Any]) -> list[str]:
    """The newest public activity lines of a working Stage 1 (the view's ``extras.events``' messages)."""
    events = [e for e in (view.get("extras") or {}).get("events") or () if isinstance(e, Mapping)]
    return [str(e.get("message") or "") for e in events[-_ACTIVITY:] if e.get("message")]


# ---- the ops -----------------------------------------------------------------------------------------------------------


def reset() -> list[dict]:
    """Stage 1's points copied into the draft again (and the first time: the seeding)."""
    return op_entries("reset_points")


def add_pair(
    panel_id: str, x: float, y: float, lon: float, lat: float, *, role: str = "fit", note: str | None = None
) -> list[dict]:
    """A new pair: its sheet place clicked in the plane (``x``, ``y``: the server turns it into the sheet's column and
    row) and its Earth place typed (degrees in the panel's coordinate system)."""
    body: dict[str, Any] = {"panel_id": panel_id, "col": round(float(x), 2) + 0.0, "row": round(float(y), 2) + 0.0,
                            "lon": float(lon), "lat": float(lat), "role": role}  # fmt: skip
    if note:
        body["note"] = note
    return op_entries("add_point", **body)


def delete(ids: Iterable[int]) -> list[dict]:
    """The pairs deleted."""
    return op_entries("delete_points", ids=sorted({int(i) for i in ids}))


# ---- the Earth view ----------------------------------------------------------------------------------------------------


def earth_layers(rows: Sequence[Point]) -> dict[str, dict[str, Any]]:
    """The pairs on the Earth (EPSG:3857) as three FeatureCollections: ``reference`` (circles), ``predicted``
    (crosses) and ``links`` (the line between the two, with the residual), each feature with the pair's id, name, role,
    use and residual; a pair without one of its places is left out of what needs it."""
    out: dict[str, dict[str, Any]] = {k: {"features": []} for k in ("reference", "predicted", "links")}
    for p in rows:
        props = {"point_id": p.id, "obs_id": p.obs_id, "role": p.role if p.enabled else "off",
                 "enabled": p.enabled, "residual_m": p.residual_m}  # fmt: skip
        for name, place in (("reference", p.reference), ("predicted", p.predicted)):
            if place is not None:
                out[name]["features"].append({"id": p.id, "geometry": {"type": "Point", "coordinates": list(place)},
                                              "properties": props})  # fmt: skip
        if p.reference is not None and p.predicted is not None:
            line = {"type": "LineString", "coordinates": [list(p.reference), list(p.predicted)]}
            out["links"]["features"].append({"id": p.id, "geometry": line, "properties": props})
    return out
