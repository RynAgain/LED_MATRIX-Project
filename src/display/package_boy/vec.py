from collections import namedtuple

Rect = namedtuple("Rect", "x0 y0 x1 y1")


def contains(r, x, y, pad=0.0):
    return r.x0 - pad <= x <= r.x1 + pad and r.y0 - pad <= y <= r.y1 + pad


def overlaps(a, b):
    return a.x0 < b.x1 and a.x1 > b.x0 and a.y0 < b.y1 and a.y1 > b.y0


def centered(x, y, w, h):
    return Rect(x - w / 2, y - h / 2, x + w / 2, y + h / 2)
