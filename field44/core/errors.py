# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""How a failure is said: the code's words first, then the server's own sentence as the detail, then what to do.

The code's words are the server's (``err.<code>``, the site's own line for it), else the plugin's (``plugin.err.<code>``
for the transport's failures); the advice is the plugin's for the codes a client acts on (``plugin.adv.<code>``: a key
refused, a scope missing, an update, a budget), else none. The server's sentence is shown as it is (English by
convention): it is the detail, never the headline.
"""

from __future__ import annotations

from typing import NamedTuple

from ..geoved_client import ApiError, GeovedError, JobFailed, TransportError
from .words import Words

__all__ = ["Described", "code_of", "describe"]


class Described(NamedTuple):
    """A failure in words.

    Attributes:
        code: Its machine code (``scope_missing``, ``network`` ...).
        headline: What happened, in the person's language.
        detail: The server's own sentence (or the transport's), "" when none.
        advice: What to do, "" when nothing.
        request_id: The server's request id when the answer named one, else "".
    """

    code: str
    headline: str
    detail: str
    advice: str
    request_id: str = ""


def code_of(error: BaseException) -> str:
    """The machine code of ``error``: an answer's ``code``, a job's error code, ``network`` for no answer."""
    if isinstance(error, ApiError):
        return error.code
    if isinstance(error, JobFailed):
        return error.code or "job"
    if isinstance(error, TransportError):
        return "network"
    return "unknown"


def describe(error: BaseException, words: Words) -> Described:
    """``error`` in words (the module docstring)."""
    code = code_of(error)
    if isinstance(error, ApiError):
        detail = error.message
        values = {k: v for k, v in error.extra.items() if isinstance(v, (str, int, float))}  # noqa: UP038 - 3.9
    elif isinstance(error, JobFailed):
        detail = error.message
        values = {}
    elif isinstance(error, GeovedError):
        detail = str(error)
        values = {}
    else:
        detail = f"{type(error).__name__}: {error}"
        values = {}
    fallback = words.t("plugin.err.job") if isinstance(error, JobFailed) else words.t("plugin.err.unknown")
    headline = words.first(f"err.{code}", f"plugin.err.{code}", default=fallback, **values)
    advice = words.first(f"plugin.adv.{code}", default="", **values)
    request_id = ""
    if isinstance(error, ApiError):
        request_id = str(error.extra.get("request_id") or "")
    return Described(code=code, headline=headline, detail=detail, advice=advice, request_id=request_id)
