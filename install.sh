#!/bin/sh
# Install ayn on a Linux desktop (Fedora KDE / X11 assumed for tray icon).
set -eu
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
"$PY" -m pip install -e .
exec "$PY" -m ayn.cli install
