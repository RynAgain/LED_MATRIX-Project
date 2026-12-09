"""Pixels for the dungeon: an isometric view with lit floors, tall walls and sprites.

The floor, its glow and the light layer live in grid space, so each frame
projects them to the screen with one affine transform apiece -- PIL does
that in C. Walls and sprites are then painted back to front (by x + y) on
top, each tinted by the light at its cell. Cells the hero has seen but
cannot currently see are dimmed; cells never seen stay black.
"""

import math

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from src.display._fonts import _draw_text, _text_width
from src.display._utils import DIGITS
from .art import (
    BANNER, CRACK, FLAMES, HERO, LIGHT_RES, MOSS, PLAIN, SCONCE, SPRITES,
    THEMES, build_block, floor_texture, light_map, shadow, theme_for, _h, _pool,
)
from .constants import (
    WIDTH, HEIGHT, TILE_W, TILE_H, WALL_H, STUB_H, CAM_X, CAM_Y, FLOOR_TEX,
    TORCH_RADIUS, TORCH_POWER, AMBIENT, FLICKER, LIGHT_LEVELS, SEEN_DIM, VIEW_RADIUS,
    MAP_W, MAP_H, DIRS, T_WALL, T_DOOR, T_LOCKED, HERO_MAX_HP, MAX_POTIONS,
    PHASE_DESCEND, PHASE_DEATH, DESCEND_TIME, DEATH_TIME,
)
from .entities import DYING_TIME

HW, HH = TILE_W // 2, TILE_H // 2
TINT = (1.0, 0.86, 0.66)          # torchlight is warm
MAX_LIGHT = 1.35
DOOR_STEPS = 6
SEED_BUCKETS = 4

SPRITE_LIFT = {"bat": 7, "ghost": 3}
HERO_SHADOW = 9

HEART = ["01010", "11111", "11111", "01110", "00100"]
VIAL = ["010", "010", "111", "111", "111"]
KEY_ICON = ["0110", "1001", "0110", "0010", "0011", "0010"]
STAIR_ICON = ["001", "011", "111"]


def flicker_at(t):
    return 1.0 + FLICKER * (math.sin(t * 13.0) + 0.6 * math.sin(t * 7.3 + 1.0) + 0.4 * math.sin(t * 23.1))


def project(gx, gy, ox, oy):
    return (gx - gy) * HW + ox, (gx + gy) * HH + oy


def _affine(ox, oy, res):
    """Screen -> grid-space texture coefficients for Image.AFFINE."""
    a, b = 0.5 * res / HW, 0.5 * res / HH
    c = -0.5 * res * (ox / HW + oy / HH)
    d, e = -a, b
    f = 0.5 * res * (ox / HW - oy / HH)
    return (a, b, c + (a + b) * 0.5, d, e, f + (d + e) * 0.5)


def _level(light):
    return max(0, min(LIGHT_LEVELS - 1, int(light / MAX_LIGHT * (LIGHT_LEVELS - 1) + 0.5)))


def _lut(level):
    gain = MAX_LIGHT * level / (LIGHT_LEVELS - 1)
    lut = []
    for c in TINT:
        k = gain * c
        lut.extend(min(255, int(v * k)) for v in range(256))
    return lut


LUTS = [_lut(i) for i in range(LIGHT_LEVELS)]


def _icon(draw, rows, x, y, colour):
    for j, row in enumerate(rows):
        for i, ch in enumerate(row):
            if ch == "1":
                draw.point((x + i, y + j), fill=colour)


def _digits(draw, text, x, y, colour):
    for ch in text:
        for j, bits in enumerate(DIGITS[ch]):
            for i in range(3):
                if bits >> (2 - i) & 1:
                    draw.point((x + i, y + j), fill=colour)
        x += 4


def _text(draw, text, y, colour, shadow_colour=(0, 0, 0)):
    x = (WIDTH - _text_width(text)) // 2
    _draw_text(draw, text, x + 1, y + 1, shadow_colour)
    _draw_text(draw, text, x, y, colour)


class _Blocks:
    """Wall and door slabs for one theme, built on demand and shaded on demand."""

    def __init__(self, depth):
        self.theme = theme_for(depth)
        self.name = self.theme["name"]
        self._art = {}
        self._shaded = {}

    def art(self, key):
        if key not in self._art:
            height, left, right, bucket, door = key
            self._art[key] = build_block(self.theme, height, left, right,
                                         seed=bucket * 977 + 13, door=door)
        return self._art[key]

    def shaded(self, key, level):
        hit = self._shaded.get((key, level))
        if hit is None:
            albedo, glow = self.art(key)
            img = albedo.convert("RGB").point(LUTS[level])
            img = ImageChops.add(img, glow)
            hit = (img, albedo.getchannel("A"))
            self._shaded[(key, level)] = hit
        return hit


class _Floor:
    """Static, per generated floor: floor art, sconce light and wall choices."""

    def __init__(self, fm, depth):
        self.albedo, self.glow = floor_texture(fm, depth)
        self.sconce = light_map(fm)
        self.height = {}
        self.faces = {}
        for y in range(MAP_H):
            for x in range(MAP_W):
                if fm.tile(x, y) != T_WALL:
                    continue
                near = fm.tile(x - 1, y) != T_WALL or fm.tile(x, y - 1) != T_WALL
                self.height[(x, y)] = STUB_H if near else WALL_H
                self.faces[(x, y)] = (self._variant(fm, x, y, 0, 1, depth),
                                      self._variant(fm, x, y, 1, 0, depth))

    @staticmethod
    def _variant(fm, x, y, dx, dy, depth):
        if fm.tile(x + dx, y + dy) == T_WALL:
            return PLAIN
        if (x, y) in fm.torches:
            return SCONCE
        roll = _h(x, y, dx, depth)
        if roll < 0.14:
            return MOSS
        if roll < 0.22:
            return CRACK
        if roll < 0.30:
            return BANNER
        return PLAIN


class Renderer:
    def __init__(self):
        self._blocks = {}
        self._floor = None
        self._floor_key = None
        self._fog = None
        self._fog_key = None
        self._tints = {}
        self._shadows = {}

    # -- per-floor and per-frame setup -----------------------------------------
    def _prepare(self, game):
        key = (id(game.fm), game.runs)
        if key != self._floor_key:
            self._floor_key = key
            self._floor = _Floor(game.fm, game.depth)
            self._fog_key = None
        idx = THEMES.index(theme_for(game.depth))
        if idx not in self._blocks:
            self._blocks[idx] = _Blocks(game.depth)
        self.blocks = self._blocks[idx]

    def _fog_mask(self, game):
        """Visibility at LIGHT_RES: full where seen now, dim where remembered."""
        key = (self._floor_key, len(game.seen), game._sight_key)
        if key == self._fog_key:
            return self._fog
        mask = Image.new("L", (MAP_W * LIGHT_RES, MAP_H * LIGHT_RES))
        d = ImageDraw.Draw(mask)
        for cells, value in ((game.seen, int(255 * SEEN_DIM)), (game.visible, 255)):
            for x, y in cells:
                d.rectangle([x * LIGHT_RES, y * LIGHT_RES,
                             (x + 1) * LIGHT_RES - 1, (y + 1) * LIGHT_RES - 1], fill=value)
        self._fog = mask.filter(ImageFilter.BoxBlur(1))
        self._fog_key = key
        return self._fog

    def _light(self, game, hx, hy, flicker):
        """Grid-space light: sconces + the hero's torch + ambient, behind the fog."""
        r = int(TORCH_RADIUS * LIGHT_RES)
        level = round(flicker * 16) / 16
        pool = _pool(r, r, tuple(min(255, int(255 * TORCH_POWER * level * c)) for c in (1.0, 0.8, 0.52)))
        img = self._floor.sconce.copy()
        x0, y0 = int(hx * LIGHT_RES) - r, int(hy * LIGHT_RES) - r
        box = (x0, y0, x0 + pool.width, y0 + pool.height)
        img.paste(ImageChops.add(img.crop(box), pool), box[:2])
        img = ImageChops.add(img, Image.new("RGB", img.size, tuple(int(255 * AMBIENT * c) for c in TINT)))
        img.putalpha(self._fog_mask(game))
        lit = Image.new("RGB", img.size)
        lit.paste(img, (0, 0), img)
        return lit

    # -- frame -----------------------------------------------------------------
    def render(self, game):
        self._prepare(game)
        hx, hy = game.hero.pos()
        ox = CAM_X - (hx - hy) * HW
        oy = CAM_Y - (hx + hy) * HH
        flicker = flicker_at(game.time)
        light = self._light(game, hx, hy, flicker)
        self.light_px = light.load()
        screen = self._ground(light, ox, oy)
        self._paint(screen, game, ox, oy, flicker)
        if game.hero.hurt > 0:
            screen = Image.blend(screen, Image.new("RGB", screen.size, (160, 10, 10)),
                                 min(0.5, game.hero.hurt * 1.5))
        self._hud(screen, game)
        return self._overlay(screen, game)

    def _ground(self, light, ox, oy):
        size = (WIDTH, HEIGHT)
        albedo = self._floor.albedo.transform(size, Image.AFFINE, _affine(ox, oy, FLOOR_TEX), Image.NEAREST)
        glow = self._floor.glow.transform(size, Image.AFFINE, _affine(ox, oy, FLOOR_TEX), Image.NEAREST)
        lit = light.transform(size, Image.AFFINE, _affine(ox, oy, LIGHT_RES), Image.BILINEAR)
        return ImageChops.add(ImageChops.multiply(albedo, lit), glow)

    def light_at(self, gx, gy):
        px = int(gx * LIGHT_RES)
        py = int(gy * LIGHT_RES)
        if 0 <= px < MAP_W * LIGHT_RES and 0 <= py < MAP_H * LIGHT_RES:
            r, g, b = self.light_px[px, py]
            return (r + g + b) / 3 / 255.0
        return 0.0

    def _wall_light(self, fm, x, y):
        best = self.light_at(x + 0.5, y + 0.5)
        for dx, dy in DIRS:
            if fm.tile(x + dx, y + dy) != T_WALL:
                best = max(best, self.light_at(x + 0.5 + dx * 0.7, y + 0.5 + dy * 0.7))
        return best

    def _paint(self, screen, game, ox, oy, flicker):
        """Walls and sprites, back to front."""
        fm = game.fm
        hero = game.hero
        hx, hy = hero.pos()
        items = []
        r = int(VIEW_RADIUS) + 1
        for y in range(max(0, int(hy) - r), min(MAP_H, int(hy) + r + 1)):
            for x in range(max(0, int(hx) - r), min(MAP_W, int(hx) + r + 1)):
                if (x, y) not in game.seen:
                    continue
                tile = fm.tile(x, y)
                if tile == T_WALL:
                    items.append((x + y + 1, 0, self._wall, (x, y)))
                elif tile in (T_DOOR, T_LOCKED):
                    door = fm.doors.get((x, y))
                    if door is None or door.open_t < 1.0:
                        items.append((x + y + 1, 0, self._door, (x, y, tile, door)))
        for p in game.pickups:
            if (p.x, p.y) in game.visible:
                items.append((p.x + p.y + 1, 1, self._pickup, p))
        for m in game.monsters:
            gx, gy = m.pos()
            if (m.x, m.y) in game.visible:
                items.append((gx + gy, 1, self._monster, m))
        items.append((hx + hy, 2, self._hero, hero))
        items.sort(key=lambda it: (it[0], it[1]))
        self.flame = FLAMES[int(game.time * 9) % len(FLAMES)]
        for _, _, fn, data in items:
            fn(screen, game, data, ox, oy, flicker)

    # -- walls -------------------------------------------------------------------
    def _blit(self, screen, img, alpha, px, py, height):
        screen.paste(img, (int(round(px)) - HW, int(round(py)) - height), alpha)

    def _wall(self, screen, game, cell, ox, oy, flicker):
        x, y = cell
        height = self._floor.height[cell]
        left, right = self._floor.faces[cell]
        key = (height, left, right, (x * 7 + y * 13) % SEED_BUCKETS, None)
        level = _level(self._wall_light(game.fm, x, y))
        img, alpha = self.blocks.shaded(key, level)
        px, py = project(x, y, ox, oy)
        self._blit(screen, img, alpha, px, py, height)
        if SCONCE in (left, right) and height > 8:
            self._torch_flame(screen, x, y, left, right, px, py, height)

    def _torch_flame(self, screen, x, y, left, right, px, py, height):
        for face, variant in (("left", left), ("right", right)):
            if variant != SCONCE:
                continue
            fx = 2 if face == "left" else HW + 2
            fy = TILE_H + 1 if face == "left" else TILE_H + 1 + 2
            img = self.flame.img
            screen.paste(img, (int(round(px)) - HW + fx, int(round(py)) - height + fy), self.flame.alpha)

    def _door(self, screen, game, data, ox, oy, flicker):
        x, y, tile, door = data
        open_t = 0.0 if door is None else door.open_t
        step = min(DOOR_STEPS - 1, int(open_t * DOOR_STEPS))
        height = max(2, int((WALL_H - 2) * (1 - step / DOOR_STEPS)))
        key = (height, PLAIN, PLAIN, 0, tile)
        level = _level(self._wall_light(game.fm, x, y))
        img, alpha = self.blocks.shaded(key, level)
        px, py = project(x, y, ox, oy)
        self._blit(screen, img, alpha, px, py, height)

    # -- sprites -----------------------------------------------------------------
    def _tint(self, sprite, level):
        key = (id(sprite), level)
        hit = self._tints.get(key)
        if hit is None:
            img = sprite.img.convert("RGB").point(LUTS[level])
            hit = ImageChops.add(img, sprite.glow)
            self._tints[key] = hit
        return hit

    def _shadow(self, screen, px, py, width):
        if width not in self._shadows:
            self._shadows[width] = shadow(width)
        mask = self._shadows[width]
        dark = Image.new("RGB", mask.size)
        screen.paste(Image.blend(screen.crop((int(px) - mask.width // 2, int(py) - 2,
                                              int(px) - mask.width // 2 + mask.width, int(py) + 1)),
                                 dark, 0.55),
                     (int(px) - mask.width // 2, int(py) - 2), mask)

    def _draw_sprite(self, screen, sprite, px, py, lift, level, alpha_scale=1.0, scale=1.0):
        img = self._tint(sprite, level)
        alpha = sprite.alpha
        w, h = sprite.w, sprite.h
        if scale != 1.0:
            w, h = max(1, int(w * scale)), max(1, int(h * scale))
            img = img.resize((w, h), Image.NEAREST)
            alpha = alpha.resize((w, h), Image.NEAREST)
        if alpha_scale < 1.0:
            alpha = alpha.point(lambda a: int(a * alpha_scale))
        screen.paste(img, (int(round(px)) - w // 2, int(round(py)) - h - lift), alpha)
        return w, h

    def _pickup(self, screen, game, p, ox, oy, flicker):
        sprite = SPRITES[p.kind][0]
        px, py = project(p.x + 0.5, p.y + 0.5, ox, oy)
        bob = int(1.5 + 1.5 * math.sin(game.time * 3 + p.x * 2 + p.y))
        level = _level(self.light_at(p.x + 0.5, p.y + 0.5) + 0.12)
        self._shadow(screen, px, py + HH - 1, sprite.w)
        self._draw_sprite(screen, sprite, px, py + HH - 1, bob if p.kind == "key" else 0, level)

    def _monster(self, screen, game, m, ox, oy, flicker):
        gx, gy = m.pos()
        if m.lunge:
            hx, hy = game.hero.pos()
            gx += (hx - gx) * 0.3 * m.lunge
            gy += (hy - gy) * 0.3 * m.lunge
        frames = SPRITES[m.kind]
        sprite = frames[int(m.anim * (9 if m.kind == "bat" else 4)) % len(frames)]
        if m.kind != "slime" and m.x < game.hero.x:
            sprite = sprite.mirror()
        px, py = project(gx, gy, ox, oy)
        py += HH - 1
        lift = SPRITE_LIFT.get(m.kind, 0)
        if m.kind == "bat":
            lift += int(2 * math.sin(m.anim * 7))
        elif m.kind == "ghost":
            lift += int(2 * math.sin(m.anim * 2.5))
        alpha, scale = (0.72 if m.kind == "ghost" else 1.0), 1.0
        if m.dying is not None:
            k = min(1.0, m.dying / DYING_TIME)
            alpha *= 1.0 - k
            scale = 1.0 - 0.5 * k
            lift += int(4 * k)
        else:
            self._shadow(screen, px, py, sprite.w - 2)
        level = _level(self.light_at(gx, gy) + 0.1)
        w, h = self._draw_sprite(screen, sprite, px, py, lift, level, alpha, scale)
        if m.flash > 0 or m.lunge > 0.15:
            colour = (255, 255, 255) if m.flash > 0 else (255, 70, 40)
            k = 0.75 if m.flash > 0 else 0.3 * m.lunge
            box = (int(round(px)) - w // 2, int(round(py)) - h - lift)
            region = screen.crop((box[0], box[1], box[0] + w, box[1] + h))
            flat = Image.new("RGB", region.size, colour)
            mask = sprite.solid if scale == 1.0 else sprite.solid.resize((w, h), Image.NEAREST)
            screen.paste(Image.blend(region, flat, k), box, mask)

    def _hero(self, screen, game, hero, ox, oy, flicker):
        gx, gy = hero.pos()
        px, py = project(gx, gy, ox, oy)
        py += HH - 1
        back = hero.facing in (2, 3)
        frames = HERO["back" if back else "front"]
        phase = int(hero.walked * 4) % 4 if hero.kind == "step" else 0
        sprite = frames[(0, 1, 0, 2)[phase]]
        if hero.facing in (1, 3):
            sprite = sprite.mirror()
        level = _level(max(0.55, self.light_at(gx, gy)))
        self._shadow(screen, px, py, HERO_SHADOW)
        if hero.kind == "attack":
            self._swing(screen, hero, px, py)
        w, h = self._draw_sprite(screen, sprite, px, py, 0, level)
        if sprite.anchor is not None:
            ax, ay = sprite.anchor
            fx = int(round(px)) - w // 2 + ax - 1
            fy = int(round(py)) - h + ay - 3
            screen.paste(self.flame.img, (fx, fy), self.flame.alpha)
        if hero.kind == "drink":
            vial = SPRITES["potion"][0]
            self._draw_sprite(screen, vial, px, py, h - 2 + int(2 * math.sin(hero.progress * math.pi)), level)

    def _swing(self, screen, hero, px, py):
        """A bright arc swept through the faced cell, at chest height."""
        p = hero.progress
        if p < 0.15 or p > 0.8:
            return
        k = (p - 0.15) / 0.65
        base = math.atan2(*reversed(DIRS[hero.facing]))
        d = ImageDraw.Draw(screen)
        for i, (back, colour) in enumerate(((0.0, (255, 255, 230)), (0.16, (210, 220, 255)), (0.32, (120, 140, 200)))):
            a = base + (k - back - 0.5) * 2.1
            if not 0.0 <= k - back <= 1.0:
                continue
            pts = []
            for rad in (0.35, 0.95):
                gx, gy = math.cos(a) * rad, math.sin(a) * rad
                pts.append(((gx - gy) * HW + px, (gx + gy) * HH + py - 7))
            d.line(pts, fill=colour, width=1 if i else 2)

    # -- HUD and overlays ----------------------------------------------------------
    def _hud(self, screen, game):
        hero = game.hero
        d = ImageDraw.Draw(screen)
        d.rectangle([0, 0, WIDTH - 1, 7], fill=(8, 8, 12))
        for i in range(HERO_MAX_HP // 2):
            hp = hero.hp - i * 2
            x = 1 + i * 6
            _icon(d, HEART, x, 1, (230, 30, 40) if hp >= 2 else (62, 18, 22))
            if hp == 1:
                _icon(d, [r[:3] for r in HEART], x, 1, (230, 30, 40))
        for i in range(MAX_POTIONS):
            _icon(d, VIAL, 20 + i * 4, 1, (240, 80, 130) if i < hero.potions else (48, 28, 38))
        if hero.has_key:
            _icon(d, KEY_ICON, 29, 1, (255, 210, 70))
        label = str(game.depth)
        x = WIDTH - 4 * len(label) - 5
        _icon(d, STAIR_ICON, x, 3, (150, 160, 190))
        _digits(d, label, x + 4, 1, (220, 225, 240))
        if game.toast is not None:
            text, colour, left = game.toast
            k = min(1.0, left / 0.4)
            _text(d, text, 10, tuple(int(c * k) for c in colour))

    def _overlay(self, screen, game):
        if game.phase == PHASE_DESCEND:
            t = game.phase_t / DESCEND_TIME
            dark = min(1.0, t / 0.3) if t < 0.5 else min(1.0, (1.0 - t) / 0.3)
            screen = Image.blend(screen, Image.new("RGB", screen.size), dark)
            if 0.3 < t < 0.85:
                d = ImageDraw.Draw(screen)
                k = min(1.0, (t - 0.3) / 0.1, (0.85 - t) / 0.1)
                _text(d, "FLOOR %d" % game.depth if t >= 0.5 else "DOWN", 22,
                      tuple(int(c * k) for c in (230, 220, 200)))
                if t >= 0.5:
                    _text(d, self.blocks.name.upper(), 34, tuple(int(c * k) for c in (210, 130, 60)))
        elif game.phase == PHASE_DEATH:
            t = game.phase_t / DEATH_TIME
            screen = Image.blend(screen, Image.new("RGB", screen.size, (70, 0, 0)), min(0.85, t * 3))
            d = ImageDraw.Draw(screen)
            if t > 0.2:
                _text(d, "YOU DIED", 18, (235, 45, 45))
            if t > 0.4:
                _text(d, "FLOOR %d" % game.depth, 32, (215, 195, 175))
            if t > 0.55:
                _text(d, "%d GOLD" % game.hero.gold, 44, (255, 210, 60))
            if t > 0.85:
                screen = Image.blend(screen, Image.new("RGB", screen.size), (t - 0.85) / 0.15)
        return screen
