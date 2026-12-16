# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""Signing in to a server, without Qt: the capabilities and the version rules first, then who the key is, the block
catalogue and the words (C5.6, C5.8, C5.9). Run in a task by the dock (``session/server.py``); the server's tests run
it over a plain transport.

The key must be one the owner issued for QGIS (its client type ``qgis``): another program's key is refused here with
words, before anything else is read. A server that answers the plugin 426 ``upgrade_required`` on any call, or whose
capabilities say so, makes the plugin too old; one without the account route or the capabilities the plugin reads is
too old itself (:mod:`.version`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple

from ..geoved_client import ApiError, Client
from .version import CLIENT_NAME, PLUGIN_TOO_OLD, SERVER_TOO_OLD, Verdict, negotiate
from .words import LANGS

__all__ = ["ServerState", "WrongClient", "connect", "new_client"]


class WrongClient(Exception):
    """The key was issued for another program (``client``), or is not a key at all (a session)."""

    def __init__(self, client: str) -> None:
        super().__init__(f"the key is for {client or 'no client'}, not {CLIENT_NAME}")
        self.client = client


class ServerState(NamedTuple):
    """What the plugin knows of a server after sign-in.

    Attributes:
        verdict: The version rules' answer (:func:`.version.negotiate`); nothing else is read unless it is ok.
        capabilities: ``GET /api/v1/capabilities``.
        me: ``GET /api/v1/me``: the account and the key (scopes, client type).
        catalog: ``GET /api/v1/blocks``: every block the key may use, in page order.
        words: Language -> the server's words.
    """

    verdict: Verdict
    capabilities: Mapping[str, Any]
    me: Mapping[str, Any]
    catalog: Mapping[str, Any]
    words: Mapping[str, Mapping[str, Any]]

    @property
    def blocks(self) -> dict[str, Mapping[str, Any]]:
        """The catalogue's blocks by id, in page order."""
        return {str(b["id"]): b for b in self.catalog.get("blocks") or () if isinstance(b, Mapping)}

    @property
    def features_page(self) -> int:
        """The largest page of features the server answers."""
        return int((self.capabilities.get("limits") or {}).get("features_page") or 2000)

    @property
    def raster_mode(self) -> str:
        """How the server says a GIS client reads a map's rasters (``stream`` or ``download``)."""
        return str((self.capabilities.get("rasters") or {}).get("mode") or "download")

    @property
    def username(self) -> str:
        """The account's name."""
        return str((self.me.get("user") or {}).get("username") or "")


def new_client(base_url: str, *, transport: Any, client: str) -> Client:  # noqa: ANN401 - any Transport
    """The shared client for ``base_url`` with no key of its own: ``transport`` authenticates each request."""
    return Client(base_url, None, client=client, transport=transport)


def connect(api: Client) -> ServerState:
    """Sign in through ``api`` (the module docstring).

    Raises:
        WrongClient: The key is not a QGIS key.
        ApiError: Any refusal but those that make a verdict (``key_refused``, a scope missing, a budget, ...).
        TransportError: No answer.
    """
    empty: Mapping[str, Any] = {}
    try:
        capabilities = api.meta_capabilities()
    except ApiError as err:
        if err.code == "upgrade_required":
            return ServerState(
                Verdict(PLUGIN_TOO_OLD, minimum=str(err.extra.get("minimum", ""))), empty, empty, empty, empty
            )
        raise
    verdict = negotiate(capabilities)
    if not verdict.ok:
        return ServerState(verdict, capabilities, empty, empty, empty)
    try:
        me = api.me_read()
    except ApiError as err:
        if err.status == 404 and err.code in ("not_found", "http"):
            return ServerState(Verdict(SERVER_TOO_OLD, missing=("GET /api/v1/me",)), capabilities, empty, empty, empty)
        raise
    key = me.get("key") or {}
    if str(key.get("client") or "") != CLIENT_NAME:
        raise WrongClient(str(key.get("client") or ""))
    catalog = api.meta_blocks()
    words = {lang: (api.meta_words(lang).get("words") or {}) for lang in LANGS}
    return ServerState(verdict, capabilities, me, catalog, words)
