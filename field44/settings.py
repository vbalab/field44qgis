# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The plugin's settings, in QGIS's own (``QgsSettings`` under ``field44/``): the server's address, the id of the
QGIS authentication configuration that holds the key (never the key), the language, the raster mode, the working
folder and the poll floor (C5.7)."""

from __future__ import annotations

from pathlib import Path

from qgis.core import QgsApplication, QgsSettings

__all__ = ["DEFAULT_SERVER", "RASTER_MODES", "Settings"]

#: The address the sign-in dialog offers first (the person may name another server).
DEFAULT_SERVER = "https://"
#: How the sheet is read: as the server says, always streamed, always downloaded whole.
RASTER_MODES = ("auto", "stream", "download")
_PREFIX = "field44"


class Settings:
    """The settings (the module docstring)."""

    def __init__(self) -> None:
        self._s = QgsSettings()

    def _get(self, name: str, default: str) -> str:
        value = self._s.value(f"{_PREFIX}/{name}", default)
        return default if value is None else str(value)

    def _set(self, name: str, value: str) -> None:
        self._s.setValue(f"{_PREFIX}/{name}", value)

    @property
    def server(self) -> str:
        """The server's address (no ``/api/v1``)."""
        return self._get("server", DEFAULT_SERVER)

    @server.setter
    def server(self, value: str) -> None:
        self._set("server", value.rstrip("/"))

    @property
    def authcfg(self) -> str:
        """The authentication configuration holding the key, "" when signed out."""
        return self._get("authcfg", "")

    @authcfg.setter
    def authcfg(self, value: str) -> None:
        self._set("authcfg", value)

    @property
    def language(self) -> str:
        """``follow`` (QGIS's), ``ru`` or ``en``."""
        value = self._get("language", "follow")
        return value if value in ("follow", "ru", "en") else "follow"

    @language.setter
    def language(self, value: str) -> None:
        self._set("language", value)

    def effective_language(self) -> str:
        """``ru`` or ``en``: the chosen one, or QGIS's own locale's when it follows QGIS (Russian for ``ru*``)."""
        chosen = self.language
        if chosen != "follow":
            return chosen
        locale = str(self._s.value("locale/userLocale", "") or "")
        if not locale:
            from qgis.PyQt.QtCore import QLocale

            locale = QLocale().name()
        return "ru" if locale.lower().startswith("ru") else "en"

    @property
    def raster_mode(self) -> str:
        """``auto`` (the server's word), ``stream`` or ``download``."""
        value = self._get("raster_mode", "auto")
        return value if value in RASTER_MODES else "auto"

    @raster_mode.setter
    def raster_mode(self, value: str) -> None:
        self._set("raster_mode", value)

    @property
    def poll_floor_s(self) -> float:
        """The shortest wait between two polls of a map, s."""
        try:
            return max(1.0, float(self._get("poll_floor_s", "5")))
        except ValueError:
            return 5.0

    def work_dir(self) -> Path:
        """The working folder (feature layers, downloaded rasters), in the QGIS profile unless set."""
        chosen = self._get("work_dir", "")
        root = Path(chosen) if chosen else Path(QgsApplication.qgisSettingsDirPath()) / "field44" / "work"
        root.mkdir(parents=True, exist_ok=True)
        return root
