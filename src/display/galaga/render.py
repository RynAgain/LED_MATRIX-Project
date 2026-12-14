"""Pixel art, effects and HUD for the shooter."""

import math
import random

from PIL import Image, ImageDraw

from src.display._fonts import _draw_text, _draw_tiny, _text_width, _tiny_width

from .game import BEAM_HALF_WIDTH, HEIGHT, WIDTH

BACKGROUND = (0, 0, 6)

# Original pixel art; 5x5 each, two wing frames. "." is transparent.
SPRITES = {
    "drone": (
        (".a.a.",
         "abbba",
         "bcbcb",
         ".bbb.",
         "a...a"),
        ("a...a",
         ".abb.",
         "bcbcb",
         ".bbb.",
         ".a.a."),
    ),
    "moth": (
        ("a.b.a",
         "aabaa",
         ".bcb.",
         "aabaa",
         "a...a"),
        ("..b..",
         "aabaa",
         "abcba",
         ".aba.",
         ".a.a."),
    ),
    "commander": (
        ("b.c.b",
         "bbbbb",
         "bcacb",
         "bbbbb",
         ".b.b."),
        (".bcb.",
         "bbbbb",
         "bcacb",
         "bbbbb",
         "b...b"),
    ),
}
SHIP = ("..a..",
        ".aba.",
        ".aca.",
        "aaaaa",
        "a.c.a")

PALETTES = {
    "drone": {"a": (90, 200, 255), "b": (40, 230, 170), "c": (255, 255, 255)},
    "moth": {"a": (255, 80, 200), "b": (255, 210, 90), "c": (120, 40, 255)},
    "commander": {"a": (255, 255, 255), "b": (255, 190, 40), "c": (255, 70, 40)},
    "commander_hurt": {"a": (255, 255, 255), "b": (200, 80, 255), "c": (255, 70, 40)},
    "ship": {"a": (235, 240, 255), "b": (90, 160, 255), "c": (255, 60, 60)},
    "captive": {"a": (255, 70, 70), "b": (140, 20, 20), "c": (255, 200, 200)},
}

SHOT_COLOR = (255, 255, 160)
BULLET_COLORS = ((255, 90, 60), (255, 220, 120))
BEAM_COLORS = ((60, 140, 255), (160, 230, 255))
HUD_COLOR = (200, 200, 220)
HUD_DIM = (110, 110, 140)
FLAG_COLORS = ((255, 60, 60), (255, 220, 60))
GOLD = (255, 210, 60)
OVER_FILL_FRAMES = 30
POPUP_TOP = 7
FLAP_TICKS = 16


def scaled(c, k):
    return (max(0, min(255, int(c[0] * k))), max(0, min(255, int(c[1] * k))),
            max(0, min(255, int(c[2] * k))))


def draw_sprite(draw, rows, palette, x, y, k=1.0):
    x0, y0 = int(round(x)) - 2, int(round(y)) - 2
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch != ".":
                draw.point((x0 + dx, y0 + dy), fill=scaled(palette[ch], k))


class Particle:
    __slots__ = ("x", "y", "vx", "vy", "life", "max_life", "color")

    def __init__(self, x, y, vx, vy, life, color):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.life = self.max_life = life
        self.color = color


class Renderer:
    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.stars = [[self.rng.uniform(0, WIDTH), self.rng.uniform(0, HEIGHT),
                       self.rng.choice((0.15, 0.3, 0.6)), self.rng.random() * 6.28]
                      for _ in range(40)]
        self.particles = []
        self.popups = []
        self.banner = None
        self.flash = 0
        self.shown_score = 0
        self.over_frames = 0
        self.frame = 0

    # --- events -> effects ---

    def burst(self, x, y, color, n=14, speed=0.9, life=16):
        for _ in range(n):
            a = self.rng.uniform(0, 2 * math.pi)
            v = self.rng.uniform(0.3, 1.0) * speed
            c = color if self.rng.random() < 0.7 else (255, 255, 255)
            self.particles.append(Particle(x, y, math.cos(a) * v, math.sin(a) * v,
                                           self.rng.randint(life // 2, life), c))

    def observe(self, game, events):
        for e in events:
            if e.kind == "kill":
                palette = PALETTES[e.detail]
                self.burst(e.x, e.y, palette["b"], 16 if e.detail == "commander" else 11)
                if e.value >= 400:
                    self.popups.append([e.x, e.y, str(e.value), 30])
            elif e.kind == "damaged":
                self.burst(e.x, e.y, (255, 255, 255), 5, 0.6, 8)
            elif e.kind in ("player_hit", "dual_lost"):
                self.burst(e.x, e.y, PALETTES["ship"]["b"], 26, 1.2, 28)
                self.burst(e.x, e.y, (255, 140, 40), 12, 0.6, 20)
                self.flash = 6
            elif e.kind == "captive_lost":
                self.burst(e.x, e.y, PALETTES["captive"]["a"], 14)
            elif e.kind == "stage":
                if e.detail == "challenge":
                    self._show_banner(["CHALLENGING"], "STAGE", 110)
                else:
                    self._show_banner([], f"STAGE {e.value}", 110)
            elif e.kind == "results":
                tiny = [f"HITS {e.value}", f"BONUS {e.value * 100 + (10000 if e.detail else 0)}"]
                self._show_banner(tiny, "PERFECT!" if e.detail else "", 170)
            elif e.kind == "captured":
                self._show_banner(["FIGHTER"], "CAPTURED", 90)
            elif e.kind == "rescued":
                self.popups.append([e.x, e.y, "RESCUE", 45])
            elif e.kind == "docked":
                self.flash = 3
            elif e.kind == "extra_life":
                self.popups.append([WIDTH / 2 - 8, 50, "1UP", 50])

    # --- drawing ---

    def draw(self, game):
        self.frame += 1
        image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
        self.image = image
        draw = ImageDraw.Draw(image)
        self._stars(draw, game)
        for e in game.enemies:
            if e.state == "beaming":
                self._beam(draw, e)
        self._enemies(draw, game)
        self._ship(draw, game)
        self._projectiles(draw, game)
        self._particles(draw)
        self._popups(draw)
        self._hud(draw, game)
        self._banner(draw)
        if self.flash > 0:
            self.flash -= 1
            image = Image.blend(image, Image.new("RGB", image.size, (80, 30, 30)), 0.25)
            draw = ImageDraw.Draw(image)
        if game.over:
            image = self._game_over(image, game)
        return image

    def _stars(self, draw, game):
        moving = 0.3 if game.ship.state == "tractored" else 1.0
        for s in self.stars:
            s[1] = (s[1] + s[2] * moving * 2) % HEIGHT
            s[3] += 0.15
            k = s[2] * (0.75 + 0.25 * math.sin(s[3]))
            base = (120, 140, 255) if s[2] < 0.3 else (255, 230, 200)
            draw.point((int(s[0]), int(s[1])), fill=scaled(base, k * 1.4))

    def _beam(self, draw, e):
        length = e.beam_extent()
        if length <= 0:
            return
        top = e.y + 3
        phase = self.frame // 2
        for i in range(int(length)):
            y = int(top + i)
            half = 1 + (BEAM_HALF_WIDTH + 1) * i / max(1.0, length)
            color = BEAM_COLORS[((i + phase) // 2) % 2]
            k = 0.5 + 0.5 * (1 - i / max(1.0, length))
            for x in (int(e.x - half), int(e.x + half)):
                draw.point((x, y), fill=scaled(color, k + 0.3))
            if (i + phase) % 4 == 0:
                draw.line([(int(e.x - half) + 1, y), (int(e.x + half) - 1, y)], fill=scaled(color, k * 0.6))

    def _enemies(self, draw, game):
        flap = (game.t // FLAP_TICKS) % 2
        for e in game.enemies:
            if not e.alive:
                continue
            frame = flap if e.state == "home" else (game.t // 6) % 2
            key = "commander_hurt" if e.kind == "commander" and e.hp == 1 else e.kind
            draw_sprite(draw, SPRITES[e.kind][frame], PALETTES[key], e.x, e.y)
            if e.captive:
                draw_sprite(draw, SHIP, PALETTES["captive"], e.x, e.y - 6)

    def _ship(self, draw, game):
        ship = game.ship
        if game.freed is not None:
            draw_sprite(draw, SHIP, PALETTES["ship"], game.freed.x, game.freed.y,
                        0.7 + 0.3 * math.sin(self.frame * 0.6))
        if ship.state == "tractored":
            palette = PALETTES["ship"] if (self.frame // 4) % 2 else PALETTES["captive"]
            draw_sprite(draw, SHIP, palette, ship.x, ship.y)
            return
        if ship.state != "alive" or game.over:
            return
        if ship.grace > 0 and (self.frame // 3) % 2:
            return
        for hx in ship.hulls():
            draw_sprite(draw, SHIP, PALETTES["ship"], hx, ship.y)
            if self.frame % 2:
                draw.point((int(round(hx)), int(round(ship.y)) + 3), fill=(255, 150, 40))

    def _projectiles(self, draw, game):
        for x, y, _v in game.shots:
            draw.line([(int(round(x)), int(round(y))), (int(round(x)), int(round(y)) + 2)], fill=SHOT_COLOR)
        for b in game.bullets:
            x, y = int(round(b[0])), int(round(b[1]))
            draw.point((x, y), fill=BULLET_COLORS[(self.frame // 2) % 2])
            draw.point((x, y - 1), fill=scaled(BULLET_COLORS[0], 0.5))

    def _particles(self, draw):
        alive = []
        for p in self.particles:
            p.x += p.vx
            p.y += p.vy
            p.vx *= 0.93
            p.vy *= 0.93
            p.life -= 1
            if p.life > 0:
                draw.point((int(p.x), int(p.y)), fill=scaled(p.color, p.life / p.max_life + 0.15))
                alive.append(p)
        self.particles = alive

    def _popups(self, draw):
        if not self.popups:
            return
        keep = []
        for p in self.popups:
            x, y, text, life = p
            w = _tiny_width(text)
            px = int(max(0, min(WIDTH - w, x - w / 2)))
            color = GOLD if (life // 3) % 2 else (255, 255, 255)
            py = int(max(POPUP_TOP, min(HEIGHT - 12, y - 8 + life / 10)))
            _draw_tiny(self.image, text, px, py, color)
            p[3] -= 1
            if p[3] > 0:
                keep.append(p)
        self.popups = keep

    def _hud(self, draw, game):
        diff = game.score - self.shown_score
        self.shown_score += max(1, diff // 6) if diff > 0 else diff
        _draw_tiny(self.image, str(self.shown_score), 1, 0, HUD_COLOR)
        lives = max(0, game.lives - (1 if game.ship.state in ("alive", "tractored") else 0))
        for i in range(min(lives, 6)):
            x = 1 + i * 4
            draw.point((x + 1, HEIGHT - 3), fill=PALETTES["ship"]["a"])
            draw.line([(x, HEIGHT - 2), (x + 2, HEIGHT - 2)], fill=PALETTES["ship"]["a"])
            draw.point((x + 1, HEIGHT - 2), fill=PALETTES["ship"]["c"])
        self._flags(draw, game.stage)

    def _flags(self, draw, stage):
        if stage > 8:
            text = f"S{stage}"
            _draw_tiny(self.image, text, WIDTH - _tiny_width(text) - 1, HEIGHT - 6, HUD_DIM)
            return
        for i in range(stage):
            x = WIDTH - 3 - i * 3
            color = FLAG_COLORS[i % 2]
            draw.line([(x, HEIGHT - 5), (x, HEIGHT - 1)], fill=HUD_DIM)
            draw.line([(x + 1, HEIGHT - 5), (x + 1, HEIGHT - 4)], fill=color)

    def _show_banner(self, tiny, big, frames):
        self.banner = [tiny, big, frames, frames]

    def _banner(self, draw):
        if not self.banner:
            return
        tiny, big, life, total = self.banner
        level = min(1.0, life / 15, (total - life + 1) / 10)
        y = 24
        for line in tiny:
            _draw_tiny(self.image, line, (WIDTH - _tiny_width(line)) // 2, y, scaled((150, 210, 255), level))
            y += 7
        if big:
            color = GOLD if big == "PERFECT!" and (life // 4) % 2 else (255, 240, 200)
            _draw_text(draw, big, max(0, (WIDTH - _text_width(big, scale=1, spacing=1)) // 2), y,
                       scaled(color, level), scale=1, spacing=1)
        self.banner[2] -= 1
        if self.banner[2] <= 0:
            self.banner = None

    def _game_over(self, image, game):
        self.over_frames += 1
        k = min(1.0, self.over_frames / OVER_FILL_FRAMES)
        image = Image.blend(image, Image.new("RGB", image.size, (0, 0, 0)), 0.6 * k)
        if k < 1:
            return image
        self.image = image
        draw = ImageDraw.Draw(image)
        draw.rectangle([4, 18, WIDTH - 5, 45], fill=(10, 10, 30), outline=(120, 120, 200))
        _draw_text(draw, "GAME OVER", (WIDTH - _text_width("GAME OVER", scale=1, spacing=1)) // 2, 21,
                   (255, 90, 90), scale=1, spacing=1)
        score = str(game.score)
        _draw_tiny(self.image, score, (WIDTH - _tiny_width(score)) // 2, 31, GOLD)
        info = f"STAGE {game.stage}"
        _draw_tiny(self.image, info, (WIDTH - _tiny_width(info)) // 2, 38, HUD_COLOR)
        return image
