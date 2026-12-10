"""Death Ball: court, mana rules, bubbles, scoring, bots, rendering and run loops."""

import math
from unittest.mock import create_autospec

import pytest

from src.display import death_ball as db
from src.display.death_ball import world as W
from src.display.death_ball.arena import GOAL_WIDTH, GOAL_X, LEFT, RIGHT, Arena
from src.display.death_ball.bot import Bot
from src.display.death_ball.events import Event
from src.display.death_ball.inputs import Input, InputState
from src.display.death_ball.render import POSES, Renderer
from src.display.death_ball.wizard import BLAST_COST, FLAP_COST, MAX_MANA, Wizard
from src.input.controller import Button, Controller, EventType, InputEvent
from src.simulator.matrix import RGBMatrix

IDLE = (Input(), Input())


def _playing_world():
    world = W.World()
    world.phase = W.PLAYING
    return world


def _step(world, left=Input(), right=Input(), ticks=1):
    events = []
    for _ in range(ticks):
        events += world.step((left, right))
    return events


def _kinds(events):
    return [e.kind for e in events]


def _airborne(world, side=LEFT, y=30.0):
    w = world.wizards[side]
    w.x, w.y, w.vy, w.grounded, w.coyote = 32.0, y, 0.0, False, 0.0
    return w


def _tap_jump(world, side=LEFT, down=False):
    """Press then release jump, so the next tap is a fresh press."""
    press = Input(jump=True, down=down)
    pair = (press, Input()) if side == LEFT else (Input(), press)
    events = world.step(pair)
    events += _step(world, ticks=int(0.2 * W.TICK_RATE))
    return events


# -- mana -----------------------------------------------------------------

def test_full_bar_is_five_flaps_then_fizzle():
    world = _playing_world()
    w = _airborne(world, y=40.0)
    world.ball.x, world.ball.y = 5.0, 50.0
    flaps = 0
    for _ in range(5):
        w.vy = 0.0
        events = _tap_jump(world)
        flaps += _kinds(events).count("flap")
        w.y = 40.0
    assert flaps == 5
    assert w.mana == pytest.approx(0.0)
    w.vy = 0.0
    events = _tap_jump(world)
    assert "flap_fizzle" in _kinds(events)
    assert "flap" not in _kinds(events)


def test_mana_refills_only_on_the_ground():
    arena = Arena()
    w = Wizard(LEFT, (20.0, 40.0))
    w.grounded, w.mana = False, 0.0
    state = InputState()
    for _ in range(10):
        state.update(Input())
        w.step(state, arena, W.TIMESTEP)
        w.y, w.vy, w.grounded = 40.0, 0.0, False
    assert w.mana == 0.0
    w.x, w.y, w.grounded = 20.0, 0.0, True
    for _ in range(W.TICK_RATE * 4):
        state.update(Input())
        w.step(state, arena, W.TIMESTEP)
    assert w.mana == MAX_MANA


def test_ground_jump_is_free():
    world = _playing_world()
    events = _step(world, Input(jump=True))
    assert "jump" in _kinds(events) or "lift" in _kinds(events)
    assert world.wizards[LEFT].mana == MAX_MANA


def test_blast_costs_three_flaps_and_fizzles_when_short():
    assert BLAST_COST == 3 * FLAP_COST
    world = _playing_world()
    w = world.wizards[LEFT]
    assert "blast" in _kinds(_step(world, Input(blast=True)))
    assert w.mana == pytest.approx(MAX_MANA - BLAST_COST, abs=1.0)
    w.mana, w.blast_cooldown = BLAST_COST - 1.0, 0.0
    _step(world)
    assert "blast_fizzle" in _kinds(_step(world, Input(blast=True)))


def test_blast_shoves_ball_and_knocks_back_foe():
    world = _playing_world()
    me, foe = world.wizards
    me.x, foe.x = 30.0, 36.0
    world.ball.x, world.ball.y = 34.0, 4.0
    events = _step(world, Input(blast=True))
    assert "hurt" in _kinds(events)
    assert foe.stun > 0.0 and foe.vx > 0.0
    assert world.ball.vx > 0.0 and world.ball.last_touch == LEFT


# -- moves and court --------------------------------------------------------

def test_down_and_jump_on_the_ground_slides():
    world = _playing_world()
    events = _step(world, Input(move_x=1.0, down=True, jump=True))
    w = world.wizards[LEFT]
    assert "slide" in _kinds(events)
    assert w.sliding() and w.vx > 0.0 and w.height() < 6.0


def test_dive_falls_faster():
    world = _playing_world()
    a, b = world.wizards
    for w in (a, b):
        _airborne(world, w.side, y=40.0)
    a.x, b.x = 10.0, 54.0
    _step(world, Input(down=True), Input(), ticks=20)
    assert a.y < b.y


def test_wizard_wraps_through_the_floor_tunnel():
    world = _playing_world()
    w = world.wizards[LEFT]
    w.x = 1.0
    for _ in range(W.TICK_RATE):
        _step(world, Input(move_x=-1.0))
        if w.x > 32.0:
            break
    assert w.x > 50.0 and w.y == 0.0


def test_side_walls_block_above_the_tunnel():
    world = _playing_world()
    w = _airborne(world, y=30.0)
    w.x = 3.0
    for _ in range(20):
        w.vy = 0.0
        _step(world, Input(move_x=-1.0))
        w.y = 30.0
    assert w.x == pytest.approx(2.0)


def test_grate_holds_wizards_over_the_pit():
    world = _playing_world()
    w = world.wizards[LEFT]
    w.x, w.y = GOAL_X[LEFT] + GOAL_WIDTH / 2, 0.0
    _step(world, ticks=W.TICK_RATE)
    assert w.y == 0.0 and w.grounded


@pytest.mark.parametrize("defender, toucher, own", [(LEFT, RIGHT, False), (LEFT, LEFT, True), (RIGHT, LEFT, False)])
def test_ball_through_the_grate_scores(defender, toucher, own):
    world = _playing_world()
    world.ball.x = GOAL_X[defender] + GOAL_WIDTH / 2
    world.ball.y, world.ball.last_touch = 6.0, toucher
    for w in world.wizards:
        w.x = 32.0
    events = []
    for _ in range(W.TICK_RATE):
        events += _step(world)
        if world.phase == W.SCORED:
            break
    goals = [e for e in events if e.kind == "goal"]
    assert len(goals) == 1
    assert goals[0].side == 1 - defender and goals[0].own_goal is own
    assert world.score[1 - defender] == 1


def test_sudden_death_at_two_all_and_match_over_at_three():
    world = _playing_world()
    world.score = [2, 1]
    world.phase, world.scorer, world.remaining = W.SCORED, RIGHT, W.TIMESTEP / 2
    world.score[RIGHT] = 2
    assert "sudden_death" in _kinds(_step(world))
    assert world.phase == W.COUNTDOWN_PHASE and world.sudden_death()
    world.phase, world.scorer, world.remaining = W.SCORED, LEFT, W.TIMESTEP / 2
    world.score[LEFT] = 3
    events = _step(world)
    assert "match_over" in _kinds(events)
    assert world.phase == W.OVER and world.winner == LEFT


def test_countdown_then_kickoff():
    world = W.World()
    events = _step(world, ticks=int(W.COUNTDOWN * W.TICK_RATE) + 1)
    assert [e.value for e in events if e.kind == "countdown"] == [2, 1]
    assert _kinds(events)[-1] == "kickoff" and world.phase == W.PLAYING


def test_ground_jump_under_the_ball_lifts_it():
    world = _playing_world()
    w = world.wizards[LEFT]
    world.ball.x, world.ball.y = w.x + 3.0, 1.8
    events = _step(world, Input(jump=True))
    assert "lift" in _kinds(events)
    assert world.ball.vy > 0.0 and world.ball.last_touch == LEFT


# -- bubbles ----------------------------------------------------------------

def test_held_flap_hardens_and_release_pops():
    world = _playing_world()
    _airborne(world, y=40.0)
    events = _step(world, Input(jump=True), ticks=int(0.25 * W.TICK_RATE))
    assert "flap" in _kinds(events) and "bubble_harden" in _kinds(events)
    assert world.bubbles[0].hard
    assert "bubble_pop" in _kinds(_step(world))
    assert world.bubbles == []


def test_soft_bubble_kicks_ball_and_pops():
    world = _playing_world()
    world._spawn_bubble(LEFT, 32.0, 20.0, False, [])
    world.held = [None, None]
    world.bubbles[0].age = 1.0
    world.ball.x, world.ball.y, world.ball.vy = 32.0, 28.0, -10.0
    events = []
    for _ in range(W.TICK_RATE // 2):
        events += _step(world)
        if "bubble_hit" in _kinds(events):
            break
    assert "bubble_pop" in _kinds(events) and world.bubbles == []
    assert world.ball.vy > 0.0 and world.ball.last_touch == LEFT


def test_hard_bubble_bounces_ball_and_survives():
    world = _playing_world()
    world._spawn_bubble(RIGHT, 32.0, 20.0, False, [])
    b = world.bubbles[0]
    b.hard, b.age = True, 1.0
    world.ball.x, world.ball.y, world.ball.vy = 32.0, 28.0, -40.0
    events = []
    for _ in range(W.TICK_RATE // 2):
        events += world.step((Input(), Input(jump=True)))
        if "bubble_hit" in _kinds(events):
            break
    assert any(e.kind == "bubble_hit" and e.hard for e in events)
    assert world.bubbles == [b] and world.ball.vy > 0.0


def test_at_most_two_bubbles_per_side():
    world = _playing_world()
    events = []
    for i in range(3):
        world._spawn_bubble(LEFT, 10.0 + i * 15.0, 40.0, False, events)
    assert [b.x for b in world.bubbles] == [25.0, 40.0]
    assert _kinds(events) == ["bubble_pop"]


# -- bots -------------------------------------------------------------------

@pytest.mark.parametrize("seed", [0, 1, 2])
def test_seeded_bot_matches_finish(seed):
    world = W.World()
    bots = (Bot(LEFT, 0.7, seed), Bot(RIGHT, 0.7, seed + 100))
    for _ in range(W.TICK_RATE * 150):
        world.step(tuple(b.think(world, W.TIMESTEP) for b in bots))
        assert world.is_finite()
        if world.phase == W.OVER:
            break
    assert world.phase == W.OVER and max(world.score) == W.WIN_SCORE


def test_bot_does_not_flap_without_mana():
    world = _playing_world()
    w = _airborne(world, RIGHT, y=10.0)
    w.mana = FLAP_COST - 1.0
    world.ball.x, world.ball.y = w.x - 2.0, 30.0
    bot = Bot(RIGHT, 1.0, 0)
    assert not any(bot.think(world, W.TIMESTEP).jump for _ in range(20))


def test_bot_climbs_to_a_ball_resting_on_a_ledge():
    world = _playing_world()
    events = []
    bots = (Bot(LEFT, 1.0, 3), None)
    world.wizards[RIGHT].x = 60.0
    for _ in range(W.TICK_RATE * 8):
        events += world.step((bots[0].think(world, W.TIMESTEP), Input()))
        if world.ball.last_touch == LEFT:
            break
    assert world.ball.last_touch == LEFT


# -- rendering --------------------------------------------------------------

def test_renderer_draws_every_pose_and_event():
    world = _playing_world()
    renderer = Renderer(world, 0)
    kinds = ["jump", "slide", "land", "lift", "flap", "flap_fizzle", "blast_fizzle", "blast",
             "hurt", "touch", "bounce", "bump", "bubble_hit", "bubble_pop", "wrap", "goal",
             "sudden_death", "countdown", "kickoff", "match_over", "bubble_harden"]
    renderer.observe([Event(k, LEFT, 20.0, 10.0, value=100.0, hard=True) for k in kinds])
    world._spawn_bubble(LEFT, 20.0, 30.0, True, [])
    for pose in POSES:
        renderer.pose = lambda _w, _s, pose=pose: pose
        renderer.update(world, 1 / 30)
        img = renderer.draw(world)
        assert img.size == (64, 64) and img.getbbox() is not None


def test_countdown_and_over_screens_render():
    world = W.World()
    renderer = Renderer(world, 0)
    assert renderer.draw(world).getpixel((28, 26)) != renderer.background.getpixel((28, 26))
    world.phase, world.winner = W.OVER, RIGHT
    renderer.update(world, 1 / 30)
    assert renderer.draw(world).size == (64, 64)


# -- run loops --------------------------------------------------------------

def _controller(frames, held=(), quit_requested=False):
    controller = create_autospec(Controller, instance=True)
    controller.poll_events.side_effect = frames
    controller.is_pressed.side_effect = lambda b: quit_requested or b in held
    controller.start_hold_seconds.return_value = 0
    controller.get_direction.return_value = None
    return controller


def _patch_loop(monkeypatch, frames, world=None):
    stops = iter([False] * frames + [True])
    monkeypatch.setattr(db, "should_stop", lambda: next(stops))
    monkeypatch.setattr(db.time, "sleep", lambda _: None)
    monkeypatch.setattr(db, "show_banner", lambda *a, **k: None)
    if world is not None:
        monkeypatch.setattr(db, "World", lambda: world)

    class Idle:
        def __init__(self, *a, **k):
            pass

        def think(self, *_):
            return Input()
    monkeypatch.setattr(db, "Bot", Idle)


@pytest.mark.parametrize("button", [Button.A, Button.UP])
def test_interactive_tap_reaches_the_sim_within_one_frame(monkeypatch, button):
    world = _playing_world()
    _patch_loop(monkeypatch, 2, world)
    matrix = create_autospec(RGBMatrix, instance=True)
    controller = _controller([[InputEvent(button, EventType.PRESSED, 0)], []])
    db._run_interactive(matrix, controller)
    assert world.wizards[LEFT].vy > 0.0
    assert matrix.SetImage.call_count == 2


def test_interactive_blast_press(monkeypatch):
    world = _playing_world()
    _patch_loop(monkeypatch, 1, world)
    controller = _controller([[InputEvent(Button.B, EventType.PRESSED, 0)]])
    db._run_interactive(create_autospec(RGBMatrix, instance=True), controller)
    assert world.wizards[LEFT].mana < MAX_MANA - BLAST_COST + 1.0


def test_interactive_quit(monkeypatch):
    _patch_loop(monkeypatch, 5)
    matrix = create_autospec(RGBMatrix, instance=True)
    db._run_interactive(matrix, _controller([[]] * 5, quit_requested=True))
    matrix.SetImage.assert_not_called()


def test_interactive_match_over_shows_result(monkeypatch):
    world = _playing_world()
    world.phase, world.scorer, world.remaining = W.SCORED, LEFT, W.TIMESTEP
    world.score = [3, 1]
    _patch_loop(monkeypatch, 3, world)
    banners = []
    monkeypatch.setattr(db, "show_banner", lambda m, lines, **k: banners.append(lines))
    db._run_interactive(create_autospec(RGBMatrix, instance=True), _controller([[]] * 3))
    assert banners[-1] == ["YOU WIN!", "3-1"]


@pytest.mark.parametrize("interactive", [False, True])
def test_run_renders_and_clears_matrix(monkeypatch, interactive):
    _patch_loop(monkeypatch, 2)
    matrix = create_autospec(RGBMatrix, instance=True)
    controller = _controller([[], []]) if interactive else None
    db.run(matrix, duration=10, controller=controller)
    assert matrix.SetImage.call_count == 2
    assert matrix.SetImage.call_args.args[0].getbbox() is not None
    matrix.Clear.assert_called_once()


def test_frame_runs_fixed_ticks():
    assert db.TICKS_PER_FRAME * db.FPS == W.TICK_RATE
    world = W.World()
    db._frame(world, Renderer(world, 0), lambda _t: IDLE)
    assert world.tick == db.TICKS_PER_FRAME
    assert math.isclose(world.remaining, W.COUNTDOWN - db.TICKS_PER_FRAME * W.TIMESTEP)
