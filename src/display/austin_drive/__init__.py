"""A self-driving car tours downtown Austin (I-35 to Lamar, the river to the Capitol).

Map data (c) OpenStreetMap contributors, ODbL 1.0.
"""

import logging
import time
from datetime import datetime

from src.display._shared import should_stop, show_banner

from . import world as world_mod
from .render import Camera, Renderer
from .sim import Traffic

logger = logging.getLogger(__name__)

FPS = 24
FRAME_INTERVAL = 1.0 / FPS
OVERVIEW_SECONDS = 3.5


def local_hour(now=None):
    now = now or datetime.now()
    return now.hour + now.minute / 60.0


def is_weekend(now=None):
    return (now or datetime.now()).weekday() >= 5


class Drive:
    """Steps the traffic sim and renders frames; overview map after each new plan."""

    def __init__(self, world=None, seed=None, hour=None):
        self.world = world or world_mod.load()
        self.hour = hour
        self.traffic = Traffic(self.world, seed=seed, hour=self._hour(), weekend=is_weekend())
        self.renderer = Renderer(self.world)
        x, y, h = self.traffic.ego.pose()
        self.camera = Camera(x, y, h)
        self.overview_until = OVERVIEW_SECONDS
        self._starting = True
        self._trips = self.traffic.trips

    def _hour(self):
        return self.hour if self.hour is not None else local_hour()

    def step(self, dt):
        traffic = self.traffic
        traffic.set_hour(self._hour(), is_weekend())
        if traffic.t >= self.overview_until:
            if self._starting:
                self._starting = False
                traffic.start_trip()
            traffic.step(dt)
        else:
            traffic.t += dt
            self._starting = True
        if traffic.trips != self._trips:
            self._trips = traffic.trips
            self.overview_until = traffic.t + OVERVIEW_SECONDS + 3.0
        x, y, h = traffic.ego.pose()
        self.camera.update(x, y, h, dt)

    def frame(self):
        hour = self._hour()
        traffic = self.traffic
        if self.overview_until - OVERVIEW_SECONDS <= traffic.t < self.overview_until:
            return self.renderer.overview(traffic, hour)
        return self.renderer.render(traffic, self.camera, hour)


def run(matrix, duration=60):
    """Run the Austin self-driving demo."""
    start = time.time()
    try:
        show_banner(matrix, ["AUSTIN", "FSD", "MAP:OSM"], hold=1.2)
        drive = Drive()
        last = time.time()
        while time.time() - start < duration:
            if should_stop():
                break
            now = time.time()
            drive.step(now - last)
            last = now
            matrix.SetImage(drive.frame())
            sleep = FRAME_INTERVAL - (time.time() - now)
            if sleep > 0:
                time.sleep(sleep)
    except Exception as e:
        logger.error("Error in austin_drive: %s", e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:
            pass
