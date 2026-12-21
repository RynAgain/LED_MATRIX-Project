"""Sky, destructible terrain, tank sprites, effects and HUD for the duel."""

import math
import random

from PIL import Image, ImageDraw

from src.display._fonts import _draw_tiny, _tiny_width

from .game import BARREL, HEIGHT, MAX_HP, TANK_HALF, TICK_RATE, TURRET_Y, WIDTH, WIND_MAX, launch

SKIES = {
    "day": {"top": (30, 80, 160), "horizon": (120, 170, 215), "cloud": (225, 232, 245)},
    "dusk": {"top": (25, 18, 60), "horizon": (210, 95, 55), "cloud": (190, 110, 120)},
    "night": {"top": (2, 3, 14), "horizon": (16, 22, 50), "cloud": (28, 30, 48)},
}
LANDS = {
    "grass": {"top": (90, 190, 60), "under": (50, 130, 40),
              "layers": ((125, 85, 45), (105, 70, 36), (88, 58, 30), (72, 62, 56))},
    "desert": {"top": (240, 210, 130), "under": (215, 175, 95),
               "layers": ((205, 160, 85), (185, 135, 70), (160, 110, 58), (135, 92, 50))},
    "snow": {"top": (240, 245, 255), "under": (195, 205, 225),
             "layers": ((120, 120, 132), (100, 100, 112), (84, 84, 96), (66, 66, 78))},
}
NIGHT_DIM = 0.55
TRACK = (40, 40, 46)
WHEEL = (105, 105, 112)
WRECK = (45, 38, 34)
SHELL_HEAD = (255, 240, 200)
HUD_TEXT = (200, 205, 220)
WIND_COLOR = (170, 220, 255)
BAR_BACK = (30, 30, 40)
FIRE = ((255, 255, 230), (255, 230, 110), (255, 160, 50), (230, 80, 30), (150, 40, 20))
SMOKE = (95, 95, 100)
BAR_X = (5, 43)
BAR_W = 16
TRAIL = 6
SHAKE_FRAMES = 8
POPUP_FRAMES = 24
BANNER_Y = 14
SHADOW = (10, 10, 16)


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def scale(c, k):
    return tuple(max(0, min(255, int(v * k))) for v in c)


def _shadowed(img, text, x, y, color):
    _draw_tiny(img, text, x + 1, y + 1, SHADOW)
    _draw_tiny(img, text, x, y, color)


class Particle:
    __slots__ = ("x", "y", "vx", "vy", "life", "age", "color", "kind")

    def __init__(self, x, y, vx, vy, life, color, kind):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.life, self.age, self.color, self.kind = life, 0, color, kind


class Renderer:
    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.round_no = None
        self.frame = 0
        self.particles = []
        self.blasts = []
        self.popups = []
        self.trails = {}
        self.flash = {}
        self.muzzle = {}
        self.shake = 0
        self.banner = None

    def _new_round(self, game):
        r = random.Random(game.theme)
        self.round_no = game.round_no
        self.sky_name = r.choice(tuple(SKIES))
        self.land_name = r.choice(tuple(LANDS))
        self.sky_pal = SKIES[self.sky_name]
        land = LANDS[self.land_name]
        dim = NIGHT_DIM if self.sky_name == "night" else 1.0
        self.land = {k: (scale(v, dim) if k != "layers" else tuple(scale(c, dim) for c in v))
                     for k, v in land.items()}
        self.original = list(game.ground)
        self.sky = self._paint_sky(r)
        self.texture = self._paint_texture(r)
        self.clouds = [[r.uniform(0, WIDTH), r.uniform(8, 20), r.uniform(3, 6)]
                       for _ in range(3 if self.sky_name != "night" else 2)]
        self.particles, self.blasts, self.popups = [], [], []
        self.trails, self.flash, self.muzzle = {}, {}, {}
        self.banner = (f"ROUND {game.round_no}", HUD_TEXT, TICK_RATE // 2 * 3)

    def _paint_sky(self, r):
        pal = self.sky_pal
        img = Image.new("RGB", (WIDTH, HEIGHT))
        d = ImageDraw.Draw(img)
        for y in range(HEIGHT):
            d.line([(0, y), (WIDTH - 1, y)], fill=mix(pal["top"], pal["horizon"], min(1.0, y / 44)))
        if self.sky_name == "night":
            for _ in range(28):
                x, y = r.randrange(WIDTH), r.randrange(8, 34)
                img.putpixel((x, y), scale((200, 205, 230), r.uniform(0.25, 0.8)))
            mx, my = r.uniform(10, 54), r.uniform(10, 14)
            d.ellipse([mx - 2, my - 2, mx + 2, my + 2], fill=(215, 215, 195))
            img.putpixel((int(mx) + 1, int(my)), (180, 180, 160))
        elif self.sky_name == "day":
            sx, sy = r.uniform(8, 56), r.uniform(10, 13)
            d.ellipse([sx - 4, sy - 4, sx + 4, sy + 4], fill=mix(pal["horizon"], (255, 240, 170), 0.4))
            d.ellipse([sx - 2.5, sy - 2.5, sx + 2.5, sy + 2.5], fill=(255, 240, 170))
        else:
            sx = r.uniform(12, 52)
            d.ellipse([sx - 5, 25, sx + 5, 35], fill=(255, 140, 70))
        dark = self.land["layers"][3]
        for depth, k in ((0.25, 0.35), (0.5, 0.6)):
            phase, base = r.uniform(0, math.tau), 30 + depth * 12
            for x in range(WIDTH):
                y = base + 4 * math.sin(x / 9 + phase) + 2 * math.sin(x / 4 + phase * 2)
                d.line([(x, int(y)), (x, HEIGHT - 1)], fill=mix(pal["horizon"], dark, k))
        return img

    def _paint_texture(self, r):
        layers = self.land["layers"]
        img = Image.new("RGB", (WIDTH, HEIGHT))
        px = img.load()
        phase = r.uniform(0, math.tau)
        for y in range(HEIGHT):
            for x in range(WIDTH):
                wave = 2.5 * math.sin(x / 7 + phase)
                c = layers[min(len(layers) - 1, max(0, int((y - 26 + wave) / 9)))]
                if int(y + wave) % 6 == 0:
                    c = scale(c, 0.85)
                if r.random() < 0.03:
                    c = scale(layers[-1], 1.2)
                px[x, y] = scale(c, r.uniform(0.9, 1.08))
        for x in range(WIDTH):
            px[x, HEIGHT - 1] = scale(layers[-1], 0.6)
        return img

    def _scorch(self, x, y, radius):
        px = self.texture.load()
        for yy in range(int(y - radius - 1), int(y + radius + 2)):
            for xx in range(int(x - radius - 1), int(x + radius + 2)):
                if 0 <= xx < WIDTH and 0 <= yy < HEIGHT:
                    d = math.hypot(xx - x, yy - y)
                    if d <= radius + 1.5:
                        px[xx, yy] = scale(px[xx, yy], 0.55 + 0.3 * min(1.0, d / (radius + 1.5)))

    def _texture_at(self, x, y):
        return self.texture.getpixel((min(WIDTH - 1, max(0, int(x))), min(HEIGHT - 1, max(0, int(y)))))

    def observe(self, game, events):
        if game.round_no != self.round_no:
            self._new_round(game)
        for e in events:
            if e.kind == "fire":
                self.muzzle[e.tank] = 3
                for _ in range(2):
                    self._smoke(e.x, e.y, game.wind, life=20)
            elif e.kind == "explode":
                self._explode(e.x, e.y, e.value, game, debris=10)
                self._scorch(e.x, e.y, e.value)
            elif e.kind == "hit":
                self.flash[e.tank] = 4
                self.popups.append([e.x, e.y - 11, f"-{int(round(e.value))}", 0])
            elif e.kind == "kill":
                self._explode(e.x, e.y - 2, 8, game, debris=22)
                self.shake = SHAKE_FRAMES
                self.particles.append(Particle(e.x, e.y - 4, self.rng.uniform(-14, 14), -45,
                                               90, (60, 60, 60), "turret"))
                winner = game.tanks[1 - e.tank]
                name = "BLUE" if e.tank == 1 else "RED"
                self.banner = (f"{name} +1", winner.turret_color, -1)
        alive = {id(s) for s in game.shells}
        for s in game.shells:
            self.trails.setdefault(id(s), []).append((s.x, s.y))
            del self.trails[id(s)][:-TRAIL]
        for k in [k for k in self.trails if k not in alive]:
            del self.trails[k]
        self._step_particles(game)

    def _explode(self, x, y, radius, game, debris):
        self.blasts.append([x, y, radius, 0])
        dirt = self._texture_at(x, y + 1)
        for _ in range(debris):
            a = self.rng.uniform(math.pi * 0.1, math.pi * 0.9)
            v = self.rng.uniform(15, 40)
            spark = self.rng.random() < 0.3
            self.particles.append(Particle(x, y - 1, v * math.cos(a), -v * math.sin(a),
                                           self.rng.randint(20, 45),
                                           (255, 200, 90) if spark else dirt,
                                           "spark" if spark else "debris"))
        for _ in range(radius):
            self._smoke(x + self.rng.uniform(-2, 2), y - 1, game.wind, life=self.rng.randint(40, 80))

    def _smoke(self, x, y, wind, life):
        self.particles.append(Particle(x, y, wind * 0.4 + self.rng.uniform(-2, 2),
                                       self.rng.uniform(-9, -4), life, SMOKE, "smoke"))

    def _step_particles(self, game):
        dt = 1.0 / 30
        ground = game.ground
        keep = []
        for p in self.particles:
            p.age += 1
            if p.kind == "smoke":
                p.vx += (game.wind * 0.4 - p.vx) * 0.05
            else:
                p.vy += 60 * dt
            p.x += p.vx * dt
            p.y += p.vy * dt
            if p.kind != "smoke" and 0 <= p.x < WIDTH and p.y >= ground[int(p.x)]:
                continue
            if p.age < p.life and -4 <= p.x < WIDTH + 4 and p.y < HEIGHT:
                keep.append(p)
        self.particles = keep
        for t in game.tanks:
            if (not t.alive or t.hp < MAX_HP // 2) and self.frame % (6 if not t.alive else 12) == 0:
                self._smoke(t.x, t.y - 4, game.wind, life=50)

    def draw(self, game):
        if game.round_no != self.round_no:
            self._new_round(game)
        self.frame += 1
        img = self.sky.copy()
        d = ImageDraw.Draw(img)
        self._draw_clouds(d, game)
        self._draw_terrain(img, game)
        for p in self.particles:
            if p.kind == "smoke":
                fade = 1 - p.age / p.life
                img_px = (int(p.x), int(p.y))
                if 0 <= img_px[0] < WIDTH and 0 <= img_px[1] < HEIGHT:
                    under = img.getpixel(img_px)
                    img.putpixel(img_px, mix(under, p.color, 0.6 * fade))
        for t in game.tanks:
            self._draw_tank(img, d, game, t)
        self._draw_shells(img, game)
        self._draw_blasts(d)
        for p in self.particles:
            if p.kind != "smoke" and 0 <= p.x < WIDTH and 0 <= p.y < HEIGHT:
                c = p.color if p.kind != "spark" else scale(p.color, 1 - p.age / p.life * 0.6)
                img.putpixel((int(p.x), int(p.y)), c)
                if p.kind == "turret" and 0 <= int(p.x) + 1 < WIDTH:
                    img.putpixel((int(p.x) + 1, int(p.y)), c)
        self._draw_popups(img)
        self._draw_hud(img, d, game)
        self._draw_banner(img, game)
        if self.shake > 0:
            self.shake -= 1
            dx, dy = self.rng.choice((-1, 1)), self.rng.choice((-1, 0, 1))
            shaken = Image.new("RGB", img.size)
            shaken.paste(img, (dx, dy))
            img = shaken
        return img

    def _draw_clouds(self, d, game):
        col = self.sky_pal["cloud"]
        for c in self.clouds:
            c[0] += game.wind * 0.4 / 30
            if c[0] > WIDTH + 8:
                c[0] -= WIDTH + 16
            elif c[0] < -8:
                c[0] += WIDTH + 16
            x, y, w = c
            d.ellipse([x - w, y - 1, x + w, y + 1], fill=col)
            d.ellipse([x - w / 2, y - 2, x + w / 3, y + 1], fill=col)

    def _draw_terrain(self, img, game):
        mask = Image.new("L", (WIDTH, HEIGHT), 0)
        md = ImageDraw.Draw(mask)
        tops = []
        for x in range(WIDTH):
            top = int(game.ground[x] + 0.5)
            tops.append(top)
            if top < HEIGHT:
                md.line([(x, top), (x, HEIGHT - 1)], fill=255)
        img.paste(self.texture, (0, 0), mask)
        land = self.land
        for x, top in enumerate(tops):
            if top >= HEIGHT:
                continue
            if top - self.original[x] < 1.5:
                img.putpixel((x, top), land["top"])
                if top + 1 < HEIGHT:
                    img.putpixel((x, top + 1), land["under"])
            else:
                img.putpixel((x, top), scale(self._texture_at(x, top), 1.25))

    def _draw_tank(self, img, d, game, t):
        i = game.index(t)
        cx, gy = int(round(t.x)), int(round(t.y))
        if not t.alive:
            d.line([(cx - TANK_HALF, gy - 1), (cx + TANK_HALF, gy - 1)], fill=TRACK)
            d.line([(cx - TANK_HALF + 1, gy - 2), (cx + TANK_HALF - 1, gy - 2)], fill=WRECK)
            if self.frame % 8 < 4:
                self._put(img, cx + (self.frame // 8) % 3 - 1, gy - 3, (255, 120, 40))
            return
        flash = self.flash.get(i, 0) > 0
        if flash:
            self.flash[i] -= 1
        body = (255, 255, 255) if flash else t.color
        light = (255, 255, 255) if flash else t.turret_color
        dark = scale(body, 0.65)
        phase = (int(t.x * 2) if t.moving else 0) % 2
        for k in range(-TANK_HALF, TANK_HALF + 1):
            wheel = (k + phase) % 2 == 0 and abs(k) < TANK_HALF
            self._put(img, cx + k, gy - 1, WHEEL if wheel else TRACK)
            self._put(img, cx + k, gy - 2, dark if abs(k) == TANK_HALF else body)
        for k in range(-TANK_HALF + 1, TANK_HALF):
            self._put(img, cx + k, gy - 3, light if k < 0 else body)
        for k in (-1, 0, 1):
            self._put(img, cx + k, gy - TURRET_Y, light)
        ux, uy = launch(t.angle, 1.0)
        for n in range(1, BARREL + 1):
            c = (215, 215, 220) if n == BARREL else scale(light, 0.85)
            self._put(img, int(round(cx + ux * n)), int(round(gy - TURRET_Y + uy * n)), c)
        if self.muzzle.get(i, 0) > 0:
            self.muzzle[i] -= 1
            for n in (BARREL + 1, BARREL + 2):
                self._put(img, int(round(cx + ux * n)), int(round(gy - TURRET_Y + uy * n)), FIRE[1])
        if t.charge is not None:
            y = gy - TURRET_Y - BARREL - 3
            for k in range(-TANK_HALF, TANK_HALF + 1):
                self._put(img, cx + k, y, BAR_BACK)
            filled = int(round(min(1.0, t.charge) * (2 * TANK_HALF + 1)))
            for k in range(filled):
                f = k / (2 * TANK_HALF)
                self._put(img, cx - TANK_HALF + k, y, mix((60, 220, 60), (255, 60, 40), f))

    def _draw_shells(self, img, game):
        for s in game.shells:
            trail = self.trails.get(id(s), [])
            for n, (x, y) in enumerate(trail[:-1]):
                self._put(img, int(x), int(y), mix(self.sky_pal["horizon"], s.color, (n + 1) / len(trail) * 0.7))
            if s.y < 7 and 0 <= s.x < WIDTH:
                self._put(img, int(s.x), 7, scale(SHELL_HEAD, 0.6))
            self._put(img, int(s.x), int(s.y), SHELL_HEAD)

    def _draw_blasts(self, d):
        keep = []
        for b in self.blasts:
            x, y, r, age = b
            grow = min(1.0, (age + 1) / 3)
            for layer in range(3):
                idx = min(len(FIRE) - 1, age // 3 + layer)
                rr = r * grow * (1 - layer * 0.35) * (1 - max(0, age - 6) / 12)
                if rr >= 0.5:
                    d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=FIRE[idx])
            b[3] += 1
            if b[3] < 15:
                keep.append(b)
        self.blasts = keep

    def _draw_popups(self, img):
        keep = []
        for p in self.popups:
            x, y, text, age = p
            w = _tiny_width(text)
            k = 1 - age / POPUP_FRAMES
            _shadowed(img, text, int(min(WIDTH - w, max(0, x - w / 2))), int(y - age / 4),
                      scale((255, 120, 100), 0.4 + 0.6 * k))
            p[3] += 1
            if p[3] < POPUP_FRAMES:
                keep.append(p)
        self.popups = keep

    def _draw_hud(self, img, d, game):
        for i, t in enumerate(game.tanks):
            x0 = BAR_X[i]
            d.rectangle([x0, 2, x0 + BAR_W - 1, 3], fill=BAR_BACK)
            fill = int(round(BAR_W * t.hp / MAX_HP))
            col = (60, 210, 70) if t.hp > 50 else (235, 200, 50) if t.hp > 25 else (235, 60, 45)
            if fill:
                if i == 0:
                    d.rectangle([x0, 2, x0 + fill - 1, 3], fill=col)
                else:
                    d.rectangle([x0 + BAR_W - fill, 2, x0 + BAR_W - 1, 3], fill=col)
            _draw_tiny(img, str(game.scores[i] % 10), 1 if i == 0 else WIDTH - 4, 1, t.turret_color)
        speed = int(round(abs(game.wind)))
        text = str(speed)
        tw = _tiny_width(text)
        tx = WIDTH // 2 - tw // 2
        _draw_tiny(img, text, tx, 1, WIND_COLOR)
        if speed:
            n = 3 + int(round(abs(game.wind) / WIND_MAX))
            if game.wind > 0:
                x0, sign = tx + tw + 1, 1
            else:
                x0, sign = tx - 2, -1
            tip = x0 + sign * n
            d.line([(x0, 3), (tip, 3)], fill=WIND_COLOR)
            for back, rows in ((1, (2, 4)), (2, (1, 5))):
                for row in rows:
                    self._put(img, tip - sign * back, row, WIND_COLOR)

    def _draw_banner(self, img, game):
        if not self.banner:
            return
        text, color, frames = self.banner
        _shadowed(img, text, (WIDTH - _tiny_width(text)) // 2, BANNER_Y, color)
        if frames < 0:
            score = f"{game.scores[0]}-{game.scores[1]}"
            _shadowed(img, score, (WIDTH - _tiny_width(score)) // 2, BANNER_Y + 7, HUD_TEXT)
        else:
            frames -= 1
            self.banner = (text, color, frames) if frames > 0 else None

    @staticmethod
    def _put(img, x, y, color):
        if 0 <= x < WIDTH and 0 <= y < HEIGHT:
            img.putpixel((x, y), color)
