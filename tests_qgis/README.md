# The plugin inside QGIS

`tests_qgis/` drives the plugin in a real QGIS: every module imports on that QGIS and Qt, the pixel system and the
layers, the key in QGIS's authentication database, the transport over QGIS's network stack, and the dock as a person
uses it (sign in, the list, a map opened and its sheet streamed, a grant renewed and replaced, Restore and the map frame
from Run to Confirm through the generic panel, a Run stopped, the download added to the project, a sheet uploaded, the
words in Russian, a plugin too old, another program's key, the sheet downloaded whole).

It needs a running field44 server with test keys, named by a JSON file:

```json
{"base_url": "http://127.0.0.1:8000", "key": "<a QGIS key>", "python_key": "<a key issued for Python>",
 "map_id": "<a map of the key's account>", "map_id2": "<another>", "slow": "<a path the server watches>"}
```

`slow`: while that file exists, the server's stand-in for the map frame model holds its Run, so the Stop test can stop
one. Then, inside a QGIS image (3.40, 3.44, 4.x), with the plugin's tree at `/plugin` and a writable `/work`:

```bash
FIELD44_TEST_SERVER=/work/server.json bash /plugin/tests_qgis/in_container.sh 3.44   # results in /work/results/
```

The fixtures (`conftest.py`) start one offscreen `QgsApplication` with a throwaway profile; no package beyond QGIS's own
Python and its pytest is needed. Without the server file every test is skipped but one:
`test_transport_threads.py` runs `transport_stress.py` as a program of its own, against a static server of its own,
under a deadline. It checks that requests in the plugin's tasks never deadlock with widgets deleted on the main thread
(a map closed while its grants end), which froze QGIS before the fix in `field44/net/adapter.py`.
