"""Rotating 3D shapes for the 64x64 LED matrix.

Shaded solids (or glowing wireframes) that morph into one another as a
cloud of particles. Shapes, timing, speed and style come from
config/wireframe.json.
"""

import json
import logging
import os
import time

from PIL import ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display._shared import should_stop

from . import render, shapes

logger = logging.getLogger(__name__)

FPS = 30
FRAME_INTERVAL = 1.0 / FPS
MORPH_SECONDS = 1.0
LABEL_SECONDS = 2.0
LABEL_FADE_IN = 0.25
LABEL_FADE_OUT = 0.6
LABEL_Y = 56
STYLES = ("solid", "wire")
INNER_TINT = (60, 230, 255)

CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    "config", "wireframe.json",
)

DEFAULTS = {
    "shapes": {key: True for key in shapes.ORDER},
    "seconds_per_shape": 10,
    "rotation_speed": 1.0,
    "style": "solid",
}


def load_config(path=CONFIG_PATH):
    try:
        with open(path, "r") as fh:
            cfg = json.load(fh)
    except Exception:
        logger.warning("Could not load wireframe config, using defaults")
        return dict(DEFAULTS)
    for key, value in DEFAULTS.items():
        cfg.setdefault(key, value)
    if cfg["style"] not in STYLES:
        cfg["style"] = DEFAULTS["style"]
    return cfg


def active_shapes(cfg):
    enabled = cfg.get("shapes", {})
    keys = [k for k in shapes.ORDER if enabled.get(k, True)]
    if not keys:
        logger.warning("No wireframe shapes enabled, using all")
        keys = list(shapes.ORDER)
    return [shapes.get(k) for k in keys]


class Show:
    """Pure frame generator: `frame(t)` renders the scene at *t* seconds."""

    def __init__(self, shape_list, seconds_per_shape=10, speed=1.0, style="solid"):
        self.shapes = shape_list
        self.period = max(float(seconds_per_shape), MORPH_SECONDS + 0.5)
        self.speed = speed
        self.style = style
        self._samples = {}
        self._pairs = {}

    def slot(self, t):
        index = int(t // self.period)
        return index, t - index * self.period

    def angles(self, t):
        s = self.speed * FPS * t
        return 0.03 * s, 0.05 * s, 0.02 * s

    def _points(self, shape, t):
        s = self.speed * t
        return render.transform(shape.points(0.7 * s, 0.45 * s), render.rotation(*self.angles(t)))

    def _samples_of(self, shape):
        if shape.key not in self._samples:
            self._samples[shape.key] = render.edge_samples(shape, shape.points())
        return self._samples[shape.key]

    def _pairing(self, a, b):
        key = (a.key, b.key)
        if key not in self._pairs:
            src = render.sample_points(self._samples_of(a), a.points())
            dst = render.sample_points(self._samples_of(b), b.points())
            self._pairs[key] = render.match(src, dst)
        return self._pairs[key]

    def _tint(self, shape, t):
        s = self.speed * t
        w = shape.depth4(0.7 * s, 0.45 * s)

        def tint(edge):
            k = max(0.0, min(1.0, (1.5 - (w[edge[0]] + w[edge[1]]) / 2) / 3))
            return tuple(int(a + (b - a) * k) for a, b in zip(shape.color, INNER_TINT))
        return tint

    def draw_shape(self, shape, t, brightness=1.0):
        points = self._points(shape, t)
        if shape.solid and self.style == "solid":
            return render.draw_solid(shape, points, brightness)
        tint = self._tint(shape, t) if shape.is_4d else None
        return render.draw_wire(shape, points, brightness, tint)

    def frame(self, t):
        index, local = self.slot(t)
        shape = self.shapes[index % len(self.shapes)]
        morphing = index > 0 and len(self.shapes) > 1 and local < MORPH_SECONDS
        if morphing:
            prev = self.shapes[(index - 1) % len(self.shapes)]
            image = self._morph(prev, shape, t, local / MORPH_SECONDS)
            label_t = -1.0
        else:
            image = self.draw_shape(shape, t)
            label_t = local - (MORPH_SECONDS if index > 0 and len(self.shapes) > 1 else 0.0)
        self._label(image, shape, label_t)
        return image

    def _morph(self, prev, shape, t, k):
        if k < 0.3:
            base = self.draw_shape(prev, t, 1 - k / 0.3)
        elif k > 0.7:
            base = self.draw_shape(shape, t, (k - 0.7) / 0.3)
        else:
            base = None
        src = render.sample_points(self._samples_of(prev), self._points(prev, t))
        dst_all = render.sample_points(self._samples_of(shape), self._points(shape, t))
        dst = [dst_all[j] for j in self._pairing(prev, shape)]
        return render.draw_morph(src, dst, prev.color, shape.color, k, base)

    @staticmethod
    def label_level(label_t):
        if label_t < 0 or label_t >= LABEL_SECONDS:
            return 0.0
        return min(1.0, label_t / LABEL_FADE_IN, (LABEL_SECONDS - label_t) / LABEL_FADE_OUT)

    def _label(self, image, shape, label_t):
        level = self.label_level(label_t)
        if level <= 0:
            return
        color = tuple(int((200 + ch) / 2 * level) for ch in shape.color)
        width = _text_width(shape.label, scale=1, spacing=1)
        _draw_text(ImageDraw.Draw(image), shape.label, max(0, (render.WIDTH - width) // 2),
                   LABEL_Y, color, scale=1, spacing=1)


def run(matrix, duration=60):
    """Run the rotating-shapes display."""
    cfg = load_config()
    show = Show(active_shapes(cfg), cfg["seconds_per_shape"], cfg["rotation_speed"], cfg["style"])
    start = time.time()
    try:
        while time.time() - start < duration:
            if should_stop():
                break
            frame_start = time.time()
            matrix.SetImage(show.frame(frame_start - start))
            sleep = FRAME_INTERVAL - (time.time() - frame_start)
            if sleep > 0:
                time.sleep(sleep)
    except Exception as e:
        logger.error("Error in wireframe: %s", e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:
            pass
