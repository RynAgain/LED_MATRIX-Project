"""Opponent for solo play and the attract demo. Reads the world, never writes it."""

import math
import random

from .arena import PLATFORMS, attack_dir, other
from .ball import BALL_RADIUS
from .inputs import Input
from .spell import BLAST_RADIUS
from .vec import center
from .wizard import FLAP_COST


class Bot:
    def __init__(self, side, skill=0.7, seed=None):
        self.side = side
        self.skill = max(0.0, min(1.0, skill))
        self.rng = random.Random(seed)
        self.jump_held = False
        self.hesitate = 0.0

    def think(self, world, dt):
        me = world.wizards[self.side]
        ball = world.ball
        goal_x = center(world.arena.goals[other(self.side)])[0]
        # Past the target goal near the edge, pushing it on means pushing back.
        if abs(goal_x - ball.x) < 0.1:
            attack = attack_dir(self.side)
        else:
            attack = math.copysign(1.0, goal_x - ball.x)

        if self.hesitate > 0.0:
            self.hesitate -= dt
            self.jump_held = False
            return Input()
        if self.rng.random() < (1.0 - self.skill) * 0.01:
            self.hesitate = self.rng.uniform(0.1, 0.4)

        # Closer than body-plus-ball reach, so the bot keeps pushing instead of
        # parking just short of a resting ball.
        target_x = ball.x - attack * 3.0
        perch = _ledge_under(ball.x, ball.y - BALL_RADIUS) if ball.speed() < 15.0 else None
        if perch is not None and me.y < perch.y1 - 0.5:
            return self._climb(me, perch, ball)
        ledge = _ledge_under(me.x, me.y) if me.grounded else None
        if ledge is not None and ball.y < me.y - 1.0 and ledge.x0 - 2.0 < ball.x < ledge.x1 + 2.0:
            target_x = _outside_edge(ledge, me.x)
        move_x = max(-1.0, min(1.0, (target_x - me.x) / 9.0))

        mx, my = me.center()
        tx, ty = ball.x - mx, ball.y - my
        ball_above = ty > 7.0 and abs(tx) < 19.0
        ahead = tx * attack > 0.0
        # Walking into the ball from the wrong side pushes it at our own goal.
        wrong_side = not ahead and abs(tx) < 16.0 and ty < 9.0
        if me.grounded:
            want_jump = ball_above or wrong_side or (abs(tx) < 4.5 and abs(ty) < 6.0 and ahead)
        else:
            want_jump = me.mana >= FLAP_COST and (
                (ball_above and ahead and me.vy < 11.0) or (wrong_side and me.vy < 0.0))
        # The game reads presses, so the bot has to release between taps.
        jump = want_jump and not self.jump_held
        self.jump_held = jump

        slide = (me.grounded and ahead and abs(tx) < 21.0 and ty < 4.5
                 and self.rng.random() < 0.02 * self.skill)
        dive = not me.grounded and ty < -15.0 and abs(tx) < 9.0

        # A flat blast that misses wraps through the tunnel to our own goal,
        # so only fire lobs or close-range shots.
        near_target = abs(goal_x - ball.x) < 15.0
        blast = (me.can_cast() and math.hypot(tx, ty) < BLAST_RADIUS * 0.7 and ahead
                 and (ty > 1.5 or near_target)
                 and self.rng.random() < 0.05 + 0.1 * self.skill)

        return Input(move_x=move_x, down=slide or dive, jump=jump, blast=blast)

    def _climb(self, me, perch, ball):
        """Walks out past the nearer edge of the ball's ledge, then jumps and flaps up."""
        stand_x = _outside_edge(perch, me.x)
        if me.grounded:
            # A side ledge takes a jump plus a few flaps, so wait for the mana.
            want = abs(me.x - stand_x) < 1.5 and me.mana >= 3 * FLAP_COST
        else:
            want = me.vy < 0.0 and me.mana >= FLAP_COST
        # Until clear of the top, steering in would only press against the side.
        aim_x = ball.x if me.y > perch.y1 else stand_x
        move_x = max(-1.0, min(1.0, (aim_x - me.x) / 3.0))
        jump = want and not self.jump_held
        self.jump_held = jump
        return Input(move_x=move_x, jump=jump)


def _ledge_under(x, y):
    """The platform whose top a point at ``(x, y)`` is resting on."""
    for r in PLATFORMS:
        if r.x0 - 2.0 <= x <= r.x1 + 2.0 and abs(y - r.y1) < 0.5:
            return r
    return None


def _outside_edge(r, x):
    """A spot just past whichever end of the platform is nearer."""
    return r.x0 - 3.0 if abs(x - r.x0) < abs(x - r.x1) else r.x1 + 3.0
