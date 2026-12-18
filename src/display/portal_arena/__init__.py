"""Portal Arena: a two-player duel where each player has a gun and a pair of portals.

A portal shot opens a portal on the wall face it lands on. Your own pair
carries you and your bullets from one face to the other, turned to leave
straight out of the exit wall, so you can shoot round corners and through
walls. The other player's portals are plain wall to you. First to 5 kills
wins; arenas rotate every match.

Controls: D-pad moves, A fires (hold to keep firing). B fires a portal,
alternating its two colours; hold B and press the D-pad to aim it, release
to fire. START pauses; Start+Select (or holding Start) quits. You are P1
against a bot.
"""

import logging
import math
import time

from src.display._shared import read_direction, safe_rumble, should_stop, show_banner

from .bot import Bot
from .game import Game
from .maps import ARENAS
from .render import Renderer

logger = logging.getLogger(__name__)

FPS = 20
FRAME_DUR = 1.0 / FPS
DEMO_OVER_FRAMES = 2 * FPS
INTERACTIVE_OVER_FRAMES = 3 * FPS
INTERACTIVE_MAX_SECONDS = 3600


def _pace(frame_start):
    left = FRAME_DUR - (time.monotonic() - frame_start)
    if left > 0:
        time.sleep(left)


def _apply(game, pid, dx, dy, fire, portal):
    game.move(pid, dx, dy)
    if fire is not None:
        game.fire(pid, fire)
    elif portal is not None:
        game.fire_portal(pid, *portal)


def _run_demo(matrix, duration, start_time, seed=None):
    match = 0
    while time.time() - start_time < duration:
        match_seed = None if seed is None else seed + match
        game = Game(match_seed, arena=match % len(ARENAS))
        bots = (Bot(match_seed), Bot(None if match_seed is None else match_seed + 7))
        renderer = Renderer(match_seed)
        over_frames = 0
        while time.time() - start_time < duration and over_frames < DEMO_OVER_FRAMES:
            if should_stop():
                return
            frame_start = time.monotonic()
            for pid in (0, 1):
                _apply(game, pid, *bots[pid].update(game, pid))
            renderer.observe(game, game.tick())
            matrix.SetImage(renderer.draw(game))
            if game.over:
                over_frames += 1
            _pace(frame_start)
        match += 1


class _Pad:
    """Turns raw controller state into (dx, dy, fire, portal) for P1."""

    def __init__(self):
        self.aiming = False
        self.aim = None

    def read(self, controller, polled, player):
        from src.input.controller import Button, EventType

        pressed = {ev.button for ev in polled if ev.type is EventType.PRESSED}
        fire_held = b_held = False
        try:
            fire_held = controller.is_pressed(Button.A)
            b_held = controller.is_pressed(Button.B)
        except Exception:  # noqa: BLE001 - a flaky controller must never crash a game
            pass
        dx, dy = read_direction(controller, cardinal_only=False) or (0, 0)
        fire = math.atan2(player.fy, player.fx) if (Button.A in pressed or fire_held) else None
        portal = None
        if b_held:
            self.aiming = True
            if dx or dy:
                self.aim = math.atan2(dy, dx)
            dx = dy = 0
        elif self.aiming or Button.B in pressed:
            angle = self.aim if self.aim is not None else math.atan2(player.fy, player.fx)
            portal = (None, angle)
            self.aiming, self.aim = False, None
        return dx, dy, fire, portal


def _aim_facing(game, angle):
    p = game.players[0]
    p.fx, p.fy = math.cos(angle), math.sin(angle)


def _rumble_for(controller, events):
    for e in events:
        if e.kind == "kill" and e.owner == 1:
            safe_rumble(controller, 0.9, 300)
        elif e.kind == "hit" and e.owner == 1:
            safe_rumble(controller, 0.5, 150)
        elif e.kind == "teleport" and e.owner == 0:
            safe_rumble(controller, 0.25, 80)


def _run_interactive(matrix, controller, start_time):
    from src.display._pause import game_should_exit

    show_banner(matrix, ["PORTAL", "READY!"], color=(255, 150, 40), hold=1.0)
    match = 0
    while time.time() - start_time < INTERACTIVE_MAX_SECONDS:
        game, bot, renderer, pad = Game(arena=match % len(ARENAS)), Bot(), Renderer(), _Pad()
        over_frames = 0
        while over_frames < INTERACTIVE_OVER_FRAMES:
            if should_stop() or time.time() - start_time >= INTERACTIVE_MAX_SECONDS:
                return
            frame_start = time.monotonic()
            polled = controller.poll_events()
            if game_should_exit(matrix, controller):
                return
            dx, dy, fire, portal = pad.read(controller, polled, game.players[0])
            if pad.aiming and pad.aim is not None:
                _aim_facing(game, pad.aim)
            _apply(game, 0, dx, dy, fire, portal)
            _apply(game, 1, *bot.update(game, 1))
            events = game.tick()
            renderer.observe(game, events)
            _rumble_for(controller, events)
            matrix.SetImage(renderer.draw(game))
            if game.over:
                over_frames += 1
            _pace(frame_start)
        won = game.winner == 0
        if not show_banner(matrix, ["YOU WIN" if won else "YOU LOSE"], color=(255, 214, 70) if won else (190, 110, 255), hold=1.5):
            return
        match += 1


def run(matrix, duration=60, controller=None):
    """Bot-vs-bot demo without a controller; P1 against the bot with one."""
    start_time = time.time()
    try:
        if controller is None:
            _run_demo(matrix, duration, start_time)
        else:
            _run_interactive(matrix, controller, start_time)
    except Exception as e:  # noqa: BLE001 - a crash must not take down the carousel
        logger.error("Error in portal_arena: %s", e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:  # noqa: BLE001
            pass
