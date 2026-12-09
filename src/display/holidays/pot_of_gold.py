#!/usr/bin/env python3
"""A rainbow leads to a pot of gold for St. Patrick's Day.

Clouds drift over rolling green hills while shamrocks tumble on the breeze.
A rainbow paints itself across the sky from the far hill down into an
empty black pot. Gold coins spin along the arc and drop in one by one,
heaping up and glinting, until a leprechaun pops up behind the pot, tips
his hat twice and wishes you luck, then ducks away with the treasure.
"""

import math
import random

from PIL import ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display.holidays._scene import FPS, HEIGHT, WIDTH, mix, play, sky, smoothstep

SKY_TOP, SKY_LOW = (40, 110, 210), (170, 215, 250)
CLOUD, CLOUD_SHADE = (250, 252, 255), (200, 215, 235)
HILL_BACK, HILL_FRONT, GRASS = (70, 160, 70), (34, 128, 44), (22, 96, 30)
SHAMROCK, SHAMROCK_DARK = (60, 200, 80), (20, 120, 40)
GOLD, GOLD_DARK, GOLD_SHINE = (255, 196, 40), (190, 120, 10), (255, 250, 200)
POT, POT_RIM, POT_SHINE = (24, 24, 30), (60, 60, 72), (110, 110, 130)

RAINBOW = ((230, 40, 40), (250, 140, 30), (250, 220, 40), (60, 190, 60), (50, 110, 230), (140, 60, 200))
BAND = 2
ARC_CX, ARC_BASE = 25, 50
ARC_OUT = 19
ARC_MID = ARC_OUT - BAND * len(RAINBOW) / 2.0
POT_X, POT_Y = ARC_CX + int(ARC_MID) + 1, 50     # pot rim centre sits under the far foot
TEXT_Y = 4

MESSAGES = ("LUCKY", "SLAINTE", "GO GREEN", "TOP LUCK")

T_ARC = FPS * 5 // 2
COINS = 9
COIN_EVERY = FPS * 3 // 5
COIN_TRIP = FPS * 6 // 5
T_POP = T_ARC + COINS * COIN_EVERY + COIN_TRIP + FPS // 2
POP_TIME = FPS * 2 // 5
TIPS = (T_POP + FPS, T_POP + FPS * 2)
TIP_TIME = FPS * 2 // 3
CYCLE = FPS * 18
T_DUCK = CYCLE - FPS * 2
FADE_TIME = FPS

PALETTE = {
    "h": (20, 140, 50), "H": (10, 90, 30), "k": (20, 20, 20), "y": (255, 210, 60),
    "F": (255, 200, 160), "e": (30, 30, 50), "o": (230, 110, 30), "O": (190, 80, 20),
    "g": (30, 160, 60), "c": (250, 240, 220), "r": (240, 120, 120),
}
HAT = [
    "...HhhhH...",
    "...HhhhH...",
    "...HhhhH...",
    "...kkykk...",
    ".HhhhhhhhH.",
]
FACE = [
    "...FFFFF...",
    "..FFeFeFF..",
    "..oFrFrFo..",
    "..ooFFFoo..",
    "...ooooo...",
    "..gooOoog..",
    ".ggggcgggg.",
    ".gggkykggg.",
]
WINK = "..FFeFkFF.."

SHAMROCK_SHAPE = ((1, 0), (0, 1), (1, 1), (2, 1), (1, 2), (3, 1), (2, 2))
CLOVER = ((1, 0), (2, 0), (0, 1), (1, 1), (2, 1), (3, 1), (1, 2), (2, 2), (4, 0), (4, 1),
          (0, 3), (1, 3), (3, 3), (4, 3), (2, 4), (2, 5))


def arc_point(p, radius=ARC_MID):
    """Point on the rainbow, p = 0 at the left foot and 1 at the pot."""
    a = math.pi * (1.0 - p)
    return ARC_CX + radius * math.cos(a), ARC_BASE - radius * math.sin(a)


def _rainbow_pixels():
    out = []
    for y in range(ARC_BASE - ARC_OUT - 1, ARC_BASE + 1):
        for x in range(ARC_CX - ARC_OUT - 1, ARC_CX + ARC_OUT + 2):
            dist = math.hypot(x - ARC_CX, ARC_BASE - y)
            band = int((ARC_OUT - dist) // BAND)
            if 0 <= band < len(RAINBOW) and 0 <= x < WIDTH:
                p = 1.0 - math.atan2(ARC_BASE - y, x - ARC_CX) / math.pi
                out.append((x, y, p, RAINBOW[band]))
    return out


class PotOfGold:
    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.tick = 0
        self.message = self.rng.randrange(len(MESSAGES))
        self.arc = _rainbow_pixels()
        self.clouds = [[self.rng.uniform(-10, WIDTH), self.rng.uniform(4, 20), self.rng.uniform(0.02, 0.06),
                        self.rng.randint(4, 7)] for _ in range(3)]
        self.leaves = [self._leaf(anywhere=True) for _ in range(7)]
        self.bg = self._background()

    def _leaf(self, anywhere=False):
        r = self.rng
        return [r.uniform(-10, WIDTH) if anywhere else -6, r.uniform(0, HEIGHT - 10),
                r.uniform(0.25, 0.5), r.uniform(0.03, 0.1), r.uniform(0, 6.28)]

    def _background(self):
        img = sky(SKY_TOP, SKY_LOW)
        d = ImageDraw.Draw(img)
        for x in range(WIDTH):
            back = int(42 + 3 * math.sin(x * 0.11 + 1.0) + 2 * math.sin(x * 0.27))
            front = int(52 + 2.5 * math.sin(x * 0.09 + 3.5) + math.sin(x * 0.31))
            d.line([(x, back), (x, HEIGHT)], fill=HILL_BACK)
            d.line([(x, front), (x, HEIGHT)], fill=mix(HILL_FRONT, GRASS, (x % 7) / 14.0))
        r = random.Random(17)
        for _ in range(40):
            x, y = r.randrange(WIDTH), r.randrange(54, HEIGHT)
            d.point((x, y), fill=GRASS)
            d.point((x, y - 1), fill=mix(GRASS, HILL_FRONT, 0.5))
        for x, y in ((6, 56), (17, 59), (56, 58)):
            for dx, dy in CLOVER:
                d.point((x + dx, y + dy), fill=SHAMROCK if dy < 3 or dx == 2 else SHAMROCK_DARK)
        return img

    # --- timeline ---------------------------------------------------------

    def arc_progress(self):
        return smoothstep(self.tick / T_ARC)

    def arc_alpha(self):
        return 1.0 - smoothstep((self.tick - (CYCLE - FADE_TIME)) / FADE_TIME)

    def coins(self):
        """(x, y, spin) of every coin still on the rainbow."""
        out = []
        for i in range(COINS):
            t = (self.tick - T_ARC - i * COIN_EVERY) / COIN_TRIP
            if 0.0 <= t < 1.0:
                x, y = arc_point(t * t * (3 - 2 * t) * 0.6 + t * 0.4)
                out.append((x, y, self.tick * 0.5 + i))
        return out

    def landed(self):
        n = (self.tick - T_ARC - COIN_TRIP) // COIN_EVERY + 1
        heap = max(0, min(COINS, n))
        if self.tick >= T_DUCK:
            heap = int(heap * (1.0 - smoothstep((self.tick - T_DUCK) / POP_TIME)))
        return heap

    def leprechaun_rise(self):
        """0 hidden behind the pot .. 1 fully up."""
        up = smoothstep((self.tick - T_POP) / POP_TIME)
        down = smoothstep((self.tick - T_DUCK) / POP_TIME)
        return up * (1.0 - down)

    def hat_lift(self):
        lift = 0.0
        for t in TIPS:
            u = (self.tick - t) / TIP_TIME
            if 0.0 <= u <= 1.0:
                lift = max(lift, math.sin(u * math.pi))
        return lift

    def text_alpha(self):
        rise = smoothstep((self.tick - TIPS[0]) / (FPS * 0.5))
        fall = 1.0 - smoothstep((self.tick - (CYCLE - FADE_TIME)) / (FPS * 0.6))
        return rise * fall

    def update(self):
        self.tick += 1
        if self.tick >= CYCLE:
            self.tick = 0
            self.message = (self.message + 1) % len(MESSAGES)
        for c in self.clouds:
            c[0] += c[2]
            if c[0] > WIDTH + 12:
                c[0] = -14
        for leaf in self.leaves:
            leaf[0] += leaf[2]
            leaf[1] += leaf[3] + 0.15 * math.sin(leaf[4] + self.tick * 0.07)
            if leaf[0] > WIDTH + 4 or leaf[1] > HEIGHT:
                leaf[:] = self._leaf()

    # --- drawing ----------------------------------------------------------

    def _clouds(self, d):
        for x, y, _v, r in self.clouds:
            for dx, dy, k in ((0, 0, 1.0), (r * 0.9, 1, 0.8), (-r * 0.9, 1.5, 0.7)):
                rr = r * k
                d.ellipse([x + dx - rr, y + dy - rr * 0.6 + 1, x + dx + rr, y + dy + rr * 0.6 + 1], fill=CLOUD_SHADE)
                d.ellipse([x + dx - rr, y + dy - rr * 0.6, x + dx + rr, y + dy + rr * 0.6], fill=CLOUD)

    def _rainbow(self, px):
        prog, alpha = self.arc_progress(), self.arc_alpha()
        if prog <= 0.0 or alpha <= 0.0:
            return
        for x, y, p, color in self.arc:
            if p <= prog:
                head = max(0.0, 1.0 - (prog - p) * 12.0) if prog < 1.0 else 0.0
                px[x, y] = mix(px[x, y], mix(color, (255, 255, 255), head * 0.6), 0.8 * alpha)

    @staticmethod
    def _coin(d, x, y, spin):
        half = 2.0 * abs(math.cos(spin))
        x, y = int(round(x)), int(round(y))
        if half >= 1.0:
            d.ellipse([x - half, y - 2, x + half, y + 2], fill=GOLD, outline=GOLD_DARK)
            d.point((x, y - 1), fill=GOLD_SHINE)
        else:
            d.line([(x, y - 2), (x, y + 2)], fill=GOLD_DARK)
            d.point((x, y - 1), fill=GOLD)

    def _leprechaun(self, px):
        rise = self.leprechaun_rise()
        if rise <= 0.0:
            return
        top = int(round(POT_Y + 2 - rise * 17))
        lift = int(round(self.hat_lift() * 3))
        face = list(FACE)
        if lift:
            face[1] = WINK
        rows = [(top - lift + i, line) for i, line in enumerate(HAT)]
        rows += [(top + len(HAT) + i, line) for i, line in enumerate(face)]
        ox = POT_X - 5
        for y, line in rows:
            if not 0 <= y < POT_Y:
                continue
            for col, ch in enumerate(line):
                if ch != ".":
                    px[ox + col, y] = PALETTE[ch]

    def _pot(self, d, px):
        heap = self.landed()
        if heap:
            h = 1 + heap * 3 // COINS
            for i in range(h + 1):
                half = 5 - i
                d.line([(POT_X - half, POT_Y - i), (POT_X + half, POT_Y - i)], fill=mix(GOLD_DARK, GOLD, i / 3))
            for k in range(3):
                ph = self.tick * 0.15 + k * 2.1
                if math.sin(ph) > 0.85:
                    sx, sy = POT_X - 3 + k * 3, POT_Y - 1 - (k % 2) * min(h, 2)
                    px[sx, sy] = GOLD_SHINE
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        px[sx + dx, sy + dy] = mix(px[sx + dx, sy + dy], GOLD_SHINE, 0.6)
        d.ellipse([POT_X - 7, POT_Y, POT_X + 7, POT_Y + 10], fill=POT)
        d.rectangle([POT_X - 6, POT_Y, POT_X + 6, POT_Y + 1], fill=POT_RIM)
        d.line([(POT_X - 4, POT_Y + 4), (POT_X - 4, POT_Y + 6)], fill=POT_SHINE)
        d.line([(POT_X - 6, POT_Y + 11), (POT_X - 5, POT_Y + 10)], fill=POT)
        d.line([(POT_X + 6, POT_Y + 11), (POT_X + 5, POT_Y + 10)], fill=POT)

    def render(self):
        img = self.bg.copy()
        d = ImageDraw.Draw(img)
        px = img.load()
        self._clouds(d)
        self._rainbow(px)
        for x, y, spin in self.coins():
            self._coin(d, x, y, spin)
        self._leprechaun(px)
        self._pot(d, px)
        for x, y, _vx, _vy, ph in self.leaves:
            flip = math.sin(ph + self.tick * 0.12) > 0
            for dx, dy in SHAMROCK_SHAPE:
                X, Y = int(x) + (2 - dx if flip else dx), int(y) + dy
                if 0 <= X < WIDTH and 0 <= Y < HEIGHT:
                    px[X, Y] = SHAMROCK_DARK if (dx, dy) == (2, 2) else SHAMROCK

        alpha = self.text_alpha()
        if alpha > 0.0:
            text = MESSAGES[self.message]
            tx = (WIDTH - _text_width(text)) // 2
            _draw_text(d, text, tx + 1, TEXT_Y + 1, mix(SKY_TOP, (10, 60, 20), alpha))
            _draw_text(d, text, tx, TEXT_Y, mix(SKY_TOP, (120, 255, 120), alpha))
        return img


def run(matrix, duration=60):
    play(matrix, PotOfGold(), duration, "pot of gold")
