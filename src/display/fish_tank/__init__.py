"""Aquarium: a reef tank that follows the real time of day.

Fish wander, feed and hide; a shark or a turtle passes through; jellyfish
glow at night.
"""

import logging
import math
import random
import time
from datetime import datetime

from PIL import ImageDraw

from src.display._shared import should_stop

from . import scene, sprites
from .life import Bubble, Crab, Fish, Flake, Jelly, School, Seahorse, Visitor, paste
from .scene import HEIGHT, WIDTH

logger = logging.getLogger(__name__)

FPS = 30
FRAME_INTERVAL = 1.0 / FPS
MAX_STEP = 0.1
EVENTS = ("feed", "shark", "chest", "turtle")
CHEST_SECONDS = 4.5


class Tank:
    """`step(dt)` moves everything, `render()` returns the frame."""

    def __init__(self, rng=None, hour=None):
        self.rng = rng = rng or random.Random()
        self.hour = hour
        self.t = 0.0
        self.water = scene.Water(rng)
        self.side = rng.choice((-1, 1))
        self.reef = scene.Reef(rng, self.side)
        self._light_hour = None
        self._ridge_seed = rng.randrange(1 << 30)
        self._refresh_light()

        open_side = -self.side
        self.anemone_x = 32 + open_side * 6
        self.chest_x = 32 + open_side * 19
        floor = self.water.floor_y
        self.anemone = scene.Anemone(self.anemone_x, floor(self.anemone_x))
        self.kelp = [scene.Kelp(rng, 32 + open_side * dx, h, floor(32 + open_side * dx))
                     for dx, h in ((29, 34), (25, 24), (12, 15))]
        self.grass = [scene.Grass(rng, x) for x in rng.sample((5, 20, 44, 59), 2)]

        home = (self.anemone_x, floor(self.anemone_x) - 5)
        self.fish = [Fish(rng, "clown", 9, home=home), Fish(rng, "clown", 8, home=home),
                     Fish(rng, "blue_tang", 10), Fish(rng, "yellow_tang", 8, depth=0.9),
                     Fish(rng, "idol", 6), Fish(rng, "puffer", 5)]
        self.far_fish = [Fish(rng, "gramma", 8, depth=0.7)]
        self.school = School(rng)
        self.jellies = [Jelly(rng, x) for x in (18, 46)] if self.light.night > 0.5 else []
        self.crab = Crab(rng, floor)
        self.seahorse = Seahorse(rng, 32 + open_side * 23)
        self.visitor = None
        self.food, self.bubbles = [], []
        self.chest_open = 0.0
        self.events = []
        self.next_event = 4.0

    def _refresh_light(self):
        now = datetime.now()
        hour = now.hour + now.minute / 60 if self.hour is None else self.hour
        if hour != self._light_hour:
            self._light_hour = hour
            self.light = scene.Light(hour)
            self.ridge = scene.far_ridge(random.Random(self._ridge_seed), self.light)

    @property
    def shark(self):
        return self.visitor if self.visitor is not None and self.visitor.kind == "shark" else None

    def trigger(self, event):
        if event == "feed":
            x = self.rng.uniform(14, WIDTH - 14)
            self.food += [Flake(self.rng, x) for _ in range(12)]
        elif event == "chest":
            self.chest_open = CHEST_SECONDS
        else:
            self.visitor = Visitor(self.rng, event)

    def _next_event(self):
        if not self.events:
            self.events = list(EVENTS)
            self.rng.shuffle(self.events)
        self.trigger(self.events.pop())
        self.next_event = self.rng.uniform(9, 14)

    def step(self, dt):
        self.t += dt
        rng = self.rng
        if self.visitor is None:
            self.next_event -= dt
            if self.next_event <= 0:
                self._next_event()
        elif not self.visitor.update(dt):
            self.visitor = None

        floor = self.water.floor_y
        self.food = [f for f in self.food if f.update(dt, floor)]
        shelter = (self.reef.center - self.side * 4, 44)
        everyone = self.fish + self.far_fish
        for fish in everyone:
            fish.update(dt, everyone, self.food, self.shark, shelter)
        self.school.update(dt, self.food, self.shark)
        self.crab.update(dt, self.food)
        self.seahorse.update(dt)
        for jelly in self.jellies:
            jelly.update(dt)

        self.chest_open = max(0.0, self.chest_open - dt)
        if self.chest_open and rng.random() < dt * 9:
            self.bubbles.append(Bubble(rng, self.chest_x + rng.uniform(-3, 3), floor(self.chest_x) - 5,
                                       rng.random() < 0.4))
        if rng.random() < dt * 0.9:
            self.bubbles.append(Bubble(rng, self.reef.center + self.side * 5, 40))
        if rng.random() < dt * 0.35:
            x, y = rng.choice(self.fish).nose()
            self.bubbles.append(Bubble(rng, x, y - 1))
        self.bubbles = [b for b in self.bubbles if b.update(dt)]

    def render(self):
        self._refresh_light()
        light, t = self.light, self.t
        haze = light.haze
        water = self.water.draw(t, light)
        image = water.copy()
        image.paste(self.ridge, (0, 0), self.ridge)
        image.paste(water, (0, 0), self.water.sand_mask)

        for fish in self.far_fish:
            fish.draw(image, haze)
        if self.shark:
            self.visitor.draw(image, haze)
        draw = ImageDraw.Draw(image)
        for kelp in self.kelp:
            kelp.draw(draw, t)
        self.reef.draw_fan(draw, t)
        image.paste(self.reef.image, (0, 0), self.reef.image)
        chest = "chest_open" if self.chest_open else "chest_shut"
        chest_floor = self.water.floor_y(self.chest_x) + 2
        paste(image, sprites.frame(chest), self.chest_x, chest_floor - sprites.size(chest)[1] / 2)
        self.seahorse.draw(image)
        if self.visitor is not None and not self.shark:
            self.visitor.draw(image, haze)
        for fish in sorted(self.fish, key=lambda f: f.home is not None):
            fish.draw(image, haze)
        self.anemone.draw(draw, t)
        self.crab.draw(image)
        for tuft in self.grass:
            tuft.draw(draw, t)
        for flake in self.food:
            draw.point((round(flake.x), round(flake.y)), fill=flake.color)
        if light.tint != (1.0, 1.0, 1.0):
            image = image.point(light.lut)
            draw = ImageDraw.Draw(image)
        self.school.draw(draw)
        for jelly in self.jellies:
            jelly.draw(image, light.night)
        for bubble in self.bubbles:
            bubble.draw(draw)
        if light.night > 0.3:
            self._plankton(draw, t, light.night)
        return image

    @staticmethod
    def _plankton(draw, t, night):
        for i in range(16):
            twinkle = math.sin(t * (0.7 + i * 0.09) + i * 2.4)
            if twinkle > 0.45:
                x = (i * 23 + 5 * math.sin(t * 0.13 + i)) % WIDTH
                y = 6 + (i * 17 + t * 0.8) % 44
                level = (twinkle - 0.45) / 0.55 * night
                draw.point((round(x) % WIDTH, round(y)), fill=(int(70 * level), int(230 * level), int(210 * level)))


def run(matrix, duration=60):
    """Run the aquarium for `duration` seconds."""
    tank = Tank()
    start = last = time.time()
    try:
        while time.time() - start < duration:
            if should_stop():
                break
            now = time.time()
            tank.step(min(MAX_STEP, now - last))
            last = now
            matrix.SetImage(tank.render())
            sleep = FRAME_INTERVAL - (time.time() - now)
            if sleep > 0:
                time.sleep(sleep)
    except Exception as e:
        logger.error("Error in fish tank: %s", e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:
            pass
