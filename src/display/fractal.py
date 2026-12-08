#!/usr/bin/env python3
"""Fractal scenes for the 64x64 LED matrix, joined by crossfades.

Scenes, in carousel order (each slot picks up where the last one stopped):

* Mandelbrot dive: a continuous zoom into a boundary point. Each keyframe is
  rendered at 1.5x the panel size and covers 1.5x the next one, so a frame is
  just a crop of the current keyframe scaled to 64x64; the next keyframe is
  computed a few rows per frame while the current one plays. That keeps the
  zoom at full frame rate in pure Python on a Pi.
* Swaying tree: a recursive tree that grows in, then bends in gusting wind.
* Morphing Julia: c travels round the circle |c| = 0.7885 while the plane
  turns slowly. Julia sets are symmetric through the origin, so only half the
  pixels are iterated.
* Barnsley fern: the four-map chaos game, drawn by density, swaying as a shear.
* Dragon curve, Sierpinski triangle and Sierpinski carpet, drawn as they unfold.

Animation is counted in frames, so a slow panel plays scenes more slowly
rather than skipping work; slot length and pacing use the wall clock.
"""

import logging
import math
import random
import time

from PIL import Image, ImageDraw

from src.display._shared import interruptible_sleep, should_stop
from src.display._utils import _hsv_to_rgb

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 64, 64
FPS = 30
FRAME_INTERVAL = 1.0 / FPS
FADE_FRAMES = FPS               # crossfade length
PREP_FRAMES = FPS               # the next scene warms up during the last second
PREP_STEPS = 4                  # prepare() steps run per frame while warming

BLACK = (0, 0, 0)


def _smoothstep(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def _gradient(stops, n=256):
    """Cyclic palette of n colours through the given (r, g, b) stops."""
    out = []
    k = len(stops)
    for i in range(n):
        f = i * k / n
        a, b = stops[int(f) % k], stops[(int(f) + 1) % k]
        t = _smoothstep(f - int(f))
        out.append(tuple(int(a[j] + (b[j] - a[j]) * t) for j in range(3)))
    return out


def _depth_color(depth, max_depth, hue_offset=0.0):
    """Map a recursion/iteration depth to a vibrant colour."""
    t = depth / max_depth if max_depth else 0.0
    return _hsv_to_rgb((t * 0.7 + hue_offset) % 1.0, 1.0, 1.0)


class Scene:
    frames = FPS * 15

    def prepare(self):
        """Work to do before frame 0, run a few steps per frame while warming."""
        return iter(())

    def frame(self, n):
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Mandelbrot dive
# ---------------------------------------------------------------------------

def _mandelbrot_iter(cx, cy, max_iter):
    """Escape iteration count for c = cx + i*cy (max_iter if it never escapes)."""
    zx = zy = 0.0
    for i in range(max_iter):
        if zx * zx + zy * zy > 4.0:
            return i
        zx, zy = zx * zx - zy * zy + cx, 2 * zx * zy + cy
    return max_iter


_LOG2 = math.log(2.0)

# Boundary points that stay detailed all the way down to DIVE_END_WIDTH.
DIVES = [
    (-0.743643887037151, 0.131825904205330),    # seahorse valley spiral
    (-0.761574, -0.0847596),                     # double spiral
    (-1.7687788, -0.0017389),                    # mini-brot on the antenna
    (-0.16070135, 1.0375665),                    # spiral arms off the top bulb
    (-0.10109636, 0.95628651),                   # tendrils off the top bulb
]
KEY = 96                        # keyframe size in px
STEP = KEY / WIDTH              # zoom per keyframe
DIVE_START_WIDTH = 3.2
DIVE_END_WIDTH = 2e-5
SEG_FRAMES = 22                 # frames per keyframe
DIVE_PALETTE = _gradient([(0, 7, 100), (32, 107, 203), (237, 255, 255),
                          (255, 170, 0), (120, 20, 40), (0, 2, 30)], 255)


def _dive_iters(width):
    return int(min(420, 56 + 26 * math.log2(DIVE_START_WIDTH / width)))


def _mandel_rows(cx, cy, width, out, rows):
    """Fill rows of a KEY x KEY palette-index keyframe centred on (cx, cy)."""
    max_iter = _dive_iters(width)
    px = width / KEY
    x0 = cx - (KEY / 2 - 0.5) * px
    log_bail = math.log(4.0)
    for row in rows:
        ci = cy - (KEY / 2 - 0.5 - row) * px
        base = row * KEY
        for col in range(KEY):
            cr = x0 + col * px
            # Skip the main cardioid and the period-2 bulb outright.
            q = (cr - 0.25) ** 2 + ci * ci
            if q * (q + cr - 0.25) <= 0.25 * ci * ci or (cr + 1) ** 2 + ci * ci <= 0.0625:
                out[base + col] = 0
                continue
            zr = zi = 0.0
            zr2 = zi2 = 0.0
            n = 0
            while n < max_iter and zr2 + zi2 <= 4.0:
                zi = 2 * zr * zi + ci
                zr = zr2 - zi2 + cr
                zr2, zi2 = zr * zr, zi * zi
                n += 1
            if n >= max_iter:
                out[base + col] = 0
            else:
                mu = n + 1 - math.log(math.log(zr2 + zi2) / log_bail) / _LOG2
                out[base + col] = 1 + int(math.sqrt(max(mu, 0.0)) * 22) % 255
        yield row


class MandelbrotDive(Scene):
    def __init__(self, target, start_width=DIVE_START_WIDTH, end_width=DIVE_END_WIDTH):
        self.cx, self.cy = target
        self.widths = []
        w = start_width
        while w > end_width:
            self.widths.append(w)
            w /= STEP
        self.frames = (len(self.widths) - 1) * SEG_FRAMES
        self.keys = {}
        self._building = None
        self._hue = 0

    def _build(self, k):
        buf = bytearray(KEY * KEY)
        for _ in _mandel_rows(self.cx, self.cy, self.widths[k], buf, range(KEY)):
            yield
        self.keys[k] = buf

    def prepare(self):
        yield from self._build(0)

    def _image(self, k, shift):
        img = Image.frombytes("P", (KEY, KEY), bytes(self.keys[k]))
        pal = [BLACK] + DIVE_PALETTE[shift:] + DIVE_PALETTE[:shift]
        img.putpalette([c for rgb in pal for c in rgb])
        return img.convert("RGB")

    def frame(self, n):
        k, f = divmod(n, SEG_FRAMES)
        k = min(k, len(self.widths) - 2)
        if k not in self.keys:                  # only if prepare() or a frame was skipped
            for _ in self._build(k):
                pass
        if k + 1 not in self.keys and self._building is None:
            self._building = (k + 1, self._build(k + 1))
        if self._building is not None:
            per = -(-KEY // (SEG_FRAMES - 2))
            for _ in range(per):
                if next(self._building[1], "done") == "done":
                    self._building = None
                    break
        self.keys.pop(k - 1, None)
        u = min(1.0, (n - k * SEG_FRAMES) / SEG_FRAMES)
        size = KEY * STEP ** -u
        lo = (KEY - size) / 2
        img = self._image(k, (n // 2) % 255)
        return img.resize((WIDTH, HEIGHT), Image.BICUBIC, box=(lo, lo, lo + size, lo + size))


# ---------------------------------------------------------------------------
# Morphing Julia
# ---------------------------------------------------------------------------

JULIA_R = 0.7885
JULIA_ITERS = 40
JULIA_RAMP = 32                 # fixed dark indices for slowly escaping points
JULIA_PALETTE = _gradient([(120, 0, 160), (255, 60, 120), (255, 200, 80),
                           (255, 255, 230), (40, 160, 255)], 255 - JULIA_RAMP)
JULIA_BG = [(int(4 + 26 * t), int(2 * t), int(14 + 60 * t))
            for t in (i / (JULIA_RAMP - 1) for i in range(JULIA_RAMP))]


class JuliaMorph(Scene):
    frames = FPS * 18

    def __init__(self, phase=0.0):
        self.phase = phase
        self.buf = bytearray(WIDTH * HEIGHT)

    def c(self, n):
        a = self.phase + math.pi * n / self.frames
        return complex(JULIA_R * math.cos(a), JULIA_R * math.sin(a))

    def frame(self, n):
        c = self.c(n)
        rot = n * 0.004
        span = 3.0 - 0.6 * math.sin(math.pi * n / self.frames)
        step = span / WIDTH
        du, dv = complex(math.cos(rot), math.sin(rot)) * step, complex(-math.sin(rot), math.cos(rot)) * step
        buf = self.buf
        log_bail = math.log(4.0)
        last = WIDTH * HEIGHT - 1
        for y in range(HEIGHT // 2):
            row = (y - 31.5) * dv
            for x in range(WIDTH):
                z = (x - 31.5) * du + row
                n_it = 0
                while n_it < JULIA_ITERS:
                    zr, zi = z.real, z.imag
                    m = zr * zr + zi * zi
                    if m > 4.0:
                        break
                    z = z * z + c
                    n_it += 1
                if n_it >= JULIA_ITERS:
                    v = 0
                else:
                    mu = max(0.0, n_it + 1 - math.log(math.log(m) / log_bail) / _LOG2)
                    v = 1 + int(mu * 4) if mu < 7.75 else (
                        1 + JULIA_RAMP + int(mu * 9) % (255 - JULIA_RAMP))
                i = y * WIDTH + x
                buf[i] = v
                buf[last - i] = v
        img = Image.frombytes("P", (WIDTH, HEIGHT), bytes(buf))
        shift = n % len(JULIA_PALETTE)
        pal = [BLACK] + JULIA_BG + JULIA_PALETTE[shift:] + JULIA_PALETTE[:shift]
        img.putpalette([ch for rgb in pal for ch in rgb])
        return img.convert("RGB")


# ---------------------------------------------------------------------------
# Swaying tree
# ---------------------------------------------------------------------------

TREE_DEPTH = 9
SS = 2                          # supersampling for the line scenes


class SwayingTree(Scene):
    frames = FPS * 16
    GROW = FPS * 4

    def __init__(self, rng=None):
        rng = rng or random.Random()
        self.spread = rng.uniform(0.3, 0.42)
        self.shrink = rng.uniform(0.68, 0.74)
        self.hue = rng.random()
        self.jitter = [rng.uniform(-0.18, 0.18) for _ in range(2 ** (TREE_DEPTH + 1))]
        self.stretch = [rng.uniform(0.8, 1.15) for _ in range(2 ** (TREE_DEPTH + 1))]

    def wind(self, n):
        t = n / FPS
        gust = 0.5 + 0.5 * math.sin(t * 0.7) * math.sin(t * 0.23 + 1.0)
        return 0.06 + 0.14 * gust, t

    def frame(self, n):
        s = WIDTH * SS
        img = Image.new("RGB", (s, s), BLACK)
        d = ImageDraw.Draw(img)
        grow = 0.4 + _smoothstep(n / self.GROW) * (TREE_DEPTH - 0.4)
        amp, t = self.wind(n)
        leaf = _hsv_to_rgb((self.hue + n / (self.frames * 4)) % 1.0, 0.65, 1.0)
        stack = [(s / 2, s - 2, -math.pi / 2, s * 0.25, 0, 1)]
        while stack:
            x, y, a, length, depth, idx = stack.pop()
            reach = min(1.0, grow - depth)
            if reach <= 0:
                continue
            bend = amp * math.sin(t * 1.6 - depth * 0.45) * (depth + 1) / TREE_DEPTH
            a2 = a + bend + self.jitter[idx % len(self.jitter)]
            x2 = x + math.cos(a2) * length * reach
            y2 = y + math.sin(a2) * length * reach
            f = depth / TREE_DEPTH
            wood = (int(110 - 40 * f), int(70 + 60 * f), int(40 + 20 * f))
            col = tuple(int(wood[j] + (leaf[j] - wood[j]) * f ** 2) for j in range(3))
            d.line([(x, y), (x2, y2)], fill=col, width=max(1, int((TREE_DEPTH - depth) * SS * 0.45)))
            if depth == TREE_DEPTH - 1 and reach >= 1:
                d.ellipse([x2 - 1.5, y2 - 1.5, x2 + 1.5, y2 + 1.5], fill=leaf)
            if reach >= 1 and depth + 1 < TREE_DEPTH:
                for side in (-1, 1):
                    child = idx * 2 + (side > 0)
                    stack.append((x2, y2, a2 + side * self.spread,
                                  length * self.shrink * self.stretch[child % len(self.stretch)],
                                  depth + 1, child))
        return img.resize((WIDTH, HEIGHT), Image.LANCZOS)


# ---------------------------------------------------------------------------
# Barnsley fern
# ---------------------------------------------------------------------------

FERN_MAPS = [                   # (a, b, c, d, e, f, cumulative probability)
    (0.0, 0.0, 0.0, 0.16, 0.0, 0.0, 0.01),
    (0.85, 0.04, -0.04, 0.85, 0.0, 1.6, 0.86),
    (0.2, -0.26, 0.23, 0.22, 0.0, 1.6, 0.93),
    (-0.15, 0.28, 0.26, 0.24, 0.0, 0.44, 1.0),
]
FERN_POINTS_PER_FRAME = 900
FERN_GROW = FPS * 7


class BarnsleyFern(Scene):
    frames = FPS * 16

    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        s = WIDTH * SS
        self.size = s
        self.counts = bytearray(s * s)
        self.x = self.y = 0.0
        self.hue = self.rng.uniform(0.25, 0.42)

    def _plot(self, k):
        s, counts, rng = self.size, self.counts, self.rng
        x, y = self.x, self.y
        scale = s / 10.6
        for _ in range(k):
            r = rng.random()
            for a, b, c, d, e, f, p in FERN_MAPS:
                if r <= p:
                    break
            x, y = a * x + b * y + e, c * x + d * y + f
            px = int(s / 2 + x * scale)
            py = int(s - 2 - y * scale)
            if 0 <= px < s and 0 <= py < s:
                i = py * s + px
                if counts[i] < 255:
                    counts[i] += 1
        self.x, self.y = x, y

    def frame(self, n):
        if n < FERN_GROW:
            self._plot(FERN_POINTS_PER_FRAME)
        s = self.size
        lum = Image.frombytes("L", (s, s), bytes(self.counts))
        lum = lum.point([min(255, int(255 * math.log1p(v) / math.log1p(24))) for v in range(256)])
        tip = _hsv_to_rgb((self.hue + 0.12) % 1.0, 0.7, 1.0)
        base = _hsv_to_rgb(self.hue, 0.95, 0.55)
        img = Image.merge("RGB", [lum.point(lambda v, j=j: int(v / 255 * (base[j] + (tip[j] - base[j]) * v / 255)))
                                  for j in range(3)])
        t = n / FPS
        shear = 0.06 * math.sin(t * 1.3) + 0.03 * math.sin(t * 0.47)
        img = img.transform((s, s), Image.AFFINE, (1, shear, -shear * s, 0, 1, 0), Image.BICUBIC)
        return img.resize((WIDTH, HEIGHT), Image.LANCZOS)


# ---------------------------------------------------------------------------
# Dragon curve, Sierpinski triangle, Sierpinski carpet
# ---------------------------------------------------------------------------

def _dragon_curve_points(iterations):
    """Lattice walk of the dragon curve after the given number of folds."""
    turns = [1]
    for _ in range(iterations - 1):
        turns = turns + [1] + [1 - t for t in reversed(turns)]
    dx, dy = [1, 0, -1, 0], [0, 1, 0, -1]
    direction, x, y = 0, 0, 0
    points = [(x, y)]
    for turn in turns:
        direction = (direction + (1 if turn else -1)) % 4
        x += dx[direction]
        y += dy[direction]
        points.append((x, y))
    return points


# 11 folds (2048 points) span 63x52, so the curve sits on the panel at scale 1.
DRAGON_ITERATIONS = 11


class DragonCurve(Scene):
    frames = FPS * 12
    DRAW = FPS * 9

    def __init__(self):
        pts = _dragon_curve_points(DRAGON_ITERATIONS)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        ox = (WIDTH - 1 - (max(xs) - min(xs))) // 2 - min(xs)
        oy = (HEIGHT - 1 - (max(ys) - min(ys))) // 2 - min(ys)
        self.points = [(x + ox, y + oy) for x, y in pts]
        self.image = Image.new("RGB", (WIDTH, HEIGHT), BLACK)
        self.drawn = 0

    def frame(self, n):
        total = len(self.points)
        upto = min(total, int(total * _smoothstep(n / self.DRAW) + 1))
        px = self.image.load()
        for i in range(self.drawn, upto):
            x, y = self.points[i]
            px[x, y] = _depth_color(i, total, 0.6)
        self.drawn = max(self.drawn, upto)
        return self.image.copy()


_CHAOS_BURN_IN = 10


def _sierpinski_points(max_points=None, rng=None):
    """Chaos-game points on the Sierpinski triangle (unbounded by default)."""
    rng = rng or random
    vertices = [(32, 2), (2, 61), (61, 61)]
    x, y = 32.0, 32.0
    for _ in range(_CHAOS_BURN_IN):
        v = rng.choice(vertices)
        x, y = (x + v[0]) / 2.0, (y + v[1]) / 2.0
    emitted = 0
    while max_points is None or emitted < max_points:
        v = rng.choice(vertices)
        x, y = (x + v[0]) / 2.0, (y + v[1]) / 2.0
        emitted += 1
        yield int(x), int(y)


class SierpinskiTriangle(Scene):
    frames = FPS * 12
    POINTS_PER_FRAME = 40

    def __init__(self, rng=None):
        self.points = _sierpinski_points(rng=rng)
        self.image = Image.new("RGB", (WIDTH, HEIGHT), BLACK)
        self.total = 0

    def frame(self, n):
        px = self.image.load()
        for _ in range(self.POINTS_PER_FRAME):
            x, y = next(self.points)
            px[x, y] = _depth_color(self.total % 200, 200, n * 0.001)
            self.total += 1
        return self.image.copy()


# A 64px panel fits three carpet levels: 64 -> 21.3 -> 7.1 -> 2.4 px squares.
_CARPET_MAX_LEVEL = 2


class SierpinskiCarpet(Scene):
    frames = FPS * 10

    def level_alpha(self, level, n):
        per = self.frames / (_CARPET_MAX_LEVEL + 1)
        return _smoothstep((n - level * per) / (per * 0.7))

    def frame(self, n):
        img = Image.new("RGB", (WIDTH, HEIGHT), BLACK)
        px = img.load()

        def carve(level, x, y, size):
            third = size / 3.0
            if third < 1.0:
                return
            fade = self.level_alpha(level, n)
            if fade > 0:
                r, g, b = _depth_color(level, _CARPET_MAX_LEVEL, 0.15 * level)
                col = (int(r * fade), int(g * fade), int(b * fade))
                for yy in range(int(round(y + third)), int(round(y + 2 * third))):
                    for xx in range(int(round(x + third)), int(round(x + 2 * third))):
                        px[xx, yy] = col
            if level < _CARPET_MAX_LEVEL:
                for row in range(3):
                    for col_i in range(3):
                        if row != 1 or col_i != 1:
                            carve(level + 1, x + col_i * third, y + row * third, third)

        carve(0, 0.0, 0.0, float(WIDTH))
        return img


# ---------------------------------------------------------------------------
# Scene schedule and run loop
# ---------------------------------------------------------------------------

ORDER = ["dive", "tree", "julia", "fern", "dragon", "sierpinski", "carpet"]

_session = {"scene": -1, "dives": 0, "rng": random.Random()}


def make_scene(name, session=None):
    s = session or _session
    rng = s["rng"]
    if name == "dive":
        target = DIVES[s["dives"] % len(DIVES)]
        s["dives"] += 1
        return MandelbrotDive(target)
    if name == "tree":
        return SwayingTree(rng)
    if name == "julia":
        return JuliaMorph(rng.uniform(0, 2 * math.pi))
    if name == "fern":
        return BarnsleyFern(rng)
    if name == "dragon":
        return DragonCurve()
    if name == "sierpinski":
        return SierpinskiTriangle(rng)
    return SierpinskiCarpet()


def _pace(start):
    rest = FRAME_INTERVAL - (time.monotonic() - start)
    return rest <= 0 or interruptible_sleep(rest)


def _play(matrix, duration):
    s = _session
    deadline = time.monotonic() + duration
    index = (s["scene"] + 1) % len(ORDER)
    current = make_scene(ORDER[index])
    for _ in current.prepare():
        pass
    s["scene"] = index
    fade_from = Image.new("RGB", (WIDTH, HEIGHT), BLACK)
    upcoming = warming = None
    n = 0
    while time.monotonic() < deadline and not should_stop():
        start = time.monotonic()
        img = current.frame(n)
        if n < FADE_FRAMES:
            img = Image.blend(fade_from, img, _smoothstep((n + 1) / FADE_FRAMES))
        matrix.SetImage(img)
        n += 1
        if upcoming is None and n >= current.frames - PREP_FRAMES:
            upcoming = make_scene(ORDER[(index + 1) % len(ORDER)])
            warming = upcoming.prepare()
        if warming is not None:
            for _ in range(PREP_STEPS):
                if next(warming, StopIteration) is StopIteration:
                    warming = None
                    break
        if n >= current.frames:
            if warming is not None:
                for _ in warming:
                    pass
            index = (index + 1) % len(ORDER)
            s["scene"] = index
            fade_from, current, upcoming, warming, n = img, upcoming, None, None, 0
        if not _pace(start):
            break


def run(matrix, duration=60):
    """Play fractal scenes for duration seconds, continuing from the last slot."""
    try:
        _play(matrix, duration)
    except Exception as e:
        logger.error("Error in fractal: %s", e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:
            pass
