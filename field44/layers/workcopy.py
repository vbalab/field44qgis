# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The working copy of an editable feature layer (C5.4): a GeoPackage QGIS edits, and :class:`LayerCopy`, the draft
sync's local copy over the layer QGIS holds.

The layer is read whole in the plane (``core.features.read_layer``) and written by :func:`write_gpkg` inside the task
that read it (C5.2 rule 7), a file of its own per read (``<layer>.<8 hex>.gpkg`` in the map's folder: a file QGIS holds
is never rewritten, Windows refuses that), its table keyed by the server's id (``fid_server``) beside the plugin's
own ``field44_tmp`` (a feature added locally, until the reply names its rows). Its fields are the rows' properties and
the ones the layer's ``edits`` declare (a reading's ``azimuth_deg`` on an empty layer too), typed from their values.
Later differences (a reply's rows, a refusal's before-image, a layer read again) are written on the main thread
through the layer's data provider: never through the edit buffer, so they are no gesture and no undo step.

A geometry travels as GeoJSON in the plane; QGIS's is made from its WKT (:func:`to_wkt`) and read back by
``asJson`` at 0.01.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransformContext,
    QgsFeature,
    QgsFeatureRequest,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsVectorFileWriter,
    QgsVectorLayer,
)

from ..compat import field_type, is_null
from ..core.sync import Before, LocalCopy
from .crs import set_pixel

__all__ = ["SID", "TMP", "LayerCopy", "feature_json", "fields_of", "open_gpkg", "props_of", "to_wkt", "write_gpkg"]

#: The server's id of a row, and the plugin's mark of a feature added locally (not sent to the server as properties).
SID, TMP = "fid_server", "field44_tmp"
#: Properties the server styles or derives, never edited: ``role`` (the style's), the plugin's own two.
_BOOKKEEPING = (SID, TMP, "role")
#: The OGR table's geometry type per GeoJSON type.
_WKB = {"Point": "Point", "LineString": "LineString", "Polygon": "Polygon"}


def _kind(value: Any) -> str | None:  # noqa: ANN401 - a property's value
    if value is None:
        return None
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    return "str"


_SCHEMA_KINDS = {"string": "str", "number": "float", "integer": "int", "boolean": "bool"}


def _schema_kind(schema: Any) -> str | None:  # noqa: ANN401 - a JSON Schema
    """The field kind a value of ``schema`` (an op field's JSON Schema) takes: its first type that is not null."""
    if not isinstance(schema, Mapping):
        return None
    types = schema.get("type")
    for t in [types] if isinstance(types, str) else types or ():
        if t in _SCHEMA_KINDS:
            return _SCHEMA_KINDS[t]
    for key in ("anyOf", "oneOf"):
        for branch in schema.get(key) or ():
            found = _schema_kind(branch)
            if found is not None:
                return found
    return None


def _declared_kind(edits: Mapping[str, Any], draft: Mapping[str, Any] | None, name: str) -> str | None:
    """The kind the op an edit of property ``name`` makes takes for its value (the draft's op schema), or None."""
    edit = (edits.get("properties") or {}).get(name)
    if isinstance(edit, Mapping):
        op, field = edit.get("op"), edit.get("value")
    else:  # an add's props map a property to its op field's name; the add's op is the edits' own
        add = edits.get("add") or {}
        op, field = add.get("op"), (add.get("props") or {}).get(name)
    schema = ((((draft or {}).get("ops") or {}).get(str(op)) or {}).get("properties") or {}).get(str(field))
    return _schema_kind(schema)


def fields_of(
    layer_spec: Mapping[str, Any], collection: Mapping[str, Any], draft: Mapping[str, Any] | None = None
) -> list[tuple[str, str]]:
    """The table's fields (the module docstring): ``fid_server``, ``field44_tmp``, then every property by the kind of
    its values (an int among floats is a float; a list or an object is its JSON text), then those the rows did not show
    but the layer declares: its style's ``role`` and the fields its rules test (by the rule's value), a draft row's own
    four (``kind``, ``origin``, ``edited``, ``reviewed``), and what its ``edits`` set, typed by the op's schema in
    ``draft`` (the draft's catalogue entry: a control point's ``note`` is text, its ``lon`` a number), else a number (a
    flag for ``reviewed``): an empty layer has them all, so a feature drawn first carries them."""
    kinds: dict[str, str | None] = {}
    for f in collection.get("features") or ():
        for name, value in (f.get("properties") or {}).items():
            k = _kind(value)
            if isinstance(value, (list, dict)):  # noqa: UP038 - the plugin's Python may be 3.9
                k = "str"
            was = kinds.get(name)
            if was is None or k is None:
                kinds[name] = was or k
            elif was != k:
                kinds[name] = "float" if {was, k} == {"int", "float"} else "str"
    edits = layer_spec.get("edits") or {}
    style = layer_spec.get("style") or {}
    declared = list((edits.get("add") or {}).get("props") or {}) + list(edits.get("properties") or {})
    tested = {k: _kind(v) for rule in style.get("rules") or () for k, v in (rule.get("when") or {}).items()}
    if style:
        tested["role"] = "str"
    if edits:  # every row of a draft has these (``store.features.FeatureRow``)
        tested.update({"kind": "str", "origin": "str", "edited": "bool", "reviewed": "bool"})
    for name, kind in tested.items():
        if kinds.get(name) is None:
            kinds[name] = kind if kind in ("bool", "str") else _declared_kind(edits, draft, name) or "float"
    for name in declared:
        if kinds.get(name) is None:
            told = _declared_kind(edits, draft, name)
            kinds[name] = told or ("bool" if name in ("reviewed", "edited") else "float")
    out = [(SID, "int"), (TMP, "str")]
    out += [(n, k or "str") for n, k in kinds.items() if n not in (SID, TMP)]
    return out


def to_wkt(geometry: Mapping[str, Any] | None) -> str:
    """A GeoJSON geometry (Point, LineString, Polygon and their Multi forms) as WKT; "" for none."""
    if not geometry:
        return ""
    kind, coords = str(geometry.get("type")), geometry.get("coordinates") or []

    def pt(p: Sequence[float]) -> str:
        return f"{float(p[0])!r} {float(p[1])!r}"

    def line(ps: Sequence[Sequence[float]]) -> str:
        return "(" + ", ".join(pt(p) for p in ps) + ")"

    def poly(rings: Sequence[Sequence[Sequence[float]]]) -> str:
        return "(" + ", ".join(line(r) for r in rings) + ")"

    if kind == "Point":
        return f"POINT ({pt(coords)})"
    if kind == "LineString":
        return f"LINESTRING {line(coords)}"
    if kind == "Polygon":
        return f"POLYGON {poly(coords)}"
    if kind == "MultiLineString":
        return "MULTILINESTRING (" + ", ".join(line(c) for c in coords) + ")"
    if kind == "MultiPolygon":
        return "MULTIPOLYGON (" + ", ".join(poly(c) for c in coords) + ")"
    if kind == "MultiPoint":
        return "MULTIPOINT (" + ", ".join(f"({pt(p)})" for p in coords) + ")"
    raise ValueError(f"no WKT for a {kind}")


def _attribute(value: Any, kind: str) -> Any:  # noqa: ANN401 - a property's value, a field's
    if value is None:
        return None
    if kind == "str" and not isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if kind == "bool":
        return bool(value)
    if kind == "float":
        return float(value)
    if kind == "int":
        return int(value)
    return value


def _feature(fields: QgsFields, kinds: Mapping[str, str], data: Mapping[str, Any]) -> QgsFeature:
    """A QGIS feature of a GeoJSON feature (its id the ``fid_server``)."""
    f = QgsFeature(fields)
    wkt = to_wkt(data.get("geometry"))
    if wkt:
        f.setGeometry(QgsGeometry.fromWkt(wkt))
    values = {**(data.get("properties") or {}), SID: data.get("id")}
    for name, kind in kinds.items():
        if name in values:
            f.setAttribute(name, _attribute(values[name], kind))
    return f


def write_gpkg(
    path: Path, collection: Mapping[str, Any], layer_spec: Mapping[str, Any], draft: Mapping[str, Any] | None = None
) -> Path:
    """Write ``collection`` (a layer read whole in the plane) as the one table of a new GeoPackage at ``path``, its
    fields :func:`fields_of` (``draft``: the draft's catalogue entry, whose op schemas type what an empty layer shows
    no value of); ``path``. Runs inside a task (it touches no layer of the project).

    Raises:
        RuntimeError: QGIS's writer refused.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    specs = fields_of(layer_spec, collection, draft)
    fields = QgsFields()
    for name, kind in specs:
        fields.append(QgsField(name, field_type(kind)))
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    options.layerName = path.stem.split(".")[0]
    options.fileEncoding = "UTF-8"
    geometry = getattr(Qgis.WkbType, _WKB.get(str(layer_spec.get("geometry")), "Unknown"))
    writer = QgsVectorFileWriter.create(
        str(path), fields, geometry, QgsCoordinateReferenceSystem(), QgsCoordinateTransformContext(), options
    )
    error = writer.hasError()
    if int(getattr(error, "value", error)) != 0:  # WriterError.NoError
        raise RuntimeError(f"writing {path.name}: {writer.errorMessage()}")
    kinds = dict(specs)
    for data in collection.get("features") or ():
        writer.addFeature(_feature(fields, kinds, data))
    del writer  # closes the file
    return path


def open_gpkg(path: Path, name: str) -> QgsVectorLayer:
    """The table :func:`write_gpkg` wrote, as a layer in the pixel system."""
    options = QgsVectorLayer.LayerOptions()
    options.skipCrsValidation = True
    layer = QgsVectorLayer(f"{path}|layername={path.stem.split('.')[0]}", name, "ogr", options)
    set_pixel(layer)
    return layer


def props_of(feature: QgsFeature, *, skip: Iterable[str] = _BOOKKEEPING) -> dict[str, Any]:
    """A QGIS feature's attributes as JSON values (NULL as None), less the bookkeeping."""
    out: dict[str, Any] = {}
    names = feature.fields().names()
    left = set(skip)
    for i, name in enumerate(names):
        if name in left or name == "fid":
            continue
        value = feature.attribute(i)
        out[name] = None if is_null(value) else value
    return out


def geometry_json(geometry: QgsGeometry) -> dict[str, Any] | None:
    """A QGIS geometry as GeoJSON in the plane (0.01), or None for none."""
    if geometry is None or geometry.isNull():
        return None
    found: dict[str, Any] = json.loads(geometry.asJson(2))
    return found


def feature_json(feature: QgsFeature) -> dict[str, Any]:
    """A working copy's feature as the server's (``{type, id, geometry, properties}``; ``role`` kept: the server's)."""
    sid = feature.attribute(SID)
    return {
        "type": "Feature",
        "id": None if is_null(sid) else int(sid),
        "geometry": geometry_json(feature.geometry()),
        "properties": props_of(feature, skip=(SID, TMP)),
    }


class LayerCopy(LocalCopy):
    """The draft sync's local copy over the layer QGIS holds (the module docstring).

    Args:
        layer: The working copy's layer.
        name: Its feature layer's name on the server.
        changed: Called after every write (the editor redraws its lists).
        kept: Called with shapes the sync could not send (the scratch layer).
    """

    def __init__(
        self,
        layer: QgsVectorLayer,
        name: str,
        *,
        changed: Callable[[], None] = lambda: None,
        kept: Callable[[Sequence[Mapping[str, Any]]], None] = lambda _s: None,
    ) -> None:
        self.layer, self.name = layer, name
        self._changed, self._kept = changed, kept
        self._kinds = {f.name(): _kind_of(f) for f in layer.fields()}
        self.index: dict[int, int] = {}
        self.reindex()

    def reindex(self) -> None:
        """``fid_server -> fid`` from the layer's file."""
        self.index.clear()
        request = QgsFeatureRequest().setFlags(Qgis.FeatureRequestFlag.NoGeometry)
        for f in self.layer.dataProvider().getFeatures(request):
            sid = f.attribute(SID)
            if not is_null(sid):
                self.index[int(sid)] = f.id()

    def forget(self, sids: Iterable[int]) -> None:
        """Rows the person deleted locally (committed to the file): a reply that keeps one (a line deleted as Wrong
        stays, rejected) or a refusal's before-image adds it again."""
        for sid in sids:
            self.index.pop(int(sid), None)

    def features(self) -> list[dict[str, Any]]:
        """Every row of the layer's file as the server's features (a feature added locally has ``id`` None)."""
        return [feature_json(f) for f in self.layer.dataProvider().getFeatures()]

    def tmp_ids(self, tmps: Iterable[str]) -> list[int]:
        """The local ids of the features added under ``tmps``."""
        wanted = set(tmps)
        if not wanted:
            return []
        request = QgsFeatureRequest().setFlags(Qgis.FeatureRequestFlag.NoGeometry)
        return [f.id() for f in self.layer.dataProvider().getFeatures(request) if f.attribute(TMP) in wanted]

    def _write(self, upsert: Sequence[Mapping[str, Any]], delete: Iterable[int]) -> None:
        provider = self.layer.dataProvider()
        fields = self.layer.fields()
        gone = [self.index.pop(int(sid)) for sid in delete if int(sid) in self.index]
        if gone:
            provider.deleteFeatures(gone)
        new: list[QgsFeature] = []
        geometries: dict[int, QgsGeometry] = {}
        values: dict[int, dict[int, Any]] = {}
        for data in upsert:
            sid = data.get("id")
            if not isinstance(sid, int):
                continue
            fid = self.index.get(sid)
            if fid is None:
                new.append(_feature(fields, self._kinds, data))
                continue
            wkt = to_wkt(data.get("geometry"))
            if wkt:
                geometries[fid] = QgsGeometry.fromWkt(wkt)
            props = data.get("properties") or {}
            values[fid] = {
                fields.indexOf(n): _attribute(props.get(n), k)
                for n, k in self._kinds.items()
                if n in props and n not in (SID, TMP)
            }
        if geometries:
            provider.changeGeometryValues(geometries)
        if values:
            provider.changeAttributeValues(values)
        if new:
            ok, added = provider.addFeatures(new)
            if ok:
                for f in added:
                    sid = f.attribute(SID)
                    if not is_null(sid):
                        self.index[int(sid)] = f.id()

    def _drop(self, tmps: Iterable[str]) -> None:
        local = self.tmp_ids(tmps)
        if local:
            self.layer.dataProvider().deleteFeatures(local)

    def _done(self) -> None:
        self.layer.updateExtents()
        self.layer.triggerRepaint()
        self._changed()

    def apply(self, features: Mapping[str, Any], *, tmps: Sequence[str] = ()) -> None:
        """See :meth:`LocalCopy.apply` (a derived layer's ``reload`` is the map session's: its layers are read again
        when the draft's rev moves)."""
        self._drop(tmps)
        mine = features.get(self.name)
        if isinstance(mine, Mapping) and not mine.get("reload"):
            self._write(list(mine.get("upsert") or ()), list(mine.get("delete") or ()))
        self._done()

    def restore(self, before: Before) -> None:
        """See :meth:`LocalCopy.restore`."""
        self._drop(before.tmps)
        rows = before.rows.get(self.name) or {}
        self._write([r for r in rows.values() if r is not None], [sid for sid, r in rows.items() if r is None])
        self._done()

    def replace(self, layer: str, collection: Mapping[str, Any]) -> None:
        """See :meth:`LocalCopy.replace`."""
        if layer != self.name:
            return
        provider = self.layer.dataProvider()
        provider.deleteFeatures([f.id() for f in provider.getFeatures(QgsFeatureRequest().setNoAttributes())])
        self.index.clear()
        self._write(list(collection.get("features") or ()), [])
        self._done()

    def row(self, layer: str, sid: int) -> Mapping[str, Any] | None:
        """See :meth:`LocalCopy.row`."""
        fid = self.index.get(int(sid)) if layer == self.name else None
        if fid is None:
            return None
        found = next(self.layer.dataProvider().getFeatures(QgsFeatureRequest(fid)), None)
        return None if found is None else feature_json(found)

    def keep(self, shapes: Sequence[Mapping[str, Any]]) -> None:
        """See :meth:`LocalCopy.keep`."""
        self._kept(shapes)


#: ``QMetaType`` numbers (the same on Qt5 and Qt6): Bool; the integers; Double and Float.
_BOOL, _INTS, _FLOATS = 1, (2, 3, 4, 5, 32, 33, 35, 36), (6, 38)


def _kind_of(field: QgsField) -> str:
    """A layer field's kind as :func:`fields_of` names them."""
    t = field.type()
    n = int(getattr(t, "value", t))
    if n == _BOOL:
        return "bool"
    if n in _INTS:
        return "int"
    return "float" if n in _FLOATS else "str"
