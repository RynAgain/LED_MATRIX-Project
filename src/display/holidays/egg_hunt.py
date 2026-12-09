#!/usr/bin/env python3
"""The Easter Bunny hides painted eggs in a spring meadow.

Butterflies flit over a flowery meadow under the morning sun. The Easter
Bunny hops in from the left and stops four times to tuck a painted egg into
the grass. Once he has bounded away, one egg starts to wobble, cracks
across the middle and a chick pops out wearing the top of its shell as a
hat while HAPPY EASTER appears overhead.
"""

import math
import random

from PIL import ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display.holidays._scene import FPS, HEIGHT, WIDTH, mix, play, scale, sky, smoothstep

SKY_TOP, SKY_LOW = (90, 170, 245), (210, 236, 255)
SUN, SUN_GLOW = (255, 240, 150), (255, 250, 210)
MEADOW, MEADOW_DARK, BLADE = (120, 200, 80), (80, 165, 60), (60, 140, 50)
FLOWERS = ((255, 120, 170), (255, 220, 80), (250, 250, 250), (190, 130, 255))
GROUND = 56                     # eggs and paws rest on this row
TEXT_Y = 3

EGG_COLORS = (
    ((255, 140, 180), (255, 240, 120)),
    ((140, 200, 255), (255, 255, 255)),
    ((190, 140, 255), (140, 230, 160)),
    ((255, 200, 100), (240, 90, 120)),
)
PATTERNS = ("stripes", "dots", "zigzag", "band")
EGG = [
    "..XXX..",
    ".XXXXX.",
    "XXXXXXX",
    "XXXXXXX",
    "XXXXXXX",
    "XXXXXXX",
    "XXXXXXX",
    ".XXXXX.",
    "..XXX..",
]
EGG_W, EGG_H = 7, 9
CRACK_ROW = 4
SPOTS = (8, 22, 36, 50)         # left edge of each egg
HATCHER = 2

HOP_LEN, HOP_TIME, HOP_HEIGHT = 7, 10, 5
PAUSE = FPS * 4 // 5
DROP_AT = 6                     # frames into a pause when the egg appears

PALETTE = {"W": (250, 250, 255), "w": (200, 200, 220), "p": (255, 170, 200), "k": (30, 20, 40),
           "n": (255, 120, 160), "t": (255, 255, 255)}
BUNNY = [
    [
        ".......WW.WW.",
        ".......Wp.Wp.",
        ".......Wp.Wp.",
        ".......WW.WW.",
        "......WWWWWW.",
        "......WWWWkWW",
        "...WWWWWWWWWn",
        ".WWWWWWWWWWW.",
        "ttWWWWWWWWW..",
        "ttWWWWWWWWW..",
        ".wWWWWWWWWw..",
        "..WWw..WWw...",
    ],
    [
        "........WW.WW",
        "........Wp.Wp",
        ".......WWp.Wp",
        ".......WWWWWW",
        "......WWWWkWW",
        "...WWWWWWWWWn",
        ".WWWWWWWWWWW.",
        "ttWWWWWWWWW..",
        "ttWWWWWWWW...",
        "wWW.....WW...",
        "WW.......W...",
        "..........W..",
    ],
]
BUNNY_W, BUNNY_H = 13, 12

CHICK = [
    "..yyy..",
    ".yyyyy.",
    ".ykyyyo",
    ".yyyyy.",
    "yyyyyyy",
]
BUTTERFLY_OPEN = ((1, -2), (2, -2), (1, -1), (2, -1), (3, -1), (1, 0), (2, 0), (1, 1), (2, 1))
BUTTERFLY_SHUT = ((1, -2), (1, -1), (1, 0), (1, 1))
CHICK_COLORS = {"y": (255, 220, 60), "k": (30, 20, 20), "o": (255, 140, 30)}


def _schedule():
    """Bunny path as (start frame, end frame, x from, x to, hop?) and egg drop frames."""
    steps, drops = [], []
    x, t = -BUNNY_W - 1, 0
    for spot in SPOTS + (WIDTH + 2,):
        while x < spot:
            nx = min(spot, x + HOP_LEN)
            steps.append((t, t + HOP_TIME, x, nx, True))
            x, t = nx, t + HOP_TIME
        if spot < WIDTH:
            steps.append((t, t + PAUSE, x, x, False))
            drops.append(t + DROP_AT)
            t += PAUSE
    return steps, drops


STEPS, DROPS = _schedule()
T_GONE = STEPS[-1][1]
T_WOBBLE = T_GONE + FPS // 3
T_CRACK = T_WOBBLE + FPS * 3 // 2
T_HATCH = T_CRACK + FPS * 2 // 3
HATCH_TIME = FPS * 2 // 3
T_TEXT = T_HATCH + FPS // 2
CYCLE = FPS * 18
FADE_TIME = FPS


def egg_cells(pattern, colors):
    base, accent = colors
    cells = {}
    for y, line in enumerate(EGG):
        for x, ch in enumerate(line):
            if ch != "X":
                continue
            if pattern == "stripes":
                on = y in (2, 6)
            elif pattern == "dots":
                on = (x + y) % 3 == 0 and 1 < y < 8
            elif pattern == "zigzag":
                on = y in ((3, 6) if x % 2 else (4, 5))
            else:
                on = 3 <= y <= 5
            shade = 0.82 if x >= 5 or y >= 7 else 1.0
            cells[(x, y)] = scale(accent if on else base, shade)
            if (x, y) == (2, 1):
                cells[(x, y)] = mix(cells[(x, y)], (255, 255, 255), 0.7)
    return cells


class EggHunt:
    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.tick = 0
        self.round = 0
        self.eggs = []
        self._paint()
        self.butterflies = [[self.rng.uniform(0, 6.28), self.rng.uniform(0.012, 0.02),
                             self.rng.choice(((255, 160, 60), (255, 120, 200), (120, 180, 255)))] for _ in range(2)]
        self.bg = self._background()
        self.blades = [(x, self.rng.randint(3, 6), self.rng.uniform(0, 6.28)) for x in range(0, WIDTH, 2)]

    def _paint(self):
        order = list(range(len(PATTERNS)))
        self.rng.shuffle(order)
        self.eggs = [egg_cells(PATTERNS[order[i]], EGG_COLORS[(i + self.round) % len(EGG_COLORS)])
                     for i in range(len(SPOTS))]

    def _background(self):
        img = sky(SKY_TOP, SKY_LOW)
        d = ImageDraw.Draw(img)
        for r, c in ((7, mix(SKY_TOP, SUN_GLOW, 0.35)), (5, mix(SKY_TOP, SUN_GLOW, 0.7)), (4, SUN)):
            d.ellipse([59 - r, 5 - r, 59 + r, 5 + r], fill=c)
        for x in range(WIDTH):
            far = int(42 + 2.5 * math.sin(x * 0.08 + 2.0))
            d.line([(x, far), (x, HEIGHT)], fill=MEADOW_DARK)
            near = int(48 + 1.5 * math.sin(x * 0.12))
            d.line([(x, near), (x, HEIGHT)], fill=MEADOW)
        r = random.Random(5)
        for _ in range(26):
            x, y = r.randrange(1, WIDTH - 1), r.randrange(44, HEIGHT - 2)
            c = r.choice(FLOWERS)
            d.point((x, y + 1), fill=BLADE)
            d.point((x, y), fill=c)
            if y > 50:
                d.point((x - 1, y), fill=scale(c, 0.85))
                d.point((x + 1, y), fill=scale(c, 0.85))
                d.point((x, y - 1), fill=scale(c, 0.85))
        return img

    # --- timeline ---------------------------------------------------------

    def bunny(self):
        """(x, y, hopping) or None when off stage."""
        for start, end, x0, x1, hop in STEPS:
            if start <= self.tick < end:
                f = (self.tick - start) / (end - start)
                lift = math.sin(f * math.pi) * HOP_HEIGHT if hop else 0.0
                return x0 + (x1 - x0) * f, GROUND - BUNNY_H + 1 - lift, hop and 0.1 < f < 0.9
        return None

    def eggs_shown(self):
        return sum(1 for t in DROPS if self.tick >= t)

    def egg_offset(self, i):
        """Vertical bounce of a freshly dropped egg."""
        t = self.tick - DROPS[i]
        return -int(round(abs(math.sin(t * 0.35)) * 3 * max(0.0, 1.0 - t / 15.0)))

    def wobble(self):
        t = self.tick - T_WOBBLE
        if t < 0 or self.tick >= T_HATCH:
            return 0
        burst = t % 15
        return (-1, 0, 1, 0)[burst % 4] if burst < 8 else 0

    def hatch(self):
        return smoothstep((self.tick - T_HATCH) / HATCH_TIME)

    def scene_alpha(self):
        return 1.0 - smoothstep((self.tick - (CYCLE - FADE_TIME)) / FADE_TIME)

    def text_alpha(self):
        return smoothstep((self.tick - T_TEXT) / (FPS * 0.6)) * self.scene_alpha()

    def update(self):
        self.tick += 1
        if self.tick >= CYCLE:
            self.tick = 0
            self.round += 1
            self._paint()

    # --- drawing ----------------------------------------------------------

    def _put(self, px, x, y, c, alpha=1.0):
        if 0 <= x < WIDTH and 0 <= y < HEIGHT:
            px[x, y] = c if alpha >= 1.0 else mix(px[x, y], c, alpha)

    def _egg(self, px, i, alpha):
        x0 = SPOTS[i]
        y0 = GROUND - EGG_H + 1 + self.egg_offset(i)
        cells = self.eggs[i]
        if i == HATCHER and self.tick >= T_WOBBLE:
            x0 += self.wobble()
            if self.tick >= T_HATCH:
                self._hatched(px, x0, y0, cells, alpha)
                return
        cracked = i == HATCHER and self.tick >= T_CRACK
        for (x, y), c in cells.items():
            if cracked and y == CRACK_ROW - (x % 2) and 0 < x < EGG_W - 1:
                c = (90, 60, 40)
            self._put(px, x0 + x, y0 + y, c, alpha)

    def _hatched(self, px, x0, y0, cells, alpha):
        h = self.hatch()
        rise = int(round(h * 5))
        for (x, y), c in cells.items():
            if y > CRACK_ROW - (x % 2):
                self._put(px, x0 + x, y0 + y, c, alpha)
        blink = (self.tick // 6) % 25 == 0
        cy = y0 + CRACK_ROW - rise
        for row, line in enumerate(CHICK):
            for col, ch in enumerate(line):
                if ch == "." or cy + row > y0 + CRACK_ROW + 1:
                    continue
                c = CHICK_COLORS["y"] if blink and ch == "k" else CHICK_COLORS[ch]
                self._put(px, x0 + col, cy + row, c, alpha)
        tilt = 1 if h >= 1.0 else 0
        for (x, y), c in cells.items():
            if y <= CRACK_ROW - (x % 2):
                self._put(px, x0 + x + tilt, cy + y - CRACK_ROW + (x // 4 if tilt else 0) - 1, c, alpha)

    def _bunny(self, px):
        pos = self.bunny()
        if pos is None:
            return
        x, y, hopping = pos
        ox, oy = int(round(x)), int(round(y))
        for row, line in enumerate(BUNNY[1 if hopping else 0]):
            for col, ch in enumerate(line):
                if ch != ".":
                    self._put(px, ox + col, oy + row, PALETTE[ch])

    def _butterflies(self, px):
        for ph, speed, color in self.butterflies:
            a = ph + self.tick * speed
            x = int(32 + 26 * math.sin(a))
            y = int(30 + 8 * math.sin(a * 2.3) + 2 * math.sin(self.tick * 0.3))
            open_ = (self.tick // 4) % 2 == 0
            wings = BUTTERFLY_OPEN if open_ else BUTTERFLY_SHUT
            for dx, dy in wings:
                self._put(px, x + dx, y + dy, color if dy < 1 else scale(color, 0.75))
                self._put(px, x - dx, y + dy, color if dy < 1 else scale(color, 0.75))
            for dy in (-1, 0, 1):
                self._put(px, x, y + dy, (60, 40, 30))

    def _grass(self, px):
        for x, h, ph in self.blades:
            sway = math.sin(ph + self.tick * 0.08)
            for k in range(h):
                X = x + int(round(sway * k / h))
                self._put(px, X, HEIGHT - 1 - k + 6 - h, BLADE if k < h - 1 else MEADOW)

    def render(self):
        img = self.bg.copy()
        d = ImageDraw.Draw(img)
        px = img.load()
        self._butterflies(px)
        alpha = self.scene_alpha()
        for i in range(self.eggs_shown()):
            self._egg(px, i, alpha)
        self._bunny(px)
        self._grass(px)

        a = self.text_alpha()
        if a > 0.0:
            for text, y, color in (("HAPPY", TEXT_Y, (255, 120, 180)), ("EASTER", TEXT_Y + 9, (170, 110, 255))):
                tx = (WIDTH - _text_width(text)) // 2
                _draw_text(d, text, tx + 1, y + 1, mix(SKY_TOP, (255, 255, 255), a))
                _draw_text(d, text, tx, y, mix(SKY_TOP, color, a))
        return img


def run(matrix, duration=60):
    play(matrix, EggHunt(), duration, "egg hunt")
