"""Shot sequence: establish the ring from outside, dive in, fly the surface."""

from PIL import Image

from .constants import CYCLE, EXT_TIME, FADE, SURF_TIME
from .exterior import ExteriorShot
from .surface import SurfaceShot

EXTERIOR = "exterior"
SURFACE = "surface"


def schedule(t):
    """Current shot, its local time, the next shot and the blend into it."""
    tc = t % CYCLE
    if tc < EXT_TIME:
        cur, nxt, local, left = EXTERIOR, SURFACE, tc, EXT_TIME - tc
    else:
        cur, nxt, local, left = SURFACE, EXTERIOR, tc - EXT_TIME, CYCLE - tc
    blend = 0.0 if left >= FADE else (FADE - left) / FADE
    return cur, local, nxt, blend


class Director:
    """Holds both shots and cross-fades between them."""

    def __init__(self, seed=1):
        self.surface = SurfaceShot(seed)
        self.exterior = ExteriorShot(seed + 4)
        self.t = 0.0

    def update(self, dt):
        self.t += dt
        self.surface.update(dt)

    def _frame(self, shot, local):
        if shot == EXTERIOR:
            return self.exterior.render(self.t, local / EXT_TIME)
        return self.surface.render(self.t)

    def render(self):
        cur, local, nxt, blend = schedule(self.t)
        frame = self._frame(cur, local)
        if blend <= 0.0:
            return frame
        nxt_local = 0.0 if nxt == EXTERIOR else local - SURF_TIME
        return Image.blend(frame, self._frame(nxt, max(0.0, nxt_local)), blend)
