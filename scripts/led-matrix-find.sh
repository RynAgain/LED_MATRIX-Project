#!/bin/bash
# Prints the LED matrix repo's location. Installed to /usr/local/bin/led-matrix-find
# and called by the services only when the path saved in them no longer exists.
# Usage: led-matrix-find [search_root]
set -uo pipefail

SEARCH_ROOT="${1:-/}"
MATCHES=()
while IFS= read -r UNIT; do
    REPO="${UNIT%/services/led-matrix.service}"
    if [ -d "$REPO/.git" ] && [ -f "$REPO/src/main.py" ] && [ -f "$REPO/scripts/start.sh" ]; then
        MATCHES+=("$REPO")
    fi
done < <(timeout 60 find "$SEARCH_ROOT" -xdev \
    \( -path /proc -o -path /sys -o -path /dev -o -path /run -o -path /tmp -o -path /var/tmp \
       -o -name venv -o -name node_modules -o -name .git \) -prune \
    -o -type f -path '*/services/led-matrix.service' -print 2>/dev/null)

# The display runs as root, so never guess between copies.
if [ "${#MATCHES[@]}" -ne 1 ]; then
    echo "led-matrix-find: expected 1 repo, found ${#MATCHES[@]}: ${MATCHES[*]:-none}" >&2
    exit 1
fi
echo "led-matrix-find: using ${MATCHES[0]}" >&2
echo "${MATCHES[0]}"
