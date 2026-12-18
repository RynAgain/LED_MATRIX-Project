"""Portal Arena rules: two players, a gun each and a pair of portals each.

Portals open on the wall face a portal shot lands on. Your own pair carries
you and your bullets from one face to the other, turned so you leave facing
out of the exit wall; the opponent's portals are plain wall to you.
"""

import math
import random
from collections import Counter

from .maps import Arena, CELL

MOVE_SPEED = 0.85
BOX = 1.45
BULLET_SPEED = 2.4
BULLET_RANGE = 120.0
MAX_BULLETS = 2
MAX_HOPS = 3
FIRE_COOLDOWN = 10
PORTAL_SHOT_SPEED = 4.0
PORTAL_SHOT_RANGE = 90.0
PORTAL_COOLDOWN = 18
MAX_HP = 2
HIT_RADIUS = 2.0
RESPAWN_TICKS = 30
SHIELD_TICKS = 45
TELEPORT_COOLDOWN = 8
ENTRY_SLACK = 1.0
WIN_SCORE = 5
KINDS = ("A", "B")


class Event:
    __slots__ = ("kind", "x", "y", "owner", "data")

    def __init__(self, kind, x, y, owner=None, data=None):
        self.kind, self.x, self.y, self.owner, self.data = kind, x, y, owner, data

    def __repr__(self):
        return "Event(%s, %.1f, %.1f, %s)" % (self.kind, self.x, self.y, self.owner)


class Portal:
    __slots__ = ("owner", "kind", "gx", "gy", "nx", "ny", "age")

    def __init__(self, owner, kind, gx, gy, nx, ny):
        self.owner, self.kind = owner, kind
        self.gx, self.gy, self.nx, self.ny = gx, gy, nx, ny
        self.age = 0

    @property
    def face(self):
        return self.gx, self.gy, self.nx, self.ny

    @property
    def center(self):
        cx, cy = Arena.center(self.gx, self.gy)
        return cx + self.nx * CELL / 2, cy + self.ny * CELL / 2

    @property
    def exit_cell(self):
        return self.gx + self.nx, self.gy + self.ny


class Bullet:
    __slots__ = ("x", "y", "vx", "vy", "owner", "travelled", "hops", "px", "py")

    def __init__(self, x, y, vx, vy, owner):
        self.x, self.y, self.vx, self.vy, self.owner = x, y, vx, vy, owner
        self.px, self.py = x, y
        self.travelled = 0.0
        self.hops = 0


class PortalShot:
    __slots__ = ("x", "y", "vx", "vy", "owner", "kind", "travelled", "px", "py")

    def __init__(self, x, y, vx, vy, owner, kind):
        self.x, self.y, self.vx, self.vy, self.owner, self.kind = x, y, vx, vy, owner, kind
        self.px, self.py = x, y
        self.travelled = 0.0


class Player:
    def __init__(self, pid, x, y):
        self.id = pid
        self.x, self.y = x, y
        self.vx = self.vy = 0.0
        self.fx, self.fy = (1.0, 0.0) if pid == 0 else (-1.0, 0.0)
        self.hp = MAX_HP
        self.alive = True
        self.respawn = 0
        self.shield = SHIELD_TICKS
        self.fire_cd = 0
        self.portal_cd = 0
        self.tp_cd = 0
        self.score = 0
        self.next_kind = "A"


def rotation(n_in, n_out):
    """(cos, sin) turning the into-wall direction -n_in onto n_out."""
    ax, ay = -n_in[0], -n_in[1]
    bx, by = n_out
    return ax * bx + ay * by, ax * by - ay * bx


def rotate(c, s, x, y):
    return c * x - s * y, s * x + c * y


class Game:
    def __init__(self, seed=None, arena=0):
        self.rng = random.Random(seed)
        self.arena = Arena(arena)
        self.players = [Player(i, *Arena.center(*self.arena.spawns[i])) for i in (0, 1)]
        self.portals = {}
        self.bullets = []
        self.portal_shots = []
        self.tick_no = 0
        self.over = False
        self.winner = None
        self.stats = Counter()

    # --- portals ---

    def portal(self, owner, kind):
        return self.portals.get((owner, kind))

    def partner(self, portal):
        return self.portals.get((portal.owner, "B" if portal.kind == "A" else "A"))

    def portal_on(self, face):
        for p in self.portals.values():
            if p.face == face:
                return p
        return None

    def crossed_face(self, x0, y0, x1, y1):
        """The wall face (gx, gy, nx, ny) entered moving from an open point to a wall point."""
        a = self.arena
        c0x, c0y = a.cell_of(x0, y0)
        gx, gy = a.cell_of(x1, y1)
        dx, dy = max(-1, min(1, c0x - gx)), max(-1, min(1, c0y - gy))
        if dx and dy:
            if not a.wall(gx + dx, gy):
                dy = 0
            elif not a.wall(gx, gy + dy):
                dx = 0
            else:
                dy = 0
        if not dx and not dy:
            return None
        return gx, gy, dx, dy

    def warp(self, entry, exit_, x, y, vx, vy):
        """Carry a point and velocity from *entry* to *exit_*."""
        c, s = rotation((entry.nx, entry.ny), (exit_.nx, exit_.ny))
        ex, ey = entry.center
        ox, oy = exit_.center
        rx, ry = rotate(c, s, x - ex, y - ey)
        depth = rx * exit_.nx + ry * exit_.ny
        side = -rx * exit_.ny + ry * exit_.nx
        side = max(-1.6, min(1.6, side))
        depth = max(0.6, depth)
        nx = ox + exit_.nx * depth - exit_.ny * side
        ny = oy + exit_.ny * depth + exit_.nx * side
        return (nx, ny) + rotate(c, s, vx, vy)

    def _own_gate(self, owner, face):
        p = self.portal_on(face) if face else None
        if p is not None and p.owner == owner:
            q = self.partner(p)
            if q is not None:
                return p, q
        return None

    # --- movement ---

    def _free(self, x, y):
        w = self.arena.wall_at
        return not (w(x - BOX, y - BOX) or w(x + BOX, y - BOX) or w(x - BOX, y + BOX) or w(x + BOX, y + BOX))

    def move(self, pid, dx, dy):
        p = self.players[pid]
        p.vx = p.vy = 0.0
        if not p.alive or self.over:
            return []
        length = math.hypot(dx, dy)
        if length < 0.01:
            return []
        ux, uy = dx / length, dy / length
        p.fx, p.fy = ux, uy
        x0, y0 = p.x, p.y
        for axis in (0, 1):
            step = (ux if axis == 0 else uy) * MOVE_SPEED
            if abs(step) < 1e-6:
                continue
            events = self._move_axis(p, axis, step)
            if events:
                return events
        p.vx, p.vy = p.x - x0, p.y - y0
        return []

    def _move_axis(self, p, axis, step):
        nx, ny = (p.x + step, p.y) if axis == 0 else (p.x, p.y + step)
        if self._free(nx, ny):
            p.x, p.y = nx, ny
            return []
        sign = 1 if step > 0 else -1
        probe = (p.x + sign * (BOX + 0.6), p.y) if axis == 0 else (p.x, p.y + sign * (BOX + 0.6))
        gx, gy = self.arena.cell_of(*probe)
        if self.arena.wall(gx, gy):
            face = (gx, gy, -sign, 0) if axis == 0 else (gx, gy, 0, -sign)
            gate = self._own_gate(p.id, face)
            if gate and p.tp_cd == 0:
                cx, cy = gate[0].center
                off = (p.y - cy) if axis == 0 else (p.x - cx)
                if abs(off) <= ENTRY_SLACK:
                    return self._teleport(p, *gate)
                self._nudge(p, 1 - axis, -off, abs(step))
                return []
        cx, cy = Arena.center(*self.arena.cell_of(p.x, p.y))
        if axis == 0 and self._free(nx, cy):
            self._nudge(p, 1, cy - p.y, abs(step))
        elif axis == 1 and self._free(cx, ny):
            self._nudge(p, 0, cx - p.x, abs(step))
        return []

    def _nudge(self, p, axis, delta, limit):
        d = max(-limit, min(limit, delta))
        nx, ny = (p.x + d, p.y) if axis == 0 else (p.x, p.y + d)
        if self._free(nx, ny):
            p.x, p.y = nx, ny

    def _teleport(self, p, entry, exit_):
        gx, gy = exit_.exit_cell
        x0, y0 = p.x, p.y
        p.x, p.y = Arena.center(gx, gy)
        c, s = rotation((entry.nx, entry.ny), (exit_.nx, exit_.ny))
        p.fx, p.fy = rotate(c, s, p.fx, p.fy)
        p.tp_cd = TELEPORT_COOLDOWN
        self.stats["teleports"] += 1
        return [Event("teleport", x0, y0, p.id, (p.x, p.y))]

    # --- shooting ---

    def fire(self, pid, angle=None):
        p = self.players[pid]
        if not p.alive or self.over or p.fire_cd > 0:
            return False
        if sum(1 for b in self.bullets if b.owner == pid) >= MAX_BULLETS:
            return False
        if angle is not None:
            p.fx, p.fy = math.cos(angle), math.sin(angle)
        self.bullets.append(Bullet(p.x, p.y, p.fx * BULLET_SPEED, p.fy * BULLET_SPEED, pid))
        p.fire_cd = FIRE_COOLDOWN
        self.stats["shots"] += 1
        return True

    def fire_portal(self, pid, kind=None, angle=None):
        p = self.players[pid]
        if not p.alive or self.over or p.portal_cd > 0:
            return False
        if kind is None:
            kind = p.next_kind
            p.next_kind = "B" if kind == "A" else "A"
        if angle is not None:
            p.fx, p.fy = math.cos(angle), math.sin(angle)
        self.portal_shots.append(PortalShot(p.x, p.y, p.fx * PORTAL_SHOT_SPEED, p.fy * PORTAL_SHOT_SPEED, pid, kind))
        p.portal_cd = PORTAL_COOLDOWN
        return True

    def step_bullet(self, b, events=None):
        """Advance one tick; returns False once the bullet is gone. Hits are not checked here."""
        b.px, b.py = b.x, b.y
        n = max(1, int(math.ceil(BULLET_SPEED / 0.8)))
        sx, sy = b.vx / n, b.vy / n
        for _ in range(n):
            nx, ny = b.x + sx, b.y + sy
            if self.arena.wall_at(nx, ny):
                gate = self._own_gate(b.owner, self.crossed_face(b.x, b.y, nx, ny))
                if gate is None or b.hops >= MAX_HOPS:
                    if events is not None:
                        events.append(Event("spark", b.x, b.y, b.owner))
                    return False
                b.x, b.y, b.vx, b.vy = self.warp(gate[0], gate[1], nx, ny, b.vx, b.vy)
                sx, sy = b.vx / n, b.vy / n
                b.px, b.py = b.x, b.y
                b.hops += 1
                if events is not None:
                    self.stats["warps"] += 1
                    events.append(Event("warp", b.x, b.y, b.owner, gate[1].kind))
            else:
                b.x, b.y = nx, ny
        b.travelled += BULLET_SPEED
        return b.travelled < BULLET_RANGE

    def step_portal_shot(self, s):
        """Advance one tick; returns the face it landed on, False while flying, None when spent."""
        s.px, s.py = s.x, s.y
        n = int(PORTAL_SHOT_SPEED)
        for _ in range(n):
            nx, ny = s.x + s.vx / n, s.y + s.vy / n
            if self.arena.wall_at(nx, ny):
                return self.crossed_face(s.x, s.y, nx, ny)
            s.x, s.y = nx, ny
        s.travelled += PORTAL_SHOT_SPEED
        return False if s.travelled < PORTAL_SHOT_RANGE else None

    def trace(self, pid, x, y, angle, ticks=40):
        """Where a bullet fired now would be on each future tick (no hits, no side effects)."""
        b = Bullet(x, y, math.cos(angle) * BULLET_SPEED, math.sin(angle) * BULLET_SPEED, pid)
        out = []
        for _ in range(ticks):
            if not self.step_bullet(b):
                break
            out.append((b.x, b.y, b.hops))
        return out

    def trace_portal(self, x, y, angle):
        s = PortalShot(x, y, math.cos(angle) * PORTAL_SHOT_SPEED, math.sin(angle) * PORTAL_SHOT_SPEED, -1, "A")
        while True:
            face = self.step_portal_shot(s)
            if face is not False:
                return face

    def can_open(self, owner, kind, face):
        if face is None:
            return False
        gx, gy, nx, ny = face
        if not self.arena.wall(gx, gy) or self.arena.wall(gx + nx, gy + ny):
            return False
        there = self.portal_on(face)
        return there is None or (there.owner == owner and there.kind == kind)

    # --- tick ---

    def _respawn(self, p):
        foe = self.players[1 - p.id]
        if foe.alive:
            dist = self.arena.distances(self.arena.cell_of(foe.x, foe.y))
            spot = max(self.arena.spawns, key=lambda c: dist.get(c, 99))
        else:
            spot = self.arena.spawns[p.id]
        p.x, p.y = Arena.center(*spot)
        p.hp, p.alive, p.shield = MAX_HP, True, SHIELD_TICKS
        p.fire_cd = p.portal_cd = 0
        return Event("spawn", p.x, p.y, p.id)

    def tick(self):
        self.tick_no += 1
        events = []
        for portal in self.portals.values():
            portal.age += 1
        if self.over:
            return events
        for p in self.players:
            p.fire_cd = max(0, p.fire_cd - 1)
            p.portal_cd = max(0, p.portal_cd - 1)
            p.tp_cd = max(0, p.tp_cd - 1)
            p.shield = max(0, p.shield - 1)
            if not p.alive:
                p.respawn -= 1
                if p.respawn <= 0:
                    events.append(self._respawn(p))
        self._tick_portal_shots(events)
        self._tick_bullets(events)
        return events

    def _tick_portal_shots(self, events):
        keep = []
        for s in self.portal_shots:
            face = self.step_portal_shot(s)
            if face is False:
                keep.append(s)
            elif self.can_open(s.owner, s.kind, face):
                self.portals[(s.owner, s.kind)] = Portal(s.owner, s.kind, *face)
                self.stats["portals"] += 1
                events.append(Event("opened", s.x, s.y, s.owner, s.kind))
            else:
                self.stats["fizzles"] += 1
                events.append(Event("fizzle", s.x, s.y, s.owner, s.kind))
        self.portal_shots = keep

    def _tick_bullets(self, events):
        keep = []
        for b in self.bullets:
            if not self.step_bullet(b, events):
                continue
            target = self.players[1 - b.owner]
            if target.alive and math.hypot(b.x - target.x, b.y - target.y) < HIT_RADIUS:
                self._hit(b, target, events)
                continue
            keep.append(b)
        self.bullets = [b for b in keep if self.players[b.owner].alive]

    def _hit(self, b, target, events):
        if target.shield:
            events.append(Event("block", b.x, b.y, target.id))
            return
        target.hp -= 1
        via = b.hops > 0
        events.append(Event("hit", target.x, target.y, b.owner, via))
        if target.hp > 0:
            return
        target.alive = False
        target.respawn = RESPAWN_TICKS
        shooter = self.players[b.owner]
        shooter.score += 1
        self.stats["kills"] += 1
        if via:
            self.stats["portal_kills"] += 1
        events.append(Event("kill", target.x, target.y, b.owner, via))
        if shooter.score >= WIN_SCORE:
            self.over = True
            self.winner = shooter.id
            events.append(Event("win", target.x, target.y, shooter.id))
