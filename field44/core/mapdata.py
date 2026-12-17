# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""A map's pictures and its download, without Qt (run in tasks by ``session/map.py``).

**The sheet** is a Cloud-Optimised GeoTIFF the server builds once per picture (C2.5). Streamed (``rasters.mode``
``stream``, the prototype's decision 4): a grant names it by a token in the URL's path, valid 15 minutes from its last
renewal (every ``renew_after_s``), and GDAL reads it by range requests through ``/vsicurl?empty_dir=yes&use_head=no``
(no side-car probing, no ``HEAD``). Downloaded (the fallback, or the person's setting): the whole file once into the
working folder. Either way the first ask may answer ``building`` with the build's job: it is waited for (cancellable
between polls), then asked again.

**The download** (C4.8) is the site's: build the formats chosen (``export/run``), wait for the job, fetch the zip; its
``.gpkg`` can be added to the project (in the pixel system for a map not on the Earth: the file's CRS is undefined).
"""

from __future__ import annotations

import re
import time
import zipfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ..geoved_client import Client, GeovedError, JobFailed, new_key

__all__ = [
    "build_export",
    "end_grant",
    "fetch_export",
    "gpkg_of",
    "grant",
    "raster_file",
    "renew_grant",
    "vsicurl",
    "wait_job",
]

_ENDED = ("done", "failed")


def wait_job(
    api: Client,
    map_id: str,
    job: Mapping[str, Any],
    *,
    cancelled: Callable[[], bool] = lambda: False,
    poll_s: float = 0.5,
    timeout_s: float = 900.0,
    progress: Callable[[Mapping[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """The job's last view once it ended (``progress`` sees each poll).

    Raises:
        JobFailed: It ended ``failed``.
        InterruptedError: ``cancelled`` said so (the server's job goes on: Stop is its own call).
        GeovedError: It did not end within ``timeout_s``.
    """
    view = dict(job)
    deadline = time.monotonic() + timeout_s
    while view.get("state") not in _ENDED:
        if cancelled():
            raise InterruptedError("waiting for the job was cancelled")
        if time.monotonic() > deadline:
            raise GeovedError(f"job {view.get('job_id')} did not end within {timeout_s:.0f} s")
        time.sleep(poll_s)
        view = api.jobs_read(map_id, str(view["job_id"]))
        if progress is not None:
            progress(view)
    if view.get("state") == "failed":
        raise JobFailed(view)
    return view


def _ready(
    api: Client, map_id: str, view: str, answer: Mapping[str, Any], cancelled: Callable[[], bool]
) -> Mapping[str, Any]:
    if answer.get("state") == "building" and isinstance(answer.get("job"), Mapping):
        wait_job(api, map_id, answer["job"], cancelled=cancelled)
        return {}
    return answer


def grant(api: Client, map_id: str, view: str, *, cancelled: Callable[[], bool] = lambda: False) -> dict[str, Any]:
    """A grant to stream the raster ``view`` (``sheet``, ``source``, ``legend``): the server's answer, its ``url`` the
    whole address on THIS client's server (the token is in ``path``; never logged).

    Raises:
        ApiError: Refused (``unknown_view``, a scope missing ...).
        JobFailed: The raster's build failed.
    """
    for _ in range(3):
        answer = api.rasters_grant(map_id, view)
        if _ready(api, map_id, view, answer, cancelled):
            found = dict(answer)
            found["url"] = f"{api.base_url}{answer['path']}"
            return found
    raise GeovedError(f"the raster {view} was not ready after its build")


def renew_grant(api: Client, map_id: str, grant_id: str) -> dict[str, Any]:
    """The grant renewed in place: 15 minutes more from now (never past its ``ends_at``).

    Raises:
        ApiError: 404 when it ended or is not this key's: ask a new grant.
    """
    answer: dict[str, Any] = api.rasters_renew(map_id, grant_id)
    return answer


def end_grant(api: Client, map_id: str, grant_id: str) -> None:
    """End the grant (the layer leaves the project, sign-out)."""
    api.rasters_end(map_id, grant_id)


def vsicurl(url: str) -> str:
    """GDAL's source for streaming ``url``: range requests only, no side-car names, no ``HEAD``."""
    return "/vsicurl?empty_dir=yes&use_head=no&url=" + quote(url, safe="")


def raster_file(
    api: Client, map_id: str, view: str, dest: Path, *, cancelled: Callable[[], bool] = lambda: False
) -> Path:
    """The raster ``view`` downloaded whole to ``dest`` (the fallback of streaming); ``dest``.

    Raises:
        ApiError: Refused (the ``raster`` budget class counts these).
    """
    for _ in range(3):
        meta = api.rasters_read(map_id, view)
        if not _ready(api, map_id, view, meta, cancelled):
            continue
        content = api.rasters_file(map_id, view, timeout=600.0)
        if isinstance(content, Mapping):  # 202: built again meanwhile
            _ready(api, map_id, view, content, cancelled)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        part.write_bytes(bytes(content))
        part.replace(dest)
        return dest
    raise GeovedError(f"the raster {view} was not ready after its build")


def build_export(
    api: Client,
    map_id: str,
    formats: Sequence[str],
    *,
    cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[Mapping[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Build the download of ``formats`` and wait for it; the build's job.

    Raises:
        ApiError: Refused.
        JobFailed: The build failed.
    """
    job = api.export_run(map_id, json={"formats": list(formats)}, idempotency_key=new_key())
    return wait_job(api, map_id, job, cancelled=cancelled, progress=progress)


#: What a file name never holds: a folder's separator, what Windows refuses, a control character.
_UNSAFE_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
#: The longest file name made of a map's name, characters (its ``.zip`` and ``.part`` after it).
_NAME_CHARS = 120


def file_name(name: str, *, fallback: str) -> str:
    """A map's name as ONE file name in the chosen folder: its separators and what a system refuses made ``_``, no
    leading or trailing dot or space (so never ``..``), at most :data:`_NAME_CHARS`; ``fallback`` when none is left."""
    cleaned = _UNSAFE_NAME.sub("_", name).strip(" .")[:_NAME_CHARS].strip(" .")
    return cleaned or fallback


def fetch_export(api: Client, map_id: str, formats: Sequence[str], dest_dir: Path, name: str) -> Path:
    """The built download of ``formats`` saved as ``dest_dir/<name>.zip`` (:func:`file_name`: a map's name with a
    ``/`` or ``..`` once wrote outside the folder); the file."""
    content = api.maps_download(map_id, query={"formats": list(formats)}, timeout=900.0)
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / f"{file_name(name, fallback=map_id)}.zip"
    part = target.with_name(target.name + ".part")
    part.write_bytes(bytes(content))
    part.replace(target)
    return target


def gpkg_of(zip_path: Path, dest_dir: Path) -> Path | None:
    """The download's ``.gpkg`` taken out of the zip into ``dest_dir``, or None when it holds none."""
    with zipfile.ZipFile(zip_path) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".gpkg") and "/" not in n.strip("/")]
        if not names:
            return None
        dest_dir.mkdir(parents=True, exist_ok=True)
        target = dest_dir / Path(names[0]).name
        with z.open(names[0]) as src, open(target, "wb") as out:
            while True:
                chunk = src.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
    return target
