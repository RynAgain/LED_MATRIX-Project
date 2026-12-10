"""Top-down suburban street: bright customer houses, dim ones that cancelled."""

import math
import random

from PIL import Image, ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display._utils import DIGITS

from .game import (DAY_NAMES, DAYS, INTRO, LIVES, NO_CUSTOMERS, OVER, SUMMARY,
                   WEEK_DONE)
from .street import LEFT, ROUTE_END

SIZE = 64
HUD_H = 7
VAN_ROW = 52                 # screen row of the van's centre
TOP = int(ROUTE_END) + 80    # street image row of world y == 0 is TOP
BELOW = 24

GRASS = ((34, 92, 40), (30, 84, 36), (40, 100, 44))
SIDEWALK = (92, 92, 100)
JOINT = (70, 70, 78)
CURB = (138, 138, 148)
ROAD = (38, 38, 46)
DASH = (170, 145, 40)
PORCH = (150, 108, 66)
PATH = (112, 110, 100)
DOOR = (60, 36, 24)
LIGHT = (255, 214, 110)
WINDOW = (120, 170, 210)
BUSH = ((20, 64, 26), (44, 136, 52), (96, 180, 84))
PACKAGE = ((206, 154, 92), (142, 96, 52))
SHADOW = (12, 16, 12)
HUD_BG = (8, 8, 14)
HUD_LINE = (34, 40, 70)
PROGRESS = (60, 110, 200)
STAR = (255, 210, 60)
GOOD, OK, BAD = (90, 230, 110), (255, 210, 60), (255, 80, 70)
SMILE = (255, 153, 0)
CAR_COLORS = ((190, 40, 40), (40, 70, 180), (40, 150, 70), (170, 170, 176))
STAR_COLORS = {5: STAR, 4: (255, 236, 140), 3: (230, 230, 230), 2: (255, 150, 60), 1: BAD}

# Top-down, front at the top. B body, w wheel, G glass, W roof, O smile, h headlight, k tail light.
VAN = ("hBBBh", "wGGGw", "BGGGB", "BWWWB", "BWWOB", "BOOWB", "wWWWw", "kBBBk")
VAN_COLORS = {"B": (150, 156, 168), "w": (18, 18, 22), "G": (60, 110, 160), "W": (218, 222, 230),
              "O": SMILE, "h": (255, 244, 200), "k": (220, 40, 40)}
CAR = ("kBBBk", "wGGGw", "BCCCB", "BCCCB", "BCCCB", "BGGGB", "wBBBw", "hBBBh")
DOG = ((".bb.", "bbbB"), ("b.b.", "bbbB"))
PIRATE = (".D.", "DFD", "DDD", "D.D")

TINY = {
    "A": ("010", "101", "111", "101", "101"), "D": ("110", "101", "101", "101", "110"),
    "E": ("111", "100", "110", "100", "111"), "F": ("111", "100", "110", "100", "100"),
    "H": ("101", "101", "111", "101", "101"), "I": ("111", "010", "010", "010", "111"),
    "M": ("101", "111", "111", "101", "101"), "N": ("110", "101", "101", "101", "101"),
    "O": ("111", "101", "101", "101", "111"), "R": ("110", "101", "110", "101", "101"),
    "S": ("111", "100", "111", "001", "111"), "T": ("111", "010", "010", "010", "010"),
    "U": ("101", "101", "101", "101", "111"), "W": ("101", "101", "111", "111", "101"),
    "+": ("000", "010", "111", "010", "000"), "-": ("000", "000", "111", "000", "000"),
    ".": ("000", "000", "000", "000", "010"),
}


def _scale(c, k):
    return tuple(max(0, min(255, int(v * k))) for v in c)


def _mix(a, b, t):
    return tuple(int(x + (y - x) * t) for x, y in zip(a, b))


def _tiny(img, text, x, y, color):
    """3x5 text; returns the x after the last glyph."""
    for ch in text:
        rows = TINY.get(ch) or tuple(format(r, "03b") for r in DIGITS.get(ch, DIGITS["0"]))
        if ch == ".":
            _put(img, x, y + 4, color)
            x += 2
            continue
        for ry, row in enumerate(rows):
            for rx, bit in enumerate(row):
                if bit == "1":
                    _put(img, x + rx, y + ry, color)
        x += 4
    return x


def tiny_width(text):
    return sum(2 if ch == "." else 4 for ch in text) - 1


def _put(img, x, y, color):
    if 0 <= x < SIZE and 0 <= y < SIZE:
        img.putpixel((x, y), color)


class Particle:
    __slots__ = ("x", "y", "vx", "vy", "life", "max_life", "color")

    def __init__(self, x, y, vx, vy, life, color):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.life = self.max_life = life
        self.color = color


class Popup:
    """Rising text (digits, ``+``, ``-``) anchored in the world."""

    __slots__ = ("x", "y", "text", "color", "life")

    def __init__(self, x, y, text, color, life=0.9):
        self.x, self.y, self.text, self.color, self.life = x, y, text, color, life


class Renderer:
    def __init__(self, game, seed=None):
        self.rng = random.Random(seed)
        self.street_day = None
        self.street_img = None
        self.particles = []
        self.popups = []
        self.resting = []            # packages lying where they landed: [x, y]
        self.shake = 0.0
        self.flash = {"rating": 0.0, "packages": 0.0}
        self.clock = 0.0
        self._ensure_street(game)

    # -- events ----------------------------------------------------------

    def observe(self, events):
        for e in events:
            handler = getattr(self, "_on_" + e.kind, None)
            if handler:
                handler(e)

    def _burst(self, x, y, color, n, speed, life=0.4):
        for _ in range(n):
            a = self.rng.uniform(0.0, math.tau)
            s = speed * self.rng.uniform(0.3, 1.0)
            self.particles.append(Particle(x, y, math.cos(a) * s, math.sin(a) * s,
                                           life * self.rng.uniform(0.6, 1.0), color))

    def _on_delivered(self, e):
        self.resting.append([e.x, e.y])
        color = STAR_COLORS[e.value]
        self.popups.append(Popup(e.x, e.y, str(e.value), color))
        if e.value >= 4:
            self._burst(e.x, e.y, STAR, 6, 12.0)

    def _on_complaint(self, e):
        self._burst(e.x, e.y, WINDOW, 8, 14.0)
        self.popups.append(Popup(e.x, e.y, "1", BAD))
        self.flash["rating"] = 0.6

    def _on_vandal(self, e):
        self._burst(e.x, e.y, WINDOW if e.detail == "window" else CURB, 8, 14.0)
        self.popups.append(Popup(e.x, e.y, "+%d" % e.value, (200, 200, 255)))

    def _on_thud(self, e):
        self.resting.append([e.x, e.y])
        self._burst(e.x, e.y, (150, 150, 140), 3, 6.0, 0.25)

    def _on_stolen(self, e):
        self.popups.append(Popup(e.x, e.y, "1", BAD))
        self.flash["rating"] = 0.6

    def _on_pirate_bonk(self, e):
        self._burst(e.x, e.y, STAR, 8, 16.0)
        self.popups.append(Popup(e.x, e.y, "+%d" % e.value, STAR))

    def _on_dog_scared(self, e):
        self.popups.append(Popup(e.x, e.y, "+%d" % e.value, (230, 230, 230)))

    def _on_restock(self, e):
        self.popups.append(Popup(e.x, e.y, "+%d" % e.value, GOOD))
        self._burst(e.x, e.y, PACKAGE[0], 5, 10.0)

    def _on_crash(self, e):
        self.shake = 0.3
        self._burst(e.x, e.y + 3.0, (255, 140, 40), 10, 20.0, 0.5)
        self._burst(e.x, e.y + 3.0, (120, 120, 120), 8, 10.0, 0.8)

    def _on_pothole(self, e):
        self.shake = max(self.shake, 0.12)
        self._burst(e.x, e.y, (90, 90, 90), 3, 6.0, 0.3)

    def _on_missed(self, e):
        self.flash["rating"] = 0.6

    def _on_empty(self, e):
        self.flash["packages"] = 0.6

    def _on_rocket_hit(self, e):
        self._burst(e.x, e.y, (255, 255, 255), 14, 26.0, 0.6)
        self._burst(e.x, e.y, (255, 140, 40), 10, 18.0, 0.6)
        self.popups.append(Popup(e.x, e.y, "+%d" % e.value, STAR, 1.4))

    def _on_day_start(self, e):
        self.resting = []

    # -- animation -------------------------------------------------------

    def update(self, game, dt):
        self.clock += dt
        self._ensure_street(game)
        self.shake = max(0.0, self.shake - dt)
        for k in self.flash:
            self.flash[k] = max(0.0, self.flash[k] - dt)
        for p in self.particles:
            p.life -= dt
            p.x += p.vx * dt
            p.y += p.vy * dt
            p.vx *= 0.9
            p.vy *= 0.9
        self.particles = [p for p in self.particles if p.life > 0.0]
        for p in self.popups:
            p.life -= dt
            p.y += 10.0 * dt
        self.popups = [p for p in self.popups if p.life > 0.0]
        self.resting = [r for r in self.resting if r[1] > game.van.y - 20.0]

    def _ensure_street(self, game):
        if self.street_day != game.day or self.street_img is None:
            self.street_img = render_street(game.street)
            self.street_day = game.day

    # -- drawing ---------------------------------------------------------

    def draw(self, game):
        cam = int(math.floor(game.van.y))
        top = TOP - cam - VAN_ROW
        img = self.street_img.crop((0, top, SIZE, top + SIZE))
        self.cam = cam
        self._draw_marks(img, game)
        for hz in game.hazards:
            self._draw_hazard(img, hz)
        for b in game.bundles:
            self._draw_bundle(img, b)
        for pt in game.pirates:
            self._draw_pirate(img, pt)
        self._draw_van(img, game)
        for p in game.flying:
            self._draw_package(img, p.x, p.y, p.height())
        if game.rocket:
            self._draw_rocket(img, game.rocket)
        self._draw_effects(img)
        if self.shake > 0.0:
            dx = 1 if int(self.clock * 40) % 2 else -1
            img = img.transform(img.size, Image.AFFINE, (1, 0, dx, 0, 1, 0))
        self._draw_hud(img, game)
        if game.phase in (INTRO, SUMMARY, OVER):
            self._draw_card(img, game)
        return img

    def sx(self, x):
        return int(math.floor(x))

    def sy(self, y):
        return VAN_ROW + self.cam - int(math.floor(y))

    def _sprite(self, img, rows, colors, cx, cy, flip_v=False):
        rows = rows[::-1] if flip_v else rows
        x0 = int(round(cx - len(rows[0]) / 2))
        y0 = self.sy(cy) - len(rows) // 2
        for ry, row in enumerate(rows):
            for rx, ch in enumerate(row):
                if ch != ".":
                    _put(img, x0 + rx, y0 + ry, colors[ch])

    def _draw_marks(self, img, game):
        for i in game.broken:
            h = game.street.houses[i]
            fx = int(h.rect.x1) - 1 if h.side == LEFT else int(h.rect.x0)
            cy = self.sy((h.rect.y0 + h.rect.y1) / 2)
            for dy, c in ((-2, (20, 20, 30)), (-1, (230, 240, 255)), (0, (20, 20, 30)), (1, (230, 240, 255))):
                _put(img, fx, cy + dy, c)
        for i in game.knocked:
            mx, my = game.street.houses[i].mailbox
            _put(img, self.sx(mx), self.sy(my), (40, 40, 40))
            _put(img, self.sx(mx) + 1, self.sy(my) + 1, (90, 90, 96))
        for x, y in self.resting:
            _put(img, self.sx(x), self.sy(y), PACKAGE[0])
            _put(img, self.sx(x) + 1, self.sy(y), PACKAGE[1])

    def _draw_hazard(self, img, hz):
        if hz.kind == "pothole":
            x, y = self.sx(hz.x) - 1, self.sy(hz.y)
            for dx in range(3):
                _put(img, x + dx, y, (12, 12, 14))
                _put(img, x + dx, y + 1, (78, 78, 86))
            return
        if hz.kind == "dog":
            frame = DOG[int(self.clock * 12) % 2] if hz.awake else DOG[0]
            rows = frame if hz.vx > 0 or (not hz.awake and hz.side == LEFT) else tuple(r[::-1] for r in frame)
            self._sprite(img, rows, {"b": (150, 96, 40), "B": (110, 66, 26)}, hz.x, hz.y)
            if hz.awake and not hz.scared and int(self.clock * 6) % 2:
                _put(img, self.sx(hz.x), self.sy(hz.y) - 3, (255, 255, 255))
            return
        body = CAR_COLORS[hz.color % len(CAR_COLORS)]
        colors = {"B": body, "C": _scale(body, 1.25), "G": (40, 60, 90), "w": (16, 16, 20),
                  "h": (255, 244, 200), "k": (200, 40, 40)}
        if hz.kind == "parked":
            colors["h"], colors["k"] = body, _scale(body, 0.6)
        # Oncoming cars face down the screen.
        self._sprite(img, CAR, colors, hz.x, hz.y, flip_v=hz.kind == "car")

    def _draw_bundle(self, img, b):
        x, y = self.sx(b[0]) - 1, self.sy(b[1]) - 1
        for dx in range(3):
            for dy in range(3):
                _put(img, x + dx, y + dy, PACKAGE[1] if dy == 1 or dx == 1 else PACKAGE[0])
        if int(self.clock * 4) % 2:
            _put(img, x + 1, y - 2, GOOD)

    def _draw_pirate(self, img, pt):
        colors = {"D": (64, 62, 76), "F": (230, 190, 150)}
        if pt.bonked and int(self.clock * 10) % 2:
            colors["D"] = (110, 108, 130)
        self._sprite(img, PIRATE, colors, pt.x, pt.y)
        if pt.bonked:
            a = self.clock * 10.0
            _put(img, self.sx(pt.x + 2.0 * math.cos(a)), self.sy(pt.y + 3.0), STAR)

    def _draw_van(self, img, game):
        van = game.van
        if van.invincible > 0.0 and int(self.clock * 12) % 2 and van.stun <= 0.0:
            return
        colors = dict(VAN_COLORS)
        if van.stun > 0.0:
            colors["B"] = (200, 90, 70)
        if van.bump > 0.0 and int(self.clock * 20) % 2:
            y = van.y + 0.6
        else:
            y = van.y
        self._sprite(img, VAN, colors, van.x, y)

    def _draw_package(self, img, x, y, h):
        sx, sy = self.sx(x), self.sy(y)
        _put(img, sx, sy, SHADOW)
        top = sy - int(round(h))
        size = 2 if h < ARC_BIG else 3
        for dx in range(size):
            for dy in range(size):
                _put(img, sx + dx - size // 2, top + dy - size // 2, PACKAGE[1] if dx == size // 2 else PACKAGE[0])

    def _draw_rocket(self, img, r):
        x, y = self.sx(r.x), self.sy(r.y)
        d = r.direction
        body = (230, 230, 240)
        for i in range(5):
            _put(img, x - d * i, y, body)
        _put(img, x + d, y, (200, 200, 220))
        _put(img, x - d * 3, y - 1, (180, 180, 200))
        _put(img, x - d * 3, y + 1, (180, 180, 200))
        flame = (255, 200, 60) if int(self.clock * 20) % 2 else (255, 110, 30)
        _put(img, x - d * 5, y, flame)
        _put(img, x - d * 6, y, (255, 110, 30))

    def _draw_effects(self, img):
        for p in self.particles:
            _put(img, self.sx(p.x), self.sy(p.y), _scale(p.color, 0.35 + 0.65 * p.life / p.max_life))
        for p in self.popups:
            k = min(1.0, p.life * 2.0)
            x = self.sx(p.x) - tiny_width(p.text) // 2
            x = max(0, min(SIZE - tiny_width(p.text), x))
            _tiny(img, p.text, x, self.sy(p.y) - 7, _scale(p.color, k))

    def _draw_hud(self, img, game):
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, SIZE - 1, HUD_H - 1), fill=HUD_BG)
        progress = max(0.0, min(1.0, game.van.y / ROUTE_END))
        d.line((0, HUD_H - 1, SIZE - 1, HUD_H - 1), fill=HUD_LINE)
        if progress > 0.0:
            d.line((0, HUD_H - 1, int((SIZE - 1) * progress), HUD_H - 1), fill=PROGRESS)
        _tiny(img, DAYS[game.day], 1, 0, (200, 200, 220))
        rating = game.rating()
        color = GOOD if rating >= 4.0 else OK if rating >= 3.0 else BAD
        if self.flash["rating"] > 0.0 and int(self.clock * 12) % 2:
            color = BAD
        _star(img, 15, 2, STAR)
        _tiny(img, "%.1f" % rating, 18, 0, color)
        box = BAD if self.flash["packages"] > 0.0 and int(self.clock * 12) % 2 else PACKAGE[0]
        for dx in range(3):
            for dy in range(3):
                _put(img, 31 + dx, 1 + dy, PACKAGE[1] if dx == 1 else box)
        _tiny(img, str(game.packages), 35, 0, (230, 230, 230) if game.packages else BAD)
        for i in range(LIVES):
            color = VAN_COLORS["W"] if i < game.lives else (50, 50, 60)
            x = SIZE - 4 - i * 4
            for dy in range(4):
                _put(img, x, 1 + dy, color)
                _put(img, x + 1, 1 + dy, color if dy else (60, 110, 160))
            _put(img, x + 1, 3, SMILE if i < game.lives else color)

    def _draw_card(self, img, game):
        d = ImageDraw.Draw(img)
        lines = _card_lines(game)
        h = len(lines) * 9 + 5
        y0 = 12 + (46 - h) // 2
        d.rectangle((3, y0, SIZE - 4, y0 + h), fill=(10, 12, 24), outline=(70, 90, 160))
        y = y0 + 4
        for text, color in lines:
            spacing = 1 if _text_width(text) <= SIZE - 10 else 0
            _draw_text(d, text, (SIZE - _text_width(text, spacing=spacing)) // 2, y, color, spacing=spacing)
            y += 9


ARC_BIG = 2.5


def _star(img, cx, cy, color):
    for dx, dy in ((0, -1), (-1, 0), (0, 0), (1, 0), (0, 1)):
        _put(img, cx + dx, cy + dy, color)


def _card_lines(game):
    if game.phase == INTRO:
        return [(DAY_NAMES[game.day], (230, 230, 240)), ("SUBS %d" % game.customers_today(), STAR)]
    rating = game.rating()
    rating_line = ("%.1f STARS" % rating, GOOD if rating >= 4.0 else OK if rating >= 3.0 else BAD)
    if game.phase == SUMMARY:
        customers = len(game.outcomes)
        lines = [(DAYS[game.day] + " DONE", (230, 230, 240)),
                 ("%d/%d" % (game.delivered_today(), customers), (230, 230, 230)), rating_line]
        if game.perfect:
            lines.append(("PERFECT!", GOOD))
        elif game.cancelled:
            lines.append(("-%d SUBS" % game.cancelled, BAD))
        return lines
    if game.result == WEEK_DONE:
        title = ("PRIME DRIVER", GOOD) if rating >= 4.5 else ("WEEK DONE", (230, 230, 240))
    else:
        title = ("DEACTIVATED", BAD)
    reason = {NO_CUSTOMERS: ("NO SUBS", BAD)}.get(game.result)
    lines = [title, rating_line, ("%d" % game.score, STAR)]
    if reason:
        lines.insert(1, reason)
    return lines


def render_street(street):
    """The whole route as one tall image; ``TOP - y`` is the row of world ``y``."""
    height = TOP + BELOW
    img = Image.new("RGB", (SIZE, height), ROAD)
    px = img.load()
    for row in range(height):
        y = TOP - row
        for x in range(SIZE):
            px[x, row] = _ground(x, y)
    for h in street.houses:
        _house(img, h)
    return img


def _ground(x, y):
    mx = x if x < 32 else 63 - x
    if mx <= 16:
        speckle = ((x * 73856093) ^ (y * 19349663)) & 15
        return GRASS[speckle] if speckle < 3 else GRASS[0]
    if mx <= 19:
        return JOINT if y % 6 == 0 else SIDEWALK
    if mx == 20:
        return CURB
    if x in (31, 32) and y % 8 < 4:
        return DASH
    return ROAD


def _house(img, h):
    px = img.load()
    dim = 1.0 if h.customer else 0.5

    def put(x, y, c):
        row = TOP - int(math.floor(y))
        if 0 <= x < SIZE and 0 <= row < img.height:
            px[x, row] = c

    x0, x1 = int(h.rect.x0), int(h.rect.x1)
    y0, y1 = int(h.rect.y0), int(h.rect.y1)
    ridge = (x0 + x1 - 1) // 2
    for x in range(x0, x1):
        for y in range(y0, y1):
            shade = 1.15 if x < ridge else 0.85 if x > ridge else 0.6
            c = _scale(h.roof, shade * dim)
            if y in (y0, y1 - 1) or x in (x0, x1 - 1):
                c = _scale(h.roof, 0.55 * dim)
            put(x, y, c)
    if h.index % 3 == 0:
        cx = x0 + 2 if h.side == LEFT else x1 - 4
        for dx in range(2):
            for dy in range(2):
                put(cx + dx, y1 - 3 - dy, _scale((110, 70, 60), dim))
    front = x1 - 1 if h.side == LEFT else x0
    pc_y = int((h.porch.y0 + h.porch.y1) / 2)
    put(front, pc_y, _scale(DOOR, max(dim, 0.7)))
    for wy in (y0 + 2, y1 - 3):
        put(front, wy, WINDOW if h.customer else (40, 50, 60))
    for x in range(int(h.porch.x0), int(math.ceil(h.porch.x1))):
        for y in range(int(h.porch.y0), int(h.porch.y1)):
            put(x, y, _scale(PORCH, dim))
    lamp_x = int(h.porch.x1) - 1 if h.side == LEFT else int(h.porch.x0)
    put(lamp_x, int(h.porch.y1) - 1, LIGHT if h.customer else (60, 50, 30))
    walk = range(int(h.porch.x1), 17) if h.side == LEFT else range(47, int(h.porch.x0))
    for x in walk:
        put(x, pc_y, PATH)
    for b in h.bushes:
        bx, by = int(b.x), int(b.y)
        for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, 1), (0, -1)):
            put(bx + dx, by + dy, BUSH[1])
        put(bx + 1, by - 1, BUSH[0])
        put(bx - 1, by + 1, BUSH[2])
    mx, my = h.mailbox
    color = (60, 110, 210) if h.customer else (90, 90, 96)
    put(int(mx), my, color)
    put(int(mx), my - 1, (70, 50, 30))
