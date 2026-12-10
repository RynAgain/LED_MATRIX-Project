"""Driver for the attract demo: dodges traffic, aims for porches, sometimes misses."""

import random

from .game import (DRIVE, FLIGHT, REACH, STEER_SPEED, THROW_LEAD, VAN_H, VAN_MAX_X, VAN_MIN_X,
                   VAN_W, Input)
from .street import LEFT, RIGHT
from .vec import contains

LOOK_AHEAD = 30.0


class Bot:
    def __init__(self, skill=0.8, seed=None):
        self.skill = skill
        self.rng = random.Random(seed)
        self.aim_error = 0.0
        self.sloppy = False
        # Targets with a package already on the way: (kind, house index).
        self.thrown = set()
        self.target = None
        self.held = False

    def think(self, game):
        if game.phase != DRIVE:
            self.held = False
            self.thrown.clear()
            return Input()
        van = game.van
        target = self._next_target(game)
        if (target and target[3]) != (self.target and self.target[3]):
            self.target = target
            # Mostly on the porch; now and then a sloppy throw for variety.
            self.aim_error = max(-1.2, min(1.2, self.rng.gauss(0.0, 0.6)))
            self.sloppy = self.rng.random() < 0.5 * (1.0 - self.skill)

        want_x, throw_side = van.x, None
        if target is not None:
            tx, ty, side, _ = target
            want_x = tx - side * (REACH + VAN_W / 2) + self.aim_error
            if abs(ty - (van.y + _lead(van))) < 1.5 and (self.sloppy or self._lands_on_lot(game, side, ty)):
                throw_side = side
        if game.packages < 4 and game.bundles:
            ahead = [b for b in game.bundles if 4.0 < b[1] - van.y < 40.0]
            if ahead:
                want_x = ahead[0][0]

        brake = False
        if target is not None:
            # Slow down when the next porch is coming up before we can line up.
            ahead = target[1] - van.y - _lead(van)
            if ahead > 0.0 and ahead / max(van.speed, 1.0) < abs(want_x - van.x) / STEER_SPEED + 0.15:
                brake = True
        danger = self._danger(game, want_x)
        if danger is not None:
            want_x, brake = danger[0], brake or danger[1]

        steer = max(-1.0, min(1.0, (want_x - van.x) / 2.0))
        press = throw_side is not None and not self.held
        self.held = press
        if press:
            self.thrown.add(target[3])
        return Input(steer=steer, brake=brake,
                     throw_left=press and throw_side == LEFT,
                     throw_right=press and throw_side == RIGHT)

    def _next_target(self, game):
        """The nearest customer porch (or pirate) that can still be reached."""
        van = game.van
        lead = _lead(van)
        best = None
        for h in game.street.customers():
            if h.index in game.outcomes:
                continue
            pirate = next((p for p in game.pirates if p.house is h and not p.bonked), None)
            if pirate is not None and ("pirate", h.index) not in self.thrown:
                (x, y), key = (pirate.x, pirate.y), ("pirate", h.index)
            else:
                (x, y), key = h.porch_center, ("porch", h.index)
            if key in self.thrown or y - van.y < lead - 1.5:
                continue
            if best is None or y < best[1]:
                best = (x, y, h.side, key)
        if best and best[1] - van.y > 60.0:
            return None
        return best

    def _lands_on_lot(self, game, side, y):
        """Throws from wherever we are if it would land short of the house itself."""
        x = game.van.x + side * (REACH + VAN_W / 2)
        h = game.street.house_at(x, y)
        return h is not None and h.customer and not contains(h.rect, x, y, 0.5)

    def _danger(self, game, want_x):
        """Picks the clear lane nearest the aim when something solid is coming up."""
        van = game.van
        threats = []
        for hz in game.hazards:
            if hz.kind == "pothole" and self.skill < 0.5:
                continue
            ahead = hz.y - van.y
            closing = van.speed - hz.vy
            if not -VAN_H < ahead < LOOK_AHEAD:
                continue
            t = max(0.0, (ahead - VAN_H) / closing) if closing > 0.0 else 0.0
            w = hz.rect().x1 - hz.rect().x0
            # Where it will be when we reach it, and everywhere it passes on the way.
            x0, x1 = sorted((hz.x, hz.x + hz.vx * min(t, 1.5)))
            threats.append((x0 - w / 2, x1 + w / 2, t, hz.kind))
        if not threats:
            return None
        margin = VAN_W / 2 + 0.8

        def clear(lx, path_from=None):
            lo, hi = (lx, lx) if path_from is None else sorted((lx, path_from))
            return all(hi + margin < a or lo - margin > b for a, b, _, _ in threats)

        if clear(want_x, van.x):
            return None
        lanes = [VAN_MIN_X + i * (VAN_MAX_X - VAN_MIN_X) / 16 for i in range(17)]
        open_lanes = [lx for lx in lanes if clear(lx)]
        if not open_lanes:
            return van.x, True
        best = min(open_lanes, key=lambda lx: (not clear(lx, van.x), abs(lx - want_x)))
        soon = min(t for _, _, t, _ in threats)
        reach = abs(best - van.x) / 25.0
        return best, reach > soon or not clear(best, van.x)

def _lead(van):
    """How far ahead of the van a package thrown now comes down."""
    return (van.speed + THROW_LEAD) * FLIGHT
