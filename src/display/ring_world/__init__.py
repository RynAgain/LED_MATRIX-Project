"""A flight to Niven's Ringworld, on a 64x64 LED matrix.

The demo cuts between two shots.  First the ring from outside: a hoop a
hundred and eighty million miles across, its lit inner surface showing on
the far side, the unlit scrith shell on the near side, and the ring of
shadow squares turning around the star at its centre.  Then the surface,
skimmed at low altitude -- oceans, forests and snowfields scrolling past
with the arch of the ring standing over them.

The projection is the point of the thing.  The camera uses a 180 degree
azimuthal-equidistant fisheye whose axis points across the ring's width, so
the arch -- which lies on one great circle of the sky -- maps exactly to the
frame's inscribed circle, the horizon to the straight line through the
centre, and the star, forever at the zenith because it sits at the ring's
centre, to the top of the arch.  A point ``phi`` around the ring appears at
elevation ``phi / 2``, which is why the band narrows from the horizon to a
hairline overhead; see ``ring.py``.  Day and night come only from the twenty
shadow squares sliding between the surface and the star.

Geometry in ``ring.py``, ground in ``terrain.py``, the two shots in
``surface.py`` and ``exterior.py``, the cut between them in ``director.py``.
"""

import logging
import time

from src.display._shared import interruptible_sleep, should_stop
from .constants import DT, FRAME_INTERVAL, SIZE
from .director import Director

logger = logging.getLogger(__name__)

__all__ = ["run", "Director", "SIZE"]

MAX_CATCH_UP = 3


def run(matrix, duration=60):
    """Run the ring world flight for ``duration`` seconds."""
    try:
        director = Director()
        start = time.monotonic()
        clock = start
        while time.monotonic() - start < duration and not should_stop():
            now = time.monotonic()
            steps = 0
            while clock + DT <= now and steps < MAX_CATCH_UP:
                director.update(DT)
                clock += DT
                steps += 1
            if clock + DT <= now:
                clock = now
            matrix.SetImage(director.render())
            rest = FRAME_INTERVAL - (time.monotonic() - now)
            if rest > 0 and not interruptible_sleep(rest):
                break
    except Exception:
        logger.error("Error in ring_world demo", exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:
            pass
