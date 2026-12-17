# geoved_client, the API client of a field44 server (vendored into the field44 QGIS plugin).
# Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""How the client's requests travel: any object with one method, :meth:`Transport.request` (QGIS supplies its own,
over ``QgsBlockingNetworkRequest``, so its proxy and certificate settings apply); :class:`UrllibTransport` by default.
"""

from __future__ import annotations

import http.client
import ssl
import urllib.error
import urllib.request
from collections.abc import Mapping
from email.message import Message
from typing import IO, Protocol

from .errors import TransportError

__all__ = ["Reply", "Transport", "UrllibTransport"]

#: An answer: its status, its headers, its body.
Reply = tuple[int, Mapping[str, str], bytes]


class Transport(Protocol):
    """Sends one request and returns its answer, whatever its status (a 4xx or 5xx is an answer, not an error)."""

    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout: float,
    ) -> Reply:
        """One request.

        Args:
            method: The HTTP method.
            url: The whole URL.
            headers: The request's headers.
            body: Its body, or None.
            timeout: Seconds to wait for the answer.

        Raises:
            TransportError: No answer (no connection, a timeout).
        """
        ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is never followed: it is an answer the client reads (and refuses), so the key is never sent on to
    another address."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: Message,
        newurl: str,
    ) -> urllib.request.Request | None:
        """No new request (see the class)."""
        return None


class UrllibTransport:
    """:class:`Transport` over ``urllib`` (the standard library's).

    Args:
        proxies: ``{"https": "http://proxy:3128"}``; None: the environment's (``HTTPS_PROXY`` ...), ``{}``: none.
        context: The TLS context (None: the system's trust store).
    """

    def __init__(
        self,
        *,
        proxies: Mapping[str, str] | None = None,
        context: ssl.SSLContext | None = None,
    ) -> None:
        handlers: list[urllib.request.BaseHandler] = [
            urllib.request.ProxyHandler(None if proxies is None else dict(proxies)),
            urllib.request.HTTPSHandler(context=context),
            _NoRedirect(),
        ]
        self._opener = urllib.request.build_opener(*handlers)

    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout: float,
    ) -> Reply:
        """One request (see :class:`Transport`)."""
        req = urllib.request.Request(url, data=body, headers=dict(headers), method=method)
        try:
            with self._opener.open(req, timeout=timeout) as answer:
                return int(answer.status), dict(answer.headers.items()), answer.read()
        except urllib.error.HTTPError as err:
            try:
                with err:
                    return int(err.code), dict(err.headers.items()), err.read()
            except (http.client.HTTPException, OSError) as cut:  # the error's own body cut short
                raise TransportError(f"{method} {url}: {cut}") from cut
        except (urllib.error.URLError, http.client.HTTPException, OSError) as err:  # a reply cut short is one too
            raise TransportError(f"{method} {url}: {err}") from err
