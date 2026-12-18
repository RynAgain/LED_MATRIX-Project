"""
Package Boy -- a week of Amazon deliveries, Paperboy style, on the 64x64 panel.

Drive up a suburban street with houses on both sides. Bright houses with a
porch light are customers; land a package on the porch for five stars.
Lawns, bushes and mailboxes score less, windows earn a complaint, and porch
pirates steal the package unless you bonk them first. Customers who get a
bad day cancel; a perfect day wins them all back. Non-customer windows and
mailboxes are fair game for bonus points. Pick up package bundles in the
road, and dodge traffic, parked cars and dogs. Monday to Sunday, three vans.

Controls (INTERACTIVE mode)
- **LEFT / RIGHT** steer
- **UP** speed up, **DOWN** slow down
- **B** throw left, **A** throw right
- **START** pauses (resume / restart / quit); **Start + Select** quits
"""

import logging
import time

from src.display._shared import read_direction, safe_rumble, should_stop, show_banner

from .bot import Bot
from .game import OVER, TICK_RATE, Game, Input
from .render import Renderer

logger = logging.getLogger(__name__)

FPS = 30
TICKS_PER_FRAME = TICK_RATE // FPS
FRAME_DUR = 1.0 / FPS
# The final card stays up this many frames (3 s).
OVER_FRAMES = 3 * FPS


def _frame(game, renderer, think):
    """Runs one frame of ticks; ``think(tick)`` returns the driver's input."""
    events = []
    for tick in range(TICKS_PER_FRAME):
        events += game.step(think(tick))
    renderer.observe(events)
    renderer.update(game, FRAME_DUR)
    return events


def _pace(frame_start):
    left = FRAME_DUR - (time.monotonic() - frame_start)
    if left > 0:
        time.sleep(left)


def _run_demo(matrix, duration, start_time, seed=None):
    week = 0
    while time.time() - start_time < duration:
        week_seed = None if seed is None else seed + week
        game = Game(week_seed)
        renderer = Renderer(game, week_seed)
        bot = Bot(0.8, week_seed)
        over_frames = 0
        while time.time() - start_time < duration and over_frames < OVER_FRAMES:
            if should_stop():
                return
            frame_start = time.monotonic()
            _frame(game, renderer, lambda _t: bot.think(game))
            matrix.SetImage(renderer.draw(game))
            if game.phase == OVER:
                over_frames += 1
            _pace(frame_start)
        week += 1


def _player_input(controller, events):
    """Held controls, plus any press that was released again within the frame."""
    from src.input.controller import Button, EventType

    pressed = {ev.button for ev in events if ev.type is EventType.PRESSED}
    d = read_direction(controller, cardinal_only=False)
    steer, gas, brake = (d[0], d[1] < 0, d[1] > 0) if d else (0.0, False, False)
    held_l, held_r = controller.is_pressed(Button.B), controller.is_pressed(Button.A)
    first = Input(steer, gas, brake, held_l or Button.B in pressed, held_r or Button.A in pressed)
    return first, first._replace(throw_left=held_l, throw_right=held_r)


def _rumble_for(controller, events):
    for e in events:
        if e.kind == "crash":
            safe_rumble(controller, 0.9, 300)
        elif e.kind in ("complaint", "stolen"):
            safe_rumble(controller, 0.3, 120)
        elif e.kind == "pothole":
            safe_rumble(controller, 0.4, 80)


def _run_interactive(matrix, controller):
    from src.display._pause import game_should_exit

    show_banner(matrix, ["PKG BOY", "B:LEFT A:RIGHT"], color=(255, 153, 0), hold=1.5)
    game = Game()
    renderer = Renderer(game)
    over_frames = 0
    while over_frames < OVER_FRAMES:
        if should_stop():
            return
        frame_start = time.monotonic()
        polled = controller.poll_events()
        if game_should_exit(matrix, controller):
            return
        first, rest = _player_input(controller, polled)
        events = _frame(game, renderer, lambda tick: first if tick == 0 else rest)
        _rumble_for(controller, events)
        matrix.SetImage(renderer.draw(game))
        if game.phase == OVER:
            if over_frames == 0:
                safe_rumble(controller, 1.0, 300)
            over_frames += 1
        _pace(frame_start)


def run(matrix, duration=60, controller=None):
    """Bot demo without a controller; the player drives with one."""
    start_time = time.time()
    try:
        if controller is None:
            _run_demo(matrix, duration, start_time)
        else:
            _run_interactive(matrix, controller)
    except Exception as e:
        logger.error("Error in package_boy: %s", e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:
            pass
