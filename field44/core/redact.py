# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""What never reaches a log line or the diagnostics: keys (``gvk_…``, any ``Bearer`` value), raster grant tokens (the
path segment after ``/r/``, plain or percent-encoded inside a ``/vsicurl`` source) and coordinates (the list after a
``coordinates`` or ``points`` member, a ``bbox=`` query)."""

from __future__ import annotations

import re

__all__ = ["redact"]

_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"gvk_[A-Za-z0-9_-]+"), "gvk_…"),
    (re.compile(r"(?i)(bearer\s+)\S+"), r"\1…"),
    (re.compile(r"(/r/)[A-Za-z0-9_-]{16,}"), r"\1…"),
    (re.compile(r"(?i)(%2Fr%2F)[A-Za-z0-9_-]{16,}"), r"\1…"),
    (re.compile(r"(bbox=)[-0-9.,eE%C]+"), r"\1…"),
)
_LISTS = re.compile(r"""(["']?(?:coordinates|points)["']?\s*[:=]\s*)\[""")


def _lists(text: str) -> str:
    """``text`` with the bracketed list after each ``coordinates`` / ``points`` member as ``[…]`` (balanced brackets;
    an unclosed one is cut to the end)."""
    out: list[str] = []
    at = 0
    for found in _LISTS.finditer(text):
        if found.start() < at:
            continue
        depth, i = 0, found.end() - 1
        while i < len(text):
            if text[i] == "[":
                depth += 1
            elif text[i] == "]":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        out.append(text[at : found.end() - 1] + "[…]")
        at = i + 1
    out.append(text[at:])
    return "".join(out)


def redact(text: str) -> str:
    """``text`` with every key, grant token and coordinate list replaced by ``…`` (the module docstring)."""
    out = _lists(str(text))
    for pattern, replacement in _RULES:
        out = pattern.sub(replacement, out)
    return out
