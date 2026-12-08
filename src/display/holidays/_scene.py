"""Frame loop shared by the holiday scenes.

A scene has ``update()`` (advance one frame) and ``render()`` (return a
64x64 RGB image). Animation is counted in frames, so a slow panel plays a
scene more slowly instead of skipping steps; slot length uses the wall clock.
"""

import logging
import time

from src.display._shared import interruptible_sleep, should_stop

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 64, 64
FPS = 30
FRAME_INTERVAL = 1.0 / FPS


def play(matrix, scene, duration, name="holiday scene"):
    try:
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline and not should_stop():
            start = time.monotonic()
            scene.update()
            matrix.SetImage(scene.render())
            rest = FRAME_INTERVAL - (time.monotonic() - start)
            if rest > 0 and not interruptible_sleep(rest):
                break
    except Exception as e:
        logger.error("Error in %s: %s", name, e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:
            pass


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c1, c2, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


def scale(c, f):
    f = max(0.0, f)
    return tuple(min(255, int(v * f)) for v in c)


def smoothstep(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def sky(top, bottom, height=HEIGHT):
    """Vertical gradient image, one colour per row."""
    from PIL import Image
    img = Image.new("RGB", (1, height))
    for y in range(height):
        img.putpixel((0, y), mix(top, bottom, y / max(1, height - 1)))
    return img.resize((WIDTH, height))
