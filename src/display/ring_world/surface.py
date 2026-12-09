"""The surface shot: skimming over the inside of the ring.

The ground is streamed into a scrolling top-down patch and warped into the
fisheye with a single precomputed mesh transform, so the per-frame Python
work is one terrain row plus the arch -- everything else happens in C.
"""

import math
import random

from PIL import Image, ImageChops, ImageDraw

from .constants import (
    ARCH_SPIN,
    ARCH_STEP_DEG,
    NIGHT_FRACTION,
    SQUARE_HALF_PX,
    SQUARE_PERIOD_DEG,
    SQUARE_ZONE_DEG,
    BEHIND,
    CELL,
    EYE_H,
    FLY_SPEED,
    HAZE_DAY,
    HAZE_NIGHT,
    HORIZON_Y,
    MESH_COLS,
    MESH_ROWS,
    NIGHT_FLOOR,
    PATCH_D,
    PATCH_W,
    PX_PER_RAD,
    RIM_WALL,
    SHADOW_SQUARE,
    SIZE,
    SKY_HORIZON,
    SKY_NIGHT_HORIZON,
    SKY_NIGHT_ZENITH,
    SKY_ZENITH,
    STAR_COLOR,
    SUN_BLOOM,
    SUN_CORE,
    SUN_EDGE,
    SUN_R,
)
from .ring import band_half_px, daylight, local_phase, mix, scale, tint_lut
from .terrain import Terrain, biome, value_noise

CX = CY = (SIZE - 1) / 2.0
ARCH_R = SIZE / 2.0
Z_MAX = (PATCH_D - 2) * CELL - BEHIND
Z_MIN = -BEHIND + 0.05
HAZE_NEAR = 3.0
HAZE_FAR = 34.0
SKY_HAZE_ROWS = 7
STAR_COUNT = 60


def arc_point(deg, radius):
    """Point on the arch's circle, measured from the left horizon.

    ``deg`` runs 0 at the left horizon, 90 at the zenith, 180 at the right
    horizon -- the arch's whole 360 degrees of ring angle folded onto the
    frame's inscribed circle.
    """
    a = math.radians(deg)
    return CX - math.cos(a) * radius, CY - math.sin(a) * radius


def ring_angle(deg):
    """Ring angle phi of the surface seen at arc position ``deg``."""
    return math.radians(2.0 * min(deg, 180.0 - deg))


def ground_point(px, py):
    """Ground (x, z) relative to the camera for a point in the frame.

    ``None`` above the horizon.  Points are clamped to the depth the patch
    actually holds, keeping the sample direction, so the compressed rows
    just below the horizon degrade into haze instead of garbage.
    """
    dx = px - CX
    dy = CY - py
    rho = math.hypot(dx, dy)
    if rho < 1e-9:
        return None
    psi = math.atan2(dy, dx)
    theta = rho / PX_PER_RAD
    up = math.sin(theta) * math.sin(psi)
    if up >= -1e-4:
        return None
    s = -EYE_H / up
    z = s * math.cos(theta)
    if z > Z_MAX:
        s *= Z_MAX / z
        z = Z_MAX
    elif z < Z_MIN:
        s *= Z_MIN / z
        z = Z_MIN
    return s * math.sin(theta) * math.cos(psi), z


def _patch_coords(px, py):
    hit = ground_point(px, py)
    if hit is None:
        return PATCH_W / 2.0, PATCH_D - 2.0
    x, z = hit
    cx = PATCH_W / 2.0 + x / CELL
    cz = (z + BEHIND) / CELL
    cx = min(PATCH_W - 1.0, max(0.0, cx))
    cz = min(PATCH_D - 2.0, max(0.0, cz))
    return cx, cz


def build_mesh():
    """Fisheye warp of the ground patch, as PIL mesh cells."""
    mesh = []
    step = SIZE / MESH_COLS
    for r in range(len(MESH_ROWS) - 1):
        y0, y1 = MESH_ROWS[r], MESH_ROWS[r + 1]
        for c in range(MESH_COLS):
            x0 = c * step
            x1 = (c + 1) * step
            nw = _patch_coords(x0, y0)
            sw = _patch_coords(x0, y1)
            se = _patch_coords(x1, y1)
            ne = _patch_coords(x1, y0)
            mesh.append(((int(x0), y0, int(x1), y1),
                         [nw[0], nw[1], sw[0], sw[1],
                          se[0], se[1], ne[0], ne[1]]))
    return mesh


def build_sun():
    """Soft sun sprite: core, limb and bloom, pasted whole."""
    size = SUN_BLOOM * 2 + 1
    body = Image.new("RGB", (size, size))
    mask = Image.new("L", (size, size))
    bp = body.load()
    mp = mask.load()
    for y in range(size):
        for x in range(size):
            d = math.hypot(x - SUN_BLOOM, y - SUN_BLOOM)
            if d <= SUN_R:
                bp[x, y] = mix(SUN_CORE, SUN_EDGE, (d / SUN_R) ** 2)
                mp[x, y] = 255
            elif d <= SUN_BLOOM:
                f = 1.0 - (d - SUN_R) / float(SUN_BLOOM - SUN_R)
                bp[x, y] = SUN_EDGE
                mp[x, y] = int(225 * f ** 1.7)
    return body, mask


def build_haze_mask():
    """Alpha of the distance haze over the ground, and over the low sky."""
    mask = Image.new("L", (SIZE, SIZE), 0)
    pix = mask.load()
    for y in range(SIZE):
        for x in range(SIZE):
            hit = ground_point(x + 0.5, y + 0.5)
            if hit is None:
                continue
            depth = math.hypot(hit[0], max(0.0, hit[1]))
            f = (depth - HAZE_NEAR) / (HAZE_FAR - HAZE_NEAR)
            f = 0.0 if f < 0.0 else (1.0 if f > 1.0 else f)
            pix[x, y] = int(255 * f ** 1.4)
    draw = ImageDraw.Draw(mask)
    for i in range(SKY_HAZE_ROWS):
        y = HORIZON_Y - 1 - i
        a = int(235 * (1.0 - i / float(SKY_HAZE_ROWS)) ** 1.6)
        draw.line([(0, y), (SIZE - 1, y)], fill=a)
    return mask


def ring_texture(phi, t):
    """Albedo of the inner surface at ring angle ``phi``.

    The real ring turns 1200 km/s, which is 8e-6 rad/s of apparent creep;
    ARCH_SPIN speeds that up enough to see.
    """
    u = phi * 26.0 + t * ARCH_SPIN * 26.0
    h = (0.60 * value_noise(u, 0.0, 61)
         + 0.28 * value_noise(u * 3.1, 7.0, 62)
         + 0.12 * value_noise(u * 9.3, 3.0, 63))
    return biome(h)


class SurfaceShot:
    """Streams terrain and paints one frame of the flyover."""

    def __init__(self, seed=1):
        self.terrain = Terrain(PATCH_W, CELL)
        self.patch = Image.new("RGB", (PATCH_W, PATCH_D))
        self.lights = Image.new("L", (PATCH_W, PATCH_D))
        self.cam_z = 0.0
        self.far_row = 0
        self.mesh = build_mesh()
        self.haze = build_haze_mask()
        self.sun_body, self.sun_mask = build_sun()
        rng = random.Random(seed)
        self.stars = [(rng.randrange(SIZE), rng.randrange(HORIZON_Y - 2),
                       rng.uniform(0.35, 1.0)) for _ in range(STAR_COUNT)]
        for _ in range(PATCH_D):
            self._push_row()

    # --- streaming --------------------------------------------------------

    def _push_row(self):
        """Scroll the patch one cell nearer and render the new far row."""
        z = (self.far_row + PATCH_D) * CELL - BEHIND
        self.patch = ImageChops.offset(self.patch, 0, -1)
        self.lights = ImageChops.offset(self.lights, 0, -1)
        rgb, lit = self.terrain.row(z)
        self.patch.paste(Image.frombytes("RGB", (PATCH_W, 1), rgb),
                         (0, PATCH_D - 1))
        self.lights.paste(Image.frombytes("L", (PATCH_W, 1), lit),
                          (0, PATCH_D - 1))
        self.far_row += 1

    def update(self, dt):
        self.cam_z += FLY_SPEED * dt
        want = int(self.cam_z / CELL)
        steps = want - (self.far_row - PATCH_D)
        for _ in range(min(steps, PATCH_D)):
            self._push_row()

    # --- painting ---------------------------------------------------------

    def _ground(self, day):
        frac = self.cam_z / CELL - int(self.cam_z / CELL)
        mesh = [(box, [q[0], q[1] + frac, q[2], q[3] + frac,
                       q[4], q[5] + frac, q[6], q[7] + frac])
                for box, q in self.mesh]
        img = self.patch.transform((SIZE, SIZE), Image.MESH, mesh,
                                   Image.NEAREST)
        img = img.point(tint_lut(day, day * 1.04, min(1.0, day * 1.5)))
        night = 1.0 - (day - NIGHT_FLOOR) / (1.0 - NIGHT_FLOOR)
        if night > 0.08:
            glow = self.lights.transform((SIZE, SIZE), Image.MESH, mesh,
                                         Image.NEAREST)
            warm = Image.merge("RGB", (
                glow.point(tint_lut(night, 0, 0)[:256]),
                glow.point(tint_lut(night * 0.69, 0, 0)[:256]),
                glow.point(tint_lut(night * 0.34, 0, 0)[:256]),
            ))
            img = ImageChops.add(img, warm)
        return img

    def _sky(self, draw, day, night):
        top = mix(SKY_NIGHT_ZENITH, SKY_ZENITH, day)
        bottom = mix(SKY_NIGHT_HORIZON, SKY_HORIZON, day)
        span = float(HORIZON_Y - 1)
        for y in range(HORIZON_Y):
            draw.line([(0, y), (SIZE - 1, y)],
                      fill=mix(top, bottom, (y / span) ** 1.5))
        if night > 0.05:
            for x, y, mag in self.stars:
                v = int(255 * mag * night * night)
                draw.point((x, y), fill=scale(STAR_COLOR, v / 255.0))

    def _arch(self, draw, t):
        """The ring arching over the sky, with its twenty night bands."""
        steps = int(180.0 / ARCH_STEP_DEG)
        for i in range(steps + 1):
            deg = 180.0 * i / steps
            phi = ring_angle(deg)
            half = band_half_px(phi)
            lit = daylight(phi, t)
            body = scale(ring_texture(phi, t), lit)
            a = arc_point(deg, ARCH_R - half)
            b = arc_point(deg, ARCH_R + half)
            draw.line([a, b], fill=body)
            if 1.4 < half < 7.5:
                edge = scale(RIM_WALL, 0.35 + 0.65 * lit)
                draw.point(a, fill=edge)
                draw.point(b, fill=edge)

    def _sun(self, img):
        """The star at the ring's centre: forever at the zenith."""
        x, y = arc_point(90.0, ARCH_R)
        box = (int(round(x)) - SUN_BLOOM, int(round(y)) - SUN_BLOOM)
        img.paste(self.sun_body, box, self.sun_mask)

    def _squares(self, draw, t):
        """Shadow squares crossing the sky between the camera and the sun."""
        phase = local_phase(0.0, t)
        period = SQUARE_PERIOD_DEG
        width = NIGHT_FRACTION * period
        lo = 90.0 - SQUARE_ZONE_DEG
        hi = 90.0 + SQUARE_ZONE_DEG
        step = ARCH_STEP_DEG * 0.5
        for k in (-1, 0, 1):
            centre = 90.0 + width / 2.0 - period * phase + k * period
            start = max(lo, centre - width / 2.0)
            end = min(hi, centre + width / 2.0)
            deg = start
            while deg <= end:
                a = arc_point(deg, ARCH_R - SQUARE_HALF_PX)
                b = arc_point(deg, ARCH_R + SQUARE_HALF_PX)
                draw.line([a, b], fill=SHADOW_SQUARE)
                deg += step

    def render(self, t):
        day = daylight(0.0, t)
        night = 1.0 - (day - NIGHT_FLOOR) / (1.0 - NIGHT_FLOOR)
        img = Image.new("RGB", (SIZE, SIZE))
        draw = ImageDraw.Draw(img)
        self._sky(draw, day, night)
        self._arch(draw, t)
        self._sun(img)
        self._squares(draw, t)
        haze = Image.new("RGB", (SIZE, SIZE), mix(HAZE_NIGHT, HAZE_DAY, day))
        img.paste(haze, (0, 0), self.haze)
        ground = self._ground(day)
        img.paste(ground.crop((0, HORIZON_Y, SIZE, SIZE)), (0, HORIZON_Y))
        img.paste(haze.crop((0, HORIZON_Y, SIZE, SIZE)), (0, HORIZON_Y),
                  self.haze.crop((0, HORIZON_Y, SIZE, SIZE)))
        return img
