# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The generic block panel's widgets (C4.0), drawn from :class:`~field44.core.panel.BlockModel` alone.

A :class:`BlockPanel` holds the block's title and chip, one :class:`StepCard` per step and the Confirm bar. A card
holds the step's name and state, why it is blocked, its description and notes, a control per setting
(:class:`SettingControl`), its picks, ▶ Run with the live job's bar and Stop, the drafts' Undo and Redo, and, for a
stage whose editing is on the website, that line and a button. The panel is rebuilt only when the block's SHAPE
changes (its steps, settings, picks, drafts); a new view of the same shape updates texts and buttons in place, so a
poll never steals the focus from a control being edited or forgets a setting not yet run.

The panel only says what the person asked: it emits signals and the dock sends them to the map session.
"""

from __future__ import annotations

import json
from typing import Any

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..core.panel import BlockModel, SettingModel, StepModel, confirm_held, live_line, run_settings
from ..core.words import Words

__all__ = ["BlockPanel", "SettingControl", "StepCard", "shape_of"]

#: A spin box's decimals when its step does not say (a setting with no step).
_DECIMALS = 3


def shape_of(model: BlockModel) -> str:
    """What decides the panel's widgets (the module docstring): rebuilt only when this changes."""
    steps = [
        (
            s.id,
            s.kind,
            [(x.name, x.kind, x.choices, x.lo, x.hi) for x in s.settings],
            [(p.name, p.choices) for p in s.picks],
            s.edits,
            bool(s.edit_note),
        )
        for s in model.steps
    ]
    drafts = [d.id for d in model.drafts]
    return json.dumps([model.id, steps, drafts, model.confirm is not None], default=str)


def _decimals(step: float | None) -> int:
    if not step:
        return _DECIMALS
    text = f"{float(step):.6f}".rstrip("0")
    return max(0, len(text.split(".", 1)[1])) if "." in text else 0


class SettingControl(QWidget):
    """One setting as a control: a spin box for a number, a list for a choice, a box for a flag, a line for text; a cut
    with a declared live count shows under it how many of the last Run's candidates pass the value being set."""

    def __init__(self, setting: SettingModel, parent: QWidget | None = None, words: Words | None = None) -> None:
        super().__init__(parent)
        self.setting = setting
        self.words = words
        self.edited = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(row)
        self.live = QLabel()
        self.live.setVisible(False)
        outer.addWidget(self.live)
        label = QLabel(setting.label + (f" ({setting.unit})" if setting.unit else ""))
        label.setToolTip(setting.hint)
        self.widget: Any
        if setting.kind == "bool":
            self.widget = QCheckBox(setting.label)
            self.widget.setToolTip(setting.hint)
            self.widget.setChecked(bool(setting.value))
            self.widget.toggled.connect(self._mark)
            layout.addWidget(self.widget)
            return
        if setting.kind in ("float", "int"):
            box: Any = QSpinBox() if setting.kind == "int" else QDoubleSpinBox()
            if setting.kind == "float":
                box.setDecimals(_decimals(setting.step))
            low = -1e9 if setting.lo is None else setting.lo
            high = 1e9 if setting.hi is None else setting.hi
            box.setRange(
                int(low) if setting.kind == "int" else float(low), int(high) if setting.kind == "int" else float(high)
            )
            if setting.step:
                box.setSingleStep(int(setting.step) if setting.kind == "int" else float(setting.step))
            if setting.value is not None:
                box.setValue(int(setting.value) if setting.kind == "int" else float(setting.value))
            box.valueChanged.connect(self._mark)
            box.valueChanged.connect(lambda _v: self.show_live())
            self.widget = box
        elif setting.kind == "choice":
            combo = QComboBox()
            for value, shown in setting.choices:
                combo.addItem(shown, value)
            at = combo.findData(setting.value)
            if at >= 0:
                combo.setCurrentIndex(at)
            combo.currentIndexChanged.connect(self._mark)
            self.widget = combo
        else:
            line = QLineEdit("" if setting.value is None else str(setting.value))
            if setting.max_len:
                line.setMaxLength(int(setting.max_len))
            line.textEdited.connect(self._mark)
            self.widget = line
        self.widget.setToolTip(setting.hint)
        layout.addWidget(label)
        layout.addWidget(self.widget, 1)
        self.show_live()

    def _mark(self, *_args: Any) -> None:  # noqa: ANN401 - Qt's signal arguments
        self.edited = True

    def show_live(self) -> None:
        """The live count's line for the value the control holds (none without one)."""
        text = "" if self.words is None else live_line(self.setting, self.value(), self.words)
        self.live.setText(text)
        self.live.setVisible(bool(text))

    def value(self) -> Any:  # noqa: ANN401 - the setting's value
        """What the control holds now."""
        w = self.widget
        if isinstance(w, QCheckBox):
            return w.isChecked()
        if isinstance(w, (QSpinBox, QDoubleSpinBox)):  # noqa: UP038 - the plugin's Python may be 3.9
            return w.value()
        if isinstance(w, QComboBox):
            return w.currentData()
        return w.text()

    def show_value(self, value: Any, setting: SettingModel | None = None) -> None:  # noqa: ANN401 - its value
        """Show ``value`` (a new Run's settings) unless the person edited the control since; ``setting`` the new
        view's (its live count's histogram moves with a Run)."""
        if setting is not None:
            self.setting = setting
            self.show_live()
        if self.edited or value is None:
            return
        w = self.widget
        w.blockSignals(True)
        try:
            if isinstance(w, QCheckBox):
                w.setChecked(bool(value))
            elif isinstance(w, QSpinBox):
                w.setValue(int(value))
            elif isinstance(w, QDoubleSpinBox):
                w.setValue(float(value))
            elif isinstance(w, QComboBox):
                at = w.findData(value)
                if at >= 0:
                    w.setCurrentIndex(at)
            else:
                w.setText(str(value))
        finally:
            w.blockSignals(False)


class StepCard(QGroupBox):
    """One step (the module docstring)."""

    run = pyqtSignal(str, object)  # step, settings
    stop = pyqtSignal(str)  # job id (opaque text)
    agent_stop = pyqtSignal(str, str)  # step, attempt id
    pick = pyqtSignal(str, str, str)  # step, pick, value
    website = pyqtSignal(str)  # step

    def __init__(self, model: StepModel, words: Words, parent: QWidget | None = None) -> None:
        super().__init__(model.title, parent)
        self.model = model
        self.words = words
        layout = QVBoxLayout(self)
        self.state = QLabel()
        self.blocked = QLabel()
        self.blocked.setWordWrap(True)
        self.desc = QLabel(model.desc)
        self.desc.setWordWrap(True)
        self.desc.setVisible(bool(model.desc))
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        for w in (self.state, self.desc, self.blocked, self.notes):
            layout.addWidget(w)
        self.controls = [SettingControl(s, words=words) for s in model.settings]
        for c in self.controls:
            layout.addWidget(c)
        self.picks: dict[str, QComboBox] = {}
        for p in model.picks:
            row = QHBoxLayout()
            row.addWidget(QLabel(p.label))
            combo = QComboBox()
            for value, label in p.choices:
                combo.addItem(label, value)
            combo.activated.connect(
                lambda _i, name=p.name, c=combo: self.pick.emit(self.model.id, name, c.currentData())
            )
            self.picks[p.name] = combo
            row.addWidget(combo, 1)
            layout.addLayout(row)
        bar = QHBoxLayout()
        self.run_button = QPushButton()
        self.run_button.clicked.connect(self._run)
        self.stop_button = QPushButton(words.t("kit.stop"))
        self.stop_button.clicked.connect(self._stop)
        bar.addWidget(self.run_button)
        bar.addWidget(self.stop_button)
        bar.addStretch(1)
        layout.addLayout(bar)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.job_line = QLabel()
        self.job_line.setWordWrap(True)
        layout.addWidget(self.progress)
        layout.addWidget(self.job_line)
        self.edit_line = QLabel(model.edit_note)
        self.edit_line.setWordWrap(True)
        self.edit_button = QPushButton(words.t("plugin.map.website"))
        self.edit_button.clicked.connect(lambda: self.website.emit(self.model.id))
        layout.addWidget(self.edit_line)
        layout.addWidget(self.edit_button)
        self.update_model(model)

    def update_model(self, model: StepModel) -> None:
        """Show a new view of the same step (the module docstring)."""
        self.model = model
        self.setTitle(model.title)
        self.state.setText(model.state_word)
        self.blocked.setText(model.blocked)
        self.blocked.setVisible(bool(model.blocked))
        self.notes.setText("\n".join(model.notes))
        self.notes.setVisible(bool(model.notes))
        for control, setting in zip(self.controls, model.settings):
            control.show_value(setting.value, setting)
        for p in model.picks:
            combo = self.picks.get(p.name)
            if combo is not None:
                at = combo.findData(p.value)
                if at >= 0 and combo.currentIndex() != at:
                    combo.setCurrentIndex(at)
        runs = model.kind in ("run", "run_edit") or model.agent is not None
        self.run_button.setVisible(runs)
        self.run_button.setText(model.run_label)
        self.run_button.setEnabled(model.can_run)
        job = model.job
        live = job is not None and job.live
        self.stop_button.setVisible(live or bool(model.attempt))
        self.progress.setVisible(live)
        if job is not None:
            self.progress.setValue(int(max(0.0, min(1.0, job.fraction)) * 1000))
        self.job_line.setText("" if job is None else job.line)
        self.job_line.setVisible(job is not None and bool(job.line))
        self.edit_line.setVisible(bool(model.edit_note))
        self.edit_button.setVisible(bool(model.edit_note))
        for p in self.picks.values():
            p.setEnabled(not live)

    def settings(self) -> dict[str, Any]:
        """The Run's settings as the controls hold them (every setting).

        Raises:
            ValueError: A value that is not the setting's.
        """
        return run_settings(self.model, {c.setting.name: c.value() for c in self.controls})

    def _run(self) -> None:
        self.run.emit(self.model.id, self.settings())
        for c in self.controls:
            c.edited = False

    def _stop(self) -> None:
        if self.model.attempt:
            self.agent_stop.emit(self.model.id, self.model.attempt)
        elif self.model.job is not None:
            self.stop.emit(self.model.job.job_id)


class BlockPanel(QWidget):
    """The generic panel of one block (the module docstring)."""

    run = pyqtSignal(str, str, object)  # block, step, settings
    stop = pyqtSignal(str)
    agent_stop = pyqtSignal(str, str)  # block, attempt id
    pick = pyqtSignal(str, str, str, str)  # block, step, pick, value
    confirm = pyqtSignal(str, object, bool)  # block, settings or None, empty
    undo = pyqtSignal(str, str, bool)  # block, draft, redo
    website = pyqtSignal(str, str)  # block, step ("" for the block)

    def __init__(self, model: BlockModel, words: Words, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.words = words
        self.model = model
        self.shape = shape_of(model)
        layout = QVBoxLayout(self)
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        self.chip = QLabel()
        self.needs = QLabel()
        self.needs.setWordWrap(True)
        layout.addWidget(self.title)
        layout.addWidget(self.chip)
        layout.addWidget(self.needs)
        self.cards: dict[str, StepCard] = {}
        for step in model.steps:
            card = StepCard(step, words)
            card.run.connect(lambda sid, settings: self.run.emit(self.model.id, sid, settings))
            card.stop.connect(self.stop.emit)
            card.agent_stop.connect(lambda _sid, attempt: self.agent_stop.emit(self.model.id, attempt))
            card.pick.connect(lambda sid, name, value: self.pick.emit(self.model.id, sid, name, value))
            card.website.connect(lambda sid: self.website.emit(self.model.id, sid))
            self.cards[step.id] = card
            layout.addWidget(card)
        history = QHBoxLayout()
        self.undo_buttons: dict[str, tuple[QPushButton, QPushButton]] = {}
        for d in model.drafts:
            u = QPushButton(words.t("plugin.panel.undo", draft=d.id))
            r = QPushButton(words.t("plugin.panel.redo", draft=d.id))
            u.clicked.connect(lambda _c=False, draft=d.id: self.undo.emit(self.model.id, draft, False))
            r.clicked.connect(lambda _c=False, draft=d.id: self.undo.emit(self.model.id, draft, True))
            self.undo_buttons[d.id] = (u, r)
            history.addWidget(u)
            history.addWidget(r)
        history.addStretch(1)
        layout.addLayout(history)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(line)
        self.confirm_line = QLabel()
        self.confirm_line.setWordWrap(True)
        self.confirm_button = QPushButton()
        self.confirm_button.clicked.connect(self._confirm)
        self.empty_button = QPushButton(words.t("plugin.panel.confirm_empty"))
        self.empty_button.clicked.connect(lambda: self.confirm.emit(self.model.id, None, True))
        layout.addWidget(self.confirm_line)
        row = QHBoxLayout()
        row.addWidget(self.confirm_button)
        row.addWidget(self.empty_button)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)
        self.update_model(model)

    def update_model(self, model: BlockModel) -> bool:
        """Show a new view of the block; False when its shape changed (the dock then makes a new panel)."""
        if shape_of(model) != self.shape:
            return False
        self.model = model
        self.title.setText(model.title)
        self.chip.setText(model.chip_word)
        self.needs.setText(model.needs)
        self.needs.setVisible(bool(model.needs))
        for step in model.steps:
            self.cards[step.id].update_model(step)
        for d in model.drafts:
            u, r = self.undo_buttons[d.id]
            u.setEnabled(d.can_undo and not d.locked)
            r.setEnabled(d.can_redo and not d.locked)
            u.setVisible(d.can_undo or d.can_redo)
            r.setVisible(d.can_undo or d.can_redo)
        c = model.confirm
        self.confirm_line.setVisible(c is not None)
        self.confirm_button.setVisible(c is not None)
        self.empty_button.setVisible(c is not None and c.empty)
        if c is not None:
            self.confirm_line.setText(c.line)
            self.confirm_button.setText(c.label)
            self.confirm_button.setEnabled(c.enabled)
            self.empty_button.setEnabled(c.enabled)
        return True

    def _confirm(self) -> None:
        c = self.model.confirm
        if c is None:
            return
        settings = self.cards[c.settings_of].settings() if c.settings_of in self.cards else None
        step = next((s for s in self.model.steps if s.id == c.step), None)
        held = confirm_held(c, step, settings, self.words)
        if held:  # the gate the server tells (restore's: with the switch on, a current Run first)
            self.confirm_line.setText(held)
            return
        self.confirm.emit(self.model.id, settings, False)
