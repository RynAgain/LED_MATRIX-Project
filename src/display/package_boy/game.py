"""Package Boy simulation: one route a day, Monday to Sunday.

Advance only with :meth:`Game.step` at ``TIMESTEP``.
"""

import math
import random
from collections import namedtuple
from dataclasses import dataclass

from .street import LEFT, RIGHT, ROAD_X0, ROAD_X1, ROUTE_END, ROUTE_START, BUSH_R, Street
from .vec import centered, contains, overlaps

TICK_RATE = 60
TIMESTEP = 1.0 / TICK_RATE
DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
DAY_NAMES = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")

VAN_W, VAN_H = 5.0, 8.0
VAN_MIN_X, VAN_MAX_X = ROAD_X0 + VAN_W / 2 + 0.5, ROAD_X1 - VAN_W / 2 - 0.5
CRUISE, FAST, SLOW = 16.0, 25.0, 8.0
SPEED_ACCEL = 30.0
STEER_SPEED = 28.0
STEER_ACCEL = 220.0
LIVES = 3
INVINCIBLE = 2.0
CRASH_STUN = 0.6
BUMP_TIME = 0.5

THROW_SPEED = 22.0          # sideways
THROW_LEAD = 4.0            # forward, on top of the van's speed
FLIGHT = 0.45
ARC = 4.0
REACH = THROW_SPEED * FLIGHT
THROW_COOLDOWN = 0.25
START_PACKAGES = 12
MAX_PACKAGES = 15
RESTOCK = 5

ONCOMING_SPEED = 20.0
WAKE_AHEAD = 70.0           # hazards start moving this far in front of the van
DOG_SPEED = 18.0
DOG_WAKE = 22.0
PIRATE_HIT = 3.0
PIRATE_LEAD = 8.0
ROCKET_SPEED = 24.0

INTRO_TIME = 1.8
SUMMARY_TIME = 3.5

PORCH, MAILBOX, LAWN, BUSH, WINDOW, MISSED, STOLEN = (
    "porch", "mailbox", "lawn", "bush", "window", "missed", "stolen")
STARS = {PORCH: 5, MAILBOX: 4, LAWN: 3, BUSH: 2, WINDOW: 1, MISSED: 1, STOLEN: 1}
POINTS = {PORCH: 250, MAILBOX: 200, LAWN: 100, BUSH: 50, WINDOW: 0}
# Non-customer houses: the classic paperboy vandalism bonus.
VANDAL_POINTS = {WINDOW: 200, MAILBOX: 100}
PIRATE_POINTS = 300
DOG_POINTS = 50
ROCKET_POINTS = 1000

INTRO, DRIVE, SUMMARY, OVER = "intro", "drive", "summary", "over"
WEEK_DONE, CRASHED_OUT, NO_CUSTOMERS = "week", "crashed", "customers"

Input = namedtuple("Input", "steer gas brake throw_left throw_right", defaults=(0.0, False, False, False, False))


@dataclass(frozen=True)
class Event:
    kind: str
    x: float = 0.0
    y: float = 0.0
    value: int = 0
    detail: str = ""


class Van:
    def __init__(self):
        self.x, self.y = ROAD_X0 + 14.0, 0.0
        self.vx, self.speed = 0.0, 0.0
        self.stun = self.invincible = self.bump = self.cooldown = 0.0

    def rect(self):
        return centered(self.x, self.y, VAN_W, VAN_H)


class Package:
    def __init__(self, x, y, side, speed):
        self.x, self.y = x, y
        self.vx, self.vy = side * THROW_SPEED, speed + THROW_LEAD
        self.age = 0.0

    def height(self):
        t = self.age / FLIGHT
        return 4.0 * ARC * t * (1.0 - t)


class Hazard:
    """Road traffic and dogs. ``kind`` is car, parked, dog or pothole."""

    def __init__(self, kind, x, y, color=0):
        self.kind, self.x, self.y, self.color = kind, x, y, color
        self.vx = self.vy = 0.0
        self.awake = False
        self.scared = False

    def rect(self):
        if self.kind in ("car", "parked"):
            return centered(self.x, self.y, 5.0, 8.0)
        if self.kind == "dog":
            return centered(self.x, self.y, 3.0, 2.0)
        return centered(self.x, self.y, 3.0, 2.0)


class Pirate:
    """Lurks on the front path, just before the porch, waiting for a package."""

    def __init__(self, house):
        self.house = house
        px, py = house.porch_center
        self.x, self.y = px + house.side * -3.0, py - PIRATE_LEAD
        self.bonked = False
        self.run = 0.0


class Rocket:
    def __init__(self, y, direction):
        self.x = -6.0 if direction > 0 else 70.0
        self.y, self.direction = y, direction
        self.hit = False


class Game:
    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.street = Street(self.rng.random())
        self.day = 0
        self.lives = LIVES
        self.score = 0
        self.week_stars = []
        self.result = None
        self.tick = 0
        self.prev = Input()
        self._start_day()

    # -- state ---------------------------------------------------------

    def _start_day(self):
        self.van = Van()
        self.packages = START_PACKAGES
        self.flying = []
        self.outcomes = {}           # house index -> outcome
        self.broken = set()
        self.knocked = set()
        self.bundles = []
        self.hazards = []
        self.pirates = []
        self.rocket = None
        self.rocket_y = self.rng.uniform(ROUTE_START + 60.0, ROUTE_END - 80.0)
        self.phase, self.timer = INTRO, INTRO_TIME
        self.cancelled = self.restored = 0
        self._populate()

    def _populate(self):
        rng, d = self.rng, self.day
        y = ROUTE_START + 30.0
        while y < ROUTE_END - 30.0:
            roll = rng.random()
            car, parked, pothole = 0.10 + 0.03 * d, 0.08 + 0.02 * d, 0.10
            if roll < car:
                # Oncoming traffic keeps to its own (left) lane.
                self.hazards.append(Hazard("car", rng.uniform(VAN_MIN_X, ROAD_X0 + 9.0), y,
                                           rng.randrange(4)))
            elif roll < car + parked:
                x = VAN_MIN_X if rng.random() < 0.5 else VAN_MAX_X
                self.hazards.append(Hazard("parked", x, y, rng.randrange(4)))
            elif roll < car + parked + pothole:
                self.hazards.append(Hazard("pothole", rng.uniform(VAN_MIN_X, VAN_MAX_X), y))
            if rng.random() < 0.2:
                self.bundles.append([rng.uniform(VAN_MIN_X + 1, VAN_MAX_X - 1), y + 10.0])
            y += rng.uniform(22.0, 34.0) - d
        for h in self.street.houses:
            if h.customer and rng.random() < 0.10 + 0.04 * d:
                self.pirates.append(Pirate(h))
            elif rng.random() < 0.06 + 0.02 * d:
                dog = Hazard("dog", h.mailbox[0] - h.side * 2.0, h.y0 + 4.0)
                dog.side = h.side
                self.hazards.append(dog)

    def rating(self):
        stars = self.week_stars + [STARS[o] for o in self.outcomes.values()]
        return sum(stars) / len(stars) if stars else 5.0

    def delivered_today(self):
        return sum(1 for o in self.outcomes.values() if o not in (MISSED, STOLEN))

    def customers_today(self):
        return len(self.street.customers())

    # -- step ----------------------------------------------------------

    def step(self, inp):
        self.tick += 1
        dt = TIMESTEP
        events = []
        pressed_l = inp.throw_left and not self.prev.throw_left
        pressed_r = inp.throw_right and not self.prev.throw_right
        self.prev = inp
        if self.phase == INTRO:
            self.timer -= dt
            if self.timer <= 0.0:
                self.phase = DRIVE
                self.van.speed = CRUISE
                events.append(Event("go"))
        elif self.phase == DRIVE:
            self._drive(inp, pressed_l, pressed_r, dt, events)
        elif self.phase == SUMMARY:
            self.timer -= dt
            if self.timer <= 0.0:
                self._next_day(events)
        return events

    def _drive(self, inp, pressed_l, pressed_r, dt, events):
        van = self.van
        for attr in ("stun", "invincible", "bump", "cooldown"):
            setattr(van, attr, max(0.0, getattr(van, attr) - dt))
        if van.stun > 0.0:
            target_speed, steer = 0.0, 0.0
        else:
            target_speed = FAST if inp.gas else SLOW if inp.brake else CRUISE
            steer = max(-1.0, min(1.0, inp.steer))
        if van.bump > 0.0:
            target_speed = min(target_speed, SLOW)
        van.speed = _towards(van.speed, target_speed, SPEED_ACCEL * dt)
        van.vx = _towards(van.vx, steer * STEER_SPEED, STEER_ACCEL * dt)
        van.x = max(VAN_MIN_X, min(VAN_MAX_X, van.x + van.vx * dt))
        van.y += van.speed * dt

        if van.stun <= 0.0:
            for side, pressed in ((LEFT, pressed_l), (RIGHT, pressed_r)):
                if pressed:
                    self._throw(side, events)

        self._move_hazards(dt, events)
        self._move_packages(dt, events)
        self._pirates(dt, events)
        self._rocket(dt, events)
        self._collide(events)
        self._pass_houses(events)
        if self.phase == DRIVE and van.y > ROUTE_END:
            self._end_day(events)

    def _throw(self, side, events):
        van = self.van
        if van.cooldown > 0.0:
            return
        if self.packages <= 0:
            events.append(Event("empty", van.x, van.y))
            van.cooldown = THROW_COOLDOWN
            return
        self.packages -= 1
        van.cooldown = THROW_COOLDOWN
        self.flying.append(Package(van.x + side * VAN_W / 2, van.y, side, van.speed))
        events.append(Event("throw", van.x, van.y, side))

    def _move_hazards(self, dt, events):
        van = self.van
        for hz in self.hazards:
            ahead = hz.y - van.y
            if hz.kind == "car":
                if not hz.awake and ahead < WAKE_AHEAD:
                    hz.awake, hz.vy = True, -ONCOMING_SPEED
            elif hz.kind == "dog" and not hz.awake and -2.0 < ahead < DOG_WAKE:
                hz.awake = True
                hz.vx = -hz.side * DOG_SPEED
                events.append(Event("bark", hz.x, hz.y))
            hz.x += hz.vx * dt
            hz.y += hz.vy * dt
        self.hazards = [hz for hz in self.hazards
                        if hz.y > van.y - 40.0 and -8.0 < hz.x < 72.0]

    def _move_packages(self, dt, events):
        still = []
        for p in self.flying:
            p.age += dt
            p.x += p.vx * dt
            p.y += p.vy * dt
            if self.rocket and not self.rocket.hit and p.height() > 2.0 \
                    and abs(p.x - self.rocket.x) < 3.0 and abs(p.y - self.rocket.y) < 2.5:
                self.rocket.hit = True
                self.score += ROCKET_POINTS
                events.append(Event("rocket_hit", p.x, p.y, ROCKET_POINTS))
                continue
            if p.age >= FLIGHT:
                self._land(p, events)
            else:
                still.append(p)
        self.flying = still

    def _land(self, p, events):
        x, y = p.x, p.y
        for pirate in self.pirates:
            if not pirate.bonked and math.hypot(pirate.x - x, pirate.y - y) < PIRATE_HIT:
                pirate.bonked = True
                self.score += PIRATE_POINTS
                events.append(Event("pirate_bonk", pirate.x, pirate.y, PIRATE_POINTS))
                return
        for hz in self.hazards:
            if hz.kind == "dog" and not hz.scared and math.hypot(hz.x - x, hz.y - y) < 3.0:
                hz.scared, hz.vx = True, hz.side * DOG_SPEED * 1.5
                self.score += DOG_POINTS
                events.append(Event("dog_scared", hz.x, hz.y, DOG_POINTS))
                return
        for h in self.street.houses:
            mx, my = h.mailbox
            if abs(mx - x) < 1.5 and abs(my - y) < 1.5:
                self._hit(h, MAILBOX, x, y, events)
                return
        h = self.street.house_at(x, y)
        if h is None:
            events.append(Event("thud", x, y))
            return
        if contains(h.porch, x, y, 0.5):
            kind = PORCH
        elif contains(h.rect, x, y):
            kind = WINDOW
        elif any(math.hypot(b.x - x, b.y - y) < BUSH_R + 0.5 for b in h.bushes):
            kind = BUSH
        else:
            kind = LAWN
        self._hit(h, kind, x, y, events)

    def _hit(self, h, kind, x, y, events):
        if kind == WINDOW:
            self.broken.add(h.index)
        if kind == MAILBOX:
            self.knocked.add(h.index)
        if not h.customer:
            points = VANDAL_POINTS.get(kind, 0)
            self.score += points
            events.append(Event("vandal" if points else "thud", x, y, points, kind))
            return
        if h.index in self.outcomes:
            if kind == WINDOW:
                self.outcomes[h.index] = WINDOW
                events.append(Event("complaint", x, y, 1, kind))
            else:
                events.append(Event("thud", x, y))
            return
        pirate = next((pt for pt in self.pirates if pt.house is h and not pt.bonked), None)
        if pirate is not None and kind != WINDOW:
            self.outcomes[h.index] = STOLEN
            pirate.run = 1.0
            events.append(Event("stolen", pirate.x, pirate.y, 1, kind))
            return
        self.outcomes[h.index] = kind
        self.score += POINTS[kind]
        events.append(Event("complaint" if kind == WINDOW else "delivered", x, y, STARS[kind], kind))

    def _pirates(self, dt, events):
        for pt in self.pirates:
            if pt.bonked or pt.run > 0.0:
                pt.x += pt.house.side * 20.0 * dt
        self.pirates = [pt for pt in self.pirates if -6.0 < pt.x < 70.0]

    def _rocket(self, dt, events):
        van = self.van
        if self.rocket is None and self.rocket_y is not None and van.y > self.rocket_y:
            self.rocket = Rocket(van.y + 34.0, 1 if self.rng.random() < 0.5 else -1)
            self.rocket_y = None
            events.append(Event("rocket", self.rocket.x, self.rocket.y))
        if self.rocket:
            r = self.rocket
            r.x += r.direction * ROCKET_SPEED * dt
            r.y += van.speed * dt
            if not -8.0 < r.x < 72.0:
                self.rocket = None

    def _collide(self, events):
        van = self.van
        vr = van.rect()
        for b in list(self.bundles):
            if contains(vr, b[0], b[1], 1.0):
                self.bundles.remove(b)
                self.packages = min(MAX_PACKAGES, self.packages + RESTOCK)
                events.append(Event("restock", b[0], b[1], RESTOCK))
        if van.invincible > 0.0:
            return
        for hz in self.hazards:
            if not overlaps(vr, hz.rect()):
                continue
            if hz.kind == "pothole":
                if van.bump <= 0.0:
                    van.bump = BUMP_TIME
                    events.append(Event("pothole", hz.x, hz.y))
                continue
            self.lives -= 1
            van.stun, van.invincible = CRASH_STUN, INVINCIBLE
            van.speed, van.vx = 0.0, 0.0
            self.hazards.remove(hz)
            events.append(Event("crash", van.x, van.y, self.lives, hz.kind))
            if self.lives <= 0:
                self.phase, self.result = OVER, CRASHED_OUT
                events.append(Event("over", detail=CRASHED_OUT))
            return

    def _pass_houses(self, events):
        """A customer whose porch is well behind the van was missed."""
        behind = self.van.y - 16.0
        for h in self.street.customers():
            if h.index not in self.outcomes and h.porch.y1 < behind:
                self.outcomes[h.index] = MISSED
                events.append(Event("missed", *h.porch_center, 1))

    # -- days ----------------------------------------------------------

    def _end_day(self, events):
        for h in self.street.customers():
            self.outcomes.setdefault(h.index, MISSED)
        customers = self.street.customers()
        perfect = bool(customers) and all(STARS[self.outcomes[h.index]] >= 4 for h in customers)
        if perfect:
            for h in self.street.houses:
                if h.was_customer and not h.customer:
                    h.customer, h.was_customer = True, False
                    self.restored += 1
        else:
            for h in customers:
                if STARS[self.outcomes[h.index]] <= 2:
                    h.customer, h.was_customer = False, True
                    self.cancelled += 1
        self.perfect = perfect
        self.week_stars += [STARS[o] for o in self.outcomes.values()]
        self.phase, self.timer = SUMMARY, SUMMARY_TIME
        events.append(Event("day_end", value=self.day))

    def _next_day(self, events):
        if not self.street.customers():
            self.phase, self.result = OVER, NO_CUSTOMERS
        elif self.day == len(DAYS) - 1:
            self.phase, self.result = OVER, WEEK_DONE
        else:
            self.day += 1
            self._start_day()
            events.append(Event("day_start", value=self.day))
            return
        events.append(Event("over", detail=self.result))


def _towards(v, target, step):
    if abs(target - v) <= step:
        return target
    return v + math.copysign(step, target - v)

