#!/bin/bash
# Updates now, by hand. The timer runs the installed copy of the same updater.
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Without a terminal this was started by the service from before scripts/updater.py,
# whose user may only run the installer. The timer then starts the new service.
if [ "$EUID" -ne 0 ] && [ ! -t 0 ]; then
    exec sudo -n "$PROJECT_ROOT/scripts/install-service-files.sh" "$PROJECT_ROOT"
fi
exec sudo python3 "$PROJECT_ROOT/scripts/updater.py" run "$PROJECT_ROOT"
