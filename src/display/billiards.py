"""
Billiards -- two AI players play 8-ball on a 2:1 table.

Layout (64x64):
  Rows 0-11:  scoreboard -- player names, their group (solids/stripes), games won
  Rows 14-49: table -- wood rails with sights, six pockets, felt under a lamp
  Rows 51-53: tray of potted balls
  Rows 56-62: status line (BREAK, SCRATCH, P1 WINS, ...)

Simulation (``Table``) and rules (``Game``) never draw, so they can be
stepped headlessly in tests; ``_render`` turns a ``Game`` into a frame.
Physics runs at a fixed 30 FPS with sub-steps so speed does not depend on
the host CPU. The AI aims with the ghost-ball method, then simulates its best
few candidates at several speeds to pick one that pots a ball and leaves the
cue ball well placed (or plays safe when nothing pots).
"""

import bisect
import logging
import math
import random
import time

from PIL import Image, ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display._shared import interruptible_sleep, should_stop

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 64, 64
FPS = 30
SUBSTEPS = 6                 # keeps per-substep travel under 1px at break speed

# Cloth (playing surface) bounds in continuous coordinates
X0, X1 = 4.0, 60.0
Y0, Y1 = 18.0, 46.0
MID_X = (X0 + X1) / 2
MID_Y = (Y0 + Y1) / 2
R = 1.5                      # ball radius; balls draw as 3x3
HEAD_X = X0 + (X1 - X0) / 4  # head spot / head string
FOOT_X = X0 + (X1 - X0) * 3 / 4

BALL_E = 0.94                # ball-ball restitution
CUSHION_E = 0.78
DRAG = 0.994                 # per frame
DECEL = 0.012                # rolling resistance, px/frame^2
STOP_SPEED = 0.03
MAX_SPEED = 3.6
BREAK_SPEED = 5.5

CORNER_MOUTH, SIDE_MOUTH = 3.5, 2.6
POCKETS = (
    (X0 - 0.5, Y0 - 0.5, 2.8), (X1 + 0.5, Y0 - 0.5, 2.8),
    (X0 - 0.5, Y1 + 0.5, 2.8), (X1 + 0.5, Y1 + 0.5, 2.8),
    (MID_X, Y0 - 1.0, 2.3), (MID_X, Y1 + 1.0, 2.3),
)
# Points the AI sends object balls toward (just inside each mouth)
AIM_POINTS = (
    (X0 + 0.6, Y0 + 0.6), (X1 - 0.6, Y0 + 0.6),
    (X0 + 0.6, Y1 - 0.6), (X1 - 0.6, Y1 - 0.6),
    (MID_X, Y0 + 0.2), (MID_X, Y1 - 0.2),
)
# Direction a ball must be travelling to drop into each pocket
POCKET_DIRS = (
    (-0.7071, -0.7071), (0.7071, -0.7071), (-0.7071, 0.7071), (0.7071, 0.7071),
    (0.0, -1.0), (0.0, 1.0),
)

MAX_SHOTS_PER_GAME = 160
GAME_OVER_FRAMES = 90
AIM_FRAMES = 30

# Colors
FELT = (12, 82, 34)
FELT_EDGE = (8, 58, 24)
CUSHION = (6, 46, 18)
WOOD = (96, 52, 18)
WOOD_LIGHT = (140, 82, 32)
WOOD_DARK = (60, 30, 10)
SIGHT = (225, 215, 170)
POCKET = (2, 4, 2)
POCKET_RIM = (40, 28, 14)
SHADOW = (4, 34, 12)
HUD_DIM = (80, 80, 90)
STICK_TIP = (110, 170, 230)
STICK_FERRULE = (235, 235, 225)
STICK_SHAFT = (205, 165, 95)
STICK_BUTT = (90, 40, 20)

BALL_COLORS = {
    0: (235, 235, 230), 1: (240, 200, 20), 2: (30, 70, 220), 3: (220, 30, 30),
    4: (130, 40, 170), 5: (240, 110, 20), 6: (20, 150, 60), 7: (130, 30, 40),
    8: (26, 26, 30),
}
for _n in range(9, 16):
    BALL_COLORS[_n] = BALL_COLORS[_n - 8]

SOLIDS, STRIPES = "solids", "stripes"


def group_of(ball_id):
    if 1 <= ball_id <= 7:
        return SOLIDS
    if 9 <= ball_id <= 15:
        return STRIPES
    return None


def _scale(c, f):
    return tuple(max(0, min(255, int(ch * f))) for ch in c)


def _roll_distance(v):
    """Distance a ball starting at speed ``v`` (px/frame) rolls before stopping."""
    d = 0.0
    while v > STOP_SPEED:
        d += v
        v = v * DRAG - DECEL
    return d


_SPEED_TABLE = [i * 0.02 for i in range(int(BREAK_SPEED / 0.02) + 1)]
_DIST_TABLE = [_roll_distance(v) for v in _SPEED_TABLE]


def speed_for_distance(d):
    """Smallest starting speed that rolls at least ``d`` pixels."""
    i = bisect.bisect_left(_DIST_TABLE, d)
    return _SPEED_TABLE[min(i, len(_SPEED_TABLE) - 1)]


def _seg_point_dist(ax, ay, bx, by, px, py):
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(ax + dx * t - px, ay + dy * t - py)


# ---------------------------------------------------------------------------
# Physics
# ---------------------------------------------------------------------------
class Ball:
    __slots__ = ("id", "x", "y", "vx", "vy", "potted")

    def __init__(self, ball_id, x, y):
        self.id = ball_id
        self.x, self.y = float(x), float(y)
        self.vx = self.vy = 0.0
        self.potted = False

    def speed(self):
        return math.hypot(self.vx, self.vy)


class Table:
    """Balls on the cloth plus the events of the shot in progress."""

    def __init__(self, balls=None):
        self.balls = balls or []
        self.reset_events()

    def clone(self):
        copy = Table()
        for b in self.balls:
            nb = Ball(b.id, b.x, b.y)
            nb.vx, nb.vy, nb.potted = b.vx, b.vy, b.potted
            copy.balls.append(nb)
        return copy

    def reset_events(self):
        self.first_contact = None
        self.potted = []          # (ball_id, pocket_index) in order
        self.rail_hits = 0

    @property
    def cue(self):
        return self.balls[0]

    def active(self, include_cue=True):
        return [b for b in self.balls if not b.potted and (include_cue or b.id != 0)]

    def remaining(self, ids):
        return [b for b in self.balls if b.id in ids and not b.potted]

    def moving(self):
        return any(not b.potted and (b.vx or b.vy) for b in self.balls)

    def is_free(self, x, y, ignore=None, gap=0.2):
        if not (X0 + R <= x <= X1 - R and Y0 + R <= y <= Y1 - R):
            return False
        return all(b is ignore or b.potted or math.hypot(b.x - x, b.y - y) >= 2 * R + gap
                   for b in self.balls)

    def free_spot(self, x, y, ignore=None):
        """Nearest free point to (x, y), searching outward to the left first."""
        for step in range(0, 60):
            for dx, dy in ((-step * 0.5, 0), (step * 0.5, 0), (0, step * 0.5), (0, -step * 0.5)):
                if self.is_free(x + dx, y + dy, ignore):
                    return x + dx, y + dy
        return x, y

    def shoot(self, angle, speed):
        self.reset_events()
        self.cue.vx = math.cos(angle) * speed
        self.cue.vy = math.sin(angle) * speed

    # -- stepping -------------------------------------------------------------
    def step(self):
        """Advance one frame. Returns True while anything is still moving."""
        live = self.active()
        h = 1.0 / SUBSTEPS
        for _ in range(SUBSTEPS):
            for b in live:
                if b.vx or b.vy:
                    b.x += b.vx * h
                    b.y += b.vy * h
            for i, a in enumerate(live):
                for b in live[i + 1:]:
                    if (a.vx or a.vy or b.vx or b.vy) and not (a.potted or b.potted):
                        self._collide(a, b)
            for b in live:
                if not b.potted and (b.vx or b.vy):
                    self._cushions(b)
                    self._pockets(b)
            live = [b for b in live if not b.potted]
        for b in live:
            s = b.speed()
            if s:
                ns = s * DRAG - DECEL
                if ns <= STOP_SPEED:
                    b.vx = b.vy = 0.0
                else:
                    b.vx *= ns / s
                    b.vy *= ns / s
        return self.moving()

    def settle(self, max_frames=900):
        frames = 0
        while self.step() and frames < max_frames:
            frames += 1
        return frames

    def _collide(self, a, b):
        dx, dy = b.x - a.x, b.y - a.y
        d2 = dx * dx + dy * dy
        if d2 >= (2 * R) ** 2 or d2 == 0:
            return
        d = math.sqrt(d2)
        nx, ny = dx / d, dy / d
        rel = (a.vx - b.vx) * nx + (a.vy - b.vy) * ny
        overlap = 2 * R - d
        a.x -= nx * overlap / 2
        a.y -= ny * overlap / 2
        b.x += nx * overlap / 2
        b.y += ny * overlap / 2
        if rel <= 0:
            return
        j = rel * (1 + BALL_E) / 2
        a.vx -= j * nx
        a.vy -= j * ny
        b.vx += j * nx
        b.vy += j * ny
        if self.first_contact is None and 0 in (a.id, b.id):
            self.first_contact = b.id if a.id == 0 else a.id

    @staticmethod
    def _in_mouth(along, lo, hi):
        if along < lo + CORNER_MOUTH or along > hi - CORNER_MOUTH:
            return True
        return lo == X0 and abs(along - MID_X) < SIDE_MOUTH

    def _cushions(self, b):
        for axis, lo, hi in (("x", X0, X1), ("y", Y0, Y1)):
            pos = b.x if axis == "x" else b.y
            along = b.y if axis == "x" else b.x
            a_lo, a_hi = (Y0, Y1) if axis == "x" else (X0, X1)
            if self._in_mouth(along, a_lo, a_hi):
                continue
            limit_lo, limit_hi = lo + R, hi - R
            v = b.vx if axis == "x" else b.vy
            if pos < limit_lo and v < 0 or pos > limit_hi and v > 0:
                pos = limit_lo if pos < limit_lo else limit_hi
                if axis == "x":
                    b.x, b.vx, b.vy = pos, -b.vx * CUSHION_E, b.vy * 0.95
                else:
                    b.y, b.vy, b.vx = pos, -b.vy * CUSHION_E, b.vx * 0.95
                self.rail_hits += 1

    def _pockets(self, b):
        # No cushion in a mouth, so a centre past the rail line has nothing under it
        off_cloth = not (X0 <= b.x <= X1 and Y0 <= b.y <= Y1)
        dists = [math.hypot(b.x - px, b.y - py) for px, py, _ in POCKETS]
        i = min(range(len(POCKETS)), key=dists.__getitem__)
        if off_cloth or dists[i] < POCKETS[i][2]:
            b.potted = True
            b.vx = b.vy = 0.0
            b.x, b.y = POCKETS[i][0], POCKETS[i][1]
            self.potted.append((b.id, i))


def rack(rng):
    """Standard 8-ball rack: 8 in the middle, a solid and a stripe in the back corners."""
    others = [n for n in range(1, 16) if n != 8]
    rng.shuffle(others)
    solid = next(n for n in others if n < 8)
    stripe = next(n for n in others if n > 8)
    others.remove(solid)
    others.remove(stripe)
    if rng.random() < 0.5:
        solid, stripe = stripe, solid
    balls = [Ball(0, HEAD_X, MID_Y + rng.uniform(-3, 3))]
    dx = 2 * R * math.cos(math.pi / 6) + 0.03
    for row in range(5):
        for col in range(row + 1):
            x = FOOT_X + row * dx
            y = MID_Y + (col - row / 2.0) * (2 * R + 0.03)
            if (row, col) == (2, 1):
                n = 8
            elif (row, col) == (4, 0):
                n = solid
            elif (row, col) == (4, 4):
                n = stripe
            else:
                n = others.pop()
            balls.append(Ball(n, x, y))
    balls.sort(key=lambda b: b.id)
    return Table(balls)


# ---------------------------------------------------------------------------
# AI
# ---------------------------------------------------------------------------
class Shot:
    __slots__ = ("target", "pocket", "angle", "speed", "score")

    def __init__(self, target, pocket, angle, speed, score):
        self.target, self.pocket = target, pocket
        self.angle, self.speed, self.score = angle, speed, score


def _path_clear(table, ax, ay, bx, by, skip):
    return all(b.potted or b.id in skip or _seg_point_dist(ax, ay, bx, by, b.x, b.y) >= 2 * R
               for b in table.balls)


def ghost_shots(table, target_ids, cue_xy=None):
    """Every makeable direct shot on a legal ball, easiest (lowest score) first."""
    cx, cy = cue_xy or (table.cue.x, table.cue.y)
    shots = []
    for t in table.remaining(target_ids):
        for p, ((ax, ay), (pdx, pdy)) in enumerate(zip(AIM_POINTS, POCKET_DIRS)):
            ox, oy = ax - t.x, ay - t.y
            d_obj = math.hypot(ox, oy)
            if d_obj < 0.5:
                continue
            ux, uy = ox / d_obj, oy / d_obj
            if ux * pdx + uy * pdy < (0.45 if p < 4 else 0.6):
                continue                         # too shallow to drop
            gx, gy = t.x - ux * 2 * R, t.y - uy * 2 * R
            if not (X0 + R - 0.5 <= gx <= X1 - R + 0.5 and Y0 + R - 0.5 <= gy <= Y1 - R + 0.5):
                continue
            kx, ky = gx - cx, gy - cy
            d_cue = math.hypot(kx, ky)
            if d_cue < 0.5:
                continue
            cut = (kx * ux + ky * uy) / d_cue
            if cut < 0.26:                       # thinner than ~75 degrees
                continue
            if not _path_clear(table, cx, cy, gx, gy, (0, t.id)):
                continue
            if not _path_clear(table, t.x, t.y, ax, ay, (0, t.id)):
                continue
            v_obj = speed_for_distance(d_obj + 4)
            v_contact = v_obj / (cut * (1 + BALL_E) / 2)
            v0 = speed_for_distance(_roll_distance(min(v_contact, MAX_SPEED)) + d_cue)
            speed = min(MAX_SPEED, max(0.6, v0 * 1.08))
            score = d_obj + 0.35 * d_cue + 30 * (1 - cut) + (6 if p >= 4 else 0)
            shots.append(Shot(t.id, p, math.atan2(ky, kx), speed, score))
    shots.sort(key=lambda s: s.score)
    return shots


def best_shot_score(table, target_ids, cue_xy=None):
    shots = ghost_shots(table, target_ids, cue_xy)
    return shots[0].score if shots else None


def place_cue_ball(table, target_ids, behind_head=False):
    """Ball in hand: put the cue ball where the easiest shot is."""
    best, best_xy = None, None
    x_hi = HEAD_X if behind_head else X1 - R
    y = Y0 + R + 0.5
    while y <= Y1 - R:
        x = X0 + R + 0.5
        while x <= x_hi:
            if table.is_free(x, y, ignore=table.cue):
                s = best_shot_score(table, target_ids, (x, y))
                if s is not None and (best is None or s < best):
                    best, best_xy = s, (x, y)
            x += 3.0
        y += 3.0
    if best_xy is None:
        best_xy = table.free_spot(HEAD_X, MID_Y, ignore=table.cue)
    table.cue.potted = False
    table.cue.vx = table.cue.vy = 0.0
    table.cue.x, table.cue.y = best_xy


class Planner:
    """Evaluates candidate shots one simulation per ``step`` so the display
    keeps animating while the AI thinks. ``angle`` is the line being considered."""

    SPEED_FACTORS = (0.85, 1.0, 1.35, 1.8)

    def __init__(self, table, targets, next_targets, opp_targets, rng, candidates=4):
        self.table, self.targets = table, targets
        self.next_targets, self.opp_targets = next_targets, opp_targets
        self.rng = rng
        shots = ghost_shots(table, targets)[:candidates]
        self.queue = [(s, min(MAX_SPEED, s.speed * f)) for s in shots for f in self.SPEED_FACTORS]
        self.best = None          # (value, angle, speed)
        self.safety = None
        self.angle = shots[0].angle if shots else self._fallback()[0]
        self.done = not self.queue

    def _fallback(self):
        """No clean pot: roll gently into the nearest legal ball, or kick off a cushion."""
        cue = self.table.cue
        balls = sorted(self.table.remaining(self.targets),
                       key=lambda b: math.hypot(b.x - cue.x, b.y - cue.y))
        for b in balls:
            if _path_clear(self.table, cue.x, cue.y, b.x, b.y, (0, b.id)):
                d = math.hypot(b.x - cue.x, b.y - cue.y)
                return math.atan2(b.y - cue.y, b.x - cue.x), min(MAX_SPEED, speed_for_distance(d + 14))
        rails = ((None, Y0 + R), (None, Y1 - R), (X0 + R, None), (X1 - R, None))
        for b in balls:
            for rx, ry in rails:
                mx = b.x if rx is None else 2 * rx - b.x
                my = b.y if ry is None else 2 * ry - b.y
                if rx is None:
                    t = (ry - cue.y) / (my - cue.y) if my != cue.y else -1
                else:
                    t = (rx - cue.x) / (mx - cue.x) if mx != cue.x else -1
                if not 0 < t < 1:
                    continue
                hx, hy = cue.x + (mx - cue.x) * t, cue.y + (my - cue.y) * t
                if (_path_clear(self.table, cue.x, cue.y, hx, hy, (0,))
                        and _path_clear(self.table, hx, hy, b.x, b.y, (0, b.id))):
                    d = math.hypot(mx - cue.x, my - cue.y)
                    return math.atan2(my - cue.y, mx - cue.x), min(MAX_SPEED, speed_for_distance(d + 18) * 1.2)
        if balls:
            b = balls[0]
            return math.atan2(b.y - cue.y, b.x - cue.x), 2.2
        return 0.0, 1.5

    def step(self):
        if self.done:
            return
        shot, speed = self.queue.pop(0)
        self.angle = shot.angle
        sim = self.table.clone()
        sim.shoot(shot.angle, speed)
        sim.settle()
        potted_ids = [i for i, _ in sim.potted]
        foul = sim.cue.potted or sim.first_contact not in self.targets
        if not foul and 8 in potted_ids and 8 not in self.targets:
            foul = True
        legal_pot = any(i in self.targets for i in potted_ids)
        if not foul and legal_pot:
            nxt = best_shot_score(sim, self.next_targets(potted_ids))
            remaining = sim.remaining(self.next_targets(potted_ids))
            value = 0 if not remaining else (nxt if nxt is not None else 120)
            near_pocket = min(math.hypot(sim.cue.x - px, sim.cue.y - py) for px, py, _ in POCKETS)
            if near_pocket < 6:
                value += 40          # a little aim error would scratch
            if self.best is None or value < self.best[0]:
                self.best = (value, shot.angle, speed)
        elif not foul:
            opp = best_shot_score(sim, self.opp_targets)
            value = -(opp if opp is not None else 200)
            if self.safety is None or value < self.safety[0]:
                self.safety = (value, shot.angle, speed)
        self.done = not self.queue

    def result(self):
        """(angle, speed, intent) where intent is 'pot' or 'safe'."""
        if self.best:
            return self.best[1], self.best[2], "pot"
        if self.safety:
            return self.safety[1], self.safety[2], "safe"
        shots = ghost_shots(self.table, self.targets)
        if shots:
            return shots[0].angle, shots[0].speed, "pot"
        angle, speed = self._fallback()
        return angle, speed, "safe"


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------
class Player:
    def __init__(self, name, color, aim_error, speed_error):
        self.name, self.color = name, color
        self.aim_error, self.speed_error = aim_error, speed_error
        self.group = None
        self.wins = 0


class Game:
    """8-ball between two AI players, advanced one frame per ``step``.

    States: think -> aim -> roll -> (place) -> think ...; over -> new rack.
    """

    def __init__(self, rng=None, players=None):
        self.rng = rng or random.Random()
        self.players = players or [
            Player("P1", (90, 200, 255), aim_error=0.010, speed_error=0.05),
            Player("P2", (255, 160, 60), aim_error=0.014, speed_error=0.07),
        ]
        self.breaker = 0
        self.games = 0
        self.new_rack()

    # -- setup ------------------------------------------------------------------
    def new_rack(self):
        self.table = rack(self.rng)
        for p in self.players:
            p.group = None
        self.current = self.breaker
        self.breaker = 1 - self.breaker
        self.is_break = True
        self.shots = 0
        self.tray = []
        self.sinking = []          # [x, y, ball_id, frames_left]
        self.winner = None
        self.message = "BREAK"
        self.message_color = self.players[self.current].color
        self._begin_turn()

    def _begin_turn(self):
        self.state = "think"
        self.timer = 0
        self.planner = None
        self.shot = None
        if self.is_break:
            cue = self.table.cue
            apex = min(self.table.active(False), key=lambda b: b.x)
            angle = math.atan2(apex.y - cue.y + self.rng.uniform(-0.4, 0.4), apex.x - cue.x)
            self.shot = (angle, BREAK_SPEED, "break")
            self.state = "aim"
        else:
            p = self.current
            self.planner = Planner(self.table, self.targets(p),
                                   lambda potted, p=p: self.targets(p, potted),
                                   self.targets(1 - p), self.rng)

    # -- rule helpers ----------------------------------------------------------------
    def group_ids(self, group):
        return set(range(1, 8)) if group == SOLIDS else set(range(9, 16))

    def targets(self, player_idx, extra_potted=()):
        """Ball ids ``player_idx`` may legally hit first."""
        group = self.players[player_idx].group
        if group is None:
            open_ids = set(range(1, 16)) - {8}
            if extra_potted:
                first = next((i for i in extra_potted if group_of(i)), None)
                if first is not None:
                    open_ids = self.group_ids(group_of(first))
            left = {b.id for b in self.table.remaining(open_ids)} - set(extra_potted)
            return left or {8}
        left = {b.id for b in self.table.remaining(self.group_ids(group))} - set(extra_potted)
        return left or {8}

    @property
    def shooter(self):
        return self.players[self.current]

    # -- frame update -------------------------------------------------------------------
    def step(self):
        self.timer += 1
        self.sinking = [[x, y, n, f - 1] for x, y, n, f in self.sinking if f > 1]
        if self.state == "think":
            self.planner.step()
            if self.planner.done and self.timer >= 6:
                self.shot = self.planner.result()
                self.state, self.timer = "aim", 0
        elif self.state == "aim":
            if self.timer >= AIM_FRAMES:
                self._strike()
        elif self.state == "roll":
            before = len(self.table.potted)
            moving = self.table.step()
            for ball_id, pocket in self.table.potted[before:]:
                px, py, _ = POCKETS[pocket]
                self.sinking.append([px, py, ball_id, 6])
                if ball_id != 0:
                    self.tray.append(ball_id)
            if not moving:
                self._resolve()
        elif self.state == "place":
            if self.timer >= 15:
                self._begin_turn()
        elif self.state == "over":
            if self.timer >= GAME_OVER_FRAMES:
                self.games += 1
                self.new_rack()

    def aim_progress(self):
        return min(1.0, self.timer / AIM_FRAMES) if self.state == "aim" else 0.0

    def aim_angle(self):
        if self.state == "think" and self.planner:
            return self.planner.angle
        return self.shot[0] if self.shot else 0.0

    def _strike(self):
        angle, speed, intent = self.shot
        p = self.shooter
        if intent != "break":
            angle += self.rng.gauss(0, p.aim_error)
            speed *= 1 + self.rng.gauss(0, p.speed_error)
        self.legal_targets = set(range(1, 16)) if self.is_break else self.targets(self.current)
        self.table.shoot(angle, max(0.3, min(MAX_SPEED, speed)))
        self.shots += 1
        self.state, self.timer = "roll", 0

    def _resolve(self):
        t, p = self.table, self.shooter
        potted = [i for i, _ in t.potted]
        object_potted = [i for i in potted if i != 0]
        scratch = t.cue.potted
        no_hit = t.first_contact is None
        wrong_first = not no_hit and t.first_contact not in self.legal_targets
        foul = scratch or no_hit or wrong_first
        on_eight = self.legal_targets == {8}
        was_break = self.is_break
        self.is_break = False

        if 8 in potted:
            if was_break:
                eight = t.balls[8]
                eight.potted = False
                eight.x, eight.y = t.free_spot(FOOT_X, MID_Y, ignore=eight)
                self.tray.remove(8)
            else:
                self._game_over(self.current if on_eight and not foul else 1 - self.current)
                return

        if not was_break and p.group is None and not foul:
            first = next((i for i in object_potted if group_of(i)), None)
            if first is not None:
                p.group = group_of(first)
                self.players[1 - self.current].group = STRIPES if p.group == SOLIDS else SOLIDS
                self._say("%s %s" % (p.name, p.group.upper()), p.color)

        own = self.group_ids(p.group) if p.group else set(range(1, 16)) - {8}
        keeps_turn = not foul and any(i in own for i in object_potted)

        if self.shots >= MAX_SHOTS_PER_GAME:
            self._game_over(None)
            return
        if foul:
            self._say("SCRATCH" if scratch else ("NO HIT" if no_hit else "FOUL"), (255, 80, 80))
            self.current = 1 - self.current
            place_cue_ball(t, self.targets(self.current))
            self.state, self.timer = "place", 0
            return
        if not keeps_turn:
            self.current = 1 - self.current
            if not self.message.endswith(("SOLIDS", "STRIPES")):
                self._say("%s TURN" % self.shooter.name, self.shooter.color)
        self._begin_turn()

    def _game_over(self, winner):
        self.winner = winner
        if winner is None:
            self._say("DRAW", HUD_DIM)
        else:
            self.players[winner].wins += 1
            self._say("%s WINS" % self.players[winner].name, self.players[winner].color)
        self.state, self.timer = "over", 0

    def _say(self, text, color):
        self.message, self.message_color = text, color


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def _render_table():
    img = Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
    px = img.load()
    for y in range(14, 50):
        for x in range(WIDTH):
            if X0 <= x < X1 and Y0 <= y < Y1:
                d = math.hypot((x - MID_X) / (X1 - X0), (y - MID_Y) / (Y1 - Y0))
                px[x, y] = tuple(int(FELT[i] + (FELT_EDGE[i] - FELT[i]) * min(1.0, d * 1.6)) for i in range(3))
            else:
                edge = min(abs(y - 14), abs(y - 49), x, WIDTH - 1 - x)
                px[x, y] = WOOD_LIGHT if edge == 0 else (WOOD_DARK if edge == 3 else WOOD)
    for x in range(int(X0), int(X1)):
        for y in (int(Y0), int(Y1) - 1):
            if not Table._in_mouth(x + 0.5, X0, X1):
                px[x, y] = CUSHION
    for y in range(int(Y0), int(Y1)):
        for x in (int(X0), int(X1) - 1):
            if not Table._in_mouth(y + 0.5, Y0, Y1):
                px[x, y] = CUSHION
    for k in (1, 2, 3, 5, 6, 7):
        sx = int(X0 + (X1 - X0) * k / 8)
        px[sx, 15] = SIGHT
        px[sx, 48] = SIGHT
    for k in (1, 2, 3):
        sy = int(Y0 + (Y1 - Y0) * k / 4)
        px[1, sy] = SIGHT
        px[62, sy] = SIGHT
    draw = ImageDraw.Draw(img)
    for cx, cy, cap in POCKETS:
        r = 2.6 if cap > 2.5 else 2.1
        draw.ellipse([cx - r - 0.5, cy - r - 0.5, cx + r + 0.5, cy + r + 0.5], fill=POCKET_RIM)
        draw.ellipse([cx - r + 0.5, cy - r + 0.5, cx + r - 0.5, cy + r - 0.5], fill=POCKET)
    px[int(FOOT_X), int(MID_Y)] = _scale(FELT, 1.4)
    return img


_TABLE_IMG = None


def _draw_ball(px, x, y, ball_id, dim=1.0):
    cx, cy = int(x), int(y)
    base = BALL_COLORS[ball_id]
    stripe = ball_id >= 9
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            X, Y = cx + dx, cy + dy
            if not (0 <= X < WIDTH and 0 <= Y < HEIGHT):
                continue
            light = 1.25 - 0.18 * (dx + dy)
            if stripe and dy != 0:
                c = _scale((235, 235, 225), light * (0.75 if dx else 0.9))
            elif ball_id == 8:
                c = (225, 225, 225) if (dx, dy) == (0, 0) else _scale((60, 60, 70), light)
            else:
                c = _scale(base, light)
            if (dx, dy) == (-1, -1):
                c = tuple(min(255, ch + 40) for ch in c)
            if abs(dx) + abs(dy) == 2:
                c = _scale(c, 0.8)
            px[X, Y] = _scale(c, dim)


def _draw_stick(draw, game):
    cue = game.table.cue
    angle = game.aim_angle()
    if game.state == "think":
        gap = 3.0 + math.sin(game.timer * 0.4) * 0.6
    else:
        p = game.aim_progress()
        gap = 3.0 + 4.0 * min(1.0, p / 0.7) if p < 0.7 else 7.0 - 6.0 * (p - 0.7) / 0.3
    ca, sa = math.cos(angle), math.sin(angle)
    for i in range(22):
        d = gap + i
        x, y = cue.x - ca * d, cue.y - sa * d
        c = STICK_TIP if i == 0 else STICK_FERRULE if i == 1 else STICK_SHAFT if i < 14 else STICK_BUTT
        if 0 <= x < WIDTH and 13 <= y < 51:
            draw.point((int(x), int(y)), fill=c)
    if game.state == "aim" and game.shot and game.shot[2] != "break":
        for i in range(4, 26, 3):
            x, y = cue.x + ca * i, cue.y + sa * i
            if not (X0 <= x < X1 and Y0 <= y < Y1):
                break
            draw.point((int(x), int(y)), fill=(90, 150, 110))


def _draw_hud(draw, px, game):
    for i, p in enumerate(game.players):
        active = i == game.current and game.state != "over"
        color = p.color if active else HUD_DIM
        name_x = 1 if i == 0 else WIDTH - 1 - _text_width(p.name)
        _draw_text(draw, p.name, name_x, 2, color)
        if p.group:
            bx = name_x + _text_width(p.name) + 3 if i == 0 else name_x - 4
            _draw_ball(px, bx, 5, 1 if p.group == SOLIDS else 11, 1.0 if active else 0.5)
        if active and (game.timer // 8) % 2 == 0:
            for dx in range(_text_width(p.name)):
                px[name_x + dx, 10] = p.color
    score = "%d-%d" % (game.players[0].wins, game.players[1].wins)
    _draw_text(draw, score, (WIDTH - _text_width(score)) // 2, 2, (200, 200, 210))
    for i, ball_id in enumerate(game.tray[-15:]):
        _draw_ball(px, 3 + i * 4, 52, ball_id)
    msg = game.message
    _draw_text(draw, msg, max(0, (WIDTH - _text_width(msg)) // 2), 56, game.message_color)


def _render(game):
    global _TABLE_IMG
    if _TABLE_IMG is None:
        _TABLE_IMG = _render_table()
    img = _TABLE_IMG.copy()
    px = img.load()
    draw = ImageDraw.Draw(img)
    balls = game.table.active()
    for b in balls:
        for dx in (0, 1):
            for dy in (0, 1):
                X, Y = int(b.x) + dx, int(b.y) + dy
                if X0 <= X < X1 and Y0 <= Y < Y1:
                    px[X, Y] = SHADOW
    for x, y, ball_id, frames in game.sinking:
        if frames > 3:
            _draw_ball(px, x, y, ball_id, dim=frames / 6.0)
    for b in balls:
        if b.id == 0 and game.state == "place" and game.timer < 10 and (game.timer // 2) % 2:
            continue
        _draw_ball(px, b.x, b.y, b.id)
    if game.state in ("think", "aim"):
        _draw_stick(draw, game)
    _draw_hud(draw, px, game)
    return img


_session = None


def run(matrix, duration=60):
    """Run the billiards demo for ``duration`` seconds.

    A game outlasts one rotation slot, so it resumes where it left off and the
    match score carries over between slots.
    """
    global _session
    deadline = time.time() + duration
    if _session is None:
        _session = Game()
    game = _session
    frame_time = 1.0 / FPS
    try:
        while time.time() < deadline and not should_stop():
            start = time.monotonic()
            game.step()
            matrix.SetImage(_render(game))
            rest = frame_time - (time.monotonic() - start)
            if rest > 0 and not interruptible_sleep(rest):
                break
    except Exception as e:
        logger.error("Error in billiards: %s", e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:
            pass
