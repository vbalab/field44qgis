# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""Words: the server's dictionaries (``GET /api/v1/words/<lang>``) over the plugin's own (:mod:`.own_words`).

A key is looked up in the language of now, then in English, first in the server's words and then in the plugin's own;
a key found nowhere is shown as ``[key]`` and said once to the log (a missing word is a bug, not a crash). A value is a
string with ``{name}`` placeholders, or a plural picked by the variable ``n`` with the language's rules (CLDR's
integer categories: English ``one``/``other``; Russian ``one``/``few``/``many``, ``other`` for a fraction). The plugin
never builds a sentence from parts: a line is one key with its variables.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

from .own_words import OWN

__all__ = ["LANGS", "Words", "plural_category"]

#: The languages the server and the plugin speak.
LANGS = ("ru", "en")
_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def plural_category(lang: str, n: Any) -> str:  # noqa: ANN401 - a number, or what was given as one
    """The plural category of ``n`` in ``lang`` (the module docstring)."""
    try:
        number = float(n)
    except (TypeError, ValueError):
        return "other"
    if number != int(number):
        return "other"
    i = abs(int(number))
    if lang == "ru":
        if i % 10 == 1 and i % 100 != 11:
            return "one"
        if 2 <= i % 10 <= 4 and not 12 <= i % 100 <= 14:
            return "few"
        return "many"
    return "one" if i == 1 else "other"


def _fill(text: str, values: Mapping[str, Any]) -> str:
    return _PLACEHOLDER.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), text)


class Words:
    """The words of one server in one language (the module docstring).

    Args:
        lang: ``ru`` or ``en``.
        server: Language -> the server's words (``{lang: {key: value}}``); empty before sign-in.
        missing: Called once per missing key (the log).
    """

    def __init__(
        self,
        lang: str,
        server: Mapping[str, Mapping[str, Any]] | None = None,
        *,
        missing: Callable[[str], None] | None = None,
    ) -> None:
        if lang not in LANGS:
            raise ValueError(f"no language {lang!r}")
        self.lang = lang
        self._server = {k: dict(v) for k, v in (server or {}).items()}
        self._missing = missing
        self._said: set[str] = set()

    def with_lang(self, lang: str) -> Words:
        """The same dictionaries in another language."""
        return Words(lang, self._server, missing=self._missing)

    def _lookup(self, key: str) -> tuple[Any, str] | None:
        for lang in (self.lang, "en"):
            for table in (self._server.get(lang, {}), OWN[lang]):
                if key in table:
                    return table[key], lang
        return None

    def has(self, key: str) -> bool:
        """Whether ``key`` has words in either language."""
        return self._lookup(key) is not None

    def t(self, key: str, **values: Any) -> str:  # noqa: ANN401 - placeholders take any value
        """The words of ``key``, placeholders filled from ``values`` (a plural picked by ``n``)."""
        found = self._lookup(key)
        if found is None:
            if key not in self._said:
                self._said.add(key)
                if self._missing is not None:
                    self._missing(key)
            return f"[{key}]"
        value, lang = found
        if isinstance(value, Mapping):
            value = (
                value.get(plural_category(lang, values.get("n", 0)))
                or value.get("other")
                or next(iter(value.values()), "")
            )
        return _fill(str(value), values)

    def first(self, *keys: str, default: str = "", **values: Any) -> str:  # noqa: ANN401 - as t
        """The words of the first of ``keys`` that has some, else ``default``."""
        for key in keys:
            if self.has(key):
                return self.t(key, **values)
        return default
