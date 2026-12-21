"""Artillery gunner: solves the shot with the real physics, then misses like a person.

The solver bisects the power for each elevation, one simulated shot per tick,
so the search cost is spread over the reload. The chosen shot gets a
random error that shrinks with every shot at a target that has not moved:
gunners walk their fire onto a stationary tank.
"""

import math
import random

from .game import (MAX_POWER, MIN_POWER, CHARGE_TICKS, TICK_RATE, WIDTH, TANK_HALF,
                   MAX_ANGLE, MIN_ANGLE, launch, simulate)

ELEVATIONS = tuple(range(20, 81, 6))
BISECT_STEPS = 7
AIM_SPEED = 90.0 / TICK_RATE
GOOD_MISS = 2.5
MOVE_MISS = 6.0
RETARGET = 3.0

SKILLS = {
    "demo": {"angle": 5.0, "power": 8.0, "learn": 0.65, "dodge": 0.35, "think": 20},
    "rival": {"angle": 6.0, "power": 7.5, "learn": 0.7, "dodge": 0.25, "think": 45},
}


def _signed_land(game, tank, target, elevation, power):
    """How far past (+) or short of (-) the target a shot lands, along the firing direction."""
    sign = 1 if target.x >= tank.x else -1
    angle = elevation if sign > 0 else 180 - elevation
    saved = tank.angle
    tank.angle = angle
    x, y = tank.muzzle()
    tank.angle = saved
    vx, vy = launch(angle, power)
    land = simulate(game.ground, game.wind, x, y, vx, vy, target)
    if land is None:
        return math.inf
    if land[2]:
        return 0.0
    return sign * (land[0] - target.x)


def _search(game, tank, target, found):
    """Bisects the power for each elevation, yielding after every simulated shot."""
    for elevation in ELEVATIONS:
        lo, hi = MIN_POWER, MAX_POWER
        f_lo = _signed_land(game, tank, target, elevation, lo)
        yield
        if f_lo >= 0:
            found.append((abs(f_lo), elevation, lo))
            continue
        f_hi = _signed_land(game, tank, target, elevation, hi)
        yield
        best = (abs(f_hi), elevation, hi)
        if f_hi > 0:
            for _ in range(BISECT_STEPS):
                mid = (lo + hi) / 2
                f = _signed_land(game, tank, target, elevation, mid)
                yield
                if abs(f) < best[0]:
                    best = (abs(f), elevation, mid)
                if f == 0:
                    break
                if f < 0:
                    lo = mid
                else:
                    hi = mid
        found.append(best)


class Bot:
    def __init__(self, index, seed=None, skill="demo"):
        self.index = index
        self.rng = random.Random(seed)
        self.skill = SKILLS[skill]
        self.reset()

    def reset(self):
        self.search = None
        self.solutions = []
        self.plan = None
        self.goal_x = None
        self.shots = 0
        self.target_x = None
        self.hp_seen = None
        self.wait = self.skill["think"]

    def update(self, game):
        tank = game.tanks[self.index]
        foe = game.other(tank)
        if game.phase != "play" or not tank.alive or not foe.alive:
            tank.charge = None
            tank.moving = 0
            return
        if self.hp_seen is not None and tank.hp < self.hp_seen and self.rng.random() < self.skill["dodge"]:
            self._relocate(tank, foe)
        self.hp_seen = tank.hp
        if self.target_x is None or abs(foe.x - self.target_x) > RETARGET:
            self.target_x, self.shots, self.plan = foe.x, 0, None
        if self.goal_x is not None:
            if abs(tank.x - self.goal_x) < 0.5 or not tank.drive(1 if self.goal_x > tank.x else -1, game.ground):
                self.goal_x = None
                self.plan = None
            return
        tank.moving = 0
        if self.plan is None:
            self._think(game, tank, foe)
            return
        angle, power = self.plan
        diff = angle - tank.angle
        tank.aim(max(-AIM_SPEED, min(AIM_SPEED, diff)))
        if abs(diff) > AIM_SPEED or tank.cooldown > 0:
            return
        if self.wait > 0:
            self.wait -= 1
            return
        goal = (power - MIN_POWER) / (MAX_POWER - MIN_POWER)
        tank.charge = (tank.charge or 0.0) + 1.0 / CHARGE_TICKS
        if tank.charge >= goal:
            game.fire(tank, power)
            self.shots += 1
            self.plan = None
            self.wait = self.skill["think"]

    def _think(self, game, tank, foe):
        if self.search is None:
            self.solutions = []
            self.search = _search(game, tank, foe, self.solutions)
        if next(self.search, StopIteration) is not StopIteration:
            return
        self.search = None
        good = [s for s in self.solutions if s[0] <= GOOD_MISS]
        if not good and min(self.solutions)[0] > MOVE_MISS and self.rng.random() < 0.7:
            self._relocate(tank, foe)
            return
        miss, elevation, power = self.rng.choice(good) if good else min(self.solutions)
        spread = self.skill["learn"] ** self.shots
        elevation += self.rng.gauss(0, self.skill["angle"] * spread)
        power += self.rng.gauss(0, self.skill["power"] * spread)
        angle = elevation if foe.x >= tank.x else 180 - elevation
        self.plan = (min(MAX_ANGLE, max(MIN_ANGLE, angle)),
                     min(MAX_POWER, max(MIN_POWER, power)))

    def _relocate(self, tank, foe):
        away = -1 if foe.x > tank.x else 1
        step = self.rng.uniform(4, 10) * (away if self.rng.random() < 0.7 else -away)
        lo, hi = TANK_HALF + 1, WIDTH - 2 - TANK_HALF
        goal = min(hi, max(lo, tank.x + step))
        if abs(goal - foe.x) < 12:
            goal = tank.x - step
        self.goal_x = min(hi, max(lo, goal))
        self.target_x = None
        self.plan = None
        self.search = None
