"""The hero: grid moves, eased position, and the autopilot that plays the floor."""

from collections import deque

from .constants import (
    DIRS, T_DOOR, T_LOCKED, T_STAIRS, STEP_TIME, TURN_TIME, ATTACK_TIME, ATTACK_HIT,
    DRINK_TIME, THINK_TIME, HERO_MAX_HP, POTION_HEAL, MAX_POTIONS, LOW_HP, SIGHT,
)
from .entities import ease

BLOCKED_WAIT = 0.25


def facing_of(dx, dy):
    return DIRS.index((dx, dy))


class Hero:
    def __init__(self, x, y, facing=0):
        self.x, self.y = int(x), int(y)
        self.facing = facing
        self.hp = HERO_MAX_HP
        self.gold = 0
        self.potions = 1
        self.has_key = False
        self.action = None        # (kind, elapsed, duration, data)
        self.think = THINK_TIME
        self.walked = 0.0         # distance walked, drives the hand bob
        self.hurt = 0.0           # seconds left on the red flash
        self.idle = 0.0           # seconds since the hero last did something

    def place(self, x, y, facing):
        self.x, self.y, self.facing = int(x), int(y), facing
        self.action = None
        self.think = THINK_TIME

    # -- queries ---------------------------------------------------------------
    @property
    def kind(self):
        return self.action[0] if self.action else None

    @property
    def progress(self):
        if not self.action:
            return 0.0
        return min(1.0, self.action[1] / self.action[2])

    def in_transit(self):
        """True while a step is too young for the hero to count as arrived."""
        return self.kind == "step" and self.progress < 0.5

    def occupies(self, cell):
        if (self.x, self.y) == cell:
            return True
        return self.kind == "step" and self.action[3] == cell

    def front(self):
        dx, dy = DIRS[self.facing]
        return self.x + dx, self.y + dy

    def pos(self):
        """Float position of the hero's centre, steps eased."""
        x, y = self.x + 0.5, self.y + 0.5
        if self.kind == "step":
            fx, fy = self.action[3]
            k = ease(self.progress)
            x = fx + 0.5 + (x - fx - 0.5) * k
            y = fy + 0.5 + (y - fy - 0.5) * k
        return x, y

    # -- actions ---------------------------------------------------------------
    def _start(self, kind, duration, data=None):
        self.action = (kind, 0.0, duration, data)
        self.idle = 0.0

    def update(self, game, dt):
        self.hurt = max(0.0, self.hurt - dt)
        if self.action is None:
            self.idle += dt
            self.think -= dt
            if self.think <= 0:
                self.decide(game)
            return
        kind, t, duration, data = self.action
        before = t / duration
        t += dt
        self.action = (kind, t, duration, data)
        if kind == "step":
            self.walked += dt / duration
        if kind == "attack" and before < ATTACK_HIT <= t / duration:
            game.strike(self.front())
        if t >= duration:
            self.action = None
            self.think = THINK_TIME
            if kind == "step":
                self.think = 0.0
                game.arrive(self)
            elif kind == "drink":
                self.potions -= 1
                self.hp = min(HERO_MAX_HP, self.hp + POTION_HEAL)
                game.event("drink")

    def heal_room(self):
        return self.potions < MAX_POTIONS

    def decide(self, game):
        if self.hp <= LOW_HP and self.potions > 0:
            return self._start("drink", DRINK_TIME)
        foe = game.adjacent_monster(self)
        if foe is not None:
            want = facing_of(foe.x - self.x, foe.y - self.y)
            if want == self.facing:
                return self._start("attack", ATTACK_TIME)
            return self._turn_toward(want)
        path = self.plan(game)
        if not path:
            self.think = BLOCKED_WAIT
            return None
        nxt = path[0]
        want = facing_of(nxt[0] - self.x, nxt[1] - self.y)
        if want != self.facing:
            return self._turn_toward(want)
        door = game.fm.doors.get(nxt)
        if door is not None and not door.passable:
            if not door.opening:
                game.open_door(nxt)
            self.think = BLOCKED_WAIT
            return None
        if game.occupied(nxt):
            self.think = BLOCKED_WAIT
            return None
        self._start("step", STEP_TIME, (self.x, self.y))
        self.x, self.y = nxt
        return None

    def _turn_toward(self, want):
        delta = (want - self.facing) % 4
        turn = 1 if delta in (1, 2) else -1
        self.facing = (self.facing + turn) % 4
        self._start("turn", TURN_TIME, turn)

    # -- planning ----------------------------------------------------------------
    def passable(self, game, cell):
        t = game.fm.tile(*cell)
        if t == T_LOCKED:
            return self.has_key
        return t == T_DOOR or not game.fm.is_solid(*cell)

    def plan(self, game):
        """Path (excluding the hero's cell) to the most pressing goal."""
        start = (self.x, self.y)
        prev = {start: None}
        order = [start]
        q = deque([start])
        while q:
            cur = q.popleft()
            for dx, dy in DIRS:
                nxt = (cur[0] + dx, cur[1] + dy)
                if nxt not in prev and self.passable(game, nxt):
                    prev[nxt] = cur
                    order.append(nxt)
                    q.append(nxt)
        dist = {start: 0}
        for cell in order[1:]:
            dist[cell] = dist[prev[cell]] + 1
        goal = self._goal(game, dist)
        if goal is None:
            return None
        path = []
        while goal != start:
            path.append(goal)
            goal = prev[goal]
        return path[::-1]

    def _goal(self, game, dist):
        def near(cells, limit):
            options = [(dist[c], c) for c in cells if c in dist and dist[c] <= limit]
            return min(options)[1] if options else None

        hunt = [(m.x, m.y) for m in game.monsters if m.alive and m.awake]
        loot = [(p.x, p.y) for p in game.pickups
                if p.kind != "potion" or self.heal_room() or self.hp < HERO_MAX_HP]
        for cells, limit in ((hunt, SIGHT), (loot, SIGHT)):
            goal = near(cells, limit)
            if goal is not None:
                return goal
        if not self.has_key:
            keys = [(p.x, p.y) for p in game.pickups if p.kind == "key"]
            goal = near(keys, 10 ** 6)
            if goal is not None:
                return goal
        if self.has_key or game.fm.key_pos is None:
            stairs = [c for c in dist if game.fm.tile(*c) == T_STAIRS]
            goal = near(stairs, 10 ** 6)
            if goal is not None:
                return goal
        return near(loot, 10 ** 6)
