"""The controls card shown before a game starts; any of A, B or START skips it."""

import time

from PIL import Image, ImageDraw

from src.display._fonts import _draw_text, _draw_tiny, _text_width, _tiny_width
from src.display._shared import should_stop
from src.menu.menu_data import GAME_CONTROLS, _GAME_LABELS

HOLD_SECONDS = 3.0
FPS = 20
TITLE = (255, 190, 60)
KEY = (120, 200, 255)
ACTION = (220, 220, 230)
FOOTER = (110, 110, 130)
RULE = (40, 50, 80)
ROW_TOP = 13
ROW_STEP = 7


def render(name, tick=0):
    img = Image.new("RGB", (64, 64), (0, 0, 0))
    draw = ImageDraw.Draw(img)
    title = _GAME_LABELS.get(name, name.upper())[:10]
    _draw_text(draw, title, max(0, (64 - _text_width(title)) // 2), 2, TITLE)
    draw.line((4, 10, 59, 10), fill=RULE)
    for i, row in enumerate(GAME_CONTROLS.get(name, [])):
        keys, _, action = row.partition("  ")
        y = ROW_TOP + i * ROW_STEP
        width = _draw_tiny(img, keys, 2, y, KEY)
        _draw_tiny(img, action.strip(), max(22, width + 6), y, ACTION)
    footer = "START PAUSE"
    k = 0.6 + 0.4 * ((tick // 10) % 2)
    _draw_tiny(img, footer, (64 - _tiny_width(footer)) // 2, 58, tuple(int(c * k) for c in FOOTER))
    return img


def show(matrix, controller, name, hold=None):
    """Show the card until *hold* seconds run out or the player presses A, B or START."""
    from src.input import Button, EventType

    if name not in GAME_CONTROLS:
        return
    if hold is None:
        hold = HOLD_SECONDS
    for tick in range(int(hold * FPS)):
        if should_stop():
            return
        try:
            events = controller.poll_events() or []
        except Exception:  # noqa: BLE001 - a flaky controller must never block a game
            events = []
        if any(e.type is EventType.PRESSED and e.button in (Button.A, Button.B, Button.START) for e in events):
            return
        try:
            matrix.SetImage(render(name, tick))
        except Exception:  # noqa: BLE001
            return
        time.sleep(1.0 / FPS)
