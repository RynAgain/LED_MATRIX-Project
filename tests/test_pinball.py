"""Pinball: geometry, physics invariants, rules, autopilot and run loops."""

import math
import random
from unittest.mock import create_autospec

import pytest
from PIL import Image

import src.display.pinball as pb
from src.input.controller import Button, Controller, EventType, InputEvent


def _game(seed=0):
    game = pb.PinballGame(random.Random(seed))
    game.balls.clear()
    return game


def _field_ball(game, x, y, vx=0.0, vy=0.0):
    b = pb.Ball(x, y, state="field")
    b.vx, b.vy = vx, vy
    game.balls.append(b)
    return b


def _seg_dist(px, py, c):
    _, x1, y1, x2, y2 = c[:5]
    dx, dy = x2 - x1, y2 - y1
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - x1 - t * dx, py - y1 - t * dy)


def _crosses(a, b, c, d):
    def o(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return o(c, d, a) * o(c, d, b) < 0 and o(a, b, c) * o(a, b, d) < 0


def _solid_segments(game):
    for c in pb.COLLIDERS:
        if c[0] != pb.SEG:
            continue
        tag = c[6]
        if tag and tag[0] == "oneway":
            continue
        if tag and tag[0] == "target" and not game.targets_up[tag[1]]:
            continue
        yield c


# --- geometry -------------------------------------------------------------------

def test_colliders_are_well_formed_and_binned():
    for c in pb.COLLIDERS:
        if c[0] == pb.SEG:
            assert c[9] > 0
        else:
            assert c[3] > 0
    assert len(pb.BANDS) * pb.BAND >= pb.PF_H
    assert sum(len(b) for b in pb.BANDS) >= len(pb.COLLIDERS)


def test_sling_kicks_point_up_and_into_the_table():
    (lx, ly), (rx, ry) = pb.SLING_NORMALS
    assert lx > 0 and ly < 0
    assert rx < 0 and ry < 0
    assert math.isclose(lx, -rx) and math.isclose(ly, ry)


@pytest.mark.parametrize("side", [0, 1])
def test_ball_fits_between_sling_and_inlane_guide(side):
    tip = pb.SLINGS[side][2]
    x0 = 1 + pb.OUTLANE_L - 1 if side == 0 else pb.OUTLANE_R
    guide = [c for c in pb.COLLIDERS if c[0] == pb.SEG and c[6] is None
             and math.isclose(c[1], x0) and c[2] == 158]
    assert guide
    gap = _seg_dist(*tip, guide[0]) - 2 * pb.WALL_HALF
    assert gap > 2 * pb.R + 0.5


def test_flipper_rest_and_up_angles_mirror():
    left, right = pb.Flipper(pb.FLIP_L_PIVOT, "L"), pb.Flipper(pb.FLIP_R_PIVOT, "R")
    assert math.isclose(left.tip()[1], right.tip()[1])
    assert left.tip()[0] - pb.FLIP_L_PIVOT[0] == pytest.approx(pb.FLIP_R_PIVOT[0] - right.tip()[0])


# --- physics regressions ----------------------------------------------------------

@pytest.mark.parametrize("y", range(50, 180, 8))
def test_field_ball_cannot_enter_plunger_lane(y):
    game = _game()
    b = _field_ball(game, pb.LANE_X - 3, y, vx=pb.MAX_SPEED)
    for _ in range(20):
        game.update()
        if b.state != "field":
            break
        assert b.x < pb.LANE_X


def test_sling_kick_does_not_push_ball_through_lane_wall():
    game = _game()
    nx, ny = pb.SLING_NORMALS[1]
    (ax, ay), _, (cx, cy) = pb.SLINGS[1]
    mx, my = (ax + cx) / 2, (ay + cy) / 2
    b = _field_ball(game, mx + nx * 2.2, my + ny * 2.2, vx=-nx * 4, vy=-ny * 4)
    for _ in range(40):
        game.update()
        if b.state != "field":
            break
        assert b.x < pb.LANE_X
    assert game.sling_flash[1] > 0 or game.score >= pb.SLING_PTS


def test_speed_is_capped_outside_the_plunger_lane():
    game = _game()
    b = _field_ball(game, 30, 100, vx=40, vy=-40)
    game.update()
    assert b.speed <= pb.MAX_SPEED + 1e-9


def test_plunge_reaches_the_field_through_the_gate():
    game = pb.PinballGame(random.Random(1))
    assert game.release_plunger(pb.PLUNGER_MAX)
    b = game.balls[0]
    for _ in range(pb.FPS * 3):
        game.update()
        if b.x < pb.LANE_X - 2:
            break
    assert b.state == "field" and b.x < pb.LANE_X


def test_gate_blocks_a_field_ball_heading_into_the_lane():
    game = _game()
    x1, y1, x2, y2 = pb.GATE
    b = _field_ball(game, (x1 + x2) / 2 - 1.5, (y1 + y2) / 2 - 1.0, vx=3, vy=2)
    for _ in range(10):
        game.update()
        assert not (b.x > pb.LANE_X and b.y > y1)


def test_weak_plunge_is_ignored():
    game = pb.PinballGame(random.Random(0))
    assert not game.release_plunger(pb.PLUNGER_MIN - 0.1)
    assert game.plunger_ball() is not None


@pytest.mark.parametrize("i", range(3))
def test_target_reflects_ball_and_drops(i):
    game = _game()
    b = _field_ball(game, pb.TARGET_XS[i], pb.TARGET_Y + 6, vy=-pb.MAX_SPEED)
    for _ in range(4):
        game.update()
    assert not game.targets_up[i]
    assert b.vy > 0 and b.y > pb.TARGET_Y
    assert game.score >= pb.TARGET_PTS


def test_max_speed_ball_never_tunnels_through_solid_walls():
    rng = random.Random(7)
    for _ in range(200):
        game = _game()
        a = rng.uniform(0, 2 * math.pi)
        b = _field_ball(game, rng.uniform(8, 50), rng.uniform(40, 160),
                        pb.MAX_SPEED * math.cos(a), pb.MAX_SPEED * math.sin(a))
        if any(_seg_dist(b.x, b.y, c) < pb.R + pb.WALL_HALF for c in pb.COLLIDERS if c[0] == pb.SEG):
            continue
        for _ in range(15):
            p = (b.x, b.y)
            segs = list(_solid_segments(game))
            game.update()
            if b.state != "field" or b not in game.balls:
                break
            for c in segs:
                assert not _crosses(p, (b.x, b.y), c[1:3], c[3:5]), c


@pytest.mark.parametrize("side", ["L", "R"])
@pytest.mark.parametrize("wait", [6, 9, 12])
def test_flipper_shot_respects_speed_cap(side, wait):
    game = pb._cradled_game(side)
    b = game.balls[0]
    assert b.on_flipper == side
    for _ in range(wait):
        game.update()
    peak, rise = 0.0, 0.0
    for i in range(10):
        game.update(side == "L", side == "R")
        peak, rise = max(peak, b.speed), min(rise, b.vy)
    assert rise < -3
    assert peak <= pb.MAX_SPEED + 1e-9


def test_target_does_not_pop_up_through_a_ball():
    game = _game()
    game.targets_up = [False, False, False]
    b = _field_ball(game, pb.TARGET_XS[0], pb.TARGET_Y)
    game._raise_targets()
    assert game.targets_up == [False, True, True] and game.raise_pending
    b.x, b.y = 50, 120
    game.update()
    assert game.targets_up == [True, True, True] and not game.raise_pending


def test_ball_search_frees_a_resting_ball():
    game = _game()
    b = _field_ball(game, 30, 100)
    game.flippers["L"].active = False
    pb.GRAVITY, saved = 0.0, pb.GRAVITY
    try:
        for _ in range(pb.FPS * 2 + 2):
            game.update()
    finally:
        pb.GRAVITY = saved
    assert b.vy < 0


def test_camera_is_float_and_keeps_ball_on_screen():
    game = pb.PinballGame(random.Random(3))
    pilot = pb.Autopilot(random.Random(4))
    for _ in range(pb.FPS * 60):
        game.update(*pilot.control(game))
        live = [b for b in game.balls if b.state != "held"]
        if game.game_over or not live:
            continue
        low = max(live, key=lambda b: b.y)
        assert isinstance(game.cam_y, float)
        assert -pb.R <= low.y - game.cam_y <= pb.VIEW + pb.R


# --- rules --------------------------------------------------------------------------

def _hold_in_saucer(game):
    b = _field_ball(game, *pb.SAUCER)
    b.state = "held"
    game._release_saucer(b)
    return b


def test_lock_lock_multiball_then_jackpot():
    game = _game()
    keeper = _field_ball(game, 30, 100)
    game.lock_lit = True
    _hold_in_saucer(game)
    assert game.locked == 1 and not game.lock_lit
    game.lock_lit = True
    _hold_in_saucer(game)
    assert game.locked == 2
    game.lock_lit = True
    b = _hold_in_saucer(game)
    assert game.multiball and game.autoplunge == pb.MULTIBALL_BALLS - 1
    assert b.state == "field" and keeper in game.balls
    before = game.score
    b.saucer_cd = 0
    b.state = "held"
    game._release_saucer(b)
    assert game.score - before == pb.JACKPOT_PTS * 2


def test_locking_the_last_ball_serves_a_new_one():
    game = _game()
    game.lock_lit = True
    _hold_in_saucer(game)
    assert game.plunger_ball() is not None


def test_dropping_all_targets_lights_lock():
    game = _game()
    for i in range(3):
        game._on_hit(pb.Ball(state="field"), ("target", i), 2.0, 0.0, 1.0)
    assert game.lock_lit and game.banner == "LOCK LIT"
    assert game.score == 3 * pb.TARGET_PTS + pb.TARGETS_DONE_PTS
    for _ in range(pb.FPS * 2):
        game.update()
    assert all(game.targets_up)


def test_multiball_autoplunges_extra_balls():
    game = pb.PinballGame(random.Random(2))
    game.release_plunger(pb.PLUNGER_MAX)
    game.multiball = True
    game.autoplunge = 2
    seen = 0
    for _ in range(pb.FPS * 8):
        game.update(True, True)
        seen = max(seen, len(game.field_balls()))
    assert game.autoplunge == 0 and seen >= 2


def test_kickback_fires_once_and_bottom_lanes_relight_it():
    game = _game()
    b = _field_ball(game, pb.OUTLANE_L - 2, 155, vy=3)
    game._sensors(b, b.y - 1)
    assert b.vy == -pb.KICKBACK_V and not game.kickback
    for i in range(len(pb.BOTTOM_LANES)):
        game._roll_over(b, "bottom", i)
    assert game.kickback


def test_ball_save_returns_the_ball():
    game = _game()
    game.ball_save = 10
    _field_ball(game, 30, pb.DRAIN_Y + 1, vy=2)
    game.update()
    assert game.balls_left == pb.BALLS_PER_GAME
    assert game.plunger_ball() is not None and game.banner == "BALL SAVED"


def test_drain_pays_bonus_times_multiplier():
    game = _game()
    game.bonus_units, game.bonus_mult = 4, 3
    _field_ball(game, 30, pb.DRAIN_Y + 1, vy=2)
    game.update()
    assert game.score == 4 * 100 * 3
    assert game.balls_left == pb.BALLS_PER_GAME - 1 and game.bonus_mult == 1


def test_tilt_kills_flippers_and_bonus():
    game = _game()
    _field_ball(game, 30, 100)
    game.bonus_units = 9
    for _ in range(pb.TILT_LIMIT):
        game.nudge(1, 0)
    assert game.tilt and game.banner == "TILT"
    game.update(True, True)
    assert not game.flippers["L"].active and not game.flippers["R"].active
    game.balls[0].y = pb.DRAIN_Y + 1
    game.update()
    assert game.score == 0 and not game.tilt


def test_nudge_warning_decays():
    game = _game()
    _field_ball(game, 30, 100)
    game.nudge(1, 0)
    for _ in range(pb.NUDGE_DECAY + 1):
        game._timers()
    assert game.nudges == 0


def test_game_over_is_terminal():
    game = _game()
    game.balls_left = 1
    _field_ball(game, 30, pb.DRAIN_Y + 1, vy=2)
    game.update()
    assert game.game_over
    score = game.score
    for _ in range(10):
        game.update(True, True)
        game.charge_plunger()
        game.nudge(1, 0)
    assert game.score == score and game.over_timer == 10


def test_skill_shot_and_lane_multiplier():
    game = _game()
    b = _field_ball(game, 30, 20)
    b.skill = True
    game.skill_lane = 1
    game._roll_over(b, "top", 1)
    assert game.score == pb.SKILL_PTS + pb.LANE_PTS and game.banner == "SKILL SHOT"
    game._roll_over(b, "top", 0)
    game._roll_over(b, "top", 2)
    assert game.bonus_mult == 2 and not any(game.top_lit)


def test_flippers_rotate_lit_lanes():
    game = _game()
    game.top_lit = [True, False, False]
    game.update(flip_l=True)
    assert game.top_lit == [False, False, True]
    game.update(flip_l=True)
    assert game.top_lit == [False, False, True]
    game.update()
    game.update(flip_r=True)
    assert game.top_lit == [True, False, False]


def test_orbit_scores_after_a_fast_spinner_pass():
    game = _game()
    b = _field_ball(game, 5, pb.SPINNER_Y + 1, vy=-4)
    b.y = pb.SPINNER_Y - 1
    game._sensors(b, pb.SPINNER_Y + 1)
    assert b.orbit_until > game.tick
    b.x, b.y = 50, 20
    game._sensors(b, 20)
    assert game.orbits == 1 and game.score == pb.ORBIT_PTS


def test_saucer_captures_slow_ball():
    game = _game()
    b = _field_ball(game, pb.SAUCER[0], pb.SAUCER[1], vy=0.5)
    game.update()
    assert b.state == "held"
    for _ in range(pb.SAUCER_HOLD):
        game.update()
    assert b.state == "field" and game.score >= pb.SAUCER_PTS


# --- rendering --------------------------------------------------------------------------

def test_render_is_64x64_rgb_with_and_without_game_over():
    game = pb.PinballGame(random.Random(0))
    img = game.draw()
    assert isinstance(img, Image.Image) and img.size == (64, 64) and img.mode == "RGB"
    game.game_over, game.high_score = True, 1234
    assert game.draw().size == (64, 64)


def test_render_scrolls_with_camera():
    game = pb.PinballGame(random.Random(0))
    game.cam_y = 0.0
    top = game.draw().tobytes()
    game.cam_y = float(pb.PF_H - pb.VIEW)
    assert game.draw().tobytes() != top


# --- autopilot and soak ------------------------------------------------------------------

def test_aim_table_finds_shots_for_both_flippers():
    table = pb.aim_table()
    for side in ("L", "R"):
        assert table[side] and all(table[side].values())
    assert table["plunge"]


@pytest.mark.parametrize("seed", [0, 5])
def test_autopilot_soak_keeps_invariants(seed):
    game = pb.PinballGame(random.Random(seed))
    pilot = pb.Autopilot(random.Random(seed + 100))
    frames = 0
    while not game.game_over and frames < pb.FPS * 60 * 15:
        prev = {id(b): (b.x, b.y, b.state) for b in game.balls}
        game.update(*pilot.control(game))
        frames += 1
        for b in game.field_balls():
            assert 1 <= b.x <= pb.PF_W - 1 and 0 <= b.y <= pb.PF_H
            if b.x < pb.LANE_X:
                assert b.speed <= pb.MAX_SPEED + 1e-6
            px, py, st = prev.get(id(b), (b.x, b.y, "new"))
            if st == "field" and px < pb.LANE_X and b.y > 42:
                assert b.x <= pb.LANE_X
    assert game.game_over
    assert game.score > 0 and len(game.drains) >= pb.BALLS_PER_GAME


# --- run loops ----------------------------------------------------------------------------

def _matrix():
    from src.simulator.matrix import RGBMatrix
    return create_autospec(RGBMatrix, instance=True)


def test_demo_paces_with_interruptible_sleep_and_stops(monkeypatch):
    stops = iter([False] * 5 + [True])
    sleeps = []
    monkeypatch.setattr(pb, "_session", None)
    monkeypatch.setattr(pb, "should_stop", lambda: next(stops))
    monkeypatch.setattr(pb, "interruptible_sleep", lambda s: sleeps.append(s) or True)
    monkeypatch.setattr(pb.time, "sleep", lambda s: pytest.fail("blocking sleep"))
    matrix = _matrix()
    pb.run(matrix, duration=60)
    assert matrix.SetImage.call_count == 5
    assert len(sleeps) == 5 and all(0 < s <= 1 / pb.FPS for s in sleeps)
    matrix.Clear.assert_called_once()


def test_demo_stops_when_sleep_is_interrupted(monkeypatch):
    monkeypatch.setattr(pb, "_session", None)
    monkeypatch.setattr(pb, "should_stop", lambda: False)
    monkeypatch.setattr(pb, "interruptible_sleep", lambda s: False)
    matrix = _matrix()
    pb._run_demo(matrix, 60)
    assert matrix.SetImage.call_count == 1


def test_demo_game_continues_across_slots(monkeypatch):
    monkeypatch.setattr(pb, "_session", None)
    monkeypatch.setattr(pb, "should_stop", lambda: False)
    monkeypatch.setattr(pb, "interruptible_sleep", lambda s: True)
    pb._run_demo(_matrix(), 0.05)
    game = pb._session["game"]
    ticks = game.tick
    pb._run_demo(_matrix(), 0.05)
    assert pb._session["game"] is game and game.tick > ticks


def test_demo_restarts_after_game_over_screen(monkeypatch):
    monkeypatch.setattr(pb, "should_stop", lambda: False)
    monkeypatch.setattr(pb, "interruptible_sleep", lambda s: True)
    old = pb.PinballGame(random.Random(0))
    old.game_over, old.score, old.over_timer = True, 999, pb.GAME_OVER_FRAMES
    monkeypatch.setattr(pb, "_session", {"game": old, "pilot": pb.Autopilot(), "hi": 0})
    pb._run_demo(_matrix(), 0.05)
    assert pb._session["game"] is not old and pb._session["hi"] == 999


def _run_control_frames(monkeypatch, game, events, held=()):
    controller = create_autospec(Controller, instance=True)
    controller.poll_events.side_effect = events
    controller.is_pressed.side_effect = lambda button: button in held
    controller.start_hold_seconds.return_value = 0
    frames = iter([False] * len(events) + [True])
    monkeypatch.setattr(pb, "should_stop", lambda: next(frames))
    monkeypatch.setattr(pb, "PinballGame", lambda: game)
    monkeypatch.setattr(pb, "interruptible_sleep", lambda s: True)
    matrix = _matrix()
    pb.run(matrix, controller=controller)
    return controller, matrix


def _press(button, kind=EventType.PRESSED):
    return InputEvent(button, kind, 0.0)


def test_held_flippers_stay_up(monkeypatch):
    game = pb.PinballGame(random.Random(0))
    _, matrix = _run_control_frames(monkeypatch, game, [[], []], held=(Button.LEFT, Button.RIGHT))
    assert game.flippers["L"].active and game.flippers["R"].active
    assert matrix.SetImage.call_count == 2
    assert matrix.SetImage.call_args.args[0].size == (64, 64)


def test_hold_and_release_a_plunges(monkeypatch):
    game = pb.PinballGame(random.Random(0))
    events = [[_press(Button.A)]] + [[] for _ in range(30)] + [[_press(Button.A, EventType.RELEASED)], []]
    _run_control_frames(monkeypatch, game, events)
    assert game.plunger_ball() is None and game.field_balls()


def test_tilt_rumbles_once(monkeypatch):
    game = _game()
    _field_ball(game, 30, 100)
    game.nudges = pb.TILT_LIMIT - 1
    controller, _ = _run_control_frames(monkeypatch, game, [[_press(Button.B)], [], []])
    assert game.tilt
    controller.rumble.assert_called_once_with(1.0, 80)


def test_start_select_quits_interactive(monkeypatch):
    game = pb.PinballGame(random.Random(0))
    _, matrix = _run_control_frames(monkeypatch, game, [[], [], []], held=(Button.START, Button.SELECT))
    assert matrix.SetImage.call_count == 0
    matrix.Clear.assert_called_once()


def test_run_clears_matrix_after_an_error(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(pb, "_run_demo", boom)
    matrix = _matrix()
    pb.run(matrix)
    matrix.Clear.assert_called_once()
