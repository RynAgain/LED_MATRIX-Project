"""Tetris for the 64x64 panel: a bot plays the demo, or the player takes over.

Guideline rules: SRS rotation with wall kicks, 7-bag, hold, 3-piece preview,
lock delay, guideline gravity and scoring (T-spins, back-to-back, combos).

Controls: LEFT/RIGHT move (held repeats), DOWN soft drop, UP hard drop,
A rotate clockwise, B rotate counter-clockwise, SELECT hold.
START pauses; Start+Select (or holding Start) quits.
"""

import logging
import time

from src.display._shared import safe_rumble, should_stop, show_banner
from src.display.tetris.bot import Bot
from src.display.tetris.game import TICK_RATE, Game
from src.display.tetris.render import Renderer

logger = logging.getLogger(__name__)

FPS = 30
TICKS_PER_FRAME = TICK_RATE // FPS
FRAME_DUR = 1.0 / FPS
OVER_FRAMES = 3 * FPS
# Safety cap for interactive play; the player normally leaves by topping out or quitting.
INTERACTIVE_MAX_SECONDS = 3600


def _pace(frame_start):
    left = FRAME_DUR - (time.monotonic() - frame_start)
    if left > 0:
        time.sleep(left)


def _run_demo(matrix, duration, start_time, seed=None):
    round_no = 0
    while time.time() - start_time < duration:
        round_seed = None if seed is None else seed + round_no
        game, bot, renderer = Game(round_seed), Bot(), Renderer(round_seed)
        over_frames = 0
        while time.time() - start_time < duration and over_frames < OVER_FRAMES:
            if should_stop():
                return
            frame_start = time.monotonic()
            events = []
            for _ in range(TICKS_PER_FRAME):
                bot.update(game)
                events += game.tick()
            renderer.observe(game, events)
            matrix.SetImage(renderer.draw(game))
            if game.over:
                over_frames += 1
            _pace(frame_start)
        round_no += 1


def _apply(game, controller, events):
    from src.input.controller import Button, EventType

    for ev in events:
        b = ev.button
        if ev.type in (EventType.PRESSED, EventType.REPEAT):
            if b is Button.LEFT:
                game.move(-1)
            elif b is Button.RIGHT:
                game.move(1)
        if ev.type is EventType.PRESSED:
            if b is Button.UP:
                game.hard_drop()
            elif b is Button.A:
                game.rotate(1)
            elif b is Button.B:
                game.rotate(-1)
            elif b is Button.SELECT and not controller.is_pressed(Button.START):
                game.hold_piece()
    return controller.is_pressed(Button.DOWN)


def _rumble_for(controller, events):
    for e in events:
        if e.kind == "clear" and e.value == 4:
            safe_rumble(controller, 0.8, 250)
        elif e.kind == "clear" and e.value:
            safe_rumble(controller, 0.3, 90)


def _run_interactive(matrix, controller, start_time):
    from src.display._pause import game_should_exit

    show_banner(matrix, ["TETRIS", "READY"], hold=0.8)
    game, renderer = Game(), Renderer()
    over_frames = 0
    while over_frames < OVER_FRAMES and time.time() - start_time < INTERACTIVE_MAX_SECONDS:
        if should_stop():
            return
        frame_start = time.monotonic()
        polled = controller.poll_events()
        if game_should_exit(matrix, controller):
            return
        soft = _apply(game, controller, polled)
        events = []
        for _ in range(TICKS_PER_FRAME):
            events += game.tick(soft)
        renderer.observe(game, events)
        _rumble_for(controller, events)
        matrix.SetImage(renderer.draw(game))
        if game.over:
            if over_frames == 0:
                safe_rumble(controller, 0.8, 300)
            over_frames += 1
        _pace(frame_start)


def run(matrix, duration=60, controller=None):
    """Bot demo without a controller; the player plays with one."""
    start_time = time.time()
    try:
        if controller is None:
            _run_demo(matrix, duration, start_time)
        else:
            _run_interactive(matrix, controller, start_time)
    except Exception as e:  # noqa: BLE001 - a crash must not take down the carousel
        logger.error("Error in tetris: %s", e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:  # noqa: BLE001
            pass
