"""Album cover slideshow for the 64x64 panel.

Covers come from the iTunes Search API (no key needed) and are cached in
``logs/album_art_cache/``, so after the first run the show works offline.
A background loader works through ``config/album_art.json``'s search terms;
terms with no cover are skipped. Config keys: ``search_terms``,
``display_seconds``, ``transition`` (fade | slide | dissolve | flip | mix),
``transition_seconds``, ``shuffle``.
"""

import json
import logging
import math
import os
import random
import threading
import time

from PIL import Image, ImageDraw

from src.display._fonts import _draw_text, _text_width
from src.display._shared import should_stop
from src.display.album_art import covers
from src.display.album_art.transitions import MIX, TRANSITIONS, make

logger = logging.getLogger(__name__)

SIZE = covers.SIZE
FPS = 20
FRAME_DUR = 1.0 / FPS

CONFIG_PATH = os.path.join(covers.PROJECT_ROOT, "config", "album_art.json")
DEFAULTS = {
    "search_terms": ["dark side of the moon", "abbey road beatles", "thriller michael jackson"],
    "display_seconds": 10.0,
    "transition": MIX,
    "transition_seconds": 1.0,
    "shuffle": True,
}

RECORD_SPIN = 200.0  # degrees per second
LABEL_COLOR = (255, 153, 0)


def _number(value, default, lo, hi):
    try:
        return max(lo, min(hi, float(value)))
    except (TypeError, ValueError):
        return default


def _load_config(path=None):
    path = path or CONFIG_PATH
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError) as e:
        logger.warning("album_art: could not load %s (%s); using defaults", path, e)
        data = {}

    terms = [t.strip() for t in data.get("search_terms") or [] if isinstance(t, str) and t.strip()]
    transition = data.get("transition", DEFAULTS["transition"])
    if transition not in TRANSITIONS and transition != MIX:
        logger.warning("album_art: unknown transition %r; using %s", transition, MIX)
        transition = MIX
    return {
        "search_terms": terms or list(DEFAULTS["search_terms"]),
        "display_seconds": _number(data.get("display_seconds"), DEFAULTS["display_seconds"], 2.0, 600.0),
        "transition": transition,
        "transition_seconds": _number(
            data.get("transition_seconds"), DEFAULTS["transition_seconds"], 0.2, 5.0),
        "shuffle": bool(data.get("shuffle", DEFAULTS["shuffle"])),
    }


class Loader:
    """Fetches covers in order on a daemon thread; the show reads them as they land."""

    def __init__(self, terms, load=None):
        self._terms = list(terms)
        self._load = load or covers.load_cover
        self._covers = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="album_art_loader", daemon=True)
        self.done = False

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def join(self, timeout=None):
        self._thread.join(timeout)

    def _run(self):
        try:
            for term in self._terms:
                if self._stop.is_set():
                    break
                img = self._load(term)
                if img is not None:
                    with self._lock:
                        self._covers.append(img)
        finally:
            self.done = True

    def count(self):
        with self._lock:
            return len(self._covers)

    def get(self, index):
        with self._lock:
            return self._covers[index] if index < len(self._covers) else None


def record_frame(now, message):
    """A spinning record while covers load, or still with a message when none could."""
    img = Image.new("RGB", (SIZE, SIZE), (6, 6, 10))
    draw = ImageDraw.Draw(img)
    cx, cy, r = SIZE // 2, 27, 22
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(18, 18, 22))
    for groove in (19, 16, 13):
        draw.ellipse((cx - groove, cy - groove, cx + groove, cy + groove), outline=(30, 30, 36))
    angle = (now * RECORD_SPIN) % 360
    for start in (angle, angle + 180):
        draw.arc((cx - 20, cy - 20, cx + 20, cy + 20), start, start + 35, fill=(90, 90, 105))
    draw.ellipse((cx - 7, cy - 7, cx + 7, cy + 7), fill=LABEL_COLOR)
    dot = math.radians(angle)
    draw.point((cx + round(4 * math.cos(dot)), cy + round(4 * math.sin(dot))), fill=(120, 60, 0))
    draw.point((cx, cy), fill=(0, 0, 0))
    text, color = message
    _draw_text(draw, text, (SIZE - _text_width(text)) // 2, 54, color)
    return img


LOADING = ("LOADING", (90, 90, 110))
NO_ART = ("NO ART", (150, 50, 50))


class Slideshow:
    def __init__(self, loader, display_seconds, transition, transition_seconds, rng=None):
        self.loader = loader
        self.display_seconds = display_seconds
        self.transition = transition
        self.transition_seconds = transition_seconds
        self.rng = rng or random.Random()
        self.index = -1
        self.current = None
        self.since = 0.0
        self._mix = None
        self._mix_start = 0.0
        self._next = None

    def _next_index(self):
        count = self.loader.count()
        if self.index + 1 < count:
            return self.index + 1
        if self.loader.done and count > 1:
            return 0
        return None

    def frame(self, now):
        if self.current is None:
            first = self.loader.get(0)
            if first is None:
                return record_frame(now, NO_ART if self.loader.done else LOADING)
            self.current, self.index, self.since = first, 0, now

        if self._mix is not None:
            t = (now - self._mix_start) / self.transition_seconds
            if t < 1.0:
                return self._mix(t)
            self.current, self._mix, self.since = self._next, None, now

        if now - self.since >= self.display_seconds:
            index = self._next_index()
            if index is not None:
                self._next, self.index = self.loader.get(index), index
                self._mix = make(self.transition, self.current, self._next, self.rng)
                self._mix_start = now
                return self._mix(0.0)
        return self.current


def run(matrix, duration=60):
    start = time.time()
    config = _load_config()
    terms = config["search_terms"]
    if config["shuffle"]:
        random.shuffle(terms)
    loader = Loader(terms)
    loader.start()
    show = Slideshow(loader, config["display_seconds"], config["transition"],
                     config["transition_seconds"])
    try:
        while time.time() - start < duration and not should_stop():
            frame_start = time.monotonic()
            matrix.SetImage(show.frame(frame_start))
            left = FRAME_DUR - (time.monotonic() - frame_start)
            if left > 0:
                time.sleep(left)
    except Exception as e:  # noqa: BLE001 - one bad frame must not take down the carousel
        logger.error("album_art: display error: %s", e, exc_info=True)
    finally:
        loader.stop()
        try:
            matrix.Clear()
        except Exception:  # noqa: BLE001
            pass
