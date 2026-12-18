"""Pixel art, effects and HUD for Portal Arena."""

import math
import random

from PIL import Image

from src.display._fonts import _draw_tiny, _tiny_width

from . import game as rules
from .maps import CELL, COLS, ROWS, TOP

SIZE = 64
FLOOR = (4, 4, 10)
FLOOR_DOT = (12, 12, 24)
WALL = (34, 40, 70)
WALL_EDGE = (70, 82, 130)
HUD_LINE = (24, 24, 40)
PLAYER = ((255, 214, 70), (190, 110, 255))
PORTAL = {
    (0, "A"): (255, 130, 0),
    (0, "B"): (0, 140, 255),
    (1, "A"): (255, 60, 170),
    (1, "B"): (40, 230, 90),
}
HEART = (230, 30, 40)
HEART_EMPTY = (50, 12, 16)
POPUP_TICKS = 24
NAME_TICKS = 50


def _scale(color, k):
    return tuple(max(0, min(255, int(c * k))) for c in color)


def _mix(a, b, t):
    return tuple(int(x + (y - x) * t) for x, y in zip(a, b))


class Renderer:
    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.particles = []
        self.popups = []
        self.flashes = []
        self._bg_for = None
        self._bg = None

    # --- events ---

    def observe(self, game, events):
        for e in events:
            k = e.kind
            if k == "spark":
                self._burst(e.x, e.y, (255, 240, 180), 3, 0.6, 6)
            elif k == "warp":
                self._burst(e.x, e.y, PORTAL[(e.owner, e.data)], 4, 0.5, 8)
            elif k == "opened":
                self._burst(e.x, e.y, PORTAL[(e.owner, e.data)], 6, 0.7, 10)
            elif k == "fizzle":
                self._burst(e.x, e.y, (90, 90, 90), 3, 0.4, 6)
            elif k == "teleport":
                color = PLAYER[e.owner]
                self._burst(e.x, e.y, color, 5, 0.6, 8)
                self._burst(e.data[0], e.data[1], color, 5, 0.6, 8)
            elif k == "block":
                self._burst(e.x, e.y, (200, 230, 255), 4, 0.6, 6)
            elif k == "hit":
                self._burst(e.x, e.y, (255, 50, 40), 5, 0.8, 8)
            elif k == "kill":
                self._burst(e.x, e.y, PLAYER[1 - e.owner], 14, 1.2, 16)
                self._burst(e.x, e.y, (255, 255, 255), 6, 0.9, 10)
                text = "PORTAL" if e.data else "+1"
                self.popups.append([e.x, e.y - 4, text, PLAYER[e.owner], POPUP_TICKS])
            elif k == "spawn":
                self.flashes.append([e.x, e.y, PLAYER[e.owner], 10])

    def _burst(self, x, y, color, n, speed, life):
        for _ in range(n):
            a = self.rng.uniform(0, 2 * math.pi)
            v = self.rng.uniform(0.3, 1.0) * speed
            self.particles.append([x, y, math.cos(a) * v, math.sin(a) * v, life, life, color])

    # --- drawing ---

    def draw(self, game):
        img = self._background(game.arena).copy()
        put = img.putpixel
        tick = game.tick_no
        for portal in game.portals.values():
            self._portal(put, portal, tick, game.partner(portal) is not None)
        for s in game.portal_shots:
            color = PORTAL[(s.owner, s.kind)]
            self._line(put, s.px, s.py, s.x, s.y, _scale(color, 0.45))
            self._dot(put, s.x, s.y, color)
        for b in game.bullets:
            color = _mix(PLAYER[b.owner], (255, 255, 255), 0.5)
            self._line(put, b.px, b.py, b.x, b.y, _scale(PLAYER[b.owner], 0.5))
            self._dot(put, b.x, b.y, color)
        for p in game.players:
            if p.alive:
                self._player(put, p, tick)
        self._effects(put)
        self._hud(img, game)
        if game.over and game.winner is not None:
            self._banner(img, game, tick)
        return img

    def _background(self, arena):
        if self._bg_for == arena.index:
            return self._bg
        img = Image.new("RGB", (SIZE, SIZE), (0, 0, 0))
        put = img.putpixel
        for x in range(SIZE):
            put((x, TOP - 1), HUD_LINE)
        for gy in range(ROWS):
            for gx in range(COLS):
                x0, y0 = gx * CELL, TOP + gy * CELL
                if not arena.wall(gx, gy):
                    for y in range(y0, y0 + CELL):
                        for x in range(x0, x0 + CELL):
                            put((x, y), FLOOR)
                    put((x0, y0), FLOOR_DOT)
                    continue
                for y in range(y0, y0 + CELL):
                    for x in range(x0, x0 + CELL):
                        edge = (
                            (x == x0 and not arena.wall(gx - 1, gy))
                            or (x == x0 + CELL - 1 and not arena.wall(gx + 1, gy))
                            or (y == y0 and not arena.wall(gx, gy - 1))
                            or (y == y0 + CELL - 1 and not arena.wall(gx, gy + 1))
                        )
                        put((x, y), WALL_EDGE if edge else WALL)
        self._bg_for, self._bg = arena.index, img
        return img

    def _portal(self, put, portal, tick, linked):
        color = PORTAL[(portal.owner, portal.kind)]
        pulse = 0.75 + 0.25 * math.sin(tick * 0.35 + (portal.kind == "B") * 1.6)
        if not linked:
            pulse *= 0.55
        grow = min(1.0, (portal.age + 1) / 6)
        gx, gy, nx, ny = portal.face
        x0, y0 = gx * CELL, TOP + gy * CELL
        if nx:
            outer = x0 + (CELL - 1 if nx > 0 else 0)
            cells = [((outer, y0 + i), (outer - nx, y0 + i)) for i in range(CELL)]
        else:
            outer = y0 + (CELL - 1 if ny > 0 else 0)
            cells = [((x0 + i, outer), (x0 + i, outer - ny)) for i in range(CELL)]
        for i, (rim, core) in enumerate(cells):
            end = i in (0, CELL - 1)
            if end and grow < 1:
                continue
            put(rim, _scale(color, pulse * (0.55 if end else 1.0)))
            if not end:
                put(core, _scale(color, pulse * 0.35))

    def _player(self, put, p, tick):
        if p.shield and (tick // 3) % 2:
            return
        color = PLAYER[p.id]
        dark = _scale(color, 0.55)
        cx, cy = int(round(p.x - 0.5)), int(round(p.y - 0.5))
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                corner = dx and dy
                self._px(put, cx + dx, cy + dy, dark if corner else color)
        self._px(put, cx, cy, (255, 255, 255) if p.shield else _mix(color, (255, 255, 255), 0.4))
        gx, gy = int(round(cx + p.fx * 2)), int(round(cy + p.fy * 2))
        self._px(put, gx, gy, (220, 220, 230))

    def _effects(self, put):
        keep = []
        for pt in self.particles:
            pt[0] += pt[2]
            pt[1] += pt[3]
            pt[2] *= 0.9
            pt[3] *= 0.9
            pt[4] -= 1
            if pt[4] > 0:
                self._dot(put, pt[0], pt[1], _scale(pt[6], pt[4] / pt[5]))
                keep.append(pt)
        self.particles = keep
        keep = []
        for f in self.flashes:
            r = 11 - f[3]
            for i in range(12):
                a = i * math.pi / 6
                self._dot(put, f[0] + math.cos(a) * r * 0.6, f[1] + math.sin(a) * r * 0.6, _scale(f[2], f[3] / 10))
            f[3] -= 1
            if f[3] > 0:
                keep.append(f)
        self.flashes = keep

    def _hud(self, img, game):
        put = img.putpixel
        for pid in (0, 1):
            p = game.players[pid]
            color = PLAYER[pid]
            score = str(p.score)
            sx = 1 if pid == 0 else SIZE - 1 - _tiny_width(score)
            _draw_tiny(img, score, sx, 1, color)
            for i in range(rules.MAX_HP):
                hx = 6 + i * 4 if pid == 0 else SIZE - 9 - i * 4
                c = HEART if p.alive and i < p.hp else HEART_EMPTY
                for dx, dy in ((0, 0), (2, 0), (0, 1), (1, 1), (2, 1), (1, 2)):
                    put((hx + dx, 2 + dy), c)
            chip = 15 if pid == 0 else SIZE - 17
            kind_color = PORTAL[(pid, p.next_kind)]
            for dy in range(1, 6):
                put((chip, dy), _scale(kind_color, 0.9 if dy in (2, 3, 4) else 0.45))
                put((chip + 1, dy), _scale(kind_color, 0.9 if dy in (2, 3, 4) else 0.45))
        if game.tick_no < NAME_TICKS:
            name = game.arena.name
            k = 1.0 if (game.tick_no // 4) % 2 == 0 else 0.5
            _draw_tiny(img, name, (SIZE - _tiny_width(name)) // 2, 1, _scale((170, 180, 220), k))
        keep = []
        for pop in self.popups:
            x = max(0, min(SIZE - _tiny_width(pop[2]), int(pop[0] - _tiny_width(pop[2]) / 2)))
            y = max(TOP, int(pop[1]) - 5)
            _draw_tiny(img, pop[2], x, y, _scale(pop[3], 0.4 + 0.6 * pop[4] / POPUP_TICKS))
            pop[1] -= 0.25
            pop[4] -= 1
            if pop[4] > 0:
                keep.append(pop)
        self.popups = keep

    def _banner(self, img, game, tick):
        text = "P%d WINS" % (game.winner + 1)
        w = _tiny_width(text)
        x0, y0 = (SIZE - w) // 2 - 3, 31
        for y in range(y0, y0 + 9):
            for x in range(x0, x0 + w + 6):
                img.putpixel((x, y), (0, 0, 0) if y not in (y0, y0 + 8) else _scale(PLAYER[game.winner], 0.6))
        k = 1.0 if (tick // 6) % 2 == 0 else 0.6
        _draw_tiny(img, text, x0 + 3, y0 + 2, _scale(PLAYER[game.winner], k))

    # --- primitives ---

    @staticmethod
    def _px(put, x, y, color):
        if 0 <= x < SIZE and TOP <= y < SIZE:
            put((x, y), color)

    def _dot(self, put, x, y, color):
        self._px(put, int(x), int(y), color)

    def _line(self, put, x0, y0, x1, y1, color):
        n = int(max(abs(x1 - x0), abs(y1 - y0)))
        for i in range(n):
            t = i / max(1, n)
            self._px(put, int(x0 + (x1 - x0) * t), int(y0 + (y1 - y0) * t), color)
