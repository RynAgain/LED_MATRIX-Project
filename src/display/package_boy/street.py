"""The route: one street of houses on both sides, kept for the whole week.

World ``x`` matches panel columns. World ``y`` is distance along the street,
growing in the direction the van drives. The right side mirrors the left
about the road's centre line.
"""

import random
from collections import namedtuple

from .vec import Rect

LEFT, RIGHT = -1, 1

ROAD_X0, ROAD_X1 = 21.0, 43.0
ROAD_MID = (ROAD_X0 + ROAD_X1) / 2
SIDEWALK_X0 = 17.0          # left sidewalk runs 17..20, then the curb
LAWN_X1 = 17.0
LOT = 28.0
LOTS_PER_SIDE = 14
ROUTE_START = 48.0
ROUTE_END = ROUTE_START + LOT * LOTS_PER_SIDE + 24.0

# Left-side geometry within a lot starting at y0; ``_mirror`` gives the right.
HOUSE_X = (1.0, 12.0)
HOUSE_Y = (8.0, 19.0)
PORCH_X = (12.0, 15.5)
PORCH_Y = (11.5, 15.5)
MAILBOX_X = 18.5
MAILBOX_DY = 18.0
BUSH_R = 1.8

ROOFS = ((158, 64, 52), (72, 96, 150), (128, 104, 70), (82, 116, 84), (140, 110, 150), (170, 140, 80))

Bush = namedtuple("Bush", "x y")


def mirror(x, side):
    return x if side == LEFT else 64.0 - x


def _span(a, b, side):
    lo, hi = mirror(a, side), mirror(b, side)
    return min(lo, hi), max(lo, hi)


class House:
    def __init__(self, index, side, y0, customer, roof, bushes):
        self.index, self.side, self.y0 = index, side, y0
        self.customer = customer
        # Cancelled after a bad day; a perfect day wins them back.
        self.was_customer = False
        self.roof = roof
        self.bushes = bushes
        x0, x1 = _span(*HOUSE_X, side)
        self.rect = Rect(x0, y0 + HOUSE_Y[0], x1, y0 + HOUSE_Y[1])
        px0, px1 = _span(*PORCH_X, side)
        self.porch = Rect(px0, y0 + PORCH_Y[0], px1, y0 + PORCH_Y[1])
        self.mailbox = (mirror(MAILBOX_X, side), y0 + MAILBOX_DY)
        lx0, lx1 = _span(0.0, LAWN_X1, side)
        self.lawn = Rect(lx0, y0, lx1, y0 + LOT)

    @property
    def porch_center(self):
        return (self.porch.x0 + self.porch.x1) / 2, (self.porch.y0 + self.porch.y1) / 2


class Street:
    def __init__(self, seed=None):
        rng = random.Random(seed)
        self.houses = []
        for side in (LEFT, RIGHT):
            # The sides are staggered so porches come up one at a time.
            offset = 0.0 if side == LEFT else LOT / 2
            for i in range(LOTS_PER_SIDE):
                y0 = ROUTE_START + offset + i * LOT
                bushes = []
                for dy in (3.0, 24.5):
                    if rng.random() < 0.6:
                        bushes.append(Bush(mirror(rng.uniform(3.0, 14.0), side), y0 + dy))
                self.houses.append(House(len(self.houses), side, y0, rng.random() < 0.65,
                                         rng.choice(ROOFS), tuple(bushes)))
        self.houses.sort(key=lambda h: h.y0)
        if not any(h.customer for h in self.houses):
            self.houses[0].customer = True

    def customers(self):
        return [h for h in self.houses if h.customer]

    def house_at(self, x, y):
        """The house whose lot (lawn, porch, house) covers the point."""
        for h in self.houses:
            if h.lawn.y0 <= y < h.lawn.y1 and h.lawn.x0 <= x <= h.lawn.x1:
                return h
        return None
