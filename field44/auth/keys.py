# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The key in QGIS's authentication database (``QgsAuthManager``): one ``APIHeader`` configuration per server that
sends ``Authorization: Bearer gvk_…`` with every request naming it. The plugin keeps only the configuration's id
(:class:`~field44.settings.Settings`); the key is never written to a setting, a project, a log or a layer's source,
and the plugin drops its own copy as soon as it is stored. QGIS's master password protects the database: QGIS asks for
it itself when it needs it.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from qgis.core import QgsApplication, QgsAuthMethodConfig

__all__ = ["KEY_SHAPE", "KeyStore", "looks_like_key"]

#: A key's shape (``gvk_<12 base32>_<43 url-safe base64>``): checked before anything is stored or sent.
KEY_SHAPE = re.compile(r"gvk_[a-z2-7]{12}_[A-Za-z0-9_-]{43}")
_METHOD = "APIHeader"


def looks_like_key(text: str) -> bool:
    """Whether ``text`` (trimmed) has a key's shape."""
    return KEY_SHAPE.fullmatch(text.strip()) is not None


class KeyStore:
    """The keys in QGIS's authentication database (the module docstring)."""

    def __init__(self) -> None:
        self._am = QgsApplication.authManager()

    def store(self, server: str, key: str) -> str:
        """Store ``key`` for ``server``; the new configuration's id.

        Raises:
            ValueError: Not a key's shape.
            RuntimeError: QGIS refused to store it (no master password given, a locked database).
        """
        key = key.strip()
        if not looks_like_key(key):
            raise ValueError("not a key")
        cfg = QgsAuthMethodConfig()
        cfg.setName(f"field44 {urlsplit(server).netloc or server}")
        cfg.setMethod(_METHOD)
        cfg.setConfig("Authorization", f"Bearer {key}")
        stored = self._am.storeAuthenticationConfig(cfg)
        if isinstance(stored, tuple):  # some bindings answer (ok, cfg)
            ok = bool(stored[0])
            if len(stored) > 1 and isinstance(stored[1], QgsAuthMethodConfig):
                cfg = stored[1]
        else:
            ok = bool(stored)
        if not ok or not cfg.id():
            raise RuntimeError("QGIS's authentication database refused the key")
        return str(cfg.id())

    def exists(self, cfg_id: str) -> bool:
        """Whether the configuration ``cfg_id`` is still in the database."""
        return bool(cfg_id) and cfg_id in self._am.configIds()

    def remove(self, cfg_id: str) -> None:
        """Remove the configuration (sign-out): the key leaves QGIS."""
        if self.exists(cfg_id):
            self._am.removeAuthenticationConfig(cfg_id)
