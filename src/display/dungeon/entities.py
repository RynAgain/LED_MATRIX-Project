"""Monsters and pickups on the grid. Pure state, no rendering."""

from collections import deque

from .constants import DIRS, ENEMY_STATS

RECOVER_TIME = 0.6
DYING_TIME = 0.35


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


class Pickup:
    """Something lying on a cell: gold, potion, or the key."""

    def __init__(self, kind, x, y):
        self.kind = kind
        self.x = int(x)
        self.y = int(y)


class Monster:
    """One monster. Moves cell to cell; telegraphs every attack with a windup."""

    def __init__(self, kind, x, y):
        self.kind = kind
        hp, step, damage, aggro, windup, gold = ENEMY_STATS[kind]
        self.x, self.y = int(x), int(y)
        self.hp = hp
        self.step_time = step
        self.damage = damage
        self.aggro = aggro
        self.windup_time = windup
        self.gold_chance = gold
        self.move = None          # (from x, from y, elapsed)
        self.windup = None        # seconds into the windup
        self.cooldown = 0.0
        self.flash = 0.0
        self.dying = None         # seconds into the death puff
        self.anim = 0.0
        self.awake = False

    @property
    def alive(self):
        return self.hp > 0

    @property
    def gone(self):
        return self.dying is not None and self.dying >= DYING_TIME

    def pos(self):
        """Float position of the sprite's centre."""
        if self.move is None:
            return self.x + 0.5, self.y + 0.5
        fx, fy, t = self.move
        k = ease(t / self.step_time)
        return fx + (self.x - fx) * k + 0.5, fy + (self.y - fy) * k + 0.5

    @property
    def lunge(self):
        """0..1 how far the monster leans in on a windup."""
        if self.windup is None:
            return 0.0
        return min(1.0, self.windup / self.windup_time) ** 2

    def hit(self, damage):
        self.hp -= damage
        self.flash = 0.2
        self.awake = True
        if self.hp <= 0:
            self.dying = 0.0
            self.windup = None

    def occupies(self, cell):
        return (self.x, self.y) == cell or (self.move is not None and (self.move[0], self.move[1]) == cell)

    def update(self, game, dt, rng):
        self.anim += dt
        self.flash = max(0.0, self.flash - dt)
        if self.dying is not None:
            self.dying += dt
            return
        if self.move is not None:
            fx, fy, t = self.move
            t += dt
            self.move = None if t >= self.step_time else (fx, fy, t)
            return
        hero = game.hero
        adjacent = abs(hero.x - self.x) + abs(hero.y - self.y) == 1 and not hero.in_transit()
        if self.windup is not None:
            self.windup += dt
            if self.windup >= self.windup_time:
                self.windup = None
                self.cooldown = RECOVER_TIME
                if adjacent and game.hero.hp > 0:
                    game.hurt_hero(self.damage)
            return
        if self.cooldown > 0:
            self.cooldown -= dt
            return
        dist = abs(hero.x - self.x) + abs(hero.y - self.y)
        if not self.awake and dist <= self.aggro and game.line_of_sight(self.x, self.y, hero.x, hero.y):
            self.awake = True
        if adjacent:
            self.windup = 0.0
            return
        if self.awake and dist <= self.aggro * 2:
            step = self._toward(game, (hero.x, hero.y))
            if step and self.kind == "bat" and rng.random() < 0.25:
                step = self._random_step(game, rng)
        else:
            step = self._random_step(game, rng) if rng.random() < 0.02 else None
            self.cooldown = rng.uniform(0.2, 0.6) if step is None else 0.0
        if step:
            self.move = (self.x, self.y, 0.0)
            self.x, self.y = step

    def _free(self, game, cell):
        return game.walkable(cell) and not game.occupied(cell, ignore=self)

    def _random_step(self, game, rng):
        options = [(self.x + dx, self.y + dy) for dx, dy in DIRS]
        options = [c for c in options if self._free(game, c)]
        return rng.choice(options) if options else None

    def _toward(self, game, goal):
        """First step of a shortest walk to a cell next to `goal`."""
        start = (self.x, self.y)
        seen = {start: None}
        q = deque([start])
        while q:
            cur = q.popleft()
            if abs(cur[0] - goal[0]) + abs(cur[1] - goal[1]) == 1:
                while seen[cur] is not None and seen[cur] != start:
                    cur = seen[cur]
                return cur if cur != start else None
            if len(seen) > 400:
                break
            for dx, dy in DIRS:
                nxt = (cur[0] + dx, cur[1] + dy)
                if nxt not in seen and self._free(game, nxt):
                    seen[nxt] = cur
                    q.append(nxt)
        return None
