"""Ring geometry, the shadow-square clock and small colour helpers.

Everything here is pure maths on the real numbers in :mod:`constants`, so it
is cheap to test and shared by the surface and exterior shots.

Geometry of standing on the inside of a ring of radius ``R``: a point on the
inner surface ``phi`` radians around the ring from the camera is ``phi / 2``
above the horizon and ``2 R sin(phi / 2)`` away, which is why the far side
(``phi = pi``) sits at the zenith two diameters off and the arch's apparent
width shrinks from the horizon to the top of the sky.
"""

import math

from .constants import (
    ARCH_GAIN,
    ARCH_MAX_PX,
    ARCH_MIN_PX,
    DAY_OFFSET,
    DAY_SECONDS,
    NIGHT_FLOOR,
    NIGHT_FRACTION,
    PX_PER_RAD,
    RING_RADIUS_KM,
    RING_WIDTH_KM,
    SHADOW_SQUARES,
    TWILIGHT,
)

TWO_PI = 2.0 * math.pi


def chord_km(phi):
    """Straight-line distance to the inner surface at angle ``phi``."""
    return 2.0 * RING_RADIUS_KM * abs(math.sin(phi / 2.0))


def elevation(phi):
    """Apparent elevation above the horizon of the surface at ``phi``."""
    return phi / 2.0


def band_width_rad(phi):
    """Apparent angular width of the ring band seen at angle ``phi``."""
    chord = chord_km(phi)
    if chord <= 0.0:
        return math.pi
    return min(math.pi, RING_WIDTH_KM / chord)


def band_half_px(phi):
    """Half-thickness of the drawn band, in pixels (see ARCH_GAIN)."""
    half = band_width_rad(phi) * ARCH_GAIN * PX_PER_RAD * 0.5
    return min(ARCH_MAX_PX, max(ARCH_MIN_PX, half))


def local_phase(phi, t):
    """Fraction through the local day at ring angle ``phi``.

    The twenty shadow squares turn as one rigid ring, so local time runs
    once around the day every ``2 pi / 20`` of ring angle -- the arch
    therefore carries twenty night bands, one every nine degrees of
    elevation, bunching up towards the horizon.
    """
    return (phi * SHADOW_SQUARES / TWO_PI + DAY_OFFSET - t / DAY_SECONDS) % 1.0


def _smooth(x):
    return x * x * (3.0 - 2.0 * x)


def daylight(phi, t):
    """Sunlight at ring angle ``phi``: NIGHT_FLOOR at midnight, 1.0 at noon."""
    phase = local_phase(phi, t)
    if phase < NIGHT_FRACTION:
        edge = min(phase, NIGHT_FRACTION - phase)
        lit = 0.5 * (1.0 - _smooth(min(1.0, edge / TWILIGHT)))
    else:
        edge = min(phase - NIGHT_FRACTION, 1.0 - phase)
        lit = 0.5 * (1.0 + _smooth(min(1.0, edge / TWILIGHT)))
    return NIGHT_FLOOR + (1.0 - NIGHT_FLOOR) * lit


# --- colour ---------------------------------------------------------------


def mix(a, b, f):
    """Linear blend from colour ``a`` to ``b``."""
    f = 0.0 if f < 0.0 else (1.0 if f > 1.0 else f)
    return (
        int(a[0] + (b[0] - a[0]) * f),
        int(a[1] + (b[1] - a[1]) * f),
        int(a[2] + (b[2] - a[2]) * f),
    )


def scale(c, f):
    """Multiply a colour by ``f``, clamped to 8 bit."""
    return (
        min(255, max(0, int(c[0] * f))),
        min(255, max(0, int(c[1] * f))),
        min(255, max(0, int(c[2] * f))),
    )


def tint_lut(rf, gf, bf):
    """768 entry lookup table scaling an RGB image channel-wise."""
    out = []
    for f in (rf, gf, bf):
        out.extend(min(255, int(i * f)) for i in range(256))
    return out
