"""
Rubik's Cube -- a speedcuber demo for the 64x64 LED matrix.

Each slot opens on a scrambled cube. After a short inspection the cube is
solved by undoing the scramble, one eased turn at a time, while a ticker
shows the move notation and a timer runs. A solve ends with a victory spin
and sparkles, then the cube is scrambled again on screen for the next solve.

The cube is 26 cubies' worth of stickers on integer coordinates; a turn
rotates the stickers of one layer. It renders as one convex box, or two
during a turn, so painter's order is exact and the cut shows as plastic.
"""

import logging
import math
import random
import time
from collections import namedtuple

from PIL import Image, ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display._shared import interruptible_sleep, should_stop

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 64, 64
FPS = 30
FRAME_INTERVAL = 1.0 / FPS

FACES = {
    "U": (0, 1, 0), "D": (0, -1, 0),
    "R": (1, 0, 0), "L": (-1, 0, 0),
    "F": (0, 0, 1), "B": (0, 0, -1),
}
FACE_OF = {n: f for f, n in FACES.items()}
COLOURS = {
    "U": (235, 235, 235), "D": (255, 205, 0),
    "F": (0, 185, 60), "B": (0, 70, 255),
    "R": (225, 0, 0), "L": (255, 115, 0),
}
BODY = (16, 16, 18)
STICKER = 0.42          # half-size of a sticker on a cubie of half-size 0.5
HALF = 1.5              # half-size of the whole cube

SCALE = 9.6             # pixels per cubie at the cube centre's depth
SUPERSAMPLE = 4         # the cube is drawn this many times larger, then box-filtered
CAMERA = 9.0            # camera distance from the cube centre
CX, CY = 32, 31
LIGHT = (-0.45, 0.65, 0.62)

SCRAMBLE_LEN = 20
INSPECT_FRAMES = FPS * 2
CELEBRATE_FRAMES = FPS * 4
SCRAMBLE_TURN = 5       # frames per quarter turn while scrambling on screen
TPS_RANGE = (2.2, 4.0)  # solver speed in turns per second
PAUSE_CHANCE = 0.2

Move = namedtuple("Move", "face turns")  # turns: 1 clockwise, -1 anticlockwise, 2 half


def notation(move):
    return move.face + {1: "", -1: "'", 2: "2"}[move.turns]


def inverse(move):
    return Move(move.face, 2 if move.turns == 2 else -move.turns)


def _axis(face):
    return next(i for i, v in enumerate(FACES[face]) if v)


def scramble(rng, length=SCRAMBLE_LEN):
    """Random-move scramble with no redundant moves (no R R, no R L R)."""
    moves = []
    while len(moves) < length:
        face = rng.choice("UDRLFB")
        if moves and face == moves[-1].face:
            continue
        if (len(moves) >= 2 and _axis(face) == _axis(moves[-1].face) == _axis(moves[-2].face)):
            continue
        moves.append(Move(face, rng.choice((1, -1, 2))))
    return moves


def solution(moves):
    return [inverse(m) for m in reversed(moves)]


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _quarter(v, n):
    """v turned +90 degrees (right hand) about unit axis n, in integers."""
    c = (n[1] * v[2] - n[2] * v[1], n[2] * v[0] - n[0] * v[2], n[0] * v[1] - n[1] * v[0])
    d = _dot(n, v)
    return (c[0] + n[0] * d, c[1] + n[1] * d, c[2] + n[2] * d)


class Cube:
    """Sticker state: each sticker is [cubie position, outward normal, colour face]."""

    def __init__(self):
        self.stickers = []
        for face, n in FACES.items():
            for a in (-1, 0, 1):
                for b in (-1, 0, 1):
                    u, v = _plane_axes(n)
                    pos = tuple(n[i] + a * u[i] + b * v[i] for i in range(3))
                    self.stickers.append([pos, n, face])

    def apply(self, move):
        n = FACES[move.face]
        quarters = -move.turns % 4  # clockwise seen from outside is -90 degrees
        for s in self.stickers:
            if _dot(s[0], n) == 1:
                for _ in range(quarters):
                    s[0], s[1] = _quarter(s[0], n), _quarter(s[1], n)

    def apply_all(self, moves):
        for m in moves:
            self.apply(m)

    def solved(self):
        return all(FACE_OF[n] == face for _, n, face in self.stickers)

    def state(self):
        return tuple(sorted((p, n, f) for p, n, f in self.stickers))


def _plane_axes(n):
    """Two unit axes spanning the plane perpendicular to axis-aligned n."""
    i = next(k for k, v in enumerate(n) if v)
    u, v = [0, 0, 0], [0, 0, 0]
    u[(i + 1) % 3] = 1
    v[(i + 2) % 3] = 1
    return tuple(u), tuple(v)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def _rotate(p, axis, angle):
    """Rodrigues rotation of point p about unit axis by angle (right hand)."""
    c, s = math.cos(angle), math.sin(angle)
    cr = (axis[1] * p[2] - axis[2] * p[1], axis[2] * p[0] - axis[0] * p[2], axis[0] * p[1] - axis[1] * p[0])
    d = _dot(axis, p) * (1 - c)
    return tuple(p[i] * c + cr[i] * s + axis[i] * d for i in range(3))


class View:
    """Yaw about the cube's y axis, then pitch toward the viewer; camera on +z."""

    def __init__(self, yaw, pitch, ss=1):
        self.ss = ss
        self.cy, self.sy = math.cos(yaw), math.sin(yaw)
        self.cp, self.sp = math.cos(pitch), math.sin(pitch)

    def to_view(self, p):
        x, y, z = p
        x, z = x * self.cy + z * self.sy, -x * self.sy + z * self.cy
        y, z = y * self.cp - z * self.sp, y * self.sp + z * self.cp
        return (x, y, z)

    def project(self, p):
        f = CAMERA / (CAMERA - p[2]) * SCALE
        return ((CX + p[0] * f) * self.ss, (CY - p[1] * f) * self.ss)


def _shade(colour, normal):
    light = 0.5 + 0.5 * max(0.0, _dot(normal, LIGHT) / math.sqrt(_dot(LIGHT, LIGHT)))
    return tuple(int(c * light) for c in colour)


def _box_faces(lo, hi):
    """(normal, centre, corners) of each face of an axis-aligned box."""
    faces = []
    for i in range(3):
        j, k = (i + 1) % 3, (i + 2) % 3
        for sign, bound in ((-1, lo[i]), (1, hi[i])):
            n = [0, 0, 0]
            n[i] = sign
            corners = []
            for a, b in ((lo[j], lo[k]), (hi[j], lo[k]), (hi[j], hi[k]), (lo[j], hi[k])):
                p = [0.0, 0.0, 0.0]
                p[i], p[j], p[k] = bound, a, b
                corners.append(tuple(p))
            centre = [(lo[m] + hi[m]) / 2 for m in range(3)]
            centre[i] = bound
            faces.append((tuple(n), tuple(centre), corners))
    return faces


def _sticker_corners(pos, n):
    u, v = _plane_axes(n)
    c = tuple(pos[i] + 0.5 * n[i] for i in range(3))
    return [tuple(c[i] + a * STICKER * u[i] + b * STICKER * v[i] for i in range(3))
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def _draw_box(draw, view, lo, hi, stickers, spin):
    """Draw one convex block; spin is None or (axis, angle) applied first."""
    def place(p):
        return view.to_view(_rotate(p, *spin) if spin else p)

    cam = (0.0, 0.0, CAMERA)
    for n, centre, corners in _box_faces(lo, hi):
        nv = view.to_view(_rotate(n, *spin) if spin else n)
        cv = place(centre)
        if _dot(nv, tuple(cam[i] - cv[i] for i in range(3))) <= 0:
            continue
        draw.polygon([view.project(place(p)) for p in corners], fill=_shade(BODY, nv))
        for pos, sn, face in stickers:
            if sn == n:
                draw.polygon([view.project(place(p)) for p in _sticker_corners(pos, sn)],
                             fill=_shade(COLOURS[face], nv))


def draw_cube(draw, cube, view, move=None, angle=0.0):
    """Draw the cube; mid-turn, move's layer is turned by angle radians (right hand)."""
    if move is None:
        _draw_box(draw, view, (-HALF,) * 3, (HALF,) * 3, cube.stickers, None)
        return
    n = FACES[move.face]
    i = _axis(move.face)
    lo, hi = [-HALF] * 3, [HALF] * 3
    s_lo, s_hi = lo[:], hi[:]
    if n[i] > 0:
        s_lo[i], hi[i] = HALF - 1, HALF - 1
    else:
        s_hi[i], lo[i] = 1 - HALF, 1 - HALF
    layer = [s for s in cube.stickers if _dot(s[0], n) == 1]
    rest = [s for s in cube.stickers if _dot(s[0], n) != 1]
    nv = view.to_view(n)
    plane = tuple(0.5 * c for c in nv)
    layer_in_front = _dot(nv, (-plane[0], -plane[1], CAMERA - plane[2])) > 0
    parts = [(lo, hi, rest, None), (s_lo, s_hi, layer, (n, angle))]
    if not layer_in_front:
        parts.reverse()
    for b_lo, b_hi, st, spin in parts:
        _draw_box(draw, view, tuple(b_lo), tuple(b_hi), st, spin)


def cube_image(cube, yaw, pitch, move=None, angle=0.0):
    """Antialiased 64x64 frame of the cube: drawn SUPERSAMPLE times larger, then box-filtered."""
    big = Image.new("RGB", (WIDTH * SUPERSAMPLE, HEIGHT * SUPERSAMPLE))
    draw_cube(ImageDraw.Draw(big), cube, View(yaw, pitch, SUPERSAMPLE), move, angle)
    return big.resize((WIDTH, HEIGHT), Image.BOX)


def _ease(t):
    return t * t * (3 - 2 * t)


# ---------------------------------------------------------------------------
# The show: inspect -> solve -> celebrate -> scramble -> inspect ...
# ---------------------------------------------------------------------------

class Show:
    def __init__(self, rng, best=None):
        self.rng = rng
        self.best = best
        self.cube = Cube()
        self.tick = 0
        self.yaw = rng.uniform(0, 2 * math.pi)
        self.sparkles = []
        self.solves = 0
        self.last_time = None
        self.new_best = False
        self.scroll = None
        self.moves = scramble(rng)
        self.cube.apply_all(self.moves)
        self._enter("inspect")

    def _enter(self, phase):
        self.phase = phase
        self.phase_tick = 0
        self.turn = None      # [move, frames done, frames total]
        self.wait = 0
        if phase == "solve":
            self.queue = solution(self.moves)
            self.done = 0
            self.timer = 0
            self.tps = self.rng.uniform(*TPS_RANGE)
        elif phase == "scramble":
            self.moves = scramble(self.rng)
            self.queue = list(self.moves)
            self.done = 0

    @property
    def ticker(self):
        """Moves the ticker shows and the index of the current one."""
        if self.phase == "inspect":
            return solution(self.moves), -1
        if self.phase == "solve":
            return solution(self.moves), self.done
        return [], -1

    def _turn_frames(self, move):
        if self.phase == "scramble":
            per = SCRAMBLE_TURN
        else:
            per = max(4, round(FPS / self.tps))
        return per * 3 // 2 if move.turns == 2 else per

    def _advance_turn(self):
        if self.turn is None:
            if self.wait:
                self.wait -= 1
                return
            move = self.queue[0]
            self.turn = [move, 0, self._turn_frames(move)]
        self.turn[1] += 1
        if self.turn[1] >= self.turn[2]:
            move = self.queue.pop(0)
            self.cube.apply(move)
            self.turn = None
            self.done += 1
            if self.phase == "solve" and self.rng.random() < PAUSE_CHANCE:
                self.wait = self.rng.randint(3, 9)

    def update(self):
        self.tick += 1
        self.phase_tick += 1
        spin = {"inspect": 0.012, "solve": 0.005, "scramble": 0.02}.get(self.phase)
        if spin is None:
            t = min(1.0, self.phase_tick / (FPS * 1.5))
            spin = 0.005 + 0.25 * math.sin(math.pi * t) ** 2
        self.yaw = (self.yaw + spin) % (2 * math.pi)

        if self.phase == "inspect":
            if self.phase_tick >= INSPECT_FRAMES:
                self._enter("solve")
        elif self.phase == "solve":
            self.timer += 1
            self._advance_turn()
            if not self.queue and self.turn is None:
                self.solves += 1
                self.last_time = self.timer
                self.new_best = self.best is None or self.timer < self.best
                if self.new_best:
                    self.best = self.timer
                self._enter("celebrate")
        elif self.phase == "celebrate":
            if self.phase_tick < CELEBRATE_FRAMES - FPS:
                for _ in range(2):
                    a = self.rng.uniform(0, 2 * math.pi)
                    r = self.rng.uniform(18, 30)
                    self.sparkles.append([CX + math.cos(a) * r, CY + math.sin(a) * r,
                                          self.rng.randint(8, 16), self.rng.choice(list(COLOURS.values()))])
            if self.phase_tick >= CELEBRATE_FRAMES:
                self._enter("scramble")
        else:
            self._advance_turn()
            if not self.queue and self.turn is None:
                self._enter("inspect")
        moves, current = self.ticker
        if moves:
            _, starts, widths = _ticker_layout(moves)
            i = min(max(current, 0), len(moves) - 1)
            target = WIDTH / 2 - (starts[i] + widths[i] / 2)
            self.scroll = target if self.scroll is None else self.scroll + (target - self.scroll) * 0.3
        else:
            self.scroll = None
        for s in self.sparkles:
            s[2] -= 1
        self.sparkles = [s for s in self.sparkles if s[2] > 0]

    @property
    def pitch(self):
        return 0.5 + 0.12 * math.sin(self.tick * 0.013)

    def render(self):
        move, angle = None, 0.0
        if self.turn:
            m, done, total = self.turn
            move, angle = m, -m.turns * math.pi / 2 * _ease(done / total)
        img = cube_image(self.cube, self.yaw, self.pitch, move, angle)
        d = ImageDraw.Draw(img)
        for x, y, life, c in self.sparkles:
            k = min(1.0, life / 6)
            col = tuple(int(v * k) for v in c)
            d.point((x, y), fill=col)
            if life > 10:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    d.point((x + dx, y + dy), fill=tuple(v // 3 for v in col))
        self._ticker(d)
        self._footer(d)
        return img

    def _ticker(self, d):
        if self.phase == "scramble":
            _centre(d, "SCRAMBLE", 0, (200, 80, 80))
            return
        if self.phase == "celebrate":
            colour = (255, 220, 60) if (self.phase_tick // 8) % 2 else (120, 255, 140)
            _centre(d, "SOLVED!", 0, colour)
            return
        if self.scroll is None:
            return
        moves, current = self.ticker
        labels, starts, widths = _ticker_layout(moves)
        for i, (lab, sx) in enumerate(zip(labels, starts)):
            px = round(sx + self.scroll)
            if px > WIDTH or px + widths[i] < 0:
                continue
            if i < current:
                colour = (60, 110, 60)
            elif i == current:
                colour = (255, 230, 80)
            else:
                colour = (110, 110, 130)
            _draw_text(d, lab, px, 0, colour)

    def _footer(self, d):
        if self.phase == "solve":
            _centre(d, _clock(self.timer), 57, (230, 230, 230))
        elif self.phase == "celebrate":
            if (self.phase_tick // (FPS * 1.3)) % 2 == 0:
                colour = (255, 220, 60) if self.new_best else (230, 230, 230)
                _centre(d, _clock(self.last_time), 57, colour)
            else:
                _centre(d, f"{len(self.moves)} MOVES", 57, (150, 200, 255))
        elif self.phase == "inspect" and self.best is not None:
            _centre(d, "BEST " + _clock(self.best), 57, (120, 170, 255))
        elif self.phase == "inspect":
            _centre(d, _clock(0), 57, (110, 110, 130))


def _ticker_layout(moves):
    labels = [notation(m) for m in moves]
    widths = [_text_width(lab) for lab in labels]
    starts, x = [], 0
    for w in widths:
        starts.append(x)
        x += w + 5
    return labels, starts, widths


def _clock(frames):
    s = frames / FPS
    return f"{int(s // 60)}:{s % 60:05.2f}" if s >= 60 else f"{s:.2f}"


def _centre(d, text, y, colour):
    _draw_text(d, text, (WIDTH - _text_width(text)) // 2, y, colour)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

_session = {"best": None, "rng": random.Random()}


def _pace(start):
    rest = FRAME_INTERVAL - (time.monotonic() - start)
    return rest <= 0 or interruptible_sleep(rest)


def run(matrix, duration=60):
    """Solve scrambled cubes for duration seconds; the best time carries over."""
    show = Show(_session["rng"], _session["best"])
    try:
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline and not should_stop():
            start = time.monotonic()
            show.update()
            matrix.SetImage(show.render())
            if not _pace(start):
                break
    except Exception as e:
        logger.error("Error in rubiks_cube: %s", e, exc_info=True)
    finally:
        _session["best"] = show.best
        try:
            matrix.Clear()
        except Exception:
            pass
