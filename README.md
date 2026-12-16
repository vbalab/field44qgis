# field44 for QGIS

Geological map sheets on a field44 server, in QGIS: run every step of a sheet's blocks on the server, see every
result over the sheet in its own pixel system, confirm, and download. **It works only with a key issued by the owner of
a field44 server**; without one the plugin does nothing.

Release 0.1 ("the shell"): sign in with a pasted key, the map list, opening a map (the sheet streamed, or downloaded
whole), every block's steps through one generic panel (settings, ▶ Run, progress, Stop, picks, Undo, Redo, ✓ Confirm),
each block's results as read-only layers, the download (and its GeoPackage added to the project), and uploading a
sheet.

Release 0.2 ("lines and points"): the faults, the dykes and the strike readings are edited in QGIS, from the first
▶ Run to ✓ Confirm: QGIS's own tools (Add Feature, the Vertex tool, Delete, Rotate Point Symbols) on a working copy
of each layer, every gesture sent to the server as one change-set and its answer written back; the suggestion lists
with Accept, Wrong and Remove; Split and Join; the server's Undo and Redo behind QGIS's own Ctrl+Z.

Release 0.3 ("frame and polygons"): Restore's picture beside the original; the map frame's mask edited by areas drawn
corner by corner (add, remove, fill in, clear); the polygons' levels and clean-up as rasters that follow the pick; the
borders edited with QGIS's Vertex tool (topological editing: a junction moves on every border there), Slice, Cut and
Merge (checked by the server first); the classes' palette with the legend's symbols, the inspector and the review walk.
Edits not yet sent when QGIS quits are kept on disk and sent the next time the block is opened.

Release 0.4 ("the legend"): a legend file added beside the sheet; the legend's areas, symbols and descriptions drawn as
boxes, the Link tool, Clear and start over with its own Undo; the entries by class with their symbols, the inspector and
the review walk; the tree (drag and drop, an inspector built from the server's vocabulary, new entries with their
symbol cut on the picture or the sheet or from an image file, new groups and age brackets, checks, the legend as
printed).

Release 0.5 ("georeferencing", every block): Stage 1's activity while it works; Stage 2's control points moved with
QGIS's own tools in Sheet view, their fields set from a form, pairs added and deleted; each panel's statistics; the
Earth view (Web Mercator over QGIS's OpenStreetMap: each panel's registered GeoTIFF, the pairs' two places with their
residuals, and the confirmed layers of every block from the download). Editing stays in Sheet view. Hard Trace stays
on the website ("Open on the website").

Copyright (C) 2026 Vladislav Balabaev. Licence: GPL-2.0-or-later (`LICENSE`). No third-party Python package: QGIS and the standard library only.

## Install

QGIS 3.40 to 4.x. *Plugins › Manage and Install Plugins › Install from ZIP* with the zip of a release, then
*Plugins › field44*. Sign in with the server's address and your key; QGIS may ask for its master password, which
protects the stored key (the key is kept in QGIS's authentication database, never in a project or a setting).

## The tree

| path | what |
|---|---|
| `field44/` | the plugin (what the zip carries): `core/` decides without Qt, `net/` talks through QGIS's network stack in tasks, `auth/` keeps the key, `session/` holds the server and the open map, `layers/` makes the layers (the working copies too), `editing/` keeps an edited layer in step with the server, `ui/` draws the dock |
| `field44/geoved_client/` | the server's own API client, vendored and generated from its routes: do not edit it here |
| `tools/package.py` | builds `dist/field44-<version>.zip` (`python3 tools/package.py`) |
| `tests/` | the suite without QGIS: `python3 -m pytest tests` |
| `tests_qgis/` | the suite inside QGIS (3.40, 3.44, 4.x), against a running server: `tests_qgis/README.md` |

## How it works

- **The sheet's pixel system.** An unreferenced scan has no place on the Earth, so the plugin defines one engineering
  coordinate system ("field44 sheet pixels") and puts the project and every sheet layer in it: one unit is one pixel of
  the sheet, x to the right, y up (the server sends y negated), so the picture and its vectors line up exactly.
- **The sheet streams** as a Cloud-Optimised GeoTIFF through a short-lived grant the plugin renews while the map is
  open; GDAL asks only for the byte ranges it draws.
- **Nothing runs here.** Every model, every rule and every history is the server's: the plugin reads the server's
  declarations of each block and draws one panel for all of them, and Undo and Redo are the server's.
- **Editing** works on a GeoPackage working copy of the layer: QGIS's own tools change it, each gesture goes to the
  server as one change-set, and the server's answer (a clipped line, a line turned rejected, new ids) replaces it. An
  edit the server refuses is put back; if someone changed the same rows on the website meanwhile, the plugin reads
  them and keeps what it could not send in a layer «Unsaved edits».
- **Words** come from the server in Russian and English (the plugin's own few words are in `field44/core/own_words.py`).
- **Logs** are in *View › Panels › Log Messages*, tab `field44`, with keys, grant tokens and coordinates removed;
  *Copy diagnostics* copies the versions, the server's capabilities and the last log lines, redacted the same way.
