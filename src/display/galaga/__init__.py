"""Arcade space shooter for the 64x64 panel: a bot plays the demo, or the player takes over.

Enemies fly in and settle into a swaying, breathing formation, then peel off
to dive. Commanders take two hits and can capture the fighter with a tractor
beam; shooting the captor while it dives frees the fighter as a dual ship.
Every fourth stage is a challenging stage with a hit bonus.

Controls: D-pad moves (UP/DOWN for a little dodge room), A or B fires
(hold to keep firing). START pauses;
Start+Select (or holding Start) quits.
"""

import logging
import time

from src.display._shared import read_direction, safe_rumble, should_stop, show_banner

from .bot import Bot
from .game import TICK_RATE, Game
from .render import Renderer

logger = logging.getLogger(__name__)

FPS = 30
TICKS_PER_FRAME = TICK_RATE // FPS
FRAME_DUR = 1.0 / FPS
OVER_FRAMES = 3 * FPS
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


def _read_input(controller, polled):
    """(dx, dy, fire) for this frame."""
    from src.input.controller import Button, EventType

    fire = any(ev.type is EventType.PRESSED and ev.button in (Button.A, Button.B) for ev in polled)
    try:
        fire = fire or controller.is_pressed(Button.A) or controller.is_pressed(Button.B)
    except Exception:  # noqa: BLE001 - a flaky controller must never crash a game
        pass
    direction = read_direction(controller, cardinal_only=False) or (0, 0)
    return direction[0], direction[1], fire


def _rumble_for(controller, events):
    for e in events:
        if e.kind in ("player_hit", "captured"):
            safe_rumble(controller, 0.8, 250)
        elif e.kind == "dual_lost":
            safe_rumble(controller, 0.5, 150)
        elif e.kind == "docked":
            safe_rumble(controller, 0.3, 120)


def _run_interactive(matrix, controller, start_time):
    from src.display._pause import game_should_exit

    show_banner(matrix, ["GALAGA", "READY!"], color=(0, 255, 200), hold=1.0)
    game, renderer = Game(), Renderer()
    over_frames = 0
    while over_frames < OVER_FRAMES and time.time() - start_time < INTERACTIVE_MAX_SECONDS:
        if should_stop():
            return
        frame_start = time.monotonic()
        polled = controller.poll_events()
        if game_should_exit(matrix, controller):
            return
        dx, dy, fire = _read_input(controller, polled)
        events = []
        for _ in range(TICKS_PER_FRAME):
            game.move(dx, dy)
            if fire:
                game.fire()
            events += game.tick()
        renderer.observe(game, events)
        _rumble_for(controller, events)
        matrix.SetImage(renderer.draw(game))
        if game.over:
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
        logger.error("Error in galaga: %s", e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:  # noqa: BLE001
            pass
