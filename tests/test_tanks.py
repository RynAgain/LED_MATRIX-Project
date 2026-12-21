"""Tests for the artillery duel (src/display/tanks)."""

import time

import pytest

from src.display import tanks
from src.display.tanks import game as g
from src.display.tanks.bot import Bot
from src.display.tanks.render import LANDS, WIND_COLOR, Renderer
from src.input import Button, EventType, InputEvent


def flat_game(level=50.0, seed=0, wind=0.0, xs=(12, 52)):
    game = g.Game(seed)
    game.ground = [level] * g.WIDTH
    game.wind = wind
    game.tanks[0].x, game.tanks[1].x = float(xs[0]), float(xs[1])
    for t in game.tanks:
        t.place(game.ground)
        t.cooldown = 0
    return game


def run_until(game, pred, ticks=10 * g.TICK_RATE, bots=()):
    events = []
    for _ in range(ticks):
        for b in bots:
            b.update(game)
        events += game.tick()
        if pred(events):
            break
    return events


def kinds(events):
    return [e.kind for e in events]


# --- terrain -----------------------------------------------------------------------

def test_terrain_is_seeded_and_leaves_room_for_the_hud():
    a, b = g.Game(7), g.Game(7)
    assert a.ground == b.ground
    assert all(g.TERRAIN_TOP <= y <= g.TERRAIN_LOW for y in a.ground)
    assert a.ground != g.Game(8).ground


def test_spawn_pads_are_level():
    game = g.Game(3)
    for t in game.tanks:
        c = int(t.x)
        pad = game.ground[c - g.TANK_HALF:c + g.TANK_HALF + 1]
        assert max(pad) - min(pad) < 1e-9


def test_buried_blast_digs_a_bowl():
    ground = [40.0] * g.WIDTH
    g.carve(ground, 30, 48, 5)
    assert ground[30] == pytest.approx(50.0)
    assert ground[28] < ground[30] and ground[32] < ground[30]
    assert ground[24] == 40.0 and ground[36] == 40.0


def test_dirt_above_the_blast_slumps_into_it():
    """A blast just below the surface removes its whole disc: the column drops by its depth."""
    ground = [40.0] * g.WIDTH
    g.carve(ground, 30, 41, 5)
    assert ground[30] == pytest.approx(40.0 + (41 + 5 - 40))


def test_carving_never_goes_through_the_floor():
    ground = [60.0] * g.WIDTH
    g.carve(ground, 30, 62, 5)
    assert max(ground) <= g.FLOOR


# --- shells --------------------------------------------------------------------------

def test_shell_leaving_the_side_does_not_erode_the_edge():
    game = flat_game()
    before = list(game.ground)
    shell = g.Shell(62.0, 30.0, 40.0, -5.0, game.tanks[1], (255, 0, 0))
    game.shells.append(shell)
    events = run_until(game, lambda ev: not game.shells)
    assert "lost" in kinds(events) and "explode" not in kinds(events)
    assert game.ground == before


def test_shell_falling_past_an_edge_column_is_dropped():
    game = flat_game()
    game.shells.append(g.Shell(-2.0, 30.0, 0.0, 0.0, game.tanks[0], (0, 0, 255)))
    run_until(game, lambda ev: not game.shells, ticks=5 * g.TICK_RATE)
    assert not game.shells


def test_wind_carries_the_shell_downwind():
    ground = [50.0] * g.WIDTH
    vx, vy = g.launch(60, 40)
    calm = g.simulate(ground, 0.0, 10, 40, vx, vy)
    tail = g.simulate(ground, 8.0, 10, 40, vx, vy)
    head = g.simulate(ground, -8.0, 10, 40, vx, vy)
    assert head[0] < calm[0] < tail[0]


def test_own_shell_does_not_blow_up_on_the_barrel():
    game = flat_game()
    t = game.tanks[0]
    t.angle = 89.0
    game.fire(t, g.MIN_POWER)
    events = run_until(game, lambda ev: "explode" in kinds(ev), ticks=g.SAFE_TICKS)
    assert "explode" not in kinds(events)


# --- damage -------------------------------------------------------------------------

def blast_at(game, x, y, owner=0, direct=None):
    shell = g.Shell(x, y, 0, 0, game.tanks[owner], (0, 0, 0))
    game.shells.append(shell)
    game.events = []
    game.explode(shell, direct)
    return [e for e in game.events if e.kind == "hit"]


def test_splash_damage_falls_off_with_distance():
    near, far = flat_game(), flat_game()
    t = near.tanks[1]
    hit_near = blast_at(near, t.x, t.y - 2)
    hit_far = blast_at(far, t.x - 6, t.y - 2)
    assert hit_near[0].value > hit_far[0].value > 0
    missed = flat_game()
    assert not blast_at(missed, t.x - g.DAMAGE_RADIUS - 1, t.y - 2)


def test_direct_hit_beats_any_splash():
    game = flat_game()
    t = game.tanks[1]
    hits = blast_at(game, t.x + 3, t.y - 4, direct=t)
    assert hits[0].value >= g.MAX_DAMAGE + g.DIRECT_BONUS


def test_tank_falls_into_a_crater_and_long_falls_hurt():
    game = flat_game(level=30.0)
    t = game.tanks[0]
    for c in range(g.WIDTH):
        game.ground[c] = 31.5 if abs(c - t.x) <= 6 else 30.0
    run_until(game, lambda ev: False, ticks=g.TICK_RATE)
    assert t.y == pytest.approx(31.5) and t.hp == g.MAX_HP
    for c in range(g.WIDTH):
        game.ground[c] = 45.0 if abs(c - t.x) <= 6 else 30.0
    events = run_until(game, lambda ev: "hit" in kinds(ev), ticks=2 * g.TICK_RATE)
    assert t.y == pytest.approx(45.0)
    assert t.hp == g.MAX_HP - round((45.0 - 31.5 - g.SAFE_FALL) * g.FALL_DAMAGE)
    assert "hit" in kinds(events)


def test_tank_cannot_climb_a_cliff():
    game = flat_game(level=50.0)
    t = game.tanks[0]
    for c in range(int(t.x) + g.TANK_HALF + 1, g.WIDTH):
        game.ground[c] = 40.0
    x0 = t.x
    for _ in range(g.TICK_RATE):
        t.drive(1, game.ground)
    assert t.x - x0 < 1.0
    for _ in range(g.TICK_RATE):
        t.drive(-1, game.ground)
    assert t.x < x0 - 5


def test_knockout_scores_and_starts_a_fresh_round():
    game = flat_game()
    game.damage(game.tanks[1], g.MAX_HP, 0)
    assert game.scores == [1, 0] and game.phase == "over"
    events = run_until(game, lambda ev: "round" in kinds(ev), ticks=g.ROUND_OVER_TICKS + 5)
    assert "round" in kinds(events)
    assert game.round_no == 2 and all(t.hp == g.MAX_HP for t in game.tanks)


def test_match_finishes_at_the_win_score():
    game = g.Game(1, win_score=1)
    game.damage(game.tanks[0], g.MAX_HP, 1)
    run_until(game, lambda ev: game.finished, ticks=g.ROUND_OVER_TICKS + 5)
    assert game.finished and game.scores == [0, 1] and game.round_no == 1


# --- gunner --------------------------------------------------------------------------

@pytest.mark.parametrize("wind", [-10.0, 0.0, 10.0])
def test_perfect_gunner_hits_through_the_wind(wind):
    game = flat_game(wind=wind)
    g.WIND_GUST, saved = 0.0, g.WIND_GUST
    try:
        bot = Bot(0, seed=1)
        bot.skill = dict(bot.skill, angle=0.0, power=0.0, dodge=0.0)
        events = run_until(game, lambda ev: "explode" in kinds(ev), bots=[bot])
    finally:
        g.WIND_GUST = saved
    hits = [e for e in events if e.kind == "hit" and e.tank == 1]
    assert hits, "a noiseless solution should land on the target"


def test_gunners_finish_rounds_in_the_demo():
    """The old duel scored 2 hits in five minutes; rounds must now actually end."""
    kills = 0
    for seed in (1, 2, 3):
        game = g.Game(seed)
        bots = [Bot(0, seed), Bot(1, seed + 100)]
        round_no = game.round_no
        for _ in range(90 * g.TICK_RATE):
            for b in bots:
                b.update(game)
            kills += kinds(game.tick()).count("kill")
            if game.round_no != round_no:
                round_no = game.round_no
                for b in bots:
                    b.reset()
    assert kills >= 9


def test_gunner_walks_its_fire_in():
    bot = Bot(0, seed=5)
    learn = bot.skill["learn"]
    assert 0 < learn < 1
    assert learn ** 3 < 0.5


# --- player ----------------------------------------------------------------------------

def _ev(button, etype):
    return InputEvent(button, etype, 0.0)


def test_player_charge_sets_the_shot_power():
    game = flat_game()
    player = tanks.Player(0)
    player.update(game, (0, 0), [_ev(Button.A, EventType.PRESSED)], True)
    for _ in range(g.CHARGE_TICKS // 2 - 1):
        player.update(game, (0, 0), [], True)
    shell = player.update(game, (0, 0), [_ev(Button.A, EventType.RELEASED)], False)
    assert shell is not None
    assert game.tanks[0].power == pytest.approx(g.charge_power(0.5), abs=1.0)


def test_player_cannot_fire_while_reloading():
    game = flat_game()
    game.tanks[0].cooldown = g.RELOAD_TICKS
    player = tanks.Player(0)
    player.update(game, (0, 0), [_ev(Button.A, EventType.PRESSED)], True)
    assert player.update(game, (0, 0), [_ev(Button.A, EventType.RELEASED)], False) is None
    assert not game.shells


def test_player_up_raises_the_barrel_and_pad_drives():
    game = flat_game()
    player = tanks.Player(0)
    t = game.tanks[0]
    a0, x0 = t.angle, t.x
    for _ in range(10):
        player.update(game, (1, -1), [], False)
    assert t.angle > a0 and t.x > x0


# --- render ------------------------------------------------------------------------------

def test_sky_is_steady_between_frames():
    """Stars were re-randomised every frame, so the old sky flickered."""
    game = flat_game()
    r = Renderer(1)
    r.observe(game, [])
    assert r.draw(game).tobytes() == r.draw(game).tobytes()


def test_cratered_columns_lose_their_grass():
    game = flat_game()
    r = Renderer(1)
    r.observe(game, [])
    g.carve(game.ground, 30, 50, 4)
    img = r.draw(game)
    top = r.land["top"]
    assert img.getpixel((30, int(game.ground[30] + 0.5))) != top
    assert img.getpixel((2, int(game.ground[2] + 0.5))) == top
    assert set(LANDS) >= {r.land_name}


@pytest.mark.parametrize("wind,side", [(9.0, 1), (-9.0, -1)])
def test_wind_arrow_points_downwind(wind, side):
    game = flat_game(wind=wind)
    r = Renderer(1)
    r.observe(game, [])
    img = r.draw(game)
    right = [img.getpixel((x, 3)) for x in range(37, 44)]
    left = [img.getpixel((x, 3)) for x in range(21, 28)]
    assert (WIND_COLOR in right) == (side > 0)
    assert (WIND_COLOR in left) == (side < 0)


def test_health_bar_tracks_hp():
    game = flat_game()
    game.tanks[0].hp = g.MAX_HP // 2
    r = Renderer(1)
    r.observe(game, [])
    img = r.draw(game)
    lit = [x for x in range(5, 21) if img.getpixel((x, 2))[1] > 150]
    assert len(lit) == 8


def test_frame_budget():
    game, r = g.Game(4), Renderer(4)
    bots = [Bot(0, 4), Bot(1, 5)]
    r.draw(game)
    frames = 300
    t0 = time.perf_counter()
    for _ in range(frames):
        events = []
        for _ in range(tanks.TICKS_PER_FRAME):
            for b in bots:
                b.update(game)
            events += game.tick()
        r.observe(game, events)
        r.draw(game)
    assert (time.perf_counter() - t0) / frames < 0.02
