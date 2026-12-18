#!/usr/bin/env python3
"""
Boot screen animation for LED Matrix Project.

Displays a startup animation when the service first launches.
Shown once at boot before the main feature loop begins.

Design (~3 seconds total, any controller button skips):
  - Phase 1: diagonal R/G/B wipe -- a quick panel self-test
  - Phase 2: scattered pixels fly in to form "LED MATRIX"
  - Phase 3: a shimmer crosses the logo; the status line shows the running
    version (auto-bumping, from src.version) and PAD OK / NO PAD, and a
    ready bar pulses under the logo
"""

import math
import random
import time
import logging
from PIL import Image, ImageDraw
from src.display._fonts import _draw_text, _draw_tiny, _text_width, _tiny_width
from src.version import get_version

logger = logging.getLogger(__name__)

SIZE = 64
CENTER = SIZE // 2
FPS = 30
FRAME_DUR = 1.0 / FPS

# Color palette
BG = (0, 0, 0)
TEXT_COLOR_LED = (190, 195, 215)
TEXT_COLOR_MATRIX = (0, 180, 255)
VERSION_COLOR = (150, 150, 170)
PAD_OK_COLOR = (80, 220, 110)
NO_PAD_COLOR = (220, 90, 80)
READY_COLOR = (0, 220, 120)
WIPE_COLORS = [(255, 40, 40), (40, 255, 40), (60, 60, 255)]

PHASE_WIPE = 0.6
PHASE_FLY = 1.4
PHASE_STATUS = 1.0
TOTAL_DURATION = PHASE_WIPE + PHASE_FLY + PHASE_STATUS

# Layout
LED_TEXT = "LED"
LED_SCALE = 3
LED_Y = 9
MATRIX_TEXT = "MATRIX"
MATRIX_Y = 35
READY_Y = 46
STATUS_Y = 57

WIPE_BAND = 9
_DIAGONALS = 2 * (SIZE - 1)


def _blend_color(color, alpha):
    """Apply alpha (0.0-1.0) to an RGB color tuple against black background."""
    return tuple(int(c * alpha) for c in color)


def _ease_out_cubic(t):
    return 1 - (1 - t) ** 3


def _version_text():
    """Short version line for the boot screen, e.g. 'V1.1.18'."""
    ver = get_version()
    if len(ver) > 9:          # bare hash fallback etc.
        ver = ver[:9]
    return "V" + ver.upper()


def _pad_connected(controller):
    if controller is None:
        return False
    try:
        return bool(controller.is_connected())
    except Exception:  # noqa: BLE001 - status only, never break boot
        return False


def _logo_pixels():
    """``[(x, y, color)]`` for every lit pixel of the finished logo."""
    img = Image.new("RGB", (SIZE, SIZE), BG)
    draw = ImageDraw.Draw(img)
    led_w = _text_width(LED_TEXT, scale=LED_SCALE, spacing=2)
    _draw_text(draw, LED_TEXT, (SIZE - led_w) // 2, LED_Y, TEXT_COLOR_LED,
               scale=LED_SCALE, spacing=2)
    mw = _text_width(MATRIX_TEXT, scale=1, spacing=1)
    _draw_text(draw, MATRIX_TEXT, (SIZE - mw) // 2, MATRIX_Y, TEXT_COLOR_MATRIX,
               scale=1, spacing=1)
    px = img.load()
    return [(x, y, px[x, y]) for y in range(SIZE) for x in range(SIZE)
            if px[x, y] != BG]


def _make_particles(rng):
    """Each logo pixel gets a scattered start point and a left-to-right delay."""
    particles = []
    for x, y, color in _logo_pixels():
        sx = rng.uniform(0, SIZE - 1)
        sy = rng.uniform(0, SIZE - 1)
        delay = (x / SIZE) * 0.45 + rng.uniform(0.0, 0.15)
        particles.append((sx, sy, x, y, color, delay))
    return particles


def _draw_wipe_frame(img, progress):
    """Phase 1: R, G and B bands sweep the panel along the x+y diagonal."""
    draw = ImageDraw.Draw(img)
    head = progress * (_DIAGONALS + WIPE_BAND * 3)
    for i, color in enumerate(WIPE_COLORS):
        band_head = head - i * WIPE_BAND
        for off in range(WIPE_BAND):
            d = int(band_head) - off
            if 0 <= d <= _DIAGONALS:
                fade = 1.0 - off / WIPE_BAND
                draw.line([(d, 0), (0, d)] if d < SIZE else
                          [(SIZE - 1, d - SIZE + 1), (d - SIZE + 1, SIZE - 1)],
                          fill=_blend_color(color, fade * fade))


def _draw_fly_frame(img, progress, particles):
    """Phase 2: every logo pixel eases from its scattered start to its slot."""
    span = 0.4
    for sx, sy, tx, ty, color, delay in particles:
        t = max(0.0, min(1.0, (progress - delay) / span))
        e = _ease_out_cubic(t)
        x = int(round(sx + (tx - sx) * e))
        y = int(round(sy + (ty - sy) * e))
        if 0 <= x < SIZE and 0 <= y < SIZE:
            img.putpixel((x, y), _blend_color(color, 0.3 + 0.7 * t))


def _shimmer(color, x, y, pos):
    """Brighten a logo pixel near the moving diagonal highlight."""
    dist = abs((x + y) - pos)
    if dist >= 5:
        return color
    k = 1.0 - dist / 5
    return tuple(int(c + (255 - c) * k) for c in color)


def _draw_logo(img, particles, shimmer_pos=None):
    for _sx, _sy, x, y, color, _delay in particles:
        if shimmer_pos is not None:
            color = _shimmer(color, x, y, shimmer_pos)
        img.putpixel((x, y), color)


def _draw_status_frame(img, progress, particles, pad_ok):
    """Phase 3: shimmer the logo, show version + pad status, pulse ready."""
    shimmer_pos = -8 + progress * (_DIAGONALS + 16)
    _draw_logo(img, particles, shimmer_pos)
    draw = ImageDraw.Draw(img)

    grow = min(1.0, progress * 3.0)
    half = int(20 * _ease_out_cubic(grow))
    pulse = 0.55 + 0.45 * math.sin(progress * 4 * math.pi)
    if half > 0:
        draw.line([(CENTER - half, READY_Y), (CENTER + half - 1, READY_Y)],
                  fill=_blend_color(READY_COLOR, pulse))

    _draw_tiny(img, _version_text(), 2, STATUS_Y, VERSION_COLOR)
    pad = "PAD OK" if pad_ok else "NO PAD"
    _draw_tiny(img, pad, SIZE - 2 - _tiny_width(pad), STATUS_Y,
               PAD_OK_COLOR if pad_ok else NO_PAD_COLOR)


def render_frame(elapsed, particles, pad_ok, duration=TOTAL_DURATION):
    """The boot frame ``elapsed`` seconds into an animation of ``duration``."""
    scale = duration / TOTAL_DURATION
    p_wipe = PHASE_WIPE * scale
    p_fly = PHASE_FLY * scale
    p_status = PHASE_STATUS * scale
    img = Image.new("RGB", (SIZE, SIZE), BG)
    if elapsed < p_wipe:
        _draw_wipe_frame(img, elapsed / p_wipe)
    elif elapsed < p_wipe + p_fly:
        _draw_fly_frame(img, (elapsed - p_wipe) / p_fly, particles)
    else:
        progress = min(1.0, (elapsed - p_wipe - p_fly) / p_status)
        _draw_status_frame(img, progress, particles, pad_ok)
    return img


def _skip_pressed(controller):
    if controller is None:
        return False
    try:
        from src.input import EventType
        return any(e.type is EventType.PRESSED for e in controller.poll_events())
    except Exception:  # noqa: BLE001 - a flaky pad must not break boot
        return False


def show(matrix, duration=None, controller=None):
    """Display the boot screen animation on the LED matrix.

    Args:
        matrix: RGBMatrix instance (or simulator).
        duration: Override total duration in seconds. None uses default (~3s).
        controller: optional Controller; any button press skips the
            animation, and its connection state is shown on the status line.
    """
    if duration is None:
        duration = TOTAL_DURATION

    logger.info("Showing boot screen (%.1fs)", duration)
    particles = _make_particles(random.Random(1234))
    pad_ok = _pad_connected(controller)
    start = time.time()

    try:
        while True:
            frame_start = time.time()
            elapsed = frame_start - start
            if elapsed >= duration:
                break
            if _skip_pressed(controller):
                logger.info("Boot screen skipped")
                break

            matrix.SetImage(render_frame(elapsed, particles, pad_ok, duration))

            sleep_time = FRAME_DUR - (time.time() - frame_start)
            if sleep_time > 0:
                time.sleep(sleep_time)

    except Exception as e:
        logger.error("Boot screen error: %s", e, exc_info=True)
    finally:
        # Clear before handing off to main loop
        try:
            matrix.Clear()
        except Exception:
            pass

    logger.info("Boot screen complete")


def show_loading_ring(matrix, status_func, done_event):
    """Display an animated loading ring with status text.

    Runs until done_event is set. Calls status_func() each frame to get
    the current (line1, line2) text to display below the ring.

    Args:
        matrix: RGBMatrix instance.
        status_func: Callable returning (str, str) tuple for status text.
        done_event: threading.Event -- animation stops when set.
    """
    ring_radius = 14
    ring_cx, ring_cy = CENTER, 18
    arc_length = 1.8  # radians of visible arc (~100 degrees)
    spin_speed = 3.0  # radians per second

    frame_count = 0
    try:
        while not done_event.is_set():
            frame_start = time.time()
            angle = (time.time() * spin_speed) % (2 * math.pi)

            img = Image.new("RGB", (SIZE, SIZE), BG)
            draw = ImageDraw.Draw(img)

            # Draw ring track (dim)
            track_color = (20, 20, 40)
            for i in range(36):
                a = (2 * math.pi / 36) * i
                px = int(ring_cx + math.cos(a) * ring_radius)
                py = int(ring_cy + math.sin(a) * ring_radius)
                if 0 <= px < SIZE and 0 <= py < SIZE:
                    draw.point((px, py), fill=track_color)

            # Draw bright arc (spinning)
            arc_steps = 16
            for i in range(arc_steps):
                frac = i / arc_steps
                a = angle + frac * arc_length
                brightness = 1.0 - (frac * 0.7)  # head is brightest
                px = int(ring_cx + math.cos(a) * ring_radius)
                py = int(ring_cy + math.sin(a) * ring_radius)
                if 0 <= px < SIZE and 0 <= py < SIZE:
                    c = _blend_color((80, 180, 255), brightness)
                    draw.point((px, py), fill=c)
                    # Thicken the arc slightly
                    for dx, dy in [(1, 0), (0, 1)]:
                        nx, ny = px + dx, py + dy
                        if 0 <= nx < SIZE and 0 <= ny < SIZE:
                            draw.point((nx, ny), fill=_blend_color((40, 90, 128), brightness * 0.5))

            # Status text
            try:
                line1, line2 = status_func()
            except Exception:
                line1, line2 = "LOADING", ""

            w1 = _text_width(line1, scale=1, spacing=1)
            _draw_text(draw, line1, (SIZE - w1) // 2, 38,
                       (100, 180, 255), scale=1, spacing=1)

            if line2:
                w2 = _text_width(line2, scale=1, spacing=1)
                _draw_text(draw, line2, (SIZE - w2) // 2, 50,
                           (140, 140, 160), scale=1, spacing=1)

            matrix.SetImage(img)
            frame_count += 1

            elapsed = time.time() - frame_start
            sleep_time = FRAME_DUR - elapsed
            if sleep_time > 0:
                # Use event.wait() instead of time.sleep() so we can
                # exit immediately when done_event is set
                done_event.wait(sleep_time)

    except Exception as e:
        logger.error("Loading ring error: %s", e)
    finally:
        try:
            matrix.Clear()
        except Exception:
            pass
