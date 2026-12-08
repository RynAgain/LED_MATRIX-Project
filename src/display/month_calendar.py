#!/usr/bin/env python3
"""Monthly calendar display with a themed animation for each month.

Layout (64x64):
  Rows 0-8:   header -- "SEP 30" (3-letter month + day), month accent color
  Rows 10-34: animation band, full width, one scene per month
  Rows 38-62: dot-grid calendar (7 columns Sun-Sat, one block per day;
              past days dim, today pulses in the month accent, future brighter)

Month scenes:
  JAN sledding, skating, snowman JUL fireworks
      (Jan 1: midnight fireworks)
  FEB floating hearts           AUG blazing sun + melting ice cream
  MAR drifting shamrocks        SEP trees with falling leaves
  APR rain + tulip              OCT jack-o'-lantern, moon and bats
  MAY blooming flowers          NOV strutting turkey
  JUN sun over ocean waves      DEC snow drifts pile up while a
                                    snowman builds itself
"""

import calendar as _cal
import logging
import math
import random
import time
from datetime import datetime

from PIL import Image, ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display._shared import should_stop

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 64, 64
BG_COLOR = (0, 0, 6)

# Animation band
BAND_Y, BAND_H = 10, 25

# Calendar grid
GRID_X, GRID_Y = 4, 38
CELL_W, CELL_H = 8, 4   # cell pitch; blocks are 6x3 inside

MONTH_NAMES = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
               "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]

MONTH_ACCENT = {
    1: (150, 200, 255),   # ice blue
    2: (255, 90, 130),    # valentine pink
    3: (60, 200, 80),     # shamrock green
    4: (120, 170, 255),   # spring rain blue
    5: (255, 150, 200),   # blossom pink
    6: (255, 210, 60),    # summer yellow
    7: (255, 80, 60),     # firework red
    8: (255, 140, 0),     # blazing orange
    9: (230, 120, 30),    # autumn orange
    10: (255, 120, 20),   # pumpkin
    11: (180, 100, 40),   # turkey brown
    12: (80, 220, 100),   # evergreen
}

PAST_COLOR = (45, 45, 55)
FUTURE_COLOR = (110, 110, 130)


class MonthScene:
    """Draws the animated scene for one month in the band area."""

    def __init__(self, month, day=1):
        self.month = month
        self.day = day
        self.tick = 0
        self.particles = []
        self._init_particles()

    # -- particle setup ----------------------------------------------------
    def _init_particles(self):
        m = self.month
        if m == 1:
            self.january = NewYearScene() if self.day == 1 else JanuaryScene()
        elif m == 2:  # hearts: [x, y, speed, phase]
            self.particles = [[random.uniform(4, WIDTH - 4), random.uniform(0, BAND_H),
                               random.uniform(0.15, 0.35), random.uniform(0, 6.28)]
                              for _ in range(6)]
        elif m == 3:  # shamrocks: [x, y, drift, phase]
            self.particles = [[random.uniform(0, WIDTH), random.uniform(0, BAND_H),
                               random.uniform(0.2, 0.45), random.uniform(0, 6.28)]
                              for _ in range(7)]
        elif m == 4:  # raindrops: [x, y, speed]
            self.particles = [[random.uniform(0, WIDTH), random.uniform(0, BAND_H),
                               random.uniform(0.8, 1.4)] for _ in range(12)]
        elif m == 7:  # fireworks: list of bursts [x, y, age, hue]
            self.particles = []
        elif m == 8:  # ice cream drips: [x, y, speed]
            self.particles = []
        elif m == 9:  # leaves: [x, y, fall, phase, color_idx]
            self.particles = [[random.uniform(0, WIDTH), random.uniform(0, BAND_H),
                               random.uniform(0.15, 0.4), random.uniform(0, 6.28),
                               random.randint(0, 2)] for _ in range(10)]
        elif m == 12:
            self.december = DecemberScene()

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _pt(draw, x, y, color):
        if 0 <= x < WIDTH and BAND_Y <= y < BAND_Y + BAND_H:
            draw.point((int(x), int(y)), fill=color)

    def draw(self, draw):
        self.tick += 1
        fn = getattr(self, "_m{:02d}".format(self.month), None)
        if fn:
            fn(draw)

    # -- January: sledding hill, skating pond and a snowman with a visitor -------
    def _m01(self, d):
        self.january.update()
        self.january.draw(d)

    # -- February: floating hearts ------------------------------------------
    def _m02(self, d):
        yo = BAND_Y
        for h in self.particles:
            h[1] -= h[2]
            if h[1] < 0:
                h[0], h[1] = random.uniform(4, WIDTH - 4), BAND_H
            x = h[0] + math.sin(self.tick * 0.06 + h[3]) * 2
            y = yo + h[1]
            glow = int(180 + 60 * math.sin(self.tick * 0.1 + h[3]))
            c = (glow, 40, 80)
            # 3x3 heart: two lobes on top, point at the bottom
            for dx, dy in ((-1, -1), (1, -1), (-1, 0), (0, 0), (1, 0), (0, 1)):
                self._pt(d, x + dx, y + dy, c)

    # -- March: drifting shamrocks -------------------------------------------
    def _m03(self, d):
        yo = BAND_Y
        green = (60, 200, 80)
        dark = (30, 130, 50)
        for s in self.particles:
            s[0] += s[2]
            if s[0] > WIDTH + 2:
                s[0], s[1] = -2, random.uniform(0, BAND_H)
            x, y = s[0], yo + s[1] + math.sin(self.tick * 0.05 + s[3]) * 1.5
            for dx, dy in ((0, -1), (-1, 0), (1, 0)):   # three leaves
                self._pt(d, x + dx, y + dy, green)
            self._pt(d, x, y, dark)
            self._pt(d, x, y + 1, dark)                  # stem

    # -- April: rain + tulip ---------------------------------------------------
    def _m04(self, d):
        yo = BAND_Y
        ground = yo + BAND_H - 1
        # tulip
        tx = 32
        self._pt(d, tx, ground, (40, 140, 50))
        self._pt(d, tx, ground - 1, (40, 140, 50))
        self._pt(d, tx, ground - 2, (40, 140, 50))
        for dx in (-1, 0, 1):
            self._pt(d, tx + dx, ground - 3, (255, 60, 90))
            self._pt(d, tx + dx, ground - 4, (255, 60, 90))
        self._pt(d, tx - 1, ground - 5, (255, 60, 90))
        self._pt(d, tx + 1, ground - 5, (255, 60, 90))
        for r in self.particles:
            r[1] += r[2]
            if r[1] > BAND_H:
                r[0], r[1] = random.uniform(0, WIDTH), 0
            self._pt(d, r[0], yo + r[1], (90, 140, 230))

    # -- May: blooming flowers ---------------------------------------------------
    def _m05(self, d):
        yo = BAND_Y
        ground = yo + BAND_H - 1
        random.seed(5)  # stable flower field
        spots = [(random.randint(3, WIDTH - 4), random.randint(0, 3),
                  random.choice([(255, 120, 180), (255, 200, 60), (200, 120, 255)]))
                 for _ in range(9)]
        random.seed()
        for i, (fx, drop, color) in enumerate(spots):
            fy = ground - drop
            bloom = 0.5 + 0.5 * math.sin(self.tick * 0.05 + i)
            self._pt(d, fx, fy, (40, 150, 60))
            self._pt(d, fx, fy - 1, (40, 150, 60))
            petal = tuple(int(c * (0.55 + 0.45 * bloom)) for c in color)
            self._pt(d, fx, fy - 2, (255, 230, 120))
            if bloom > 0.35:
                for dx, dy in ((-1, -2), (1, -2), (0, -3), (0, -1)):
                    self._pt(d, fx + dx, fy + dy, petal)

    # -- June: sun over ocean waves -----------------------------------------------
    def _m06(self, d):
        yo = BAND_Y
        cx, cy = 14, yo + 7
        for dx in range(-4, 5):
            for dy in range(-4, 5):
                if dx * dx + dy * dy <= 16:
                    self._pt(d, cx + dx, cy + dy, (255, 210, 60))
        for i in range(8):
            a = self.tick * 0.03 + i * math.pi / 4
            self._pt(d, cx + 6 * math.cos(a), cy + 6 * math.sin(a), (255, 180, 40))
        # waves
        for row in range(3):
            wy = yo + BAND_H - 6 + row * 2
            for x in range(WIDTH):
                lvl = math.sin(x * 0.25 + self.tick * 0.08 + row * 1.5)
                if lvl > 0.2:
                    c = (30, 90, 200) if lvl < 0.8 else (150, 210, 255)
                    self._pt(d, x, wy, c)

    # -- July: fireworks -------------------------------------------------------------
    def _m07(self, d):
        yo = BAND_Y
        if self.tick % 22 == 0:
            self.particles.append([random.randint(8, WIDTH - 8),
                                   random.randint(3, BAND_H - 8), 0,
                                   random.choice([(255, 80, 60), (80, 160, 255),
                                                  (255, 220, 80), (200, 100, 255)])])
        for b in self.particles[:]:
            b[2] += 1
            if b[2] > 18:
                self.particles.remove(b)
                continue
            r = b[2] * 0.6
            fade = max(0, 1.0 - b[2] / 18.0)
            c = tuple(int(ch * fade) for ch in b[3])
            for i in range(10):
                a = i * math.pi / 5 + b[2] * 0.02
                self._pt(d, b[0] + r * math.cos(a), yo + b[1] + r * math.sin(a), c)

    # -- August: blazing sun + melting ice cream --------------------------------------
    def _m08(self, d):
        yo = BAND_Y
        cx, cy = 13, yo + 6
        pulse = int(210 + 45 * math.sin(self.tick * 0.15))
        for dx in range(-4, 5):
            for dy in range(-4, 5):
                if dx * dx + dy * dy <= 16:
                    self._pt(d, cx + dx, cy + dy, (pulse, pulse // 2, 0))
        for i in range(8):
            a = self.tick * 0.05 + i * math.pi / 4
            ln = 6 + int(math.sin(self.tick * 0.2 + i) * 1.5)
            self._pt(d, cx + ln * math.cos(a), cy + ln * math.sin(a), (pulse, pulse // 3, 0))
        # ice cream cone, right of center
        ix, iy = 42, yo + 9
        for row in range(5):  # cone (tapering down)
            half = max(0, 2 - row // 2)
            for dx in range(-half, half + 1):
                self._pt(d, ix + dx, iy + 3 + row, (200, 140, 60))
        for dx in range(-3, 4):  # scoop
            for dy in range(-3, 2):
                if dx * dx + dy * dy <= 9:
                    self._pt(d, ix + dx, iy + dy, (255, 170, 190))
        # melt drips
        if self.tick % 30 == 0:
            self.particles.append([ix + random.randint(-2, 2), iy + 2, random.uniform(0.2, 0.4)])
        for p in self.particles[:]:
            p[1] += p[2]
            if p[1] > BAND_Y + BAND_H - 1:
                p[1] = BAND_Y + BAND_H - 1
                if random.random() < 0.02:
                    self.particles.remove(p)
                    continue
            self._pt(d, p[0], p[1], (255, 170, 190))
        # heat shimmer
        for sy in range(yo + 2, yo + BAND_H - 2, 5):
            wx = 28 + int(math.sin(self.tick * 0.12 + sy) * 2)
            self._pt(d, wx, sy, (120, 60, 10))

    # -- September: falling leaves --------------------------------------------------------
    def _m09(self, d):
        yo = BAND_Y
        ground = yo + BAND_H - 1
        leaf_colors = [(230, 120, 30), (200, 60, 20), (240, 190, 40)]
        # two trees with full autumn canopies
        for tx in (10, 52):
            for py in range(ground - 8, ground + 1):     # trunk
                self._pt(d, tx, py, (110, 70, 30))
                self._pt(d, tx + 1, py, (90, 55, 25))
            cy = ground - 12
            for dx in range(-6, 8):                       # canopy (round, mostly full)
                for dy in range(-4, 5):
                    if (dx - 0.5) ** 2 / 42.0 + dy * dy / 17.0 <= 1:
                        if (dx * 3 + dy * 5 + tx) % 7 != 0:   # sparse gaps
                            ci = (dx * 2 + dy + tx) % 3
                            self._pt(d, tx + dx, cy + dy, leaf_colors[ci])
        for f in self.particles:
            f[1] += f[2]
            f[0] += math.sin(self.tick * 0.04 + f[3]) * 0.5
            if f[1] > BAND_H:
                f[0] = random.choice([random.uniform(4, 18), random.uniform(46, 60)])
                f[1] = random.uniform(2, 8)
            self._pt(d, f[0] % WIDTH, yo + f[1], leaf_colors[f[4]])

    # -- October: jack-o'-lantern, moon and bats ---------------------------------------------
    def _m10(self, d):
        yo = BAND_Y
        ground = yo + BAND_H - 1
        # moon
        for dx in range(-3, 4):
            for dy in range(-3, 4):
                if dx * dx + dy * dy <= 9 and (dx + 1) ** 2 + dy * dy > 5:
                    self._pt(d, 55 + dx, yo + 5 + dy, (230, 230, 200))
        # pumpkin
        px = 20
        flick = int(200 + 55 * math.sin(self.tick * 0.3) * random.uniform(0.6, 1.0))
        for dx in range(-4, 5):
            for dy in range(-3, 3):
                if (dx / 4.5) ** 2 + (dy / 3.0) ** 2 <= 1:
                    self._pt(d, px + dx, ground - 3 + dy, (235, 110, 15))
        self._pt(d, px, ground - 7, (60, 120, 40))        # stem
        for ex in (px - 2, px + 2):                        # glowing eyes
            self._pt(d, ex, ground - 4, (flick, flick // 2, 0))
        for mx in (px - 1, px, px + 1):                    # jagged mouth
            self._pt(d, mx, ground - 2, (flick, flick // 2, 0))
        # bats (two, figure-eight paths, flapping)
        for i, ph in enumerate((0.0, 2.6)):
            bx = 32 + math.sin(self.tick * 0.045 + ph) * 24
            by = yo + 6 + math.sin(self.tick * 0.09 + ph * 2) * 4
            flap = (self.tick // 4 + i) % 2
            self._pt(d, bx, by, (150, 150, 170))
            if flap:
                self._pt(d, bx - 2, by - 1, (120, 120, 145))
                self._pt(d, bx + 2, by - 1, (120, 120, 145))
                self._pt(d, bx - 1, by - 1, (120, 120, 145))
                self._pt(d, bx + 1, by - 1, (120, 120, 145))
            else:
                self._pt(d, bx - 2, by + 1, (120, 120, 145))
                self._pt(d, bx + 2, by + 1, (120, 120, 145))
                self._pt(d, bx - 1, by, (120, 120, 145))
                self._pt(d, bx + 1, by, (120, 120, 145))

    # -- November: strutting turkey --------------------------------------------------------------
    def _m11(self, d):
        yo = BAND_Y
        ground = yo + BAND_H - 1
        tx = 30 + int(math.sin(self.tick * 0.02) * 12)    # slow strut
        bob = int(math.sin(self.tick * 0.15) > 0)          # body bob
        ty = ground - 6 - bob
        # tail fan: radial feathers behind the body (dark base -> bright tip)
        shades = [(140, 45, 20), (200, 90, 25), (240, 180, 45)]
        fan_cx, fan_cy = tx - 2, ty + 1
        for i in range(7):
            a = math.pi * (0.12 + 0.76 * i / 6)            # 22..158 degrees
            for r in range(3, 9):
                fx = fan_cx - r * math.cos(a)
                fy = fan_cy - r * math.sin(a)
                self._pt(d, fx, fy, shades[(r - 3) // 2])
        # body
        for dx in range(-3, 4):
            for dy in range(-2, 3):
                if (dx / 3.4) ** 2 + (dy / 2.6) ** 2 <= 1:
                    self._pt(d, tx + dx, ty + dy, (120, 70, 30))
        # head + neck (front = +x)
        self._pt(d, tx + 3, ty - 2, (120, 70, 30))
        self._pt(d, tx + 4, ty - 3, (150, 90, 40))
        self._pt(d, tx + 5, ty - 3, (150, 90, 40))
        self._pt(d, tx + 5, ty - 2, (220, 40, 40))         # wattle
        self._pt(d, tx + 6, ty - 3, (255, 200, 60))        # beak
        # legs (alternate with strut)
        step = (self.tick // 8) % 2
        self._pt(d, tx - 1 + step, ground - 1, (200, 160, 60))
        self._pt(d, tx - 1 + step, ground, (200, 160, 60))
        self._pt(d, tx + 1 - step, ground - 1, (200, 160, 60))
        self._pt(d, tx + 1 - step, ground, (200, 160, 60))
        # scattered ground seeds
        random.seed(11)
        for _ in range(6):
            self._pt(d, random.randint(2, WIDTH - 3), ground, (100, 80, 40))
        random.seed()

    # -- December: snow piles up while a snowman builds itself -----------------------------------
    def _m12(self, d):
        self.december.update()
        self.december.draw(d)


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _ease_out(t):
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def _smooth(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


class SnowField:
    """Falling snow that lands, piles up and settles into drifts.

    Coordinates are band-local (0..BAND_H-1); drawing offsets by BAND_Y.
    State advances only in ``update`` so scenes can be tested headlessly.
    Subclasses shape the ground with ``terrain`` and limit drifts with ``cap``.
    """

    GROUND = BAND_H - 1
    MAX_DEPTH = 6.0
    REPOSE = 0.45           # max height step between neighbouring columns
    FLAKES = 42
    FAR_FLAKES = 18
    START_DEPTH = 0.0

    SNOW = (232, 238, 255)
    SNOW_SHADE = (150, 165, 205)
    SNOW_DEEP = (105, 120, 170)
    SOIL = (28, 28, 44)
    PILE_BG = (14, 18, 46)
    FLAKE = (225, 232, 250)
    FLAKE_DIM = (120, 128, 160)
    FAR_FLAKE = (70, 78, 110)

    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.tick = 0
        self.depth = [min(self.START_DEPTH, self.cap(x)) for x in range(WIDTH)]
        self.flakes = [self._new_flake(spawn_anywhere=True) for _ in range(self.FLAKES)]
        self.far = [[self.rng.uniform(0, WIDTH), self.rng.uniform(0, BAND_H),
                     self.rng.uniform(0.08, 0.16)] for _ in range(self.FAR_FLAKES)]
        self.sparkles = []

    # -- snow state ----------------------------------------------------------
    def terrain(self, x):
        return 0.0

    def cap(self, x):
        return self.MAX_DEPTH

    def surface(self, x):
        x = int(x) % WIDTH
        return self.GROUND + 1 - self.terrain(x) - self.depth[x]

    def _new_flake(self, spawn_anywhere=False):
        y = self.rng.uniform(-BAND_H, self.GROUND) if spawn_anywhere else self.rng.uniform(-4, 0)
        big = self.rng.random() < 0.12
        return [self.rng.uniform(-4, WIDTH + 4), y, self.rng.uniform(0.28, 0.5),
                self.rng.uniform(0, 6.28), big]

    def wind(self):
        return math.sin(self.tick * 0.013) * 0.22 + math.sin(self.tick * 0.051) * 0.08

    def _deposit(self, x, amount):
        for dx, share in ((-2, 0.1), (-1, 0.2), (0, 0.4), (1, 0.2), (2, 0.1)):
            c = x + dx
            if 0 <= c < WIDTH:
                self.depth[c] = min(self.cap(c), self.depth[c] + amount * share)

    def _settle(self):
        for x in list(range(WIDTH - 1)) + list(range(WIDTH - 2, -1, -1)):
            diff = self.depth[x] - self.depth[x + 1]
            if abs(diff) > self.REPOSE:
                move = (abs(diff) - self.REPOSE) * 0.5
                if diff > 0:
                    move = min(move, self.cap(x + 1) - self.depth[x + 1])
                    self.depth[x] -= max(0.0, move)
                    self.depth[x + 1] += max(0.0, move)
                else:
                    move = min(move, self.cap(x) - self.depth[x])
                    self.depth[x] += max(0.0, move)
                    self.depth[x + 1] -= max(0.0, move)

    def update(self):
        self.tick += 1
        w = self.wind()
        for f in self.flakes:
            f[1] += f[2]
            f[0] += w + math.sin(self.tick * 0.07 + f[3]) * 0.18
            col = int(f[0])
            if 0 <= col < WIDTH and f[1] >= self.surface(col) - 1:
                self._deposit(col, 1.1 if f[4] else 0.75)
                if self.rng.random() < 0.15:
                    self.sparkles.append([col, 6])
                f[:] = self._new_flake()
            elif f[1] > BAND_H or not -6 <= f[0] <= WIDTH + 6:
                f[:] = self._new_flake()
        for p in self.far:
            p[1] += p[2]
            p[0] += w * 0.4
            if p[1] > BAND_H:
                p[0], p[1] = self.rng.uniform(0, WIDTH), 0
        self._settle()
        for x in range(WIDTH):
            self.depth[x] = min(self.depth[x], self.cap(x))
        self.sparkles = [[x, t - 1] for x, t in self.sparkles if t > 1]

    # -- drawing helpers -------------------------------------------------------
    @staticmethod
    def _pt(d, x, y, color):
        x, y = int(round(x)), int(round(y))
        if 0 <= x < WIDTH and 0 <= y < BAND_H:
            d.point((x, BAND_Y + y), fill=color)

    def _line(self, d, x0, y0, x1, y1, color):
        steps = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
        for i in range(steps + 1):
            t = i / steps
            self._pt(d, x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, color)

    def _ball(self, d, cx, cy, r, spin=None):
        for dy in range(-int(r) - 1, int(r) + 2):
            for dx in range(-int(r) - 1, int(r) + 2):
                px, py = round(cx) + dx, round(cy) + dy
                ox, oy = px - cx, py - cy
                if ox * ox + oy * oy > r * r:
                    continue
                light = 0.5 + 0.5 * max(-1.0, min(1.0, (-ox * 0.6 - oy * 0.8) / max(r, 1)))
                self._pt(d, px, py, _lerp(self.SNOW_SHADE, self.SNOW, light))
        if spin is not None and r >= 2:
            for a in (spin, spin + math.pi):
                self._pt(d, cx + (r - 1) * math.cos(a), cy + (r - 1) * math.sin(a), self.SNOW_DEEP)

    def _pile(self, d):
        for x in range(WIDTH):
            base = self.GROUND - int(self.terrain(x))
            h = self.depth[x]
            full, frac = int(h), h - int(h)
            if self.terrain(x) == 0:
                self._pt(d, x, base, self.SOIL)
            for i in range(full):
                below_top = full - 1 - i
                if below_top == 0:
                    c = self.SNOW
                else:
                    c = _lerp(self.SNOW_SHADE, self.SNOW_DEEP, min(1.0, (below_top - 1) / 3.0))
                self._pt(d, x, base - i, c)
            if frac > 0.1:
                self._pt(d, x, base - full, _lerp(self.PILE_BG, self.SNOW, frac))
        for x, _ in self.sparkles:
            self._pt(d, x, self.surface(x) - 0.5, (255, 255, 255))

    def _draw_far(self, d):
        for p in self.far:
            self._pt(d, p[0] % WIDTH, p[1], self.FAR_FLAKE)

    def _draw_flakes(self, d):
        for f in self.flakes:
            self._pt(d, f[0], f[1], self.FLAKE)
            if f[4]:
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    self._pt(d, f[0] + dx, f[1] + dy, self.FLAKE_DIM)


class JanuaryScene(SnowField):
    """Bright winter afternoon: a kid sleds down a hill and trudges back up,
    a skater loops the frozen pond and a cardinal visits the snowman, while
    a light flurry tops up the snow (but blows off the ice)."""

    FLAKES = 22
    FAR_FLAKES = 10
    MAX_DEPTH = 4.0
    START_DEPTH = 1.0
    PACKED_DEPTH = 1.5

    SNOW = (246, 249, 255)
    SNOW_SHADE = (196, 212, 236)
    SNOW_DEEP = (160, 182, 218)
    SOIL = (200, 214, 238)
    SKY_TOP = (58, 110, 196)
    SKY_LOW = (168, 200, 236)
    PILE_BG = SKY_LOW
    FLAKE = (255, 255, 255)
    FLAKE_DIM = (200, 220, 245)
    FAR_FLAKE = (196, 214, 240)
    ICE = (80, 150, 215)
    ICE_SHINE = (210, 238, 255)
    ICE_EDGE = (50, 105, 175)
    MOUNTAIN_CAP = (226, 236, 250)
    MOUNTAIN_LIGHT = (112, 136, 184)
    MOUNTAIN_LOW = (150, 172, 210)
    MOUNTAIN_ROCK = (90, 112, 160)
    COAL = (24, 24, 36)

    HILL_W, HILL_H = 24, 9
    POND = (26, 41)
    SNOWMAN_X = 54
    BASE_R, MID_R, HEAD_R = 4.0, 3.0, 2.3
    BASE_CY, MID_CY, HEAD_CY = 20.5, 14.0, 9.4

    SLED_CYCLE = 200
    SLED_TOP, SLED_BOTTOM = 2.0, 24.0
    SPIN_CYCLE, SPIN_TICKS = 170, 24
    BIRD_CYCLE = 260
    PERCH = (SNOWMAN_X - 8, 10)

    def __init__(self, rng=None):
        super().__init__(rng)
        self.skate_phase = 0.0
        self.trail = []
        self.puffs = []
        r = random.Random(101)
        self.clouds = [[r.uniform(0, WIDTH), r.randint(1, 5), r.uniform(0.02, 0.04)]
                       for _ in range(2)]

    # -- state -------------------------------------------------------------------
    def terrain(self, x):
        if x >= self.HILL_W:
            return 0.0
        return self.HILL_H * (0.5 + 0.5 * math.cos(math.pi * x / self.HILL_W))

    def on_pond(self, x):
        return self.POND[0] <= x <= self.POND[1]

    def cap(self, x):
        if self.on_pond(x):
            return 0.0
        if abs(x - self.SNOWMAN_X) <= self.BASE_R:
            return self.PACKED_DEPTH
        return self.MAX_DEPTH

    def sled(self):
        """(x, mode) with mode one of 'ready', 'slide', 'stopped', 'walk'."""
        t = self.tick % self.SLED_CYCLE
        top, bottom = self.SLED_TOP, self.SLED_BOTTOM
        if t < 20:
            return top, "ready"
        if t < 70:
            return top + (bottom - top) * _smooth((t - 20) / 50.0), "slide"
        if t < 90:
            return bottom, "stopped"
        return bottom + (top - bottom) * (t - 90) / (self.SLED_CYCLE - 90.0), "walk"

    def spinning(self):
        return self.tick % self.SPIN_CYCLE < self.SPIN_TICKS

    def skater_x(self):
        mid = (self.POND[0] + self.POND[1]) / 2.0
        return mid + (self.POND[1] - self.POND[0] - 4) / 2.0 * math.sin(self.skate_phase)

    def skater_dir(self):
        return 1 if math.cos(self.skate_phase) >= 0 else -1

    def bird(self):
        """(x, y, flying) for the cardinal, or None while it is away."""
        t = self.tick % self.BIRD_CYCLE
        px, py = self.PERCH
        if t < 60:
            return None
        if t < 100:
            p = _ease_out((t - 60) / 40.0)
            return WIDTH + 2 + (px - WIDTH - 2) * p, py - 8 * math.sin(p * math.pi) - (1 - p) * 4, True
        if t < 210:
            hop = 1 if (t // 18) % 4 == 3 and t % 18 < 4 else 0
            return px, py - hop, False
        p = (t - 210) / 50.0
        return px - 40 * p, py - 14 * p + math.sin(p * 9) * 1.5, True

    def update(self):
        super().update()
        if not self.spinning():
            self.skate_phase += 0.045
            x = round(self.skater_x())
            if self.on_pond(x):
                self.trail.append([x, 40])
        self.trail = [[x, a - 1] for x, a in self.trail if a > 1]
        x, mode = self.sled()
        if mode == "stopped" and self.tick % self.SLED_CYCLE == 70:
            for _ in range(8):
                self.puffs.append([x + 2, self.surface(x + 2) - 1,
                                   self.rng.uniform(-0.3, 0.6), self.rng.uniform(-0.6, -0.2), 10])
        for p in self.puffs:
            p[0] += p[2]
            p[1] += p[3]
            p[3] += 0.08
            p[4] -= 1
        self.puffs = [p for p in self.puffs if p[4] > 0]
        for c in self.clouds:
            c[0] = (c[0] + c[2]) % (WIDTH + 12)

    # -- drawing ---------------------------------------------------------------------
    def _sky(self, d):
        for y in range(BAND_H):
            d.line([(0, BAND_Y + y), (WIDTH - 1, BAND_Y + y)],
                   fill=_lerp(self.SKY_TOP, self.SKY_LOW, y / (BAND_H - 1)))
        sx, sy = 40, 4
        halo = 0.5 + 0.1 * math.sin(self.tick * 0.05)
        for dy in range(-5, 6):
            for dx in range(-5, 6):
                r = math.sqrt(dx * dx + dy * dy)
                if r <= 2.3:
                    self._pt(d, sx + dx, sy + dy, (255, 246, 200))
                elif r <= 5:
                    sky = _lerp(self.SKY_TOP, self.SKY_LOW, (sy + dy) / (BAND_H - 1))
                    self._pt(d, sx + dx, sy + dy, _lerp(sky, (255, 240, 190), halo * (5 - r) / 2.7))
        for cx, cy, _ in self.clouds:
            for dx in range(-5, 6):
                for dy in range(-1, 2):
                    if (dx / 5.5) ** 2 + (dy / 1.6) ** 2 <= 1:
                        self._pt(d, cx - 6 + dx, cy + dy, (236, 242, 252) if dy < 1 else (205, 218, 240))

    PEAKS = ((6, 11), (20, 8), (33, 12), (45, 9), (60, 11))

    def _mountains(self, d):
        for x in range(WIDTH):
            top, peak_y = min((py + abs(x - px) * 0.8, py) for px, py in self.PEAKS)
            for y in range(int(round(top)), BAND_H):
                if y - peak_y < 2.5 and (x + y) % 5:
                    c = self.MOUNTAIN_CAP
                else:
                    c = _lerp(self.MOUNTAIN_LIGHT, self.MOUNTAIN_LOW, (y - top) / 10.0)
                    if (x * 7 + y * 13) % 23 == 0:
                        c = _lerp(c, self.MOUNTAIN_ROCK, 0.6)
                self._pt(d, x, y, c)

    def _hill(self, d):
        for x in range(self.HILL_W):
            h = self.terrain(x)
            for i in range(int(h) + 1):
                y = self.GROUND - i
                self._pt(d, x, y, self.SNOW if i >= int(h) - 1 else self.SNOW_SHADE)

    def _pond(self, d):
        x0, x1 = self.POND
        for x in range(x0, x1 + 1):
            shine = (x * 5 + self.tick // 6) % 11 == 0
            self._pt(d, x, self.GROUND - 1, self.ICE_SHINE if shine else self.ICE)
            self._pt(d, x, self.GROUND, self.ICE_EDGE)
        for x, age in self.trail:
            self._pt(d, x, self.GROUND - 1, _lerp(self.ICE, (235, 245, 255), age / 40.0))

    def _skater(self, d):
        x, y = round(self.skater_x()), self.GROUND - 2
        face = self.skater_dir() if not self.spinning() else (1 if (self.tick // 2) % 2 else -1)
        coat, scarf = (170, 60, 190), (255, 210, 60)
        self._pt(d, x, y, (210, 215, 225))
        self._pt(d, x + face, y, (210, 215, 225))
        self._pt(d, x, y - 1, (40, 40, 70))
        self._pt(d, x, y - 2, coat)
        self._pt(d, x, y - 3, coat)
        self._pt(d, x, y - 4, (245, 200, 165))
        self._pt(d, x, y - 5, scarf)
        if self.spinning():
            self._pt(d, x - 1, y - 5, coat)
            self._pt(d, x + 1, y - 5, coat)
        else:
            self._pt(d, x - 1, y - 3, coat)
            self._pt(d, x + 1, y - 3, coat)
            self._pt(d, x - face, y - 4, scarf)
        self._pt(d, x, self.GROUND, (150, 200, 235))

    def _sledder(self, d):
        x, mode = self.sled()
        x = round(x)
        sled, coat, hat, skin = (200, 40, 40), (40, 90, 220), (240, 200, 40), (245, 200, 165)
        if mode == "walk":
            step = (self.tick // 5) % 2
            y = self.surface(x) - 1
            self._pt(d, x - step, y, (40, 40, 60))
            self._pt(d, x + 1 - step, y, (40, 40, 60))
            self._pt(d, x, y - 1, coat)
            self._pt(d, x, y - 2, coat)
            self._pt(d, x, y - 3, skin)
            self._pt(d, x, y - 4, hat)
            self._pt(d, x + 1, y - 2, coat)
            for i in (3, 4, 5):
                self._pt(d, x + i, self.surface(x + i) - 1, sled)
            self._pt(d, x + 2, y - 1, (90, 60, 30))
            return
        for i in (-1, 0, 1):
            self._pt(d, x + i, self.surface(x + i) - 1, sled)
        y = self.surface(x) - 2
        self._pt(d, x, y, coat)
        self._pt(d, x + 1, y, coat)
        self._pt(d, x, y - 1, skin)
        self._pt(d, x, y - 2, hat)
        if mode == "slide":
            self._pt(d, x - 1, y - 2, hat)
            self._pt(d, x - 2, self.surface(x - 2) - 1, (255, 255, 255))

    def _snowman(self, d):
        sx = self.SNOWMAN_X
        stick = (110, 70, 35)
        px, py = self.PERCH
        self._line(d, sx - 3, self.MID_CY, px, py, stick)
        self._pt(d, px - 1, py - 1, stick)
        self._line(d, sx + 3, self.MID_CY, sx + 7, self.MID_CY - 3, stick)
        self._pt(d, sx + 8, self.MID_CY - 4, stick)
        for cy, r in ((self.BASE_CY, self.BASE_R), (self.MID_CY, self.MID_R), (self.HEAD_CY, self.HEAD_R)):
            self._ball(d, sx, cy, r)
        hy = round(self.HEAD_CY)
        blink = self.tick % 90 < 3
        for ex in (sx - 1, sx + 1):
            self._pt(d, ex, hy - 1, self.SNOW_SHADE if blink else self.COAL)
        self._pt(d, sx - 1, hy, (255, 150, 20))
        self._pt(d, sx - 2, hy, (220, 100, 10))
        for dx in (-1, 0, 1):
            self._pt(d, sx + dx, hy + 1 + (dx == 0), self.COAL)
        for by in (self.MID_CY - 1, self.MID_CY + 1, self.BASE_CY - 1):
            self._pt(d, sx, by, self.COAL)
        beanie, band = (40, 110, 210), (230, 236, 250)
        top = round(self.HEAD_CY - self.HEAD_R)
        for dx in range(-2, 3):
            self._pt(d, sx + dx, top, band)
        for dx in range(-1, 2):
            self._pt(d, sx + dx, top - 1, beanie)
        self._pt(d, sx, top - 2, (255, 255, 255))
        for dx in range(-3, 4):
            self._pt(d, sx + dx, round(self.HEAD_CY + self.HEAD_R), (40, 170, 90) if dx % 2 else (240, 240, 240))

    def _bird(self, d):
        b = self.bird()
        if b is None:
            return
        x, y, flying = b
        red, dark = (220, 30, 35), (140, 20, 25)
        self._pt(d, x, y, red)
        self._pt(d, x + 1, y, red)
        self._pt(d, x, y - 1, red)
        self._pt(d, x - 1, y, (255, 160, 40))
        self._pt(d, x + 2, y + 1, dark)
        if flying:
            up = (self.tick // 3) % 2
            self._pt(d, x + 1, y - 1 if up else y + 1, dark)
        elif (self.tick // 30) % 3 == 0:
            self._pt(d, x - 2, y - 2, (255, 255, 255))

    def _backdrop(self, d):
        """Anything drawn between the sky and the mountains."""

    def draw(self, d):
        self._sky(d)
        self._backdrop(d)
        self._mountains(d)
        self._draw_far(d)
        self._hill(d)
        self._pond(d)
        self._snowman(d)
        self._pile(d)
        for p in self.puffs:
            self._pt(d, p[0], p[1], self.SNOW)
        self._skater(d)
        self._sledder(d)
        self._bird(d)
        self._draw_flakes(d)


class NewYearScene(JanuaryScene):
    """January 1st: the same snowy park at midnight under a fireworks show."""

    SNOW = (200, 210, 240)
    SNOW_SHADE = (120, 135, 180)
    SNOW_DEEP = (85, 100, 150)
    SOIL = (110, 125, 170)
    SKY_TOP = (2, 3, 16)
    SKY_LOW = (16, 20, 52)
    PILE_BG = SKY_LOW
    FLAKE = (210, 218, 245)
    FLAKE_DIM = (110, 120, 160)
    FAR_FLAKE = (60, 68, 100)
    ICE = (40, 70, 120)
    ICE_SHINE = (150, 180, 230)
    ICE_EDGE = (25, 45, 85)
    MOUNTAIN_CAP = (120, 130, 165)
    MOUNTAIN_LIGHT = (24, 30, 58)
    MOUNTAIN_LOW = (34, 42, 74)
    MOUNTAIN_ROCK = (16, 20, 42)

    MAX_PARTICLES = 220
    GRAVITY = 0.018
    COLORS = ((255, 70, 70), (80, 170, 255), (255, 215, 80), (120, 255, 140),
              (220, 110, 255), (255, 140, 40), (255, 255, 255))
    KINDS = ("peony", "ring", "willow", "crackle", "two_tone")

    def __init__(self, rng=None):
        super().__init__(rng)
        self.rockets = []
        self.sparks = []
        self.flash = 0.0
        self.flash_color = (255, 255, 255)
        self.next_launch = 5
        self.bursts = 0
        r = random.Random(2027)
        self.stars = [(r.randint(0, WIDTH - 1), r.randint(0, 10), r.uniform(0, 6.28))
                      for _ in range(16)]

    def launch(self):
        self.rockets.append({
            "x": self.rng.uniform(8, WIDTH - 8), "y": float(self.GROUND - 2),
            "vx": self.rng.uniform(-0.12, 0.12), "vy": self.rng.uniform(-1.05, -0.85),
            "color": self.rng.choice(self.COLORS), "kind": self.rng.choice(self.KINDS),
        })

    def burst(self, rocket):
        kind, color = rocket["kind"], rocket["color"]
        n = {"ring": 18, "willow": 26}.get(kind, 30)
        second = self.rng.choice(self.COLORS)
        for i in range(n):
            a = 2 * math.pi * i / n + self.rng.uniform(-0.12, 0.12)
            if kind == "ring":
                speed = 0.75 if i % 3 else 0.35
            elif kind == "willow":
                speed = self.rng.uniform(0.3, 0.55)
            else:
                speed = self.rng.uniform(0.35, 0.8)
            c = (255, 200, 90) if kind == "willow" else (second if kind == "two_tone" and i % 2 else color)
            life = self.rng.randint(32, 44) if kind == "willow" else self.rng.randint(18, 28)
            self.sparks.append([rocket["x"], rocket["y"], math.cos(a) * speed, math.sin(a) * speed,
                                life, life, c, kind])
        self.sparks = self.sparks[-self.MAX_PARTICLES:]
        self.flash, self.flash_color = 1.0, color
        self.bursts += 1

    def update(self):
        super().update()
        self.next_launch -= 1
        if self.next_launch <= 0:
            self.launch()
            if self.rng.random() < 0.3:
                self.launch()
            self.next_launch = self.rng.randint(14, 34)
        for r in self.rockets:
            r["x"] += r["vx"]
            r["y"] += r["vy"]
            r["vy"] += self.GRAVITY * 1.4
            if self.rng.random() < 0.7:
                self.sparks.append([r["x"], r["y"] + 1, self.rng.uniform(-0.05, 0.05), 0.1,
                                    6, 6, (255, 190, 120), "trail"])
        for r in [r for r in self.rockets if r["vy"] > -0.2 or r["y"] < 3]:
            self.rockets.remove(r)
            self.burst(r)
        for p in self.sparks:
            drag = 0.93 if p[7] == "willow" else 0.95
            p[2] *= drag
            p[3] = p[3] * drag + self.GRAVITY * (1.6 if p[7] == "willow" else 1.0)
            p[0] += p[2]
            p[1] += p[3]
            p[4] -= 1
        self.sparks = [p for p in self.sparks if p[4] > 0 and p[1] < self.GROUND]
        self.flash *= 0.8

    def _sky(self, d):
        top = _lerp(self.SKY_TOP, self.flash_color, self.flash * 0.12)
        low = _lerp(self.SKY_LOW, self.flash_color, self.flash * 0.2)
        for y in range(BAND_H):
            d.line([(0, BAND_Y + y), (WIDTH - 1, BAND_Y + y)], fill=_lerp(top, low, y / (BAND_H - 1)))
        for sx, sy, ph in self.stars:
            b = 0.3 + 0.7 * max(0.0, math.sin(self.tick * 0.07 + ph))
            self._pt(d, sx, sy, _lerp(self.SKY_TOP, (190, 200, 240), b))

    def _backdrop(self, d):
        for r in self.rockets:
            self._pt(d, r["x"], r["y"], (255, 230, 180))
        for x, y, _, _, life, max_life, color, kind in self.sparks:
            fade = life / max_life
            if kind == "trail":
                c = _lerp(self.SKY_LOW, color, fade * 0.8)
            elif kind == "crackle" and fade < 0.4:
                if (self.tick + int(x * 7)) % 3:
                    continue
                c = (255, 255, 230)
            else:
                c = _lerp(self.SKY_LOW, color, min(1.0, fade * 1.4))
            self._pt(d, x, y, c)


class DecemberScene(SnowField):
    """Snowy night: flakes pile into drifts while a snowman builds itself."""

    PACKED_DEPTH = 2.0      # snow kept shallow where the snowman stands
    SNOWMAN_X = 49
    TREE_X = 12
    BASE_R, MID_R, HEAD_R = 5.0, 3.6, 2.7
    BASE_CY, MID_CY, HEAD_CY = 19.0, 12.0, 7.5

    # Timeline in ticks (~10 FPS; one calendar rotation is ~600 ticks)
    T_BASE = 60             # bottom ball starts rolling in
    T_MID = 150             # middle ball rolls in
    T_LIFT = 215            # middle ball is lifted onto the base
    T_HEAD = 240            # head drops on
    T_DETAIL = 270          # face, buttons, arms, scarf, hat appear in turn
    DETAIL_STEP = 14
    ROLL_TICKS = 70
    LIFT_TICKS = 22
    DROP_TICKS = 22
    DETAILS = ("eyes", "nose", "smile", "buttons", "arms", "scarf", "hat")
    T_DONE = T_DETAIL + DETAIL_STEP * len(DETAILS)

    COAL = (20, 20, 32)

    def __init__(self, rng=None):
        super().__init__(rng)
        r = random.Random(1225)
        self.stars = [(r.randint(0, WIDTH - 1), r.randint(0, 9), r.uniform(0, 6.28))
                      for _ in range(14)]

    # -- state ---------------------------------------------------------------
    def cap(self, x):
        if self.tick >= self.T_BASE + self.ROLL_TICKS and abs(x - self.SNOWMAN_X) <= self.BASE_R:
            return self.PACKED_DEPTH
        return self.MAX_DEPTH

    def _carve(self, cx, r):
        for x in range(int(cx - r), int(cx + r) + 1):
            if 0 <= x < WIDTH:
                self.depth[x] = max(0.0, self.depth[x] - 0.06)

    def update(self):
        super().update()
        for ball in (self.base_ball(), self.mid_ball()):
            if ball and ball[3]:
                self._carve(ball[0], ball[2])

    # -- snowman timeline ------------------------------------------------------
    def _roll(self, start, stop_x, r_final):
        """(cx, cy, r, rolling) for a ball rolling in from the right edge."""
        t = self.tick - start
        if t < 0:
            return None
        p = _ease_out(t / self.ROLL_TICKS)
        r = 1.2 + (r_final - 1.2) * p
        cx = WIDTH + 2 + (stop_x - WIDTH - 2) * p
        return cx, self.GROUND - r + 0.5, r, t < self.ROLL_TICKS

    def base_ball(self):
        ball = self._roll(self.T_BASE, self.SNOWMAN_X, self.BASE_R)
        if ball and not ball[3]:
            return self.SNOWMAN_X, self.BASE_CY, self.BASE_R, False
        return ball

    def mid_ball(self):
        side_x = self.SNOWMAN_X + self.BASE_R + self.MID_R + 1
        ball = self._roll(self.T_MID, side_x, self.MID_R)
        if ball is None or self.tick < self.T_LIFT:
            return ball
        p = min(1.0, (self.tick - self.T_LIFT) / self.LIFT_TICKS)
        smooth = p * p * (3 - 2 * p)
        cx = side_x + (self.SNOWMAN_X - side_x) * smooth
        cy = ball[1] + (self.MID_CY - ball[1]) * smooth - math.sin(p * math.pi) * 5
        return cx, cy, self.MID_R, False

    def head_ball(self):
        t = self.tick - self.T_HEAD
        if t < 0:
            return None
        p = min(1.0, t / self.DROP_TICKS)
        cy = -4 + (self.HEAD_CY + 4) * p * p
        if p >= 1.0:
            cy -= abs(math.sin((t - self.DROP_TICKS) * 0.5)) * 1.5 * max(0, 1 - (t - self.DROP_TICKS) / 12)
        return self.SNOWMAN_X, cy, self.HEAD_R

    def details_shown(self):
        n = max(0, (self.tick - self.T_DETAIL) // self.DETAIL_STEP + 1)
        return self.DETAILS[:min(n, len(self.DETAILS))]

    def snowman_complete(self):
        return self.tick >= self.T_DONE

    # -- drawing -----------------------------------------------------------------
    def _sky(self, d):
        for y in range(BAND_H):
            c = _lerp((2, 4, 20), (14, 18, 46), y / (BAND_H - 1))
            d.line([(0, BAND_Y + y), (WIDTH - 1, BAND_Y + y)], fill=c)
        for sx, sy, ph in self.stars:
            b = 0.35 + 0.65 * max(0.0, math.sin(self.tick * 0.08 + ph))
            self._pt(d, sx, sy, _lerp((14, 18, 40), (200, 210, 255), b))
        mx, my = 32, 4
        for dy in range(-3, 4):
            for dx in range(-3, 4):
                if dx * dx + dy * dy <= 9 and (dx - 1.4) ** 2 + (dy + 0.6) ** 2 > 5.5:
                    self._pt(d, mx + dx, my + dy, (235, 232, 200))

    def _tree(self, d):
        tx = self.TREE_X
        cover = min(1.0, self.tick / 320.0)
        for top, rows, base_half in ((4, 6, 4), (8, 7, 6), (13, 8, 8)):
            for row in range(rows):
                y = top + row
                half = 1 + (base_half - 1) * row / (rows - 1)
                for dx in range(-int(half), int(half) + 1):
                    shade = (20, 95, 45) if dx < 0 else (34, 140, 62)
                    if (dx + y) % 3 == 0:
                        shade = (14, 70, 35)
                    self._pt(d, tx + dx, y, shade)
                    edge = abs(dx) >= int(half) - 1 or row == 0
                    if edge and ((dx * 7 + y * 13) % 10) / 10.0 < cover * 0.8:
                        self._pt(d, tx + dx, y - (1 if row == 0 else 0), self.SNOW)
        for y in range(21, BAND_H):
            for dx in (-1, 0, 1):
                self._pt(d, tx + dx, y, (95, 60, 30) if dx else (120, 78, 38))
        palette = [(255, 60, 60), (255, 210, 70), (80, 150, 255), (90, 255, 120)]
        lights = [(-2, 7), (2, 6), (-3, 11), (1, 12), (4, 13), (-5, 17), (-1, 18), (3, 17), (6, 19)]
        for i, (lx, ly) in enumerate(lights):
            c = palette[(i + self.tick // 5) % len(palette)]
            if (i * 3 + self.tick // 3) % 7:
                self._pt(d, tx + lx, ly, c)
        glow = int(190 + 65 * math.sin(self.tick * 0.2))
        star = (glow, glow, 70)
        for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)):
            self._pt(d, tx + dx, 2 + dy, star if (dx, dy) == (0, 0) else (glow // 2, glow // 2, 40))

    def _snowman(self, d):
        base, mid, head = self.base_ball(), self.mid_ball(), self.head_ball()
        shown = self.details_shown()
        sx = self.SNOWMAN_X
        arm_y = self.MID_CY
        if "arms" in shown:
            wave = math.sin(self.tick * 0.25) * 2.5 if (self.tick // 40) % 3 == 0 else 0
            self._line(d, sx - 3, arm_y, sx - 8, arm_y - 4, (110, 70, 35))
            self._pt(d, sx - 9, arm_y - 5, (110, 70, 35))
            self._pt(d, sx - 8, arm_y - 6, (110, 70, 35))
            ex, ey = sx + 8, arm_y - 4 + wave
            self._line(d, sx + 3, arm_y, ex, ey, (110, 70, 35))
            self._pt(d, ex + 1, ey - 1, (110, 70, 35))
            self._pt(d, ex, ey - 2, (110, 70, 35))
        for ball in (base, mid):
            if ball:
                cx, cy, r, rolling = ball
                spin = -(WIDTH + 2 - cx) / max(r, 1) if rolling else None
                self._ball(d, cx, cy, r, spin)
        if head:
            self._ball(d, head[0], head[1], head[2])
        hy = round(head[1]) if head else 0
        if "eyes" in shown:
            self._pt(d, sx - 1, hy - 1, self.COAL)
            self._pt(d, sx + 1, hy - 1, self.COAL)
        if "nose" in shown:
            for i, c in enumerate(((255, 150, 20), (235, 115, 10), (200, 85, 5))):
                self._pt(d, sx + i, hy, c)
        if "smile" in shown:
            for dx, dy in ((-2, 1), (-1, 2), (0, 2), (1, 2), (2, 1)):
                self._pt(d, sx + dx, hy + dy, self.COAL)
        if "buttons" in shown:
            for by in (self.MID_CY + 1, self.BASE_CY - 2, self.BASE_CY + 1):
                self._pt(d, sx, by, self.COAL)
        if "scarf" in shown:
            red, white = (210, 35, 45), (240, 230, 230)
            ny = round(self.HEAD_CY + self.HEAD_R)
            for dx in range(-3, 4):
                self._pt(d, sx + dx, ny, red if dx % 2 else white)
            flutter = 1 if math.sin(self.tick * 0.3) > 0 else 0
            self._pt(d, sx + 2, ny + 1, red)
            self._pt(d, sx + 2 + flutter, ny + 2, white)
            self._pt(d, sx + 3 + flutter, ny + 3, red)
        if "hat" in shown:
            t = self.tick - (self.T_DETAIL + self.DETAIL_STEP * self.DETAILS.index("hat"))
            drop = max(0, 6 - t)
            brim = round(self.HEAD_CY - self.HEAD_R) - drop
            hat, rim = (50, 50, 66), (95, 95, 120)
            for dx in range(-3, 4):
                self._pt(d, sx + dx, brim, rim)
            for y in range(brim - 4, brim):
                for dx in range(-2, 3):
                    self._pt(d, sx + dx, y, (175, 30, 40) if y == brim - 1 else hat)
            for dx in range(-2, 3):
                self._pt(d, sx + dx, brim - 4, rim)
            settled = min(5, max(0, (t - 20) // 25))
            for dx in (0, -1, 1, -2, 2)[:settled]:
                self._pt(d, sx + dx, brim - 5, self.SNOW)

    def draw(self, d):
        self._sky(d)
        self._draw_far(d)
        self._tree(d)
        self._snowman(d)
        self._pile(d)
        self._draw_flakes(d)


def _draw_grid(draw, now, accent, tick):
    """Dot-grid calendar: 7 columns (Sun..Sat), one 6x3 block per day."""
    first_wd, n_days = _cal.monthrange(now.year, now.month)
    first_col = (first_wd + 1) % 7        # convert Mon=0 to Sun=0
    for day in range(1, n_days + 1):
        idx = first_col + day - 1
        row, col = divmod(idx, 7)
        x = GRID_X + col * CELL_W
        y = GRID_Y + row * CELL_H
        if day == now.day:
            pulse = 0.6 + 0.4 * math.sin(tick * 0.15)
            c = tuple(int(ch * pulse) for ch in accent)
        elif day < now.day:
            c = PAST_COLOR
        else:
            c = FUTURE_COLOR
        draw.rectangle([x, y, x + 5, y + 2], fill=c)


def _render(now, scene, tick):
    image = Image.new("RGB", (WIDTH, HEIGHT), BG_COLOR)
    draw = ImageDraw.Draw(image)
    accent = MONTH_ACCENT[now.month]

    header = "{} {}".format(MONTH_NAMES[now.month - 1], now.day)
    hx = max(0, (WIDTH - _text_width(header, scale=1)) // 2)
    _draw_text(draw, header, hx, 1, accent, scale=1, spacing=1)

    scene.draw(draw)
    _draw_grid(draw, now, accent, tick)
    return image


def run(matrix, duration=60):
    """Run the monthly calendar display for the specified duration."""
    start_time = time.time()
    scene = None
    tick = 0
    try:
        while time.time() - start_time < duration:
            if should_stop():
                break
            now = datetime.now()
            if scene is None or (scene.month, scene.day) != (now.month, now.day):
                scene = MonthScene(now.month, now.day)
            image = _render(now, scene, tick)
            matrix.SetImage(image)
            tick += 1
            time.sleep(0.1)   # ~10 FPS
    except Exception as e:
        logger.error("Error in month_calendar display: %s", e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:
            pass
