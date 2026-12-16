# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The sign-in dialog: the server's address and the pasted key (C5.6). It checks their shape only; the dock stores the
key in QGIS's database and asks the server who it is (``ServerSession.sign_in``)."""

from __future__ import annotations

from urllib.parse import urlsplit

from qgis.PyQt.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from ..core.words import Words
from .keys import looks_like_key

__all__ = ["SignInDialog", "server_address_ok"]

#: Hosts a plain-HTTP address may name (a server on this machine: tests, a local staging pair).
_LOOPBACK = ("localhost", "127.0.0.1", "::1")


def server_address_ok(address: str) -> bool:
    """Whether ``address`` may be signed in to: ``https://<host>``, or ``http://`` to this machine."""
    parts = urlsplit(address.strip())
    if not parts.netloc or parts.query or parts.fragment:
        return False
    return parts.scheme == "https" or (parts.scheme == "http" and (parts.hostname or "") in _LOOPBACK)


class SignInDialog(QDialog):
    """Asks the server's address and the key (the module docstring).

    Args:
        words: The plugin's words.
        server: The address to offer.
        parent: The parent widget.
    """

    def __init__(self, words: Words, server: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.words = words
        self.setWindowTitle(words.t("plugin.signin.title"))
        self.server = QLineEdit(server)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("gvk_…")
        hint = QLabel(words.t("plugin.signin.key_hint"))
        hint.setWordWrap(True)
        need = QLabel(words.t("plugin.signin.need_key"))
        need.setWordWrap(True)
        master = QLabel(words.t("plugin.signin.master"))
        master.setWordWrap(True)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        form = QFormLayout()
        form.addRow(words.t("plugin.signin.server"), self.server)
        form.addRow(words.t("plugin.signin.key"), self.key)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok is not None:
            ok.setText(words.t("plugin.signin.button"))
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(need)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addWidget(master)
        layout.addWidget(self.status)
        layout.addWidget(buttons)

    def _accept(self) -> None:
        if not server_address_ok(self.server.text()):
            self.status.setText(self.words.t("plugin.signin.bad_url"))
            return
        if not looks_like_key(self.key.text()):
            self.status.setText(self.words.t("plugin.signin.bad_key"))
            return
        self.accept()

    def take_key(self) -> str:
        """The pasted key, once: the field is cleared, so the dialog holds it no longer than needed."""
        key = self.key.text().strip()
        self.key.clear()
        return key

    def address(self) -> str:
        """The server's address, without a trailing slash."""
        return self.server.text().strip().rstrip("/")
