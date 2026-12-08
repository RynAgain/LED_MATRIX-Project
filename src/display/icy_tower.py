#!/usr/bin/env python3
"""Icy Tower for the 64x64 LED matrix, played by an AI.

Harold climbs a tower of numbered floors. Running builds speed and speed
makes higher jumps; hitting a wall bounces him back without losing it. Jumps
of two or more floors chain into a combo while the combo clock on the left
wall lasts, and a finished combo of two or more jumps scores floors squared.
Once he leaves the ground floor the tower starts scrolling up on its own,
faster every HURRY_EVERY seconds; falling off the bottom ends the game.
Floors narrow as the tower rises and every THEME_EVERY floors the material
changes on a full-width landing.

The AI plans each jump by simulating the real physics for a set of candidate
inputs (how long to run, then how to steer in the air) and picks the best
landing, with a little noise so it misjudges now and then. Planning is spread
over the first frames on a floor, so no single frame does all of it.

World heights grow upward; floor ``i`` stands at height ``i * FLOOR_GAP``.
"""

import logging
import math
import random
import time

from PIL import Image, ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display._shared import interruptible_sleep, should_stop
from src.display._utils import DIGITS

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 64, 64
FPS = 30
FRAME_INTERVAL = 1.0 / FPS

WALL = 4                        # wall thickness each side
LEFT, RIGHT = WALL + 2, WIDTH - WALL - 3    # range of Harold's centre x
FLOOR_GAP = 10
PLATFORM_H = 3

GRAVITY = 0.15
ACCEL, AIR_ACCEL = 0.09, 0.06
MAX_VX = 1.9
GROUND_FRICTION, AIR_DRAG = 0.8, 0.985
JUMP_BASE, JUMP_SPEED = 2.3, 0.7    # jump speed = base + factor * |vx|
MAX_FALL = 4.0
BOUNCE = 0.95

COMBO_TIME = FPS * 3
SCROLL_START_FLOOR = 5
HURRY_EVERY = FPS * 20
SCROLL_BASE, SCROLL_STEP, SCROLL_MAX = 0.12, 0.09, 0.5
FOLLOW_MARGIN = 22              # keep Harold at least this far below the top
DEATH_MARGIN = 6
GAME_OVER_FRAMES = FPS * 3

THEME_EVERY = 50
PLAN_SPREAD = 4                 # frames the AI spends planning on each floor
RUN_FRAMES = range(0, 40, 4)
AIR_MODES = (1, 0, -1)          # in the air: keep running, let go, steer back

# (name, platform, highlight, shadow, wall brick, tower background)
THEMES = [
    ("ice", (120, 200, 255), (220, 245, 255), (50, 110, 180), (60, 80, 130), (8, 12, 34)),
    ("wood", (170, 105, 50), (225, 160, 90), (95, 55, 25), (90, 60, 40), (22, 12, 8)),
    ("stone", (135, 135, 150), (200, 200, 215), (70, 70, 85), (80, 80, 95), (12, 12, 18)),
    ("candy", (255, 110, 190), (255, 200, 230), (170, 40, 120), (130, 60, 110), (28, 6, 24)),
    ("gold", (240, 190, 50), (255, 240, 150), (150, 100, 10), (120, 95, 40), (20, 14, 2)),
    ("jungle", (80, 190, 80), (170, 240, 140), (30, 100, 40), (50, 90, 50), (4, 18, 8)),
]

WORDS = [(4, "GOOD"), (7, "SWEET"), (15, "GREAT"), (25, "SUPER"), (35, "WOW"),
         (50, "AMAZING"), (70, "EXTREME"), (100, "FANTASTIC")]

SKIN, HAT, SHIRT, PANTS, SHOE = (255, 200, 150), (230, 40, 40), (60, 120, 255), (40, 40, 90), (30, 20, 20)
SPRITES = {                     # 5 wide, 8 tall, facing right; feet on the last row
    "stand": ["..h..", ".hhh.", ".sse.", ".sss.", "ccccc", ".ccc.", ".p.p.", ".o.o."],
    "run1": ["..h..", ".hhh.", ".sse.", ".sss.", ".cccc", "cccc.", ".pp.p", "oo..o"],
    "run2": ["..h..", ".hhh.", ".sse.", ".sss.", "cccc.", ".cccc", "p.pp.", "o..oo"],
    "jump": ["c.h.c", "chhhc", ".sse.", ".sss.", ".ccc.", ".ccc.", ".p.p.", "o...o"],
    "fall": ["..h..", ".hhh.", ".sse.", "csssc", ".ccc.", ".ccc.", "p...p", "o...o"],
}
SPRITE_COLOURS = {"h": HAT, "s": SKIN, "e": (20, 20, 30), "c": SHIRT, "p": PANTS, "o": SHOE}


def theme(floor):
    return THEMES[(floor // THEME_EVERY) % len(THEMES)]


def combo_word(floors):
    word = None
    for need, w in WORDS:
        if floors >= need:
            word = w
    return word


class Platform:
    __slots__ = ("floor", "x0", "x1")

    def __init__(self, floor, x0, x1):
        self.floor, self.x0, self.x1 = floor, x0, x1

    @property
    def height(self):
        return self.floor * FLOOR_GAP

    @property
    def full(self):
        return self.x0 <= WALL and self.x1 >= WIDTH - WALL - 1


class Body:
    """Harold's physical state; copied freely by the planner."""
    __slots__ = ("x", "y", "vx", "vy", "grounded", "floor")

    def __init__(self, x, y, vx=0.0, vy=0.0, grounded=True, floor=0):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.grounded, self.floor = grounded, floor

    def copy(self):
        return Body(self.x, self.y, self.vx, self.vy, self.grounded, self.floor)


def step(body, move, jump, platforms):
    """Advance one frame. Returns the floor landed on this frame, or None."""
    if body.grounded:
        if jump:
            body.vy = JUMP_BASE + JUMP_SPEED * abs(body.vx)
            body.grounded = False
        elif move:
            body.vx = max(-MAX_VX, min(MAX_VX, body.vx + move * ACCEL))
        else:
            body.vx *= GROUND_FRICTION
    else:
        if move:
            body.vx = max(-MAX_VX, min(MAX_VX, body.vx + move * AIR_ACCEL))
        else:
            body.vx *= AIR_DRAG
    body.x += body.vx
    if body.x < LEFT:
        body.x, body.vx = 2 * LEFT - body.x, abs(body.vx) * BOUNCE
    elif body.x > RIGHT:
        body.x, body.vx = 2 * RIGHT - body.x, -abs(body.vx) * BOUNCE

    if body.grounded:
        p = platforms.get(body.floor)
        if p is None or not p.x0 - 1 <= body.x <= p.x1 + 1:
            body.grounded = False
            body.vy = 0.0
        return None

    prev = body.y
    body.vy = max(-MAX_FALL, body.vy - GRAVITY)
    body.y += body.vy
    if body.vy < 0:
        k = int(prev // FLOOR_GAP)
        h = k * FLOOR_GAP
        p = platforms.get(k)
        if p is not None and body.y <= h <= prev and p.x0 - 1 <= body.x <= p.x1 + 1:
            body.y, body.vy, body.grounded, body.floor = float(h), 0.0, True, k
            return k
    return None


def follow_camera(cam, y):
    """Pull the camera up when Harold climbs into the top FOLLOW_MARGIN rows."""
    follow = y - (HEIGHT - FOLLOW_MARGIN)
    return cam + (follow - cam) * 0.25 if follow > cam else cam


class Game:
    def __init__(self, rng=None, best=0):
        self.rng = rng or random.Random()
        self.body = Body((LEFT + RIGHT) / 2, 0.0)
        self.platforms = {0: Platform(0, 0, WIDTH - 1)}
        self.top_floor = 0
        self._extend(14)
        self.cam = -float(PLATFORM_H + 1)     # ground floor visible at the bottom
        self.scrolling = False
        self.scroll_ticks = 0
        self.tick = 0
        self.facing = 1
        self.max_floor = 0
        self.bonus = 0
        self.best = best
        self.combo_jumps = self.combo_floors = self.combo_timer = 0
        self.last_floor = 0
        self.popup = None       # (word, floors, frames left)
        self.hurry = 0          # frames left of the HURRY UP banner
        self.particles = []
        self.over = 0           # game-over frames shown so far, 0 while playing
        self.plan = None
        self._planner = None
        self.skill = self.rng.uniform(0.85, 1.0)
        self.spin = 0.0
        self.lead_move = 1

    # -- tower -----------------------------------------------------------------
    def _extend(self, upto):
        r = self.rng
        while self.top_floor < upto:
            f = self.top_floor + 1
            if f % THEME_EVERY == 0:
                p = Platform(f, 0, WIDTH - 1)
            else:
                w = max(10, 26 - f // 20) + r.randint(-3, 3)
                prev = self.platforms[self.top_floor]
                for _ in range(8):
                    x0 = r.randint(WALL, WIDTH - WALL - w)
                    if abs((x0 + w / 2) - (prev.x0 + prev.x1) / 2) > 6 or prev.full:
                        break
                p = Platform(f, x0, x0 + w - 1)
            self.platforms[f] = p
            self.top_floor = f

    def scroll_speed(self):
        level = self.scroll_ticks // HURRY_EVERY
        return min(SCROLL_MAX, SCROLL_BASE + SCROLL_STEP * level)

    # -- AI --------------------------------------------------------------------
    def _simulate(self, body, d, run, air, lead, cam, speed, lead_move):
        """Land floor and frame count for one candidate, or None if it dies."""
        b = body.copy()
        jumped = False
        for n in range(1, 240):
            if n <= lead:
                move, jump = lead_move, False
            elif not jumped and n <= lead + run:
                move, jump = d, False
            elif not jumped:
                move, jump = d, True
                jumped = True
            else:
                move, jump = d * air, False
            landed = step(b, move, jump, self.platforms)
            cam = follow_camera(cam + speed, b.y)
            if b.y < cam - DEATH_MARGIN + 2:
                return None
            if landed is not None:
                return landed, n, b.y - cam
        return None

    def _lead_move(self, body):
        """Keep running while planning unless that would run off the floor."""
        d = 1 if body.vx >= 0 else -1
        p = self.platforms[body.floor]
        reach = body.x + body.vx * (PLAN_SPREAD + 2) + d * ACCEL * PLAN_SPREAD ** 2
        if p.x0 - 1 <= reach <= p.x1 + 1 or not LEFT < reach < RIGHT:
            return d
        return 0

    def _planning(self):
        body, cam = self.body.copy(), self.cam
        speed = self.scroll_speed() if self.scrolling or self.max_floor >= SCROLL_START_FLOOR - 4 else 0.0
        self.lead_move = self._lead_move(body)
        results = []
        cands = [(d, r, a) for d in (-1, 1) for r in RUN_FRAMES for a in AIR_MODES]
        per = -(-len(cands) // PLAN_SPREAD)
        for i, (d, r, a) in enumerate(cands):
            out = self._simulate(body, d, r, a, PLAN_SPREAD, cam, speed, self.lead_move)
            if out:
                results.append((out[0], out[1], out[2], d, r, a))
            if (i + 1) % per == 0:
                yield
        self.plan = self._choose(results, body.floor)

    def _choose(self, results, floor):
        r = self.rng
        best, best_v = None, -1e9
        combo_live = self.combo_jumps > 0
        for land, frames, room, d, run, air in results:
            gain = land - floor
            v = gain * 10 - frames * 0.08 - max(0.0, 14 - room) * 3
            if gain >= 2:
                v += 12 + (8 if combo_live else 0)
            elif gain <= 0:
                v -= 25
            v += r.gauss(0, 10 * (1.2 - self.skill))
            if v > best_v:
                best, best_v = (d, run, air, land), v
        if best is None:
            best = (r.choice((-1, 1)), r.choice(list(RUN_FRAMES)), r.choice(AIR_MODES), None)
        return {"d": best[0], "run": best[1], "air": best[2], "target": best[3], "n": 0, "jumped": False}

    def _ai(self):
        b = self.body
        if b.grounded and self.plan is None:
            if self._planner is None:
                self._planner = self._planning()
            if next(self._planner, "done") == "done":
                self._planner = None
            if self.plan is None:
                return self.lead_move, False
        if self.plan is None:
            return 0, False
        p = self.plan
        p["n"] += 1
        if not p["jumped"]:
            if p["n"] <= p["run"]:
                return p["d"], False
            p["jumped"] = True
            return p["d"], True
        return p["d"] * p["air"], False

    # -- rules -----------------------------------------------------------------
    def _end_combo(self):
        if self.combo_jumps >= 2:
            self.bonus += self.combo_floors ** 2
            word = combo_word(self.combo_floors)
            if word:
                self.popup = [word, self.combo_floors, FPS * 2]
        self.combo_jumps = self.combo_floors = self.combo_timer = 0

    def _land(self, floor):
        gain = floor - self.last_floor
        if gain >= 2:
            self.combo_jumps += 1
            self.combo_floors += gain
            self.combo_timer = COMBO_TIME
        elif self.combo_jumps:
            self._end_combo()
        self.last_floor = floor
        self.max_floor = max(self.max_floor, floor)
        c = theme(floor)[2]
        for _ in range(4):
            self.particles.append([self.body.x + self.rng.uniform(-2, 2), self.body.y + 1,
                                   self.rng.uniform(-0.6, 0.6), self.rng.uniform(0.2, 0.8), 10, c])
        self.plan = None
        self._planner = None

    def update(self):
        self.tick += 1
        if self.over:
            self.over += 1
            return
        b = self.body
        move, jump = self._ai()
        if move:
            self.facing = move
        landed = step(b, move, jump, self.platforms)
        if landed is not None:
            self._land(landed)
        if not b.grounded and abs(b.vx) > 1.5 and b.vy > 0 and self.combo_jumps:
            self.spin += 0.35 * (1 if b.vx > 0 else -1)
        elif b.grounded:
            self.spin = 0.0
        if self.combo_timer:
            self.combo_timer -= 1
            if not self.combo_timer:
                self._end_combo()
            elif self.rng.random() < 0.5:
                self.particles.append([b.x + self.rng.uniform(-2, 2), b.y + self.rng.uniform(1, 7), 0.0, 0.0,
                                       12, (255, 230, 120)])

        if not self.scrolling and self.max_floor >= SCROLL_START_FLOOR:
            self.scrolling = True
        if self.hurry:
            self.hurry -= 1
        if self.scrolling:
            self.scroll_ticks += 1
            if self.scroll_ticks % HURRY_EVERY == 0 and self.scroll_speed() < SCROLL_MAX + 1e-9:
                self.hurry = FPS * 2
            self.cam += self.scroll_speed()
        self.cam = follow_camera(self.cam, b.y)
        self._extend(int((self.cam + HEIGHT) // FLOOR_GAP) + 4)
        for f in [f for f in self.platforms if f * FLOOR_GAP < self.cam - 20]:
            del self.platforms[f]

        for p in self.particles:
            p[0] += p[2]
            p[1] += p[3]
            p[3] -= 0.05
            p[4] -= 1
        self.particles = [p for p in self.particles if p[4] > 0]
        if self.popup:
            self.popup[2] -= 1
            if self.popup[2] <= 0:
                self.popup = None
        if b.y < self.cam - DEATH_MARGIN:
            if self.combo_jumps:
                self._end_combo()
            self.best = max(self.best, self.score)
            self.over = 1

    @property
    def score(self):
        return 10 * self.max_floor + self.bonus

    @property
    def finished(self):
        return self.over > GAME_OVER_FRAMES

    # -- drawing ---------------------------------------------------------------
    def sy(self, h):
        """Screen row of world height h."""
        return HEIGHT - 1 - int(round(h - self.cam))

    def _tower(self, img):
        d = ImageDraw.Draw(img)
        bg_floor = int(self.cam // FLOOR_GAP)
        bg = theme(bg_floor)[5]
        brick = theme(bg_floor)[4]
        d.rectangle([0, 0, WIDTH, HEIGHT], fill=bg)
        dim = tuple(int(c * 0.45 + b * 0.55) for c, b in zip(brick, bg))
        off = int(self.cam * 0.5)
        for row in range(-1, HEIGHT // 6 + 2):
            y = HEIGHT - 1 - (row * 6 - off % 6)
            d.line([(WALL, y), (WIDTH - WALL, y)], fill=dim)
            shift = 6 if (row + off // 6) % 2 else 0
            for x in range(WALL + shift, WIDTH - WALL, 12):
                d.line([(x, y), (x, y - 5)], fill=dim)
        off = int(self.cam)
        for side in (0, WIDTH - WALL):
            d.rectangle([side, 0, side + WALL - 1, HEIGHT], fill=brick)
            for row in range(-1, HEIGHT // 4 + 2):
                y = HEIGHT - 1 - (row * 4 - off % 4)
                d.line([(side, y), (side + WALL - 1, y)], fill=tuple(c // 2 for c in brick))
                x = side + (1 if (row + off // 4) % 2 else 3)
                d.line([(x, y), (x, y - 3)], fill=tuple(c // 2 for c in brick))
            edge = side + WALL - 1 if side == 0 else side
            d.line([(edge, 0), (edge, HEIGHT)], fill=tuple(min(255, c + 40) for c in brick))

    def _platforms(self, img):
        d = ImageDraw.Draw(img)
        for f, p in self.platforms.items():
            y = self.sy(p.height) + 1
            if y < -2 or y > HEIGHT + 2:
                continue
            _, body, hi, lo, _, _ = theme(f)
            d.rectangle([p.x0, y, p.x1, y + PLATFORM_H - 1], fill=body)
            d.line([(p.x0, y), (p.x1, y)], fill=hi)
            d.line([(p.x0, y + PLATFORM_H - 1), (p.x1, y + PLATFORM_H - 1)], fill=lo)
            if theme(f)[0] == "ice":
                for x in range(p.x0 + 2, p.x1, 5):
                    d.point((x, y + PLATFORM_H), fill=hi)
            if f and f % 10 == 0:
                label = str(f)
                lx = (p.x0 + p.x1) // 2 - (len(label) * 4 - 1) // 2
                _digits(img, label, lx, y + PLATFORM_H + 1, lo if not p.full else hi)

    def _harold(self, img):
        b = self.body
        if b.grounded:
            frame = "stand" if abs(b.vx) < 0.25 else ("run1" if (self.tick // 4) % 2 else "run2")
        else:
            frame = "jump" if b.vy > 0 else "fall"
        sprite = Image.new("RGBA", (5, 8))
        px = sprite.load()
        for y, row in enumerate(SPRITES[frame]):
            for x, ch in enumerate(row if self.facing > 0 else row[::-1]):
                if ch != ".":
                    px[x, y] = SPRITE_COLOURS[ch] + (255,)
        top = self.sy(b.y) - 7
        left = int(round(b.x)) - 2
        if self.spin:
            big = sprite.resize((10, 16), Image.NEAREST).rotate(math.degrees(self.spin), expand=True)
            sprite = big.resize((big.width // 2, big.height // 2), Image.NEAREST)
            left = int(round(b.x)) - sprite.width // 2
            top = self.sy(b.y) - 4 - sprite.height // 2
        img.paste(sprite, (left, top), sprite)

    def _hud(self, img):
        d = ImageDraw.Draw(img)
        label = str(self.max_floor)
        w = len(label) * 4 + 1
        d.rectangle([WALL, 0, WALL + w, 6], fill=(0, 0, 0))
        _digits(img, label, WALL + 1, 1, (255, 255, 255))
        score = str(self.score)
        sw = len(score) * 4 + 1
        d.rectangle([WIDTH - WALL - sw - 1, 0, WIDTH - WALL - 1, 6], fill=(0, 0, 0))
        _digits(img, score, WIDTH - WALL - sw, 1, (255, 220, 90))
        if self.combo_timer:
            h = int((HEIGHT - 12) * self.combo_timer / COMBO_TIME)
            d.rectangle([0, HEIGHT - 2 - h, 1, HEIGHT - 2], fill=(255, 200, 40))
            n = str(self.combo_floors)
            _digits(img, n, WALL + 1, 8, (255, 200, 40))
        if self.scrolling:
            cx, cy = WIDTH - 3, HEIGHT - 4
            d.ellipse([cx - 2, cy - 2, cx + 2, cy + 2], fill=(230, 230, 240))
            a = 2 * math.pi * (self.scroll_ticks % HURRY_EVERY) / HURRY_EVERY
            d.line([(cx, cy), (cx + round(math.sin(a) * 2), cy - round(math.cos(a) * 2))], fill=(200, 30, 30))
        if self.over:
            return
        if self.hurry and (self.hurry // 5) % 2:
            for i, text in enumerate(("HURRY", "UP!")):
                _shadow_text(d, text, 38 + i * 9, (255, 60, 60))
        if self.popup:
            word, floors, left = self.popup
            colour = tuple(int(c * min(1.0, left / 15)) for c in (255, 230, 80))
            _shadow_text(d, word, 14, colour)
            _shadow_text(d, f"{floors} FLOORS", 23, colour)

    def _game_over(self, img):
        dark = Image.new("RGB", img.size, (0, 0, 0))
        img = Image.blend(img, dark, min(0.75, self.over / 20))
        d = ImageDraw.Draw(img)
        for text, y, c in (("GAME", 10, (255, 80, 80)), ("OVER", 19, (255, 80, 80)),
                           (f"FLOOR {self.max_floor}", 32, (255, 255, 255)),
                           (f"SCORE {self.score}", 41, (255, 220, 90)),
                           (f"BEST {self.best}", 50, (120, 200, 255))):
            _draw_text(d, text, (WIDTH - _text_width(text)) // 2, y, c)
        return img

    def render(self):
        img = Image.new("RGB", (WIDTH, HEIGHT))
        self._tower(img)
        self._platforms(img)
        d = ImageDraw.Draw(img)
        for x, y, _, _, life, c in self.particles:
            d.point((x, self.sy(y)), fill=tuple(int(v * min(1.0, life / 8)) for v in c))
        if not self.over:
            self._harold(img)
        self._hud(img)
        if self.over:
            img = self._game_over(img)
        return img


def _shadow_text(d, text, y, colour):
    x = (WIDTH - _text_width(text)) // 2
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):
        _draw_text(d, text, x + dx, y + dy, (0, 0, 0))
    _draw_text(d, text, x, y, colour)


def _digits(img, text, x, y, colour):
    px = img.load()
    for i, ch in enumerate(text):
        rows = DIGITS.get(ch)
        if not rows:
            continue
        for ry, bits in enumerate(rows):
            for cx in range(3):
                if bits & (1 << (2 - cx)):
                    X, Y = x + i * 4 + cx, y + ry
                    if 0 <= X < WIDTH and 0 <= Y < HEIGHT:
                        px[X, Y] = colour


_session = {"game": None, "best": 0, "rng": random.Random()}


def _pace(start):
    rest = FRAME_INTERVAL - (time.monotonic() - start)
    return rest <= 0 or interruptible_sleep(rest)


def _play(matrix, duration):
    s = _session
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline and not should_stop():
        game = s["game"]
        if game is None or game.finished:
            s["best"] = max(s["best"], game.best if game else 0)
            game = s["game"] = Game(s["rng"], s["best"])
        start = time.monotonic()
        game.update()
        matrix.SetImage(game.render())
        if not _pace(start):
            break
    if s["game"] is not None:
        s["best"] = max(s["best"], s["game"].best)


def run(matrix, duration=60):
    """Play Icy Tower for duration seconds; a game in progress carries over."""
    try:
        _play(matrix, duration)
    except Exception as e:
        logger.error("Error in icy_tower: %s", e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:
            pass
