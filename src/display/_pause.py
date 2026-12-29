"""In-game pause overlay shared by every playable game.

Games call :func:`game_should_exit` once per frame after ``poll_events()``.
START opens the overlay (RESUME / RESTART / QUIT) over the game's last frame;
START+SELECT, or holding START, still quits straight away. RESTART asks the
app to launch the same game again once ``run()`` returns.
"""

import threading
import time

from PIL import Image, ImageDraw

from src.display._fonts import _draw_text, _draw_tiny, _text_width, _tiny_width
from src.display._shared import should_stop

OPTIONS = ("RESUME", "RESTART", "QUIT")
FPS = 30
DIM = 0.25
PANEL = (6, 8, 18)
PANEL_EDGE = (60, 90, 160)
TITLE = (120, 200, 255)
TEXT = (150, 150, 165)
SELECTED_BG = (30, 70, 140)
SELECTED_TEXT = (255, 255, 255)

_restart = threading.Event()
_state = {"latched": False, "paused_total": 0.0, "exit_reason": None}


class FrameMemo:
    """Wraps a matrix and remembers the last image a game pushed, for the overlay backdrop."""

    def __init__(self, matrix):
        self._matrix = matrix
        self.last_image = None

    def SetImage(self, image, *args, **kwargs):
        self.last_image = image
        return self._matrix.SetImage(image, *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._matrix, name)


def request_restart():
    _restart.set()


def take_restart():
    """True once after a RESTART was chosen."""
    if _restart.is_set():
        _restart.clear()
        return True
    return False


def paused_seconds():
    """Total time spent paused so far; games timing on the wall clock subtract it."""
    return _state["paused_total"]


def _pressed(controller, button):
    try:
        return bool(controller.is_pressed(button))
    except Exception:  # noqa: BLE001 - a flaky controller must never crash a game
        return False


def _quitting(controller):
    from src.input.controller import START_HOLD_QUIT_SECONDS, Button

    if _pressed(controller, Button.START) and _pressed(controller, Button.SELECT):
        return _exit("START+SELECT")
    try:
        if controller.start_hold_seconds() >= START_HOLD_QUIT_SECONDS:
            return _exit("START held %.1fs" % START_HOLD_QUIT_SECONDS)
    except Exception:  # noqa: BLE001
        pass
    try:
        return controller.is_quitting() is True and _exit("window closed")
    except Exception:  # noqa: BLE001
        return False


def _exit(reason):
    _state["exit_reason"] = reason
    return True


def take_exit_reason():
    """Why the last game_should_exit() said to quit, once, or None."""
    reason, _state["exit_reason"] = _state["exit_reason"], None
    return reason


def game_should_exit(matrix, controller):
    """True when the game's ``run()`` should return now (quit or restart)."""
    from src.input.controller import Button

    if should_stop():
        return _exit("stop requested")
    start = _pressed(controller, Button.START)
    if _state["latched"]:
        if start:
            return _quitting(controller)
        _state["latched"] = False
    if _quitting(controller):
        return True
    if not start:
        return False
    began = time.monotonic()
    try:
        choice = _pause_loop(matrix, controller)
    finally:
        _state["paused_total"] += time.monotonic() - began
        _state["latched"] = True
    if choice == "RESTART":
        request_restart()
    return choice != "RESUME" and _exit("pause menu " + choice)


def _pause_loop(matrix, controller):
    from src.input.controller import Button, EventType

    backdrop = _backdrop(matrix)
    selected = 0
    while True:
        if should_stop():
            return "QUIT"
        frame_start = time.monotonic()
        events = controller.poll_events() or []
        if _quitting(controller):
            return "QUIT"
        for ev in events:
            if ev.type not in (EventType.PRESSED, EventType.REPEAT):
                continue
            if ev.button is Button.UP:
                selected = (selected - 1) % len(OPTIONS)
            elif ev.button is Button.DOWN:
                selected = (selected + 1) % len(OPTIONS)
            elif ev.type is EventType.PRESSED and ev.button is Button.A:
                return OPTIONS[selected]
            elif ev.type is EventType.PRESSED and ev.button in (Button.B, Button.START):
                return "RESUME"
        try:
            matrix.SetImage(render(backdrop, selected))
        except Exception:  # noqa: BLE001
            pass
        left = 1.0 / FPS - (time.monotonic() - frame_start)
        if left > 0:
            time.sleep(left)


def _backdrop(matrix):
    last = getattr(matrix, "last_image", None)
    if last is None:
        return Image.new("RGB", (64, 64), (0, 0, 0))
    img = last.convert("RGB").resize((64, 64))
    return Image.eval(img, lambda v: int(v * DIM))


def render(backdrop, selected):
    img = backdrop.copy()
    draw = ImageDraw.Draw(img)
    x0, y0, x1, y1 = 8, 13, 55, 51
    draw.rectangle((x0, y0, x1, y1), fill=PANEL, outline=PANEL_EDGE)
    title = "PAUSED"
    _draw_text(draw, title, (64 - _text_width(title)) // 2, y0 + 4, TITLE)
    for i, label in enumerate(OPTIONS):
        y = y0 + 15 + i * 7
        if i == selected:
            draw.rectangle((x0 + 3, y - 1, x1 - 3, y + 5), fill=SELECTED_BG)
        color = SELECTED_TEXT if i == selected else TEXT
        _draw_tiny(img, label, (64 - _tiny_width(label)) // 2, y, color)
    return img
