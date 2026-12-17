# geoved_client, the API client of a field44 server (vendored into the field44 QGIS plugin).
# Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The API client: :class:`Client`, one method per route (``_routes.py``) and the main flows on top.

Every request carries the key (``Authorization: Bearer gvk_…``; with ``key=None`` the transport adds its own) and the
client's name and version (``X-Geoved-Client``). An answer of status 400 or more is raised as :class:`~.errors.ApiError` (``status``, ``code``,
``message``, ``extra``: the server's error ``{error, code, ...}``), and so is a redirect, which is never followed (the
key is sent to no other address); a JSON answer is returned parsed, any other its bytes. A request that may be sent again safely (a GET, or a POST carrying an ``Idempotency-Key``) is retried when the
server says it is busy and when to come back: 429 or 503 with ``Retry-After``, and 409 ``idempotency_in_progress``
(the same request still being answered) — at most ``retries`` times, each wait at most ``max_wait_s``. The flows
(:meth:`Client.upload`, :meth:`Client.run`, :meth:`Client.download`) send a fresh ``Idempotency-Key`` of their own, so
their retries never upload or run twice.
"""

from __future__ import annotations

import email.utils
import json as jsonlib
import time
import urllib.parse
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._routes import ROUTES, RouteMethods
from ._spec import RouteSpec
from ._version import __version__
from .errors import ApiError, GeovedError, JobFailed
from .multipart import encode, file_part
from .transport import Transport, UrllibTransport

__all__ = ["Client", "new_key"]

#: The states a job ends in.
_ENDED = ("done", "failed")
#: The busy statuses a retry answers, with ``Retry-After``.
_BUSY = (429, 503)


def new_key() -> str:
    """A fresh ``Idempotency-Key`` (32 random hex digits)."""
    return uuid.uuid4().hex


def _retry_after(value: str | None) -> float | None:
    """``Retry-After`` in seconds (a number of seconds, or an HTTP date), or None when absent or unreadable."""
    if not value:
        return None
    text = value.strip()
    if text.isdigit():
        return float(text)
    try:
        when = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)  # noqa: UP017 - datetime.UTC is Python 3.11's
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())  # noqa: UP017 - as above


def _error_code(headers: Mapping[str, str], body: bytes) -> str | None:
    if not headers.get("content-type", "").startswith("application/json"):
        return None
    try:
        data = jsonlib.loads(body.decode("utf-8"))
    except ValueError:
        return None
    code = data.get("code") if isinstance(data, dict) else None
    return code if isinstance(code, str) else None


def _query_value(value: Any) -> str:  # noqa: ANN401 - a query parameter's value
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (list, tuple)):  # noqa: UP038 - the plugin's Python may be older than 3.10
        return ",".join(str(v) for v in value)
    return str(value)


def _without_canaries(reply: Any) -> Any:  # noqa: ANN401 - any JSON
    """``reply`` without the rows a list flags ``"c": 1`` (the site's kit drops them too, ``kit/api.js``): a list shows
    one only to a request that asks beyond this client's paging, and opening it locks the account."""
    if not isinstance(reply, dict):
        return reply
    out = reply
    for member, value in reply.items():
        if isinstance(value, list) and any(isinstance(row, dict) and row.get("c") == 1 for row in value):
            if out is reply:
                out = dict(reply)
            out[member] = [row for row in value if not (isinstance(row, dict) and row.get("c") == 1)]
    return out


class Client(RouteMethods):
    """A client of one server, signed in with one key (the module docstring).

    Args:
        base_url: The server (``https://seg.example.org``), without ``/api/v1``.
        key: The API key the owner issued (``gvk_<id>_<secret>``): never logged, never in ``repr``. None: the client
            sends no ``Authorization`` and the transport authenticates each request itself (the QGIS plugin's, from
            QGIS's own credential store, so the key never sits in the plugin's memory).
        client: What it sends as ``X-Geoved-Client`` (``<name>/<version>``; the QGIS plugin names itself).
        transport: How requests travel (default :class:`~.transport.UrllibTransport`, the environment's proxies).
        timeout: Seconds a request may take.
        retries: How many times a busy answer is retried (the module docstring).
        max_wait_s: The longest wait before a retry, s (a longer ``Retry-After`` is cut to it).
        sleep: How to wait (tests pass their own).
    """

    def __init__(
        self,
        base_url: str,
        key: str | None,
        *,
        client: str = f"python/{__version__}",
        transport: Transport | None = None,
        timeout: float = 60.0,
        retries: int = 4,
        max_wait_s: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._key = key
        self.client = client
        self._transport: Transport = transport if transport is not None else UrllibTransport()
        self.timeout = float(timeout)
        self.retries = int(retries)
        self.max_wait_s = float(max_wait_s)
        self._sleep = sleep

    def __repr__(self) -> str:
        return f"Client({self.base_url!r}, client={self.client!r})"

    # ---- one route ----------------------------------------------------------------------------------------------

    def url(self, name: str, path: Mapping[str, Any] | None = None, query: Mapping[str, Any] | None = None) -> str:
        """The whole URL of the route ``name`` with its path's variables (each one escaped) and ``query``.

        Raises:
            ValueError: No such route, or a variable of its path is missing.
        """
        spec = self._spec(name)
        values = dict(path or {})

        def fill(found: str) -> str:
            if found not in values:
                raise ValueError(f"{name} needs {found!r}")
            safe = "/" if found in spec.wide else ""
            return urllib.parse.quote(str(values[found]), safe=safe)

        parts = spec.path.split("{")
        built = parts[0] + "".join(fill(p.split("}", 1)[0]) + p.split("}", 1)[1] for p in parts[1:])
        given = {k: _query_value(v) for k, v in (query or {}).items() if v is not None}
        return f"{self.base_url}{built}" + (f"?{urllib.parse.urlencode(given)}" if given else "")

    def call(
        self,
        name: str,
        *,
        path: Mapping[str, Any] | None = None,
        query: Mapping[str, Any] | None = None,
        json: Any = None,  # noqa: ANN401 - any JSON body
        data: Mapping[str, Any] | None = None,
        files: Mapping[str, Any] | None = None,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        raw: bool = False,
    ) -> Any:  # noqa: ANN401 - the route's JSON, or its bytes
        """Call the route ``name`` (its registry name: ``blocks.run``) and return its answer.

        Args:
            name: The route.
            path: Its path's variables (``{"map_id": ...}``).
            query: Query parameters (None values left out; a list is sent comma-separated).
            json: A JSON body.
            data: A form's text fields (sent as ``multipart/form-data`` with ``files``).
            files: A form's files: ``{"file": (name, bytes[, type])}`` or a list of them.
            idempotency_key: Its ``Idempotency-Key`` (only a route that takes one: ``RouteSpec.idempotent``).
            timeout: Seconds it may take (default: the client's).
            raw: The answer's bytes as they came, whatever its type (a file: a JSON file stays byte for byte the
                server's), ``b""`` for an empty one.

        Returns:
            The parsed JSON answer, None for an empty one, else the answer's bytes (with ``raw``: always its bytes).

        Raises:
            ApiError: The server refused (status 400 or more), or redirected (never followed).
            TransportError: No answer.
            ValueError: No such route, a JSON body and a form at once, or a key for a route that takes none.
        """
        spec = self._spec(name)
        headers = {"X-Geoved-Client": self.client, "Accept": "application/json"}
        if self._key is not None:
            headers["Authorization"] = f"Bearer {self._key}"
        body: bytes | None = None
        if json is not None and (data is not None or files is not None):
            raise ValueError("a request has a JSON body or a form, not both")
        if json is not None:
            body = jsonlib.dumps(json).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif data is not None or files is not None:
            body, headers["Content-Type"] = encode(data or {}, files or {})
        elif spec.method in ("POST", "PUT", "PATCH"):
            body, headers["Content-Type"] = b"{}", "application/json"
        if idempotency_key is not None:
            if not spec.idempotent:
                raise ValueError(f"{name} takes no Idempotency-Key")
            headers["Idempotency-Key"] = idempotency_key
        safe = spec.method == "GET" or idempotency_key is not None
        status, answer, content = self._send(
            spec.method, self.url(name, path, query), headers, body, safe=safe, timeout=timeout or self.timeout
        )
        if status >= 300:  # a redirect is not followed (the key stays with this server): it is no answer
            raise ApiError.from_reply(status, content)
        if raw:
            return bytes(content)
        if not content:
            return None
        if answer.get("content-type", "").startswith("application/json"):
            return _without_canaries(jsonlib.loads(content.decode("utf-8")))
        return content

    def _spec(self, name: str) -> RouteSpec:
        spec = ROUTES.get(name)
        if spec is None:
            raise ValueError(f"no route {name!r} in this client")
        return spec

    def _send(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None, *, safe: bool, timeout: float
    ) -> tuple[int, dict[str, str], bytes]:
        """One request, retried while the server is busy and says when to come back (a ``safe`` one only)."""
        tries = 0
        while True:
            status, raw, content = self._transport.request(method, url, headers, body, timeout)
            answer = {k.lower(): v for k, v in raw.items()}
            wait = _retry_after(answer.get("retry-after"))
            busy = status in _BUSY or (status == 409 and _error_code(answer, content) == "idempotency_in_progress")
            if not (safe and busy and wait is not None and tries < self.retries):
                return status, answer, content
            tries += 1
            self._sleep(min(wait, self.max_wait_s))

    # ---- the main flows -------------------------------------------------------------------------------------------

    def upload(
        self,
        file: Any,  # noqa: ANN401 - a path or bytes
        *,
        name: str | None = None,
        folder_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Upload one sheet (a path, or bytes with ``name``) into the library folder ``folder_id`` (its public id, as
        ``folders_list`` names it; None: the root): its result ``{name, state, map, error}``, ``state`` ``created`` or
        ``duplicate`` (the library had the same bytes: ``map`` is that one).

        Raises:
            ApiError: The upload, or this file on its own line (status 200, the file's own ``code``), was refused.
        """
        part = file_part(file, name)
        answer = self.call(
            "maps.upload",
            data={"folder_id": folder_id},
            files={"file": part},
            idempotency_key=idempotency_key or new_key(),
        )
        result: dict[str, Any] = answer["results"][0]
        if result.get("state") == "refused":
            error = result.get("error") or {}
            extra = {k: v for k, v in error.items() if k not in ("error", "code")}
            raise ApiError(200, str(error.get("code") or "refused"), str(error.get("error") or ""), extra)
        return result

    def wait(
        self, map_id: str, job: Mapping[str, Any] | str, *, poll_s: float = 0.5, timeout_s: float = 900.0
    ) -> dict[str, Any]:
        """Poll the job (a ``JobView`` or its id, an opaque text) of the map until it ends; its last ``JobView``.

        Raises:
            JobFailed: It ended ``failed``.
            GeovedError: It did not end within ``timeout_s``.
        """
        view: dict[str, Any] = dict(job) if isinstance(job, Mapping) else self.jobs_read(map_id, str(job))
        deadline = time.monotonic() + timeout_s
        while view.get("state") not in _ENDED:
            if time.monotonic() > deadline:
                raise GeovedError(f"job {view.get('job_id')} did not end within {timeout_s:.0f} s")
            self._sleep(poll_s)
            view = self.jobs_read(map_id, str(view["job_id"]))
        if view.get("state") == "failed":
            raise JobFailed(view)
        return view

    def run(
        self,
        map_id: str,
        block: str,
        step: str,
        *,
        settings: Mapping[str, Any] | None = None,
        replace: str | None = None,
        wait: bool = True,
        poll_s: float = 0.5,
        timeout_s: float = 900.0,
    ) -> dict[str, Any]:
        """▶ Run a step of a block: its job, ended when ``wait`` (:meth:`wait`).

        Args:
            map_id: The map.
            block: The block (``frame``).
            step: The step (``mask``).
            settings: The Run's settings (the block catalogue's, ``GET /api/v1/blocks``).
            replace: ``keep`` or ``overwrite`` the hand work a Run would replace (after a 409 ``replace_needed``).
            wait: Wait for the job to end.
            poll_s: How often to ask.
            timeout_s: How long to wait.

        Raises:
            ApiError: The Run was refused (``needs_input``, ``replace_needed`` ...).
            JobFailed: It ended ``failed``.
        """
        body: dict[str, Any] = {}
        if settings is not None:
            body["settings"] = dict(settings)
        if replace is not None:
            body["replace"] = replace
        job: dict[str, Any] = self.blocks_run(map_id, block, step, json=body, idempotency_key=new_key())
        return self.wait(map_id, job, poll_s=poll_s, timeout_s=timeout_s) if wait else job

    def confirm(
        self,
        map_id: str,
        block: str,
        *,
        revs: Mapping[str, int] | None = None,
        settings: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """✓ Confirm a block: its ``BlockView``. ``revs`` (``{draft: rev}``) default to the drafts' current ones.

        Raises:
            ApiError: Refused (``draft_changed`` when a draft moved since ``revs``, ``needs_input`` ...).
        """
        if revs is None:
            drafts = self.blocks_read(map_id, block).get("drafts") or {}
            revs = {name: int(draft["rev"]) for name, draft in drafts.items()}
        body: dict[str, Any] = {"revs": dict(revs)}
        if settings is not None:
            body["settings"] = dict(settings)
        view: dict[str, Any] = self.blocks_confirm(map_id, block, json=body)
        return view

    def download(
        self,
        map_id: str,
        dest: str | Path,
        *,
        formats: Sequence[str] | None = None,
        poll_s: float = 0.5,
        timeout_s: float = 900.0,
    ) -> Path:
        """Build the map's download (``formats``: ``gpkg``, ``tiff``, ``shp``, ``source``; every one by default), wait
        for it and write it to ``dest`` (a file; a directory gets ``<map_id>.zip``); the file written.

        Raises:
            ApiError: Refused.
            JobFailed: The build failed.
        """
        body = {} if formats is None else {"formats": list(formats)}
        job = self.export_run(map_id, json=body, idempotency_key=new_key())
        self.wait(map_id, job, poll_s=poll_s, timeout_s=timeout_s)
        content = self.maps_download(map_id, query={"formats": list(formats) if formats else None})
        target = Path(dest)
        if target.is_dir():
            target = target / f"{map_id}.zip"
        part = target.with_name(f"{target.name}.part")
        part.write_bytes(bytes(content))
        part.replace(target)
        return target

    def pages(
        self,
        name: str,
        *,
        path: Mapping[str, Any] | None = None,
        query: Mapping[str, Any] | None = None,
        limit: int = 100,
    ) -> Iterator[Any]:
        """Every item of the list the route ``name`` pages (``RouteSpec.page_items``), page by page.

        Raises:
            ValueError: The route pages no list.
            ApiError: A page was refused.
        """
        spec = self._spec(name)
        if spec.page_items is None or spec.page_next is None:
            raise ValueError(f"{name} pages no list")
        cursor: str | None = None
        while True:
            asked = {**(query or {}), "limit": limit, "cursor": cursor}
            page = self.call(name, path=path, query=asked)
            yield from page.get(spec.page_items) or []
            cursor = page.get(spec.page_next)
            if not cursor:
                return
