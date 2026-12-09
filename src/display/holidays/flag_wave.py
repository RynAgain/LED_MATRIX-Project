#!/usr/bin/env python3
"""The Stars and Stripes wave over Fourth of July fireworks.

A flag ripples on its pole at dusk beside a hillside crowd waving sparklers.
Red, white and blue rockets burst behind it, building to a finale, after
which HAPPY 4TH glows across the sky.
"""

import math
import random

from PIL import Image, ImageChops, ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display.holidays._scene import FPS, HEIGHT, WIDTH, mix, play, scale, sky, smoothstep
from src.display.holidays.fireworks import FADE, Show

SKY_TOP, SKY_LOW = (6, 8, 34), (60, 30, 80)
HILL = 54
RED, WHITE, BLUE = (220, 30, 50), (245, 245, 245), (30, 50, 150)
STAR = (255, 255, 255)
POLE, FINIAL = (190, 190, 200), (255, 210, 80)
SHOW_COLORS = ((235, 40, 60), (245, 245, 255), (60, 110, 255))

POLE_X, POLE_TOP = 5, 19
FLAG_X, FLAG_Y = POLE_X + 1, 21
FLAG_W, STRIPE = 40, 2
FLAG_H = 13 * STRIPE
CANTON_W, CANTON_H = 17, 7 * STRIPE
WAVE_K, WAVE_W, WAVE_AMP = 0.32, 0.16, 2.6
TEXT = "HAPPY 4TH"
TEXT_Y = 3

CYCLE = FPS * 22
FINALE = FPS * 13
TEXT_IN = FPS * 16


def flag_color(u, v):
    """Flag cloth colour at column u, row v."""
    if u < CANTON_W and v < CANTON_H:
        if v % 2 == 1 and u % 2 == (v // 2) % 2 and 0 < u < CANTON_W - 1 and v < CANTON_H - 1:
            return STAR
        return BLUE
    return RED if (v // STRIPE) % 2 == 0 else WHITE


class _RedWhiteBlue(Show):
    def burst(self, x, y, kind, hue):
        start = len(self.sparks)
        super().burst(x, y, kind, hue)
        main = SHOW_COLORS[int(hue * 3) % 3]
        other = SHOW_COLORS[(int(hue * 3) + 1) % 3]
        for i, p in enumerate(self.sparks[start:]):
            if p.color != (255, 255, 255):
                p.color = other if kind == "peony" and i % 3 == 0 else main


class FlagWave:
    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.tick = 0
        self.show = _RedWhiteBlue(self.rng, floor=HILL)
        self.glow = Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
        self.fade = [int(v * FADE) for v in range(256)] * 3
        self.cloth = [[flag_color(u, v) for v in range(FLAG_H)] for u in range(FLAG_W)]
        self.bg = sky(SKY_TOP, SKY_LOW)
        self.hill, self.hill_mask, self.sparklers = self._hillside()

    def _hillside(self):
        r = random.Random(1776)
        hill = Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
        mask = Image.new("L", (WIDTH, HEIGHT), 0)
        d, m = ImageDraw.Draw(hill), ImageDraw.Draw(mask)
        for x in range(WIDTH):
            top = int(HILL + 1.5 * math.sin(x * 0.1 + 0.5))
            d.line([(x, top), (x, HEIGHT)], fill=(10, 18, 16))
            m.line([(x, top), (x, HEIGHT)], fill=255)
        hands = []
        x = 1
        while x < WIDTH - 2:
            top = int(HILL + 1.5 * math.sin(x * 0.1 + 0.5)) - r.randint(3, 5)
            col = (14 + r.randint(0, 6), 14 + r.randint(0, 6), 26 + r.randint(0, 8))
            d.ellipse([x, top, x + 2, top + 2], fill=col)
            d.rectangle([x - 1, top + 3, x + 3, HEIGHT], fill=col)
            m.ellipse([x, top, x + 2, top + 2], fill=255)
            m.rectangle([x - 1, top + 3, x + 3, HEIGHT], fill=255)
            if r.random() < 0.45:
                hands.append((x + (4 if r.random() < 0.5 else -2), top - 1, r.uniform(0, 6.28)))
            x += r.randint(5, 8)
        return hill, mask, hands

    @property
    def phase(self):
        return self.tick % CYCLE

    def update(self):
        self.tick += 1
        r = self.rng
        quiet = not self.show.rockets and len(self.show.sparks) < 20
        rate = 0.03 if self.phase < FINALE else (0.15 if self.phase < TEXT_IN else 0.02)
        if r.random() < (0.1 if quiet else rate):
            self.show.launch(x=r.uniform(8, WIDTH - 8))
        self.show.update()

    def text_alpha(self):
        t = self.phase - TEXT_IN
        if t < 0:
            return 0.0
        return smoothstep(t / FPS) * smoothstep((CYCLE - self.phase) / FPS)

    def wave(self, u):
        """(vertical offset, light factor) of flag column u."""
        a = WAVE_K * u - WAVE_W * self.tick
        reach = (u + 2) / FLAG_W
        return WAVE_AMP * reach * math.sin(a), 1.0 + 0.32 * reach * math.cos(a)

    def _flag(self, px):
        for u in range(FLAG_W):
            dy, light = self.wave(u)
            x = FLAG_X + u
            top = FLAG_Y + dy
            base = int(math.floor(top))
            frac = top - base
            col = self.cloth[u]
            for v in range(FLAG_H):
                y = base + v
                c = col[v]
                if frac > 0.5 and v > 0:
                    c = mix(col[v - 1], c, 0.5 + (1.0 - frac))
                if 0 <= y < HEIGHT:
                    px[x, y] = scale(c, light)
            if frac > 0.25 and 0 <= base + FLAG_H < HEIGHT:
                px[x, base + FLAG_H] = mix(px[x, base + FLAG_H], scale(col[-1], light), frac)

    def _pole(self, d):
        d.line([(POLE_X, POLE_TOP), (POLE_X, HILL + 2)], fill=POLE)
        d.point((POLE_X - 1, HILL + 2), fill=POLE)
        d.point((POLE_X, POLE_TOP - 1), fill=FINIAL)
        d.point((POLE_X - 1, POLE_TOP), fill=FINIAL)
        d.point((POLE_X + 1, POLE_TOP), fill=FINIAL)

    def render(self):
        self.glow = self.glow.point(self.fade)
        self.show.draw(ImageDraw.Draw(self.glow), self.tick)
        img = ImageChops.add(self.bg, self.glow)
        d = ImageDraw.Draw(img)
        px = img.load()
        self._pole(d)
        self._flag(px)

        a = self.text_alpha()
        if a > 0.0:
            tx = (WIDTH - _text_width(TEXT)) // 2
            _draw_text(d, TEXT, tx + 1, TEXT_Y + 1, mix(px[tx, TEXT_Y], (0, 0, 0), a))
            for i, ch in enumerate(TEXT):
                cx = tx + _text_width(TEXT[:i]) if i else tx
                _draw_text(d, ch, cx, TEXT_Y, mix(SKY_TOP, SHOW_COLORS[i % 3], a))

        img.paste(self.hill, (0, 0), self.hill_mask)
        px = img.load()
        for x, y, ph in self.sparklers:
            for k in range(3):
                ang = ph + self.tick * 0.9 + k * 2.1
                sx = x + int(round(math.cos(ang) * 1.5))
                sy = y - 1 + int(round(math.sin(ang) * 1.5))
                if 0 <= sx < WIDTH and 0 <= sy < HEIGHT:
                    px[sx, sy] = (255, 230, 150) if (self.tick + k) % 3 else (255, 255, 255)
            if 0 <= x < WIDTH:
                px[x, y] = (255, 200, 90)
        return img


def run(matrix, duration=60):
    play(matrix, FlagWave(), duration, "flag wave")
