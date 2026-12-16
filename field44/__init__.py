# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
#
# This program is free software; you can redistribute it and/or modify it under the terms of the GNU General Public
# License as published by the Free Software Foundation; either version 2 of the License, or (at your option) any later
# version. This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the
# implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License (the file
# LICENSE) for more details.
"""field44: geological map sheets on a field44 server, in QGIS.

Run every step of a map's blocks on the server, see every result over the sheet in its own pixel system, confirm,
download. It works only with a key the server's owner issues (pasted once, kept in QGIS's authentication database).
All processing is the server's; the plugin reads, asks and shows.

Layout: ``core/`` decides without Qt (version rules, words, errors, the generic panel's model, the map list, feature
pages, sign-in), ``net/`` talks over QGIS's network stack in tasks, ``auth/`` keeps the key, ``session/`` holds the
server and the open map, ``layers/`` makes QGIS layers in the pixel system, ``ui/`` draws the dock, and
``geoved_client/`` is the server's own API client, vendored (generated from the server's routes: never edit it here).
"""


def classFactory(iface):  # noqa: ANN001, ANN201, N802 - QGIS's entry point, by its name
    """QGIS's entry point: the plugin over ``iface`` (nothing is imported before QGIS asks)."""
    from .plugin import Field44Plugin

    return Field44Plugin(iface)
