#!/bin/bash
# Launches the display. Called by led-matrix.service.
# Nothing slow belongs here: systemd kills a start that takes over two minutes, so
# packages are installed by scripts/updater.py instead.
set -e

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PYTHON="$PROJECT_ROOT/venv/bin/python3"

mkdir -p "$PROJECT_ROOT/logs"

if [ ! -x "$VENV_PYTHON" ]; then
    echo "ERROR: $VENV_PYTHON is missing. Run: sudo bash $PROJECT_ROOT/scripts/install.sh" >&2
    exit 1
fi

# The display runs as root in a user-owned repo; git refuses to report its version
# there unless the folder is registered.
if command -v git >/dev/null 2>&1; then
    if ! git config --system --get-all safe.directory 2>/dev/null | grep -qxF "$PROJECT_ROOT"; then
        git config --system --add safe.directory "$PROJECT_ROOT" 2>/dev/null || true
    fi
fi

exec "$VENV_PYTHON" "$PROJECT_ROOT/src/main.py"
