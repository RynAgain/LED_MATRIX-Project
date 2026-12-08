"""Tests for the 8-ball billiards demo.

Physics (``Table``), AI (``ghost_shots``/``Planner``) and rules (``Game``) never
draw, so they are checked headlessly with seeded RNGs.
"""

import math
import random

import pytest

from src.display import billiards as b
from src.display.billiards import (
    Ball, Game, MID_X, MID_Y, POCKETS, R, Table, X0, X1, Y0, Y1,
    ghost_shots, place_cue_ball, rack, speed_for_distance, _roll_distance,
)


def _table(*balls):
    return Table([Ball(i, x, y) for i, x, y in balls])


def _energy(t):
    return sum(x.vx ** 2 + x.vy ** 2 for x in t.active())


def _assert_on_cloth_and_apart(t):
    live = t.active()
    for ball in live:
        assert X0 <= ball.x <= X1 and Y0 <= ball.y <= Y1
    for i, a in enumerate(live):
        for c in live[i + 1:]:
            assert math.hypot(a.x - c.x, a.y - c.y) >= 2 * R - 0.05


# -- physics ---------------------------------------------------------------
def test_head_on_hit_passes_the_speed_to_the_object_ball():
    t = _table((0, 20, MID_Y), (1, 30, MID_Y))
    t.shoot(0.0, 2.0)
    for _ in range(8):
        t.step()
    cue, obj = t.balls
    assert t.first_contact == 1
    assert obj.vx > 1.5 and abs(cue.vx) < 0.2
    assert abs(obj.vy) < 1e-6 and abs(cue.vy) < 1e-6


def test_energy_never_increases_during_a_break():
    t = rack(random.Random(1))
    apex = min(t.active(False), key=lambda x: x.x)
    t.shoot(math.atan2(apex.y - t.cue.y, apex.x - t.cue.x), b.BREAK_SPEED)
    prev = _energy(t)
    while t.step():
        now = _energy(t)
        assert now <= prev + 1e-6
        prev = now


@pytest.mark.parametrize("seed", range(8))
def test_break_keeps_balls_on_the_cloth_without_overlap(seed):
    rng = random.Random(seed)
    t = rack(rng)
    apex = min(t.active(False), key=lambda x: x.x)
    t.shoot(math.atan2(apex.y - t.cue.y + rng.uniform(-0.4, 0.4), apex.x - t.cue.x), b.BREAK_SPEED)
    t.settle()
    _assert_on_cloth_and_apart(t)
    spread = sum(abs(x.x - b.FOOT_X) for x in t.active(False)) / len(t.active(False))
    assert spread > 5, "the break should open up the rack"


def test_cushion_bounce_reverses_and_loses_some_speed():
    t = _table((0, 20, MID_Y))
    t.shoot(-math.pi / 2, 2.0)
    vy_before = None
    for _ in range(60):
        vy_before = t.cue.vy if t.cue.vy < 0 else vy_before
        t.step()
        if t.cue.vy > 0:
            break
    assert t.rail_hits == 1 and not t.cue.potted
    assert 0 < t.cue.vy < abs(vy_before)


def test_ball_rolled_into_a_corner_pocket_drops():
    t = _table((0, 20, 30), (1, 12, 26))
    angle = math.atan2(Y0 - 26, X0 - 12)
    t.balls[0].x, t.balls[0].y = 12 - 3 * math.cos(angle), 26 - 3 * math.sin(angle)
    t.shoot(angle, 2.0)
    t.settle()
    assert (1, 0) in t.potted


def test_ball_rolled_into_a_side_pocket_drops_and_a_rail_shot_does_not():
    t = _table((0, MID_X, 30))
    t.shoot(-math.pi / 2, 2.0)
    t.settle()
    assert t.potted == [(0, 4)]
    t = _table((0, 20, 30))
    t.shoot(-math.pi / 2, 2.0)
    t.settle()
    assert not t.potted


def test_speed_for_distance_matches_the_rolling_model():
    for d in (5, 15, 40, 80):
        v = speed_for_distance(d)
        assert _roll_distance(v) >= d
        assert _roll_distance(v - 0.04) < d + 2
        t = _table((0, X0 + R + 0.1, MID_Y))
        if d < X1 - X0 - 2 * R:
            t.shoot(0.0, v)
            start = t.cue.x
            t.settle()
            assert t.cue.x - start == pytest.approx(d, abs=2.5)


def test_rack_is_a_legal_eight_ball_rack():
    t = rack(random.Random(3))
    ids = sorted(x.id for x in t.balls)
    assert ids == list(range(16))
    objects = sorted(t.active(False), key=lambda x: (round(x.x, 1), x.y))
    rows = {}
    for ball in objects:
        rows.setdefault(round(ball.x, 1), []).append(ball)
    rows = [rows[k] for k in sorted(rows)]
    assert [len(r) for r in rows] == [1, 2, 3, 4, 5]
    assert rows[2][1].id == 8
    corners = {b.group_of(rows[4][0].id), b.group_of(rows[4][-1].id)}
    assert corners == {b.SOLIDS, b.STRIPES}
    _assert_on_cloth_and_apart(t)


# -- AI ------------------------------------------------------------------------
def _straight_in():
    """Object ball 3 lined up with the top-right corner, cue ball behind it."""
    ax, ay = b.AIM_POINTS[1]
    ox, oy = 48.0, 26.0
    d = math.hypot(ax - ox, ay - oy)
    ux, uy = (ax - ox) / d, (ay - oy) / d
    t = _table((0, ox - ux * 12, oy - uy * 12), (3, ox, oy), (12, 15, 40))
    t.balls.sort(key=lambda x: x.id)
    return t


def test_straight_in_shot_is_found_and_pots_without_aim_error():
    t = _straight_in()
    shots = ghost_shots(t, {3})
    assert shots
    best = shots[0]
    t.shoot(best.angle, best.speed)
    t.settle()
    assert 3 in [i for i, _ in t.potted] and not t.cue.potted


def test_planner_rejects_a_pot_that_scratches_on_the_tangent_line():
    # Cutting 3 toward the top-right corner sends the cue ball into the bottom side pocket
    t = _table((0, 20, MID_Y), (3, 30, MID_Y), (12, 45, 40))
    t.balls.sort(key=lambda x: x.id)
    p = b.Planner(t, {3}, lambda potted: {8}, {12}, random.Random(0))
    while not p.done:
        p.step()
    assert p.best is None
    assert p.result()[2] == "safe"


def test_blocked_shots_are_rejected():
    t = _table((0, 10, MID_Y), (1, 30, MID_Y), (9, 20, MID_Y))
    assert all(s.target != 1 or abs(math.sin(s.angle)) > 0.2 for s in ghost_shots(t, {1}))


def test_ball_in_hand_goes_to_a_free_spot_with_a_shot():
    t = rack(random.Random(5))
    t.cue.potted = True
    place_cue_ball(t, {3})
    assert not t.cue.potted
    assert t.is_free(t.cue.x, t.cue.y, ignore=t.cue)


def test_planner_prefers_the_pot_when_one_exists():
    t = _straight_in()
    p = b.Planner(t, {3}, lambda potted: {8}, {12}, random.Random(0))
    while not p.done:
        p.step()
    angle, speed, intent = p.result()
    assert intent == "pot"
    t.shoot(angle, speed)
    t.settle()
    assert 3 in [i for i, _ in t.potted]


# -- rules -----------------------------------------------------------------------
def _game_after(potted, first_contact, legal, group=None, is_break=False, seed=0):
    g = Game(rng=random.Random(seed))
    g.is_break = is_break
    g.current = 0
    g.players[0].group = group
    g.players[1].group = None if group is None else (b.STRIPES if group == b.SOLIDS else b.SOLIDS)
    g.legal_targets = legal
    t = g.table
    t.reset_events()
    t.first_contact = first_contact
    for ball_id in potted:
        t.balls[ball_id].potted = True
        t.potted.append((ball_id, 0))
        if ball_id:
            g.tray.append(ball_id)
    g._resolve()
    return g


def test_potting_a_ball_on_an_open_table_assigns_groups_and_keeps_the_turn():
    g = _game_after([3], 3, set(range(1, 16)) - {8})
    assert g.players[0].group == b.SOLIDS and g.players[1].group == b.STRIPES
    assert g.current == 0 and g.message == "P1 SOLIDS"


def test_missing_passes_the_turn():
    g = _game_after([], 3, set(range(1, 8)), group=b.SOLIDS)
    assert g.current == 1 and g.state == "think"


def test_scratch_gives_the_opponent_ball_in_hand():
    g = _game_after([0], 3, set(range(1, 8)), group=b.SOLIDS)
    assert g.current == 1 and g.state == "place" and g.message == "SCRATCH"
    assert not g.table.cue.potted


def test_hitting_the_wrong_group_first_is_a_foul_even_if_a_ball_drops():
    g = _game_after([2], 10, set(range(1, 8)), group=b.SOLIDS)
    assert g.current == 1 and g.message == "FOUL"


def test_eight_ball_early_loses_and_on_the_eight_wins():
    g = _game_after([8], 8, set(range(1, 8)), group=b.SOLIDS)
    assert g.state == "over" and g.winner == 1
    g = _game_after([8], 8, {8}, group=b.SOLIDS)
    assert g.state == "over" and g.winner == 0 and g.message == "P1 WINS"


def test_scratching_on_the_eight_loses():
    g = _game_after([8, 0], 8, {8}, group=b.SOLIDS)
    assert g.winner == 1


def test_eight_on_the_break_is_spotted_again():
    g = _game_after([8], 1, set(range(1, 16)), is_break=True)
    assert g.state != "over" and not g.table.balls[8].potted
    assert 8 not in g.tray


@pytest.mark.parametrize("seed", range(4))
def test_whole_games_finish_with_a_winner(seed):
    g = Game(rng=random.Random(seed))
    for _ in range(30 * 60 * 6):
        g.step()
        if g.state == "over":
            break
    assert g.state == "over" and g.winner in (0, 1)
    assert g.players[g.winner].wins == 1
    _assert_on_cloth_and_apart(g.table)


def test_render_draws_every_state():
    g = Game(rng=random.Random(9))
    states = set()
    for _ in range(30 * 120):
        g.step()
        if g.state not in states:
            states.add(g.state)
            img = b._render(g)
            assert img.size == (64, 64) and img.getbbox()
        if states >= {"think", "aim", "roll", "place", "over"}:
            break
    assert {"think", "aim", "roll"} <= states


def test_run_resumes_the_same_match_between_slots(monkeypatch):
    class Matrix:
        frames = 0

        def SetImage(self, img):
            Matrix.frames += 1

        def Clear(self):
            pass

    monkeypatch.setattr(b, "_session", None)
    b.run(Matrix(), duration=0.3)
    first = b._session
    assert first is not None and Matrix.frames > 0
    b.run(Matrix(), duration=0.2)
    assert b._session is first
    assert POCKETS
