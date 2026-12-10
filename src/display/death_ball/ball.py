import math

from .vec import clamp_length, closest_point, normalized

BALL_RADIUS = 1.8
BALL_GRAVITY = 190.0
BALL_RESTITUTION = 0.78
BALL_MAX_SPEED = 260.0
BALL_AIR_DRAG = 0.15
BALL_ROLL_FRICTION = 90.0
# Below this normal speed a floor contact counts as resting, not bouncing.
BALL_REST_SPEED = 9.0


class Ball:
    def __init__(self, x, y):
        self.x, self.y = float(x), float(y)
        self.vx = self.vy = 0.0
        # Last side to touch the ball, for own-goal calls.
        self.last_touch = None

    def speed(self):
        return math.hypot(self.vx, self.vy)

    def substeps(self, dt):
        """Keeps per-step travel under half a radius."""
        travel = self.speed() * dt
        return max(1, min(16, math.ceil(travel / (BALL_RADIUS * 0.5))))

    def integrate(self, arena, dt):
        """One substep against level solids; returns rebounds as (x, y, impact)."""
        self.vy -= BALL_GRAVITY * dt
        drag = 1.0 - BALL_AIR_DRAG * dt
        self.vx, self.vy = clamp_length(self.vx * drag, self.vy * drag, BALL_MAX_SPEED)
        self.x += self.vx * dt
        self.y += self.vy * dt
        return self.resolve_solids(arena, dt)

    def resolve_solids(self, arena, dt):
        """Pushes the ball out of geometry; also used after bubbles or wizards shove it."""
        contacts = []
        for r in arena.solids:
            c = self._resolve_rect(r, dt)
            if c:
                contacts.append(c)
        self.x = arena.wrap_x(self.x)
        return contacts

    def _resolve_rect(self, r, dt):
        cx, cy = closest_point(r, self.x, self.y)
        dx, dy = self.x - cx, self.y - cy
        dist_sq = dx * dx + dy * dy
        if dist_sq >= BALL_RADIUS * BALL_RADIUS:
            return None
        n = normalized(dx, dy)
        if n:
            (nx, ny), depth = n, BALL_RADIUS - math.sqrt(dist_sq)
        else:
            nx, ny, depth = _inside_normal(r, self.x, self.y)
        self.x += nx * depth
        self.y += ny * depth

        vn = self.vx * nx + self.vy * ny
        if vn >= 0.0:
            return None
        impact = -vn
        bounce = 1.0 if impact < BALL_REST_SPEED else 1.0 + BALL_RESTITUTION
        self.vx -= nx * vn * bounce
        self.vy -= ny * vn * bounce
        if ny > 0.7:
            slowed = max(0.0, abs(self.vx) - BALL_ROLL_FRICTION * dt)
            self.vx = math.copysign(slowed, self.vx)
        return cx, cy, impact

    def is_finite(self):
        return all(math.isfinite(v) for v in (self.x, self.y, self.vx, self.vy))


def _inside_normal(r, x, y):
    """Exit normal and depth for a centre that ended up inside a rectangle."""
    nx, ny, d = min(((-1.0, 0.0, x - r.x0), (1.0, 0.0, r.x1 - x),
                     (0.0, -1.0, y - r.y0), (0.0, 1.0, r.y1 - y)), key=lambda c: c[2])
    return nx, ny, d + BALL_RADIUS
