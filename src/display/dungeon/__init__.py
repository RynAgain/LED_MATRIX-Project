"""Isometric dungeon crawl that plays itself.

A torch-carrying knight explores procedurally generated floors seen from
above at an angle: stone blocks with moss, cracks, banners and burning
sconces, flagstone floors, plank doors and a locked stair room, monsters
that telegraph every blow, loot, a new theme every three floors, and a
fresh run after death. Walls on the near side of a room are cut down so
they never hide it, and the hero only sees as far as the torch reaches --
rooms already walked stay dimly remembered.

Game state lives in ``game.DungeonGame`` (pure, seedable), art in
``art`` and every pixel in ``render.Renderer``.
"""

import logging
import time

from src.display._shared import interruptible_sleep, should_stop
from .constants import WIDTH, HEIGHT, DT, FRAME_INTERVAL
from .game import DungeonGame
from .render import Renderer

logger = logging.getLogger(__name__)

__all__ = ["run", "DungeonGame", "Renderer", "WIDTH", "HEIGHT"]

MAX_CATCH_UP = 3


def run(matrix, duration=60):
    """Run the dungeon crawl for duration seconds."""
    try:
        game = DungeonGame()
        renderer = Renderer()
        start = time.monotonic()
        clock = start
        while time.monotonic() - start < duration and not should_stop():
            now = time.monotonic()
            steps = 0
            while clock + DT <= now and steps < MAX_CATCH_UP:
                game.update(DT)
                clock += DT
                steps += 1
            if clock + DT <= now:
                clock = now
            matrix.SetImage(renderer.render(game))
            rest = FRAME_INTERVAL - (time.monotonic() - now)
            if rest > 0 and not interruptible_sleep(rest):
                break
    except Exception:
        logger.error("Error in dungeon demo", exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:
            pass
