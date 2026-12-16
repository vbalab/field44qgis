# geoved_client, the API client of a field44 server (vendored into the field44 QGIS plugin).
# Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""``multipart/form-data`` bodies for the uploads (RFC 7578), built once per call so a retry resends the same bytes."""

from __future__ import annotations

import mimetypes
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Union

__all__ = ["FilePart", "encode", "file_part"]

#: One file of a form: its name and bytes, and its type (guessed from the name when left out).
FilePart = Union[tuple[str, bytes], tuple[str, bytes, str]]  # noqa: UP007 - evaluated: the plugin's Python may be 3.9


def file_part(file: Any, name: str | None = None) -> FilePart:  # noqa: ANN401 - a path or bytes
    """A :data:`FilePart` from a path (its name, unless ``name``), or from bytes with ``name``.

    Raises:
        ValueError: Bytes without a name.
    """
    if isinstance(file, bytes) or isinstance(file, bytearray):
        if not name:
            raise ValueError("a file given as bytes needs its name")
        return (name, bytes(file))
    path = Path(file)
    return (name or path.name, path.read_bytes())


def _quoted(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")


def encode(fields: Mapping[str, Any], files: Mapping[str, Any]) -> tuple[bytes, str]:
    """The body and its ``Content-Type`` of a form with text ``fields`` and ``files`` (each one :data:`FilePart` or a
    list of them: the same field several times). A field whose value is None is left out."""
    boundary = f"geoved-{uuid.uuid4().hex}"
    out: list[bytes] = []
    for name, value in fields.items():
        if value is None:
            continue
        text = ("true" if value else "false") if isinstance(value, bool) else str(value)
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{_quoted(name)}"\r\n\r\n'.encode())
        out.append(text.encode("utf-8") + b"\r\n")
    for name, given in files.items():
        parts: Sequence[Any] = given if isinstance(given, list) else [given]
        for part in parts:
            filename, content = part[0], part[1]
            kind = part[2] if len(part) > 2 else mimetypes.guess_type(filename)[0] or "application/octet-stream"
            head = (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{_quoted(name)}"; '
                f'filename="{_quoted(filename)}"\r\nContent-Type: {kind}\r\n\r\n'
            )
            out.append(head.encode("utf-8") + bytes(content) + b"\r\n")
    out.append(f"--{boundary}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={boundary}"
