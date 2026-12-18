"""
Death Ball -- two wizards, one ball, floor goals, on the 64x64 panel.

Ported from the Wizard Ball game: goals are pits under grates that stop
wizards but not the ball, and the side walls stop short of the floor so play
wraps through a tunnel. Air jumps cost mana and leave a bubble that kicks the
ball; hold jump to harden it into a wall. Mana only refills on the ground.
First to 3 wins; 2-2 is sudden death.

Controls (INTERACTIVE mode)
- **LEFT / RIGHT** move
- **A / UP** jump; in the air, flap (costs mana). Hold to harden the bubble.
- **DOWN** dive in the air; **DOWN + A** on the ground slides
- **B** blast (costs three flaps)
- **START** pauses (resume / restart / quit); **Start + Select** quits
"""

import logging
import time

from src.display._shared import read_direction, safe_rumble, should_stop, show_banner

from .arena import LEFT, RIGHT
from .bot import Bot
from .inputs import Input
from .render import Renderer
from .world import OVER, TICK_RATE, TIMESTEP, World

logger = logging.getLogger(__name__)

FPS = 30
TICKS_PER_FRAME = TICK_RATE // FPS
FRAME_DUR = 1.0 / FPS
# How long the final score stays up before a demo match restarts.
OVER_HOLD = 2.0


def _frame(world, renderer, think):
    """Runs one frame of ticks; ``think(tick)`` returns both sides' inputs."""
    events = []
    for tick in range(TICKS_PER_FRAME):
        events += world.step(think(tick))
    renderer.observe(events)
    renderer.update(world, FRAME_DUR)
    return events


def _pace(frame_start):
    left = FRAME_DUR - (time.monotonic() - frame_start)
    if left > 0:
        time.sleep(left)


def _run_demo(matrix, duration, start_time, seed=None):
    match = 0
    while time.time() - start_time < duration:
        match_seed = None if seed is None else seed + 2 * match
        world = World()
        renderer = Renderer(world, match_seed)
        bots = (Bot(LEFT, 0.7, match_seed),
                Bot(RIGHT, 0.7, None if seed is None else match_seed + 1))
        over_for = 0.0
        while time.time() - start_time < duration and over_for < OVER_HOLD:
            if should_stop():
                return
            frame_start = time.monotonic()
            _frame(world, renderer, lambda _t: tuple(b.think(world, TIMESTEP) for b in bots))
            matrix.SetImage(renderer.draw(world))
            if world.phase == OVER:
                over_for += FRAME_DUR
            _pace(frame_start)
        match += 1


def _player_input(controller, events):
    """Held controls, plus any press that was released again within the frame."""
    from src.input.controller import Button, EventType

    pressed = {ev.button for ev in events if ev.type is EventType.PRESSED}
    d = read_direction(controller, cardinal_only=False)
    move_x, down = (d[0], d[1] > 0) if d else (0.0, False)

    def held(*buttons):
        return any(controller.is_pressed(b) for b in buttons)

    def tapped(*buttons):
        return any(b in pressed for b in buttons)

    first = Input(move_x, down, held(Button.A, Button.UP) or tapped(Button.A, Button.UP),
                  held(Button.B) or tapped(Button.B))
    rest = first._replace(jump=held(Button.A, Button.UP), blast=held(Button.B))
    return first, rest


def _rumble_for(controller, events):
    for e in events:
        if e.kind == "goal":
            safe_rumble(controller, 0.8 if e.side == LEFT else 0.5, 250)
        elif e.kind == "hurt" and e.side == LEFT:
            safe_rumble(controller, 0.6, 120)
        elif e.kind == "flap_fizzle" and e.side == LEFT:
            safe_rumble(controller, 0.2, 60)


def _run_interactive(matrix, controller):
    from src.display._pause import game_should_exit

    show_banner(matrix, ["DEATH BALL", "A:JUMP B:BLAST"], color=(201, 120, 255), hold=1.5)
    world = World()
    renderer = Renderer(world)
    bot = Bot(RIGHT, 0.6)
    while True:
        if should_stop():
            return
        frame_start = time.monotonic()
        polled = controller.poll_events()
        if game_should_exit(matrix, controller):
            return
        first, rest = _player_input(controller, polled)
        events = _frame(world, renderer,
                        lambda tick: (first if tick == 0 else rest, bot.think(world, TIMESTEP)))
        _rumble_for(controller, events)
        matrix.SetImage(renderer.draw(world))
        if world.phase == OVER:
            won = world.winner == LEFT
            safe_rumble(controller, 1.0 if won else 0.6, 300)
            show_banner(matrix, ["YOU WIN!" if won else "YOU LOSE", "%d-%d" % tuple(world.score)],
                        color=(77, 255, 136) if won else (255, 90, 90), hold=2.0)
            return
        _pace(frame_start)


def run(matrix, duration=60, controller=None):
    """Bot-vs-bot demo without a controller; player vs bot with one."""
    start_time = time.time()
    try:
        if controller is None:
            _run_demo(matrix, duration, start_time)
        else:
            _run_interactive(matrix, controller)
    except Exception as e:
        logger.error("Error in death_ball: %s", e, exc_info=True)
    finally:
        try:
            matrix.Clear()
        except Exception:
            pass
