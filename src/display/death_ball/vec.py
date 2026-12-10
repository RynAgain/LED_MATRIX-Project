"""2-D helpers. World units are panel pixels with ``y`` pointing up."""

import math
from collections import namedtuple

Rect = namedtuple("Rect", "x0 y0 x1 y1")


def overlaps(a, b):
    return a.x0 < b.x1 and a.x1 > b.x0 and a.y0 < b.y1 and a.y1 > b.y0


def contains(r, x, y):
    return r.x0 <= x <= r.x1 and r.y0 <= y <= r.y1


def closest_point(r, x, y):
    return min(max(x, r.x0), r.x1), min(max(y, r.y0), r.y1)


def center(r):
    return (r.x0 + r.x1) * 0.5, (r.y0 + r.y1) * 0.5


def normalized(x, y):
    """Unit vector, or None when too short to have a direction."""
    length = math.hypot(x, y)
    return (x / length, y / length) if length > 1e-6 else None


def clamp_length(x, y, limit):
    length = math.hypot(x, y)
    if length > limit and length > 1e-6:
        return x / length * limit, y / length * limit
    return x, y


def move_towards(value, target, max_delta):
    if abs(target - value) <= max_delta:
        return target
    return value + math.copysign(max_delta, target - value)
