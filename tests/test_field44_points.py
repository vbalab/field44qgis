# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""Georeferencing's control points without QGIS (C6.1 tier 2, P5.5, ``core.points``): the pairs of the block's
``points`` layer, the seeding rule, the ops, the Earth view's layers, each panel's statistics and files, the activity."""

from __future__ import annotations

from typing import Any

from field44.core import points as pt

LAYER: dict[str, Any] = {
    "rev": 4,
    "seeded": True,
    "panels": [{"panel_id": "main", "coordinate_crs": "EPSG:4326"}],
    "points": [
        {"id": 3, "panel_id": "main", "obs_id": "G1", "col": 8.0, "row": 8.0, "lon": 37.0, "lat": 56.0, "role": "fit",
         "enabled": True, "note": "", "reference_3857": [4118821.4, 7558415.6], "predicted_3857": [4118830.0, 7558400.0],
         "residual_m": 17.6, "edited": False},
        {"id": 4, "panel_id": "main", "obs_id": "G6", "col": 96.0, "row": 24.0, "lon": 37.75, "lat": 55.75,
         "role": "check", "enabled": False, "note": "far", "reference_3857": [4202310.0, 7508926.0],
         "predicted_3857": None, "residual_m": None},
        {"id": -1, "panel_id": "main", "obs_id": "live"},
    ],
}  # fmt: skip


def test_the_pairs_and_the_earth_view_s_layers() -> None:
    rows = pt.points(LAYER)
    assert [(p.id, p.role, p.enabled) for p in rows] == [(3, "fit", True), (4, "check", False)], (
        "the rows the server knows"
    )
    assert rows[0].reference == (4118821.4, 7558415.6) and rows[1].predicted is None and rows[0].residual_m == 17.6
    earth = pt.earth_layers(rows)
    assert [f["id"] for f in earth["reference"]["features"]] == [3, 4]
    assert [f["id"] for f in earth["predicted"]["features"]] == [3] and len(earth["links"]["features"]) == 1
    assert earth["links"]["features"][0]["geometry"]["coordinates"] == [[4118821.4, 7558415.6], [4118830.0, 7558400.0]]
    assert earth["reference"]["features"][1]["properties"]["role"] == "off", "a pair not used is drawn so"


def test_the_seeding_rule_and_the_ops() -> None:
    ready = {"extras": {"stage1_ready": True, "points_seeded": False}, "steps": []}
    assert pt.needs_seeding(ready) and not pt.needs_seeding({**ready, "extras": {"stage1_ready": False}})
    assert not pt.needs_seeding({"extras": {"stage1_ready": True, "points_seeded": True}})
    live = {**ready, "steps": [{"id": "investigate", "job": {"state": "running"}}]}
    assert not pt.needs_seeding(live), "a working Stage 1's points are a preview"
    assert not pt.needs_seeding(ready, {"seeded": False, "live": True})
    assert pt.reset() == [{"op": {"type": "reset_points"}}]
    assert pt.add_pair("main", 40.004, -50.0, 37.35, 55.6)[0]["op"] == {
        "type": "add_point", "panel_id": "main", "col": 40.0, "row": -50.0, "lon": 37.35, "lat": 55.6, "role": "fit"}  # fmt: skip
    assert pt.delete([9, 3])[0]["op"] == {"type": "delete_points", "ids": [3, 9]}


def test_the_panels_statistics_files_and_activity() -> None:
    key = "a" * 64
    view = {
        "extras": {
            "result": {"panels": [{
                "id": "main", "title": "Main map", "fit_count": 5, "check_count": 1, "fit_rmse_m": 15.04,
                "check_rmse_m": 20.0, "check_max_m": 25.0, "bounds_3857": [1, 2, 3, 4],
                "diagnostics": {"model": "affine", "export_crs": "EPSG:32637"},
                "geotiff_path": f"/api/v1/maps/m1/georeferencing/{key}/main/registered.tif",
                "report_path": f"/api/v1/maps/m1/georeferencing/{key}/main/report.json"}]},
            "events": [{"sequence": i, "kind": "message", "message": f"step {i}"} for i in range(12)],
        }
    }  # fmt: skip
    (panel,) = pt.panels(view)
    assert (panel.panel_id, panel.crs, panel.bounds_3857) == ("main", "EPSG:32637", (1.0, 2.0, 3.0, 4.0))
    assert dict(pt.statistics(panel)) == {"georeferencing.fit_count": "5", "georeferencing.check_count": "1",
                                          "georeferencing.fit_rmse": "15.0", "georeferencing.check_rmse": "20.0",
                                          "georeferencing.check_max": "25.0", "georeferencing.model": "affine"}  # fmt: skip
    assert pt.registered(view, "m1") == [("main", key, "main/registered.tif")]
    assert pt.registered(view, "other") == [] and pt.panels({}) == []
    assert pt.activity(view) == [f"step {i}" for i in range(4, 12)], "the newest eight"
