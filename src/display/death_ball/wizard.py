"""Wizard locomotion: walk, jump, mana-paid flaps, dives and slides."""

import math

from .arena import attack_dir
from .spell import Blast
from .vec import Rect, center, clamp_length, move_towards, overlaps

WIZARD_WIDTH = 4.0
WIZARD_HEIGHT = 6.0
SLIDE_HEIGHT = 3.0

GRAVITY = 260.0
DIVE_GRAVITY = 520.0
MAX_FALL_SPEED = 130.0
MAX_DIVE_SPEED = 200.0
JUMP_VELOCITY = 100.0
FLAP_VELOCITY = 75.0
DIVE_FLAP_VELOCITY = 90.0
FLAP_COOLDOWN = 0.16
WALK_SPEED = 48.0
GROUND_ACCEL = 480.0
GROUND_FRICTION = 420.0
AIR_ACCEL = 270.0
AIR_DRAG = 52.0
COYOTE_TIME = 0.08
JUMP_BUFFER = 0.10

SLIDE_SPEED = 112.0
SLIDE_BLEED = 135.0
SLIDE_TIME = 0.34
SLIDE_COOLDOWN = 0.25

MAX_MANA = 100.0
# A full bar is five air jumps, or a blast plus two jumps.
FLAP_COST = MAX_MANA / 5.0
BLAST_COST = FLAP_COST * 3.0
# Mana only comes back on the ground: empty to full in this many seconds.
RECHARGE_TIME = 3.0
MANA_REGEN = MAX_MANA / RECHARGE_TIME
STUN_TIME = 0.4

GROUND_JUMP, FLAP, FLAP_FIZZLE, SLIDE, LANDED = "ground_jump", "flap", "flap_fizzle", "slide", "landed"


class Wizard:
    """``x, y`` is the midpoint of the feet."""

    def __init__(self, side, pos):
        self.side = side
        self.x, self.y = float(pos[0]), float(pos[1])
        self.vx = self.vy = 0.0
        self.facing = attack_dir(side)
        self.grounded = True
        self.diving = False
        self.spell = Blast(BLAST_COST)
        self.mana = MAX_MANA
        self.blast_cooldown = 0.0
        self.flap_cooldown = 0.0
        self.slide_time = 0.0
        self.slide_cooldown = 0.0
        self.stun = 0.0
        self.coyote = COYOTE_TIME
        self.jump_buffer = 0.0

    def sliding(self):
        return self.slide_time > 0.0

    def height(self):
        return SLIDE_HEIGHT if self.sliding() else WIZARD_HEIGHT

    def rect(self):
        half = WIZARD_WIDTH * 0.5
        return Rect(self.x - half, self.y, self.x + half, self.y + self.height())

    def center(self):
        return self.x, self.y + self.height() * 0.5

    def can_cast(self):
        return self.stun <= 0.0 and self.blast_cooldown <= 0.0 and self.mana >= self.spell.cost

    def apply_knockback(self, vx, vy):
        self.vx, self.vy = clamp_length(self.vx + vx, self.vy + vy, MAX_DIVE_SPEED)
        self.stun = max(self.stun, STUN_TIME)
        self.slide_time = 0.0
        self.grounded = False

    def step(self, inp, arena, dt):
        """Advances timers and movement one tick; returns (action, value) pairs."""
        actions = []
        self.blast_cooldown = max(0.0, self.blast_cooldown - dt)
        self.flap_cooldown = max(0.0, self.flap_cooldown - dt)
        self.slide_cooldown = max(0.0, self.slide_cooldown - dt)
        self.stun = max(0.0, self.stun - dt)
        if self.grounded:
            self.mana = min(MAX_MANA, self.mana + MANA_REGEN * dt)

        stunned = self.stun > 0.0
        cur = inp.current
        self.coyote = COYOTE_TIME if self.grounded else max(0.0, self.coyote - dt)
        if inp.jump_pressed() and not stunned:
            self.jump_buffer = JUMP_BUFFER
        else:
            self.jump_buffer = max(0.0, self.jump_buffer - dt)

        if self.sliding():
            self.slide_time = max(0.0, self.slide_time - dt)
            if self.slide_time == 0.0:
                self.slide_cooldown = SLIDE_COOLDOWN
        elif not stunned and abs(cur.move_x) > 0.2:
            self.facing = math.copysign(1.0, cur.move_x)

        if self.jump_buffer > 0.0 and not stunned:
            self._jump(cur, actions)

        move_x = 0.0 if stunned or self.sliding() else cur.move_x
        self._apply_horizontal(move_x, dt)

        self.diving = not stunned and not self.grounded and cur.down
        g, max_fall = (DIVE_GRAVITY, MAX_DIVE_SPEED) if self.diving else (GRAVITY, MAX_FALL_SPEED)
        # A knockback faster than the fall cap is allowed to bleed off, not snap.
        self.vy = max(self.vy - g * dt, -max(max_fall, -min(self.vy, 0.0)))

        impact = -self.vy
        was_grounded = self.grounded
        self._move_and_collide(arena, dt)
        if self.grounded and not was_grounded:
            actions.append((LANDED, impact))
        return actions

    def _jump(self, cur, actions):
        on_ground = self.grounded or self.coyote > 0.0
        if on_ground and cur.down and not self.sliding() and self.slide_cooldown == 0.0:
            if abs(cur.move_x) > 0.2:
                self.facing = math.copysign(1.0, cur.move_x)
            self.slide_time = SLIDE_TIME
            self.vx = self.facing * SLIDE_SPEED
            self.jump_buffer = 0.0
            actions.append((SLIDE, 0.0))
        elif on_ground:
            self.vy = JUMP_VELOCITY
            self.slide_time = 0.0
            self.grounded = False
            self.coyote = 0.0
            self.jump_buffer = 0.0
            actions.append((GROUND_JUMP, 0.0))
        elif self.flap_cooldown == 0.0 and self.mana < FLAP_COST:
            self.jump_buffer = 0.0
            actions.append((FLAP_FIZZLE, 0.0))
        elif self.flap_cooldown == 0.0:
            self.mana -= FLAP_COST
            if cur.down:
                self.vy = -DIVE_FLAP_VELOCITY
            else:
                self.vy = max(self.vy, 0.0) * 0.25 + FLAP_VELOCITY
            self.flap_cooldown = FLAP_COOLDOWN
            self.jump_buffer = 0.0
            actions.append((FLAP, cur.down))

    def nudge_x(self, dx, arena):
        """Shifts sideways without entering level geometry; used when shoved."""
        half = WIZARD_WIDTH * 0.5
        self.x += dx
        for r in _blockers(arena):
            if overlaps(self.rect(), r):
                self.x = r.x0 - half if dx > 0.0 else r.x1 + half
        self.x = arena.wrap_x(self.x)

    def _apply_horizontal(self, move_x, dt):
        if self.sliding():
            # Slides keep their burst and bleed a little speed so they end soft.
            self.vx = move_towards(self.vx, self.facing * WALK_SPEED, SLIDE_BLEED * dt)
        elif abs(move_x) > 0.05:
            accel = GROUND_ACCEL if self.grounded else AIR_ACCEL
            self.vx = move_towards(self.vx, move_x * WALK_SPEED, accel * dt)
        else:
            drag = GROUND_FRICTION if self.grounded else AIR_DRAG
            self.vx = move_towards(self.vx, 0.0, drag * dt)

    def _move_and_collide(self, arena, dt):
        half = WIZARD_WIDTH * 0.5
        self.x += self.vx * dt
        for r in _blockers(arena):
            if not overlaps(self.rect(), r):
                continue
            push_left = self.vx > 0.0 if self.vx != 0.0 else self.x < center(r)[0]
            self.x = r.x0 - half if push_left else r.x1 + half
            self.vx = 0.0
            self.slide_time = 0.0

        self.y += self.vy * dt
        self.grounded = False
        for r in _blockers(arena):
            if not overlaps(self.rect(), r):
                continue
            if self.vy <= 0.0:
                self.y = r.y1
                self.grounded = True
            else:
                self.y = r.y0 - self.height()
            self.vy = 0.0
        # Standing exactly on a surface does not overlap it, so probe below.
        if not self.grounded and self.vy <= 0.0:
            probe = Rect(self.x - half, self.y - 0.05, self.x + half, self.y)
            self.grounded = any(overlaps(probe, r) for r in _blockers(arena))
        self.x = arena.wrap_x(self.x)

    def is_finite(self):
        return all(math.isfinite(v) for v in (self.x, self.y, self.vx, self.vy, self.mana))


def _blockers(arena):
    return arena.solids + arena.grates
