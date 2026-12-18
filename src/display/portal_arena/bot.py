"""Portal Arena bot: leads its shots, dodges, and sets up portal pairs to shoot round corners."""

import math
import random

from . import game as rules
from .maps import CELL, Arena

FIGHT_RANGE = (14.0, 30.0)
REPLAN_TICKS = 12
SCAN_ANGLES = 48
REACTION_TICKS = 5
RETREAT_TICKS = 40


class Bot:
    def __init__(self, seed=None, aim_error=0.07, portal_bias=0.6):
        self.rng = random.Random(seed)
        self.aim_error = aim_error
        self.portal_bias = portal_bias
        self.goal = None
        self.goal_dist = None
        self.replan = 0
        self.seen = 0
        self.faces = []
        self.scan_from = None
        self.last_hp = None
        self.retreat = 0

    def update(self, game, pid):
        """(dx, dy, fire_angle or None, (portal_kind, angle) or None) for this tick."""
        me, foe = game.players[pid], game.players[1 - pid]
        if not me.alive or game.over:
            self.goal = None
            return 0, 0, None, None
        if self.last_hp is not None and me.hp < self.last_hp:
            self.retreat = RETREAT_TICKS
            self.replan = 0
        self.last_hp = me.hp
        self.retreat = max(0, self.retreat - 1)
        a = game.arena
        sees = foe.alive and a.sight(me.x, me.y, foe.x, foe.y)
        self.seen = self.seen + 1 if sees else 0
        self.replan -= 1
        if self.replan <= 0 or self.scan_from != a.cell_of(me.x, me.y):
            self._scan(game, me)
        fire = self._aim(game, me, foe, sees)
        portal = None if fire is not None else self._portal_move(game, me, foe, sees)
        dx, dy = self._steer(game, me, foe, sees)
        return dx, dy, fire, portal

    # --- shooting ---

    def _ready(self, game, me):
        return me.fire_cd == 0 and sum(1 for b in game.bullets if b.owner == me.id) < rules.MAX_BULLETS

    def _jitter(self, angle):
        return angle + self.rng.gauss(0.0, self.aim_error)

    def _aim(self, game, me, foe, sees):
        if not foe.alive or foe.shield > 4 or not self._ready(game, me):
            return None
        angle = self._portal_angle(game, me, foe)
        if angle is not None:
            return self._jitter(angle)
        if sees and self.seen >= REACTION_TICKS:
            d = math.hypot(foe.x - me.x, foe.y - me.y)
            t = d / rules.BULLET_SPEED
            px, py = foe.x + foe.vx * t, foe.y + foe.vy * t
            if not game.arena.sight(me.x, me.y, px, py):
                px, py = foe.x, foe.y
            return self._jitter(math.atan2(py - me.y, px - me.x))
        return None

    def _portal_angle(self, game, me, foe):
        """An angle whose bullet reaches the foe through one of our portals, if any."""
        best = None
        for kind in rules.KINDS:
            entry = game.portal(me.id, kind)
            if entry is None or game.partner(entry) is None:
                continue
            ex, ey = entry.center
            if not game.arena.sight(me.x, me.y, ex - entry.nx * 0.1, ey - entry.ny * 0.1):
                continue
            for off in (-1.2, -0.6, 0.0, 0.6, 1.2):
                tx, ty = ex - entry.ny * off, ey + entry.nx * off
                angle = math.atan2(ty - me.y, tx - me.x)
                hit = self._hits(game, me, foe, angle)
                if hit is not None and (best is None or hit < best[0]):
                    best = (hit, angle)
        return None if best is None else best[1]

    def _hits(self, game, me, foe, angle):
        for i, (x, y, hops) in enumerate(game.trace(me.id, me.x, me.y, angle, 50)):
            fx, fy = foe.x + foe.vx * (i + 1), foe.y + foe.vy * (i + 1)
            if math.hypot(x - fx, y - fy) < rules.HIT_RADIUS * 0.9:
                return i if hops > 0 else None
            if hops == 0 and math.hypot(x - me.x, y - me.y) > 3 and math.hypot(x - foe.x, y - foe.y) < 2.5:
                return None
        return None

    # --- portals ---

    def _scan(self, game, me):
        """Wall faces a portal shot from here can reach, with the angle that gets there."""
        self.replan = REPLAN_TICKS
        self.scan_from = game.arena.cell_of(me.x, me.y)
        seen = {}
        for i in range(SCAN_ANGLES):
            angle = 2 * math.pi * i / SCAN_ANGLES
            face = game.trace_portal(me.x, me.y, angle)
            if face is not None and face not in seen:
                seen[face] = angle
        self.faces = list(seen.items())

    def _exit_value(self, game, face, foe):
        gx, gy, nx, ny = face
        ox, oy = Arena.center(gx + nx, gy + ny)
        d = math.hypot(foe.x - ox, foe.y - oy)
        if d < 6 or not game.arena.sight(ox, oy, foe.x, foe.y):
            return None
        facing = ((foe.x - ox) * nx + (foe.y - oy) * ny) / d
        return facing * 2 - d / 40

    def _portal_move(self, game, me, foe, sees):
        if me.portal_cd or not foe.alive or not self.faces:
            return None
        if any(s.owner == me.id for s in game.portal_shots):
            return None
        if sees and self.rng.random() > self.portal_bias:
            return None
        current = {k: game.portal(me.id, k) for k in rules.KINDS}
        exit_kind = None
        for k, p in current.items():
            if p is not None and self._exit_value(game, p.face, foe) is not None:
                exit_kind = k
        if exit_kind is None:
            scored = [(self._exit_value(game, f, foe), f, ang) for f, ang in self.faces]
            scored = [s for s in scored if s[0] is not None]
            if not scored:
                return None
            _, face, angle = max(scored, key=lambda s: s[0])
            kind = self._older_kind(current)
            if not game.can_open(me.id, kind, face):
                return None
            return kind, angle
        entry_kind = "B" if exit_kind == "A" else "A"
        exit_face = current[exit_kind].face
        entry = current[entry_kind]
        if entry is not None and self._reachable(game, me, entry):
            return None
        options = [(f, ang) for f, ang in self.faces if f != exit_face and game.can_open(me.id, entry_kind, f)]
        if not options:
            return None
        face, angle = min(options, key=lambda fa: self._face_dist(me, fa[0]))
        return entry_kind, angle

    @staticmethod
    def _older_kind(current):
        """The kind to re-place: a missing one first, else the older portal."""
        a, b = current["A"], current["B"]
        if a is None or b is None:
            return "A" if a is None else "B"
        return "A" if a.age >= b.age else "B"

    @staticmethod
    def _face_dist(me, face):
        gx, gy, nx, ny = face
        cx, cy = Arena.center(gx, gy)
        return math.hypot(cx + nx * CELL / 2 - me.x, cy + ny * CELL / 2 - me.y)

    def _reachable(self, game, me, portal):
        ex, ey = portal.center
        return math.hypot(ex - me.x, ey - me.y) < 40 and game.arena.sight(
            me.x, me.y, ex - portal.nx * 0.1, ey - portal.ny * 0.1
        )

    # --- movement ---

    def _steer(self, game, me, foe, sees):
        threat = self._threat(game, me)
        if threat is not None:
            return threat
        a = game.arena
        here = a.cell_of(me.x, me.y)
        goal = self._escape_goal(game, me, foe, sees)
        if goal is not None:
            return goal
        if self.goal is None or self.replan == REPLAN_TICKS or here == self.goal:
            self._choose_goal(game, me, foe)
        if self.goal is None:
            return 0, 0
        return self._follow(game, me, here)

    def _escape_goal(self, game, me, foe, sees):
        """Just after being hit with the foe in view, run into one of our own portals."""
        if not self.retreat or not sees or me.tp_cd:
            return None
        here = game.arena.cell_of(me.x, me.y)
        for kind in rules.KINDS:
            p = game.portal(me.id, kind)
            if p is None or game.partner(p) is None:
                continue
            if here == p.exit_cell:
                cx, cy = p.center
                return self._toward(me, cx - p.nx * 0.5, cy - p.ny * 0.5, axis_hint=(p.nx, p.ny))
            dist = game.arena.distances(p.exit_cell)
            if dist.get(here, 99) <= 4:
                self.goal, self.goal_dist = p.exit_cell, dist
                return self._follow(game, me, here)
        return None

    def _choose_goal(self, game, me, foe):
        a = game.arena
        here = a.cell_of(me.x, me.y)
        reach = a.distances(here)
        if not foe.alive:
            target = self.rng.choice(list(reach))
        else:
            lo, hi = FIGHT_RANGE
            if self.retreat:
                lo, hi = 30.0, 99.0
            best, target = None, here
            for cell, steps in reach.items():
                cx, cy = Arena.center(*cell)
                d = math.hypot(foe.x - cx, foe.y - cy)
                view = a.sight(cx, cy, foe.x, foe.y)
                cost = steps * 0.4 + (0 if lo <= d <= hi else min(abs(d - lo), abs(d - hi)) / 3)
                cost += (4 if view else 0) if self.retreat else (0 if view else 3)
                cost += self.rng.random() * 2
                if best is None or cost < best:
                    best, target = cost, cell
        self.goal = target
        self.goal_dist = a.distances(target)

    def _follow(self, game, me, here):
        dist = self.goal_dist or {}
        best = here
        for c in ((here[0] + 1, here[1]), (here[0] - 1, here[1]), (here[0], here[1] + 1), (here[0], here[1] - 1)):
            if dist.get(c, 99) < dist.get(best, 99):
                best = c
        cx, cy = Arena.center(*best)
        return self._toward(me, cx, cy)

    @staticmethod
    def _toward(me, x, y, axis_hint=None):
        dx, dy = x - me.x, y - me.y
        if axis_hint is not None:
            return -axis_hint[0] if axis_hint[0] else _sign(dx, 0.3), -axis_hint[1] if axis_hint[1] else _sign(dy, 0.3)
        sx, sy = _sign(dx, 0.3), _sign(dy, 0.3)
        if sx and sy:
            if abs(dx) > abs(dy):
                sy = _sign(dy, 0.8)
            else:
                sx = _sign(dx, 0.8)
        return sx, sy

    def _threat(self, game, me):
        """Sidestep an enemy bullet that would hit within a few ticks."""
        for b in game.bullets:
            if b.owner == me.id:
                continue
            ghost = rules.Bullet(b.x, b.y, b.vx, b.vy, b.owner)
            ghost.hops, ghost.travelled = b.hops, b.travelled
            for _ in range(10):
                if not game.step_bullet(ghost):
                    break
                if math.hypot(ghost.x - me.x, ghost.y - me.y) < rules.HIT_RADIUS + 1.0:
                    if self.rng.random() < 0.35:
                        return None
                    vx, vy = ghost.vx, ghost.vy
                    for sx, sy in ((-vy, vx), (vy, -vx)):
                        n = math.hypot(sx, sy) or 1
                        ux, uy = _sign(sx / n, 0.4), _sign(sy / n, 0.4)
                        if game._free(me.x + ux * rules.MOVE_SPEED * 2, me.y + uy * rules.MOVE_SPEED * 2):
                            return ux, uy
                    return None
        return None


def _sign(v, dead):
    return 0 if abs(v) < dead else (1 if v > 0 else -1)
