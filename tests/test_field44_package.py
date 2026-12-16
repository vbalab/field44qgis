# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The zip (C6.3, ``tools/package.py``): one top folder, the licence inside, nothing but the plugin, the same bytes
from the same tree, and a refusal when the vendored client holds routes that are not the QGIS client's."""

from __future__ import annotations

import ast
import importlib.util
import shutil
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _package_tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("field44_package_tool", ROOT / "tools" / "package.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_zip_is_the_plugin_alone_and_the_same_each_time(tmp_path: Path) -> None:
    tool = _package_tool()
    first = tool.build(tmp_path / "a")
    second = tool.build(tmp_path / "b")
    assert first.read_bytes() == second.read_bytes(), "a tree builds the same bytes"
    assert first.stat().st_size < tool.MAX_BYTES
    with zipfile.ZipFile(first) as z:
        names = z.namelist()
    assert {n.split("/", 1)[0] for n in names} == {"field44"}
    assert {"field44/metadata.txt", "field44/LICENSE", "field44/icon.svg", "field44/__init__.py",
            "field44/geoved_client/_routes.py"} <= set(names)  # fmt: skip
    assert not [n for n in names if "/tests" in n or "__pycache__" in n or n.endswith((".pyc", ".zip"))]


def test_the_package_refuses_a_client_with_routes_that_are_not_qgis(tmp_path: Path) -> None:
    tool = _package_tool()
    copy = tmp_path / "tree"
    shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns("__pycache__", "dist"))
    routes = copy / "field44" / "geoved_client" / "_routes.py"
    routes.write_text(routes.read_text(encoding="utf-8").replace("for the qgis client", "", 1), encoding="utf-8")
    with pytest.raises(tool.PackageError, match="QGIS client"):
        tool.build(tmp_path / "out", root=copy)


def test_the_plugin_imports_its_client_relatively_and_nothing_of_the_monorepo() -> None:
    """In QGIS the package is the top-level ``field44``: an absolute import of itself, of ``geoved_client`` or of
    ``geology`` would fail there (the public tree's rule 3 of C6.4)."""
    for path in sorted((ROOT / "field44").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                assert node.module.split(".")[0] not in ("field44", "geoved_client", "geology"), (path, node.module)
            if isinstance(node, ast.Import):
                assert not any(a.name.split(".")[0] in ("field44", "geoved_client", "geology") for a in node.names), (
                    path
                )


def test_no_shipped_module_asserts() -> None:
    """plugins.qgis.org's scan (Bandit B101) blocks a version whose code holds an ``assert`` (0.5.1 was blocked so):
    nothing the zip ships may hold one, the vendored client included."""
    found = [
        f"{path.relative_to(ROOT)}:{node.lineno}"
        for path in sorted((ROOT / "field44").rglob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Assert)
    ]
    assert found == []
