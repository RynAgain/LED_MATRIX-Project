#!/usr/bin/env python3
"""Santa's sleigh over a snowy town on Christmas Eve.

Santa and his reindeer, Rudolph's nose blinking at the front, fly across the
night sky on a gentle wave, trailing sparkles. Passes alternate direction and
altitude, sometimes crossing the moon. Over a chimney Santa may drop a
present; it falls down the chimney with a puff and that house's windows
glow brighter. Chimneys smoke, windows flicker and light snow falls.
"""

import math
import random

from PIL import ImageDraw

from src.display.holidays._scene import FPS, HEIGHT, WIDTH, mix, play, scale, sky

SKY_TOP, SKY_LOW = (2, 4, 22), (24, 32, 80)
MOON = (46, 13, 7)
GROUND = 60
SPEED = 0.75
DEER_GAP = 10
DEER_COUNT = 4
GRAVITY = 0.06

PALETTE = {
    "a": (200, 160, 110), "b": (180, 112, 58), "d": (125, 76, 38), "n": (30, 20, 15),
    "N": (255, 30, 30), "R": (220, 20, 30), "r": (150, 10, 20), "W": (255, 255, 255),
    "w": (225, 230, 240), "F": (255, 190, 150), "G": (60, 120, 50), "y": (255, 200, 40),
    "k": (30, 20, 20),
}

DEER = [
    ["......a.a", ".......a.", "......bbn", "bbbbbbbb.", ".bbbbbb..", ".d.d.d.d."],
    ["......a.a", ".......a.", "......bbn", "bbbbbbbb.", ".bbbbbb..", "d...dd..d"],
]
SLEIGH = [
    "..WRR.......",
    "...RRR......",
    "...wFF......",
    ".GGwwwRk....",
    "GGGRRRRR..y.",
    "rRRRRRRRRRy.",
    ".rRRRRRRRR..",
    "..y....y....",
    "yyyyyyyyyyy.",
]

# (left x, width, wall height, chimney offset from left)
HOUSES = [(0, 12, 9, 8), (13, 10, 13, 2), (25, 14, 8, 10), (41, 9, 11, 6), (51, 13, 9, 3)]
WALLS = [(90, 40, 45), (60, 55, 85), (100, 70, 40), (55, 75, 60), (95, 50, 70)]


def _sprite(rows, flip, nose="n"):
    out = []
    for y, row in enumerate(rows):
        if flip:
            row = row[::-1]
        for x, ch in enumerate(row):
            if ch != ".":
                out.append((x, y, PALETTE[nose if ch == "n" else ch]))
    return out


class House:
    def __init__(self, x, w, h, chim, wall):
        self.x, self.w, self.h = x, w, h
        self.top = GROUND - h
        self.peak = self.top - max(3, w // 3)
        self.chimney_x = x + chim
        frac = (self.chimney_x - x) / w
        roof_at = self.top - (self.top - self.peak) * (1 - abs(frac - 0.5) * 2)
        self.chimney_top = int(roof_at) - 3
        self.wall = wall
        self.windows = [(x + i, GROUND - h + 3) for i in range(2, w - 2, 4)]
        self.glow = 0.0


class SantaSleigh:
    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.tick = 0
        self.houses = [House(*h, WALLS[i]) for i, h in enumerate(HOUSES)]
        r = random.Random(2412)
        self.stars = [(r.randint(0, WIDTH - 1), r.randint(0, 34), r.uniform(0, 6.28)) for _ in range(30)]
        self.flicker = [r.uniform(0, 6.28) for _ in range(40)]
        self.flakes = [[self.rng.uniform(0, WIDTH), self.rng.uniform(0, HEIGHT), self.rng.uniform(0.12, 0.3)]
                       for _ in range(24)]
        self.sparkles = []
        self.presents = []
        self.smoke = []
        self.passes = 0
        self.bg = self._background()
        self._new_pass(first=True)

    def _background(self):
        img = sky(SKY_TOP, SKY_LOW)
        d = ImageDraw.Draw(img)
        mx, my, mr = MOON
        d.ellipse([mx - mr - 2, my - mr - 2, mx + mr + 2, my + mr + 2], fill=(40, 46, 90))
        d.ellipse([mx - mr, my - mr, mx + mr, my + mr], fill=(240, 238, 205))
        for cx, cy, cr in ((-3, -2, 1.5), (2, 2, 2), (3, -3, 1)):
            d.ellipse([mx + cx - cr, my + cy - cr, mx + cx + cr, my + cy + cr], fill=(215, 212, 180))
        d.polygon([(0, 50), (18, 42), (34, 48), (52, 41), (64, 46), (64, 60), (0, 60)], fill=(18, 24, 58))
        d.rectangle([0, GROUND, WIDTH, HEIGHT], fill=(220, 228, 250))
        d.line([(0, GROUND + 1), (WIDTH, GROUND + 1)], fill=(170, 184, 225))
        for h in self.houses:
            d.rectangle([h.chimney_x - 1, h.chimney_top, h.chimney_x + 1, h.top], fill=(120, 50, 40))
            d.line([(h.chimney_x - 1, h.chimney_top), (h.chimney_x + 1, h.chimney_top)], fill=(235, 240, 255))
            d.rectangle([h.x, h.top, h.x + h.w - 1, GROUND - 1], fill=h.wall)
            roof = [(h.x - 1, h.top), (h.x + (h.w - 1) / 2, h.peak), (h.x + h.w, h.top)]
            d.polygon(roof, fill=(235, 240, 255))
            d.line([roof[0], roof[1], roof[2]], fill=(255, 255, 255))
            d.rectangle([h.x + h.w // 2 - 1, GROUND - 4, h.x + h.w // 2, GROUND - 1], fill=(60, 30, 20))
        return img

    def _new_pass(self, first=False):
        r = self.rng
        self.dir = 1 if first else -self.dir
        self.alt = r.choice([9, 12, 15, 18, 21, 24])
        self.wave = r.uniform(1.5, 3.5)
        span = 12 + DEER_GAP * DEER_COUNT
        self.x = -span - 4 if self.dir > 0 else WIDTH + span + 4
        self.wait = 0 if first else r.randint(FPS * 2, FPS * 4)
        self.dropped = set()
        self.passes += 1

    def path_y(self, x):
        return self.alt + self.wave * math.sin(x * 0.11 + self.passes)

    def sleigh_pos(self):
        """Top-left of the sleigh sprite; deer follow ahead along the path."""
        return self.x, self.path_y(self.x)

    def deer_pos(self, i):
        x = self.x + self.dir * (14 + i * DEER_GAP) + (2 if self.dir < 0 else 0)
        return x, self.path_y(x) + 1

    # -- state ---------------------------------------------------------------
    def update(self):
        self.tick += 1
        r = self.rng
        if self.wait > 0:
            self.wait -= 1
        else:
            self.x += SPEED * self.dir
            sx, sy = self.sleigh_pos()
            tail = sx + (0 if self.dir > 0 else 11)
            if r.random() < 0.7:
                self.sparkles.append([tail + r.uniform(-1, 1), sy + r.uniform(2, 8), r.uniform(-0.1, 0.1),
                                      r.uniform(0.02, 0.12), r.randint(14, 26)])
            for i, h in enumerate(self.houses):
                bag_x = sx + 5
                if i not in self.dropped and abs(bag_x - h.chimney_x) < 1.0 and sy < h.chimney_top - 8:
                    self.dropped.add(i)
                    if r.random() < 0.8:
                        self.presents.append([bag_x, sy + 6, self.dir * SPEED * 0.3, 0.0, h,
                                              r.choice([(255, 60, 60), (60, 200, 90), (80, 140, 255)])])
            lead = self.deer_pos(DEER_COUNT - 1)[0]
            gone = (self.dir > 0 and sx > WIDTH + 2) or (self.dir < 0 and sx < -14)
            if gone and (lead > WIDTH + 2 or lead < -12):
                self._new_pass()
        for s in self.sparkles:
            s[0] += s[2]
            s[1] += s[3]
            s[4] -= 1
        self.sparkles = [s for s in self.sparkles if s[4] > 0]
        for p in self.presents:
            h = p[4]
            p[3] += GRAVITY
            p[0] += (h.chimney_x - p[0]) * 0.08 + p[2]
            p[1] += p[3]
        landed = [p for p in self.presents if p[1] >= p[4].chimney_top]
        for p in landed:
            p[4].glow = 1.0
            for _ in range(8):
                self.sparkles.append([p[4].chimney_x, p[4].chimney_top, r.uniform(-0.4, 0.4),
                                      r.uniform(-0.5, -0.1), r.randint(10, 18)])
        self.presents = [p for p in self.presents if p not in landed]
        for h in self.houses:
            h.glow *= 0.985
            if r.random() < 0.06:
                self.smoke.append([h.chimney_x + 0.0, h.chimney_top - 1.0, r.uniform(0.05, 0.15), 60])
        for s in self.smoke:
            s[0] += s[2] + 0.05 * math.sin(s[3] * 0.2)
            s[1] -= 0.12
            s[3] -= 1
        self.smoke = [s for s in self.smoke if s[3] > 0]
        for f in self.flakes:
            f[1] += f[2]
            f[0] += 0.08 * math.sin(self.tick * 0.03 + f[2] * 40)
            if f[1] >= GROUND:
                f[0], f[1] = r.uniform(0, WIDTH), -1.0

    # -- drawing -------------------------------------------------------------
    @staticmethod
    def _blit(d, sprite, x, y):
        for dx, dy, c in sprite:
            d.point((int(x) + dx, int(round(y)) + dy), fill=c)

    def render(self):
        img = self.bg.copy()
        d = ImageDraw.Draw(img)
        for x, y, ph in self.stars:
            mx, my, mr = MOON
            if (x - mx) ** 2 + (y - my) ** 2 > (mr + 2) ** 2:
                tw = 0.5 + 0.5 * math.sin(ph + self.tick * 0.07)
                d.point((x, y), fill=scale((210, 215, 255), 0.25 + 0.75 * tw))
        for x, y, _, life in self.smoke:
            d.point((x, y), fill=mix(SKY_LOW, (150, 150, 170), life / 60 * 0.8))
        if self.wait == 0:
            self._draw_team(d)
        for p in self.presents:
            d.rectangle([p[0] - 1, p[1] - 1, p[0] + 1, p[1] + 1], fill=p[5])
            d.point((p[0], p[1] - 1), fill=(255, 230, 90))
        self._draw_houses(d)
        for x, y, _, _, life in self.sparkles:
            c = (255, 240, 150) if life % 4 < 2 else (255, 255, 255)
            d.point((x, y), fill=scale(c, min(1.0, life / 12)))
        for x, y, sp in self.flakes:
            d.point((x, y), fill=(235, 240, 255) if sp > 0.2 else (120, 130, 170))
        return img

    def _draw_houses(self, d):
        k = 0
        for h in self.houses:
            d.rectangle([h.chimney_x - 1, h.chimney_top, h.chimney_x + 1, h.chimney_top + 2], fill=(120, 50, 40))
            d.line([(h.chimney_x - 1, h.chimney_top), (h.chimney_x + 1, h.chimney_top)], fill=(235, 240, 255))
            for wx, wy in h.windows:
                f = 0.65 + 0.2 * math.sin(self.flicker[k % len(self.flicker)] + self.tick * 0.09) + 0.35 * h.glow
                c = scale((255, 190, 80), f)
                d.rectangle([wx, wy, wx + 1, wy + 1], fill=c)
                k += 1

    def _draw_team(self, d):
        flip = self.dir < 0
        sx, sy = self.sleigh_pos()
        legs = (self.tick // 6) % 2
        deer = [self.deer_pos(i) for i in range(DEER_COUNT)]
        hand = (sx + (3 if flip else 8), round(sy) + 4)
        d.line([hand] + [(x + (1 if flip else 7), round(y) + 2) for x, y in deer], fill=(150, 115, 50))
        for i, (x, y) in enumerate(deer):
            nose = "N" if i == DEER_COUNT - 1 and (self.tick // 8) % 3 else "n"
            self._blit(d, _sprite(DEER[(legs + i) % 2], flip, nose), x, y)
        self._blit(d, _sprite(SLEIGH, flip), sx, sy)


def run(matrix, duration=60):
    play(matrix, SantaSleigh(), duration, "santa sleigh")
