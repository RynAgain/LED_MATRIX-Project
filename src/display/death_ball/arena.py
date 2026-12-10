"""Court geometry, built for the 64x64 panel.

The floor is ``y == 0``. Each goal is a pit in the floor under a grate that
stops wizards but lets the ball drop through. The side walls stop above the
floor, leaving a tunnel where anything leaving one edge comes back on the
other.
"""

from .vec import Rect, contains

LEFT, RIGHT = 0, 1
SIDES = (LEFT, RIGHT)

WIDTH, HEIGHT = 64.0, 56.0
THICK = 24.0
GOAL_X = (9.0, 45.0)
GOAL_WIDTH = 10.0
GOAL_DEPTH = 6.0
GRATE = 1.0
TUNNEL = 14.0
PLATFORM_THICK = 2.0


def other(side):
    return 1 - side


def attack_dir(side):
    """Direction of the opponent's goal."""
    return 1.0 if side == LEFT else -1.0


def _platform(x0, x1, top):
    return Rect(x0, top - PLATFORM_THICK, x1, top)


PLATFORMS = (
    _platform(24.0, 40.0, 16.0),
    _platform(4.0, 17.0, 30.0),
    _platform(47.0, 60.0, 30.0),
    _platform(27.0, 37.0, 44.0),
)


class Arena:
    def __init__(self):
        (l0, r0), w = GOAL_X, GOAL_WIDTH
        self.width, self.height = WIDTH, HEIGHT
        self.solids = (
            Rect(-THICK, -THICK, l0, 0.0),
            Rect(l0 + w, -THICK, r0, 0.0),
            Rect(r0 + w, -THICK, WIDTH + THICK, 0.0),
            Rect(l0, -GOAL_DEPTH - THICK, l0 + w, -GOAL_DEPTH),
            Rect(r0, -GOAL_DEPTH - THICK, r0 + w, -GOAL_DEPTH),
            Rect(-THICK, HEIGHT, WIDTH + THICK, HEIGHT + THICK),
            Rect(-THICK, TUNNEL, 0.0, HEIGHT),
            Rect(WIDTH, TUNNEL, WIDTH + THICK, HEIGHT),
        ) + PLATFORMS
        self.grates = (Rect(l0, -GRATE, l0 + w, 0.0), Rect(r0, -GRATE, r0 + w, 0.0))
        # Indexed by the side that defends them.
        self.goals = (Rect(l0, -GOAL_DEPTH, l0 + w, -GRATE), Rect(r0, -GOAL_DEPTH, r0 + w, -GRATE))
        self.wraps = True
        self.spawns = ((22.0, 0.0), (42.0, 0.0))
        self.ball_spawn = (32.0, 34.0)

    def goal_at(self, x, y):
        """The side whose goal contains the point, if any."""
        for side in SIDES:
            if contains(self.goals[side], x, y):
                return side
        return None

    def wrap_x(self, x):
        if self.wraps and (x < 0.0 or x >= self.width):
            return x % self.width
        return x
