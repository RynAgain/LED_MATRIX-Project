"""Game state for one run: floors, the hero, monsters, loot and phases. No pixels."""

import math
import random

from .constants import (
    DIRS, T_STAIRS, MAP_W, MAP_H, VIEW_RADIUS, MAX_POTIONS, HERO_MAX_HP, POTION_HEAL,
    PHASE_PLAY, PHASE_DESCEND, PHASE_DEATH, DESCEND_TIME, DEATH_TIME, TOAST_TIME,
)
from .entities import Monster, Pickup
from .hero import Hero
from .worldgen import generate

GOLD_VALUE = (5, 25)


class DungeonGame:
    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.events = []          # (time, name, detail) for tests and audits
        self.time = 0.0
        self.deepest = 0
        self.runs = 0
        self.new_run()

    # -- lifecycle -------------------------------------------------------------
    def new_run(self):
        self.runs += 1
        self.hero = Hero(0, 0)
        self.depth = 0
        self.next_depth = None
        self.toast = None
        self.load_floor(1)

    def load_floor(self, depth):
        self.depth = depth
        self.deepest = max(self.deepest, depth)
        self.fm = generate(depth, self.rng)
        self.monsters = [Monster(k, x, y) for k, x, y in self.fm.enemy_spawns]
        self.pickups = [Pickup(k, x, y) for k, x, y in self.fm.pickup_spawns]
        if self.fm.key_pos is not None:
            self.pickups.append(Pickup("key", *self.fm.key_pos))
        sx, sy = int(self.fm.start[0]), int(self.fm.start[1])
        self.hero.has_key = False
        self.hero.place(sx, sy, self._open_facing(sx, sy))
        self.phase = PHASE_PLAY
        self.phase_t = 0.0
        self.seen = set()
        self.visible = set()
        self._sight_key = None
        self.look()
        self.event("floor", depth)

    def _open_facing(self, x, y):
        best = max(range(4), key=lambda f: self._run_length(x, y, *DIRS[f]))
        return best

    def _run_length(self, x, y, dx, dy):
        n = 0
        while not self.fm.is_solid(x + dx * (n + 1), y + dy * (n + 1)) and n < 20:
            n += 1
        return n

    def look(self, force=False):
        """Refresh what the hero can see; remember everything ever seen.

        Cheap to call every frame: it only recomputes when the hero has
        changed cell or a door has finished opening. Pass force=True after
        editing the map by hand.
        """
        hx, hy = self.hero.x, self.hero.y
        key = (hx, hy, sum(1 for d in self.fm.doors.values() if d.open_t >= 1.0))
        if key == self._sight_key and not force:
            return False
        self._sight_key = key
        r = int(VIEW_RADIUS)
        vis = {(hx, hy)}
        for y in range(max(0, hy - r), min(MAP_H, hy + r + 1)):
            for x in range(max(0, hx - r), min(MAP_W, hx + r + 1)):
                if math.hypot(x - hx, y - hy) <= VIEW_RADIUS and self.line_of_sight(hx, hy, x, y):
                    vis.add((x, y))
        self.visible = vis
        self.seen |= vis
        return True

    def event(self, name, detail=None):
        self.events.append((self.time, name, detail))
        if len(self.events) > 500:
            del self.events[:250]

    def say(self, text, colour):
        self.toast = (text, colour, TOAST_TIME)

    # -- queries used by the hero and monsters ---------------------------------
    def walkable(self, cell):
        return not self.fm.is_solid(*cell)

    def occupied(self, cell, ignore=None):
        if ignore is not self.hero and self.hero.occupies(cell):
            return True
        return any(m is not ignore and m.alive and m.occupies(cell) for m in self.monsters)

    def adjacent_monster(self, hero):
        foes = [m for m in self.monsters
                if m.alive and abs(m.x - hero.x) + abs(m.y - hero.y) == 1]
        if not foes:
            return None
        front = hero.front()
        return min(foes, key=lambda m: ((m.x, m.y) != front, m.hp))

    def line_of_sight(self, x0, y0, x1, y1):
        steps = max(abs(x1 - x0), abs(y1 - y0)) * 2
        for i in range(1, steps):
            t = i / steps
            cx = int(x0 + 0.5 + (x1 - x0) * t)
            cy = int(y0 + 0.5 + (y1 - y0) * t)
            if (cx, cy) != (x1, y1) and self.fm.blocks_ray(cx, cy):
                return False
        return True

    # -- actions ---------------------------------------------------------------
    def open_door(self, cell):
        door = self.fm.doors.get(cell)
        if door is None or door.opening:
            return
        if door.locked and not self.hero.has_key:
            return
        door.opening = True
        self.event("door", cell)

    def hurt_hero(self, damage):
        hero = self.hero
        hero.hp = max(0, hero.hp - damage)
        hero.hurt = 0.35
        self.event("hurt", damage)
        if hero.hp == 0 and self.phase == PHASE_PLAY:
            self.phase = PHASE_DEATH
            self.phase_t = 0.0
            hero.action = None
            self.event("death", self.depth)

    def strike(self, cell):
        for m in self.monsters:
            if m.alive and (m.x, m.y) == cell:
                m.hit(1)
                self.event("hit", (m.kind, cell))
                if not m.alive:
                    self.event("kill", (m.kind, cell))
                    if self.rng.random() < m.gold_chance:
                        self.pickups.append(Pickup("gold", *cell))
                return
        self.event("miss", cell)

    def arrive(self, hero):
        cell = (hero.x, hero.y)
        for p in [p for p in self.pickups if (p.x, p.y) == cell]:
            self.pickups.remove(p)
            self.collect(p.kind)
        if self.fm.tile(*cell) == T_STAIRS and hero.has_key:
            self.phase = PHASE_DESCEND
            self.phase_t = 0.0
            self.next_depth = self.depth + 1
            self.event("descend", self.next_depth)

    def collect(self, kind):
        hero = self.hero
        if kind == "gold":
            amount = self.rng.randint(*GOLD_VALUE)
            hero.gold += amount
            self.say("+%d" % amount, (255, 210, 60))
        elif kind == "potion":
            if hero.potions < MAX_POTIONS:
                hero.potions += 1
            else:
                hero.hp = min(HERO_MAX_HP, hero.hp + POTION_HEAL)
            self.say("POTION", (240, 80, 110))
        elif kind == "key":
            hero.has_key = True
            self.fm.key_pos = None
            self.say("KEY", (255, 220, 90))
        self.event("pickup", kind)

    # -- tick ------------------------------------------------------------------
    def update(self, dt):
        self.time += dt
        self.phase_t += dt
        if self.toast is not None:
            text, colour, left = self.toast
            self.toast = (text, colour, left - dt) if left > dt else None
        if self.phase == PHASE_DESCEND:
            if self.phase_t >= DESCEND_TIME / 2 and self.next_depth:
                self.load_floor(self.next_depth)
                self.next_depth = None
                self.phase = PHASE_DESCEND
                self.phase_t = DESCEND_TIME / 2
            elif self.phase_t >= DESCEND_TIME:
                self.phase = PHASE_PLAY
            return
        if self.phase == PHASE_DEATH:
            for m in self.monsters:
                m.anim += dt
            if self.phase_t >= DEATH_TIME:
                self.new_run()
            return
        for door in self.fm.doors.values():
            door.update(dt)
        self.hero.update(self, dt)
        self.look()
        for m in self.monsters:
            m.update(self, dt, self.rng)
        self.monsters = [m for m in self.monsters if not m.gone]
