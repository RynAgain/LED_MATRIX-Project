"""Demo pilot: dodges predicted threats, leads its shots and plays the capture game."""

from .game import (BEAM_HALF_WIDTH, BULLET_SPEED, DUAL_GAP, MAX_SHOTS, SHIP_MIN_X,
                   SHIP_SPEED)

PLAN_EVERY = 3
HORIZON = 30
STEP = 2
REACH = 16
BULLET_BOX = (3.0, 3.5)
BODY_BOX = (5.0, 5.5)
AIM_TOLERANCE = 2.0
# Let most of the fly-in settle so the demo shows the formation and its dives.
ENTRY_IGNORE_Y = 36
MAX_DELIBERATE_CAPTURES = 1


def _threats(game):
    out = []
    for b in game.bullets:
        out.append((b[0], b[1], b[2], b[3], BULLET_BOX))
    for e in game.enemies:
        if e.alive and e.state != "home":
            out.append((e.x, e.y, e.vx, e.vy, BODY_BOX))
    return out


def _lead_x(e, ship_y):
    t = max(0.0, (ship_y - 3 - e.y) / (BULLET_SPEED + max(0.0, -e.vy)))
    return e.x + e.vx * t


class Bot:
    def __init__(self, allow_capture=True):
        self.allow_capture = allow_capture
        self.target_x = None
        self._tick = 0
        self._captures = 0

    def wants_capture(self, game):
        return (self.allow_capture and self._captures < MAX_DELIBERATE_CAPTURES
                and game.lives >= 3 and not game.ship.dual
                and game.captor() is None and game.freed is None)

    def _danger(self, game, threats, start, goal, capture):
        ship = game.ship
        offsets = [0.0, DUAL_GAP] if ship.dual else [0.0]
        cost = 0.0
        for k in range(STEP, HORIZON + 1, STEP):
            move = goal - start
            reach = k * SHIP_SPEED
            sx = start + max(-reach, min(reach, move))
            for tx, ty, vx, vy, (w, h) in threats:
                px, py = tx + vx * k, ty + vy * k
                if abs(py - ship.y) > h:
                    continue
                if any(abs(px - sx - off) <= w for off in offsets):
                    cost += 4000.0 / k
        for e in game.enemies:
            if e.beam_extent() > 0 and not capture:
                if any(abs(goal + off - e.x) <= BEAM_HALF_WIDTH + 3 for off in offsets):
                    cost += 3000.0
        return cost

    def _aim_target(self, game, capture):
        ship = game.ship
        live = [e for e in game.enemies if e.alive]
        if not live:
            return None
        if capture:
            beamer = next((e for e in live if e.state == "beaming"), None)
            if beamer is not None:
                return beamer.x
        captor = game.captor()
        if captor is not None and captor.state != "home":
            return _lead_x(captor, ship.y)
        if game.freed is not None:
            return None
        attackers = [e for e in live if e.state not in ("home", "entering") and e.y < ship.y - 4]
        pool = attackers or [e for e in live if not e.captive] or live
        target = min(pool, key=lambda e: abs(_lead_x(e, ship.y) - ship.x) - e.y * 0.3)
        return _lead_x(target, ship.y)

    def plan(self, game):
        ship = game.ship
        capture = self.wants_capture(game)
        threats = _threats(game)
        aim = self._aim_target(game, capture)
        best, best_cost = ship.x, None
        lo = max(SHIP_MIN_X, ship.x - REACH)
        hi = min(ship.max_x(), ship.x + REACH)
        x = lo
        while x <= hi + 1e-6:
            cost = self._danger(game, threats, ship.x, x, capture)
            if aim is not None:
                cost += min(abs(x + off - aim) for off in ([0, DUAL_GAP] if ship.dual else [0])) * 6
            cost += abs(x - ship.x) * 0.5
            if best_cost is None or cost < best_cost:
                best, best_cost = x, cost
            x += STEP
        self.target_x = best

    def _should_fire(self, game):
        ship = game.ship
        if len({s[2] for s in game.shots}) >= MAX_SHOTS or ship.cooldown > 0:
            return False
        capture = self.wants_capture(game)
        for hx in ship.hulls():
            in_line = [e for e in game.enemies if e.alive and e.y < ship.y - 3
                       and not (capture and e.escort_of == "beam" or capture and e.state == "beaming")
                       and not (e.state == "entering" and e.y < ENTRY_IGNORE_Y)
                       and abs(_lead_x(e, ship.y) - hx) <= AIM_TOLERANCE + 0.5]
            captives = [e for e in game.enemies if e.alive and e.captive
                        and abs(e.x - hx) <= 3 and e.y - 6 < ship.y]
            if not in_line:
                continue
            nearest = max(in_line, key=lambda e: e.y)
            if any(c.y - 6 > nearest.y for c in captives):
                continue
            if nearest.captive and abs(nearest.x - hx) <= 3 and nearest.state == "home":
                continue
            return True
        return False

    def update(self, game):
        """Steer and shoot for one tick; returns (dx, fire)."""
        ship = game.ship
        if ship.state == "tractored" and ship.timer == 1:
            self._captures += 1
        if not ship.alive:
            return 0, False
        self._tick += 1
        if self.target_x is None or self._tick % PLAN_EVERY == 0:
            self.plan(game)
        dx = self.target_x - ship.x
        step = 0 if abs(dx) < 0.5 else (1 if dx > 0 else -1)
        game.move(step)
        fire = self._should_fire(game)
        if fire:
            game.fire()
        return step, fire
