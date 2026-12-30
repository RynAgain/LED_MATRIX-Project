"""Everything in the tank that is not an animal: water, light, rocks, coral and plants."""

import math

import numpy as np
from PIL import Image, ImageDraw

WIDTH = HEIGHT = 64
SAND_Y = 55

# hour, water at the top, water at the bottom, light-ray strength, tint on everything in the water
SKY = (
    (0.0, (4, 14, 50), (1, 5, 24), 0.10, (0.42, 0.52, 0.80)),
    (5.5, (4, 14, 50), (1, 5, 24), 0.10, (0.42, 0.52, 0.80)),
    (7.5, (58, 84, 120), (4, 24, 58), 0.55, (1.00, 0.88, 0.82)),
    (9.5, (14, 92, 150), (1, 24, 66), 1.00, (1.00, 1.00, 1.00)),
    (16.5, (14, 92, 150), (1, 24, 66), 1.00, (1.00, 1.00, 1.00)),
    (18.5, (124, 70, 104), (8, 20, 72), 0.60, (1.00, 0.86, 0.82)),
    (20.5, (4, 14, 50), (1, 5, 24), 0.10, (0.42, 0.52, 0.80)),
    (24.0, (4, 14, 50), (1, 5, 24), 0.10, (0.42, 0.52, 0.80)),
)
RAY = np.array((120, 150, 130), dtype=np.float32)
SAND = np.array((186, 156, 98), dtype=np.float32)
CAUSTIC = np.array((70, 66, 44), dtype=np.float32)

KELP = ((34, 128, 48), (22, 96, 44), (70, 150, 44))
CORALS = ((255, 84, 110), (255, 140, 40), (214, 80, 230), (90, 220, 190))
ROCK = ((70, 66, 88), (92, 86, 108), (50, 48, 70))


def _mix(a, b, k):
    return tuple(x + (y - x) * k for x, y in zip(a, b))


class Light:
    """Water colour, ray strength and tint for an hour of the day."""

    def __init__(self, hour):
        hour %= 24
        for a, b in zip(SKY, SKY[1:]):
            if a[0] <= hour <= b[0]:
                break
        k = (hour - a[0]) / (b[0] - a[0])
        self.top, self.bottom = _mix(a[1], b[1], k), _mix(a[2], b[2], k)
        self.rays = a[3] + (b[3] - a[3]) * k
        self.tint = _mix(a[4], b[4], k)
        self.night = max(0.0, min(1.0, (0.55 - self.rays) / 0.45))
        self.haze = tuple(int(v) for v in _mix(self.top, self.bottom, 0.45))
        self.lut = [min(255, int(v * t)) for t in self.tint for v in range(256)]


class Water:
    """Animated water: depth gradient, sun shafts, caustics on the sand, a rippling surface."""

    def __init__(self, rng):
        self.phase = [rng.uniform(0, math.tau) for _ in range(6)]
        x = np.arange(WIDTH, dtype=np.float32)
        y = np.arange(HEIGHT, dtype=np.float32)[:, None]
        self.x, self.depth = x, y / (HEIGHT - 1)
        self.fan = (x - 14) / (y + 46) * 46
        self.shaft_fade = np.clip(1.05 - y / 58, 0, 1) ** 1.3
        dune = SAND_Y + 1.2 * np.sin(x * 0.11 + self.phase[0]) + 0.8 * np.sin(x * 0.27 + self.phase[1])
        self.dune = np.round(dune)
        self.is_sand = y >= self.dune
        grain = np.random.default_rng(rng.randrange(1 << 30)).uniform(0.86, 1.08, (HEIGHT, WIDTH))
        shade = np.clip(0.62 + (y - self.dune) * 0.05, 0.62, 1.0) * grain
        shade = np.where(y == self.dune, 0.98, shade)
        self.sand = (SAND * shade[..., None]).astype(np.float32)
        self.near = np.clip((y - self.dune) / 8, 0.0, 1.0)
        self.sand_mask = Image.fromarray((self.is_sand * 255).astype(np.uint8))

    def floor_y(self, x):
        return int(self.dune[max(0, min(WIDTH - 1, int(x)))])

    def draw(self, t, light):
        p = self.phase
        top = np.array(light.top, dtype=np.float32)
        bottom = np.array(light.bottom, dtype=np.float32)
        out = top + (bottom - top) * (self.depth ** 0.8)[..., None]
        out = np.repeat(out, WIDTH, axis=1)

        shafts = (np.sin(self.fan * 0.33 + t * 0.21 + p[2]) + np.sin(self.fan * 0.61 - t * 0.17 + p[3])
                  + 0.6 * np.sin(self.fan * 1.13 + t * 0.31 + p[4]))
        shafts = np.clip(shafts - 0.55, 0, 1.6) * self.shaft_fade * (0.42 * light.rays)
        out += shafts[..., None] * RAY

        y = self.depth * (HEIGHT - 1)
        web = (np.sin(self.x * 0.42 + 0.9 * np.sin(y * 0.8 + t * 0.7) + t * 0.6)
               + np.sin(self.x * 0.27 - 1.1 * np.sin(y * 0.6 - t * 0.5) - t * 0.45 + p[5]))
        web = np.clip(1.0 - np.abs(web) * 1.8, 0, 1) * light.rays
        tint = np.array(light.tint, dtype=np.float32)
        sand = self.sand * tint * (0.55 + 0.45 * self.near[..., None]) + web[..., None] * CAUSTIC
        out = np.where(self.is_sand[..., None], sand, out)

        ripple = np.sin(self.x * 0.36 + t * 1.5) + np.sin(self.x * 0.17 - t * 1.1 + p[0])
        glint = np.array(light.top) * 0.6 + 70 * (0.25 + 0.75 * light.rays)
        out[0] += np.clip(ripple * 0.45 + 0.55, 0, 1)[:, None] * glint
        out[1] += np.clip(ripple * 0.5 - 0.1, 0, 1)[:, None] * glint * 0.6
        return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def far_ridge(rng, light):
    """Hazy rocks in the distance."""
    image = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for level, (height, lift) in enumerate(((17, 1.45), (10, 1.0))):
        phase = [rng.uniform(0, math.tau) for _ in range(3)]
        color = tuple(min(255, int(v * lift * 0.72 + 4)) for v in light.haze) + (255,)
        for x in range(WIDTH):
            h = (math.sin(x * 0.09 + phase[0]) + 0.6 * math.sin(x * 0.21 + phase[1])
                 + 0.3 * math.sin(x * 0.55 + phase[2]))
            top = SAND_Y + 2 - max(0, height * (0.45 + 0.38 * h))
            draw.line([(x, int(top)), (x, HEIGHT)], fill=color)
    return image


class Reef:
    """The rock pile with coral growing on it. `side` is -1 for left, 1 for right."""

    def __init__(self, rng, side):
        self.side = side
        self.center = 13 if side < 0 else WIDTH - 14
        self.image = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        self.tops = {}
        draw = ImageDraw.Draw(self.image)
        for dx, half, height in ((-8, 6, 7), (1, 8, 12), (9, 5, 6)):
            self._boulder(draw, rng, self.center + dx, half, height)
        colors = list(CORALS)
        rng.shuffle(colors)
        self._branches(draw, rng, self.center - 6, colors[0])
        self._tubes(draw, rng, self.center + 6, colors[1])
        self._brain(draw, self.center + 12 * -side, colors[2])
        self._starfish(draw, self.center + 1)
        self.fan_x, self.fan_color = self.center + 1, colors[3]

    def _boulder(self, draw, rng, cx, half, height):
        for x in range(cx - half, cx + half + 1):
            k = (x - cx) / (half + 0.5)
            top = int(SAND_Y + 2 - height * math.sqrt(max(0, 1 - k * k)) + rng.choice((0, 0, 1)))
            for y in range(top, SAND_Y + 4):
                shade = ROCK[1] if y <= top + 1 else ROCK[2] if rng.random() < 0.22 or y > SAND_Y else ROCK[0]
                if 0 <= x < WIDTH:
                    draw.point((x, y), fill=shade + (255,))
            self.tops[x] = min(top, self.tops.get(x, HEIGHT))

    def top(self, x):
        return self.tops.get(int(x), SAND_Y)

    def _branches(self, draw, rng, x, color):
        dark = tuple(int(v * 0.65) for v in color)
        y = self.top(x) + 1
        draw.line([(x, y), (x, y - 6)], fill=color + (255,))
        for dy, dx, up in ((2, -3, 4), (3, 3, 3), (5, -1, 3), (4, 2, 4)):
            draw.line([(x, y - dy), (x + dx, y - dy)], fill=dark + (255,))
            draw.line([(x + dx, y - dy), (x + dx, y - dy - up + rng.choice((0, 1)))], fill=color + (255,))

    def _tubes(self, draw, rng, x, color):
        dark = tuple(int(v * 0.6) for v in color)
        for dx, height in ((-2, 5), (1, 8), (4, 4)):
            y = self.top(x + dx) + 1
            draw.line([(x + dx, y), (x + dx, y - height)], fill=color + (255,))
            draw.line([(x + dx + 1, y), (x + dx + 1, y - height)], fill=dark + (255,))
            draw.point((x + dx, y - height), fill=(60, 24, 40, 255))

    def _brain(self, draw, x, color):
        dark = tuple(int(v * 0.6) for v in color)
        draw.pieslice([(x - 4, SAND_Y - 3), (x + 4, SAND_Y + 5)], 180, 360, fill=color + (255,))
        for dx, dy in ((-3, 0), (-2, -1), (-1, 0), (0, -2), (1, -1), (2, 0), (3, 0), (1, 1), (-1, 1)):
            draw.point((x + dx, SAND_Y + dy), fill=dark + (255,))

    def _starfish(self, draw, x):
        y = self.top(x) + 5
        for dx, dy in ((0, 0), (0, -1), (-1, 0), (1, 0), (-1, 1), (1, 1)):
            draw.point((x + dx, y + dy), fill=(255, 110, 60, 255))

    def draw_fan(self, draw, t):
        """A sea fan that leans with the current."""
        x, y = self.fan_x, self.top(self.fan_x)
        lean = math.sin(t * 0.9)
        dark = tuple(int(v * 0.55) for v in self.fan_color)
        for i, angle in enumerate((-64, -40, -18, 4, 26, 48, 70)):
            a = math.radians(angle + lean * 5)
            length = 8 if i % 2 else 9
            for r in range(1, length + 1):
                bend = lean * 0.012 * r * r
                point = (round(x + math.sin(a) * r + bend), round(y - math.cos(a) * r))
                draw.point(point, fill=self.fan_color if (r + i) % 3 else dark)


class Kelp:
    """A ribbon plant: a wavy stem with leaves on alternating sides."""

    def __init__(self, rng, x, height, floor):
        self.x, self.height, self.floor = x, height, floor
        self.color = rng.choice(KELP)
        self.phase = rng.uniform(0, math.tau)

    def draw(self, draw, t, dim=1.0):
        stem = tuple(int(v * dim * 0.75) for v in self.color)
        leaf = tuple(int(v * dim) for v in self.color)
        tip = tuple(min(255, int(v * dim * 1.35)) for v in self.color)
        for i in range(self.height):
            reach = (i / 9) ** 1.4
            x = round(self.x + math.sin(t * 0.8 + self.phase - i * 0.16) * reach
                      + math.sin(t * 0.33 + self.phase) * reach * 0.9)
            y = self.floor + 1 - i
            draw.point((x, y), fill=stem)
            if i > 1 and i % 3 != 2:
                side = 1 if (i // 3) % 2 else -1
                draw.point((x + side, y), fill=leaf)
                if i % 3 == 1 and i < self.height - 2:
                    draw.point((x + 2 * side, y - 1), fill=tip)


class Grass:
    """A low tuft in front of everything."""

    def __init__(self, rng, x):
        self.blades = [(x + dx, rng.randint(3, 7), rng.uniform(0, 1)) for dx in range(-3, 4)]
        self.color = rng.choice(((40, 150, 60), (120, 160, 40), (150, 50, 80)))

    def draw(self, draw, t):
        for x, height, k in self.blades:
            color = tuple(int(v * (0.6 + 0.4 * k)) for v in self.color)
            for i in range(height):
                sway = math.sin(t * 1.1 + x * 0.35) * (i / 5) ** 1.5 * 1.3
                draw.point((round(x + sway), HEIGHT - 1 - i), fill=color)


class Anemone:
    """Home of the clownfish."""

    def __init__(self, x, floor):
        self.x, self.floor = x, floor

    def draw(self, draw, t):
        x, y = self.x, self.floor
        draw.rectangle([(x - 2, y - 1), (x + 2, y + 1)], fill=(150, 60, 110))
        for i in range(-4, 5):
            bend = math.sin(t * 1.3 + i * 0.7) * 1.3
            length = 8 - abs(i) // 2 - (i % 2)
            for r in range(length):
                k = r / 7
                color = (255, 215, 240) if r == length - 1 else (226, 112, 180) if i % 2 else (176, 74, 142)
                draw.point((round(x + i * (0.5 + 0.95 * k) + bend * k * k), y - 1 - r), fill=color)
