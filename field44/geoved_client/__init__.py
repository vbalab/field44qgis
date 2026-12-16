# geoved_client, the API client of a field44 server (vendored into the field44 QGIS plugin).
# Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""``geoved_client``: a pure-Python client of the field44 (MapMaven) API v1 (README.md beside this package).

Standard library only, and nothing of ``geology``: it is vendored as a top-level package into the public QGIS plugin
(GPL), so every import inside it is relative (the package's one local convention, STY-12). Its route table
(``_routes.py``) is generated from the server's registry by ``python -m geology.mapmaven.cli.clientgen``.

    from geoved_client import Client

    api = Client("https://seg.example.org", key)              # a key the owner issued
    sheet = api.upload("N-46-IX.png")["map"]
    api.confirm(sheet["map_id"], "restore", settings={"restore": False})
    api.run(sheet["map_id"], "frame", "mask")                  # waits for the job
    api.confirm(sheet["map_id"], "frame")
    api.download(sheet["map_id"], "N-46-IX.zip")
"""

from ._routes import ROUTES
from ._spec import RouteSpec
from ._version import __version__
from .client import Client, new_key
from .errors import ApiError, GeovedError, JobFailed, TransportError
from .transport import Reply, Transport, UrllibTransport

__all__ = [
    "ROUTES",
    "ApiError",
    "Client",
    "GeovedError",
    "JobFailed",
    "Reply",
    "RouteSpec",
    "Transport",
    "TransportError",
    "UrllibTransport",
    "__version__",
    "new_key",
]
