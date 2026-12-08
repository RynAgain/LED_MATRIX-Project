"""Engine for the self-playing Zelda Woods adventure (see woods.py)."""

import time

from src.display._shared import interruptible_sleep, should_stop
from .game import QuestGame, WIDTH, HEIGHT
from .render import Renderer

__all__ = ["run_session", "QuestGame", "Renderer", "WIDTH", "HEIGHT"]
FRAME_INTERVAL = 1 / 30


def run_session(matrix, duration, game, renderer, on_frame=None):
    start = last = time.monotonic()
    try:
        while not should_stop():
            now = time.monotonic()
            if now - start >= duration:
                break
            game.update(now - last)
            last = now
            matrix.SetImage(renderer.render(game))
            if on_frame is not None:
                on_frame(game)
            remaining = min(FRAME_INTERVAL - (time.monotonic() - now),
                            duration - (time.monotonic() - start))
            if remaining > 0:
                interruptible_sleep(remaining)
    finally:
        matrix.Clear()
