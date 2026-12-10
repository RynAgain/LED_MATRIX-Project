"""Match simulation. Advance only with :meth:`World.step` at ``TIMESTEP``."""

import math

from .arena import SIDES, Arena, other
from .ball import BALL_RADIUS, Ball
from .bubble import (BUBBLE_KICK, HARD_MIN_SPEED, HARD_RESTITUTION, HARDEN_DELAY,
                     MAX_BUBBLES_PER_SIDE, Bubble)
from .events import Event
from .inputs import Input, InputState
from .vec import center, closest_point, normalized, overlaps
from .wizard import (FLAP, FLAP_FIZZLE, GROUND_JUMP, JUMP_VELOCITY, LANDED, SLIDE,
                     WIZARD_HEIGHT, WIZARD_WIDTH, Wizard)

TICK_RATE = 120
TIMESTEP = 1.0 / TICK_RATE
WIN_SCORE = 3
COUNTDOWN = 3.0
GOAL_PAUSE = 1.6

# Horizontal reach for a ground jump to carry the ball up with it.
LIFT_REACH = WIZARD_WIDTH * 0.5 + BALL_RADIUS + 1.4
LIFT_SPEED = JUMP_VELOCITY * 1.08
BODY_KICK_MIN = 28.0
SLIDE_KICK = (86.0, 62.0)
BUMP_PUSH = 39.0
BUMP_CLOSING = 15.0
BOUNCE_EVENT_IMPACT = 16.0
BUBBLE_OFFSET = 3.0

COUNTDOWN_PHASE, PLAYING, SCORED, OVER = "countdown", "playing", "scored", "over"


class World:
    def __init__(self, arena=None):
        self.arena = arena or Arena()
        self.score = [0, 0]
        self.tick = 0
        self.inputs = [InputState(), InputState()]
        self.next_bubble = 0
        self.scorer = self.winner = None
        self._reset_point()

    def _reset_point(self):
        self.wizards = [Wizard(s, self.arena.spawns[s]) for s in SIDES]
        self.ball = Ball(*self.arena.ball_spawn)
        self.bubbles = []
        self.held = [None, None]
        self.point_time = 0.0
        self.phase = COUNTDOWN_PHASE
        self.remaining = COUNTDOWN

    def sudden_death(self):
        return self.score == [WIN_SCORE - 1, WIN_SCORE - 1]

    def step(self, inputs):
        dt = TIMESTEP
        self.tick += 1
        for state, inp in zip(self.inputs, inputs):
            state.update(inp)
        events = []
        if self.phase == COUNTDOWN_PHASE:
            nxt = self.remaining - dt
            if math.ceil(nxt) < math.ceil(self.remaining) and nxt > 0.0:
                events.append(Event("countdown", value=math.ceil(nxt)))
            if nxt <= 0.0:
                self.phase = PLAYING
                events.append(Event("kickoff"))
            else:
                self.remaining = nxt
        elif self.phase == PLAYING:
            self._play(dt, events)
        elif self.phase == SCORED:
            self._coast(dt)
            self.remaining -= dt
            if self.remaining > 0.0:
                pass
            elif self.score[self.scorer] >= WIN_SCORE:
                self.phase, self.winner = OVER, self.scorer
                events.append(Event("match_over", self.scorer))
            else:
                self._reset_point()
                if self.sudden_death():
                    events.append(Event("sudden_death"))
        else:
            self._coast(dt)
        return events

    def _coast(self, dt):
        """Wizards keep moving after a goal so celebrations play out."""
        idle = InputState()
        for w in self.wizards:
            w.step(idle, self.arena, dt)

    def _play(self, dt, events):
        self.point_time += dt
        for side in SIDES:
            self._step_wizard(side, dt, events)
        self._update_bubbles(dt, events)
        self._bump_wizards(events)
        self._step_ball(dt, events)

    def _step_wizard(self, side, dt, events):
        inp = self.inputs[side]
        w = self.wizards[side]
        for action, value in w.step(inp, self.arena, dt):
            if action == GROUND_JUMP:
                if self._can_lift(w):
                    self.ball.vx, self.ball.vy = w.vx, LIFT_SPEED
                    self.ball.last_touch = side
                    events.append(Event("lift", side, w.x, w.y))
                else:
                    events.append(Event("jump", side, w.x, w.y))
            elif action == FLAP:
                cx, cy = w.center()
                y = cy - BUBBLE_OFFSET if not value else cy + BUBBLE_OFFSET
                events.append(Event("flap", side, cx, y, down=value))
                self._spawn_bubble(side, cx, y, value, events)
            elif action == FLAP_FIZZLE:
                events.append(Event("flap_fizzle", side, w.x, w.y))
            elif action == SLIDE:
                events.append(Event("slide", side, w.x, w.y))
            elif action == LANDED:
                events.append(Event("land", side, w.x, w.y, value=value))

        if inp.blast_pressed():
            foe = self.wizards[other(side)]
            if w.can_cast():
                w.mana -= w.spell.cost
                w.blast_cooldown = w.spell.cooldown
                w.spell.cast(w, foe, self.ball, events)
            else:
                events.append(Event("blast_fizzle", side, *w.center()))

    def _can_lift(self, w):
        dx = abs(self.ball.x - w.x)
        bottom = self.ball.y - BALL_RADIUS
        return dx < LIFT_REACH and w.y - 2.0 < bottom < w.y + WIZARD_HEIGHT

    def _spawn_bubble(self, side, x, y, down, events):
        owned = [b for b in self.bubbles if b.owner == side]
        if len(owned) >= MAX_BUBBLES_PER_SIDE:
            oldest = owned[0]
            self.bubbles.remove(oldest)
            events.append(Event("bubble_pop", side, oldest.x, oldest.y))
        self.bubbles.append(Bubble(self.next_bubble, side, x, y, down))
        self.held[side] = self.next_bubble
        self.next_bubble += 1

    def _update_bubbles(self, dt, events):
        for side in SIDES:
            bid = self.held[side]
            if bid is None:
                continue
            b = next((b for b in self.bubbles if b.id == bid), None)
            if b is None:
                self.held[side] = None
            elif not self.inputs[side].current.jump:
                self.held[side] = None
                if b.hard:
                    self.bubbles.remove(b)
                    events.append(Event("bubble_pop", side, b.x, b.y))
            elif not b.hard and b.age >= HARDEN_DELAY:
                b.hard = True
                events.append(Event("bubble_harden", side, b.x, b.y))

        for b in self.bubbles:
            b.age += dt
        for b in [b for b in self.bubbles if b.expired()]:
            self._remove_bubble(b)
            events.append(Event("bubble_pop", b.owner, b.x, b.y))

    def _remove_bubble(self, b):
        self.bubbles.remove(b)
        if self.held[b.owner] == b.id:
            self.held[b.owner] = None

    def _bump_wizards(self, events):
        a, b = self.wizards
        if not overlaps(a.rect(), b.rect()):
            return
        d = -1.0 if a.x <= b.x else 1.0
        overlap = WIZARD_WIDTH - abs(a.x - b.x)
        a.nudge_x(d * overlap * 0.5, self.arena)
        b.nudge_x(-d * overlap * 0.5, self.arena)
        if (b.vx - a.vx) * d > BUMP_CLOSING:
            avg = (a.vx + b.vx) * 0.5
            a.vx, b.vx = avg + d * BUMP_PUSH, avg - d * BUMP_PUSH
            (ax, ay), (bx, by) = a.center(), b.center()
            events.append(Event("bump", None, (ax + bx) * 0.5, (ay + by) * 0.5))

    def _step_ball(self, dt, events):
        ball = self.ball
        n = ball.substeps(dt)
        sub = dt / n
        for _ in range(n):
            before_x = ball.x
            for cx, cy, impact in ball.integrate(self.arena, sub):
                if impact > BOUNCE_EVENT_IMPACT:
                    events.append(Event("bounce", None, cx, cy, value=impact))
            if abs(ball.x - before_x) > self.arena.width * 0.5:
                events.append(Event("wrap", None, ball.x, ball.y))
            self._ball_vs_bubbles(events)
            self._ball_vs_wizards(events)
            ball.resolve_solids(self.arena, 0.0)
            defender = self.arena.goal_at(ball.x, ball.y)
            if defender is not None:
                scorer = other(defender)
                self.score[scorer] += 1
                events.append(Event("goal", scorer, ball.x, ball.y,
                                    own_goal=ball.last_touch == defender))
                self.phase, self.scorer, self.remaining = SCORED, scorer, GOAL_PAUSE
                return

    def _ball_vs_bubbles(self, events):
        ball = self.ball
        for b in list(self.bubbles):
            dx, dy = ball.x - b.x, ball.y - b.y
            reach = b.radius() + BALL_RADIUS
            if dx * dx + dy * dy >= reach * reach:
                continue
            nx, ny = normalized(dx, dy) or (0.0, 1.0)
            ball.x, ball.y = b.x + nx * reach, b.y + ny * reach
            ball.last_touch = b.owner
            if b.hard:
                vn = ball.vx * nx + ball.vy * ny
                if vn < 0.0:
                    ball.vx -= nx * vn * (1.0 + HARD_RESTITUTION)
                    ball.vy -= ny * vn * (1.0 + HARD_RESTITUTION)
                if ball.speed() < HARD_MIN_SPEED:
                    ball.vx, ball.vy = nx * HARD_MIN_SPEED, ny * HARD_MIN_SPEED
                events.append(Event("bubble_hit", b.owner, b.x, b.y, hard=True, down=b.down))
            else:
                kx, ky = (normalized(nx, ny - 1.4) or (0.0, -1.0)) if b.down else (nx, ny)
                ball.vx, ball.vy = kx * BUBBLE_KICK, ky * BUBBLE_KICK
                events.append(Event("bubble_hit", b.owner, b.x, b.y, down=b.down))
                events.append(Event("bubble_pop", b.owner, b.x, b.y))
                self._remove_bubble(b)

    def _ball_vs_wizards(self, events):
        ball = self.ball
        for w in self.wizards:
            r = w.rect()
            cx, cy = closest_point(r, ball.x, ball.y)
            dx, dy = ball.x - cx, ball.y - cy
            if dx * dx + dy * dy >= BALL_RADIUS * BALL_RADIUS:
                continue
            n = normalized(dx, dy)
            if n is None:
                n = (0.0, 1.0) if ball.y > center(r)[1] else (w.facing, 0.0)
            nx, ny = n
            ball.x, ball.y = cx + nx * BALL_RADIUS, cy + ny * BALL_RADIUS
            rvx, rvy = ball.vx - w.vx, ball.vy - w.vy
            vn = rvx * nx + rvy * ny
            if w.sliding():
                ball.vx, ball.vy = w.facing * SLIDE_KICK[0], SLIDE_KICK[1]
            elif vn < 0.0:
                vx = rvx - nx * vn * 1.6 + w.vx
                vy = rvy - ny * vn * 1.6 + w.vy
                out = vx * nx + vy * ny
                if out < BODY_KICK_MIN:
                    vx += nx * (BODY_KICK_MIN - out)
                    vy += ny * (BODY_KICK_MIN - out)
                ball.vx, ball.vy = vx, vy
            else:
                continue
            ball.last_touch = w.side
            events.append(Event("touch", w.side, cx, cy, value=ball.speed()))

    def is_finite(self):
        return self.ball.is_finite() and all(w.is_finite() for w in self.wizards)


IDLE = (Input(), Input())
