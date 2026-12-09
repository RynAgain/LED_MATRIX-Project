"""Procedural ground: value-noise height, biomes, relief and city lights.

Rows are generated one at a time, farthest first, so the surface shot can
stream them into a scrolling patch instead of re-rendering the world every
frame.  Colours here are albedo only -- day, night and haze are applied to
the finished frame, which keeps a cached row valid for its whole life.
"""

import math

from .constants import CELL, CITY_LIGHT, PATCH_W

_HEIGHT_SALT = 11
_POP_SALT = 29
_SPECK_SALT = 47

# Height -> albedo.  Chunky bands read better than a gradient at this size.
BIOMES = (
    (0.270, (9, 26, 74)),      # deep ocean
    (0.345, (18, 52, 118)),    # shelf
    (0.375, (46, 104, 156)),   # shallows
    (0.398, (196, 180, 126)),  # beach
    (0.470, (74, 134, 60)),    # plains
    (0.580, (42, 104, 48)),    # forest
    (0.670, (30, 80, 40)),     # deep forest
    (0.760, (108, 102, 62)),   # upland
    (0.845, (126, 112, 92)),   # rock
    (0.920, (158, 150, 140)),  # scree
    (2.000, (226, 230, 238)),  # snow
)

SEA_LEVEL = 0.375
RELIEF = 3.4           # slope -> shading strength
RELIEF_FLOOR = 0.55


def _hash(ix, iz, salt):
    """Deterministic 0..1 hash of an integer lattice point."""
    n = (ix * 374761393 + iz * 668265263 + salt * 2654435761) & 0xFFFFFFFF
    n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((n ^ (n >> 16)) & 0xFFFF) / 65535.0


def value_noise(x, z, salt):
    """Smoothed bilinear value noise on a unit lattice."""
    ix = math.floor(x)
    iz = math.floor(z)
    fx = x - ix
    fz = z - iz
    fx = fx * fx * (3.0 - 2.0 * fx)
    fz = fz * fz * (3.0 - 2.0 * fz)
    ix = int(ix)
    iz = int(iz)
    a = _hash(ix, iz, salt)
    b = _hash(ix + 1, iz, salt)
    c = _hash(ix, iz + 1, salt)
    d = _hash(ix + 1, iz + 1, salt)
    top = a + (b - a) * fx
    bot = c + (d - c) * fx
    return top + (bot - top) * fz


def height(x, z):
    """Terrain height in 0..1: continents, hills, then detail."""
    h = 0.56 * value_noise(x / 54.0, z / 54.0, _HEIGHT_SALT)
    h += 0.26 * value_noise(x / 17.0, z / 17.0, _HEIGHT_SALT + 1)
    h += 0.12 * value_noise(x / 5.5, z / 5.5, _HEIGHT_SALT + 2)
    h += 0.06 * value_noise(x / 1.9, z / 1.9, _HEIGHT_SALT + 3)
    return h


def biome(h):
    """Albedo for a height."""
    for limit, color in BIOMES:
        if h < limit:
            return color
    return BIOMES[-1][1]


def _shade(color, lit):
    return (
        min(255, int(color[0] * lit)),
        min(255, int(color[1] * lit)),
        min(255, int(color[2] * lit)),
    )


def city_strength(x, z, h):
    """0..1 density of settlement at a point, or 0 over water and peaks."""
    if h < SEA_LEVEL or h > 0.80:
        return 0.0
    pop = value_noise(x / 23.0, z / 23.0, _POP_SALT)
    if pop < 0.60:
        return 0.0
    return (pop - 0.60) / 0.40


class Terrain:
    """Row generator for the scrolling ground patch."""

    def __init__(self, lateral_cells=PATCH_W, cell=CELL):
        self.cells = lateral_cells
        self.cell = cell
        self._x0 = -0.5 * (lateral_cells - 1) * cell
        self._prev_z = None
        self._prev = None

    def _heights(self, z):
        x0 = self._x0
        cell = self.cell
        return [height(x0 + i * cell, z) for i in range(self.cells)]

    def row(self, z):
        """Albedo bytes and a city-light mask for the row at world ``z``.

        Lit by slope alone: on a ringworld the sun sits forever at the
        zenith, so a flat field is fully lit and a steep face is not.
        """
        row = self._heights(z)
        if self._prev_z is None or abs(self._prev_z - (z - self.cell)) > 1e-6:
            prev = self._heights(z - self.cell)
        else:
            prev = self._prev
        self._prev_z = z
        self._prev = row

        cell = self.cell
        x0 = self._x0
        rgb = bytearray()
        lights = bytearray()
        last = self.cells - 1
        for i, h in enumerate(row):
            dx = (row[i + 1] - h) if i < last else (h - row[i - 1])
            dz = h - prev[i]
            slope = math.sqrt(dx * dx + dz * dz) / cell
            if h < SEA_LEVEL:
                lit = 1.0 - 0.25 * min(1.0, slope * 6.0)
            else:
                lit = max(RELIEF_FLOOR, 1.0 - RELIEF * slope)
            rgb += bytes(_shade(biome(h), lit))

            level = 0
            strength = city_strength(x0 + i * cell, z, h)
            if strength > 0.0:
                speck = _hash(int(round((x0 + i * cell) / cell)),
                              int(round(z / cell)), _SPECK_SALT)
                if speck < 0.03 + 0.10 * strength:
                    level = int(70 + 185 * strength * speck / 0.13)
            lights.append(min(255, level))
        return bytes(rgb), bytes(lights)


def light_color(level):
    """Warm city-light colour for a mask level."""
    f = level / 255.0
    return (
        int(CITY_LIGHT[0] * f),
        int(CITY_LIGHT[1] * f),
        int(CITY_LIGHT[2] * f),
    )
