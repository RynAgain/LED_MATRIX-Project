"""The animals: how they swim, feed, hide and react to each other."""

import math

from PIL import ImageDraw

from . import sprites
from .scene import HEIGHT, SAND_Y, WIDTH

SURFACE = 4
SEE_FOOD = 34.0
SEE_SHARK = 30.0


def clamp(v, low, high):
    return max(low, min(high, v))


def paste(image, sprite, cx, cy):
    image.paste(sprite, (round(cx - sprite.width / 2), round(cy - sprite.height / 2)), sprite)


class Fish:
    """One fish: beats its tail, glides, picks a new place to go, turns by swinging round."""

    TURN_SECONDS = 0.35

    def __init__(self, rng, species, speed, depth=1.0, home=None):
        self.rng, self.species, self.speed, self.depth, self.home = rng, species, speed, depth, home
        self.w, self.h = sprites.size(species)
        self.x = rng.uniform(self.w, WIDTH - self.w)
        self.y = rng.uniform(SURFACE + self.h, SAND_Y - self.h)
        if home:
            self.x, self.y = home[0] + rng.uniform(-6, 6), home[1] - 4
        self.side = rng.choice((-1, 1))
        self.facing = float(self.side)
        self.vx, self.vy = self.side * speed * 0.5, 0.0
        self.beat = rng.uniform(0, math.tau)
        self.effort = 0.5
        self.puff = 0.0
        self.scared = 0.0
        self.pick_goal()

    def pick_goal(self):
        rng = self.rng
        if self.home:
            self.goal = (self.home[0] + rng.uniform(-11, 11), self.home[1] - rng.uniform(1, 13))
        else:
            self.goal = (rng.uniform(4, WIDTH - 4), rng.uniform(SURFACE + 3, SAND_Y - 5))
        self.goal_time = rng.uniform(2.5, 6.0)

    def nose(self):
        return self.x + self.side * self.w * 0.4, self.y

    def update(self, dt, others, food, shark, shelter):
        rush = 1.0
        self.goal_time -= dt
        self.scared = max(0.0, self.scared - dt)
        if shark is not None and abs(shark.x - self.x) < SEE_SHARK:
            self.scared = 1.5
        target = self.goal
        if self.scared:
            rush = 2.6
            target = self.home or shelter
            if self.species == "puffer":
                target, rush = (self.x, self.y - 1), 0.4
        else:
            flake = self.nearest(food)
            if flake is not None:
                target, rush = (flake.x, flake.y), 1.9
                nx, ny = self.nose()
                if math.hypot(flake.x - nx, flake.y - ny) < 2.5 + self.h * 0.2:
                    flake.eaten = True
            elif self.goal_time <= 0 or math.hypot(target[0] - self.x, target[1] - self.y) < 4:
                self.pick_goal()
                target = self.goal
        self.puff = clamp(self.puff + (dt * 2.5 if self.scared and self.species == "puffer" else -dt * 0.6), 0, 1)

        dx, dy = target[0] - self.x, target[1] - self.y
        away = math.hypot(dx, dy) or 1.0
        pace = self.speed * rush * (0.72 + 0.28 * math.sin(self.beat * 0.23)) * min(1.0, away / 6)
        ax, ay = dx / away * pace - self.vx, dy / away * pace * 0.6 - self.vy
        for other in others:
            if other is not self:
                ox, oy = self.x - other.x, self.y - other.y
                gap = math.hypot(ox, oy * 1.4)
                room = (self.w + other.w) / 2 + 2
                if 0 < gap < room:
                    push = (room - gap) * 0.45
                    ax += ox / gap * push
                    ay += oy / gap * push
        grip = min(1.0, dt * (4.5 if rush > 1 else 2.0))
        self.vx += ax * grip
        self.vy += ay * grip
        self.x += self.vx * dt
        self.y += self.vy * dt
        half_w, half_h = self.w / 2, self.h / 2
        self.x = clamp(self.x, half_w, WIDTH - half_w)
        self.y = clamp(self.y, SURFACE + half_h, SAND_Y - half_h + 1)

        if self.vx * self.side < -0.9 and abs(self.facing) == 1:
            self.side = -self.side
        step = 2 * dt / self.TURN_SECONDS
        self.facing = clamp(self.facing + step * self.side, -1, 1)
        self.effort += (clamp(math.hypot(self.vx, self.vy) / self.speed, 0.35, 2.2) - self.effort) * min(1, dt * 5)
        self.beat += dt * (3 + 8 * self.effort)

    def nearest(self, food):
        best, best_gap = None, SEE_FOOD
        for flake in food:
            gap = math.hypot(flake.x - self.x, flake.y - self.y)
            if not flake.eaten and gap < best_gap:
                best, best_gap = flake, gap
        return best

    def draw(self, image, haze_color):
        name = "puffed" if self.puff > 0.4 else self.species
        full = sprites.size(name)[0]
        squeeze = round((1 + math.sin(self.beat)) * 0.8)
        width = max(3, round(full * abs(self.facing))) if abs(self.facing) < 1 else full
        haze = round((1 - self.depth) * 10)
        paste(image, sprites.frame(name, squeeze, width, self.facing < 0, haze, haze_color), self.x, self.y)


class School:
    """Neon tetras that move as one and burst apart when a shark comes through."""

    BODY, STRIPE, TAIL = (40, 210, 255), (150, 245, 255), (255, 50, 60)

    def __init__(self, rng, count=13):
        self.rng = rng
        self.x, self.y = rng.uniform(18, WIDTH - 18), rng.uniform(14, 34)
        self.angle = rng.choice((0.0, math.pi))
        self.fish = [[self.x + rng.uniform(-8, 8), self.y + rng.uniform(-5, 5), 0.0, 0.0, rng.uniform(0, 9)]
                     for _ in range(count)]
        self.slots = [(rng.uniform(-9, 9), rng.uniform(-5.5, 5.5)) for _ in range(count)]
        self.pick_goal()

    def pick_goal(self):
        self.goal = (self.rng.uniform(10, WIDTH - 10), self.rng.uniform(12, 40))
        self.goal_time = self.rng.uniform(3, 6)

    def update(self, dt, food, shark):
        self.goal_time -= dt
        scared = shark is not None and abs(shark.x - self.x) < SEE_SHARK
        if scared:
            self.goal = (clamp(self.x + math.copysign(26, self.x - shark.x), 9, WIDTH - 9), 13)
        elif self.goal_time <= 0 or math.hypot(self.goal[0] - self.x, self.goal[1] - self.y) < 4:
            self.pick_goal()
        near = [f for f in food if not f.eaten and math.hypot(f.x - self.x, f.y - self.y) < SEE_FOOD]
        gx, gy = (near[0].x, near[0].y) if near and not scared else self.goal
        away = math.hypot(gx - self.x, gy - self.y) or 1.0
        speed = 26 if scared else 17 if near else 11
        self.x += (gx - self.x) / away * min(speed, away * 2) * dt
        self.y += (gy - self.y) / away * min(speed, away * 2) * 0.6 * dt
        spread = 1.35 if scared else 0.75 if near else 1.0
        for fish, (sx, sy) in zip(self.fish, self.slots):
            fish[4] += dt
            tx = self.x + sx * spread + math.sin(fish[4] * 0.9) * 1.5
            ty = self.y + sy * spread + math.sin(fish[4] * 1.3 + sx) * 1.2
            grip = min(1.0, dt * 3.5)
            fish[2] += ((tx - fish[0]) * 2.2 - fish[2]) * grip
            fish[3] += ((ty - fish[1]) * 2.2 - fish[3]) * grip
            fish[0] = clamp(fish[0] + fish[2] * dt, 2, WIDTH - 3)
            fish[1] = clamp(fish[1] + fish[3] * dt, SURFACE + 1, SAND_Y - 3)
            for flake in near:
                if abs(flake.x - fish[0]) < 1.8 and abs(flake.y - fish[1]) < 1.8:
                    flake.eaten = True

    def heading(self):
        return 1 if self.goal[0] >= self.x else -1

    def draw(self, draw):
        ahead = self.heading()
        for x, y, vx, _, phase in self.fish:
            side = ahead if abs(vx) < 2.5 else 1 if vx > 0 else -1
            x, y = round(x), round(y)
            draw.point((x + side, y), fill=self.STRIPE)
            draw.point((x, y), fill=self.BODY)
            if math.sin(phase * 11) > -0.5:
                draw.point((x - side, y), fill=self.TAIL)


class Visitor:
    """Something large that swims through and leaves."""

    def __init__(self, rng, kind):
        self.kind = kind
        self.side = rng.choice((-1, 1))
        self.w = sprites.size("shark" if kind == "shark" else "turtle_up")[0]
        self.speed = 15.0 if kind == "shark" else 8.0
        self.x = -self.w / 2 if self.side > 0 else WIDTH + self.w / 2
        self.y0 = rng.uniform(20, 28) if kind == "shark" else rng.uniform(16, 32)
        self.y, self.t = self.y0, 0.0

    def update(self, dt):
        self.t += dt
        glide = 1.0 if self.kind == "shark" else 0.75 + 0.5 * max(0, math.sin(self.t * 2.4))
        self.x += self.side * self.speed * glide * dt
        self.y = self.y0 + math.sin(self.t * 0.8) * 2.5
        return -self.w <= self.x <= WIDTH + self.w

    def draw(self, image, haze_color):
        if self.kind == "shark":
            sprite = sprites.frame("shark", round((1 + math.sin(self.t * 5)) * 1.4), None, self.side < 0, 2, haze_color)
        else:
            name = "turtle_up" if math.sin(self.t * 2.4) > 0 else "turtle_down"
            sprite = sprites.frame(name, 0, None, self.side < 0, 0, haze_color)
        paste(image, sprite, self.x, self.y)


class Jelly:
    """Pulses upward, sinks, and glows after dark."""

    COLORS = ((255, 120, 220), (120, 200, 255), (190, 140, 255))

    def __init__(self, rng, x):
        self.x0, self.x, self.y = x, x, rng.uniform(16, 38)
        self.color = rng.choice(self.COLORS)
        self.t = rng.uniform(0, 9)

    def update(self, dt):
        self.t += dt
        push = max(0.0, math.sin(self.t * 2.2)) ** 2
        middle = 25 + 9 * math.sin(self.t * 0.11)
        self.y = clamp(self.y + (2.2 - 8.5 * push + (middle - self.y) * 0.12) * dt, 9, 40)
        self.x = self.x0 + math.sin(self.t * 0.23) * 7

    def draw(self, image, night):
        glow = 0.5 + 0.5 * night
        pulse = max(0.0, math.sin(self.t * 2.2 + 0.6))
        half = 4 - round(pulse)
        x, y = round(self.x), round(self.y)
        draw = ImageDraw.Draw(image, "RGBA")
        color = tuple(int(v * glow) for v in self.color)
        if night > 0.2:
            draw.ellipse([(x - 8, y - 7), (x + 8, y + 7)], fill=color + (int(20 * night),))
            draw.ellipse([(x - 6, y - 5), (x + 6, y + 5)], fill=color + (int(30 * night),))
        for i in range(-half + 1, half, 2):
            for r in range(1, 9 if i % 2 else 7):
                sway = math.sin(self.t * 2.2 - r * 0.55 + i) * r * 0.16
                draw.point((round(x + i + sway), y + 1 + r), fill=color + (max(40, 190 - r * 18),))
        draw.pieslice([(x - half, y - 4), (x + half, y + 4)], 180, 360, fill=color + (205,))
        draw.line([(x - half, y + 1), (x + half, y + 1)], fill=color + (150,))
        draw.line([(x - 1, y - 3), (x + 1, y - 3)], fill=(255, 255, 255, int(200 * glow)))


class Crab:
    """Walks sideways, stops to wave, and picks up food that reaches the sand."""

    def __init__(self, rng, floor_y):
        self.rng, self.floor_y = rng, floor_y
        self.x = rng.uniform(10, WIDTH - 10)
        self.goal, self.wait, self.t = self.x, 1.0, 0.0
        self.moving = False

    def update(self, dt, food):
        self.t += dt
        grounded = [f for f in food if f.landed and not f.eaten]
        if grounded:
            self.goal, self.wait = min((abs(f.x - self.x), f.x) for f in grounded)[1], 0.0
            for flake in grounded:
                if abs(flake.x - self.x) < 3:
                    flake.eaten = True
        self.wait = max(0.0, self.wait - dt)
        gap = self.goal - self.x
        self.moving = self.wait == 0 and abs(gap) > 0.8
        if self.moving:
            self.x = clamp(self.x + math.copysign(7 * dt, gap), 6, WIDTH - 7)
        elif self.wait == 0:
            self.wait = self.rng.uniform(1.5, 4)
            self.goal = self.rng.uniform(8, WIDTH - 8)

    def draw(self, image):
        stepping = math.sin(self.t * (16 if self.moving else 4)) > 0
        paste(image, sprites.frame("crab_a" if stepping else "crab_b"), self.x, self.floor_y(self.x) + 2)


class Seahorse:
    """Hovers by the kelp."""

    def __init__(self, rng, x):
        self.x0, self.x, self.y, self.t = x, x, 36.0, rng.uniform(0, 9)
        self.flip = x > WIDTH / 2

    def update(self, dt):
        self.t += dt
        self.x = self.x0 + math.sin(self.t * 0.31) * 3
        self.y = 36 + math.sin(self.t * 0.5) * 6 + math.sin(self.t * 1.9)

    def draw(self, image):
        paste(image, sprites.frame("seahorse", 0, None, self.flip), self.x, self.y)


class Flake:
    COLORS = ((255, 190, 80), (240, 120, 50), (255, 225, 130))
    LANDED_SECONDS = 8.0

    def __init__(self, rng, x):
        self.x, self.y, self.eaten, self.landed = x + rng.uniform(-8, 8), rng.uniform(0, 3), False, False
        self.fall, self.phase, self.color = rng.uniform(3.5, 6), rng.uniform(0, 9), rng.choice(self.COLORS)
        self.age = 0.0

    def update(self, dt, floor_y):
        if self.landed:
            self.age += dt
            return not self.eaten and self.age < self.LANDED_SECONDS
        self.phase += dt
        self.y += self.fall * dt
        self.x = clamp(self.x + math.sin(self.phase * 2.1) * 2.5 * dt, 2, WIDTH - 3)
        floor = floor_y(self.x)
        if self.y >= floor:
            self.y, self.landed = floor, True
        return not self.eaten


class Bubble:
    def __init__(self, rng, x, y, big=False):
        self.x0, self.x, self.y = x, x, y
        self.big, self.rise = big, rng.uniform(9, 14) + (3 if big else 0)
        self.phase = rng.uniform(0, 9)

    def update(self, dt):
        self.phase += dt
        self.y -= self.rise * dt
        self.x = self.x0 + math.sin(self.phase * 3.2) * 1.1
        return self.y > 2

    def draw(self, draw):
        x, y = round(self.x), round(self.y)
        if self.big:
            for dx, dy in ((0, -1), (-1, 0), (1, 0), (0, 1)):
                draw.point((x + dx, y + dy), fill=(110, 180, 225))
            draw.point((x, y - 1), fill=(235, 250, 255))
        else:
            draw.point((x, y), fill=(150, 210, 245))
