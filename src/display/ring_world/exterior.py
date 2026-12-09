"""The exterior shot: the whole ring against its star, closing in.

Orthographic, because at interplanetary range nothing else is honest: the
ring is drawn as a strip of quads, tilted, painted far half first.  Only the
far half shows its lit inner surface -- the near half turns the unlit outer
shell of scrith towards the camera, so it reads as a dark arc over a bright
one with the star between them.
"""

import math
import random

from PIL import Image, ImageDraw

from .constants import (
    SCRITH,
    SHADOW_SQUARES,
    SHADOW_SQUARE,
    SIZE,
    STAR_COLOR,
    SUN_CORE,
    SUN_EDGE,
    NIGHT_FRACTION,
)
from .ring import daylight, mix, scale
from .surface import ring_texture

CX = CY = (SIZE - 1) / 2.0
SEGMENTS_MIN = 96
SEGMENTS_MAX = 240
SPIN = 0.055            # radians/second of apparent rotation
TILT_START = 20.0
TILT_END = 72.0
RADIUS_START = 19.0
RADIUS_END = 70.0
BAND_START = 1.8        # exaggerated: the real ring is 1/94000 of its radius
BAND_END = 4.2
SQUARE_RADIUS = 0.33
STAR_R = 3
STARS = 70


def _lerp(a, b, f):
    return a + (b - a) * f


class ExteriorShot:
    """Paints the ring from outside; ``progress`` drives the approach."""

    def __init__(self, seed=5):
        rng = random.Random(seed)
        self.field = [(rng.randrange(SIZE), rng.randrange(SIZE),
                       rng.uniform(0.25, 1.0)) for _ in range(STARS)]
        self.sun = self._sun_sprite()

    @staticmethod
    def _sun_sprite():
        r = STAR_R * 3
        size = r * 2 + 1
        body = Image.new("RGB", (size, size))
        mask = Image.new("L", (size, size))
        bp = body.load()
        mp = mask.load()
        for y in range(size):
            for x in range(size):
                d = math.hypot(x - r, y - r)
                if d <= STAR_R:
                    bp[x, y] = mix(SUN_CORE, SUN_EDGE, (d / STAR_R) ** 2)
                    mp[x, y] = 255
                elif d <= r:
                    f = 1.0 - (d - STAR_R) / float(r - STAR_R)
                    bp[x, y] = SUN_EDGE
                    mp[x, y] = int(200 * f ** 2.0)
        return body, mask

    def _project(self, radius, angle, axial, tilt):
        x = radius * math.cos(angle)
        y = radius * math.sin(angle)
        ct = math.cos(tilt)
        st = math.sin(tilt)
        sy = y * ct - axial * st
        depth = y * st + axial * ct
        return (CX + x, CY - sy), depth

    def _quads(self, t, progress):
        """Every ring segment and shadow square, with its depth."""
        tilt = math.radians(_lerp(TILT_START, TILT_END, progress))
        radius = _lerp(RADIUS_START, RADIUS_END, progress)
        band = _lerp(BAND_START, BAND_END, progress)
        spin = t * SPIN
        items = []
        segments = int(min(SEGMENTS_MAX, max(SEGMENTS_MIN, radius * 3.5)))
        step = 2.0 * math.pi / segments
        for i in range(segments):
            a0 = spin + i * step
            a1 = a0 + step
            mid = a0 + step / 2.0
            inner = math.sin(mid) < 0.0
            if inner:
                kind = "inner"
                color = scale(ring_texture(mid, t), daylight(mid, t))
            else:
                kind = "outer"
                color = scale(SCRITH, 0.85 + 0.45 * math.cos(mid))
            pts = []
            depth = 0.0
            for angle, axial in ((a0, band), (a0, -band),
                                 (a1, -band), (a1, band)):
                p, d = self._project(radius, angle, axial, tilt)
                pts.append(p)
                depth += d
            items.append((depth / 4.0, pts, color, kind))

        sq_step = 2.0 * math.pi / SHADOW_SQUARES
        sq_half = sq_step * NIGHT_FRACTION / 2.0
        sq_r = radius * SQUARE_RADIUS
        sq_band = max(1.2, band * 0.8)
        for i in range(SHADOW_SQUARES):
            a = spin * 2.0 + i * sq_step
            pts = []
            depth = 0.0
            for angle, axial in ((a - sq_half, sq_band), (a - sq_half, -sq_band),
                                 (a + sq_half, -sq_band), (a + sq_half, sq_band)):
                p, d = self._project(sq_r, angle, axial, tilt)
                pts.append(p)
                depth += d
            items.append((depth / 4.0, pts, SHADOW_SQUARE, "square"))
        return items

    def render(self, t, progress=0.0):
        progress = 0.0 if progress < 0.0 else (1.0 if progress > 1.0 else progress)
        img = Image.new("RGB", (SIZE, SIZE), (0, 0, 0))
        draw = ImageDraw.Draw(img)
        for x, y, mag in self.field:
            draw.point((x, y), fill=scale(STAR_COLOR, mag * mag))

        items = self._quads(t, progress)
        items.sort(key=lambda q: q[0])
        body, mask = self.sun
        r = body.size[0] // 2
        split = sum(1 for q in items if q[0] <= 0.0)
        self._paint(draw, items[:split])
        img.paste(body, (int(CX) - r, int(CY) - r), mask)
        self._paint(draw, items[split:])
        return img

    @staticmethod
    def _paint(draw, items):
        for _depth, pts, color, kind in items:
            draw.polygon(pts, fill=color)
            if kind == "outer":
                # starlight catching the tops of the rim walls
                rim = scale(SCRITH, 2.6)
                draw.line([pts[0], pts[3]], fill=rim)
                draw.line([pts[1], pts[2]], fill=rim)
