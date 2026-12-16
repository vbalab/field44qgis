# geoved_client, the API client of a field44 server (vendored into the field44 QGIS plugin).
# Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The client's version: sent as ``X-Geoved-Client: python/<version>`` (the server refuses one older than its
``capabilities.clients.python`` with 426 ``upgrade_required``)."""

__version__ = "0.1.0"
