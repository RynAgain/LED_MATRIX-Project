#!/usr/bin/env python3
"""
Force-update screen: simple git pull + service restart from the menu.

On the Pi, runs:
    cd ~/LED_MATRIX-Project && git pull && sudo systemctl restart led-matrix.service

That's it. No complex stash/merge/recovery logic. If the user has local
config changes, git pull will fast-forward (configs are in .gitignore or
unchanged). If it fails, we show the error and still offer to restart.

On Windows/dev machines where systemctl doesn't exist, shows a brief
"UPDATE: PI ONLY" message and returns gracefully.
"""

from __future__ import annotations

import logging
import os
import platform
import subprocess
import time

from PIL import Image, ImageDraw

from src.display import _fonts

logger = logging.getLogger(__name__)

SIZE = 64
BG_COLOR = (0, 0, 0)
TEXT_COLOR = (255, 200, 50)
OK_COLOR = (50, 255, 50)
WARN_COLOR = (255, 150, 50)
ERR_COLOR = (255, 80, 80)
INFO_COLOR = (150, 150, 160)


def _get_branch() -> str:
    """Read the update branch from config/config.json (fallback: main)."""
    try:
        import json as _j
        _cfgp = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            "config", "config.json",
        )
        with open(_cfgp) as _f:
            return _j.load(_f).get("github_branch", "main")
    except Exception:  # noqa: BLE001 - any config problem falls back to main
        return "main"


def _fix_dubious_ownership(work_dir) -> bool:
    """Self-heal git's "dubious ownership" refusal.

    The display service runs as root (GPIO requirement) but the repo is
    owned by the login user, so git >= 2.35.2 refuses every command with
    "fatal: detected dubious ownership". safe.directory is only honored
    from the SYSTEM or global scope, and as root we can write the system
    config -- so register the repo there and let the caller retry.

    Returns True if the config write succeeded.
    """
    try:
        result = subprocess.run(
            ["git", "config", "--system", "--add", "safe.directory", work_dir],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0:
            logger.info("Registered %s as git safe.directory (system)", work_dir)
            return True
        logger.error("safe.directory fix failed: %s", result.stderr.strip()[:200])
    except Exception as e:  # noqa: BLE001 - never let the fixer crash the menu
        logger.error("safe.directory fix error: %s", e)
    return False


def run_force_update(matrix) -> None:
    """Pull latest code from GitHub and restart the display service.

    Steps:
    1. Show "UPDATING..." on the matrix
    2. cd to project directory and run `git pull`
    3. Restart `led-matrix.service` via systemctl
    4. We get killed by the restart (this is expected)

    If git pull fails, we still try to restart the service so the user
    isn't stuck with a broken state.
    """
    _show_message(matrix, "UPDATING...", TEXT_COLOR)

    if platform.system() != "Linux":
        # Not on a Pi — show message and return.
        time.sleep(1.0)
        _show_message(matrix, "UPDATE:", TEXT_COLOR, sub="PI ONLY")
        time.sleep(1.5)
        return

    # Find project root: either from this file's location or fallback to ~/LED_MATRIX-Project
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    home_dir = os.path.expanduser("~")
    fallback_root = os.path.join(home_dir, "LED_MATRIX-Project")

    # Use whichever path has a .git directory
    if os.path.isdir(os.path.join(project_root, ".git")):
        work_dir = project_root
    elif os.path.isdir(os.path.join(fallback_root, ".git")):
        work_dir = fallback_root
    else:
        work_dir = project_root  # Best guess

    logger.info("Force update: working directory = %s", work_dir)

    # --- Step 1: git fetch + reset --hard (ALWAYS works, even with local changes) ---
    # NOTE: This intentionally does NOT backup/restore config.json.
    # The new config from GitHub includes new features (like starfox).
    # User's carousel toggles get reset, but all new features appear immediately.
    _show_message(matrix, "FETCHING...", TEXT_COLOR)
    time.sleep(0.3)

    pull_ok = False
    try:
        # Remove stale lock file
        lock_file = os.path.join(work_dir, ".git", "index.lock")
        if os.path.exists(lock_file):
            try:
                os.remove(lock_file)
                logger.info("Removed stale git lock file")
            except OSError:
                pass

        # Fetch latest from origin
        _branch = _get_branch()
        fetch_result = subprocess.run(
            ["git", "fetch", "origin", _branch],
            cwd=work_dir,
            capture_output=True, text=True, timeout=60
        )
        if (fetch_result.returncode != 0 and
                "dubious ownership" in (fetch_result.stderr or "")):
            # Root vs user-owned repo: register safe.directory and retry once.
            _show_message(matrix, "FIX GIT..", WARN_COLOR)
            if _fix_dubious_ownership(work_dir):
                fetch_result = subprocess.run(
                    ["git", "fetch", "origin", _branch],
                    cwd=work_dir,
                    capture_output=True, text=True, timeout=60
                )
        if fetch_result.returncode != 0:
            logger.error("git fetch failed: %s", fetch_result.stderr.strip()[:200])
            _show_message(matrix, "FETCH FAIL", ERR_COLOR)
            time.sleep(2.0)
        else:
            # Hard reset to remote (guaranteed to sync regardless of local state)
            _show_message(matrix, "UPDATING...", TEXT_COLOR)
            kept = _read_local_files(work_dir)
            reset_result = subprocess.run(
                ["git", "reset", "--hard", f"origin/{_branch}"],
                cwd=work_dir,
                capture_output=True, text=True, timeout=15
            )
            _restore_local_files(work_dir, kept)
            if reset_result.returncode == 0:
                _show_message(matrix, "UPDATED!", OK_COLOR)
                pull_ok = True
                logger.info("Update succeeded: %s", reset_result.stdout.strip()[:200])
            else:
                _show_message(matrix, "RESET FAIL", ERR_COLOR)
                logger.error("git reset failed: %s", reset_result.stderr.strip()[:200])
    except subprocess.TimeoutExpired:
        logger.error("git operation timed out")
        _show_message(matrix, "TIMEOUT", ERR_COLOR)
    except FileNotFoundError:
        logger.error("git not found on this system")
        _show_message(matrix, "NO GIT!", ERR_COLOR)
        time.sleep(2.0)
        return
    except Exception as e:
        logger.error("Update error: %s", e)
        _show_message(matrix, "ERROR", ERR_COLOR)

    time.sleep(1.0)

    # --- Step 2: Restart the display service ---
    _show_message(matrix, "RESTART..", TEXT_COLOR)
    time.sleep(0.5)

    try:
        # Use Popen so we don't block waiting (we'll get killed by the restart)
        subprocess.Popen(
            ["sudo", "systemctl", "restart", "led-matrix.service"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        logger.info("Restart command issued")
    except Exception as e:
        logger.error("Failed to restart service: %s", e)
        _show_message(matrix, "NO RESTART", ERR_COLOR)
        time.sleep(2.0)
        return

    # Give systemd time to kill us (we ARE the display service being restarted)
    time.sleep(5.0)


# Per-device files the reset must not delete or overwrite (e.g. while an update
# untracks them).
LOCAL_FILES = (os.path.join("config", "controller.json"), os.path.join("config", "wifi.json"))


def _read_local_files(work_dir) -> dict:
    kept = {}
    for rel in LOCAL_FILES:
        try:
            with open(os.path.join(work_dir, rel), "rb") as f:
                kept[rel] = f.read()
        except OSError:
            pass
    return kept


def _restore_local_files(work_dir, kept) -> None:
    for rel, data in kept.items():
        path = os.path.join(work_dir, rel)
        try:
            with open(path, "rb") as f:
                if f.read() == data:
                    continue
        except OSError:
            pass
        try:
            with open(path, "wb") as f:
                f.write(data)
            logger.info("Kept local %s across the update", rel)
        except OSError as e:
            logger.error("Could not restore %s: %s", rel, e)


def _try_hard_reset(matrix, work_dir) -> bool:
    """Fallback: git fetch + git reset --hard origin/main.

    Used when a simple git pull fails (e.g., local changes conflict).
    """
    _show_message(matrix, "RESETTING..", TEXT_COLOR)
    try:
        _branch = _get_branch()
        # Fetch
        subprocess.run(
            ["git", "fetch", "origin", _branch],
            cwd=work_dir,
            capture_output=True, text=True, timeout=30
        )
        # Hard reset
        kept = _read_local_files(work_dir)
        result = subprocess.run(
            ["git", "reset", "--hard", f"origin/{_branch}"],
            cwd=work_dir,
            capture_output=True, text=True, timeout=15
        )
        _restore_local_files(work_dir, kept)
        if result.returncode == 0:
            _show_message(matrix, "RESET OK!", OK_COLOR)
            logger.info("Hard reset succeeded")
            return True
        else:
            _show_message(matrix, "RESET FAIL", ERR_COLOR)
            logger.error("Hard reset failed: %s", result.stderr.strip()[:200])
            return False
    except Exception as e:
        logger.error("Hard reset error: %s", e)
        _show_message(matrix, "RESET ERR", ERR_COLOR)
        return False


def _show_message(matrix, text: str, color, sub: str | None = None) -> None:
    """Render a centered message (and optional subtitle) on the matrix."""
    img = Image.new("RGB", (SIZE, SIZE), BG_COLOR)
    draw = ImageDraw.Draw(img)

    tw = _fonts._text_width(text, scale=1)
    x = max(0, (SIZE - tw) // 2)
    y = 24 if sub is None else 20
    _fonts._draw_text(draw, text, x, y, color)

    if sub is not None:
        sw = _fonts._text_width(sub, scale=1)
        sx = max(0, (SIZE - sw) // 2)
        _fonts._draw_text(draw, sub, sx, 34, INFO_COLOR)

    matrix.SetImage(img)
