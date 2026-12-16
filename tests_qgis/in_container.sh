#!/bin/bash
# Runs INSIDE a QGIS image (tests_qgis/README.md): the plugin's QGIS suite against the server the JSON file names,
# offscreen, nothing written into the plugin's tree (read-only); the results handed back to the host user.
# Usage: in_container.sh <tag>   (env: FIELD44_TEST_SERVER, the server's JSON file; /work is writable;
#                                  FIELD44_TEST_K, a pytest -k expression: some tests only, while building)
set -u
tag=$1
export QT_QPA_PLATFORM=offscreen LC_ALL=C.UTF-8 LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp/home
mkdir -p /work/results "$HOME"
cd /tmp
rc=0
python3 -m pytest -p no:cacheprovider -q -rs --rootdir /plugin/tests_qgis --junitxml "/work/results/qgis_${tag}.xml" \
  ${FIELD44_TEST_K:+-k "$FIELD44_TEST_K"} /plugin/tests_qgis > "/work/results/qgis_${tag}.log" 2>&1 || rc=$?
chown -R "${HOST_UID:-0}:${HOST_GID:-0}" /work/results 2>/dev/null
exit $rc
