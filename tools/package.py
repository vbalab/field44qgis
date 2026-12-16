#!/usr/bin/env python3
# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the plugin's zip (C6.3): the one archive QGIS's "Install from ZIP" and the catalogue take.

    python3 tools/package.py [--out DIR]        # DIR/field44-<version>.zip (default: dist/)

The zip's one top folder is the plugin, ``field44/``: its Python modules, ``metadata.txt``, ``icon.svg``, the vendored
API client and ``LICENSE`` (the repository's, GPL-2.0-or-later). No tests, no caches, no binaries, no third-party
package. It refuses to build when the vendored client holds a route that is not the QGIS client's (its ``_routes.py``
must be the one generated with ``--clients qgis``), when ``metadata.txt``'s version is not the code's, or when the zip
would pass :data:`MAX_BYTES`. The same tree gives the same bytes (entries sorted, a fixed time stamp), so a zip can be
compared with the one built from a tag. Standard library only: it runs in the public repository as it is.
"""

from __future__ import annotations

import argparse
import configparser
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "field44"
#: The largest zip this plugin should ever be (the catalogue takes 25 MB; this one is pure Python).
MAX_BYTES = 1_000_000
#: What never goes into the zip.
_SKIP_DIRS = frozenset({"__pycache__", "tests", "tests_qgis", ".git", ".pytest_cache"})
_SKIP_SUFFIXES = frozenset({".pyc", ".pyo", ".orig", ".rej", ".part", ".zip"})
_KEEP_SUFFIXES = frozenset({".py", ".txt", ".svg", ".png", ".qml", ".md"})
#: Every entry's time: a fixed one, so a tree builds the same bytes each time.
_STAMP = (2026, 1, 1, 0, 0, 0)


class PackageError(Exception):
    """The tree cannot be packaged (the module docstring says why)."""


def _version(package: Path) -> str:
    text = (package / "core" / "version.py").read_text(encoding="utf-8")
    found = re.search(r'^PLUGIN_VERSION = "([^"]+)"', text, re.MULTILINE)
    if found is None:
        raise PackageError("core/version.py names no PLUGIN_VERSION")
    return found.group(1)


def check(root: Path = ROOT) -> str:
    """Check the tree (the module docstring); its version.

    Raises:
        PackageError: What is wrong.
    """
    package = root / PACKAGE
    meta = configparser.ConfigParser()
    meta.read(package / "metadata.txt", encoding="utf-8")
    version = _version(package)
    if meta.get("general", "version", fallback="") != version:
        raise PackageError(f"metadata.txt's version is not core/version.py's {version}")
    routes = package / "geoved_client" / "_routes.py"
    if not routes.is_file():
        raise PackageError("the vendored client is missing (geoved_client/)")
    head = routes.read_text(encoding="utf-8")[:600]
    if "for the qgis client" not in head or "--clients qgis" not in head:
        raise PackageError("the vendored client's routes are not the QGIS client's: generate them with --clients qgis")
    if not (root / "LICENSE").is_file():
        raise PackageError("LICENSE is missing")
    return version


def files(root: Path = ROOT) -> list[Path]:
    """The plugin's files that go into the zip, sorted."""
    out = []
    for path in sorted((root / PACKAGE).rglob("*")):
        rel = path.relative_to(root)
        if path.is_dir() or any(part in _SKIP_DIRS for part in rel.parts):
            continue
        if path.suffix in _SKIP_SUFFIXES or path.suffix not in _KEEP_SUFFIXES:
            continue
        out.append(path)
    return out


def build(out_dir: Path, root: Path = ROOT) -> Path:
    """Build the zip into ``out_dir``; its path.

    Raises:
        PackageError: The tree is not packageable, or the zip is too large.
    """
    version = check(root)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{PACKAGE}-{version}.zip"
    part = target.with_name(target.name + ".part")
    with zipfile.ZipFile(part, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        entries = [(p.relative_to(root).as_posix(), p.read_bytes()) for p in files(root)]
        entries.append((f"{PACKAGE}/LICENSE", (root / "LICENSE").read_bytes()))
        for name, data in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=_STAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)
    size = part.stat().st_size
    if size > MAX_BYTES:
        part.unlink()
        raise PackageError(f"the zip is {size} bytes, over {MAX_BYTES}")
    part.replace(target)
    return target


def main(argv: list[str] | None = None) -> int:
    """The command (the module docstring); its exit status."""
    ap = argparse.ArgumentParser(
        prog="package.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--out", default=str(ROOT / "dist"), help="where the zip goes (default: dist/)")
    args = ap.parse_args(argv)
    try:
        target = build(Path(args.out))
    except PackageError as err:
        print(f"package.py: {err}", file=sys.stderr)
        return 1
    print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
