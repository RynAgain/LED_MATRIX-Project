#!/usr/bin/env python3
"""Cupid fills a heart for Valentine's Day.

Under a rose dusk sky, with little hearts drifting up past the clouds, an
empty heart beats slowly in the middle of the panel. Cupid flutters in from
the left, draws his bow and looses an arrow straight through it. The heart
floods red from the tip up, flashes, throws off a spray of tiny hearts and
starts to race; a candy-heart message appears underneath while Cupid flies
off. The heart drains and the next message waits for the next arrow.
"""

import math
import random

from PIL import ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display.holidays._scene import FPS, HEIGHT, WIDTH, mix, play, scale, sky, smoothstep

SKY_TOP, SKY_LOW = (40, 6, 44), (190, 70, 120)
CLOUD, CLOUD_SHADE = (255, 196, 214), (214, 140, 178)

HEART_CX, HEART_CY = 32, 27
HEART_SCALE = 12.5
EMPTY = (58, 10, 40)
RED = (232, 22, 62)
RED_DEEP = (160, 8, 42)
SHINE = (255, 150, 176)
OUTLINE = (255, 110, 170)
GLOW = (150, 40, 100)
GOLD = (255, 200, 70)
SILVER = (225, 230, 240)
FLETCH = (255, 120, 190)
TEXT_Y = 45

MESSAGES = ("BE MINE", "XOXO", "LOVE YOU", "HUG ME", "TRUE LOVE", "SWEET", "CRUSH")

# Timeline, in frames
T_AIM = FPS * 3
T_SHOOT = T_AIM + FPS * 2 // 3
ARROW_SPEED = 1.7
ARROW_LEN = 14
ARROW_STOP = HEART_CX + 17     # tip pokes out the far side
FILL_TIME = FPS * 6 // 5
LEAVE_DELAY = FPS
LEAVE_TIME = FPS * 2
TEXT_DELAY = FPS * 6 // 5
DRAIN_TIME = FPS
CYCLE = FPS * 16

PALETTE = {
    "y": (255, 214, 96), "F": (255, 204, 168), "f": (232, 160, 130), "k": (60, 30, 40),
    "W": (255, 255, 255), "w": (200, 214, 240), "p": (255, 176, 204), "b": (200, 140, 50),
    "s": (240, 240, 240), "r": (255, 90, 120),
}

# Cupid facing right; wings down / up.  Row 5 is the bow's nocking point.
CUPID = [
    [
        "....yyy.....",
        "...yyFFy....",
        "...FFkFF....",
        "....FrF.....",
        "WW..fFF..b..",
        "WWW.FFFFFbs.",
        "wWWppppF.bs.",
        ".ww.ppp..bs.",
        "....F.F..b..",
        "....f.f.....",
    ],
    [
        "WW..yyy.....",
        "WWWyyFFy....",
        ".wWFFkFF....",
        "..w.FrF.....",
        "....fFF..b..",
        "....FFFFFbs.",
        "...ppppF.bs.",
        "....ppp..bs.",
        "....F.F..b..",
        "....f.f.....",
    ],
]
NOCK = (9, 5)

TINY_HEART = ((1, 0), (3, 0), (0, 1), (1, 1), (2, 1), (3, 1), (4, 1), (1, 2), (2, 2), (3, 2), (2, 3))
MINI_HEART = ((0, 0), (2, 0), (0, 1), (1, 1), (2, 1), (1, 2))


def heart_value(x, y):
    """Implicit heart curve: negative inside, unit-sized, tip at y = -1."""
    q = x * x + y * y - 1.0
    return q * q * q - x * x * y * y * y


def heart_mask(size):
    """Pixels inside a heart of ``size`` pixels per unit, relative to its centre."""
    reach = int(math.ceil(size * 1.3)) + 1
    inside = []
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            if heart_value(dx / size, -dy / size) < 0.0:
                inside.append((dx, dy))
    return inside


def beat(t, period):
    """Lub-dub pulse in 0..1 for a heartbeat of ``period`` frames."""
    p = (t % period) / period
    lub = math.exp(-((p - 0.10) / 0.05) ** 2)
    dub = 0.6 * math.exp(-((p - 0.30) / 0.05) ** 2)
    return lub + dub


def _ease_out(t):
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


class Cupid:
    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.tick = 0
        self.round = 0
        self.message = self.rng.randrange(len(MESSAGES))
        self.masks = {}
        self.floaters = [self._floater(anywhere=True) for _ in range(16)]
        self.burst = []
        self.hit_at = None
        self.arrow_x = None
        self.bg = self._background()

    # --- setup ------------------------------------------------------------

    def _floater(self, anywhere=False):
        r = self.rng
        return [r.uniform(0, WIDTH), r.uniform(0, HEIGHT) if anywhere else HEIGHT + 4,
                r.uniform(0.08, 0.22), r.uniform(0, 6.28), r.random() < 0.4,
                r.choice(((255, 120, 170), (255, 170, 200), (230, 70, 120)))]

    def _background(self):
        img = sky(SKY_TOP, SKY_LOW)
        d = ImageDraw.Draw(img)
        for cx, cy, r in ((6, 60, 9), (20, 63, 10), (36, 61, 8), (50, 63, 11), (63, 59, 8)):
            d.ellipse([cx - r, cy - r + 2, cx + r, cy + r + 2], fill=CLOUD_SHADE)
            d.ellipse([cx - r, cy - r, cx + r, cy + r - 1], fill=CLOUD)
        return img

    def _mask(self, size):
        key = round(size * 4) / 4.0
        if key not in self.masks:
            self.masks[key] = heart_mask(key)
        return self.masks[key]

    # --- timeline ---------------------------------------------------------

    def cupid_pos(self):
        t = self.tick
        if self.hit_at is not None and t >= self.hit_at + LEAVE_DELAY:
            f = smoothstep((t - self.hit_at - LEAVE_DELAY) / LEAVE_TIME)
            return 3 + f * 70, HEART_CY - NOCK[1] - f * 34
        x = -14 + 17 * _ease_out(t / T_AIM)
        bob = 0.0 if t >= T_AIM else 1.5 * math.sin(t * 0.25)
        return x, HEART_CY - NOCK[1] + bob

    def fill(self):
        """How full the heart is, 0..1."""
        if self.hit_at is None:
            return 0.0
        t = self.tick - self.hit_at
        level = smoothstep(t / FILL_TIME)
        drain_start = CYCLE - DRAIN_TIME
        if self.tick >= drain_start:
            level *= 1.0 - smoothstep((self.tick - drain_start) / DRAIN_TIME)
        return level

    def text_alpha(self):
        if self.hit_at is None:
            return 0.0
        rise = smoothstep((self.tick - self.hit_at - TEXT_DELAY) / (FPS * 0.5))
        fall = 1.0 - smoothstep((self.tick - (CYCLE - DRAIN_TIME)) / (FPS * 0.6))
        return rise * fall

    def update(self):
        self.tick += 1
        if self.tick >= CYCLE:
            self.tick = 0
            self.round += 1
            self.message = (self.message + 1) % len(MESSAGES)
            self.hit_at = None
            self.arrow_x = None
        if self.tick == T_SHOOT:
            x, y = self.cupid_pos()
            self.arrow_x = x + NOCK[0]
        elif self.arrow_x is not None and self.hit_at is None:
            self.arrow_x += ARROW_SPEED
            if self.arrow_x >= ARROW_STOP:
                self.hit_at = self.tick
                self._spray()

        for f in self.floaters:
            f[1] -= f[2]
            if f[1] < -5:
                f[:] = self._floater()
        for p in self.burst:
            p[0] += p[2]
            p[1] += p[3]
            p[3] += 0.015
            p[2] *= 0.97
            p[4] -= 1
        self.burst = [p for p in self.burst if p[4] > 0]

    def _spray(self):
        r = self.rng
        for i in range(16):
            a = i / 16.0 * 6.283 + r.uniform(-0.2, 0.2)
            v = r.uniform(0.5, 1.1)
            self.burst.append([HEART_CX, HEART_CY - 2, math.cos(a) * v, math.sin(a) * v - 0.4,
                               r.randint(FPS, FPS * 2), r.random() < 0.5])

    # --- drawing ----------------------------------------------------------

    @staticmethod
    def _stamp(px, shape, x, y, color):
        for dx, dy in shape:
            X, Y = x + dx, y + dy
            if 0 <= X < WIDTH and 0 <= Y < HEIGHT:
                px[X, Y] = color

    def _heart(self, px):
        racing = self.hit_at is not None and self.fill() > 0.5
        pulse = beat(self.tick, FPS * 0.55 if racing else FPS * 0.9)
        size = HEART_SCALE * (1.0 + 0.06 * pulse)
        fill = self.fill()
        level = -1.0 + 2.3 * fill
        flash = 0.0
        if self.hit_at is not None:
            flash = max(0.0, 1.0 - (self.tick - self.hit_at) / (FPS * 0.4))

        if fill > 0.0:
            for dx, dy in self._mask(size + 1.6):
                X, Y = HEART_CX + dx, HEART_CY + dy
                if 0 <= X < WIDTH and 0 <= Y < HEIGHT:
                    px[X, Y] = mix(px[X, Y], GLOW, 0.55 * fill + 0.3 * flash)

        inside = self._mask(size)
        cells = set(inside)
        for dx, dy in inside:
            X, Y = HEART_CX + dx, HEART_CY + dy
            if not (0 <= X < WIDTH and 0 <= Y < HEIGHT):
                continue
            ux, uy = dx / size, -dy / size
            edge = ((dx + 1, dy) not in cells or (dx - 1, dy) not in cells
                    or (dx, dy + 1) not in cells or (dx, dy - 1) not in cells)
            wave = 0.05 * math.sin(ux * 5.0 + self.tick * 0.2)
            if edge:
                c = OUTLINE
            elif uy < level + wave:
                c = mix(RED_DEEP, RED, 0.45 + 0.55 * (uy + 1.0) / 2.3)
                if math.hypot(ux + 0.5, uy - 0.55) < 0.22:
                    c = SHINE
            else:
                c = EMPTY
            if flash:
                c = mix(c, (255, 255, 255), flash * 0.7)
            px[X, Y] = c

    @staticmethod
    def _arrow(d, x, y):
        tip = int(round(x))
        tail = tip - ARROW_LEN
        d.line([(tail + 2, y), (tip - 1, y)], fill=GOLD)
        d.point((tip, y), fill=SILVER)
        d.point((tip - 1, y - 1), fill=SILVER)
        d.point((tip - 1, y + 1), fill=SILVER)
        for i in range(3):
            d.point((tail + i, y - 1), fill=FLETCH)
            d.point((tail + i, y + 1), fill=FLETCH)

    def _cupid(self, px):
        """Draw Cupid; returns the nocked arrow's tip while the bow is drawn."""
        x, y = self.cupid_pos()
        frame = CUPID[(self.tick // 5) % 2]
        drawn = T_AIM <= self.tick < T_SHOOT
        ox, oy = int(round(x)), int(round(y))
        for row, line in enumerate(frame):
            for col, ch in enumerate(line):
                if ch == ".":
                    continue
                if ch == "s" and drawn:
                    col -= 1
                X, Y = ox + col, oy + row
                if 0 <= X < WIDTH and 0 <= Y < HEIGHT:
                    px[X, Y] = PALETTE[ch]
        return (ox + NOCK[0] + 1, oy + NOCK[1]) if drawn else None

    def render(self):
        img = self.bg.copy()
        d = ImageDraw.Draw(img)
        px = img.load()
        for x, y, _v, ph, tiny, color in self.floaters:
            sway = 1.5 * math.sin(ph + self.tick * 0.04)
            self._stamp(px, MINI_HEART if tiny else TINY_HEART, int(x + sway), int(y),
                        scale(color, 0.45))

        self._heart(px)

        if self.arrow_x is not None:
            self._arrow(d, self.arrow_x, HEART_CY)
        nocked = self._cupid(px)
        if nocked:
            self._arrow(d, *nocked)

        for x, y, _vx, _vy, life, tiny in self.burst:
            fade = min(1.0, life / (FPS * 0.6))
            self._stamp(px, MINI_HEART if tiny else TINY_HEART, int(x), int(y),
                        scale((255, 90, 150), fade))

        alpha = self.text_alpha()
        if alpha > 0.0:
            text = MESSAGES[self.message]
            tx = (WIDTH - _text_width(text)) // 2
            _draw_text(d, text, tx + 1, TEXT_Y + 1, scale((90, 10, 50), alpha))
            _draw_text(d, text, tx, TEXT_Y, mix((190, 70, 120), (255, 255, 255), alpha))
        return img


def run(matrix, duration=60):
    play(matrix, Cupid(), duration, "cupid")
