#!/usr/bin/env python3
"""A turkey struts through an autumn field for Thanksgiving.

Leaves drift down over a harvest field with a hay bale, a split-rail fence
and a patch of pumpkins. A turkey walks in bobbing its head, stops in the
middle and throws open its tail fan, gobbles with a wobbling wattle, then
folds its feathers and struts off while a thankful message hangs overhead.
"""

import math
import random

from PIL import ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display.holidays._scene import FPS, HEIGHT, WIDTH, lerp, mix, play, scale, sky, smoothstep

SKY_TOP, SKY_LOW = (90, 140, 210), (255, 186, 120)
TREES = ((210, 90, 30), (230, 150, 40), (180, 50, 30), (200, 170, 60))
FIELD, FIELD_DARK, STUBBLE = (190, 140, 60), (150, 100, 40), (220, 180, 90)
RAIL, RAIL_DARK = (140, 90, 50), (90, 55, 30)
HAY, HAY_DARK = (230, 190, 90), (180, 140, 50)
PUMPKIN, PUMPKIN_DARK, STEM = (240, 120, 20), (190, 80, 10), (90, 110, 30)
LEAF_COLORS = ((220, 60, 30), (240, 140, 30), (250, 200, 60), (160, 80, 30))

BODY, BODY_DARK, BODY_LIGHT = (110, 62, 30), (70, 38, 20), (150, 92, 48)
HEAD, SNOOD, BEAK, LEG, EYE = (170, 190, 215), (220, 30, 40), (250, 200, 60), (230, 140, 40), (20, 20, 20)
FEATHER_BANDS = ((0.0, (245, 225, 175)), (0.12, (60, 34, 18)), (0.22, (200, 110, 40)),
                 (0.45, (130, 70, 30)), (0.75, (90, 48, 22)))
FEATHERS = 9
FAN_R = 17
FEET_Y = 59
SPOT_X = 32
TEXT_Y = 3

MESSAGES = (("GIVE", "THANKS"), ("BE", "GRATEFUL"), ("GOBBLE", "GOBBLE"), ("HAPPY", "HARVEST"))

T_ARRIVE = FPS * 7 // 2
FAN_TIME = FPS * 2 // 3
T_FAN = T_ARRIVE + FPS // 3
GOBBLES = (T_FAN + FPS * 3 // 2, T_FAN + FPS * 5)
GOBBLE_TIME = FPS
T_FOLD = FPS * 12
T_LEAVE = T_FOLD + FAN_TIME + FPS // 3
CYCLE = FPS * 16
WALK_START, WALK_END = -12, WIDTH + 14


def _put(px, x, y, c):
    if 0 <= x < WIDTH and 0 <= y < HEIGHT:
        px[x, y] = c


class Turkey:
    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.tick = 0
        self.message = self.rng.randrange(len(MESSAGES))
        self.leaves = [self._leaf(anywhere=True) for _ in range(12)]
        self.bg = self._background()

    def _leaf(self, anywhere=False):
        r = self.rng
        return [r.uniform(0, WIDTH), r.uniform(-4, HEIGHT) if anywhere else -3, r.uniform(-0.15, 0.25),
                r.uniform(0.15, 0.35), r.uniform(0, 6.28), r.choice(LEAF_COLORS)]

    def _background(self):
        img = sky(SKY_TOP, SKY_LOW)
        d = ImageDraw.Draw(img)
        r = random.Random(11)
        for x in range(WIDTH):
            d.line([(x, int(40 + 2 * math.sin(x * 0.09 + 1))), (x, HEIGHT)], fill=(120, 110, 70))
        x = -3
        while x < WIDTH + 3:
            rad = r.randint(3, 5)
            cy = 39 - r.randint(0, 3)
            c = r.choice(TREES)
            d.line([(x, cy), (x, 44)], fill=(70, 45, 25))
            d.ellipse([x - rad, cy - rad, x + rad, cy + rad], fill=scale(c, 0.8))
            d.ellipse([x - rad + 1, cy - rad, x + rad - 1, cy + rad - 2], fill=c)
            x += r.randint(5, 8)
        d.rectangle([0, 45, WIDTH, HEIGHT], fill=FIELD)
        for y in range(46, HEIGHT, 3):
            for xx in range((y * 3) % 5, WIDTH, 5):
                d.point((xx, y), fill=STUBBLE if r.random() < 0.6 else FIELD_DARK)
        for post in range(1, WIDTH, 12):
            d.rectangle([post, 41, post + 1, 49], fill=RAIL_DARK)
        for y in (43, 46):
            d.line([(0, y), (WIDTH, y)], fill=RAIL)
            d.line([(0, y + 1), (WIDTH, y + 1)], fill=RAIL_DARK)
        d.rounded_rectangle([1, 49, 13, 59], radius=2, fill=HAY)
        for y in range(51, 59, 2):
            d.line([(2, y), (12, y)], fill=HAY_DARK)
        d.line([(4, 49), (4, 59)], fill=HAY_DARK)
        d.line([(10, 49), (10, 59)], fill=HAY_DARK)
        for cx, cy, rad in ((53, 58, 4), (60, 59, 3), (57, 61, 3)):
            d.ellipse([cx - rad - 1, cy - rad, cx + rad + 1, cy + rad], fill=PUMPKIN)
            d.line([(cx, cy - rad + 1), (cx, cy + rad - 1)], fill=PUMPKIN_DARK)
            d.line([(cx - rad + 1, cy - rad + 2), (cx - rad + 1, cy + rad - 2)], fill=PUMPKIN_DARK)
            d.line([(cx, cy - rad - 1), (cx + 1, cy - rad - 2)], fill=STEM)
        return img

    # --- timeline ---------------------------------------------------------

    def turkey_x(self):
        t = self.tick
        if t < T_ARRIVE:
            return lerp(WALK_START, SPOT_X, t / T_ARRIVE)
        if t < T_LEAVE:
            return float(SPOT_X)
        return lerp(SPOT_X, WALK_END, (t - T_LEAVE) / (CYCLE - T_LEAVE))

    def walking(self):
        return self.tick < T_ARRIVE or self.tick >= T_LEAVE

    def fan(self):
        """Tail spread, 0 folded .. 1 fully open."""
        return smoothstep((self.tick - T_FAN) / FAN_TIME) * (1.0 - smoothstep((self.tick - T_FOLD) / FAN_TIME))

    def gobbling(self):
        return any(0 <= self.tick - g < GOBBLE_TIME for g in GOBBLES)

    def text_alpha(self):
        rise = smoothstep((self.tick - GOBBLES[0]) / (FPS * 0.6))
        fall = 1.0 - smoothstep((self.tick - (CYCLE - FPS)) / (FPS * 0.6))
        return rise * fall

    def update(self):
        self.tick += 1
        if self.tick >= CYCLE:
            self.tick = 0
            self.message = (self.message + 1) % len(MESSAGES)
        for leaf in self.leaves:
            leaf[0] += leaf[2] + 0.35 * math.sin(leaf[4] + self.tick * 0.06)
            leaf[1] += leaf[3]
            if leaf[1] > HEIGHT + 2:
                leaf[:] = self._leaf()

    # --- drawing ----------------------------------------------------------

    def _tail(self, d, cx, cy):
        s = self.fan()
        shimmy = 2.5 * math.sin(self.tick * 1.3) if self.gobbling() else 0.0
        radius = lerp(8, FAN_R, s)
        for i in range(FEATHERS):
            full = 200 + 140 * i / (FEATHERS - 1)
            angle = lerp(200 + 12 * i / (FEATHERS - 1), full, s) + shimmy * (i % 2 * 2 - 1)
            half = lerp(5, 7.5, s)
            tone = 1.0 if i % 2 else 0.82
            for inset, color in FEATHER_BANDS:
                rr = radius * (1.0 - inset)
                d.pieslice([cx - rr, cy - rr, cx + rr, cy + rr], angle - half, angle + half, fill=scale(color, tone))
        if s > 0.2:
            for i in range(FEATHERS):
                a = math.radians(200 + 140 * i / (FEATHERS - 1))
                rr = radius * 0.94
                d.point((cx + rr * math.cos(a), cy + rr * math.sin(a)), fill=(255, 245, 210))

    def _turkey(self, d, px):
        x = int(round(self.turkey_x()))
        walk = self.walking()
        step = (self.tick // 6) % 2 if walk else 0
        bob = step if walk else 0
        by = FEET_Y - 8
        self._tail(d, x - 2, by - 1)

        for k, lx in enumerate((x - 2, x + 1)):
            lift = 1 if walk and k == step else 0
            d.line([(lx, by + 3), (lx, FEET_Y - 1 - lift)], fill=LEG)
            d.line([(lx, FEET_Y - 1 - lift), (lx + 2, FEET_Y - 1 - lift)], fill=LEG)

        d.ellipse([x - 6, by - 5 + bob, x + 5, by + 5 + bob], fill=BODY)
        d.chord([x - 6, by - 2 + bob, x + 3, by + 5 + bob], 0, 180, fill=BODY_DARK)
        for yy in range(by - 3, by + 4, 2):
            for xx in range(x - 4 + (yy % 2), x + 4, 2):
                if 0 <= xx < WIDTH and px[xx, yy + bob] == BODY:
                    px[xx, yy + bob] = BODY_LIGHT

        shake = int(round(math.sin(self.tick * 1.6))) if self.gobbling() else 0
        nod = (self.tick // 6) % 2 if walk else 0
        hx, hy = x + 5 + shake, by - 9 + bob + nod
        d.line([(x + 3, by - 2 + bob), (hx, hy + 2)], fill=HEAD)
        d.line([(x + 4, by - 2 + bob), (hx + 1, hy + 2)], fill=HEAD)
        d.rectangle([hx - 1, hy - 1, hx + 1, hy + 1], fill=HEAD)
        _put(px, hx, hy - 1, EYE)
        _put(px, hx + 2, hy, BEAK)
        _put(px, hx + 3, hy, BEAK)
        drop = 1 + (self.tick // 3) % 2 if self.gobbling() else 1
        _put(px, hx + 2, hy - 1, SNOOD)
        for k in range(drop + 1):
            _put(px, hx + 2 + (k > 0), hy + 1 + k, SNOOD)
        _put(px, hx + 1, hy + 2, SNOOD)
        _put(px, hx + 1, hy + 3, SNOOD)

        if self.gobbling():
            g = next(g for g in GOBBLES if 0 <= self.tick - g < GOBBLE_TIME)
            if (self.tick - g) < GOBBLE_TIME * 3 // 4:
                self._bubble(d, hx, hy - 14)

    @staticmethod
    def _bubble(d, x, y):
        text = "GOBBLE"
        w = _text_width(text) + 3
        x = max(0, min(x - w // 2, WIDTH - w - 1))
        d.rounded_rectangle([x, y, x + w, y + 8], radius=2, fill=(255, 250, 235), outline=(120, 80, 40))
        _draw_text(d, text, x + 2, y + 2, (150, 60, 20))

    def render(self):
        img = self.bg.copy()
        d = ImageDraw.Draw(img)
        px = img.load()
        self._turkey(d, px)

        for x, y, _vx, _vy, ph, color in self.leaves:
            X, Y = int(x), int(y)
            spin = math.sin(ph + self.tick * 0.15)
            cells = ((0, 0), (1, 0), (0, 1), (1, 1), (2, 1), (1, 2)) if spin > -0.3 else ((0, 1), (1, 1), (2, 1))
            for dx, dy in cells:
                if 0 <= X + dx < WIDTH and 0 <= Y + dy < HEIGHT:
                    px[X + dx, Y + dy] = color if (dx + dy) % 2 == 0 else scale(color, 0.8)

        a = self.text_alpha()
        if a > 0.0:
            for k, (text, color) in enumerate(zip(MESSAGES[self.message], ((255, 240, 200), (255, 170, 60)))):
                y = TEXT_Y + k * 9
                tx = (WIDTH - _text_width(text)) // 2
                _draw_text(d, text, tx + 1, y + 1, mix(SKY_TOP, (60, 30, 20), a))
                _draw_text(d, text, tx, y, mix(SKY_TOP, color, a))
        return img


def run(matrix, duration=60):
    play(matrix, Turkey(), duration, "turkey")
