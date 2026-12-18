"""16x16 animated icons for the main-menu grid, drawn procedurally per tick."""

from __future__ import annotations

import math

from PIL import ImageDraw

ICON_SIZE = 16


def _dim(color, active):
    if active:
        return color
    return tuple(int(c * 0.45) for c in color)


def _games(draw, x, y, tick, active):
    body = _dim((90, 110, 200), active)
    draw.rounded_rectangle([x, y + 4, x + 15, y + 12], radius=3, fill=body)
    pad = _dim((230, 230, 240), active)
    draw.line([(x + 3, y + 8), (x + 5, y + 8)], fill=pad)
    draw.line([(x + 4, y + 7), (x + 4, y + 9)], fill=pad)
    blink = (tick // 8) % 2 if active else 0
    draw.point((x + 11, y + 7), fill=_dim((255, 70, 70) if blink else (120, 40, 40), active))
    draw.point((x + 12, y + 9), fill=_dim((70, 255, 90) if not blink else (40, 110, 50), active))


def _demos(img, x, y, tick, active):
    t = tick * 0.15 if active else 0.0
    for dy in range(ICON_SIZE):
        for dx in range(ICON_SIZE):
            cx, cy = dx - 7.5, dy - 7.5
            if cx * cx + cy * cy > 60:
                continue
            v = (math.sin(dx * 0.5 + t) + math.sin(dy * 0.45 - t)
                 + math.sin((dx + dy) * 0.3 + t * 1.5))
            r = int(127 + 127 * math.sin(v * 1.3))
            g = int(127 + 127 * math.sin(v * 1.3 + 2.1))
            b = int(127 + 127 * math.sin(v * 1.3 + 4.2))
            img.putpixel((x + dx, y + dy), _dim((r, g, b), active))


def _lock(draw, x, y, tick, active):
    gold = _dim((235, 190, 60), active)
    lift = 0
    if active:
        phase = tick % 40
        lift = 2 if 20 <= phase < 30 else (1 if phase in (18, 19, 30, 31) else 0)
    draw.arc([x + 4, y + 1 - lift, x + 11, y + 10 - lift], 180, 360, fill=gold, width=2)
    draw.line([(x + 4, y + 5 - lift), (x + 4, y + 7)], fill=gold, width=2)
    draw.line([(x + 11, y + 5 - lift), (x + 11, y + 7)], fill=gold, width=1)
    draw.rectangle([x + 2, y + 7, x + 13, y + 15], fill=gold)
    hole = _dim((60, 40, 10), active)
    draw.rectangle([x + 7, y + 10, x + 8, y + 12], fill=hole)


def _carousel(draw, x, y, tick, active):
    cx, cy = x + 7.5, y + 7.5
    draw.ellipse([x + 1, y + 1, x + 14, y + 14], outline=_dim((60, 60, 80), active))
    colors = [(255, 80, 80), (80, 220, 90), (80, 140, 255), (250, 210, 60)]
    base = tick * 0.12 if active else 0.0
    for i, c in enumerate(colors):
        a = base + i * math.pi / 2
        px, py = cx + 6 * math.cos(a), cy + 6 * math.sin(a)
        draw.ellipse([px - 1.5, py - 1.5, px + 1.5, py + 1.5], fill=_dim(c, active))


def _settings(draw, x, y, tick, active):
    cx, cy = x + 7.5, y + 7.5
    steel = _dim((170, 175, 190), active)
    rot = tick * 0.08 if active else 0.0
    for i in range(8):
        a = rot + i * math.pi / 4
        x0, y0 = cx + 4.5 * math.cos(a), cy + 4.5 * math.sin(a)
        x1, y1 = cx + 7.2 * math.cos(a), cy + 7.2 * math.sin(a)
        draw.line([(x0, y0), (x1, y1)], fill=steel, width=2)
    draw.ellipse([x + 2, y + 2, x + 13, y + 13], fill=steel)
    draw.ellipse([x + 5, y + 5, x + 10, y + 10], fill=(0, 0, 0))


def _about(draw, x, y, tick, active):
    pulse = 0.75 + 0.25 * math.sin(tick * 0.2) if active else 1.0
    ring = _dim(tuple(int(c * pulse) for c in (80, 190, 255)), active)
    draw.ellipse([x, y, x + 15, y + 15], fill=ring)
    white = _dim((255, 255, 255), active)
    draw.rectangle([x + 7, y + 3, x + 8, y + 4], fill=white)
    draw.rectangle([x + 7, y + 6, x + 8, y + 12], fill=white)
    draw.point((x + 6, y + 6), fill=white)
    draw.line([(x + 6, y + 12), (x + 9, y + 12)], fill=white)


_DRAW = {
    "games": _games,
    "lock": _lock,
    "carousel": _carousel,
    "settings": _settings,
    "about": _about,
}


def draw_icon(img, name, x, y, tick=0, active=True) -> bool:
    """Draw icon ``name`` with its top-left at (x, y); False if unknown."""
    if name == "demos":
        _demos(img, x, y, tick, active)
        return True
    fn = _DRAW.get(name)
    if fn is None:
        return False
    fn(ImageDraw.Draw(img), x, y, tick, active)
    return True
