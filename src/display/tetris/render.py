"""Draws a Game onto the 64x64 panel: playfield left, next/hold/stats right."""

import math
import random

from PIL import Image, ImageDraw

from src.display._fonts import _draw_text, _draw_tiny, _text_width, _tiny_width
from src.display.tetris.game import CLEAR_TICKS, COLS, HIDDEN, ROWS, SHAPES, VISIBLE

SIZE = 64
CELL = 3
FIELD_X, FIELD_Y = 2, 3
FIELD_W, FIELD_H = COLS * CELL, VISIBLE * CELL
PANEL_X = FIELD_X + FIELD_W + 3
PANEL_W = SIZE - PANEL_X
PANEL_CX = PANEL_X + PANEL_W // 2

BG = (0, 0, 0)
WELL_BG = (4, 4, 9)
WELL_DOT = (16, 16, 28)
BORDER = (44, 44, 70)
LABEL = (110, 110, 150)
STAT = (200, 200, 230)
DIM = (70, 70, 90)
GRAY = (60, 60, 72)

COLORS = {
    "I": (0, 220, 235), "O": (240, 210, 0), "T": (175, 50, 255), "S": (40, 220, 60),
    "Z": (240, 40, 40), "J": (40, 90, 255), "L": (255, 140, 0),
}

FLASH_SHARE = 0.35
TRAIL_FRAMES = 6
LOCK_FLASH_FRAMES = 4
POPUP_FRAMES = 36
OVER_FILL_FRAMES = 30
BORDER_FLASH_FRAMES = 20
TETRIS_GOLD = (255, 220, 60)


def _mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def _scale(c, f):
    return tuple(max(0, min(255, round(v * f))) for v in c)


def _shades(color):
    return _mix(color, (255, 255, 255), 0.4), color, _scale(color, 0.45)


def draw_cell(img, px, py, color):
    """A 3x3 bevelled block: light top-left edge, dark bottom-right edge."""
    light, base, dark = _shades(color)
    put = img.putpixel
    for dy in range(3):
        for dx in range(3):
            if dx == 2 or dy == 2:
                c = base if (dx, dy) == (2, 0) or (dx, dy) == (0, 2) else dark
            elif dx == 0 or dy == 0:
                c = light
            else:
                c = base
            put((px + dx, py + dy), c)


def _cell_xy(x, y):
    return FIELD_X + x * CELL, FIELD_Y + (y - HIDDEN) * CELL


def _mini(img, kind, cx, y, size, color=None):
    """A piece preview centred on column ``cx`` with ``size``-pixel cells."""
    cells = SHAPES[kind][0]
    min_x = min(dx for dx, _ in cells)
    max_x = max(dx for dx, _ in cells)
    min_y = min(dy for _, dy in cells)
    w = (max_x - min_x + 1) * size
    x0 = cx - w // 2
    color = color or COLORS[kind]
    for dx, dy in cells:
        px, py = x0 + (dx - min_x) * size, y + (dy - min_y) * size
        if size == CELL:
            draw_cell(img, px, py, color)
        else:
            light, base, dark = _shades(color)
            img.putpixel((px, py), light)
            img.putpixel((px + 1, py), base)
            img.putpixel((px, py + 1), base)
            img.putpixel((px + 1, py + 1), dark)


def _outlined_tiny(img, text, x, y, color):
    for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        _draw_tiny(img, text, x + ox, y + oy, (0, 0, 0))
    _draw_tiny(img, text, x, y, color)


class Renderer:
    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.frame = 0
        self.shown_score = 0
        self.trails = []
        self.lock_flash = []
        self.popups = []
        self.sparks = []
        self.border_flash = 0
        self.over_frames = 0

    # --- events ----------------------------------------------------------

    def observe(self, game, events):
        for e in events:
            if e.kind == "hard_drop" and e.value > 0:
                self.trails.append([list(e.detail), min(e.value, 8), TRAIL_FRAMES])
            elif e.kind == "lock":
                self.lock_flash.append([list(e.detail), LOCK_FLASH_FRAMES])
            elif e.kind == "clear":
                self._clear_popup(e)
                for y in game.clearing:
                    for x in range(COLS):
                        px, py = _cell_xy(x, y)
                        for _ in range(2 if e.value < 4 else 3):
                            self.sparks.append([px + 1.0, py + 1.0, self.rng.uniform(-1.4, 1.4),
                                                self.rng.uniform(-1.6, 0.2), self.rng.randint(8, 16),
                                                COLORS.get(game.field[y][x], (255, 255, 255))])
            elif e.kind == "level":
                self.border_flash = BORDER_FLASH_FRAMES
                self.popups.append([["LEVEL", str(e.value)], (120, 255, 160), POPUP_FRAMES])

    def _clear_popup(self, e):
        tags = [t for t in e.detail if t != "COMBO 1"]
        if tags == ["SINGLE"]:
            return
        lines = []
        for tag in tags:
            lines += tag.split()
        color = TETRIS_GOLD if e.value == 4 else (255, 255, 255)
        if "ALL" in lines:
            color = (255, 90, 255)
        self.popups.append([lines[:4], color, POPUP_FRAMES])

    # --- drawing ---------------------------------------------------------

    def draw(self, game):
        self.frame += 1
        img = Image.new("RGB", (SIZE, SIZE), BG)
        draw = ImageDraw.Draw(img)
        self._well(img, draw, game)
        self._stack(img, game)
        if game.piece is not None and not game.over:
            self._ghost(img, game)
            self._piece(img, game)
        self._effects(img)
        self._panel(img, game)
        if game.over:
            self._game_over(img, draw, game)
        else:
            self.over_frames = 0
            self._popups(img)
        return img

    def _well(self, img, draw, game):
        border = BORDER
        if self.border_flash:
            self.border_flash -= 1
            t = 0.5 + 0.5 * math.sin(self.border_flash * 0.9)
            border = _mix(BORDER, (120, 255, 160), t)
        draw.rectangle((FIELD_X - 1, FIELD_Y - 1, FIELD_X + FIELD_W, FIELD_Y + FIELD_H), outline=border)
        draw.rectangle((FIELD_X, FIELD_Y, FIELD_X + FIELD_W - 1, FIELD_Y + FIELD_H - 1), fill=WELL_BG)
        for y in range(VISIBLE):
            for x in range(COLS):
                img.putpixel((FIELD_X + x * CELL + 1, FIELD_Y + y * CELL + 1), WELL_DOT)

    def _stack(self, img, game):
        clearing = set(game.clearing)
        progress = 1 - game.clear_ticks / CLEAR_TICKS if clearing else 0
        gray_from = ROWS
        if game.over:
            filled = min(1.0, self.over_frames / OVER_FILL_FRAMES)
            gray_from = ROWS - round(filled * VISIBLE)
        for y in range(HIDDEN, ROWS):
            for x in range(COLS):
                kind = game.field[y][x]
                if kind is None:
                    continue
                px, py = _cell_xy(x, y)
                color = COLORS.get(kind, GRAY)
                if y >= gray_from:
                    color = GRAY
                if y in clearing:
                    color = self._clearing_color(color, x, progress)
                    if color is None:
                        continue
                draw_cell(img, px, py, color)

    def _clearing_color(self, color, x, progress):
        if progress < FLASH_SHARE:
            return (255, 255, 255) if (self.frame // 2) % 2 == 0 else _mix(color, (255, 255, 255), 0.5)
        wipe = (progress - FLASH_SHARE) / (1 - FLASH_SHARE)
        gone = wipe * (COLS / 2 + 1)
        if abs(x + 0.5 - COLS / 2) < gone:
            return None
        return _mix(color, (255, 255, 255), 0.7)

    def _ghost(self, img, game):
        p = game.piece
        gy = game.ghost_y()
        if gy == p.y:
            return
        color = _scale(COLORS[p.kind], 0.35)
        for x, y in p.cells(y=gy):
            if y < HIDDEN:
                continue
            px, py = _cell_xy(x, y)
            for dx, dy in ((0, 0), (1, 0), (2, 0), (0, 1), (2, 1), (0, 2), (1, 2), (2, 2)):
                img.putpixel((px + dx, py + dy), color)

    def _piece(self, img, game):
        p = game.piece
        color = COLORS[p.kind]
        if game.grounded():
            pulse = 0.5 + 0.5 * math.sin(self.frame * 0.8)
            color = _mix(color, (255, 255, 255), 0.25 * pulse)
        for x, y in p.cells():
            if y >= HIDDEN:
                draw_cell(img, *_cell_xy(x, y), color)

    def _effects(self, img):
        for trail in self.trails:
            cells, length, frames = trail
            fade = frames / TRAIL_FRAMES
            tops = {}
            for x, y in cells:
                tops[x] = min(tops.get(x, y), y)
            for x, top in tops.items():
                px, py = _cell_xy(x, top)
                for i in range(1, length * CELL):
                    yy = py - i
                    if yy < FIELD_Y:
                        break
                    f = fade * (1 - i / (length * CELL)) * 0.6
                    base = img.getpixel((px + 1, yy))
                    img.putpixel((px + 1, yy), _mix(base, (200, 220, 255), f))
            trail[2] -= 1
        self.trails = [t for t in self.trails if t[2] > 0]

        for flash in self.lock_flash:
            cells, frames = flash
            for x, y in cells:
                if y < HIDDEN:
                    continue
                px, py = _cell_xy(x, y)
                for dx in range(3):
                    for dy in range(3):
                        c = img.getpixel((px + dx, py + dy))
                        img.putpixel((px + dx, py + dy), _mix(c, (255, 255, 255),
                                                              0.5 * frames / LOCK_FLASH_FRAMES))
            flash[1] -= 1
        self.lock_flash = [f for f in self.lock_flash if f[1] > 0]

        for s in self.sparks:
            s[0] += s[2]
            s[1] += s[3]
            s[3] += 0.18
            s[4] -= 1
            x, y = round(s[0]), round(s[1])
            if FIELD_X <= x < FIELD_X + FIELD_W and FIELD_Y <= y < FIELD_Y + FIELD_H:
                img.putpixel((x, y), _mix(s[5], (255, 255, 255), 0.5))
        self.sparks = [s for s in self.sparks if s[4] > 0]

    def _panel(self, img, game):
        _draw_tiny(img, "NEXT", PANEL_X, 1, LABEL)
        upcoming = game.next
        _mini(img, upcoming[0], PANEL_CX, 8, CELL)
        _mini(img, upcoming[1], PANEL_CX - 7, 16, 2)
        _mini(img, upcoming[2], PANEL_CX + 7, 16, 2)

        _draw_tiny(img, "HOLD", PANEL_X, 24, LABEL)
        if game.hold:
            color = DIM if game.hold_used else None
            _mini(img, game.hold, PANEL_CX, 31, CELL, color)

        self.shown_score += max(1, (game.score - self.shown_score) // 6) if self.shown_score < game.score else 0
        self.shown_score = min(self.shown_score, game.score)
        score = str(self.shown_score)
        _draw_tiny(img, score, SIZE - 1 - _tiny_width(score), 40, STAT)
        for y, label, value in ((48, "LV", game.level), (56, "LN", game.lines)):
            _draw_tiny(img, label, PANEL_X, y, LABEL)
            text = str(value)
            _draw_tiny(img, text, SIZE - 1 - _tiny_width(text), y, STAT)

    def _popups(self, img):
        """One popup at a time; a waiting one makes the current one hurry."""
        if not self.popups:
            return
        popup = self.popups[0]
        lines, color, frames = popup
        popup[2] -= 2 if len(self.popups) > 1 else 1
        if popup[2] <= 0:
            self.popups.pop(0)
        if frames < 8 and (frames // 2) % 2:
            return
        rise = (POPUP_FRAMES - frames) // 4
        y0 = FIELD_Y + FIELD_H // 2 - len(lines) * 3 - rise
        for i, line in enumerate(lines):
            c = color
            if color == TETRIS_GOLD:
                c = _mix(color, (255, 255, 255), 0.5 + 0.5 * math.sin(self.frame * 0.7 + i))
            x = FIELD_X + (FIELD_W - _tiny_width(line)) // 2
            _outlined_tiny(img, line, x, y0 + i * 7, c)

    def _game_over(self, img, draw, game):
        self.over_frames += 1
        if self.over_frames < OVER_FILL_FRAMES:
            return
        box = (4, 14, SIZE - 5, 49)
        draw.rectangle(box, fill=(10, 4, 8), outline=(200, 50, 60))
        for i, word in enumerate(("GAME", "OVER")):
            _draw_text(draw, word, (SIZE - _text_width(word)) // 2, 17 + i * 9, (255, 70, 80))
        score = str(game.score)
        _draw_tiny(img, score, (SIZE - _tiny_width(score)) // 2, 36, (255, 255, 255))
        stats = f"LV{game.level} LN{game.lines}"
        _draw_tiny(img, stats, (SIZE - _tiny_width(stats)) // 2, 43, LABEL)
