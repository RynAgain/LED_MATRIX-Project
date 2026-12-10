"""Neon Line look: light outlines on near-black shapes, team-coloured wizards."""

import math
import random

from PIL import Image, ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display._utils import _draw_digit

from .arena import GOAL_WIDTH, GOAL_X, LEFT, SIDES, TUNNEL, WIDTH
from .vec import contains
from .wizard import FLAP_COST, MAX_MANA
from .world import COUNTDOWN_PHASE, OVER, SCORED

SIZE = 64
# Screen row of the world cell ``0 <= y < 1``, the first open row above the floor.
FLOOR_ROW = 56


def _rgb(hex_value):
    return (hex_value >> 16) & 255, (hex_value >> 8) & 255, hex_value & 255


SKY = tuple(_rgb(c) for c in (0x050409, 0x0a0913, 0x0e0c1a))
FAR = _rgb(0x30304a)
LINE = _rgb(0xe8e6f0)
FILL = _rgb(0x07060c)
PIT = _rgb(0x050409)
SKIN = _rgb(0x08070e)
DUST = _rgb(0x9090b0)
HURT = (255, 90, 90)
# (main, dark, light) per side.
TEAMS = (
    tuple(_rgb(c) for c in (0x1d6b3c, 0x10402a, 0x4dff88)),
    tuple(_rgb(c) for c in (0x4a2a80, 0x2c1850, 0xc978ff)),
)

# Facing right. H hat, L arm (team light), R robe, r feet, K face, E eye, X hurt eye.
POSES = {
    "idle": ("..H.", ".HH.", "HHHH", ".KE.", ".RR.", ".rr."),
    "run0": ("..H.", ".HH.", "HHHH", ".KE.", ".RR.", "r..r"),
    "run1": ("..H.", ".HH.", "HHHH", ".KE.", ".RRL", ".rr."),
    "rise": (".H..", ".HH.", "HHHH", ".KE.", "LRRL", ".r.."),
    "flap": ("..H.", ".HH.", "HHHH", "LKEL", ".RR.", "r..r"),
    "fall": ("...H", ".HH.", "HHHH", ".KE.", ".RR.", "r..r"),
    "cast": ("..H.", ".HH.", "HHHH", ".KEL", ".RRL", ".rr."),
    "hurt": ("H...", ".HH.", ".HHH", ".KX.", "LRRL", "r..r"),
    "slide": ("HH..", "HHKE", "rRRr"),
}
FLAP_POSE_TIME = 0.25
CAST_POSE_TIME = 0.3
SQUASH_TIME = 0.08
TRAIL = 6
# Between the kickoff ball and the low platform.
BOX_TOP = 26


def screen_x(x):
    return int(math.floor(x))


def screen_y(y):
    return FLOOR_ROW - int(math.floor(y))


def _scale(color, k):
    return tuple(max(0, min(255, int(c * k))) for c in color)


def _put(img, x, y, color):
    if 0 <= x < SIZE and 0 <= y < SIZE:
        img.putpixel((x, y), color)


class Particle:
    __slots__ = ("x", "y", "vx", "vy", "life", "max_life", "color", "gravity")

    def __init__(self, x, y, vx, vy, life, color, gravity=0.0):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.life = self.max_life = life
        self.color, self.gravity = color, gravity


class Renderer:
    def __init__(self, world, seed=None):
        self.rng = random.Random(seed)
        self.background = self._backdrop(world.arena)
        self.particles = []
        self.rings = []          # [x, y, radius, max_radius, color]
        self.trail = []
        self.flap_time = [9.0, 9.0]
        self.cast_time = [9.0, 9.0]
        self.land_time = [9.0, 9.0]
        self.blink = [0.0, 0.0]
        self.banner = None       # (text, color, seconds left)
        self.clock = 0.0

    # -- events ----------------------------------------------------------

    def observe(self, events):
        for e in events:
            handler = getattr(self, "_on_" + e.kind, None)
            if handler:
                handler(e)

    def _burst(self, x, y, color, count, speed, life=0.35, gravity=0.0):
        for _ in range(count):
            a = self.rng.uniform(0.0, math.tau)
            s = speed * self.rng.uniform(0.4, 1.0)
            self.particles.append(Particle(x, y, math.cos(a) * s, math.sin(a) * s,
                                           life * self.rng.uniform(0.6, 1.0), color, gravity))

    def _dust(self, e):
        for d in (-1.0, 1.0):
            self.particles.append(Particle(e.x + d * 2.0, e.y + 0.5, d * 14.0, 4.0, 0.25, DUST))

    _on_jump = _dust
    _on_slide = _dust

    def _on_land(self, e):
        self.land_time[e.side] = 0.0
        if e.value > 60.0:
            self._dust(e)

    def _on_lift(self, e):
        self._dust(e)
        self.particles.append(Particle(e.x, e.y + 6.0, 0.0, 30.0, 0.3, TEAMS[e.side][2]))

    def _on_flap(self, e):
        self.flap_time[e.side] = 0.0
        self._burst(e.x, e.y, TEAMS[e.side][2], 4, 18.0, 0.25)

    def _on_flap_fizzle(self, e):
        self._burst(e.x, e.y + 3.0, DUST, 2, 8.0, 0.2, gravity=-40.0)

    def _on_blast_fizzle(self, e):
        self._burst(e.x, e.y, DUST, 3, 10.0, 0.2)

    def _on_blast(self, e):
        self.cast_time[e.side] = 0.0
        self.rings.append([e.x, e.y, 1.0, 16.0, TEAMS[e.side][2]])

    def _on_hurt(self, e):
        self._burst(e.x, e.y, HURT, 6, 30.0, 0.3)

    def _on_touch(self, e):
        self._burst(e.x, e.y, LINE, 2, 15.0, 0.15)

    def _on_bounce(self, e):
        self._burst(e.x, e.y, _scale(LINE, 0.6), 2, 10.0, 0.15)

    def _on_bump(self, e):
        self._burst(e.x, e.y, LINE, 3, 14.0, 0.2)

    def _on_bubble_hit(self, e):
        if e.hard:
            self._burst(e.x, e.y, TEAMS[e.side][2], 2, 12.0, 0.15)

    def _on_bubble_pop(self, e):
        self._burst(e.x, e.y, TEAMS[e.side][2], 6, 22.0, 0.3)

    def _on_wrap(self, e):
        for x in (0.5, WIDTH - 0.5):
            self._burst(x, e.y, LINE, 3, 10.0, 0.2)

    def _on_goal(self, e):
        color = TEAMS[e.side][2]
        self._burst(e.x, e.y + 2.0, color, 24, 60.0, 0.8, gravity=-80.0)
        self.banner = ("OWN GOAL" if e.own_goal else "GOAL", color, 1.6)

    def _on_sudden_death(self, e):
        self.banner = ("DEATH BALL", HURT, 1.4)

    # -- animation -------------------------------------------------------

    def update(self, world, dt):
        self.clock += dt
        for side in SIDES:
            self.flap_time[side] += dt
            self.cast_time[side] += dt
            self.land_time[side] += dt
            self.blink[side] -= dt
            if self.blink[side] < -2.5 and self.rng.random() < 0.02:
                self.blink[side] = 0.12
        for p in self.particles:
            p.life -= dt
            p.vy -= p.gravity * dt
            p.x += p.vx * dt
            p.y += p.vy * dt
        self.particles = [p for p in self.particles if p.life > 0.0]
        for r in self.rings:
            r[2] += 70.0 * dt
        self.rings = [r for r in self.rings if r[2] < r[3]]
        if self.banner:
            text, color, left = self.banner
            self.banner = (text, color, left - dt) if left > dt else None
        if world.phase in (SCORED, OVER) or world.phase == COUNTDOWN_PHASE:
            self.trail = []
        else:
            self.trail = (self.trail + [(world.ball.x, world.ball.y, world.ball.last_touch)])[-TRAIL:]

    def pose(self, world, side):
        w = world.wizards[side]
        if w.stun > 0.0:
            return "hurt"
        if w.sliding():
            return "slide"
        if self.cast_time[side] < CAST_POSE_TIME:
            return "cast"
        if not w.grounded:
            if self.flap_time[side] < FLAP_POSE_TIME:
                return "flap"
            return "rise" if w.vy > 0.0 else "fall"
        if abs(w.vx) > 4.0:
            return "run%d" % (int(self.clock * 10.0) % 2)
        return "idle"

    # -- drawing ---------------------------------------------------------

    def draw(self, world):
        img = self.background.copy()
        self._draw_bubbles(img, world)
        for side in SIDES:
            self._draw_wizard(img, world, side)
        self._draw_ball(img, world)
        self._draw_effects(img)
        self._draw_hud(img, world)
        return img

    def _backdrop(self, arena):
        img = Image.new("RGB", (SIZE, SIZE), SKY[0])
        for row in range(SIZE):
            img.paste(SKY[min(2, row * 3 // SIZE)], (0, row, SIZE, row + 1))
        rng = random.Random(7)
        for _ in range(int(SIZE * 0.6)):
            _put(img, rng.randrange(SIZE), rng.randrange(2, 34), _scale(LINE, rng.uniform(0.15, 0.5)))
        d = ImageDraw.Draw(img)
        d.ellipse((48, 3, 54, 9), outline=_scale(LINE, 0.8))
        # Far ridge, one line.
        for x in range(SIZE):
            h = 30.0 + 4.0 * math.sin(x * 0.19) + 2.0 * math.sin(x * 0.53 + 1.0)
            _put(img, x, screen_y(h), FAR)

        solid = [[any(contains(r, x + 0.5, FLOOR_ROW - y + 0.5) for r in arena.solids)
                  for x in range(SIZE)] for y in range(SIZE)]

        def open_at(x, y):
            return 0 <= x < SIZE and 0 <= y < SIZE and not solid[y][x]

        for y in range(SIZE):
            for x in range(SIZE):
                if solid[y][x]:
                    edge = any(open_at(x + dx, y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
                    img.putpixel((x, y), LINE if edge else FILL)
        for side, gx in zip(SIDES, GOAL_X):
            color = TEAMS[side][2]
            x0 = screen_x(gx)
            for y in range(screen_y(-1.0) + 1, screen_y(-6.0) + 1):
                for x in range(x0, x0 + int(GOAL_WIDTH)):
                    img.putpixel((x, y), PIT)
                img.putpixel((x0, y), color)
                img.putpixel((x0 + int(GOAL_WIDTH) - 1, y), color)
            for x in range(x0, x0 + int(GOAL_WIDTH)):
                img.putpixel((x, screen_y(-6.0)), _scale(color, 0.5))
                if x % 2 == 0:
                    img.putpixel((x, screen_y(-1.0)), LINE)
        # The walls sit just off-panel; mark them where they stop for the tunnel.
        for y in range(1, screen_y(TUNNEL)):
            img.putpixel((0, y), _scale(LINE, 0.7))
            img.putpixel((SIZE - 1, y), _scale(LINE, 0.7))
        return img

    def _draw_bubbles(self, img, world):
        d = ImageDraw.Draw(img)
        for b in world.bubbles:
            r = b.radius()
            cx, cy = b.x, screen_y(b.y) + 0.5
            light = TEAMS[b.owner][2]
            if b.hard:
                d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=light)
                d.ellipse((cx - r + 1, cy - r + 1, cx + r - 1, cy + r - 1), outline=TEAMS[b.owner][1])
            else:
                fade = 1.0 - 0.6 * max(0.0, b.age - 1.0)
                d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=_scale(TEAMS[b.owner][0], 1.4 * fade))
            if b.down:
                _put(img, screen_x(b.x), screen_y(b.y) + int(r) - 1, light)

    def _draw_wizard(self, img, world, side):
        w = world.wizards[side]
        main, dark, light = TEAMS[side]
        rows = POSES[self.pose(world, side)]
        if rows is POSES["idle"] and self.land_time[side] < SQUASH_TIME:
            rows = rows[1:]
        palette = {"H": light, "L": light, "R": main, "r": dark, "K": SKIN,
                   "E": SKIN if self.blink[side] > 0.0 else LINE, "X": HURT}
        if w.stun > 0.0 and int(self.clock * 20.0) % 2:
            palette["R"] = HURT
        left = int(round(w.x - 2.0))
        bottom = screen_y(w.y + 0.01)
        top = bottom - len(rows) + 1
        for ry, row in enumerate(rows):
            for rx, ch in enumerate(row if w.facing > 0 else row[::-1]):
                if ch != ".":
                    for x in {left + rx, (left + rx) % SIZE}:
                        _put(img, x, top + ry, palette[ch])
        self._draw_mana(img, w, light, left, top)

    def _draw_mana(self, img, w, color, left, top):
        """Pips over the head, only while some mana is spent."""
        if w.mana >= MAX_MANA - 0.01:
            return
        pips = int(MAX_MANA // FLAP_COST)
        full = w.mana / FLAP_COST
        for i in range(pips):
            k = 1.0 if i + 1 <= full else 0.25
            _put(img, left - 1 + i, top - 2, _scale(color, k))

    def _draw_ball(self, img, world):
        if world.phase in (SCORED, OVER):
            return
        for i, (x, y, touch) in enumerate(self.trail[:-1]):
            color = TEAMS[touch][2] if touch is not None else LINE
            _put(img, screen_x(x), screen_y(y), _scale(color, 0.15 + 0.5 * i / TRAIL))
        bx, by = screen_x(world.ball.x), screen_y(world.ball.y)
        for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
            _put(img, bx + dx, by + dy, LINE)
        tint = TEAMS[world.ball.last_touch][2] if world.ball.last_touch is not None else DUST
        for dx, dy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            _put(img, bx + dx, by + dy, _scale(tint, 0.45))

    def _draw_effects(self, img):
        d = ImageDraw.Draw(img)
        for x, y, r, max_r, color in self.rings:
            sy = screen_y(y)
            d.ellipse((x - r, sy - r, x + r, sy + r), outline=_scale(color, 1.0 - r / max_r * 0.7))
        for p in self.particles:
            _put(img, screen_x(p.x), screen_y(p.y), _scale(p.color, 0.3 + 0.7 * p.life / p.max_life))

    def _draw_hud(self, img, world):
        _draw_digit(img, str(world.score[LEFT]), 2, 2, TEAMS[0][2])
        _draw_digit(img, str(world.score[1 - LEFT]), SIZE - 5, 2, TEAMS[1][2])
        d = ImageDraw.Draw(img)
        if self.banner:
            text, color, _ = self.banner
            _boxed_text(d, text, color)
        elif world.phase == OVER:
            _boxed_text(d, "P1 WINS" if world.winner == LEFT else "P2 WINS", TEAMS[world.winner][2])
        elif world.phase == COUNTDOWN_PHASE:
            d.rectangle((28, BOX_TOP, 35, BOX_TOP + 10), fill=FILL, outline=LINE)
            _draw_digit(img, str(max(1, math.ceil(world.remaining))), 30, BOX_TOP + 3, LINE)


def _boxed_text(d, text, color):
    width = _text_width(text)
    x = (SIZE - width) // 2
    d.rectangle((x - 2, BOX_TOP, x + width + 1, BOX_TOP + 10), fill=FILL, outline=color)
    _draw_text(d, text, x, BOX_TOP + 2, color)

