"""Arcade-style space shooter rules, independent of drawing and input.

Everything runs in fixed ticks (TICK_RATE per second). Positions are floats in
screen pixels on the 64x64 panel; y grows downwards.
"""

import math
import random
from dataclasses import dataclass

WIDTH = HEIGHT = 64
TICK_RATE = 60

COLS, ROWS = 8, 5
SLOT_DX, SLOT_DY = 6.0, 5.0
FORMATION_Y = 10.0
SWAY = 3.0
SWAY_TICKS = 240
BREATHE = 0.12
BREATHE_TICKS = 180

SHIP_Y = 58.0
SHIP_TOP = 46.0
SHIP_SPEED = 1.0
DUAL_GAP = 6.0
SHIP_MIN_X = 3.0
SHIP_MAX_X = WIDTH - 4.0
FIRE_COOLDOWN = 6
MAX_SHOTS = 2
BULLET_SPEED = 3.0
ENEMY_BULLET_SPEED = 1.2

ENTRY_SPEED = 1.6
LINE_GAP = 8
GROUP_GAP = 110
ATTACKS_FROM = 2 * GROUP_GAP
EXIT_Y = 70.0
TOP_Y = -6.0

BEAM_EXTEND = 40
BEAM_HOLD = 120
BEAM_RETRACT = 30
BEAM_Y = 30.0
BEAM_LENGTH = 26.0
BEAM_HALF_WIDTH = 4.0
TRACTOR_TICKS = 90
FREED_SPEED = 0.8

START_LIVES = 3
FIRST_EXTRA = 20000
EXTRA_EVERY = 70000
RESPAWN_TICKS = 120
RESPAWN_MAX_TICKS = 300
GRACE_TICKS = 60
INTRO_TICKS = 120
CLEAR_TICKS = 60
RESULTS_TICKS = 180

CHALLENGE_EVERY = 4
CHALLENGE_HIT_POINTS = 100
PERFECT_BONUS = 10000

KINDS = ("drone", "moth", "commander")
POINTS = {"drone": (50, 100), "moth": (80, 160), "commander": (150, 400)}


def is_challenge(stage):
    return stage % CHALLENGE_EVERY == 3


def dive_interval(stage):
    return max(40, 150 - stage * 12)


def max_divers(stage):
    return min(2 + stage // 2, 6)


def dive_speed(stage):
    return min(1.2 + 0.08 * stage, 2.0)


def bullet_cap(stage):
    return min(2 + stage // 2, 6)


def shots_per_dive(stage):
    return 1 if stage < 3 else 2


# --- paths ------------------------------------------------------------------------

def bezier(p0, p1, p2, p3, n=16):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        pts.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                    u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return pts


class Path:
    """Polyline walked at constant speed."""

    def __init__(self, segments, mirror=False):
        points = []
        for seg in segments:
            if mirror:
                seg = [(WIDTH - x, y) for x, y in seg]
            pts = bezier(*seg)
            points += pts if not points else pts[1:]
        self.points = points
        self.lengths = [0.0]
        for a, b in zip(points, points[1:]):
            self.lengths.append(self.lengths[-1] + math.dist(a, b))
        self.s = 0.0

    @property
    def length(self):
        return self.lengths[-1]

    @property
    def done(self):
        return self.s >= self.length

    def advance(self, speed):
        self.s = min(self.length, self.s + speed)
        return self.at(self.s)

    def at(self, s):
        lo, hi = 0, len(self.lengths) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if self.lengths[mid] <= s:
                lo = mid
            else:
                hi = mid
        seg = self.lengths[hi] - self.lengths[lo]
        f = (s - self.lengths[lo]) / seg if seg else 0.0
        a, b = self.points[lo], self.points[hi]
        return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f


ENTRY_TOP = [[(26, -6), (26, 14), (10, 30), (12, 40)],
             [(12, 40), (14, 50), (30, 48), (28, 34)]]
ENTRY_SIDE = [[(-6, 56), (16, 50), (30, 40), (28, 28)],
              [(28, 28), (26, 16), (10, 14), (12, 26)]]

CHALLENGE_PATHS = [
    [[(-6, 12), (30, 0), (50, 40), (30, 40)], [(30, 40), (10, 40), (20, 10), (70, 20)]],
    [[(-6, 60), (20, 6), (44, 6), (70, 60)]],
    [[(32, -6), (32, 30), (10, 40), (20, 50)], [(20, 50), (40, 60), (54, 30), (32, 24)],
     [(32, 24), (10, 18), (0, 10), (-8, 0)]],
    [[(70, 30), (40, 50), (10, 10), (32, 8)], [(32, 8), (54, 8), (40, 44), (-8, 44)]],
    [[(20, -6), (0, 30), (64, 30), (44, -8)]],
]


def _entry_plan():
    """(delay, kind, col, row, template, mirror) for a normal stage's fly-in."""
    plan = []

    def line(start, slots, template, mirror):
        for i, (row, col) in enumerate(slots):
            plan.append((start + i * LINE_GAP, _kind_of(row), col, row, template, mirror))

    line(0, [(1, 3), (1, 4), (2, 3), (2, 4)], ENTRY_TOP, False)
    line(0, [(3, 3), (3, 4), (4, 3), (4, 4)], ENTRY_TOP, True)
    line(GROUP_GAP, [(0, 2), (1, 2), (0, 3), (1, 5), (0, 4), (2, 2), (0, 5), (2, 5)],
         ENTRY_SIDE, False)
    line(2 * GROUP_GAP, [(1, 0), (1, 1), (1, 6), (1, 7), (2, 0), (2, 1), (2, 6), (2, 7)],
         ENTRY_SIDE, True)
    line(3 * GROUP_GAP, [(3, 5), (3, 6), (3, 7), (4, 5), (4, 6), (4, 7)], ENTRY_TOP, True)
    line(4 * GROUP_GAP, [(3, 0), (3, 1), (3, 2), (4, 0), (4, 1), (4, 2)], ENTRY_TOP, False)
    return plan


def _kind_of(row):
    return "commander" if row == 0 else "moth" if row <= 2 else "drone"


def _challenge_plan(rng):
    plan = []
    for g in range(5):
        template = CHALLENGE_PATHS[g % len(CHALLENGE_PATHS)]
        mirror = rng.random() < 0.5
        kind = KINDS[g % 3]
        for i in range(8):
            plan.append((g * 100 + i * LINE_GAP, kind, None, None, template, mirror))
    return plan


# --- actors -----------------------------------------------------------------------

@dataclass(frozen=True)
class Event:
    kind: str
    x: float = 0.0
    y: float = 0.0
    value: int = 0
    detail: str = ""


class Enemy:
    """States: entering, home, diving, beaming, returning, passing (challenge), dead."""

    def __init__(self, kind, col, row, path):
        self.kind = kind
        self.col, self.row = col, row
        self.path = path
        self.x, self.y = path.at(0)
        self.vx = self.vy = 0.0
        self.state = "entering" if col is not None else "passing"
        self.hp = 2 if kind == "commander" else 1
        self.speed = ENTRY_SPEED
        self.fire_at = []
        self.captive = False
        self.beam_ticks = 0
        self.escort_of = None

    @property
    def alive(self):
        return self.state != "dead"

    @property
    def in_formation(self):
        return self.state == "home"

    @property
    def attacking(self):
        return self.state in ("diving", "beaming", "returning")

    def beam_extent(self):
        """Beam length in pixels (0 when no beam)."""
        if self.state != "beaming":
            return 0.0
        t = self.beam_ticks
        if t < BEAM_EXTEND:
            return BEAM_LENGTH * t / BEAM_EXTEND
        if t < BEAM_EXTEND + BEAM_HOLD:
            return BEAM_LENGTH
        left = BEAM_EXTEND + BEAM_HOLD + BEAM_RETRACT - t
        return max(0.0, BEAM_LENGTH * left / BEAM_RETRACT)

    def beam_holding(self):
        return self.state == "beaming" and BEAM_EXTEND <= self.beam_ticks < BEAM_EXTEND + BEAM_HOLD


class Ship:
    def __init__(self):
        self.x, self.y = WIDTH / 2, SHIP_Y
        self.state = "alive"
        self.dual = False
        self.cooldown = 0
        self.grace = 0
        self.timer = 0
        self.tractor_from = None

    @property
    def alive(self):
        return self.state == "alive"

    def hulls(self):
        return [self.x, self.x + DUAL_GAP] if self.dual else [self.x]

    def max_x(self):
        return SHIP_MAX_X - (DUAL_GAP if self.dual else 0.0)


class Freed:
    """A rescued fighter drifting down to dock beside the player."""

    def __init__(self, x, y):
        self.x, self.y = x, y


# --- game -------------------------------------------------------------------------

class Game:
    def __init__(self, seed=None, stage=1):
        self.rng = random.Random(seed)
        self.t = 0
        self.score = 0
        self.next_extra = FIRST_EXTRA
        self.lives = START_LIVES
        self.stage = stage
        self.ship = Ship()
        self.enemies = []
        self.shots = []
        self.bullets = []
        self.freed = None
        self.events = []
        self.over = False
        self.phase = "intro"
        self.phase_ticks = INTRO_TICKS
        self.plan = []
        self.attack_timer = 0
        self.hits = 0
        self.challenge_total = 0
        self._volleys = 0
        self._start_stage()

    # --- queries ---

    @property
    def challenge(self):
        return is_challenge(self.stage)

    def slot(self, col, row):
        sway = SWAY * math.sin(2 * math.pi * self.t / SWAY_TICKS)
        spread = 1 + BREATHE * (0.5 - 0.5 * math.cos(2 * math.pi * self.t / BREATHE_TICKS))
        return (WIDTH / 2 + sway + (col - (COLS - 1) / 2) * SLOT_DX * spread,
                FORMATION_Y + row * SLOT_DY * (1 + (spread - 1) / 2))

    def live(self):
        return [e for e in self.enemies if e.alive]

    def captor(self):
        return next((e for e in self.enemies if e.alive and e.captive), None)

    def drain(self):
        events, self.events = self.events, []
        return events

    def _emit(self, kind, x=0.0, y=0.0, value=0, detail=""):
        self.events.append(Event(kind, x, y, value, detail))

    # --- player actions ---

    def move(self, dx, dy=0):
        ship = self.ship
        if not ship.alive:
            return
        ship.x = max(SHIP_MIN_X, min(ship.max_x(), ship.x + dx * SHIP_SPEED))
        ship.y = max(SHIP_TOP, min(SHIP_Y, ship.y + dy * SHIP_SPEED))

    def fire(self):
        ship = self.ship
        if not ship.alive or ship.cooldown > 0 or self.phase not in ("play", "intro"):
            return False
        if len({s[2] for s in self.shots}) >= MAX_SHOTS:
            return False
        self._volleys += 1
        volley = self._volleys
        for hx in ship.hulls():
            self.shots.append([hx, ship.y - 3, volley])
        ship.cooldown = FIRE_COOLDOWN
        self._emit("shot", ship.x, ship.y)
        return True

    # --- stage flow ---

    def _start_stage(self):
        self.enemies = []
        self.bullets = []
        self.hits = 0
        if self.challenge:
            self.plan = _challenge_plan(self.rng)
            self.challenge_total = len(self.plan)
        else:
            self.plan = _entry_plan()
        self.plan_t = 0
        self.phase = "intro"
        self.phase_ticks = INTRO_TICKS
        self.attack_timer = dive_interval(self.stage)
        self._emit("stage", value=self.stage, detail="challenge" if self.challenge else "")

    def _launch_due(self):
        while self.plan and self.plan[0][0] <= self.plan_t:
            _delay, kind, col, row, template, mirror = self.plan.pop(0)
            enemy = Enemy(kind, col, row, Path(template, mirror))
            if self.challenge:
                enemy.speed = ENTRY_SPEED * 1.1
            elif self.stage >= 2 and self.rng.random() < 0.25:
                enemy.fire_at = [self.rng.uniform(0.2, 0.5) * enemy.path.length]
            self.enemies.append(enemy)

    def tick(self):
        if self.over:
            return self.drain()
        self.t += 1
        ship = self.ship
        if ship.cooldown > 0:
            ship.cooldown -= 1
        if ship.grace > 0:
            ship.grace -= 1

        if self.phase == "intro":
            self.phase_ticks -= 1
            if self.phase_ticks <= 0:
                self.phase = "play"
        elif self.phase == "play":
            self._launch_due()
            self.plan_t += 1
            if not self.challenge and (not self.plan or self.plan_t >= ATTACKS_FROM):
                self._attacks()
        elif self.phase in ("clear", "results"):
            self.phase_ticks -= 1
            if self.phase_ticks <= 0:
                self.stage += 1
                self._start_stage()

        for e in self.enemies:
            self._update_enemy(e)
        self._update_ship()
        self._update_freed()
        self._update_shots()
        self._update_bullets()
        self._collide()
        self._check_stage_end()
        self.enemies = [e for e in self.enemies if e.alive]
        return self.drain()

    def _check_stage_end(self):
        if self.phase != "play" or self.plan:
            return
        if any(e.alive for e in self.enemies):
            return
        if self.challenge:
            bonus = self.hits * CHALLENGE_HIT_POINTS
            perfect = self.hits == self.challenge_total
            if perfect:
                bonus += PERFECT_BONUS
            self._add_score(bonus)
            self._emit("results", value=self.hits, detail="perfect" if perfect else "")
            self.phase, self.phase_ticks = "results", RESULTS_TICKS
        elif self.freed is None:
            self._emit("clear", value=self.stage)
            self.phase, self.phase_ticks = "clear", CLEAR_TICKS

    # --- enemies ---

    def _update_enemy(self, e):
        px, py = e.x, e.y
        if e.state in ("entering", "diving", "passing"):
            e.x, e.y = e.path.advance(e.speed)
            if e.state in ("diving", "entering"):
                self._dive_fire(e)
            if e.path.done:
                if e.state == "entering":
                    e.state = "returning"
                elif e.state == "passing":
                    e.state = "dead"
                elif e.beam_ticks == 0 and e.captive is False and e.escort_of == "beam":
                    self._start_beam(e)
                else:
                    e.state = "returning"
                    e.speed = ENTRY_SPEED
        elif e.state == "beaming":
            self._update_beam(e)
        elif e.state == "returning":
            self._seek_slot(e)
        elif e.state == "home":
            e.x, e.y = self.slot(e.col, e.row)
        if e.state == "diving" and e.y > EXIT_Y:
            sx, _ = self.slot(e.col, e.row)
            e.x, e.y = sx, TOP_Y
            e.state = "returning"
            e.speed = ENTRY_SPEED
            px, py = e.x, e.y
        e.vx, e.vy = e.x - px, e.y - py

    def _seek_slot(self, e):
        tx, ty = self.slot(e.col, e.row)
        dx, dy = tx - e.x, ty - e.y
        dist = math.hypot(dx, dy)
        step = max(e.speed, ENTRY_SPEED)
        if dist <= step + 0.5:
            e.x, e.y = tx, ty
            e.state = "home"
            e.escort_of = None
        else:
            e.x += dx / dist * step
            e.y += dy / dist * step

    def _attacks(self):
        self.attack_timer -= 1
        if self.attack_timer > 0:
            return
        home = [e for e in self.enemies if e.in_formation]
        attackers = [e for e in self.enemies if e.attacking]
        few = len(self.live()) <= 6
        self.attack_timer = dive_interval(self.stage) // (2 if few else 1)
        if not home or len(attackers) >= max_divers(self.stage) + (2 if few else 0):
            return
        if not self.ship.alive and not few:
            return
        commanders = [e for e in home if e.kind == "commander"]
        if (commanders and self.ship.alive and not self.ship.dual and self.freed is None
                and self.captor() is None
                and not any(e.state == "beaming" or e.escort_of == "beam" for e in self.enemies)
                and self.rng.random() < 0.35):
            self._dive(self.rng.choice(commanders), beam=True)
            return
        captor = self.captor()
        if captor is not None and captor.in_formation and self.rng.random() < 0.4:
            diver = captor
        else:
            diver = self.rng.choice(home)
        self._dive(diver)
        if diver.kind == "commander":
            escorts = sorted((e for e in home if e.kind == "moth" and e.row == 1
                              and abs(e.col - diver.col) <= 1), key=lambda e: e.col)
            for escort in escorts[:2]:
                self._dive(escort, follow=diver)

    def _dive(self, e, beam=False, follow=None):
        side = -1 if e.x < WIDTH / 2 else 1
        if follow is not None:
            side = -1 if follow.x < WIDTH / 2 else 1
        x0, y0 = e.x, e.y
        sx = self.ship.x
        peel = [(x0, y0), (x0 + side * 8, y0 - 10), (x0 + side * 16, y0 + 2), (x0 + side * 10, y0 + 12)]
        p = peel[3]
        if beam:
            bx = max(8.0, min(WIDTH - 8.0, sx))
            segs = [peel, [p, (p[0], p[1] + 10), (bx, BEAM_Y - 10), (bx, BEAM_Y)]]
            e.escort_of = "beam"
        else:
            jitter = self.rng.uniform(-6, 6)
            target = sx + jitter + (follow.col - e.col if follow else 0) * 4
            swing = side * self.rng.uniform(6, 14)
            segs = [peel,
                    [p, (p[0], 30), (target - swing, 40), (target, 52)],
                    [(target, 52), (target + swing / 2, 60), (target + swing, 66), (target + swing, EXIT_Y + 4)]]
            if e.kind == "drone" and self.rng.random() < 0.4:
                segs[-1] = [(target, 52), (target + swing, 62), (target + swing * 1.5, 40),
                            (target + swing * 0.5, EXIT_Y + 4)]
        e.path = Path(segs)
        e.state = "diving"
        e.speed = dive_speed(self.stage)
        e.beam_ticks = 0
        if not beam:
            n = shots_per_dive(self.stage)
            e.fire_at = sorted(self.rng.uniform(0.3, 0.6) * e.path.length for _ in range(n))
        else:
            e.fire_at = []
        self._emit("dive", e.x, e.y, detail=e.kind)

    def _dive_fire(self, e):
        while e.fire_at and e.path.s >= e.fire_at[0]:
            e.fire_at.pop(0)
            if len(self.bullets) >= bullet_cap(self.stage) or not self.ship.alive:
                continue
            if e.y > self.ship.y - 12:
                continue
            dx = self.ship.x - e.x
            dy = max(8.0, self.ship.y - e.y)
            vx = max(-0.5, min(0.5, dx / dy)) * ENEMY_BULLET_SPEED
            self.bullets.append([e.x, e.y + 3, vx, ENEMY_BULLET_SPEED])

    def _start_beam(self, e):
        e.state = "beaming"
        e.beam_ticks = 0
        self._emit("beam", e.x, e.y)

    def _update_beam(self, e):
        e.beam_ticks += 1
        ship = self.ship
        if (e.beam_holding() and ship.alive and ship.grace == 0 and not ship.dual
                and abs(ship.x - e.x) <= BEAM_HALF_WIDTH):
            ship.state = "tractored"
            ship.timer = TRACTOR_TICKS
            ship.tractor_from = e
            self.shots.clear()
            self._emit("tractored", ship.x, ship.y)
        if ship.state == "tractored" and ship.tractor_from is e:
            e.beam_ticks = min(e.beam_ticks, BEAM_EXTEND + BEAM_HOLD - 1)
            return
        if e.beam_ticks >= BEAM_EXTEND + BEAM_HOLD + BEAM_RETRACT:
            e.escort_of = None
            e.path = Path([[(e.x, e.y), (e.x, e.y + 14), (e.x + 6, 60), (e.x + 6, EXIT_Y + 4)]])
            e.state = "diving"
            e.fire_at = []

    # --- ship ---

    def _update_ship(self):
        ship = self.ship
        if ship.state == "tractored":
            boss = ship.tractor_from
            if boss is None or not boss.alive:
                ship.state, ship.tractor_from = "alive", None
                ship.y = SHIP_Y
                return
            ship.x += (boss.x - ship.x) * 0.1
            target = boss.y + 6
            ship.y = max(target, ship.y - (SHIP_Y - target) / TRACTOR_TICKS)
            ship.timer -= 1
            if ship.timer <= 0:
                boss.captive = True
                boss.state = "returning"
                boss.speed = ENTRY_SPEED
                boss.escort_of = None
                ship.tractor_from = None
                self._emit("captured", boss.x, boss.y)
                self._lose_life(explode=False)
        elif ship.state == "dead":
            ship.timer += 1
            calm = not self.bullets and not any(e.attacking for e in self.enemies)
            if ship.timer >= RESPAWN_TICKS and (calm or ship.timer >= RESPAWN_MAX_TICKS):
                ship.state = "alive"
                ship.x, ship.y = WIDTH / 2, SHIP_Y
                ship.grace = GRACE_TICKS
                self._emit("respawn")

    def _lose_life(self, explode=True):
        ship = self.ship
        if explode:
            self._emit("player_hit", ship.x, ship.y)
        ship.state = "dead"
        ship.timer = 0
        ship.dual = False
        self.lives -= 1
        if self.lives <= 0:
            self.over = True
            self.phase = "over"
            self._emit("over", value=self.score)

    def _hit_hull(self, index):
        ship = self.ship
        hx = ship.hulls()[index]
        if ship.dual:
            self._emit("dual_lost", hx, ship.y)
            if index == 0:
                ship.x += DUAL_GAP
            ship.dual = False
            ship.grace = GRACE_TICKS // 2
        else:
            self._lose_life()

    def _update_freed(self):
        f = self.freed
        if f is None:
            return
        ship = self.ship
        if ship.state == "dead":
            f.y = min(SHIP_Y, f.y + FREED_SPEED)
            f.x += (WIDTH / 2 - f.x) * 0.05
            if f.y >= SHIP_Y and abs(f.x - WIDTH / 2) < 1:
                self.freed = None
                ship.state, ship.x, ship.y, ship.grace = "alive", WIDTH / 2, SHIP_Y, GRACE_TICKS
                self._emit("docked", ship.x, ship.y)
            return
        if not ship.alive:
            return
        tx = ship.x + DUAL_GAP
        if tx > SHIP_MAX_X:
            tx = ship.x - DUAL_GAP
        f.x += max(-1.0, min(1.0, tx - f.x))
        f.y = min(ship.y, f.y + FREED_SPEED)
        if f.y >= ship.y and abs(f.x - tx) < 1:
            self.freed = None
            if tx < ship.x:
                ship.x = tx
            ship.dual = True
            self._emit("docked", ship.x, ship.y)

    # --- projectiles ---

    def _update_shots(self):
        for s in self.shots:
            s[1] -= BULLET_SPEED
        self.shots = [s for s in self.shots if s[1] > -4]

    def _update_bullets(self):
        for b in self.bullets:
            b[0] += b[2]
            b[1] += b[3]
        self.bullets = [b for b in self.bullets if b[1] < HEIGHT + 2]

    def _add_score(self, points):
        self.score += points
        while self.score >= self.next_extra:
            self.lives += 1
            self.next_extra += EXTRA_EVERY if self.next_extra > FIRST_EXTRA else EXTRA_EVERY - FIRST_EXTRA
            self._emit("extra_life", value=self.lives)

    def _collide(self):
        for shot in self.shots[:]:
            if self._shot_hits(shot):
                self.shots.remove(shot)
        ship = self.ship
        if not ship.alive or ship.grace > 0:
            return
        for b in self.bullets[:]:
            for i, hx in enumerate(ship.hulls()):
                if abs(b[0] - hx) <= 1.5 and -2.5 <= b[1] - ship.y <= 2.5:
                    self.bullets.remove(b)
                    self._hit_hull(i)
                    return
        for e in self.enemies:
            if not e.alive or e.state == "home":
                continue
            for i, hx in enumerate(ship.hulls()):
                if abs(e.x - hx) <= 3.5 and abs(e.y - ship.y) <= 3.5:
                    self._kill(e)
                    self._hit_hull(i)
                    return

    def _shot_hits(self, shot):
        sx, sy = shot[0], shot[1]
        for e in self.enemies:
            if not e.alive:
                continue
            if e.captive and abs(sx - e.x) <= 2.5 and -9 <= sy - e.y <= -3:
                e.captive = False
                self._emit("captive_lost", e.x, e.y - 6)
                return True
            if abs(sx - e.x) <= 2.5 and -3 <= sy - e.y <= 3:
                e.hp -= 1
                if e.hp > 0:
                    self._emit("damaged", e.x, e.y)
                else:
                    self._kill(e, by_player=True)
                return True
        return False

    def _kill(self, e, by_player=False):
        attacking = e.state != "home"
        if self.challenge:
            points = CHALLENGE_HIT_POINTS
            self.hits += 1
        else:
            points = POINTS[e.kind][1 if attacking else 0]
        if e.captive:
            e.captive = False
            if attacking and self.freed is None:
                self.freed = Freed(e.x, e.y - 6)
                self._emit("rescued", e.x, e.y - 6)
            else:
                self._emit("captive_lost", e.x, e.y - 6)
        if self.ship.tractor_from is e:
            self.ship.tractor_from = None
        e.state = "dead"
        self._add_score(points)
        self._emit("kill", e.x, e.y, points, e.kind)
