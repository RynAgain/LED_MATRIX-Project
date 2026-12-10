BUBBLE_RADIUS = 6.2
BUBBLE_GROW = 0.10          # seconds to inflate
BUBBLE_LIFE = 1.6
HARDEN_DELAY = 0.18         # holding jump this long after a flap hardens the bubble
HARD_MAX = 3.0
MAX_BUBBLES_PER_SIDE = 2
BUBBLE_KICK = 125.0         # outward speed a soft bubble gives the ball
HARD_RESTITUTION = 0.9
HARD_MIN_SPEED = 45.0


class Bubble:
    __slots__ = ("id", "owner", "x", "y", "age", "down", "hard")

    def __init__(self, id, owner, x, y, down):
        self.id, self.owner, self.x, self.y = id, owner, x, y
        self.age = 0.0
        self.down = down    # placed by a down-flap; drives the ball downward
        self.hard = False

    def radius(self):
        return BUBBLE_RADIUS * max(0.35, min(1.0, self.age / BUBBLE_GROW))

    def expired(self):
        return self.age >= (HARD_MAX if self.hard else BUBBLE_LIFE)
