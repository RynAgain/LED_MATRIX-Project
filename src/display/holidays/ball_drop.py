#!/usr/bin/env python3
"""New Year's Eve ball drop.

A glittering ball waits atop its pole between lit towers and billboards. The
countdown runs 10 to 1 in big digits as the ball slides down; at zero the year
lights up, the sky flashes, confetti pours down over the cheering crowd and
fireworks go off. Then the ball rises again for the next countdown.
"""

import math
import random

from PIL import Image, ImageChops, ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display._utils import _hsv_to_rgb
from src.display.holidays._scene import FPS, HEIGHT, WIDTH, mix, play, scale, sky, smoothstep
from src.display.holidays.fireworks import Show, new_year

POLE_X = 32
BALL_R = 5
BALL_TOP, BALL_BOTTOM = 8, 24
POLE_TOP = 2

T_COUNT = FPS * 2                       # ball waits, then 10..1
COUNT_FROM = 10
T_ZERO = T_COUNT + COUNT_FROM * FPS
T_RISE = T_ZERO + FPS * 12
RISE = FPS * 2
CYCLE = T_RISE + RISE

CROWD_Y = 58
CONFETTI = [(255, 60, 80), (255, 210, 60), (70, 200, 255), (120, 255, 120), (255, 120, 230), (255, 255, 255)]


class BallDrop:
    def __init__(self, rng=None, year=None):
        self.rng = rng or random.Random()
        self.year = str(year or new_year())
        self.tick = 0
        self.show = Show(self.rng, floor=40)
        self.glow = Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
        self.fade = [int(v * 0.8) for v in range(256)] * 3
        self.confetti = []
        r = random.Random(1231)
        self.crowd = [(x, r.uniform(0, 6.28), _hsv_to_rgb(r.random(), 0.5, 0.55)) for x in range(0, WIDTH, 2)]
        self.boards = [(0, 14, 9, 8), (55, 18, 9, 7), (2, 30, 8, 6), (54, 32, 10, 6)]
        self.bg = self._background()

    def _background(self):
        img = sky((2, 2, 16), (20, 14, 46))
        d = ImageDraw.Draw(img)
        r = random.Random(77)
        for x0, x1, top in ((0, 12, 6), (52, 64, 9), (11, 20, 20), (44, 53, 18)):
            d.rectangle([x0, top, x1, HEIGHT], fill=(14, 14, 28))
            for wy in range(top + 2, HEIGHT, 3):
                for wx in range(x0 + 1, x1, 2):
                    if r.random() < 0.3:
                        d.point((wx, wy), fill=(120, 100, 60))
        d.rectangle([24, 30, 40, HEIGHT], fill=(26, 24, 40))
        d.line([(POLE_X, POLE_TOP), (POLE_X, BALL_BOTTOM + BALL_R + 2)], fill=(110, 110, 130))
        d.rectangle([POLE_X - 6, BALL_BOTTOM + BALL_R + 2, POLE_X + 6, BALL_BOTTOM + BALL_R + 3],
                    fill=(70, 70, 90))
        return img

    # -- state ---------------------------------------------------------------
    @property
    def phase(self):
        return self.tick % CYCLE

    def count(self):
        """The countdown digit showing, 0 once the year arrives, None before."""
        t = self.phase
        if t < T_COUNT:
            return None
        if t < T_ZERO:
            return COUNT_FROM - (t - T_COUNT) // FPS
        return 0 if t < T_RISE else None

    def ball_y(self):
        t = self.phase
        if t < T_COUNT:
            return BALL_TOP
        if t < T_ZERO:
            return BALL_TOP + (BALL_BOTTOM - BALL_TOP) * (t - T_COUNT) / (T_ZERO - T_COUNT)
        if t < T_RISE:
            return BALL_BOTTOM
        return BALL_BOTTOM - (BALL_BOTTOM - BALL_TOP) * smoothstep((t - T_RISE) / RISE)

    def celebrating(self):
        return T_ZERO <= self.phase < T_RISE

    def update(self):
        self.tick += 1
        r = self.rng
        t = self.phase
        if t == T_ZERO:
            for _ in range(140):
                self.confetti.append(self._piece(r, r.uniform(-30, 0)))
            for x in (14, 32, 50):
                self.show.launch(x=x)
        if self.celebrating():
            if r.random() < 0.6:
                self.confetti.append(self._piece(r, -1.0))
            if r.random() < 0.05:
                self.show.launch()
        for c in self.confetti:
            c[0] += c[2] + 0.3 * math.sin(c[4] + self.tick * 0.2)
            c[1] += c[3]
        self.confetti = [c for c in self.confetti if c[1] < CROWD_Y + 2]
        self.show.update()

    @staticmethod
    def _piece(r, y):
        return [r.uniform(0, WIDTH), y, r.uniform(-0.15, 0.15), r.uniform(0.25, 0.55), r.uniform(0, 6.28),
                r.choice(CONFETTI)]

    # -- drawing -------------------------------------------------------------
    def _ball(self, d, y):
        cy = round(y)
        for dy in range(-BALL_R, BALL_R + 1):
            for dx in range(-BALL_R, BALL_R + 1):
                q = dx * dx + dy * dy
                if q > BALL_R * BALL_R + 2:
                    continue
                hue = ((dx + 6) // 2 * 0.13 + (dy + 6) // 2 * 0.21 + self.tick * 0.01) % 1.0
                glint = 1.0 if (dx * 7 + dy * 13 + self.tick // 3) % 17 == 0 else 0.0
                v = 0.55 + 0.45 * (1 - q / 30)
                c = mix(_hsv_to_rgb(hue, 0.35, v), (255, 255, 255), glint + (0.5 if (dx, dy) == (-2, -2) else 0))
                d.point((POLE_X + dx, cy + dy), fill=c)

    def _boards(self, d):
        for i, (x, y, w, h) in enumerate(self.boards):
            hue = (i * 0.27 + self.tick * 0.004) % 1.0
            d.rectangle([x, y, x + w - 1, y + h - 1], fill=_hsv_to_rgb(hue, 0.8, 0.5))
            band = (self.tick // 4 + i * 3) % (w + h)
            if band < w:
                d.line([(x + band, y), (x + band, y + h - 1)], fill=_hsv_to_rgb(hue, 0.3, 0.9))

    def _number(self, d):
        n = self.count()
        if n is None:
            return
        if n == 0:
            text, s = self.year, 2
            c = mix((255, 200, 60), (255, 255, 255), 0.5 + 0.5 * math.sin(self.tick * 0.3))
            _draw_text(d, "HAPPY", (WIDTH - _text_width("HAPPY")) // 2, 34, (255, 120, 200))
            y = 42
        else:
            text, s = str(n), 3
            pulse = 1 - ((self.phase - T_COUNT) % FPS) / FPS
            c = mix((255, 255, 255), (255, 60, 60), pulse)
            y = 34
        _draw_text(d, text, (WIDTH - _text_width(text, s)) // 2, y, c, scale=s)

    def _crowd(self, d):
        cheer = self.celebrating()
        for x, ph, col in self.crowd:
            bob = abs(math.sin(ph + self.tick * (0.35 if cheer else 0.05))) * (2 if cheer else 0.6)
            y = CROWD_Y - bob
            d.rectangle([x, y + 2, x + 1, HEIGHT], fill=scale(col, 0.5))
            d.point((x, y), fill=col)
            if cheer and int(ph * 10) % 3 == 0:
                d.point((x + 1, y - 2), fill=col)

    def render(self):
        self.glow = self.glow.point(self.fade)
        self.show.draw(ImageDraw.Draw(self.glow), self.tick)
        img = ImageChops.add(self.bg, self.glow)
        d = ImageDraw.Draw(img)
        self._boards(d)
        by = self.ball_y()
        d.ellipse([POLE_X - BALL_R - 2, by - BALL_R - 2, POLE_X + BALL_R + 2, by + BALL_R + 2],
                  fill=(40, 34, 70))
        self._ball(d, by)
        self._number(d)
        for x, y, _, _, ph, col in self.confetti:
            if math.sin(ph + self.tick * 0.5) > -0.3:
                d.point((x, y), fill=col)
        self._crowd(d)
        flash = self.phase - T_ZERO
        if 0 <= flash < FPS // 2:
            img = Image.blend(img, Image.new("RGB", img.size, (255, 255, 255)), 0.7 * (1 - flash / (FPS / 2)))
        return img


def run(matrix, duration=60):
    play(matrix, BallDrop(), duration, "ball drop")
