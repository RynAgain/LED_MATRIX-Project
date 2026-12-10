"""Held controls per tick. The simulation derives press edges itself."""

import math
from collections import namedtuple

Input = namedtuple("Input", "move_x down jump blast", defaults=(0.0, False, False, False))


def sanitized(inp):
    move = inp.move_x if math.isfinite(inp.move_x) else 0.0
    return inp._replace(move_x=max(-1.0, min(1.0, move)))


class InputState:
    def __init__(self):
        self.current = Input()
        self.previous = Input()

    def update(self, nxt):
        self.previous = self.current
        self.current = sanitized(nxt)

    def jump_pressed(self):
        return self.current.jump and not self.previous.jump

    def blast_pressed(self):
        return self.current.blast and not self.previous.blast
