# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The plugin's decisions without QGIS: the version rules, the words, error wording, redaction, the map list."""

from __future__ import annotations

import configparser
import re

from field44.core import own_words
from field44.core.errors import describe
from field44.core.library import Library, grouped, search
from field44.core.mapdata import file_name
from field44.core.redact import redact
from field44.core.version import PLUGIN_VERSION, negotiate, parse_version
from field44.core.words import Words, plural_category
from field44.geoved_client import ApiError, JobFailed, TransportError

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CAPS = {"api": "1", "clients": {"qgis": "0.1.0"}, "limits": {"features_page": 5000}, "rasters": {"mode": "stream"}}


def test_the_version_rules_say_who_may_work_with_whom() -> None:
    meta = configparser.ConfigParser()
    meta.read(ROOT / "field44" / "metadata.txt", encoding="utf-8")
    assert meta.get("general", "version") == PLUGIN_VERSION, "metadata.txt and core/version.py name one version"
    assert negotiate(CAPS).ok
    old = negotiate({**CAPS, "clients": {"qgis": "9.0.0"}})
    assert (old.state, old.minimum) == ("plugin_too_old", "9.0.0")
    assert negotiate({**CAPS, "api": "2"}).missing == ("api 1",)
    lacking = negotiate({"api": "1", "clients": {"qgis": "0.1.0"}, "limits": {}})
    assert lacking.state == "server_too_old" and set(lacking.missing) == {"limits.features_page", "rasters.mode"}
    assert parse_version("0.3.1-rc1") == (0, 3, 1) and parse_version("x") is None
    assert negotiate(CAPS, version="0.0.9").state == "plugin_too_old"


def test_words_fall_back_and_pick_plurals_as_the_site_does() -> None:
    missing: list[str] = []
    server = {
        "ru": {"kit.stage": "Этап {n}", "x.maps": {"one": "{n} карта", "few": "{n} карты", "many": "{n} карт"}},
        "en": {"kit.stage": "Stage {n}", "x.maps": {"one": "{n} map", "other": "{n} maps"}, "x.only_en": "only"},
    }
    ru = Words("ru", server, missing=missing.append)
    assert [ru.t("x.maps", n=n) for n in (1, 3, 5, 11, 21, 22)] == [
        "1 карта", "3 карты", "5 карт", "11 карт", "21 карта", "22 карты",
    ]  # fmt: skip
    assert ru.with_lang("en").t("x.maps", n=1) == "1 map" and ru.with_lang("en").t("x.maps", n=2) == "2 maps"
    assert ru.t("x.only_en") == "only", "a key missing in Russian is English"
    assert ru.t("plugin.signout") == "Выйти", "the plugin's own words under the server's"
    assert ru.t("nope") == ru.t("nope") == "[nope]" and missing == ["nope"], "said once"
    assert ru.first("nope", "kit.stage", n=2) == "Этап 2" and ru.first("nope", default="-") == "-"
    assert plural_category("ru", 1.5) == "other" and plural_category("en", "x") == "other"


def test_the_plugins_own_words_have_the_same_keys_and_placeholders_in_both_languages() -> None:
    en, ru = own_words.OWN["en"], own_words.OWN["ru"]
    assert set(en) == set(ru) and all(k.startswith("plugin.") for k in en)
    # C5.8 (under 80 for the shell): the editors' own tool and sync words (P5.2, P5.3) that no server dictionary
    # holds raised it; everything else is the server's
    assert len(en) < 120, "C5.8: the plugin's own words stay few; everything else is the server's"
    for key in en:
        assert set(re.findall(r"\{(\w+)\}", str(en[key]))) == set(re.findall(r"\{(\w+)\}", str(ru[key]))), key


def test_a_failure_is_said_by_its_code_then_the_servers_sentence_then_what_to_do() -> None:
    words = Words("en", {"en": {"err.scope_missing": "This key may not do that."}})
    said = describe(ApiError(403, "scope_missing", "this key lacks the scope maps:run", {"request_id": "r1"}), words)
    assert said.headline == "This key may not do that." and said.detail.startswith("this key lacks")
    assert said.advice.startswith("This key may not do this") and said.request_id == "r1"
    net = describe(TransportError("GET https://x: refused"), words)
    assert (net.code, net.headline) == ("network", "The server cannot be reached.") and "proxy" in net.advice
    job = describe(
        JobFailed(
            {
                "job_id": "5e1d0c9b8a7f6e5d4c3b2a1908f7e6d5",
                "state": "failed",
                "error_code": "model_missing",
                "error": "no model",
            }
        ),
        words,
    )
    assert (job.code, job.headline, job.detail) == ("model_missing", "The Run ended with an error.", "no model")


def test_no_key_grant_token_or_coordinate_reaches_a_log_line() -> None:
    key = "gvk_abcdefghijkl_" + "A" * 43
    token = "Zx9" * 15
    line = (
        f"Authorization: Bearer {key} url=/vsicurl?url=https%3A%2F%2Fh%2Fapi%2Fv1%2Fr%2F{token}%2Fsheet.tif "
        f'GET /api/v1/r/{token}/sheet.tif {{"coordinates": [[[1.5, -2.0], [3, -4]]], "id": 7}} bbox=1,2,3,4 '
        f'{{"points": [[1, 2]]}} pasted {key}'
    )
    out = redact(line)
    assert key not in out and token not in out and "1.5" not in out and "bbox=1" not in out and "[1, 2]" not in out
    assert '"id": 7' in out and "sheet.tif" in out and "Bearer …" in out and "pasted gvk_…" in out


def test_the_map_list_pages_drops_a_flagged_row_and_searches_what_is_loaded() -> None:
    page1 = {
        "groups": [{"key": "s1", "kind": "site", "name": "Сибай"}, {"key": "root", "kind": "root", "name": ""}],
        "maps": [
            {"map_id": "a" * 16, "name": "N-46-IX", "group": "s1", "path": ["Сибай", "съёмка"], "width_px": 10},
            {"map_id": "c" * 16, "name": "bait", "group": "root", "c": 1},
        ],
        "next": "cur1",
    }
    page2 = {"groups": [], "maps": [{"map_id": "b" * 16, "name": "M-40", "group": "root", "path": []}], "next": None}
    lib = Library.empty().add_page(page1)
    assert [r.name for r in lib.rows] == ["N-46-IX"] and lib.next == "cur1", "a row flagged c is never shown"
    lib = lib.add_page(page2).add_page(page2)
    assert [r.map_id[0] for r in lib.rows] == ["a", "b"] and lib.next is None and len(lib.groups) == 2
    assert [r.name for r in search(lib.rows, "сибай n-46")] == ["N-46-IX"] and len(search(lib.rows, "")) == 2
    assert [(g.key, [r.name for r in rows]) for g, rows in grouped(lib.rows, lib.groups)] == [
        ("s1", ["N-46-IX"]), ("root", ["M-40"]),
    ]  # fmt: skip


def test_a_downloads_file_name_never_leaves_the_chosen_folder() -> None:
    """A map's name is one file name in the folder: its separators, a parent's ``..`` and what Windows refuses never
    reach the path (a name with ``/`` or ``..`` once wrote outside the folder: a bug hunt of 2026-12-16)."""
    fallback = "ab" * 8
    for name in ("../../etc/x", "a/b", "..", "C:\\evil", "  .hidden. ", "", "a" * 300):
        made = file_name(name, fallback=fallback)
        assert made and "/" not in made and "\\" not in made and ":" not in made, (name, made)
        assert made not in (".", "..") and not made.startswith(".") and len(made) <= 120, (name, made)
    assert file_name("..", fallback=fallback) == fallback and file_name("Лист 1", fallback=fallback) == "Лист 1"
