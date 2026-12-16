# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The plugin's suite without QGIS (C6.1 tier 2): its ``core`` modules, the vendored client's use and the packaging, in
a plain Python. The plugin is imported as the top-level package ``field44`` it is in QGIS: the tree's root (this
directory's parent) goes first on ``sys.path``. Nothing here imports Qt or QGIS."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
