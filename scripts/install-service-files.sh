#!/bin/bash
# Installs the services and the updater. Updaters from before scripts/updater.py
# call this by path with <project_root> <user> <home>.
set -euo pipefail
exec python3 "${1:?Usage: $0 <project_root>}/scripts/updater.py" install "$1" --no-start
