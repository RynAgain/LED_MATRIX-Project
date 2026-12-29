"""The display's side of updating. scripts/updater.py does the work, in its own service."""

import contextlib
import json
import os
import subprocess
from pathlib import Path

RUN = Path("/run/led-matrix")


def _under_systemd():
    return bool(os.environ.get("NOTIFY_SOCKET"))


def set_busy(busy):
    """Tell the updater whether a restart would interrupt someone."""
    if not _under_systemd():
        return
    with contextlib.suppress(OSError):
        if busy:
            RUN.mkdir(exist_ok=True)
            (RUN / "busy").write_text(str(os.getpid()))
        else:
            (RUN / "busy").unlink()


def request_update(now=False):
    """Start the updater service. ``now`` also restarts a busy display and retries
    a version that failed before. Returns False when there is no service to start."""
    if not _under_systemd():
        return False
    try:
        if now:
            RUN.mkdir(exist_ok=True)
            with contextlib.suppress(OSError):
                (RUN / "progress").unlink()
            (RUN / "update-now").touch()
        return subprocess.run(
            ["systemctl", "start", "--no-block", "led-matrix-updater.service"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
        ).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def read_progress():
    """Return (text, done) from the running update, or None before it reports."""
    try:
        data = json.loads((RUN / "progress").read_text())
        return data["text"], data["done"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
