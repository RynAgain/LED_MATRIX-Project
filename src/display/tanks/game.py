"""Artillery duel rules, independent of drawing and input.

Fixed ticks (TICK_RATE per second); positions are float screen pixels on the
64x64 panel with y growing downwards. ``ground[x]`` is the y of the terrain
surface in column x: everything at or below it is solid.
"""

import math
import random
from dataclasses import dataclass

WIDTH = HEIGHT = 64
TICK_RATE = 60
DT = 1.0 / TICK_RATE

GRAVITY = 60.0
WIND_MAX = 12.0
WIND_GUST = 3.0
MIN_POWER, MAX_POWER = 18.0, 64.0
MIN_ANGLE, MAX_ANGLE = 5.0, 175.0
RELOAD_TICKS = int(2.2 * TICK_RATE)
CHARGE_TICKS = int(1.2 * TICK_RATE)
SHELL_STEP = 0.5
SAFE_TICKS = int(0.25 * TICK_RATE)

BLAST_RADIUS = 5
DAMAGE_RADIUS = 8.0
MAX_DAMAGE = 45
DIRECT_BONUS = 15
MAX_HP = 100
SAFE_FALL = 3.0
FALL_DAMAGE = 4.0

TANK_HALF = 3
TURRET_Y = 4
BARREL = 4
DRIVE_SPEED = 10.0
MAX_CLIMB = 2.5

FLOOR = HEIGHT - 1
TERRAIN_TOP = 24
TERRAIN_LOW = 58
SPAWN = ((6, 20), (44, 58))
ROUND_OVER_TICKS = 3 * TICK_RATE
WIN_SCORE = 5

BLUE = ((50, 90, 220), (120, 160, 255))
RED = ((210, 55, 45), (255, 130, 110))


@dataclass
class Event:
    kind: str
    x: float = 0.0
    y: float = 0.0
    tank: int = -1
    value: float = 0.0


def generate_terrain(rng):
    base = rng.uniform(40, 48)
    waves = [(rng.uniform(3, 7), rng.uniform(40, 70), rng.uniform(0, math.tau)),
             (rng.uniform(1.5, 4), rng.uniform(16, 28), rng.uniform(0, math.tau)),
             (rng.uniform(0.4, 1.2), rng.uniform(5, 9), rng.uniform(0, math.tau))]
    hill_x, hill_h, hill_w = rng.uniform(24, 40), rng.uniform(-4, 12), rng.uniform(6, 12)
    ground = []
    for x in range(WIDTH):
        y = base + sum(a * math.sin(math.tau * x / w + p) for a, w, p in waves)
        y -= hill_h * math.exp(-((x - hill_x) / hill_w) ** 2)
        ground.append(min(TERRAIN_LOW, max(TERRAIN_TOP, y)))
    return ground


def flatten(ground, x, half=TANK_HALF + 1, blend=3):
    """Levels a pad under a spawn point so tanks start on solid, level ground."""
    cols = range(max(0, x - half), min(WIDTH, x + half + 1))
    level = sum(ground[c] for c in cols) / len(cols)
    for c in cols:
        ground[c] = level
    for i in range(1, blend + 1):
        w = i / (blend + 1)
        for c in (x - half - i, x + half + i):
            if 0 <= c < WIDTH:
                ground[c] = level * (1 - w) + ground[c] * w


def carve(ground, cx, cy, radius):
    """Removes a disc of dirt; whatever was above the disc slumps down into it."""
    changed = []
    for x in range(max(0, int(math.floor(cx - radius))), min(WIDTH, int(math.ceil(cx + radius)) + 1)):
        dx = x - cx
        if abs(dx) > radius:
            continue
        h = math.sqrt(radius * radius - dx * dx)
        top = ground[x]
        overlap = min(cy + h, HEIGHT) - max(cy - h, top)
        if overlap > 0:
            ground[x] = min(FLOOR, top + overlap)
            changed.append(x)
    return changed


def surface(ground, x):
    return ground[min(WIDTH - 1, max(0, int(x)))]


def support(ground, x):
    """Highest surface under a tank's tracks: where it comes to rest."""
    c = int(round(x))
    return min(ground[i] for i in range(max(0, c - TANK_HALF), min(WIDTH, c + TANK_HALF + 1)))


def step_shell(x, y, vx, vy, wind):
    """One tick of flight as SHELL_STEP-sized sub-steps, yielding each position."""
    n = max(1, int(math.ceil(math.hypot(vx, vy) * DT / SHELL_STEP)))
    dt = DT / n
    for _ in range(n):
        vx += wind * dt
        vy += GRAVITY * dt
        x += vx * dt
        y += vy * dt
        yield x, y, vx, vy


def off_screen(x, y):
    return x < -3 or x > WIDTH + 2 or y > HEIGHT + 2


def hits_tank(tank, x, y):
    return tank.alive and abs(x - tank.x) <= TANK_HALF + 0.5 and tank.y - TURRET_Y - 1 <= y <= tank.y


def simulate(ground, wind, x, y, vx, vy, target=None, max_ticks=8 * TICK_RATE):
    """Where a shell would land: (x, y, hit_target), or None if it leaves the screen."""
    for _ in range(max_ticks):
        for x, y, vx, vy in step_shell(x, y, vx, vy, wind):
            if off_screen(x, y):
                return None
            if target is not None and hits_tank(target, x, y):
                return x, y, True
            if 0 <= x < WIDTH and y >= ground[int(x)]:
                return x, y, False
    return None


def launch(angle, power):
    rad = math.radians(angle)
    return power * math.cos(rad), -power * math.sin(rad)


class Shell:
    def __init__(self, x, y, vx, vy, owner, color):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.owner = owner
        self.color = color
        self.age = 0


class Tank:
    def __init__(self, x, facing_right, color, turret_color):
        self.x = float(x)
        self.y = 0.0
        self.vy = 0.0
        self.fall_start = None
        self.facing_right = facing_right
        self.color = color
        self.turret_color = turret_color
        self.angle = 50.0 if facing_right else 130.0
        self.power = (MIN_POWER + MAX_POWER) / 2
        self.hp = MAX_HP
        self.cooldown = 0
        self.charge = None
        self.moving = 0

    @property
    def alive(self):
        return self.hp > 0

    def place(self, ground):
        self.y = support(ground, self.x)
        self.vy = 0.0
        self.fall_start = None

    def muzzle(self):
        dx, dy = launch(self.angle, 1.0)
        return self.x + BARREL * dx, self.y - TURRET_Y + BARREL * dy

    def aim(self, degrees):
        self.angle = min(MAX_ANGLE, max(MIN_ANGLE, self.angle + degrees))

    def drive(self, direction, ground):
        """Moves one tick; returns False when a wall or the screen edge stops it."""
        self.moving = 0
        if not direction or not self.alive or self.fall_start is not None:
            return False
        nx = self.x + direction * DRIVE_SPEED * DT
        if not TANK_HALF <= nx <= WIDTH - 1 - TANK_HALF:
            return False
        rest = support(ground, nx)
        if self.y - rest > MAX_CLIMB:
            return False
        self.x = nx
        self.y = min(self.y, rest)
        self.moving = direction
        return True

    def settle(self, ground):
        """Drops the tank onto the ground under it; returns the height fallen on landing."""
        rest = support(ground, self.x)
        if self.y >= rest - 0.01:
            self.y = rest
            return 0.0
        if self.fall_start is None:
            self.fall_start = self.y
        self.vy += GRAVITY * DT
        self.y += self.vy * DT
        if self.y < rest:
            return 0.0
        fallen = rest - self.fall_start
        self.y, self.vy, self.fall_start = rest, 0.0, None
        return fallen

    def shoot(self, power=None):
        if self.cooldown > 0 or not self.alive:
            return None
        if power is not None:
            self.power = power
        self.cooldown = RELOAD_TICKS
        self.charge = None
        x, y = self.muzzle()
        vx, vy = launch(self.angle, self.power)
        return Shell(x, y, vx, vy, self, self.turret_color)


def charge_power(charge):
    return MIN_POWER + (MAX_POWER - MIN_POWER) * min(1.0, max(0.0, charge))


class Game:
    def __init__(self, seed=None, win_score=None):
        self.rng = random.Random(seed)
        self.win_score = win_score
        self.scores = [0, 0]
        self.round_no = 0
        self.finished = False
        self.events = []
        self.new_round()

    def new_round(self):
        rng = self.rng
        self.round_no += 1
        self.ground = generate_terrain(rng)
        xs = [rng.randint(*SPAWN[0]), rng.randint(*SPAWN[1])]
        for x in xs:
            flatten(self.ground, x)
        self.tanks = [Tank(xs[0], True, *BLUE), Tank(xs[1], False, *RED)]
        for t in self.tanks:
            t.place(self.ground)
            t.cooldown = rng.randint(TICK_RATE // 2, TICK_RATE * 3 // 2)
        self.wind = rng.uniform(-WIND_MAX, WIND_MAX)
        self.shells = []
        self.phase = "play"
        self.over_ticks = 0
        self.theme = rng.randrange(1 << 30)

    def other(self, tank):
        return self.tanks[1] if tank is self.tanks[0] else self.tanks[0]

    def index(self, tank):
        return self.tanks.index(tank)

    def fire(self, tank, power=None):
        if self.phase != "play":
            return None
        shell = tank.shoot(power)
        if shell:
            self.shells.append(shell)
            self.events.append(Event("fire", shell.x, shell.y, self.index(tank), shell.owner.power))
        return shell

    def tick(self):
        for t in self.tanks:
            t.cooldown = max(0, t.cooldown - 1)
            if t.alive:
                fallen = t.settle(self.ground)
                if fallen > SAFE_FALL:
                    self.damage(t, (fallen - SAFE_FALL) * FALL_DAMAGE, None)
        for s in self.shells[:]:
            self._fly(s)
        if self.phase == "over":
            self.over_ticks -= 1
            if self.over_ticks <= 0 and not self.shells:
                if self.win_score and max(self.scores) >= self.win_score:
                    self.finished = True
                else:
                    self.new_round()
                    self.events.append(Event("round"))
        events, self.events = self.events, []
        return events

    def _fly(self, s):
        s.age += 1
        for x, y, vx, vy in step_shell(s.x, s.y, s.vx, s.vy, self.wind):
            s.x, s.y, s.vx, s.vy = x, y, vx, vy
            if off_screen(x, y):
                self.shells.remove(s)
                self.events.append(Event("lost", x, y, self.index(s.owner)))
                return
            for t in self.tanks:
                if (t is not s.owner or s.age > SAFE_TICKS) and hits_tank(t, x, y):
                    self.explode(s, t)
                    return
            if 0 <= x < WIDTH and y >= self.ground[int(x)]:
                self.explode(s, None)
                return

    def explode(self, shell, direct):
        self.shells.remove(shell)
        x, y = shell.x, shell.y
        owner = self.index(shell.owner)
        self.events.append(Event("explode", x, y, owner, BLAST_RADIUS))
        carve(self.ground, x, y, BLAST_RADIUS)
        for t in self.tanks:
            if not t.alive:
                continue
            d = math.hypot(x - t.x, y - (t.y - 2))
            dmg = MAX_DAMAGE * (1 - d / DAMAGE_RADIUS) if d < DAMAGE_RADIUS else 0.0
            if t is direct:
                dmg = max(dmg, MAX_DAMAGE) + DIRECT_BONUS
            if dmg > 0:
                self.damage(t, dmg, owner)
        self.wind = max(-WIND_MAX, min(WIND_MAX, self.wind + self.rng.uniform(-WIND_GUST, WIND_GUST)))

    def damage(self, tank, amount, by):
        i = self.index(tank)
        tank.hp = max(0, tank.hp - int(round(amount)))
        self.events.append(Event("hit", tank.x, tank.y, i, amount))
        if tank.alive:
            return
        tank.charge = None
        self.scores[1 - i] += 1
        self.events.append(Event("kill", tank.x, tank.y, i, by if by is not None else -1))
        if self.phase == "play":
            self.phase = "over"
            self.over_ticks = ROUND_OVER_TICKS
