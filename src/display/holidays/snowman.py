#!/usr/bin/env python3
"""A snowman builds itself on a snowy Christmas night.

Snow falls and settles into drifts. A small snowball rolls in from the left,
growing as it gathers snow and leaving a packed track; a second one rolls in
from the right and is lifted on top; the head drops on with a bounce; then the
coal eyes, carrot nose, smile, buttons, stick arms, scarf and top hat arrive
in turn. The finished snowman waves until a flurry whites the scene out and
the build starts again.
"""

import math
import random

from PIL import Image, ImageDraw

from src.display.holidays._scene import FPS, HEIGHT, WIDTH, mix, play, scale, sky, smoothstep

GROUND = 57
MAX_DRIFT = 3.5
SNOWMAN_X = 38
BASE_R, MID_R, HEAD_R = 9, 6.5, 4.5
BASE_CY = GROUND - BASE_R + 2
MID_CY = BASE_CY - BASE_R - MID_R + 3
HEAD_CY = MID_CY - MID_R - HEAD_R + 2

T_BASE = FPS * 2
ROLL = FPS * 5
T_MID = T_BASE + ROLL + FPS // 2
T_LIFT = T_MID + ROLL
LIFT = FPS
T_HEAD = T_LIFT + LIFT + FPS // 3
DROP = FPS
T_DETAIL = T_HEAD + DROP + FPS // 2
DETAIL_STEP = FPS * 4 // 5
DETAILS = ("eyes", "nose", "smile", "buttons", "arms", "scarf", "hat")
T_DONE = T_DETAIL + DETAIL_STEP * len(DETAILS)
T_FLURRY = T_DONE + FPS * 14
FLURRY = FPS * 3
CYCLE = T_FLURRY + FLURRY

SNOW = (236, 242, 255)
SNOW_SHADE = (150, 170, 215)
SNOW_DEEP = (95, 115, 170)
PACKED = (175, 192, 228)
COAL = (18, 18, 28)
CARROT = (255, 120, 20)
TWIG = (110, 70, 35)
SCARF = (220, 30, 40)
SCARF_STRIPE = (255, 230, 230)
HAT = (22, 22, 34)
HAT_BAND = (40, 170, 70)
SKY_TOP, SKY_LOW = (3, 5, 28), (28, 40, 92)
LIGHTS = [(255, 60, 60), (255, 210, 60), (60, 160, 255), (80, 255, 120), (255, 120, 220)]


class Snowman:
    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.tick = 0
        self.depth = [1.0 + 0.4 * math.sin(x * 0.3) for x in range(WIDTH)]
        self.packed = [False] * WIDTH
        self.flakes = [self._flake(anywhere=True) for _ in range(46)]
        r = random.Random(1225)
        self.stars = [(r.randint(0, WIDTH - 1), r.randint(0, 30), r.uniform(0, 6.28)) for _ in range(22)]
        self.bg = self._background()

    def _flake(self, anywhere=False):
        r = self.rng
        return [r.uniform(0, WIDTH), r.uniform(-4, GROUND) if anywhere else r.uniform(-6, -1),
                r.uniform(0.18, 0.45), r.uniform(0, 6.28), r.random() < 0.3]

    def _background(self):
        img = sky(SKY_TOP, SKY_LOW)
        d = ImageDraw.Draw(img)
        d.ellipse([49, 4, 59, 14], fill=(235, 235, 210))
        d.ellipse([52, 6, 54, 8], fill=(205, 205, 185))
        d.ellipse([55, 10, 57, 12], fill=(210, 210, 190))
        d.polygon([(0, 46), (14, 38), (30, 44), (46, 36), (64, 43), (64, 58), (0, 58)], fill=(22, 30, 70))
        for i, w in enumerate((3, 5, 7, 9, 11)):
            y = 30 + i * 5
            d.polygon([(10, y - 6), (10 - w, y + 2), (10 + w, y + 2)], fill=(16, 70, 40))
        d.rectangle([9, 52, 11, 56], fill=(70, 45, 25))
        d.polygon([(10, 21), (11, 23), (13, 23), (11, 24), (12, 26), (10, 25), (8, 26), (9, 24),
                   (7, 23), (9, 23)], fill=(255, 220, 60))
        return img

    # -- state ---------------------------------------------------------------
    @property
    def phase(self):
        return self.tick % CYCLE

    @property
    def cleared(self):
        """The flurry has peaked and hidden the old snowman."""
        return self.phase >= T_FLURRY + FLURRY // 2

    def surface(self, x):
        return GROUND - self.depth[int(max(0, min(WIDTH - 1, x)))]

    def base(self):
        """(x, cy, r, roll angle) of the bottom ball, or None before it starts."""
        p = (self.phase - T_BASE) / ROLL
        if p < 0 or self.cleared:
            return None
        p = smoothstep(min(1.0, p))
        r = 2 + (BASE_R - 2) * p
        x = -10 + (SNOWMAN_X + 10) * p
        return x, GROUND - r + 2 * p, r, (x + 10) / max(r, 1)

    def middle(self):
        t = self.phase
        if t < T_MID or self.cleared:
            return None
        if t < T_LIFT:
            p = smoothstep((t - T_MID) / ROLL)
            r = 2 + (MID_R - 2) * p
            x = WIDTH + 10 - (WIDTH + 10 - 56) * p
            return x, GROUND - r + 1, r, -(WIDTH + 10 - x) / max(r, 1)
        p = smoothstep(min(1.0, (t - T_LIFT) / LIFT))
        x = 56 + (SNOWMAN_X - 56) * p
        y = (GROUND - MID_R + 1) + (MID_CY - (GROUND - MID_R + 1)) * p - 10 * math.sin(math.pi * p)
        return x, y, MID_R, 0.0

    def head(self):
        t = self.phase - T_HEAD
        if t < 0 or self.cleared:
            return None
        p = min(1.0, t / DROP)
        y = -HEAD_R - 2 + (HEAD_CY + HEAD_R + 2) * p * p
        if p >= 1.0:
            y = HEAD_CY - 2.0 * abs(math.sin(min(1.0, (t - DROP) / (FPS / 2)) * math.pi)) * \
                max(0.0, 1 - (t - DROP) / (FPS / 2))
        return SNOWMAN_X, y, HEAD_R

    def detail(self, name):
        """0..1 progress of one finishing detail."""
        i = DETAILS.index(name)
        return smoothstep((self.phase - T_DETAIL - i * DETAIL_STEP) / (DETAIL_STEP * 0.8))

    def flurry(self):
        t = self.phase - T_FLURRY
        return 0.0 if t < 0 else math.sin(math.pi * t / FLURRY)

    def _reset(self):
        self.depth = [1.0 + 0.4 * math.sin(x * 0.3 + self.tick) for x in range(WIDTH)]
        self.packed = [False] * WIDTH

    def update(self):
        self.tick += 1
        if self.phase == T_FLURRY + FLURRY // 2:
            self._reset()
        wind = 0.15 * math.sin(self.tick / 70.0) + 0.9 * self.flurry()
        for f in self.flakes:
            f[1] += f[2] * (1 + 2 * self.flurry())
            f[0] = (f[0] + wind + 0.12 * math.sin(f[3] + self.tick * 0.05)) % WIDTH
            if f[1] >= self.surface(f[0]):
                x = int(f[0])
                if not self.packed[x]:
                    self.depth[x] = min(MAX_DRIFT, self.depth[x] + 0.05)
                f[:] = self._flake()
        for ball in (self.base(), self.middle()):
            if ball and self.phase < T_LIFT + LIFT:
                x, _, r, _ = ball
                for cx in range(int(x - r * 0.6), int(x + r * 0.6) + 1):
                    if 0 <= cx < WIDTH:
                        self.depth[cx] = max(0.6, self.depth[cx] - 0.04)
                        self.packed[cx] = True

    # -- drawing -------------------------------------------------------------
    @staticmethod
    def _ball(d, x, y, r, angle=None):
        d.ellipse([x - r, y - r, x + r, y + r], fill=SNOW_SHADE)
        k = r * 0.86
        d.ellipse([x - r * 0.12 - k, y - r * 0.14 - k, x - r * 0.12 + k, y - r * 0.14 + k], fill=SNOW)
        d.point((x - r * 0.45, y - r * 0.5), fill=(255, 255, 255))
        if angle is not None and r > 3:
            for off in (0.0, 2.3, 4.1):
                a = angle + off
                d.point((x + math.cos(a) * r * 0.55, y + math.sin(a) * r * 0.55), fill=SNOW_SHADE)

    def _ground(self, img):
        px = img.load()
        for x in range(WIDTH):
            top = self.surface(x)
            y0 = int(top)
            for y in range(max(0, y0), HEIGHT):
                if y == y0:
                    c = mix(PACKED if self.packed[x] else SNOW, SKY_LOW, top - y0)
                elif y < y0 + 2:
                    c = PACKED if self.packed[x] else SNOW
                else:
                    c = mix(SNOW_SHADE, SNOW_DEEP, (y - y0) / 8)
                px[x, y] = c

    def _arms(self, d, p):
        if p <= 0:
            return
        y = MID_CY - 1
        wave = math.sin(max(0, self.phase - T_DONE) / 5.0) * 0.5 if self.phase >= T_DONE else 0.0
        for side, lift in ((-1, 0.35), (1, 0.75 + wave)):
            x0 = SNOWMAN_X + side * (MID_R - 1)
            length = 9 * p
            x1 = x0 + side * math.cos(lift) * length
            y1 = y - math.sin(lift) * length
            d.line([(x0, y), (x1, y1)], fill=TWIG)
            if p >= 1:
                d.line([(x1, y1), (x1 + side * 2, y1 - 1)], fill=TWIG)
                d.line([(x1, y1), (x1, y1 - 2)], fill=TWIG)

    def _face(self, d, hx, hy):
        e = self.detail("eyes")
        blink = self.phase >= T_DONE and (self.phase // 3) % 40 == 0
        if e > 0:
            c = mix(SNOW, COAL, e)
            for ex in (-1.8, 1.4):
                d.point((hx + ex, hy - 1.2), fill=c)
                if not blink:
                    d.point((hx + ex, hy - 0.2), fill=c)
        n = self.detail("nose")
        if n > 0:
            length = 1 + 4 * n
            d.polygon([(hx, hy + 0.5), (hx + length, hy + 1.2), (hx, hy + 1.8)], fill=CARROT)
        s = self.detail("smile")
        for i in range(5):
            if s * 5 > i:
                a = math.pi * (0.2 + 0.15 * i)
                d.point((hx + math.cos(a) * 2.6 - 0.3, hy + 1 + math.sin(a) * 1.8), fill=COAL)

    def _scarf(self, d, p):
        if p <= 0:
            return
        y = MID_CY - MID_R + 1
        w = (HEAD_R + 0.8) * p
        d.rectangle([SNOWMAN_X - w, y, SNOWMAN_X + w, y + 1.5], fill=SCARF)
        if p >= 1:
            flap = math.sin(self.phase / 6.0)
            pts = [(SNOWMAN_X + 2, y + 1), (SNOWMAN_X + 4 + flap, y + 6), (SNOWMAN_X + 6 + flap, y + 5),
                   (SNOWMAN_X + 4, y + 1)]
            d.polygon(pts, fill=SCARF)
            d.point((SNOWMAN_X + 4.6 + flap, y + 4), fill=SCARF_STRIPE)
            d.point((SNOWMAN_X - 2, y + 0.5), fill=SCARF_STRIPE)
            d.point((SNOWMAN_X + 1, y + 0.5), fill=SCARF_STRIPE)

    def _hat(self, d, hx, hy, p):
        if p <= 0:
            return
        top = hy - HEAD_R - 6
        drop = (1 - p) * (top + 8)
        y = top - drop
        d.rectangle([hx - 5, y + 6, hx + 5, y + 7], fill=HAT)
        d.rectangle([hx - 3, y, hx + 3, y + 6], fill=HAT)
        d.rectangle([hx - 3, y + 4, hx + 3, y + 5], fill=HAT_BAND)
        d.point((hx + 2, y + 4), fill=(255, 60, 60))

    def render(self):
        img = self.bg.copy()
        d = ImageDraw.Draw(img)
        for x, y, ph in self.stars:
            tw = 0.5 + 0.5 * math.sin(ph + self.tick * 0.08)
            d.point((x, y), fill=scale((200, 210, 255), 0.3 + 0.7 * tw))
        for i, (lx, ly) in enumerate(((8, 31), (13, 35), (6, 40), (14, 44), (4, 49), (16, 49), (10, 42))):
            on = (self.tick // 12 + i) % 3 != 0
            d.point((lx, ly), fill=LIGHTS[i % len(LIGHTS)] if on else scale(LIGHTS[i % len(LIGHTS)], 0.3))
        for f in self.flakes:
            if f[4]:
                d.point((f[0], f[1]), fill=(110, 120, 160))
        self._ground(img)
        for ball in (self.base(), self.middle()):
            if ball:
                x, y, r, angle = ball
                d.ellipse([x - r * 0.9, GROUND - 1 + 0.5, x + r * 0.9, GROUND + 1.5], fill=SNOW_DEEP)
                self._ball(d, x, y, r, angle if self.phase < T_LIFT + LIFT else None)
        self._buttons(d)
        self._arms(d, 0.0 if self.cleared else self.detail("arms"))
        h = self.head()
        if h:
            hx, hy, hr = h
            self._ball(d, hx, hy, hr)
            self._face(d, hx, hy)
            self._scarf(d, self.detail("scarf"))
            self._hat(d, hx, hy, self.detail("hat"))
        for f in self.flakes:
            if not f[4]:
                d.point((f[0], f[1]), fill=(240, 245, 255))
        fl = self.flurry()
        if fl > 0:
            img = Image.blend(img, Image.new("RGB", img.size, (210, 222, 250)), fl * 0.92)
        return img

    def _buttons(self, d):
        b = 0.0 if self.cleared else self.detail("buttons")
        for i in range(3):
            if b * 3 > i:
                d.point((SNOWMAN_X - 0.4, MID_CY - 2 + i * 2.5), fill=COAL)


def run(matrix, duration=60):
    play(matrix, Snowman(), duration, "snowman")
