#!/usr/bin/env python3
"""Pinball on the 64x64 LED matrix.

A 64x192 table seen through a vertically scrolling 64x64 window, so the whole
width is always on screen. Physics run in SUBSTEPS per frame and every
collider (walls, rubbers, bumpers, targets, flippers) is tested every
substep; at MAX_SPEED the ball moves about half its radius between checks,
which is what keeps it from tunnelling.

Rules: drop the three targets to light the lock. Two lit saucer shots lock
balls; the third starts 3-ball multiball, during which the saucer pays a
jackpot. The top lanes raise the end-of-ball bonus multiplier (the flippers
rotate the lit lanes), the four bottom lanes re-arm the left-outlane
kickback, and a left-lane shot that loops the arch scores an orbit. Plunging
into the flashing top lane is the skill shot.

Controls: LEFT/RIGHT flippers, hold and release A to plunge, UP and B nudge
(the third nudge on a ball tilts it), START pauses, START+SELECT quits.
"""

import logging
import math
import random
import time

from PIL import Image, ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display._shared import interruptible_sleep, safe_rumble, should_stop
from src.display._utils import DIGITS

logger = logging.getLogger(__name__)

FPS = 30
SUBSTEPS = 8
VIEW = 64
PF_W, PF_H = 64, 192

R = 1.5                 # ball radius
GRAVITY = 0.12          # px/frame^2 down the table slope
DRAG = 0.998            # per frame
MAX_SPEED = 8.0         # px/frame, outside the plunger lane
WALL_E = 0.45
POST_E = 0.7
FLIP_E = 0.35
BALL_E = 0.9
WALL_HALF = 0.5         # walls are 1px lines

BUMPER_KICK = 4.2
SLING_KICK = 3.2
KICKBACK_V = 6.6
PLUNGER_MIN = 3.0
PLUNGER_MAX = 7.6
PLUNGER_CHARGE = 0.25   # power per frame while A is held
NUDGE_V = 1.3
TILT_LIMIT = 3
NUDGE_DECAY = FPS * 10  # frames for one nudge warning to wear off

# Flippers: angles in screen space (y down); left rests tip-down at +0.5 rad.
FLIP_LEN = 9.0
FLIP_R0, FLIP_R1 = 1.5, 1.0     # capsule radius at pivot / tip
FLIP_REST, FLIP_UP = 0.5, -0.45
FLIP_UP_SPEED = 0.9             # rad/frame
FLIP_DOWN_SPEED = 0.25
FLIP_L_PIVOT = (18.0, 169.0)
FLIP_R_PIVOT = (40.0, 169.0)

LANE_X = 57             # plunger lane inner wall
LANE_BALL_X = 59.5
DOCK_Y = PF_H - 8.0
DRAIN_Y = PF_H - 3.0
GATE = (57.0, 40.0, 62.0, 36.0)
# Outlanes are only a little wider than the ball, so only a ball travelling
# almost straight down the side wall gets in.
OUTLANE_L = 1 + 2 * WALL_HALF + 2 * R + 0.6
OUTLANE_R = LANE_X - (OUTLANE_L - 1)
GUIDE_Y0, GUIDE_Y1 = 122.0, 131.0

ARCH_C = (31.5, 31.5)
ARCH_R = 30.5

BUMPERS = [(19.0, 32.0, 4.0), (39.0, 32.0, 4.0), (29.0, 44.0, 4.0)]
POSTS = [(3.0, 104.0, 2.0), (55.0, 104.0, 2.0)]
SLINGS = [((11.0, 144.0), (11.0, 155.0), (15.5, 158.5)),
          ((47.0, 144.0), (47.0, 155.0), (42.5, 158.5))]
TARGET_XS = (23.0, 29.0, 35.0)
TARGET_Y = 84.0
TARGET_HALF = 2.5
SAUCER = (48.0, 62.0)
SAUCER_R = 2.2
SAUCER_HOLD = 24
TOP_LANES = [(21.0, 13.0), (29.0, 13.0), (37.0, 13.0)]
BOTTOM_LANES = [((1 + OUTLANE_L) / 2, 146.0), ((OUTLANE_L + 11) / 2, 146.0),
                ((47 + OUTLANE_R) / 2, 146.0), ((OUTLANE_R + LANE_X) / 2, 146.0)]
SPINNER_Y = 50.0
SPINNER_X1 = 9.0
ORBIT_WINDOW = FPS * 3
KICKBACK_ZONE = (OUTLANE_L, 148.0, 164.0)     # x <, y range

BUMPER_PTS = 100
SLING_PTS = 10
TARGET_PTS = 500
TARGETS_DONE_PTS = 2500
LANE_PTS = 300
LANES_DONE_PTS = 1000
SPINNER_PTS = 25
ORBIT_PTS = 2000
SAUCER_PTS = 750
LOCK_PTS = 1000
JACKPOT_PTS = 10000
SKILL_PTS = 5000
BALL_SAVE_FRAMES = FPS * 6
BALLS_PER_GAME = 3
MULTIBALL_BALLS = 3
GAME_OVER_FRAMES = FPS * 4

BG_TOP = (14, 10, 46)
BG_BOTTOM = (4, 3, 16)
WALL = (120, 128, 150)
WALL_HI = (190, 196, 214)
RUBBER = (225, 225, 215)
FLIPPER = (235, 235, 240)
FLIPPER_RUBBER = (210, 40, 40)
BALL_COLOR = (205, 210, 220)
BALL_SHINE = (255, 255, 255)
BUMPER_CAPS = [(220, 40, 40), (230, 190, 30), (40, 120, 230)]
BUMPER_FLASH = (255, 255, 230)
TARGET_ON = (255, 120, 30)
TARGET_OFF = (50, 24, 10)
LANE_ON = (90, 220, 255)
LANE_OFF = (16, 40, 56)
KICKBACK_ON = (255, 210, 50)
LOCK_ON = (255, 70, 200)
SHOOT_AGAIN = (255, 60, 60)
SPINNER_COLOR = (230, 200, 120)
SAUCER_COLOR = (60, 50, 80)
SCORE_COLOR = (255, 200, 40)
APRON = (24, 22, 34)

SEG, CIRC = 0, 1
BAND = 8


def _seg(x1, y1, x2, y2, e=WALL_E, tag=None):
    dx, dy = x2 - x1, y2 - y1
    return (SEG, x1, y1, x2, y2, e, tag, dx, dy, dx * dx + dy * dy)


def _polyline(pts, **kw):
    return [_seg(a[0], a[1], b[0], b[1], **kw) for a, b in zip(pts, pts[1:])]


def _arch_points(step_deg=10):
    cx, cy = ARCH_C
    return [(cx + ARCH_R * math.cos(math.radians(a)),
             cy + ARCH_R * math.sin(math.radians(a)))
            for a in range(180, 361, step_deg)]


def _target_y(x):
    return TARGET_Y


def _sling_normal(i):
    (ax, ay), _, (cx, cy) = SLINGS[i]
    dx, dy = cx - ax, cy - ay
    n = math.hypot(dx, dy)
    nx, ny = dy / n, -dx / n
    centre_x = PF_W / 2
    if (centre_x - ax) * nx < 0:
        nx, ny = -nx, -ny
    return nx, ny


SLING_NORMALS = [_sling_normal(i) for i in range(len(SLINGS))]

def _oneway(x1, y1, x2, y2, toward):
    """A segment that only blocks balls on the side facing ``toward``."""
    dx, dy = x2 - x1, y2 - y1
    n = math.hypot(dx, dy)
    nx, ny = dy / n, -dx / n
    if (toward[0] - x1) * nx + (toward[1] - y1) * ny < 0:
        nx, ny = -nx, -ny
    return _seg(x1, y1, x2, y2, tag=("oneway", nx, ny))


def build_colliders():
    walls = []
    arch = _arch_points()
    walls += _polyline(arch)
    walls.append(_seg(1, ARCH_C[1], 1, PF_H))
    walls.append(_seg(62, ARCH_C[1], 62, PF_H))
    walls.append(_seg(LANE_X, GATE[1], LANE_X, PF_H))
    walls.append(_oneway(*GATE, toward=(PF_W / 2, 0)))
    for x in (17, 25, 33, 41):
        walls.append(_seg(x, 10, x, 17))
    walls.append(_seg(SPINNER_X1, 40, SPINNER_X1, 62))
    # One-way side gates: a ball rolling down a side wall is steered into the
    # inlane, but a kickback launch passes up through them.
    walls.append(_oneway(1, GUIDE_Y0, OUTLANE_L + 1.2, GUIDE_Y1, toward=(PF_W / 2, 0)))
    walls.append(_oneway(LANE_X, GUIDE_Y0, OUTLANE_R - 1.2, GUIDE_Y1, toward=(PF_W / 2, 0)))
    # Inlane guides end on the top face of the resting flipper, so a ball
    # rolls straight onto it instead of settling in a dip by the pivot.
    walls += _polyline([(OUTLANE_L, 138), (OUTLANE_L, 158), (FLIP_L_PIVOT[0] + 0.2, FLIP_L_PIVOT[1] - 1.6)])
    walls += _polyline([(OUTLANE_R, 138), (OUTLANE_R, 158), (FLIP_R_PIVOT[0] - 0.2, FLIP_R_PIVOT[1] - 1.6)])
    for i, (a, b, c) in enumerate(SLINGS):
        walls.append(_seg(a[0], a[1], b[0], b[1]))
        walls.append(_seg(b[0], b[1], c[0], c[1]))
        walls.append(_seg(a[0], a[1], c[0], c[1], e=POST_E, tag=("sling", i)))
    for i, x in enumerate(TARGET_XS):
        walls.append(_seg(x - TARGET_HALF, _target_y(x - TARGET_HALF),
                          x + TARGET_HALF, _target_y(x + TARGET_HALF),
                          tag=("target", i)))
    circles = [(CIRC, x, y, r, 0.0, ("bumper", i)) for i, (x, y, r) in enumerate(BUMPERS)]
    circles += [(CIRC, x, y, r, POST_E, None) for x, y, r in POSTS]
    return walls + circles


COLLIDERS = build_colliders()


def _build_bands(colliders):
    bands = [[] for _ in range(PF_H // BAND + 1)]
    pad = R + 1.0
    for c in colliders:
        if c[0] == SEG:
            y0, y1 = min(c[2], c[4]), max(c[2], c[4])
        else:
            y0, y1 = c[2] - c[3], c[2] + c[3]
        lo = max(0, int((y0 - pad) // BAND))
        hi = min(len(bands) - 1, int((y1 + pad) // BAND))
        for i in range(lo, hi + 1):
            bands[i].append(c)
    return bands


BANDS = _build_bands(COLLIDERS)


# ---------------------------------------------------------------------------
# Game objects
# ---------------------------------------------------------------------------

class Ball:
    def __init__(self, x=LANE_BALL_X, y=DOCK_Y, state="plunger"):
        self.x, self.y = float(x), float(y)
        self.vx = self.vy = 0.0
        self.state = state          # "plunger" | "field" | "held"
        self.auto = False           # auto-plunged (multiball) lane ball
        self.held = 0
        self.saucer_cd = 0
        self.still = 0
        self.on_flipper = None      # "L"/"R" while touching a flipper
        self.orbit_until = 0
        self.skill = False
        self.lanes_inside = set()

    @property
    def speed(self):
        return math.hypot(self.vx, self.vy)


class Flipper:
    def __init__(self, pivot, side):
        self.px, self.py = pivot
        self.side = side
        s = 1 if side == "L" else -1
        base = 0.0 if side == "L" else math.pi
        self.rest = base + s * FLIP_REST
        self.up = base + s * FLIP_UP
        self.angle = self.rest
        self.omega = 0.0            # rad/frame
        self.active = False

    def step(self):
        target = self.up if self.active else self.rest
        limit = (FLIP_UP_SPEED if self.active else FLIP_DOWN_SPEED) / SUBSTEPS
        d = max(-limit, min(limit, target - self.angle))
        self.angle += d
        self.omega = d * SUBSTEPS

    def tip(self):
        return (self.px + FLIP_LEN * math.cos(self.angle),
                self.py + FLIP_LEN * math.sin(self.angle))

    def raised(self):
        return abs(self.angle - self.up) < 0.05

    def collide(self, b):
        tx, ty = self.tip()
        dx, dy = tx - self.px, ty - self.py
        t = ((b.x - self.px) * dx + (b.y - self.py) * dy) / (FLIP_LEN * FLIP_LEN)
        t = max(0.0, min(1.0, t))
        cx, cy = self.px + t * dx, self.py + t * dy
        lim = FLIP_R0 + (FLIP_R1 - FLIP_R0) * t + R
        ox, oy = b.x - cx, b.y - cy
        d2 = ox * ox + oy * oy
        if d2 >= lim * lim:
            return False
        d = math.sqrt(d2)
        nx, ny = (ox / d, oy / d) if d > 1e-6 else (0.0, -1.0)
        svx, svy = -self.omega * (cy - self.py), self.omega * (cx - self.px)
        rvx, rvy = b.vx - svx, b.vy - svy
        vn = rvx * nx + rvy * ny
        b.x, b.y = cx + nx * lim, cy + ny * lim
        if vn < 0:
            rvx -= (1 + FLIP_E) * vn * nx
            rvy -= (1 + FLIP_E) * vn * ny
            b.vx, b.vy = rvx + svx, rvy + svy
        return True


class Particle:
    __slots__ = ("x", "y", "vx", "vy", "color", "life")

    def __init__(self, x, y, vx, vy, color, life):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.color, self.life = color, life

    def update(self):
        self.x += self.vx
        self.y += self.vy
        self.vy += 0.05
        self.life -= 1
        return self.life > 0


class PinballGame:
    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.flippers = {"L": Flipper(FLIP_L_PIVOT, "L"), "R": Flipper(FLIP_R_PIVOT, "R")}
        self.balls = []
        self.score = 0
        self.ball_number = 1
        self.balls_left = BALLS_PER_GAME
        self.tick = 0
        self.game_over = False
        self.over_timer = 0
        self.targets_up = [True] * len(TARGET_XS)
        self.raise_pending = False
        self.target_reset = 0
        self.top_lit = [False] * len(TOP_LANES)
        self.bottom_lit = [False] * len(BOTTOM_LANES)
        self.bonus_mult = 1
        self.bonus_units = 0
        self.kickback = True
        self.lock_lit = False
        self.locked = 0
        self.multiball = False
        self.autoplunge = 0
        self.autoplunge_cd = 0
        self.orbits = 0
        self.skill_lane = 0
        self.ball_save = 0
        self.save_pending = True
        self.tilt = False
        self.nudges = 0
        self.nudge_timer = 0
        self.spinner_angle = 0.0
        self.spinner_speed = 0.0
        self.bumper_flash = [0] * len(BUMPERS)
        self.sling_flash = [0] * len(SLINGS)
        self.sling_cd = [0] * len(SLINGS)
        self.kick_flash = 0
        self.particles = []
        self.banner = None
        self.banner_color = (255, 255, 255)
        self.banner_timer = 0
        self.impact = 0.0
        self._pending_impact = 0.0
        self.shake = 0
        self.cam_y = float(PF_H - VIEW)
        self.plunger_power = 0.0
        self.prev_flip = {"L": False, "R": False}
        self.drains = []            # (x, y) of each drained ball, for diagnostics
        self._new_ball()

    # --- ball lifecycle -----------------------------------------------------

    @property
    def ball(self):
        """The plunger ball if one is docked, otherwise the first live ball."""
        return self.plunger_ball() or (self.balls[0] if self.balls else None)

    def plunger_ball(self):
        for b in self.balls:
            if b.state == "plunger":
                return b
        return None

    def field_balls(self):
        return [b for b in self.balls if b.state == "field"]

    def _new_ball(self):
        self.balls.append(Ball())
        self.save_pending = True
        self.skill_lane = self.rng.randrange(len(TOP_LANES))
        self.plunger_power = 0.0

    def charge_plunger(self):
        if self.plunger_ball() and not self.game_over:
            self.plunger_power = min(PLUNGER_MAX, self.plunger_power + PLUNGER_CHARGE)

    def release_plunger(self, power=None):
        b = self.plunger_ball()
        power = self.plunger_power if power is None else power
        self.plunger_power = 0.0
        if b is None or power < PLUNGER_MIN:
            return False
        self._launch(b, power)
        return True

    def _launch(self, b, power):
        b.state = "field"
        b.x, b.y = LANE_BALL_X, DOCK_Y
        b.vx, b.vy = 0.0, -min(PLUNGER_MAX, power)
        b.skill = not b.auto
        if self.save_pending and not b.auto:
            self.ball_save = BALL_SAVE_FRAMES
            self.save_pending = False

    @property
    def score_mult(self):
        return 2 if self.multiball else 1

    def _add(self, pts):
        self.score += pts * self.score_mult

    def _show(self, text, color, frames=FPS * 3 // 2):
        self.banner, self.banner_color, self.banner_timer = text, color, frames

    def _bump(self, strength):
        self.impact = max(self.impact, strength)

    def _sparks(self, x, y, color, n=4, speed=1.5, life=8):
        for _ in range(n):
            a = self.rng.uniform(0, 2 * math.pi)
            s = self.rng.uniform(0.4, speed)
            self.particles.append(Particle(x, y, math.cos(a) * s, math.sin(a) * s, color, life))

    # --- input ----------------------------------------------------------------

    def nudge(self, dx, dy):
        field = self.field_balls()
        if self.game_over or self.tilt or not field:
            return
        self.nudges += 1
        self.nudge_timer = NUDGE_DECAY
        self.shake = 4
        if self.nudges >= TILT_LIMIT:
            self.tilt = True
            self._show("TILT", (255, 40, 40), FPS * 3)
            self._pending_impact = 1.0
            self._bump(1.0)
            return
        if self.nudges == TILT_LIMIT - 1:
            self._show("WARNING", (255, 160, 40))
        for b in field:
            b.vx += dx * NUDGE_V
            b.vy += dy * NUDGE_V

    # --- physics ----------------------------------------------------------------

    def _collide_static(self, b):
        band = BANDS[min(len(BANDS) - 1, max(0, int(b.y) // BAND))]
        for c in band:
            if c[0] == SEG:
                _, x1, y1, x2, y2, e, tag, dx, dy, l2 = c
                if tag is not None and tag[0] == "target" and not self.targets_up[tag[1]]:
                    continue
                t = ((b.x - x1) * dx + (b.y - y1) * dy) / l2
                t = 0.0 if t < 0 else (1.0 if t > 1 else t)
                cx, cy = x1 + t * dx, y1 + t * dy
                lim = WALL_HALF + R
            else:
                _, cx, cy, rad, e, tag = c
                lim = rad + R
            ox, oy = b.x - cx, b.y - cy
            d2 = ox * ox + oy * oy
            if d2 >= lim * lim:
                continue
            if tag is not None and tag[0] == "oneway":
                _, gx, gy = tag
                if (b.x - x1) * gx + (b.y - y1) * gy < 0 or b.vx * gx + b.vy * gy > 0:
                    continue
            d = math.sqrt(d2)
            nx, ny = (ox / d, oy / d) if d > 1e-6 else (0.0, -1.0)
            b.x, b.y = cx + nx * lim, cy + ny * lim
            vn = b.vx * nx + b.vy * ny
            if vn < 0:
                b.vx -= (1 + e) * vn * nx
                b.vy -= (1 + e) * vn * ny
                if tag is not None and tag[0] != "oneway":
                    self._on_hit(b, tag, -vn, nx, ny)

    def _on_hit(self, b, tag, impact, nx, ny):
        kind, i = tag
        if kind == "bumper":
            vn = b.vx * nx + b.vy * ny
            b.vx += (BUMPER_KICK - vn) * nx
            b.vy += (BUMPER_KICK - vn) * ny
            if self.bumper_flash[i] < 4:
                self._add(BUMPER_PTS)
                self.bumper_flash[i] = 6
                self._bump(0.45)
                self._sparks(b.x - nx * R, b.y - ny * R, BUMPER_FLASH)
        elif kind == "sling":
            if self.sling_cd[i] == 0 and impact > 0.3:
                kx, ky = SLING_NORMALS[i]
                b.vx += kx * SLING_KICK
                b.vy += ky * SLING_KICK
                self.sling_cd[i] = 5
                self.sling_flash[i] = 5
                self._add(SLING_PTS)
                self._bump(0.35)
                self._sparks(b.x, b.y, RUBBER, n=3)
        elif kind == "target":
            if ny > 0 and impact > 0.4:
                self.targets_up[i] = False
                self._add(TARGET_PTS)
                self.bonus_units += 2
                self._bump(0.3)
                self._sparks(TARGET_XS[i], TARGET_Y, TARGET_ON, n=5)
                if not any(self.targets_up):
                    self._add(TARGETS_DONE_PTS)
                    self.target_reset = FPS * 2
                    if not self.multiball:
                        self.lock_lit = True
                        self._show("LOCK LIT", LOCK_ON)

    def _collide_balls(self):
        field = self.field_balls()
        for i in range(len(field)):
            a = field[i]
            for b in field[i + 1:]:
                dx, dy = b.x - a.x, b.y - a.y
                d2 = dx * dx + dy * dy
                if d2 >= 4 * R * R or d2 < 1e-9:
                    continue
                d = math.sqrt(d2)
                nx, ny = dx / d, dy / d
                push = (2 * R - d) / 2
                a.x -= nx * push
                a.y -= ny * push
                b.x += nx * push
                b.y += ny * push
                vn = (b.vx - a.vx) * nx + (b.vy - a.vy) * ny
                if vn < 0:
                    j = -(1 + BALL_E) * vn / 2
                    a.vx -= j * nx
                    a.vy -= j * ny
                    b.vx += j * nx
                    b.vy += j * ny

    def _sensors(self, b, py):
        lane = None
        for i, (lx, ly) in enumerate(TOP_LANES):
            if abs(b.x - lx) < 2.5 and abs(b.y - ly) < 3:
                lane = ("top", i)
        for i, (lx, ly) in enumerate(BOTTOM_LANES):
            if abs(b.x - lx) < 2.5 and abs(b.y - ly) < 3:
                lane = ("bottom", i)
        if lane is not None and lane not in b.lanes_inside:
            self._roll_over(b, *lane)
        b.lanes_inside = {lane} if lane is not None else set()

        if b.x < SPINNER_X1 and (py - SPINNER_Y) * (b.y - SPINNER_Y) <= 0 and py != b.y:
            self.spinner_speed = max(self.spinner_speed, min(0.9, abs(b.vy) * 0.15))
            if b.vy < -2.0:
                b.orbit_until = self.tick + ORBIT_WINDOW
        if b.orbit_until > self.tick and b.x > 46 and b.y < 26:
            b.orbit_until = 0
            self.orbits += 1
            self._add(ORBIT_PTS * min(self.orbits, 5))
            self.bonus_units += 3
            self._show("ORBIT %d" % self.orbits, (190, 120, 255))
            self._sparks(b.x, b.y, (190, 120, 255), n=8, speed=2, life=14)

        kx, ky0, ky1 = KICKBACK_ZONE
        if self.kickback and b.x < kx and ky0 < b.y < ky1 and b.vy > 0:
            self.kickback = False
            self.kick_flash = 12
            b.vx, b.vy = 0.3, -KICKBACK_V
            self._bump(0.8)
            self._show("KICKBACK", KICKBACK_ON)
            self._sparks(b.x, b.y, KICKBACK_ON, n=6, speed=2, life=12)

        if b.saucer_cd == 0 and b.speed < 5.0:
            sx, sy = SAUCER
            if (b.x - sx) ** 2 + (b.y - sy) ** 2 < SAUCER_R * SAUCER_R:
                b.state = "held"
                b.held = SAUCER_HOLD
                b.x, b.y, b.vx, b.vy = sx, sy, 0.0, 0.0
                self._bump(0.5)

    def _roll_over(self, b, group, i):
        if group == "top":
            if b.skill and i == self.skill_lane:
                self._add(SKILL_PTS)
                self._show("SKILL SHOT", (120, 255, 120))
            b.skill = False
            if not self.top_lit[i]:
                self.top_lit[i] = True
                self._add(LANE_PTS)
                self.bonus_units += 1
            if all(self.top_lit):
                self.top_lit = [False] * len(TOP_LANES)
                self._add(LANES_DONE_PTS)
                if self.bonus_mult < 5:
                    self.bonus_mult += 1
                    self._show("BONUS %dX" % self.bonus_mult, LANE_ON)
        else:
            if not self.bottom_lit[i]:
                self.bottom_lit[i] = True
                self._add(LANE_PTS // 3)
                self.bonus_units += 1
            if all(self.bottom_lit):
                self.bottom_lit = [False] * len(BOTTOM_LANES)
                self._add(LANES_DONE_PTS)
                if not self.kickback:
                    self.kickback = True
                    self._show("KICKBACK LIT", KICKBACK_ON)

    def _release_saucer(self, b):
        b.saucer_cd = FPS
        live = [x for x in self.balls if x is not b]
        if self.multiball:
            self._add(JACKPOT_PTS)
            self._show("JACKPOT", (255, 255, 120))
            self._sparks(b.x, b.y, (255, 255, 120), n=12, speed=2.5, life=16)
        elif self.lock_lit and self.locked < MULTIBALL_BALLS - 1:
            self.locked += 1
            self.lock_lit = False
            self._raise_targets()
            self._add(LOCK_PTS)
            self.bonus_units += 5
            self._show("BALL %d LOCKED" % self.locked, LOCK_ON)
            self.balls.remove(b)
            if not live:
                self.balls.append(Ball())
            return
        elif self.lock_lit:
            self.locked = 0
            self.lock_lit = False
            self.multiball = True
            self._raise_targets()
            self.autoplunge += MULTIBALL_BALLS - 1
            self.autoplunge_cd = FPS // 2
            self._show("MULTIBALL", (255, 80, 255), FPS * 2)
            self._bump(1.0)
            self._sparks(b.x, b.y, (255, 80, 255), n=12, speed=2.5, life=18)
        else:
            self._add(SAUCER_PTS)
        b.state = "field"
        b.vx, b.vy = -2.4 + self.rng.uniform(-0.4, 0.4), 2.2

    def _physics(self):
        field = self.field_balls()
        prev = [(b.x, b.y) for b in field]
        for b in field:
            b.on_flipper = None
        for _ in range(SUBSTEPS):
            for f in self.flippers.values():
                f.step()
            for k, b in enumerate(field):
                if b.state != "field":
                    continue
                py = b.y
                b.vy += GRAVITY / SUBSTEPS
                b.x += b.vx / SUBSTEPS
                b.y += b.vy / SUBSTEPS
                self._collide_static(b)
                for side, f in self.flippers.items():
                    if f.collide(b):
                        b.on_flipper = side
                if b.x < LANE_X:
                    sp = b.speed
                    if sp > MAX_SPEED:
                        b.vx *= MAX_SPEED / sp
                        b.vy *= MAX_SPEED / sp
                self._sensors(b, py)
            if len(field) > 1:
                self._collide_balls()
        for b, (px, py) in zip(field, prev):
            b.vx *= DRAG
            b.vy *= DRAG
            self._ball_search(b, px, py)

    def _ball_search(self, b, px, py):
        """Free a ball resting somewhere other than a raised flipper."""
        if b.state != "field":
            return
        cradled = b.on_flipper and self.flippers[b.on_flipper].active
        if abs(b.x - px) + abs(b.y - py) < 0.05 and not cradled:
            b.still += 1
            if b.still > FPS * 2:
                b.still = 0
                b.vx += self.rng.choice((-1, 1)) * 1.2
                b.vy -= 1.5
                self.shake = 3
        else:
            b.still = 0

    # --- frame update -------------------------------------------------------------

    def update(self, flip_l=False, flip_r=False):
        self.impact = self._pending_impact
        self._pending_impact = 0.0
        if self.game_over:
            self.over_timer += 1
            self._tick_effects()
            return
        self.tick += 1
        if self.tilt:
            flip_l = flip_r = False
        for side, on in (("L", flip_l), ("R", flip_r)):
            if on and not self.prev_flip[side]:
                self._lane_change(side)
            self.prev_flip[side] = on
            self.flippers[side].active = on

        self._physics()

        for b in self.balls:
            if b.saucer_cd > 0:
                b.saucer_cd -= 1
            if b.state == "field" and b.x > LANE_X and b.y >= DOCK_Y and b.vy > 0:
                b.state = "plunger"
                b.x, b.y, b.vx, b.vy = LANE_BALL_X, DOCK_Y, 0.0, 0.0
                b.orbit_until = 0
                b.lanes_inside = set()
            if b.state == "field" and b.skill and b.y > 70:
                b.skill = False
        for b in [x for x in self.balls if x.state == "held"]:
            b.held -= 1
            if b.held <= 0:
                self._release_saucer(b)

        self._autoplunge()
        self._drains()
        self._timers()
        self._tick_effects()
        self._camera()

    def _lane_change(self, side):
        lit = self.top_lit
        self.top_lit = lit[1:] + lit[:1] if side == "L" else lit[-1:] + lit[:-1]

    def _autoplunge(self):
        if self.autoplunge_cd > 0:
            self.autoplunge_cd -= 1
            return
        if self.autoplunge <= 0:
            return
        lane = self.plunger_ball()
        if lane is None:
            b = Ball()
            b.auto = True
            self.balls.append(b)
            self.autoplunge_cd = FPS // 3
        elif lane.auto:
            self._launch(lane, PLUNGER_MAX * self.rng.uniform(0.9, 1.0))
            self.autoplunge -= 1
            self.autoplunge_cd = FPS

    def _drains(self):
        for b in [x for x in self.balls if x.state == "field" and x.y > DRAIN_Y and x.x < LANE_X]:
            self.balls.remove(b)
            self.drains.append((b.x, b.y))
            self._bump(0.6)
        if self.multiball and len(self.balls) + self.autoplunge <= 1:
            self.multiball = False
            if self.balls:
                self._show("MULTIBALL OVER", LOCK_ON)
        if self.balls or self.autoplunge:
            return
        if self.ball_save > 0 and not self.tilt:
            self._show("BALL SAVED", SHOOT_AGAIN)
            self.balls.append(Ball())
            self.ball_save = 0
            return
        if not self.tilt:
            bonus = self.bonus_units * 100 * self.bonus_mult
            if bonus:
                self.score += bonus
                self._show("BONUS %d" % bonus, SCORE_COLOR, FPS * 2)
        self.bonus_units = 0
        self.bonus_mult = 1
        self.tilt = False
        self.nudges = 0
        self.balls_left -= 1
        if self.balls_left <= 0:
            self.game_over = True
            self._show(None, SCORE_COLOR, 0)
            return
        self.ball_number += 1
        self._new_ball()

    def _raise_targets(self):
        self.raise_pending = True
        self._try_raise()

    def _try_raise(self):
        # A target must not pop up through a ball sitting on its line.
        clear = R + WALL_HALF + 0.3
        for i, x in enumerate(TARGET_XS):
            if self.targets_up[i]:
                continue
            if all(abs(b.x - x) > TARGET_HALF + clear or abs(b.y - TARGET_Y) > clear + 1.0
                   for b in self.balls if b.state == "field"):
                self.targets_up[i] = True
        self.raise_pending = not all(self.targets_up)

    def _timers(self):
        if self.ball_save > 0 and self.field_balls():
            self.ball_save -= 1
        if self.raise_pending:
            self._try_raise()
        if self.target_reset > 0:
            self.target_reset -= 1
            if self.target_reset == 0:
                self._raise_targets()
        if self.nudge_timer > 0:
            self.nudge_timer -= 1
            if self.nudge_timer == 0 and self.nudges > 0 and not self.tilt:
                self.nudges -= 1
                self.nudge_timer = NUDGE_DECAY if self.nudges else 0
        for arr in (self.bumper_flash, self.sling_flash, self.sling_cd):
            for i, v in enumerate(arr):
                if v > 0:
                    arr[i] = v - 1
        if self.kick_flash > 0:
            self.kick_flash -= 1
        if self.spinner_speed > 0:
            before = int(self.spinner_angle / math.pi)
            self.spinner_angle += self.spinner_speed
            if int(self.spinner_angle / math.pi) != before:
                self._add(SPINNER_PTS)
            self.spinner_speed *= 0.95
            if self.spinner_speed < 0.03:
                self.spinner_speed = 0.0

    def _tick_effects(self):
        if self.banner_timer > 0:
            self.banner_timer -= 1
        if self.shake > 0:
            self.shake -= 1
        self.particles = [p for p in self.particles if p.update()]

    def _camera(self):
        live = [b for b in self.balls if b.state != "held"]
        if not live:
            return
        b = max(live, key=lambda x: x.y)
        look = max(-12.0, min(12.0, b.vy * 3.0))
        target = b.y + look - VIEW * 0.55
        target = max(0.0, min(PF_H - VIEW, target))
        self.cam_y += (target - self.cam_y) * 0.22
        lo, hi = b.y - VIEW + 8, b.y - 10   # keep the ball on screen, below the HUD
        self.cam_y = max(lo, min(hi, self.cam_y))
        self.cam_y = float(max(0.0, min(PF_H - VIEW, self.cam_y)))

    # --- rendering ------------------------------------------------------------------

    def draw(self):
        return render(self)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def _blend(px, x, y, color, a, w=PF_W, h=VIEW):
    if 0 <= x < w and 0 <= y < h and a > 0:
        if a >= 1:
            px[x, y] = color
            return
        r, g, b = px[x, y]
        px[x, y] = (int(r + (color[0] - r) * a), int(g + (color[1] - g) * a),
                    int(b + (color[2] - b) * a))


def _capsule(px, x1, y1, r1, x2, y2, r2, color, h=VIEW):
    """Anti-aliased tapered capsule (a disc when both ends coincide)."""
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    rmax = max(r1, r2) + 1
    for iy in range(int(math.floor(min(y1, y2) - rmax)), int(math.ceil(max(y1, y2) + rmax)) + 1):
        if not 0 <= iy < h:
            continue
        for ix in range(int(math.floor(min(x1, x2) - rmax)), int(math.ceil(max(x1, x2) + rmax)) + 1):
            cx, cy = ix + 0.5, iy + 0.5
            t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((cx - x1) * dx + (cy - y1) * dy) / l2))
            dist = math.hypot(cx - (x1 + t * dx), cy - (y1 + t * dy)) - (r1 + (r2 - r1) * t)
            _blend(px, ix, iy, color, 0.5 - dist, h=h)


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _dim(c, f):
    return tuple(int(v * f) for v in c)


def _render_static():
    img = Image.new("RGB", (PF_W, PF_H))
    d = ImageDraw.Draw(img)
    for y in range(PF_H):
        d.line([(0, y), (PF_W - 1, y)], fill=_lerp(BG_TOP, BG_BOTTOM, y / PF_H))
    px = img.load()
    # Arrow inserts pointing at the shots
    for x0, y0, col in ((5, 76, LOCK_ON), (29, 98, TARGET_ON), (48, 74, LOCK_ON), (29, 124, LANE_ON)):
        for k in range(4):
            d.line([(x0 - k, y0 + k), (x0 + k, y0 + k)], fill=_dim(col, 0.18))
    d.ellipse([SAUCER[0] - 3, SAUCER[1] - 3, SAUCER[0] + 3, SAUCER[1] + 3], fill=SAUCER_COLOR)
    d.ellipse([SAUCER[0] - 1.5, SAUCER[1] - 1.5, SAUCER[0] + 1.5, SAUCER[1] + 1.5], fill=(10, 6, 16))
    for c in COLLIDERS:
        if c[0] == SEG:
            tag = c[6]
            if tag is not None and tag[0] == "target":
                continue
            col = RUBBER if (tag is not None and tag[0] == "sling") else WALL
            d.line([(c[1], c[2]), (c[3], c[4])], fill=col)
    for x, y, r in POSTS:
        _capsule(px, x, y, r, x, y, r, (200, 40, 40), h=PF_H)
        _capsule(px, x, y, r - 0.8, x, y, r - 0.8, (240, 90, 80), h=PF_H)
    d.line([(1, ARCH_C[1]), (1, PF_H)], fill=WALL_HI)
    d.rectangle([(LANE_X + 1, DOCK_Y + 3), (61, PF_H - 1)], fill=APRON)
    # Apron under the flippers
    d.polygon([(2, PF_H - 1), (2, 172), (16, 182), (42, 182), (56, 172), (56, PF_H - 1)], fill=APRON)
    d.line([(16, 182), (42, 182)], fill=WALL)
    return img


_STATIC = None


def _static():
    global _STATIC
    if _STATIC is None:
        _STATIC = _render_static()
    return _STATIC


def _digits(px, text, x, y, color):
    for ch in text:
        rows = DIGITS.get(ch)
        if rows is not None:
            for ri, bits in enumerate(rows):
                for ci in range(3):
                    if bits & (1 << (2 - ci)):
                        _blend(px, x + ci, y + ri, color, 1)
        x += 4
    return x


def _lamp(px, x, y, on, color, oy, blink=False, tick=0):
    if blink and (tick // 5) % 2:
        on = False
    c = color if on else _dim(color, 0.22)
    _capsule(px, x, y + oy, 1.0, x, y + oy, 1.0, c)


def render(game):
    cam = int(round(game.cam_y))
    if game.shake:
        cam += (1 if game.shake % 2 else -1)
    cam = max(0, min(PF_H - VIEW, cam))
    img = _static().crop((0, cam, PF_W, cam + VIEW))
    px = img.load()
    d = ImageDraw.Draw(img)
    oy = -cam
    t = game.tick

    for i, (x, y) in enumerate(TOP_LANES):
        _lamp(px, x, y + 7, game.top_lit[i], LANE_ON, oy,
              blink=any(b.skill for b in game.balls if b.state != "held") and i == game.skill_lane, tick=t)
    for i, (x, y) in enumerate(BOTTOM_LANES):
        _lamp(px, x, y + 6, game.bottom_lit[i], LANE_ON, oy)
    _lamp(px, 3.5, 166, game.kickback, KICKBACK_ON, oy, blink=game.kick_flash > 0, tick=t)
    _lamp(px, SAUCER[0], SAUCER[1] + 9, game.lock_lit or game.multiball, LOCK_ON, oy,
          blink=game.lock_lit, tick=t)
    for k in range(2):
        _lamp(px, SAUCER[0] - 3 + k * 6, SAUCER[1] + 13, game.locked > k, LOCK_ON, oy)
    for k in range(4):
        _lamp(px, 23 + k * 4, 132, game.bonus_mult >= k + 2, SCORE_COLOR, oy)
    _lamp(px, 29, 163, game.ball_save > 0, SHOOT_AGAIN, oy, blink=game.ball_save < FPS * 2, tick=t)
    for k in range(min(game.orbits, 5)):
        _lamp(px, 5, 66 + k * 3, True, (190, 120, 255), oy)

    for i, x in enumerate(TARGET_XS):
        col = TARGET_ON if game.targets_up[i] else TARGET_OFF
        x0, x1 = x - TARGET_HALF, x + TARGET_HALF
        d.line([(x0, _target_y(x0) + oy), (x1, _target_y(x1) + oy)], fill=col)
        if game.targets_up[i]:
            d.line([(x0 + 1, _target_y(x0) + oy + 1), (x1 - 1, _target_y(x1) + oy + 1)],
                   fill=_dim(col, 0.45))

    for i, (x, y, r) in enumerate(BUMPERS):
        if not -6 < y + oy < VIEW + 6:
            continue
        flash = game.bumper_flash[i] > 0
        _capsule(px, x, y + oy, r, x, y + oy, r, BUMPER_FLASH if flash else _dim(BUMPER_CAPS[i], 0.55))
        _capsule(px, x, y + oy, r - 1.3, x, y + oy, r - 1.3, BUMPER_FLASH if flash else BUMPER_CAPS[i])
        _blend(px, int(x - 1), int(y + oy - 1), (255, 255, 255), 0.7)

    for i, (a, _, c) in enumerate(SLINGS):
        if game.sling_flash[i]:
            d.line([(a[0], a[1] + oy), (c[0], c[1] + oy)], fill=(255, 255, 150))

    w = abs(math.cos(game.spinner_angle)) * 3.5
    cx = (1 + SPINNER_X1) / 2
    d.line([(cx - w, SPINNER_Y + oy), (cx + w, SPINNER_Y + oy)], fill=SPINNER_COLOR)
    d.point([(cx - 3.5, SPINNER_Y + oy), (cx + 3.5, SPINNER_Y + oy)], fill=WALL)

    pb = game.plunger_ball()
    spring_top = DOCK_Y + R + 1 + (game.plunger_power / PLUNGER_MAX) * 3
    for yy in range(int(spring_top), PF_H - 1):
        if (yy - int(spring_top)) % 2 == 0:
            _blend(px, LANE_X + 1, yy + oy, (200, 160, 80), 1)
            _blend(px, LANE_X + 4, yy + oy, (200, 160, 80), 1)
    d.line([(LANE_X + 1, spring_top + oy), (LANE_X + 4, spring_top + oy)], fill=(230, 200, 120))
    if pb is not None and game.plunger_power > 0:
        frac = game.plunger_power / PLUNGER_MAX
        top = int(DOCK_Y - 2 - frac * 20)
        for yy in range(top, int(DOCK_Y) - 2):
            _blend(px, LANE_X + 2, yy + oy, _lerp((60, 200, 60), (255, 40, 40), frac), 0.8)

    for f in game.flippers.values():
        tx, ty = f.tip()
        col = FLIPPER if not game.tilt else (90, 90, 100)
        _capsule(px, f.px, f.py + oy, FLIP_R0, tx, ty + oy, FLIP_R1, FLIPPER_RUBBER)
        _capsule(px, f.px, f.py + oy, FLIP_R0 - 0.6, tx, ty + oy, FLIP_R1 - 0.5, col)

    for b in game.balls:
        if b.state == "held" and (b.held // 3) % 2:
            continue
        _capsule(px, b.x, b.y + oy, R, b.x, b.y + oy, R, BALL_COLOR)
        _blend(px, int(b.x - 0.5), int(b.y + oy - 0.5), BALL_SHINE, 0.9)

    for p in game.particles:
        _blend(px, int(p.x), int(p.y + oy), p.color, min(1.0, p.life / 6))

    _hud(game, img, px, d)
    return img


def _hud(game, img, px, d):
    for y in range(7):
        for x in range(PF_W):
            r, g, b = px[x, y]
            px[x, y] = (r // 4, g // 4, b // 4)
    _digits(px, str(game.score), 1, 1, SCORE_COLOR)
    x = PF_W - 2
    for k in range(max(0, game.balls_left)):
        _blend(px, x, 3, BALL_COLOR, 1)
        _blend(px, x - 1, 3, BALL_COLOR, 0.6)
        x -= 4
    if game.multiball:
        _digits(px, str(len(game.field_balls())), x - 3, 1, LOCK_ON)

    if game.game_over:
        for y in range(VIEW):
            for x in range(PF_W):
                r, g, b = px[x, y]
                px[x, y] = (r // 3, g // 3, b // 3)
        _center(d, "GAME", 16, (255, 80, 80))
        _center(d, "OVER", 25, (255, 80, 80))
        _center(d, str(game.score), 38, SCORE_COLOR)
        hi = getattr(game, "high_score", 0)
        if hi:
            _center(d, "HI %d" % hi, 50, (140, 140, 170))
    elif game.banner and game.banner_timer > 0:
        text = game.banner
        if _text_width(text) > PF_W - 2 and " " in text:
            lines = text.split(" ", 1)
        else:
            lines = [text]
        h = 9 * len(lines) + 2
        y0 = 26 - h // 2
        d.rectangle([(0, y0), (PF_W - 1, y0 + h)], fill=(0, 0, 0))
        if (game.banner_timer // 4) % 4 != 0 or game.banner_timer > FPS:
            for k, line in enumerate(lines):
                _center(d, line, y0 + 2 + 9 * k, game.banner_color)


def _center(d, text, y, color):
    _draw_text(d, text, max(0, (PF_W - _text_width(text)) // 2), y, color)


# ---------------------------------------------------------------------------
# Demo autopilot
# ---------------------------------------------------------------------------

AIM_WAITS = range(2, 20)


def _cradled_game(side):
    g = PinballGame(random.Random(0))
    f = g.flippers[side]
    b = Ball(f.px + (6 if side == "L" else -6), f.py - 12, state="field")
    g.balls = [b]
    for _ in range(FPS * 2):
        g.update(side == "L", side == "R")
    return g


def _shot_outcome(g, side, wait):
    for _ in range(wait):
        g.update()
    for i in range(FPS * 3):
        g.update(side == "L" and i < 8, side == "R" and i < 8)
        if g.orbits:
            return "orbit"
        if not all(g.targets_up):
            return "target"
        if any(b.state == "held" for b in g.balls):
            return "saucer"
        if any(g.top_lit):
            return "lane"
        if not g.balls:
            return "drain"
    return None


def _plunge_lane(frac):
    g = PinballGame(random.Random(0))
    g.release_plunger(PLUNGER_MAX * frac)
    for _ in range(FPS * 6):
        g.update()
        if any(g.top_lit):
            return g.top_lit.index(True)
    return None


_AIM = None


def aim_table():
    """Shots the autopilot can make, found by playing them on this table.

    Maps each flipper to {goal: [release frames]} for a ball cradled on it,
    and "plunge" to {top lane: [power fractions]}. Measuring the shots rather
    than hard-coding them keeps the demo aiming true when the layout changes.
    """
    global _AIM
    if _AIM is None:
        import copy
        table = {}
        for side in "LR":
            base = _cradled_game(side)
            goals = {}
            for w in AIM_WAITS:
                outcome = _shot_outcome(copy.deepcopy(base), side, w)
                if outcome and outcome != "drain":
                    goals.setdefault(outcome, []).append(w)
            table[side] = goals
        lanes = {}
        for pct in range(84, 101):
            lane = _plunge_lane(pct / 100)
            if lane is not None:
                lanes.setdefault(lane, []).append(pct / 100)
        table["plunge"] = lanes
        _AIM = table
    return _AIM


class _Side:
    def __init__(self):
        self.mode = "idle"
        self.timer = 0
        self.lead = 1
        self.settle = 0
        self.ball = None
        self.roll_frac = 0.6


class Autopilot:
    """Plays like a person: timed flips, catches, cradles and aimed shots."""

    MISS_CHANCE = 0.1

    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.aim = aim_table()
        self.sides = {"L": _Side(), "R": _Side()}
        self.plunge_wait = None
        self.plunge_target = 0.0
        self.nudged_ball = None

    @staticmethod
    def _along(side, b):
        """Ball position along the flipper from its pivot, in px."""
        px = FLIP_L_PIVOT[0] if side == "L" else FLIP_R_PIVOT[0]
        return (b.x - px) if side == "L" else (px - b.x)

    @staticmethod
    def _contact_y(along):
        return FLIP_L_PIVOT[1] + max(0.0, along) * math.tan(FLIP_REST) - FLIP_R0 - R

    def _plunger(self, game):
        pb = game.plunger_ball()
        if pb is None or pb.auto:
            self.plunge_wait = None
            return
        if self.plunge_wait is None:
            self.plunge_wait = self.rng.randint(FPS // 2, FPS + FPS // 2)
            powers = self.aim["plunge"].get(game.skill_lane)
            if powers and self.rng.random() < 0.6:
                frac = self.rng.choice(powers)
            else:
                frac = self.rng.uniform(0.86, 1.0)
            self.plunge_target = PLUNGER_MAX * frac
        self.plunge_wait -= 1
        if game.plunger_power < self.plunge_target:
            game.charge_plunger()
            game.plunger_power = min(game.plunger_power, self.plunge_target)
        elif self.plunge_wait <= 0:
            game.release_plunger()
            self.plunge_wait = None

    def control(self, game):
        """Return (left, right) flipper states for this frame."""
        self._plunger(game)
        field = game.field_balls()
        flips = [self._side(game, side, st, field) for side, st in self.sides.items()]
        self._maybe_nudge(game, field)
        return flips[0], flips[1]

    def _goal(self, game):
        if game.multiball or game.lock_lit:
            return "saucer"
        if self.rng.random() < 0.35:
            return "orbit"
        return self.rng.choice(("target", "target", "lane"))

    def _release_frames(self, game, side):
        options = self.aim[side].get(self._goal(game))
        if options and self.rng.random() < 0.8:
            return self.rng.choice(options)
        return self.rng.choice(AIM_WAITS)

    def _side(self, game, side, st, field):
        if st.mode == "shot":
            st.timer -= 1
            if st.timer <= 0:
                st.mode, st.timer = "cool", 4
            return True
        if st.mode == "drop":
            st.timer -= 1
            if st.timer <= 0:
                st.mode, st.timer = "shot", 8
                return True
            return False
        if st.mode == "cool":
            st.timer -= 1
            if st.timer <= 0:
                st.mode = "idle"
            return False
        if st.mode in ("catch", "aim"):
            return self._cradle(game, side, st, field)
        return self._watch(game, side, st, field)

    def _cradle(self, game, side, st, field):
        b = st.ball
        if b not in field or b.y < ZONE_TOP:
            st.mode = "idle"
            return False
        st.timer -= 1
        if st.mode == "catch":
            st.settle = st.settle + 1 if (b.on_flipper == side and b.speed < 0.25) else 0
            if st.settle > 8:
                st.mode, st.timer = "aim", self.rng.randint(10, 40)
            elif st.timer <= 0:
                st.mode, st.timer = "shot", 8
        elif st.timer <= 0:
            st.mode, st.timer = "drop", self._release_frames(game, side)
            return False
        return True

    def _watch(self, game, side, st, field):
        best = None
        for b in field:
            along = self._along(side, b)
            if not -2.0 <= along <= FLIP_LEN + 1.5 or not ZONE_TOP < b.y < FLIP_L_PIVOT[1] + 6:
                continue
            if b.on_flipper == side:
                # Rolling down the lowered flipper: fire before it leaves the tip
                if along > FLIP_LEN * st.roll_frac:
                    best = (0.0, b)
                continue
            if b.vy <= 0.2:
                continue
            frames = (self._contact_y(along) - b.y) / b.vy
            if best is None or frames < best[0]:
                best = (frames, b)
        if best is None:
            st.lead = self.rng.choice((0, 1, 1, 2))
            st.roll_frac = self.rng.uniform(0.35, 0.8)
            return False
        frames, b = best
        if frames > st.lead + 1:
            return False
        st.ball = b
        if self.rng.random() < self.MISS_CHANCE:
            st.mode, st.timer = "cool", FPS // 2
        elif b.speed < 4.5 and b.on_flipper is None and self.rng.random() < 0.5:
            st.mode, st.timer, st.settle = "catch", FPS * 3, 0
        else:
            st.mode, st.timer = "shot", 8
        return st.mode != "cool"

    def _maybe_nudge(self, game, field):
        for b in field:
            if b is self.nudged_ball or game.nudges > 0:
                continue
            if 126 < b.y < 142 and b.vy > 0 and (b.x < OUTLANE_L + 1 or OUTLANE_R - 1 < b.x < LANE_X):
                if self.rng.random() < 0.3:
                    game.nudge(1 if b.x < PF_W / 2 else -1, -0.4)
                self.nudged_ball = b


ZONE_TOP = FLIP_L_PIVOT[1] - 34


# ---------------------------------------------------------------------------
# Loops
# ---------------------------------------------------------------------------

def _pace(start):
    rest = 1.0 / FPS - (time.monotonic() - start)
    return rest <= 0 or interruptible_sleep(rest)


_session = None


def _run_demo(matrix, duration):
    global _session
    if _session is None:
        _session = {"game": PinballGame(), "pilot": Autopilot(), "hi": 0}
    s = _session
    deadline = time.time() + duration
    while time.time() < deadline and not should_stop():
        start = time.monotonic()
        game = s["game"]
        if game.game_over:
            s["hi"] = max(s["hi"], game.score)
            game.high_score = s["hi"]
            if game.over_timer >= GAME_OVER_FRAMES:
                s["game"], s["pilot"] = PinballGame(), Autopilot()
                continue
            game.update()
        else:
            game.update(*s["pilot"].control(game))
        matrix.SetImage(game.draw())
        if not _pace(start):
            break


def _run_interactive(matrix, controller):
    from src.display._pause import game_should_exit
    from src.input.controller import Button, EventType

    game = PinballGame()
    game._show("PINBALL", FLIPPER, FPS * 2)
    a_held = False
    while not should_stop():
        start = time.monotonic()
        events = controller.poll_events()
        if game_should_exit(matrix, controller):
            return
        fl = controller.is_pressed(Button.LEFT)
        fr = controller.is_pressed(Button.RIGHT)
        for ev in events:
            if ev.type is EventType.PRESSED:
                if ev.button is Button.A:
                    a_held = True
                elif ev.button is Button.B:
                    game.nudge(-1, 0)
                elif ev.button is Button.UP:
                    game.nudge(0, -1)
                elif ev.button is Button.LEFT:
                    fl = True
                elif ev.button is Button.RIGHT:
                    fr = True
            elif ev.type is EventType.RELEASED and ev.button is Button.A:
                a_held = False
                game.release_plunger()
        if a_held:
            game.charge_plunger()
        game.update(fl, fr)
        if game.impact > 0:
            safe_rumble(controller, game.impact, 80)
        matrix.SetImage(game.draw())
        if game.game_over and game.over_timer >= GAME_OVER_FRAMES * 2 // 3:
            return
        if not _pace(start):
            return


def run(matrix, duration=60, controller=None):
    """Run pinball: an autopilot demo, or a playable game with a controller."""
    try:
        if controller is None:
            _run_demo(matrix, duration)
        else:
            _run_interactive(matrix, controller)
    except Exception as e:
        logger.error("Error in pinball: %s", e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:
            pass
