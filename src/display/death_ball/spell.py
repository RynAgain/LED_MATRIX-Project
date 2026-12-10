"""Second-button abilities. New spells are new classes with the same shape."""

import math

from .events import Event
from .vec import normalized

# Tuned for the small court: about a third of its width.
BLAST_RADIUS = 22.0
BLAST_HIT_RADIUS = 16.0
BLAST_POWER = 200.0
BLAST_KNOCKBACK = 130.0
BLAST_LAUNCH = 35.0
BLAST_COOLDOWN = 0.4


class Blast:
    """Radial shockwave: shoves the ball away and knocks back the opponent."""

    name = "blast"
    cooldown = BLAST_COOLDOWN

    def __init__(self, cost):
        self.cost = cost

    def cast(self, caster, foe, ball, events):
        """Applies the spell. Mana and cooldown are charged by the caller."""
        ox, oy = caster.center()
        events.append(Event("blast", caster.side, ox, oy))

        dx, dy = ball.x - ox, ball.y - oy
        dist = math.hypot(dx, dy)
        if dist < BLAST_RADIUS:
            nx, ny = normalized(dx, dy) or (caster.facing, 0.3)
            power = BLAST_POWER * (0.55 + 0.45 * (1.0 - dist / BLAST_RADIUS))
            ball.vx, ball.vy = nx * power, ny * power
            ball.last_touch = caster.side

        fx, fy = foe.center()
        tx = fx - ox
        if math.hypot(tx, fy - oy) < BLAST_HIT_RADIUS:
            dir_x = math.copysign(1.0, tx) if abs(tx) > 0.1 else caster.facing
            foe.apply_knockback(dir_x * BLAST_KNOCKBACK, BLAST_LAUNCH)
            events.append(Event("hurt", foe.side, *foe.center()))
