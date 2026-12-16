# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The one module with QGIS 3 or 4 and Qt5 or Qt6 branches; everything else is written once for both.

The rest of the plugin uses Qt only through ``qgis.PyQt`` and every enum fully scoped (``Qt.AlignmentFlag.AlignLeft``),
which both PyQt5 (QGIS 3.40, 3.44) and PyQt6 (QGIS 4.x) accept. What is not the same in both lives here: where
``QAction`` is, a dialog's ``exec``, and the task flags that came later.
"""

from __future__ import annotations

from typing import Any

from qgis.core import Qgis, QgsTask
from qgis.PyQt.QtCore import QT_VERSION_STR

try:  # Qt6 (QGIS 4) moved QAction, QShortcut and QUndoCommand to QtGui; Qt5 keeps them in QtWidgets
    from qgis.PyQt.QtGui import QAction, QShortcut, QUndoCommand
except ImportError:  # pragma: no cover - the Qt5 builds
    from qgis.PyQt.QtWidgets import QAction, QShortcut, QUndoCommand

__all__ = [
    "QAction",
    "QGIS_INT",
    "QT6",
    "QShortcut",
    "QUndoCommand",
    "exec_dialog",
    "field_type",
    "hidden_task_flags",
    "is_null",
    "suppress_form",
    "symbol_property",
]

#: QGIS's version as an integer (34400 for 3.44.0).
QGIS_INT: int = int(Qgis.QGIS_VERSION_INT)
#: Qt 6 (QGIS 4) rather than Qt 5.
QT6: bool = QT_VERSION_STR.startswith("6")


def exec_dialog(dialog: Any) -> int:  # noqa: ANN401 - any QDialog
    """Run ``dialog`` modally: its result code (``exec`` on Qt6, ``exec_`` where only that exists)."""
    run = getattr(dialog, "exec", None) or dialog.exec_
    return int(run())


def hidden_task_flags() -> Any:  # noqa: ANN401 - QgsTask.Flags
    """Flags of a task the person need not see in QGIS's task list (a poll): cancellable, and ``Hidden`` where that
    exists (3.26+)."""
    flags = QgsTask.Flag.CanCancel
    hidden = getattr(QgsTask.Flag, "Hidden", None)
    return flags | hidden if hidden is not None else flags


def field_type(kind: str) -> Any:  # noqa: ANN401 - a QMetaType.Type (QGIS 3.38+ takes it on Qt5 and Qt6 alike)
    """The field type of ``kind`` (``bool``, ``int``, ``float``, ``str``) for a ``QgsField``."""
    from qgis.PyQt.QtCore import QMetaType  # noqa: PLC0415 - only the working copy makes fields

    types = QMetaType.Type
    return {"bool": types.Bool, "int": types.LongLong, "float": types.Double}.get(kind, types.QString)


def is_null(value: Any) -> bool:  # noqa: ANN401 - an attribute's value
    """An attribute QGIS read as NULL (``None`` on QGIS 4, a null ``QVariant`` on QGIS 3)."""
    if value is None:
        return True
    is_null_method = getattr(value, "isNull", None)
    return bool(is_null_method()) if callable(is_null_method) and type(value).__name__ == "QVariant" else False


def suppress_form(layer: Any) -> None:  # noqa: ANN401 - a QgsVectorLayer
    """No attribute form when a feature is added to ``layer`` (the editor fills what it needs): ``Qgis
    .AttributeFormSuppression.On`` (3.32+), the older ``QgsEditFormConfig.SuppressOn`` elsewhere."""
    config = layer.editFormConfig()
    scoped = getattr(Qgis, "AttributeFormSuppression", None)
    if scoped is not None:
        config.setSuppress(scoped.On)
    else:  # pragma: no cover - before 3.32 (not a supported QGIS, kept for a by-hand build)
        from qgis.core import QgsEditFormConfig  # noqa: PLC0415

        config.setSuppress(QgsEditFormConfig.SuppressOn)
    layer.setEditFormConfig(config)


def symbol_property(name: str) -> Any:  # noqa: ANN401 - a QgsSymbolLayer property key
    """A symbol layer's data-defined property ``name`` (``FillColor``, ``StrokeWidth``): the scoped
    ``QgsSymbolLayer.Property`` where it exists, else the older ``QgsSymbolLayer.Property<name>``."""
    from qgis.core import QgsSymbolLayer  # noqa: PLC0415 - only styling asks

    scoped = getattr(QgsSymbolLayer, "Property", None)
    found = getattr(scoped, name, None) if scoped is not None else None
    return found if found is not None else getattr(QgsSymbolLayer, f"Property{name}")
