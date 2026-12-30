#!/usr/bin/env python3
"""
Data-driven menu engine + renderer + navigation (CONTROLLER_OVERHAUL.md §4.3/§4.4).

:class:`MenuSystem` implements the :class:`src.app_state.MenuController` protocol
(``run(self, matrix, controller) -> MenuResult``) so it is a drop-in replacement
for ``PlaceholderMenu``. It renders the data-defined :class:`src.menu.menu_data.Menu`
screens on the 64x64 matrix and navigates them with the gamepad.

Rendering (§4.3)
----------------
* ``layout == "grid"`` menus (the Main Menu) draw a 3-column grid of 16px
  animated icons with the selected item's label underneath.
* List menus draw a 5x7 title, then ``VISIBLE_ROWS`` rows in the 3x5 font. The
  **selected** row is highlighted and marquee-scrolls a label too long to fit;
  disabled items render greyed and are skipped. A slim scrollbar on the right
  shows the window position when the list is longer than the screen.
* Pushing or popping a menu slides the new screen in (skipped when ``fps=0``).
* Everything is drawn to a single ``PIL.Image`` then pushed with
  ``matrix.SetImage`` -- the same pattern every existing display module uses.

Navigation (§4.4)
------------------
* Lists: ``UP`` / ``DOWN`` move the selection; a press wraps, a held REPEAT
  stops at the ends and speeds up the longer it is held. ``LEFT`` / ``RIGHT``
  jump a page.
* Grid: ``LEFT`` / ``RIGHT`` step through items in reading order and ``UP`` /
  ``DOWN`` change row, all wrapping.
* ``A`` activates the selected item.
* ``B`` pops one level off the navigation **stack**; at the root it returns
  ``MenuResult.resume()`` (back to IDLE).
* ``START`` resumes (back to IDLE) from anywhere.
* The quit gesture (``wants_quit`` / ``controller.is_quitting()``) returns
  ``MenuResult.quit()``.

Settings handling -- INLINE
---------------------------
Selecting **Settings** is handled **inline**: the :class:`SettingsScreen` is run
as a pushed screen, the user adjusts values, and on back we pop straight back to
the Main Menu without ever leaving :meth:`run`. We therefore never return
``MenuResult.open_settings()`` to the state machine -- only ``launch_game`` /
``resume`` / ``quit`` are returned. This keeps the flow seamless (the state
machine already treats OPEN_SETTINGS as "stay in MENU", so either approach works;
inline is the cleaner UX).
"""

from __future__ import annotations

import logging
import threading
import time
from typing import List, Optional

from PIL import Image, ImageDraw

from src.app_state import MenuResult
from src.display import _fonts
from src.display._shared import should_stop
from src.display._utils import _scale_color
from src.input import Button, EventType, wants_quit
from src.menu import menu_icons
from src.menu.menu_data import (
    ItemAction,
    Menu,
    build_duration_menu,
    build_main_menu,
    build_menu_registry,
)
from src.menu.carousel_screen import CarouselScreen
from src.menu.controller_screen import ControllerScreen
from src.menu.settings_screen import DEFAULT_CONFIG_PATH, SettingsScreen
from src.menu.update_screen import run_force_update
from src.version import get_version
from src.wifi import WiFiManager

logger = logging.getLogger(__name__)

SIZE = 64

# List layout: 5x7 title, then rows in the 3x5 font (4px per char).
TITLE_Y = 1
RULE_Y = 9
LIST_TOP = 11          # first item row y
ROW_HEIGHT = 6         # 5px glyph + 1px gap
VISIBLE_ROWS = 8       # 11 + 8*6 = 59 < 64
TEXT_X = 2
TEXT_W = 58            # x 2..59; the scrollbar owns x 61..62
MAX_CHARS = (TEXT_W + 1) // 4
SCROLL_X = 61

# Grid layout (Main Menu): 3 columns of 16px icons, label underneath.
GRID_COLS = 3
GRID_X0, GRID_DX = 3, 21
GRID_Y0, GRID_DY = 5, 22
GRID_LABEL_Y = 51

# Marquee: pause, scroll 1px per frame, pause, restart.
MARQUEE_HOLD = 20

# Held REPEAT moves 1 row, then 2, then 4 after this many repeats each.
ACCEL_AFTER = 8

SLIDE_FRAMES = 6

# Colors
BG_COLOR = (0, 0, 0)
TITLE_COLOR = (120, 200, 255)
HILITE_BG = (30, 70, 120)
TEXT_SELECTED = (255, 255, 255)
TEXT_NORMAL = (150, 150, 160)
TEXT_DISABLED = (70, 70, 75)
RULE_COLOR = _scale_color(TITLE_COLOR, 0.4)
SCROLL_TRACK = (35, 35, 45)
SCROLL_THUMB = (140, 140, 160)
GRID_RING = (90, 170, 255)
ABOUT_TITLE_COLOR = (120, 200, 255)
ABOUT_TEXT_COLOR = (180, 180, 190)
ABOUT_DIM_COLOR = (100, 100, 110)
ABOUT_STATUS = {
    True: ("CONNECTED", (80, 200, 80)),
    False: ("OFF", (200, 80, 80)),
    None: ("CHECKING", ABOUT_TEXT_COLOR),
}
WIFI_POLL_SECONDS = 5.0


class _WifiStatus:
    """Whether Wi-Fi is connected; None until the first answer.

    Asks in the background, because nmcli can take seconds and the screen must
    keep reacting to buttons.
    """

    def __init__(self):
        self._wifi = WiFiManager()
        self._value = None
        self._thread = None
        self._next = 0.0

    @property
    def connected(self):
        now = time.monotonic()
        if now >= self._next and not (self._thread and self._thread.is_alive()):
            self._next = now + WIFI_POLL_SECONDS
            self._thread = threading.Thread(target=self._check, daemon=True)
            self._thread.start()
        return self._value

    def _check(self):
        self._value = self._wifi.is_connected()


class MenuSystem:
    """Render + navigate the data-driven menu hierarchy.

    :param config: parsed ``config.json`` dict (seeds the games list + settings).
    :param config_path: path to ``config.json`` for the Settings screen to
        persist to (defaults to the canonical ``config/config.json``).
    :param fps: render/poll frame rate; ``0`` disables sleeping (used in tests
        for deterministic, instant loops).
    :param playable: optional override of the playable-game set (tests); defaults
        to :data:`src.app_state.PLAYABLE_GAMES` via the data builders.
    """

    def __init__(self, config: Optional[dict] = None,
                 config_path: str = DEFAULT_CONFIG_PATH,
                 fps: float = 30.0, playable=None):
        self._config = config or {}
        self._config_path = config_path
        self._frame_dt = 1.0 / fps if fps > 0 else 0.0
        self._playable = playable
        self._fps = fps

        self._registry = build_menu_registry(playable)
        # Navigation stack of (Menu, selected_index). The bottom is always the
        # freshly-built Main Menu.
        self._stack: List[list] = []

        # Cache version string once (avoid calling git every frame).
        self._version = get_version()

        self._tick = 0
        self._repeat_count = 0
        self._slide = 0
        self._last_img = None

    # ----- state-machine integration ----------------------------------------
    def set_config(self, config: dict) -> None:
        """Refresh our config snapshot (called by the state machine each cycle)."""
        self._config = config or {}

    def run(self, matrix, controller) -> MenuResult:
        """Render + navigate until a terminal action; return a :class:`MenuResult`.

        Implements the :class:`src.app_state.MenuController` protocol. Settings is
        handled inline (see module docstring), so only ``launch_game`` /
        ``resume`` / ``quit`` are ever returned.
        """
        # Rebuild from a fresh Main Menu each entry so cursor + games list start
        # clean and reflect any config change.
        self._registry = build_menu_registry(self._playable)
        self._stack = [[build_main_menu(), 0]]
        self._tick = 0
        self._slide = 0
        self._last_img = None

        # The user pressed START to open the menu, so START is likely still held
        # or bouncing. We use BOTH a time-based grace period AND a release gate:
        # - Ignore ALL START events for 2 seconds after menu opens (grace period)
        # - After grace period, also require a RELEASED before honoring PRESSED
        # In test mode (fps=0), bypass both gates since there's no physical button.
        self._start_armed = (self._frame_dt == 0.0)
        self._menu_open_time = time.time()
        # Ignore START for 2s after the menu opens (physical button bounce).
        # In test mode (fps=0) there is no physical button, so the grace
        # period is disabled to match _start_armed above -- otherwise the
        # gate silently swallows every scripted START and run() never
        # returns.
        self._start_grace_seconds = 0.0 if self._frame_dt == 0.0 else 2.0

        self._render(matrix)
        while True:
            if should_stop():
                # Process shutdown: resume so the state machine returns to IDLE
                # and the outer loop exits cleanly.
                return MenuResult.resume()

            if controller.is_quitting():
                return MenuResult.quit()

            result = self._handle_events(matrix, controller)
            if result is not None:
                return result

            # Only check wants_quit after grace period AND START release.
            if self._start_armed and wants_quit(controller):
                # Quit gesture from the menu resumes to idle (mirrors in-game UX
                # where the combo backs out one level).
                return MenuResult.resume()

            if self._frame_dt:
                if self._animating():
                    self._tick += 1
                    self._render(matrix)
                time.sleep(self._frame_dt)

    # ----- event handling ----------------------------------------------------
    def _handle_events(self, matrix, controller) -> Optional[MenuResult]:
        """Consume one poll batch; return a MenuResult if a terminal action fired.

        Returns ``None`` to keep looping.
        """
        dirty = False
        for event in controller.poll_events():
            btn = event.button
            is_press = event.type is EventType.PRESSED
            is_release = event.type is EventType.RELEASED
            is_repeat = event.type is EventType.REPEAT

            # Track START release so we know when it's safe to accept START
            # as a "close menu" action. Without this, the START press that
            # *opened* the menu would immediately close it.
            # Also enforce the grace period — ignore ALL START events for
            # the first 2 seconds after menu opens (handles button bounce).
            if btn is Button.START:
                in_grace = (time.time() - self._menu_open_time) < self._start_grace_seconds
                if in_grace:
                    continue  # Swallow all START events during grace period
                if is_release:
                    self._start_armed = True
                    continue

            if btn in _NAV_BUTTONS and (is_press or is_repeat):
                self._navigate(btn, is_repeat)
                dirty = True
            elif is_press and btn is Button.A:
                result = self._activate(matrix, controller)
                if result is not None:
                    return result
                # Activation may have changed the screen (push/pop).
                dirty = True
            elif is_press and btn is Button.B:
                if self._pop():
                    dirty = True
                else:
                    # B at the root -> resume to idle.
                    return MenuResult.resume()
            elif is_press and btn is Button.START and self._start_armed:
                return MenuResult.resume()

        if dirty:
            self._render(matrix)
        return None

    # ----- stack / selection helpers -----------------------------------------
    @property
    def _current(self) -> Menu:
        return self._stack[-1][0]

    @property
    def _selected(self) -> int:
        return self._stack[-1][1]

    @_selected.setter
    def _selected(self, value: int) -> None:
        self._stack[-1][1] = value

    def _navigate(self, btn, is_repeat: bool) -> None:
        self._repeat_count = self._repeat_count + 1 if is_repeat else 0
        self._tick = 0
        if self._current.layout == "grid":
            step = {Button.UP: -GRID_COLS, Button.DOWN: GRID_COLS,
                    Button.LEFT: -1, Button.RIGHT: 1}[btn]
            self._move_selection(step)
            return
        if btn in (Button.LEFT, Button.RIGHT):
            self._jump(-VISIBLE_ROWS if btn is Button.LEFT else VISIBLE_ROWS)
            return
        direction = -1 if btn is Button.UP else 1
        if not is_repeat:
            self._move_selection(direction)
            return
        if self._repeat_count <= ACCEL_AFTER:
            steps = 1
        elif self._repeat_count <= 2 * ACCEL_AFTER:
            steps = 2
        else:
            steps = 4
        for _ in range(steps):
            self._move_selection(direction, wrap=False)

    def _move_selection(self, direction: int, wrap: bool = True) -> None:
        """Move the cursor by ``direction`` items, skipping disabled items so
        the cursor never lands on a greyed row. Without ``wrap`` it stops at
        the ends."""
        items = self._current.items
        n = len(items)
        if n == 0:
            return
        idx = self._selected
        for _ in range(n):
            idx += direction
            if not wrap and not 0 <= idx < n:
                return
            idx %= n
            if items[idx].enabled:
                self._selected = idx
                return
        # All disabled (shouldn't happen) -- leave selection unchanged.

    def _jump(self, delta: int) -> None:
        items = self._current.items
        if not items:
            return
        target = max(0, min(len(items) - 1, self._selected + delta))
        if items[target].enabled:
            self._selected = target
            return
        self._selected = target
        self._move_selection(1 if delta > 0 else -1, wrap=False)
        if not items[self._selected].enabled:
            self._move_selection(-1 if delta > 0 else 1, wrap=False)

    def _push(self, menu: Menu) -> None:
        """Push a submenu onto the stack with a fresh selection at its first
        enabled item."""
        self._stack.append([menu, 0])
        self._slide = 1
        self._tick = 0
        # Snap to the first enabled item.
        for i, item in enumerate(menu.items):
            if item.enabled:
                self._selected = i
                break

    def _pop(self) -> bool:
        """Pop one level; return ``True`` if a level was popped, ``False`` if
        already at the root (caller then resumes to idle)."""
        if len(self._stack) > 1:
            self._stack.pop()
            self._slide = -1
            self._tick = 0
            return True
        return False

    # ----- activation --------------------------------------------------------
    def _activate(self, matrix, controller) -> Optional[MenuResult]:
        """Activate the currently-selected item.

        Returns a terminal :class:`MenuResult` (launch/resume/launch_demo) when
        applicable, otherwise ``None`` after mutating the navigation stack
        (push/pop) or running an inline screen.
        """
        items = self._current.items
        if not items:
            return None
        item = items[self._selected]
        if not item.enabled:
            return None

        action = item.action
        if action is ItemAction.LAUNCH_GAME:
            return MenuResult.launch_game(item.payload)
        if action is ItemAction.LAUNCH_DEMO:
            return MenuResult.launch_demo(item.payload)
        if action is ItemAction.PICK_LOCK_DEMO:
            # Not terminal: push the duration menu for this demo. The user
            # still has to choose how long, or back out.
            self._push(build_duration_menu(item.payload, item.label))
            return None
        if action is ItemAction.LAUNCH_LOCKED:
            # Payload is "<name>:<seconds>" (see build_duration_menu).
            name, _, secs = (item.payload or "").rpartition(":")
            try:
                seconds = int(secs)
            except ValueError:
                logger.warning("Bad LAUNCH_LOCKED payload %r", item.payload)
                return None
            if not name or seconds <= 0:
                logger.warning("Bad LAUNCH_LOCKED payload %r", item.payload)
                return None
            return MenuResult.launch_locked_demo(name, seconds)
        if action is ItemAction.RESUME_IDLE:
            return MenuResult.resume()
        if action is ItemAction.BACK:
            if not self._pop():
                return MenuResult.resume()
            return None
        if action is ItemAction.OPEN_SUBMENU:
            submenu = self._registry.get(item.payload)
            if submenu is not None:
                self._push(submenu)
            return None
        if action is ItemAction.OPEN_SETTINGS:
            self._open_settings(matrix, controller)
            # After settings, re-render the menu we returned to.
            self._render(matrix)
            return None
        if action is ItemAction.OPEN_CAROUSEL:
            self._open_carousel(matrix, controller)
            # After carousel, re-render the menu we returned to.
            self._render(matrix)
            return None
        if action is ItemAction.OPEN_CONTROLS:
            self._open_controls(matrix, controller)
            # After controls, re-render the menu we returned to.
            self._render(matrix)
            return None
        if action is ItemAction.OPEN_ABOUT:
            self._open_about(matrix, controller)
            self._render(matrix)
            return None
        if action is ItemAction.FORCE_UPDATE:
            run_force_update(matrix)
            self._render(matrix)
            return None
        return None

    def _open_settings(self, matrix, controller) -> None:
        """Run the inline Settings screen, then return here (no state-machine hop).

        The screen persists changes to ``config.json`` atomically and applies
        brightness live; we refresh our in-memory config from it so a subsequent
        re-entry shows the updated values.
        """
        screen = SettingsScreen(
            matrix, config=self._config, config_path=self._config_path,
            fps=self._fps,
        )
        screen.attach_controller(controller)
        screen.run()
        # Adopt any changes the screen wrote into the shared config dict.
        self._config = screen.config

    def _open_carousel(self, matrix, controller) -> None:
        """Run the inline Carousel config screen, then return here.

        The screen persists toggled enabled states to ``config.json`` atomically;
        we refresh our in-memory config from it so the carousel picks up changes.
        """
        screen = CarouselScreen(
            matrix, config=self._config, config_path=self._config_path,
            fps=self._fps,
        )
        screen.attach_controller(controller)
        screen.run()
        # Adopt any changes the screen wrote into the shared config dict.
        self._config = screen.config

    def _open_controls(self, matrix, controller) -> None:
        """Run the inline Controller mapping screen, then return here.

        The screen persists button remapping and Y-axis inversion to
        ``config/controller.json`` atomically and reloads the mapping into
        the live controller so changes take effect immediately.
        """
        from src.input.controller import CONTROLLER_CONFIG_PATH as ctrl_path

        screen = ControllerScreen(
            matrix, controller=controller, config_path=ctrl_path,
            fps=self._fps,
        )
        screen.run()

    def _open_about(self, matrix, controller) -> None:
        """Run the inline About screen showing project info.

        Displays: LED MATRIX title, version hash, Wi-Fi and controller status.
        Press B to return to the menu.
        """
        wifi = _WifiStatus()
        while True:
            if should_stop():
                return

            matrix.SetImage(self._render_about(controller.is_connected(), wifi.connected))

            # Poll for B to exit.
            for event in controller.poll_events():
                if event.type is EventType.PRESSED and event.button is Button.B:
                    return
                if event.type is EventType.PRESSED and event.button is Button.START:
                    return

            if self._frame_dt:
                time.sleep(self._frame_dt)

    def _render_about(self, pad_connected, wifi_connected) -> Image.Image:
        img = Image.new("RGB", (SIZE, SIZE), BG_COLOR)
        draw = ImageDraw.Draw(img)

        def line(text, y, color):
            x = max(0, (SIZE - _fonts._text_width(text, scale=1)) // 2)
            _fonts._draw_text(draw, text, x, y, color)

        def tiny(text, y, color):
            x = max(0, (SIZE - _fonts._tiny_width(text)) // 2)
            _fonts._draw_tiny(img, text, x, y, color)

        line("LED MATRIX", 2, ABOUT_TITLE_COLOR)
        line(f"v: {self._version}", 12, ABOUT_TEXT_COLOR)
        for label, connected, y in (("WIFI", wifi_connected, 23),
                                    ("CONTROLLER", pad_connected, 40)):
            tiny(label, y, ABOUT_TEXT_COLOR)
            text, color = ABOUT_STATUS[connected]
            line(text, y + 7, color)
        tiny("B: BACK", 58, ABOUT_DIM_COLOR)
        return img

    # ----- rendering (§4.3) ---------------------------------------------------
    def _animating(self) -> bool:
        menu = self._current
        if menu.layout == "grid":
            return True
        if not menu.items:
            return False
        return len(menu.items[self._selected].label) > MAX_CHARS

    def _render(self, matrix) -> None:
        """Draw the current menu and SetImage it, sliding in after a push/pop."""
        if self._current.layout == "grid":
            img = self._render_grid()
        else:
            img = self._render_list()
        if self._slide and self._frame_dt and self._last_img is not None:
            self._play_slide(matrix, self._last_img, img, self._slide)
        self._slide = 0
        self._last_img = img
        matrix.SetImage(img)

    def _play_slide(self, matrix, old, new, direction) -> None:
        for k in range(1, SLIDE_FRAMES):
            t = k / SLIDE_FRAMES
            shift = int(SIZE * (1 - (1 - t) ** 2))
            frame = Image.new("RGB", (SIZE, SIZE), BG_COLOR)
            frame.paste(old, (-direction * shift, 0))
            frame.paste(new, (direction * (SIZE - shift), 0))
            matrix.SetImage(frame)
            time.sleep(self._frame_dt)

    def _render_grid(self) -> Image.Image:
        menu = self._current
        img = Image.new("RGB", (SIZE, SIZE), BG_COLOR)
        draw = ImageDraw.Draw(img)
        selected = self._selected
        for i, item in enumerate(menu.items):
            x = GRID_X0 + (i % GRID_COLS) * GRID_DX
            y = GRID_Y0 + (i // GRID_COLS) * GRID_DY
            is_sel = i == selected
            if is_sel:
                draw.rounded_rectangle([x - 2, y - 2, x + 17, y + 17], radius=3,
                                       fill=_scale_color(HILITE_BG, 0.6),
                                       outline=GRID_RING)
            tick = self._tick if is_sel else 0
            if not menu_icons.draw_icon(img, item.icon, x, y, tick, is_sel and item.enabled):
                color = TEXT_SELECTED if is_sel else TEXT_NORMAL
                _fonts._draw_text(draw, item.label[:2], x + 2, y + 4, color)
        if menu.items:
            label = menu.items[selected].label
            lw = _fonts._text_width(label, scale=1)
            _fonts._draw_text(draw, label, max(0, (SIZE - lw) // 2), GRID_LABEL_Y,
                              TEXT_SELECTED)
        return img

    def _render_list(self) -> Image.Image:
        menu = self._current
        img = Image.new("RGB", (SIZE, SIZE), BG_COLOR)
        draw = ImageDraw.Draw(img)

        title = menu.title[:10]
        tw = _fonts._text_width(title, scale=1)
        _fonts._draw_text(draw, title, max(0, (SIZE - tw) // 2), TITLE_Y, TITLE_COLOR)
        draw.line([(2, RULE_Y), (SIZE - 3, RULE_Y)], fill=RULE_COLOR)

        items = menu.items
        selected = self._selected
        first, last = self._viewport(len(items), selected)

        for row, idx in enumerate(range(first, last)):
            item = items[idx]
            y = LIST_TOP + row * ROW_HEIGHT
            is_sel = idx == selected
            if is_sel:
                draw.rectangle([0, y - 1, TEXT_X + TEXT_W, y + 4], fill=HILITE_BG)

            if not item.enabled:
                color = TEXT_DISABLED
            elif is_sel:
                color = TEXT_SELECTED
            else:
                color = TEXT_NORMAL
            if is_sel and len(item.label) > MAX_CHARS:
                strip = Image.new("RGB", (TEXT_W, 5), HILITE_BG)
                _fonts._draw_tiny(strip, item.label, -self._marquee_offset(item.label), 0, color)
                img.paste(strip, (TEXT_X, y))
            else:
                _fonts._draw_tiny(img, item.label[:MAX_CHARS], TEXT_X, y, color)

        if len(items) > VISIBLE_ROWS:
            self._draw_scrollbar(draw, first, len(items))
        return img

    def _marquee_offset(self, label: str) -> int:
        overflow = _fonts._tiny_width(label) - TEXT_W
        if overflow <= 0:
            return 0
        phase = self._tick % (overflow + 2 * MARQUEE_HOLD)
        return max(0, min(overflow, phase - MARQUEE_HOLD))

    @staticmethod
    def _draw_scrollbar(draw, first: int, count: int) -> None:
        top = LIST_TOP - 1
        height = VISIBLE_ROWS * ROW_HEIGHT
        draw.line([(SCROLL_X + 1, top), (SCROLL_X + 1, top + height - 1)], fill=SCROLL_TRACK)
        thumb = max(3, height * VISIBLE_ROWS // count)
        span = count - VISIBLE_ROWS
        y0 = top + (height - thumb) * first // span
        draw.rectangle([SCROLL_X, y0, SCROLL_X + 1, y0 + thumb - 1], fill=SCROLL_THUMB)

    @staticmethod
    def _viewport(count: int, selected: int) -> tuple:
        """Return ``(first, last)`` item indices to display so ``selected`` is
        always within the visible window of :data:`VISIBLE_ROWS` rows."""
        if count <= VISIBLE_ROWS:
            return 0, count
        first = selected - VISIBLE_ROWS // 2
        first = max(0, min(first, count - VISIBLE_ROWS))
        return first, first + VISIBLE_ROWS


_NAV_BUTTONS = (Button.UP, Button.DOWN, Button.LEFT, Button.RIGHT)
