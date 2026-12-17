# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The shared client's transport over QGIS's network stack (C5.3): ``QgsBlockingNetworkRequest``, so QGIS's proxy,
certificate and authentication settings apply, and it is safe in a task's thread.

The key is never in the plugin's hands after sign-in: the client is made with ``key=None`` and this transport names the
QGIS authentication configuration that holds it (``setAuthCfg``), so QGIS adds ``Authorization`` itself. Every answer
is returned whatever its status (a 4xx body is read: the client raises the API's error from it); no answer at all
raises :class:`TransportError`, and so does an answer cut short: a status came, but the connection failed before its
body ended (Qt's network or proxy error: :func:`_cut_short`), which was once returned as a whole answer, a
truncated zip or raster written as if complete (a bug hunt of 2026-12-16). The newest ``Deprecation`` / ``Sunset`` header the server sent is kept for the dock's
banner (:attr:`QgisTransport.sunset`).

Each request object is made by Python, so QGIS's virtual calls on it go through the Python bindings. When the request
ends, Qt destroys the request's own event loop, and while it holds that loop's signal lock it calls the request
object's ``disconnectNotify``. The bindings take the interpreter lock (the GIL) to look for a Python override of it.
Meanwhile the main thread holds the GIL while it deletes widgets (a map closed, a panel replaced) and waits for Qt's
signal locks: the two threads wait for each other forever, and QGIS freezes. The bindings remember a "no override"
answer per object, so :func:`_settled` asks that question once, right after the object is made, on this thread, which
holds the GIL then and no Qt lock; the call inside the request never needs the GIL again.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from typing import Any

from qgis.core import QgsBlockingNetworkRequest
from qgis.PyQt.QtCore import QByteArray, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

from ..geoved_client import TransportError
from ..geoved_client.transport import Reply

__all__ = ["QgisTransport"]


#: Qt's ``QNetworkReply.NetworkError`` codes of a connection that failed (1-99 the network's, 100-199 a proxy's): a body
#: cut short is one (``RemoteHostClosedError``). Never the protocol's (300-399): Qt files an HTTP 400 there
#: (``ProtocolInvalidOperationError``), an answer the client reads like every other HTTP error status (200-499).
_CUT_SHORT = (range(1, 200),)


def _cut_short(code: Any) -> bool:  # noqa: ANN401 - a Qt enum (Qt 6) or an int-like (Qt 5)
    """Whether Qt's reply error ``code`` (an enum on Qt 6, an int-like on Qt 5) says the answer did not arrive whole."""
    value = int(getattr(code, "value", code))  # Qt 6 enums carry .value
    return any(value in r for r in _CUT_SHORT)


def _nothing(*_args: object) -> None:
    """The slot :func:`_settled` connects and disconnects at once."""


def _settled(blocking: QgsBlockingNetworkRequest) -> QgsBlockingNetworkRequest:
    """``blocking`` with its bindings' answer to "does Python override ``disconnectNotify``?" already given (the module
    docstring): one connect and one disconnect from Python, which call ``connectNotify`` and ``disconnectNotify``
    outside Qt's locks."""
    blocking.finished.connect(_nothing)
    blocking.finished.disconnect(_nothing)
    return blocking


class QgisTransport:
    """:class:`geoved_client.Transport` over ``QgsBlockingNetworkRequest`` (the module docstring).

    Args:
        authcfg: The id of the authentication configuration that holds the key ("" sends none: before sign-in).
    """

    def __init__(self, authcfg: str) -> None:
        self.authcfg = authcfg
        self._lock = threading.Lock()
        self._sunset = ""

    @property
    def sunset(self) -> str:
        """The newest ``Sunset`` (else ``Deprecation``) date the server sent, "" when none."""
        with self._lock:
            return self._sunset

    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout: float,
    ) -> Reply:
        """One request (``Transport.request``). QGIS's own network timeout applies, not ``timeout``.

        Raises:
            TransportError: No answer (no connection, a TLS failure, QGIS's timeout).
        """
        req = QNetworkRequest(QUrl(url))
        for name, value in headers.items():
            if name.lower() == "authorization":
                continue  # the authentication configuration adds it: the plugin never sends a key itself
            req.setRawHeader(QByteArray(name.encode("latin-1")), QByteArray(value.encode("latin-1")))
        blocking = _settled(QgsBlockingNetworkRequest())
        if self.authcfg:
            blocking.setAuthCfg(self.authcfg)
        data = QByteArray(body or b"")
        verb = method.upper()
        if verb == "GET":
            blocking.get(req, True)
        elif verb == "POST":
            blocking.post(req, data)
        elif verb == "PUT":
            blocking.put(req, data)
        elif verb == "DELETE":
            blocking.deleteResource(req)
        elif verb == "HEAD":
            blocking.head(req)
        else:
            raise TransportError(f"{verb} is not a method QGIS's network stack sends")
        reply = blocking.reply()
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if status is None or int(status) == 0 or _cut_short(reply.error()):
            raise TransportError(f"{verb} {url.split('?', 1)[0]}: {blocking.errorMessage() or 'no answer'}")
        answer: dict[str, str] = {}
        for raw in reply.rawHeaderList():
            name = bytes(raw).decode("latin-1")
            answer[name] = bytes(reply.rawHeader(raw)).decode("latin-1")
        lower = {k.lower(): v for k, v in answer.items()}
        if "sunset" in lower or "deprecation" in lower:
            with self._lock:
                self._sunset = lower.get("sunset") or lower.get("deprecation") or ""
        return int(status), answer, bytes(reply.content())
