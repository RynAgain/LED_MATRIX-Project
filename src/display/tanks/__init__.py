"""Artillery duel for the 64x64 panel: two tanks, destructible hills and wind.

Each round brings new terrain, sky and wind. Shells follow gravity and the
wind, blast craters into the ground (dirt above slumps into the hole), and
splash damage falls off with distance. Tanks drop into craters and take damage
from long falls. The AI gunner solves its shot with the real physics, then
walks its fire onto the target. The clouds drift with the wind, and the HUD
shows its strength.

DEMO mode (controller is None): two AI gunners trade shells, round after round.
INTERACTIVE mode: you are the BLUE tank against the red AI:
- D-pad LEFT/RIGHT drives the tank
- D-pad UP/DOWN raises/lowers the barrel
- Hold A to charge power (meter above the tank), release to FIRE
- First to WIN_SCORE knockouts wins. START pauses;
  Start+Select (or hold Start) quits.
"""

import logging
import time

from src.display._shared import read_direction, safe_rumble, should_stop, show_banner
from src.input import Button, EventType

from .bot import Bot
from .game import (MAX_POWER, MIN_POWER, TICK_RATE, WIN_SCORE, Game, Shell, Tank,
                   charge_power, CHARGE_TICKS)
from .render import Renderer

__all__ = ["run", "Game", "Tank", "Shell", "Bot", "Renderer", "WIN_SCORE",
           "MIN_POWER", "MAX_POWER", "charge_power"]

logger = logging.getLogger(__name__)

FPS = 30
TICKS_PER_FRAME = TICK_RATE // FPS
FRAME_DUR = 1.0 / FPS
AIM_PER_TICK = 60.0 / TICK_RATE
INTERACTIVE_MAX_SECONDS = 3600


def _pace(frame_start):
    left = FRAME_DUR - (time.monotonic() - frame_start)
    if left > 0:
        time.sleep(left)


def _run_demo(matrix, duration, start_time, seed=None):
    game, renderer = Game(seed), Renderer(seed)
    bots = [Bot(0, seed), Bot(1, None if seed is None else seed + 1)]
    round_no = game.round_no
    while time.time() - start_time < duration:
        if should_stop():
            return
        frame_start = time.monotonic()
        events = []
        for _ in range(TICKS_PER_FRAME):
            for bot in bots:
                bot.update(game)
            events += game.tick()
        if game.round_no != round_no:
            round_no = game.round_no
            for bot in bots:
                bot.reset()
        renderer.observe(game, events)
        matrix.SetImage(renderer.draw(game))
        _pace(frame_start)


class Player:
    """Turns pad input into drive, aim and a charge-and-release shot for one tank."""

    def __init__(self, index):
        self.index = index
        self.holding = False

    def update(self, game, direction, polled, held):
        tank = game.tanks[self.index]
        pressed = any(ev.type is EventType.PRESSED and ev.button is Button.A for ev in polled)
        released = any(ev.type is EventType.RELEASED and ev.button is Button.A for ev in polled)
        if not tank.alive or game.phase != "play":
            tank.charge, self.holding = None, False
            return None
        dx, dy = direction
        if dy:
            tank.aim(-dy * AIM_PER_TICK)
        if dx:
            tank.drive(dx, game.ground)
        else:
            tank.moving = 0
        if (pressed or held) and not self.holding and tank.cooldown == 0:
            self.holding, tank.charge = True, 0.0
        if self.holding and tank.charge is not None:
            tank.charge = min(1.0, tank.charge + 1.0 / CHARGE_TICKS)
        if self.holding and (released or not held):
            self.holding = False
            power = charge_power(tank.charge or 0.0)
            tank.charge = None
            return game.fire(tank, power)
        return None


def _held(controller, button):
    try:
        return bool(controller.is_pressed(button))
    except Exception:  # noqa: BLE001 - a flaky controller must never crash a game
        return False


def _run_interactive(matrix, controller, start_time):
    from src.display._pause import game_should_exit

    show_banner(matrix, ["TANKS", f"FIRST TO {WIN_SCORE}"], color=(100, 140, 255), hold=1.5)
    game, renderer = Game(win_score=WIN_SCORE), Renderer()
    player, rival = Player(0), Bot(1, skill="rival")
    round_no = game.round_no
    while not game.finished and time.time() - start_time < INTERACTIVE_MAX_SECONDS:
        if should_stop():
            return
        frame_start = time.monotonic()
        polled = controller.poll_events()
        if game_should_exit(matrix, controller):
            return
        direction = read_direction(controller, cardinal_only=False) or (0, 0)
        held = _held(controller, Button.A)
        events = []
        for n in range(TICKS_PER_FRAME):
            if player.update(game, direction, polled if n == 0 else [], held):
                safe_rumble(controller, 0.4, 100)
            rival.update(game)
            events += game.tick()
        if game.round_no != round_no:
            round_no = game.round_no
            rival.reset()
        if any(e.kind == "hit" and e.tank == 0 for e in events):
            safe_rumble(controller, 0.8, 200)
        renderer.observe(game, events)
        matrix.SetImage(renderer.draw(game))
        _pace(frame_start)
    if game.finished:
        won = game.scores[0] > game.scores[1]
        show_banner(matrix, ["YOU WIN!" if won else "AI WINS", f"{game.scores[0]} - {game.scores[1]}"],
                    color=(100, 200, 255) if won else (255, 80, 80), hold=3.0)


def run(matrix, duration=60, controller=None):
    """AI duel without a controller; the player drives the blue tank with one."""
    start_time = time.time()
    try:
        if controller is None:
            _run_demo(matrix, duration, start_time)
        else:
            _run_interactive(matrix, controller, start_time)
    except Exception as e:  # noqa: BLE001 - a crash must not take down the carousel
        logger.error("Error in tanks: %s", e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:  # noqa: BLE001
            pass
