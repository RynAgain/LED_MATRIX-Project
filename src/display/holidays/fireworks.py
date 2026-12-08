#!/usr/bin/env python3
"""New Year's fireworks over a city skyline.

Rockets climb on sparking trails and burst as peonies, rings, gold willows,
crackling stars and palms. Light lingers on a decaying glow layer, so bursts
leave soft trails. Every so often a finale barrage fills the sky and
HAPPY NEW YEAR and the year shimmer in gold.
"""

import math
import random
from datetime import date

from PIL import Image, ImageChops, ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display._utils import _hsv_to_rgb
from src.display.holidays._scene import FPS, HEIGHT, WIDTH, mix, play, scale, sky, smoothstep

SKY_TOP, SKY_LOW = (0, 0, 10), (14, 10, 40)
SKYLINE = 50
GRAVITY = 0.018
FADE = 0.80
KINDS = ("peony", "ring", "willow", "crackle", "palm")
GOLD = (255, 190, 60)

CYCLE = FPS * 26
FINALE = FPS * 18               # barrage starts here
TEXT_IN = FPS * 21              # greeting fades in here and holds to the end


def new_year(today=None):
    """The year being welcomed: next year during December."""
    today = today or date.today()
    return today.year + 1 if today.month == 12 else today.year


class Particle:
    __slots__ = ("x", "y", "vx", "vy", "life", "span", "color", "drag", "kind")

    def __init__(self, x, y, vx, vy, life, color, drag=0.96, kind="star"):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.life = self.span = life
        self.color, self.drag, self.kind = color, drag, kind

    def step(self):
        self.vx *= self.drag
        self.vy = self.vy * self.drag + GRAVITY
        self.x += self.vx
        self.y += self.vy
        self.life -= 1


class Show:
    """Rockets and burst particles; draws onto a glow layer."""

    def __init__(self, rng, floor=SKYLINE):
        self.rng = rng
        self.floor = floor
        self.rockets = []
        self.sparks = []

    def launch(self, x=None, kind=None):
        r = self.rng
        x = r.uniform(8, WIDTH - 8) if x is None else x
        target = r.uniform(8, 26)
        vy = -math.sqrt(2 * GRAVITY * (self.floor - target))
        hue = r.random()
        self.rockets.append({"x": x, "y": float(self.floor), "vx": r.uniform(-0.12, 0.12), "vy": vy,
                             "kind": kind or r.choice(KINDS), "hue": hue})

    def burst(self, x, y, kind, hue):
        r = self.rng
        color = _hsv_to_rgb(hue, 0.85, 1.0)
        if kind == "ring":
            n, spread = 28, (0.75, 0.8)
        elif kind == "willow":
            n, spread, color = 46, (0.2, 0.7), GOLD
        elif kind == "palm":
            n, spread = 9, (0.7, 0.9)
        else:
            n, spread = 48, (0.15, 0.9)
        second = _hsv_to_rgb((hue + 0.5) % 1.0, 0.7, 1.0)
        for i in range(n):
            a = 2 * math.pi * i / n + r.uniform(-0.1, 0.1)
            sp = r.uniform(*spread)
            if kind not in ("ring", "palm"):
                sp = spread[1] * math.sqrt(r.random())
            drag = 0.975 if kind == "willow" else 0.955
            life = r.randint(70, 95) if kind == "willow" else r.randint(32, 48)
            c = second if kind == "peony" and i % 3 == 0 else color
            self.sparks.append(Particle(x, y, math.cos(a) * sp, math.sin(a) * sp - 0.1, life, c, drag,
                                        "palm" if kind == "palm" else ("crackle" if kind == "crackle" else "star")))
        for _ in range(6):
            self.sparks.append(Particle(x, y, r.uniform(-0.2, 0.2), r.uniform(-0.2, 0.2), 6, (255, 255, 255)))

    def update(self):
        r = self.rng
        for k in self.rockets:
            k["vy"] += GRAVITY
            k["x"] += k["vx"]
            k["y"] += k["vy"]
            if r.random() < 0.8:
                self.sparks.append(Particle(k["x"], k["y"] + 1, r.uniform(-0.1, 0.1), r.uniform(0, 0.2),
                                            r.randint(6, 12), (255, 170, 80), 0.9))
        for k in [k for k in self.rockets if k["vy"] >= -0.15]:
            self.burst(k["x"], k["y"], k["kind"], k["hue"])
        self.rockets = [k for k in self.rockets if k["vy"] < -0.15]
        trail = []
        for p in self.sparks:
            p.step()
            if p.kind == "palm" and p.life % 2 == 0:
                trail.append(Particle(p.x, p.y, 0, 0.05, 14, p.color, 0.9))
        self.sparks = [p for p in self.sparks if p.life > 0 and p.y < HEIGHT] + trail

    def draw(self, d, tick):
        for k in self.rockets:
            d.point((k["x"], k["y"]), fill=(255, 230, 180))
        for p in self.sparks:
            f = p.life / p.span
            if p.kind == "crackle" and f < 0.45:
                if (tick + id(p)) % 3:
                    continue
                c = (255, 255, 230)
            else:
                c = scale(p.color, 0.25 + 0.75 * smoothstep(f * 1.6))
            d.point((p.x, p.y), fill=c)


def _skyline(rng):
    """Silhouette and the list of window pixels for a city along the bottom."""
    sil = Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
    mask = Image.new("L", (WIDTH, HEIGHT), 0)
    d, m = ImageDraw.Draw(sil), ImageDraw.Draw(mask)
    windows = []
    x = 0
    while x < WIDTH:
        w = rng.randint(5, 10)
        top = rng.randint(SKYLINE - 4, HEIGHT - 6)
        if rng.random() < 0.15:
            top = SKYLINE - 9
        col = (8 + rng.randint(0, 6), 8 + rng.randint(0, 6), 18 + rng.randint(0, 10))
        d.rectangle([x, top, x + w - 1, HEIGHT], fill=col)
        m.rectangle([x, top, x + w - 1, HEIGHT], fill=255)
        if top == SKYLINE - 9:
            d.line([(x + w // 2, top - 4), (x + w // 2, top)], fill=col)
            m.line([(x + w // 2, top - 4), (x + w // 2, top)], fill=255)
        for wy in range(top + 2, HEIGHT - 1, 3):
            for wx in range(x + 1, x + w - 1, 2):
                if rng.random() < 0.35:
                    windows.append((wx, wy, rng.uniform(0, 6.28)))
        x += w + rng.randint(0, 1)
    return sil, mask, windows


def _greeting(year):
    img = Image.new("L", (WIDTH, HEIGHT), 0)
    d = ImageDraw.Draw(img)
    for text, y, s in (("HAPPY", 6, 1), ("NEW YEAR", 15, 1), (str(year), 25, 2)):
        _draw_text(d, text, (WIDTH - _text_width(text, s)) // 2, y, 255, scale=s)
    lit = {(x, y) for y in range(HEIGHT) for x in range(WIDTH) if img.getpixel((x, y))}
    shadow = {(x + dx, y + dy) for x, y in lit for dx, dy in ((1, 0), (0, 1), (1, 1), (-1, 0), (0, -1))}
    return sorted(lit), sorted(shadow - lit)


class Fireworks:
    def __init__(self, rng=None, year=None):
        self.rng = rng or random.Random()
        self.tick = 0
        self.show = Show(self.rng)
        self.glow = Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
        self.fade = [int(v * FADE) for v in range(256)] * 3
        self.bg = sky(SKY_TOP, SKY_LOW)
        self.city, self.city_mask, self.windows = _skyline(random.Random(2027))
        self.text, self.shadow = _greeting(year or new_year())

    @property
    def phase(self):
        return self.tick % CYCLE

    def update(self):
        self.tick += 1
        r = self.rng
        quiet = not self.show.rockets and len(self.show.sparks) < 20
        rate = 0.035 if self.phase < FINALE else (0.16 if self.phase < TEXT_IN else 0.025)
        if r.random() < (0.12 if quiet else rate):
            text_up = self.phase >= TEXT_IN
            self.show.launch(kind=r.choice(("peony", "ring", "palm")) if text_up else None)
        self.show.update()

    def text_alpha(self):
        t = self.phase - TEXT_IN
        if t < 0:
            return 0.0
        return smoothstep(t / FPS) * smoothstep((CYCLE - self.phase) / FPS)

    def render(self):
        self.glow = self.glow.point(self.fade)
        self.show.draw(ImageDraw.Draw(self.glow), self.tick)
        img = ImageChops.add(self.bg, self.glow)
        a = self.text_alpha()
        if a > 0:
            px = img.load()
            for x, y in self.shadow:
                if 0 <= x < WIDTH and 0 <= y < HEIGHT:
                    px[x, y] = mix(px[x, y], (0, 0, 0), a * 0.85)
            for i, (x, y) in enumerate(self.text):
                tw = 0.7 + 0.3 * math.sin(i * 1.7 + self.tick * 0.4)
                px[x, y] = mix(px[x, y], scale(GOLD, tw * 1.1), a)
        img.paste(self.city, (0, 0), self.city_mask)
        px = img.load()
        for x, y, ph in self.windows:
            px[x, y] = scale((255, 200, 110), 0.45 + 0.25 * math.sin(ph + self.tick * 0.02))
        return img


def run(matrix, duration=60):
    play(matrix, Fireworks(), duration, "fireworks")
