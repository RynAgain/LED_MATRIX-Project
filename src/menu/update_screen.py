"""The menu's UPDATE screen: starts the updater service and shows its progress.

When there is an update the service restarts the display, which ends this screen.
"""

from __future__ import annotations

import time

from PIL import Image, ImageDraw

from src import updater
from src.display import _fonts

SIZE = 64
BG_COLOR = (0, 0, 0)
TEXT_COLOR = (255, 200, 50)
ERR_COLOR = (255, 80, 80)
INFO_COLOR = (150, 150, 160)

START_TIMEOUT = 20
POLL_SECONDS = 0.5


def run_force_update(matrix) -> None:
    _show_message(matrix, "CHECKING..", TEXT_COLOR)
    if not updater.request_update(now=True):
        _show_message(matrix, "UPDATE:", TEXT_COLOR, sub="PI ONLY")
        time.sleep(1.5)
        return

    started = time.monotonic()
    while True:
        progress = updater.read_progress()
        if progress is None:
            if time.monotonic() - started > START_TIMEOUT:
                _show_message(matrix, "NO UPDATER", ERR_COLOR)
                time.sleep(2.0)
                return
        else:
            text, done = progress
            _show_message(matrix, text, TEXT_COLOR)
            if done:
                time.sleep(2.0)
                return
        time.sleep(POLL_SECONDS)


def _show_message(matrix, text: str, color, sub: str | None = None) -> None:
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
