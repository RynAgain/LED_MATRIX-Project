"""Procedural art for the isometric dungeon: themes, wall blocks, floors, light and sprites.

Everything here is albedo at full light. The renderer multiplies it by a
light layer (torch, sconces, ambient) and adds a glow layer for things that
shine on their own: flames, eyes, ember cracks and the stairs.
"""

import math

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .constants import (
    MAP_W, MAP_H, TILE_W, TILE_H, FLOOR_TEX, T_WALL, T_DOOR, T_LOCKED, T_STAIRS,
    SCONCE_RADIUS, SCONCE_POWER,
)

HW, HH = TILE_W // 2, TILE_H // 2

# A theme every three floors, cycling: depth 1-3 crypt, 4-6 sewer, ...
THEMES = [
    {"name": "crypt", "stone": (112, 116, 140), "mortar": (34, 34, 48), "floor": (96, 92, 104),
     "beam": (70, 50, 34), "detail": (52, 120, 64), "glow": None, "cloth": (160, 30, 40)},
    {"name": "sewer", "stone": (88, 116, 94), "mortar": (24, 36, 30), "floor": (78, 94, 80),
     "beam": (60, 56, 40), "detail": (80, 150, 70), "glow": None, "cloth": (40, 76, 150)},
    {"name": "catacomb", "stone": (156, 134, 104), "mortar": (56, 44, 32), "floor": (124, 108, 86),
     "beam": (84, 60, 38), "detail": (226, 216, 190), "glow": None, "cloth": (110, 40, 110)},
    {"name": "ember", "stone": (92, 70, 70), "mortar": (26, 14, 14), "floor": (80, 62, 58),
     "beam": (44, 30, 26), "detail": (110, 70, 56), "glow": (255, 100, 24), "cloth": (40, 30, 30)},
]

PLAIN, MOSS, CRACK, BANNER, SCONCE = range(5)


def theme_for(depth):
    return THEMES[((depth - 1) // 3) % len(THEMES)]


def _h(*key):
    """Stable pseudo-random 0..1 from integers."""
    v = 0x9E3779B1
    for k in key:
        v = (v ^ (k & 0xFFFFFFFF)) * 0x85EBCA6B & 0xFFFFFFFF
        v ^= v >> 13
    return (v & 0xFFFF) / 0xFFFF


def _scale(c, k):
    return tuple(max(0, min(255, int(v * k))) for v in c)


def _mix(a, b, t):
    return tuple(int(x + (y - x) * t) for x, y in zip(a, b))


# ---------------------------------------------------------------------------
# Wall blocks
# ---------------------------------------------------------------------------

def block_pixels(height):
    """(px, py, face, u, v) for every pixel of a block `height` tall.

    The cap is a TILE_W x TILE_H diamond whose top corner sits at (HW, 0);
    the left face is the cell's +y side, the right face its +x side.
    """
    out = []
    for py in range(TILE_H + height):
        for px in range(TILE_W):
            x, y = px + 0.5, py + 0.5
            if abs(x - HW) / HW + abs(y - HH) / HH <= 1:
                out.append((px, py, "top", x, y))
            elif x < HW:
                v = y - (HH + x / 2)
                if 0 <= v <= height:
                    out.append((px, py, "left", x, v))
            else:
                v = y - (TILE_H - (x - HW) / 2)
                if 0 <= v <= height:
                    out.append((px, py, "right", x - HW, v))
    return out


FACE_SHADE = {"left": 0.9, "right": 0.64}


def _stone_face(theme, u, v, height, seed, face):
    course = 4
    row = int(v) // course
    iv = int(v) % course
    shift = (row * 3) % 5
    iu = int(u) + shift
    if iv == course - 1 or iu % 5 == 4:
        c = theme["mortar"]
    else:
        k = 0.82 + 0.3 * _h(seed, row, iu // 5, face == "left")
        c = _scale(theme["stone"], k)
        if iv == 0:
            c = _mix(c, (255, 255, 255), 0.14)
        elif iv == course - 2:
            c = _scale(c, 0.85)
        if _h(seed, int(u), int(v), 7) < 0.06:
            c = _scale(c, 0.7)
    if v > height - 1.5:
        c = _scale(c, 0.7)
    return c


def _decorate(theme, variant, c, u, v, height, seed):
    """Albedo and glow for one face pixel with its decoration."""
    glow = None
    if variant == MOSS and _h(seed, int(u), int(v), 3) < (v / max(1, height)) ** 2 * 0.7:
        c = _mix(c, theme["detail"], 0.75)
    elif variant == CRACK:
        path = 3 + int(_h(seed, int(v) // 2, 5) * 3)
        if int(u) == path and v > 2:
            c = _scale(theme["mortar"], 0.6)
            if theme["glow"]:
                glow = theme["glow"]
    elif variant == BANNER and height > 8:
        cloth = theme["cloth"]
        if v < 1.5 and 1 <= u < 7:
            c = (120, 90, 40)
        elif 2 <= u < 6 and 1.5 <= v < 10:
            c = _mix(cloth, (255, 255, 255), 0.25) if u < 3 else cloth
            if 3 <= u < 5 and 4 <= v < 6:
                c = (230, 186, 70)
        elif 10 <= v < 12 and abs(u - 4) < 12 - v:
            c = _scale(cloth, 0.8)
    elif variant == SCONCE and height > 8:
        if 3 <= u < 5 and 8 <= v < 9.5:
            c = (70, 62, 58)
        elif 3.5 <= u < 4.5 and 5 <= v < 8:
            c = (110, 72, 40)
    return c, glow


def _plank_face(locked, u, v, height):
    """One pixel of a door leaf: planks, two iron bands and a handle or lock."""
    full = v + (16 - height)
    iu = int(u)
    if iu == 0 or u > 7.4:
        c = (34, 22, 14)                      # frame
    elif iu % 3 == 0:
        c = (52, 32, 18)                      # plank gap
    else:
        c = (96, 62, 34) if iu % 3 == 1 else (76, 48, 26)
    if int(full) in (2, 3, 11, 12):
        iron = (126, 128, 140) if locked else (82, 78, 74)
        c = iron if iu % 4 else _scale(iron, 0.6)
        if int(full) in (2, 11) and iu % 4 == 2:
            c = (178, 180, 192)
    if locked:
        if 2.5 <= u < 5.5 and 6 <= full < 9.5:
            c = (226, 180, 66)
            if 3.4 <= u < 4.6 and 6.8 <= full < 8.6:
                c = (28, 20, 12)
    elif 5.0 <= u < 6.6 and 7 <= full < 9:
        c = (196, 170, 90) if 5.4 <= u < 6.2 and full < 8 else (120, 100, 50)
    return c


def build_block(theme, height, left=PLAIN, right=PLAIN, seed=0, door=None):
    """(RGBA albedo, RGB glow) for one wall block or door slab."""
    img = Image.new("RGBA", (TILE_W, TILE_H + height), (0, 0, 0, 0))
    glow = Image.new("RGB", img.size)
    px, gx = img.load(), glow.load()
    for x, y, face, u, v in block_pixels(height):
        g = None
        if face == "top":
            if door is not None:
                c = (54, 36, 22) if abs(u - HW) / HW + abs(v - HH) / HH > 0.6 else (74, 50, 30)
            else:
                edge = abs(u - HW) / HW + abs(v - HH) / HH
                c = _scale(_mix(theme["stone"], theme["mortar"], 0.3), 0.95 + 0.15 * _h(seed, x, y))
                if edge > 0.72:
                    c = _mix(c, (255, 255, 255), 0.18)
        elif door is not None:
            c = _scale(_plank_face(door == T_LOCKED, u, v, height), FACE_SHADE[face])
        else:
            c = _stone_face(theme, u, v, height, seed, face)
            c, g = _decorate(theme, left if face == "left" else right, c, u, v, height, seed)
            c = _scale(c, FACE_SHADE[face])
        px[x, y] = c + (255,)
        if g:
            gx[x, y] = g
    return img, glow


FLAME_FACE = {"left": (4, 9), "right": (12, 9)}   # torch tip on a tall block's faces, block coords


# ---------------------------------------------------------------------------
# Floor and light, in grid space (the renderer projects them)
# ---------------------------------------------------------------------------

def floor_texture(fm, depth):
    """(albedo, glow) for one floor, FLOOR_TEX texels per cell, grid aligned."""
    theme = theme_for(depth)
    n = FLOOR_TEX
    floor = Image.new("RGB", (MAP_W * n, MAP_H * n))
    glow = Image.new("RGB", floor.size)
    fp, gp = floor.load(), glow.load()
    grout = _mix(theme["floor"], theme["mortar"], 0.7)
    for y in range(MAP_H):
        for x in range(MAP_W):
            t = fm.tile(x, y)
            if t == T_WALL:
                continue
            back_x = fm.tile(x - 1, y) == T_WALL
            back_y = fm.tile(x, y - 1) == T_WALL
            for j in range(n):
                for i in range(n):
                    li, lj = i % 4, j % 4
                    if li == 3 or lj == 3:
                        c = grout
                    else:
                        c = _scale(theme["floor"], 0.8 + 0.32 * _h(x * 2 + i // 4, y * 2 + j // 4, depth))
                        if li == 0 or lj == 0:
                            c = _mix(c, (255, 255, 255), 0.08)
                    if back_x and i < 2:
                        c = _scale(c, 0.55 + 0.25 * i)
                    if back_y and j < 2:
                        c = _scale(c, 0.55 + 0.25 * j)
                    fp[x * n + i, y * n + j] = c
            _floor_detail(fp, gp, theme, fm, x, y, t, depth)
    return floor, glow


def _floor_detail(fp, gp, theme, fm, x, y, t, depth):
    n = FLOOR_TEX
    X, Y = x * n, y * n
    if t == T_STAIRS:
        for j in range(n):
            for i in range(n):
                ring = min(i, j, n - 1 - i, n - 1 - j)
                fp[X + i, Y + j] = _scale((90, 90, 104), max(0.08, 1 - ring * 0.32))
                if ring == 0:
                    gp[X + i, Y + j] = (30, 70, 150)
        return
    if t in (T_DOOR, T_LOCKED):
        for j in range(n):
            for i in range(n):
                if 2 <= i < 6 or 2 <= j < 6:
                    fp[X + i, Y + j] = (70, 48, 30)
        return
    roll = _h(x, y, depth, 11)
    cx, cy = X + 2 + int(_h(x, y, 1) * 4), Y + 2 + int(_h(x, y, 2) * 4)
    name = theme["name"]
    if roll < 0.1:
        if name == "sewer":
            for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (1, 1)):
                fp[cx + dx, cy + dy] = (34, 64, 76)
            fp[cx, cy] = (120, 170, 180)
        elif name == "catacomb":
            for dx in (-1, 0, 1):
                fp[cx + dx, cy] = theme["detail"]
            fp[cx - 1, cy - 1] = fp[cx + 1, cy + 1] = theme["detail"]
        elif theme["glow"]:
            for k in range(-1, 2):
                gp[cx + k, cy + k] = theme["glow"]
                fp[cx + k, cy + k] = (40, 16, 10)
        else:
            for k in range(-1, 2):
                fp[cx + k, cy - (k > 0)] = _scale(theme["floor"], 0.45)
    elif roll < 0.18 and name in ("crypt", "sewer"):
        fp[cx, cy] = fp[cx + 1, cy] = theme["detail"]


_POOL = {}


def _pool(rx, ry, colour):
    """Soft additive light pool, an ellipse with radii rx, ry."""
    key = (rx, ry, colour)
    if key not in _POOL:
        img = Image.new("RGB", (rx * 2 + 1, ry * 2 + 1))
        px = img.load()
        for y in range(img.height):
            for x in range(img.width):
                d = math.hypot((x - rx) / rx, (y - ry) / ry)
                k = max(0.0, 1.0 - d) ** 1.5
                px[x, y] = tuple(int(c * k) for c in colour)
        _POOL[key] = img
    return _POOL[key]


LIGHT_RES = 4        # light map texels per cell


def light_map(fm):
    """Sconce light on the floor, LIGHT_RES texels per cell, 255 = full."""
    img = Image.new("RGB", (MAP_W * LIGHT_RES, MAP_H * LIGHT_RES))
    r = int(SCONCE_RADIUS * LIGHT_RES)
    pool = _pool(r, r, tuple(int(255 * SCONCE_POWER * c) for c in (1.0, 0.74, 0.44)))
    for wx, wy in fm.torches:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if fm.tile(wx + dx, wy + dy) == T_WALL:
                continue
            cx = int((wx + 0.5 + dx * 0.6) * LIGHT_RES)
            cy = int((wy + 0.5 + dy * 0.6) * LIGHT_RES)
            box = (cx - r, cy - r)
            region = img.crop((box[0], box[1], box[0] + pool.width, box[1] + pool.height))
            img.paste(ImageChops.add(region, pool), box)
    mask = Image.new("L", img.size, 0)
    md = ImageDraw.Draw(mask)
    for y in range(MAP_H):
        for x in range(MAP_W):
            if fm.tile(x, y) != T_WALL:
                md.rectangle([x * LIGHT_RES - 1, y * LIGHT_RES - 1,
                              (x + 1) * LIGHT_RES, (y + 1) * LIGHT_RES], fill=255)
    lit = Image.new("RGB", img.size)
    lit.paste(img, (0, 0), mask)
    return lit.filter(ImageFilter.BoxBlur(1))


# ---------------------------------------------------------------------------
# Sprites
# ---------------------------------------------------------------------------

class Sprite:
    """RGBA art, its glow (RGB, black where nothing shines) and an optional anchor point."""

    def __init__(self, img, glow, anchor=None):
        self.img = img
        self.glow = glow
        self.alpha = img.getchannel("A")
        self.solid = self.alpha.point(lambda a: 255 if a else 0)
        self.w, self.h = img.size
        self.anchor = anchor
        self._mirror = None

    def mirror(self):
        """The left-right flip of this sprite; mirroring twice returns the original."""
        if self._mirror is None:
            flip = Image.Transpose.FLIP_LEFT_RIGHT
            anchor = None if self.anchor is None else (self.w - 1 - self.anchor[0], self.anchor[1])
            self._mirror = Sprite(self.img.transpose(flip), self.glow.transpose(flip), anchor)
            self._mirror._mirror = self
        return self._mirror


def _sprite(rows, palette, glow=None, anchor=None):
    w = max(len(r) for r in rows)
    img = Image.new("RGBA", (w, len(rows)), (0, 0, 0, 0))
    g = Image.new("RGB", img.size)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch == ".":
                continue
            img.putpixel((x, y), palette[ch])
            if glow and ch in glow:
                g.putpixel((x, y), glow[ch])
    return Sprite(img, g, anchor)


def _rgba(c, a=255):
    return tuple(c) + (a,)


OUTLINE = _rgba((16, 12, 20))

HERO_PALETTE = {
    "K": OUTLINE, "h": _rgba((134, 140, 156)), "H": _rgba((214, 220, 232)), "d": _rgba((78, 82, 98)),
    "y": _rgba((255, 220, 140)), "s": _rgba((222, 168, 126)), "T": _rgba((90, 136, 214)),
    "t": _rgba((56, 94, 172)), "u": _rgba((32, 56, 114)), "b": _rgba((96, 58, 30)),
    "g": _rgba((240, 196, 70)), "p": _rgba((74, 64, 78)), "P": _rgba((48, 40, 52)),
    "o": _rgba((96, 60, 36)), "c": _rgba((150, 28, 40)), "C": _rgba((204, 56, 62)),
    "w": _rgba((218, 224, 240)), "f": _rgba((116, 76, 42)),
}
HERO_GLOW = {"y": (120, 90, 40)}

_HERO_FRONT = [
    "......cC....",
    ".....KcCK...",
    "....KHHhK...",
    "...KHhhhdK..",
    "f..KhhhhdK..",
    "f..KyKKKdK..",
    "f..KhhhhdK..",
    "f.KKKhhdKKK.",
    "fKTTKKKKuuK.",
    "sKTTTttuuKsK",
    ".KTTttttuKsw",
    "..KbbgbbbK.w",
    "..KpppPPPK.w",
]
_HERO_BACK = [
    "....Cc......",
    "...KCcK.....",
    "...KhHHK....",
    "..KdhhHhK...",
    "..KdhhhhK..f",
    "..KdhhhhK..f",
    "..KddhhhK..f",
    ".KKKddhKKK.f",
    ".KuuKKKKTTKf",
    "KsKcCCCCcKsK",
    "wsKcCCCCcK..",
    "w.KcCCCCcK..",
    "w.KccCCccK..",
]
_LEGS = [
    ["..KppKKPPK..", "..KppK.PPK..", ".KooK..KooK."],
    ["..KppKKPPK..", ".KppK..KPPK.", ".KooK...KoK."],
    ["...KpKKPK...", "...KpKKPK...", "...KooKoK..."],
]


def _hero(body, anchor):
    return [_sprite(body + legs, HERO_PALETTE, HERO_GLOW, anchor) for legs in _LEGS]


HERO = {"front": _hero(_HERO_FRONT, (0, 3)), "back": _hero(_HERO_BACK, (11, 3))}

FLAMES = [
    _sprite(rows, {"r": _rgba((220, 70, 10)), "o": _rgba((255, 150, 30)), "y": _rgba((255, 230, 120))},
            {"r": (220, 70, 10), "o": (255, 150, 30), "y": (255, 240, 160)})
    for rows in (
        [".r.", "ror", "oyo", ".o."],
        ["r..", "ror", "oyo", ".o."],
        ["..r", "ro.", "oyo", ".o."],
    )
]

_EYE_RED = (255, 40, 30)
SLIME = [_sprite(rows, {"K": _rgba((10, 40, 16)), "G": _rgba((70, 196, 84), 225), "g": _rgba((34, 120, 46), 235),
                        "H": _rgba((200, 255, 200)), "e": _rgba((14, 30, 14)), "m": _rgba((20, 70, 30))},
                 {"H": (20, 60, 20)})
         for rows in (
             ["...KKKK...", "..KGHHGK..", ".KGHGGGGK.", ".KGeGGeGK.", "KgGGGGGGgK", "KgGGmmGGgK", ".KKKKKKKK."],
             ["..........", "...KKKK...", ".KKGHHGKK.", "KGHGeGGeGK", "KgGGGGGGgK", "KgGGmmGGgK", "KKKKKKKKKK"],
         )]
BAT = [_sprite(rows, {"K": OUTLINE, "w": _rgba((158, 126, 190)), "b": _rgba((104, 80, 124)),
                      "e": _rgba(_EYE_RED)}, {"e": _EYE_RED})
       for rows in (
           ["K.........K", "KK.......KK", "KwK.KKK.KwK", ".KwKbbbKwK.", "..KKbebKK..", "....KbK...."],
           ["....KKK....", "..KKbbbKK..", ".KwKbebKwK.", "KwwKKbKKwwK", "Kw.......wK", "K.........K"],
       )]
SKELETON = [_sprite(rows, {"K": OUTLINE, "b": _rgba((226, 220, 200)), "B": _rgba((160, 150, 130)),
                           "e": _rgba(_EYE_RED), "r": _rgba((110, 80, 40))}, {"e": _EYE_RED})
            for rows in (
                ["...KKKK...", "..KbbbbK..", "..KebebK..", "..KbbbbK..", "...KBKBK..", "..KKbbKK..",
                 ".KbKBbKbK.", ".KbKbBKbKr", "KbK.KbK.Kr", "....bbB..r", "...KbKbK..", "...Kb.Kb..",
                 "...Kb.Kb..", "..KbK.KbK."],
                ["...KKKK...", "..KbbbbK..", "..KebebK..", "..KbbbbK..", "...KBKBK..", "..KKbbKK..",
                 ".KbKBbKbK.", ".KbKbBKbKr", "KbK.KbK.Kr", "....bbB..r", "...KbKbK..", "..Kb..Kb..",
                 "..Kb...Kb.", ".KbK...KbK"],
            )]
GHOST = [_sprite(rows, {"K": _rgba((60, 70, 100), 160), "w": _rgba((196, 210, 240), 170),
                        "W": _rgba((255, 255, 255), 200), "e": _rgba((120, 255, 255)), "m": _rgba((40, 40, 70), 200)},
                 {"e": (80, 220, 255), "W": (40, 50, 70)})
         for rows in (
             ["...KKKK...", "..KwwwwK..", ".KwWWwwwK.", ".KweWWewK.", ".KwwwwwwK.", ".KwwmmwwK.",
              ".KwwwwwwK.", "KwwwwwwwwK", "KwwwwwwwwK", "KwKwwKwwKK", "K..K..K..."],
             ["...KKKK...", "..KwwwwK..", ".KwWWwwwK.", ".KweWWewK.", ".KwwwwwwK.", ".KwwmmwwK.",
              ".KwwwwwwK.", "KwwwwwwwwK", "KwwwwwwwwK", "KKwwKwwKwK", "..K..K..K."],
         )]
GOLD = _sprite(["..yY...", ".yYYy..", "yYyyYyo", "oyoyoyo"],
               {"y": _rgba((230, 180, 40)), "Y": _rgba((255, 236, 120)), "o": _rgba((150, 100, 20))},
               {"Y": (90, 70, 10)})
POTION = _sprite([
    "..KK..",
    "..Kc..",
    "..Kg..",
    ".KgGK.",
    "KrRrrK",
    "KRrrrK",
    "KrrrrK",
    ".KrrK.",
    "..KK..",
], {"K": OUTLINE, "c": _rgba((150, 108, 60)), "g": _rgba((196, 206, 224)), "G": _rgba((236, 244, 255)),
    "r": _rgba((206, 34, 82)), "R": _rgba((255, 146, 184))},
    {"r": (84, 10, 36), "R": (150, 60, 92), "G": (50, 54, 60)})
KEY = _sprite([".yy....", "y..yyyy", ".yy.y.y"],
              {"y": _rgba((255, 210, 70))}, {"y": (110, 80, 20)})

SPRITES = {
    "slime": SLIME, "bat": BAT, "skeleton": SKELETON, "ghost": GHOST,
    "gold": [GOLD], "potion": [POTION], "key": [KEY],
}


def shadow(width):
    """Soft dark ellipse to sit under a sprite."""
    w = max(3, width)
    img = Image.new("L", (w, 3))
    d = ImageDraw.Draw(img)
    d.ellipse([0, 0, w - 1, 2], fill=120)
    d.line([(1, 1), (w - 2, 1)], fill=150)
    return img
