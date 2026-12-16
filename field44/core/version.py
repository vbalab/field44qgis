# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The plugin's version and the rules of who may talk to whom (version negotiation).

Every request names the plugin, ``X-Geoved-Client: qgis/<PLUGIN_VERSION>``. The server answers its capabilities
(``GET /api/v1/capabilities``): its API's major version, the oldest plugin it still answers (``clients.qgis``), its
limits and how a GIS client reads rasters. Three outcomes (:func:`negotiate`):

- **ok**: the plugin works.
- **plugin too old**: the server answers plugins from ``clients.qgis`` on (any call may also answer 426
  ``upgrade_required`` with ``minimum``): the dock shows one "update the plugin" card and stops.
- **server too old**: its API is not one the plugin speaks, or it lacks what the plugin reads first (the raster mode,
  the feature page, the account route): a card names what is missing.

A ``Deprecation`` or ``Sunset`` header on any answer (the transport keeps the newest) shows a banner with its date.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, NamedTuple

__all__ = ["API_MAJOR", "CLIENT_NAME", "PLUGIN_VERSION", "Verdict", "negotiate", "parse_version", "user_agent_name"]

#: The plugin's version: ``metadata.txt``'s too (a test holds them equal).
PLUGIN_VERSION = "0.5.3"
#: What the plugin calls itself in ``X-Geoved-Client`` (the server's ``capabilities.clients`` key).
CLIENT_NAME = "qgis"
#: The API major version the plugin speaks (``/api/v1``).
API_MAJOR = "1"
#: What a server must say in its capabilities for this plugin to work (the dotted paths into the reply).
_NEEDS = ("limits.features_page", "rasters.mode", "clients.qgis")
_VERSION = re.compile(r"(\d{1,4})\.(\d{1,4})\.(\d{1,4})(?:[-+.][0-9A-Za-z.+-]*)?")

OK = "ok"
PLUGIN_TOO_OLD = "plugin_too_old"
SERVER_TOO_OLD = "server_too_old"


class Verdict(NamedTuple):
    """What :func:`negotiate` says.

    Attributes:
        state: ``ok``, ``plugin_too_old`` or ``server_too_old``.
        minimum: The oldest plugin the server answers (``plugin_too_old``), else "".
        missing: What the server lacks (``server_too_old``): the API version it speaks, or a capability's path.
    """

    state: str
    minimum: str = ""
    missing: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """The plugin may work with this server."""
        return self.state == OK


def parse_version(text: str) -> tuple[int, int, int] | None:
    """``"0.3.1"`` -> ``(0, 3, 1)`` (a suffix after the third number is ignored); None for anything else."""
    found = _VERSION.fullmatch(str(text).strip())
    return None if found is None else (int(found[1]), int(found[2]), int(found[3]))


def _member(data: Mapping[str, Any], dotted: str) -> Any:  # noqa: ANN401 - any JSON value
    value: Any = data
    for part in dotted.split("."):
        if not isinstance(value, Mapping) or part not in value:
            return None
        value = value[part]
    return value


def negotiate(capabilities: Mapping[str, Any], *, version: str = PLUGIN_VERSION) -> Verdict:
    """Whether this plugin (``version``) and the server whose ``capabilities`` these are can work together (the
    module docstring)."""
    if str(capabilities.get("api", "")) != API_MAJOR:
        return Verdict(SERVER_TOO_OLD, missing=(f"api {API_MAJOR}",))
    missing = tuple(path for path in _NEEDS if _member(capabilities, path) is None)
    if missing:
        return Verdict(SERVER_TOO_OLD, missing=missing)
    minimum = str(_member(capabilities, f"clients.{CLIENT_NAME}"))
    need, have = parse_version(minimum), parse_version(version)
    if need is not None and (have is None or have < need):
        return Verdict(PLUGIN_TOO_OLD, minimum=minimum)
    return Verdict(OK)


def user_agent_name() -> str:
    """The plugin's ``X-Geoved-Client`` value."""
    return f"{CLIENT_NAME}/{PLUGIN_VERSION}"
