"""
Rubik's Cube -- a cuber at work on the 64x64 LED matrix.

The cube is scrambled on screen, inspected, then really solved with the
layer-by-layer method (src/display/_cube.py): cross, corners, middle layer,
then the top in four looks. The ticker shows the current step's moves in
standard notation, the step name flashes as each one starts, and a timer
runs. A solve ends with a victory spin and the move count.

It renders as one convex box, or two during a turn, so painter's order is
exact and the cut shows as plastic.
"""

import logging
import math
import random
import threading
import time

from PIL import Image, ImageDraw

from src.display._cube import FACES, Cube, _axis, _dot, _plane_axes, facelets, notation, scramble, stages
from src.display._fonts import _draw_text, _text_width
from src.display._shared import interruptible_sleep, should_stop

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 64, 64
FPS = 30
FRAME_INTERVAL = 1.0 / FPS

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

INSPECT_FRAMES = FPS * 2
CELEBRATE_FRAMES = FPS * 4
SCRAMBLE_TURN = 5       # frames per quarter turn while scrambling on screen
TPS_RANGE = (3.5, 5.5)  # solver speed in turns per second
PAUSE_CHANCE = 0.08     # a hesitation between moves within a step
LOOK_FRAMES = (12, 30)  # recognising the next step; its name is shown meanwhile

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

class _Planner:
    """Solves a copy of the cube on a worker thread so frames keep flowing."""

    def __init__(self, cube):
        self.result = None
        self._thread = threading.Thread(target=self._work, args=(facelets(cube),), daemon=True)
        self._thread.start()

    def _work(self, state):
        self.result = stages(state)

    def wait(self):
        self._thread.join()
        return self.result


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
        self.last_moves = 0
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
        self.done = 0
        self.queue = []
        if phase == "inspect":
            self.planner = _Planner(self.cube)
        elif phase == "solve":
            self.plan = [(label, moves) for label, moves in self.planner.wait() if moves]
            self.stage = -1
            self.timer = 0
            self.tps = self.rng.uniform(*TPS_RANGE)
            self._next_stage()
        elif phase == "scramble":
            self.moves = scramble(self.rng)
            self.queue = list(self.moves)

    def _next_stage(self):
        self.stage += 1
        self.done = 0
        if self.stage < len(self.plan):
            self.queue = list(self.plan[self.stage][1])
            self.wait = self.rng.randint(*LOOK_FRAMES)

    @property
    def stage_label(self):
        if self.phase == "solve" and self.stage < len(self.plan):
            return self.plan[self.stage][0]
        return None

    @property
    def ticker(self):
        """Moves the ticker shows and the index of the current one."""
        if self.phase == "solve" and self.stage < len(self.plan):
            return self.plan[self.stage][1], self.done
        if self.phase == "scramble":
            return self.moves, self.done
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
            if self.phase == "solve" and self.queue and self.rng.random() < PAUSE_CHANCE:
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
            if not self.queue and self.turn is None:
                self._next_stage()
            if self.stage < len(self.plan):
                self._advance_turn()
            else:
                self._finish_solve()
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
        self._scroll_ticker()
        for s in self.sparkles:
            s[2] -= 1
        self.sparkles = [s for s in self.sparkles if s[2] > 0]

    def _finish_solve(self):
        self.solves += 1
        self.last_time = self.timer
        self.last_moves = sum(len(m) for _, m in self.plan)
        self.new_best = self.best is None or self.timer < self.best
        if self.new_best:
            self.best = self.timer
        self._enter("celebrate")

    def _scroll_ticker(self):
        moves, current = self.ticker
        if not moves:
            self.scroll = None
            return
        _, starts, widths = _ticker_layout(moves)
        i = min(max(current, 0), len(moves) - 1)
        target = WIDTH / 2 - (starts[i] + widths[i] / 2)
        if self.scroll is None or (self.phase == "solve" and current == 0 and self.wait):
            self.scroll = target
        else:
            self.scroll += (target - self.scroll) * 0.3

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
        if self.phase == "inspect":
            _centre(d, "INSPECT", 0, (120, 170, 255))
            return
        if self.phase == "celebrate":
            colour = (255, 220, 60) if (self.phase_tick // 8) % 2 else (120, 255, 140)
            _centre(d, "SOLVED!", 0, colour)
            return
        if self.phase == "solve" and self.done == 0 and self.wait and self.turn is None:
            _centre(d, self.stage_label, 0, (120, 255, 200))
            return
        moves, current = self.ticker
        labels, starts, widths = _ticker_layout(moves)
        for i, (lab, sx) in enumerate(zip(labels, starts)):
            px = round(sx + self.scroll)
            if px > WIDTH or px + widths[i] < 0:
                continue
            if i < current:
                colour = (60, 110, 60) if self.phase == "solve" else (110, 50, 50)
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
                _centre(d, f"{self.last_moves} MOVES", 57, (150, 200, 255))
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

_session = {"show": None, "best": None, "rng": random.Random()}


def _pace(start):
    rest = FRAME_INTERVAL - (time.monotonic() - start)
    return rest <= 0 or interruptible_sleep(rest)


def run(matrix, duration=60):
    """Scramble and solve for duration seconds; a solve in progress carries over."""
    try:
        if _session["show"] is None:
            _session["show"] = Show(_session["rng"], _session["best"])
        show = _session["show"]
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline and not should_stop():
            start = time.monotonic()
            show.update()
            matrix.SetImage(show.render())
            if not _pace(start):
                break
    except Exception as e:
        logger.error("Error in rubiks_cube: %s", e, exc_info=True)
        _session["show"] = None
    finally:
        if _session["show"] is not None:
            _session["best"] = _session["show"].best
        try:
            matrix.Clear()
        except Exception:
            pass
