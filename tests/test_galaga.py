"""Tests for the arcade shooter (src/display/galaga)."""

import math
from unittest.mock import create_autospec, patch

import pytest

from src.display import galaga
from src.display.galaga import game as g
from src.display.galaga.bot import Bot
from src.display.galaga.render import PALETTES, SPRITES, Renderer
from src.simulator.matrix import RGBMatrix


def run_ticks(game, n, bot=None):
    events = []
    for _ in range(n):
        if bot:
            bot.update(game)
        events += game.tick()
    return events


def playing(seed=0, stage=1):
    game = g.Game(seed, stage)
    game.phase = "play"
    return game


def settled(seed=0, stage=1):
    """A stage whose whole formation has flown in and is at home."""
    game = playing(seed, stage)
    game.attack_timer = 10 ** 9
    for _ in range(5000):
        game.tick()
        game.attack_timer = 10 ** 9
        if not game.plan and all(e.state == "home" for e in game.enemies):
            return game
    raise AssertionError("formation never settled")


def kinds(events):
    return [e.kind for e in events]


def place_enemy(game, kind="drone", state="diving", x=32.0, y=30.0):
    e = g.Enemy(kind, 0, 4, g.Path([[(x, y), (x, y + 1), (x, y + 2), (x, y + 3)]]))
    e.state, e.x, e.y = state, x, y
    game.enemies.append(e)
    return e


# --- paths and formation -----------------------------------------------------------

def test_path_walks_at_constant_speed():
    path = g.Path([[(0, 0), (10, 0), (20, 0), (30, 0)]])
    assert path.length == pytest.approx(30)
    assert path.advance(5) == pytest.approx((5, 0))
    path.advance(100)
    assert path.done and path.at(path.length) == pytest.approx((30, 0))


def test_mirrored_path_flips_x():
    a = g.Path(g.ENTRY_TOP)
    b = g.Path(g.ENTRY_TOP, mirror=True)
    assert a.at(10)[0] == pytest.approx(g.WIDTH - b.at(10)[0])


def test_entry_plan_fills_every_slot_once():
    slots = [(col, row) for _d, _k, col, row, _t, _m in g._entry_plan()]
    assert len(slots) == len(set(slots)) == 36
    assert {row for _c, row in slots} == set(range(g.ROWS))


def test_formation_settles_and_fits_on_screen():
    game = settled()
    assert len(game.enemies) == 36
    for _ in range(400):
        game.tick()
        game.attack_timer = 10 ** 9
        for e in game.enemies:
            assert 2 <= e.x <= g.WIDTH - 3 and e.y < 40


def test_formation_never_creeps_down():
    game = settled()
    ys = []
    for _ in range(2000):
        game.tick()
        game.attack_timer = 10 ** 9
        ys.append(max(e.y for e in game.enemies))
    assert max(ys) - min(ys) < 3


def test_columns_stay_aligned_after_dives():
    game = settled(seed=3)
    for e in game.enemies[:6]:
        game._dive(e)
    for _ in range(1200):
        game.tick()
        game.attack_timer = 10 ** 9
        if all(e.state == "home" for e in game.enemies):
            break
    assert all(e.state == "home" for e in game.enemies)
    by_col = {}
    for e in game.enemies:
        by_col.setdefault(e.col, set()).add(round(e.x, 3))
    assert all(len(xs) == 1 for xs in by_col.values())


def test_diver_returns_from_the_top():
    game = settled()
    diver = game.enemies[0]
    game._dive(diver)
    came_from_top = False
    for _ in range(1500):
        game.tick()
        game.attack_timer = 10 ** 9
        if diver.state == "returning" and diver.y < 0:
            came_from_top = True
        if diver.state == "home":
            break
    assert came_from_top and diver.state == "home"


def test_commander_brings_escorts():
    game = settled()
    boss = next(e for e in game.enemies if e.kind == "commander" and e.col in (3, 4))
    game.rng.choice = lambda seq: boss if boss in seq else seq[0]
    game.rng.random = lambda: 0.99
    game.attack_timer = 1
    game._attacks()
    divers = [e for e in game.enemies if e.state == "diving"]
    assert boss in divers and sum(e.kind == "moth" for e in divers) == 2


def test_dive_limits_grow_with_stage():
    assert g.max_divers(1) < g.max_divers(9)
    assert g.dive_interval(1) > g.dive_interval(9) >= 40
    assert g.bullet_cap(1) < g.bullet_cap(12) <= 6


# --- player ------------------------------------------------------------------------

def test_ship_stays_inside_its_box():
    game = playing()
    for _ in range(200):
        game.move(-1, -1)
    assert (game.ship.x, game.ship.y) == (g.SHIP_MIN_X, g.SHIP_TOP)
    for _ in range(200):
        game.move(1, 1)
    assert (game.ship.x, game.ship.y) == (g.SHIP_MAX_X, g.SHIP_Y)


def test_only_two_volleys_on_screen():
    game = playing()
    fired = 0
    for _ in range(12):
        fired += game.fire()
        game.ship.cooldown = 0
    assert fired == g.MAX_SHOTS and len(game.shots) == 2


def test_fire_has_a_cooldown():
    game = playing()
    assert game.fire()
    game.shots.clear()
    assert not game.fire()
    run_ticks(game, g.FIRE_COOLDOWN)
    assert game.fire()


def test_shots_fly_up_and_expire():
    game = playing()
    game.plan = []
    game.fire()
    y0 = game.shots[0][1]
    game.tick()
    assert game.shots[0][1] < y0
    run_ticks(game, 40)
    assert game.shots == []


def test_shot_kills_a_drone_for_formation_points():
    game = playing()
    game.plan = []
    e = place_enemy(game, state="home", x=game.ship.x, y=game.ship.y - 10)
    game.slot = lambda c, r: (e.x, e.y)
    game.fire()
    events = run_ticks(game, 6)
    kill = next(ev for ev in events if ev.kind == "kill")
    assert kill.value == g.POINTS["drone"][0] and not e.alive


def test_diving_enemies_are_worth_more():
    game = playing()
    game.plan = []
    place_enemy(game, "commander", state="diving", x=game.ship.x, y=30)
    e = game.enemies[0]
    e.hp = 1
    e.path = g.Path([[(e.x, 30), (e.x, 40), (e.x, 50), (e.x, 60)]])
    e.speed = 0.0
    game.fire()
    events = run_ticks(game, 12)
    assert any(ev.kind == "kill" and ev.value == 400 for ev in events)


def test_commander_takes_two_hits():
    game = playing()
    e = place_enemy(game, "commander", state="home")
    assert game._shot_hits([e.x, e.y, 0])
    assert e.alive and e.hp == 1
    assert game._shot_hits([e.x, e.y, 0])
    assert not e.alive


def test_enemy_bullet_costs_a_life_then_respawns():
    game = playing()
    game.plan = []
    game.bullets.append([game.ship.x, game.ship.y - 1, 0.0, 0.5])
    events = run_ticks(game, 1)
    assert "player_hit" in kinds(events) and game.lives == g.START_LIVES - 1
    assert game.ship.state == "dead"
    events = run_ticks(game, g.RESPAWN_TICKS + 2)
    assert "respawn" in kinds(events) and game.ship.grace > 0


def test_grace_period_protects_the_new_ship():
    game = playing()
    game.ship.grace = 10
    game.bullets.append([game.ship.x, game.ship.y, 0.0, 0.0])
    run_ticks(game, 1)
    assert game.ship.alive


def test_ramming_diver_kills_both():
    game = playing()
    game.plan = []
    e = place_enemy(game, x=game.ship.x, y=game.ship.y)
    events = run_ticks(game, 1)
    assert not e.alive and "player_hit" in kinds(events)


def test_last_life_ends_the_game():
    game = playing()
    game.lives = 1
    game._lose_life()
    assert game.over and game.phase == "over"
    game.drain()
    assert game.tick() == []


def test_extra_life_at_twenty_thousand():
    game = playing()
    game._add_score(19990)
    assert game.lives == g.START_LIVES
    game._add_score(20)
    assert game.lives == g.START_LIVES + 1
    game._add_score(g.EXTRA_EVERY)
    assert game.lives == g.START_LIVES + 2


def test_enemy_bullets_respect_the_cap():
    game = playing(stage=1)
    e = place_enemy(game, y=20)
    game.bullets = [[0, 0, 0, 0]] * g.bullet_cap(1)
    e.fire_at = [0.0]
    game._dive_fire(e)
    assert len(game.bullets) == g.bullet_cap(1)


def test_enemy_bullets_mostly_fall_straight():
    game = playing()
    game.ship.x = 60
    e = place_enemy(game, x=4, y=10)
    e.fire_at = [0.0]
    e.path.s = 1
    game._dive_fire(e)
    _x, _y, vx, vy = game.bullets[0]
    assert vy > 0 and abs(vx) <= 0.5 * g.ENEMY_BULLET_SPEED


# --- capture and rescue -------------------------------------------------------------

def beaming_commander(game, x=None):
    boss = place_enemy(game, "commander", state="beaming", x=game.ship.x if x is None else x, y=g.BEAM_Y)
    boss.row, boss.col = 0, 3
    boss.beam_ticks = g.BEAM_EXTEND
    return boss


def test_beam_captures_the_ship():
    game = playing()
    game.plan = []
    boss = beaming_commander(game)
    events = run_ticks(game, 2)
    assert "tractored" in kinds(events) and game.ship.state == "tractored"
    events = run_ticks(game, g.TRACTOR_TICKS + 2)
    assert "captured" in kinds(events)
    assert boss.captive and game.lives == g.START_LIVES - 1


def test_beam_misses_a_ship_outside_it():
    game = playing()
    game.plan = []
    beaming_commander(game, x=game.ship.x + g.BEAM_HALF_WIDTH + 3)
    run_ticks(game, 20)
    assert game.ship.alive


def test_dual_fighter_cannot_be_captured():
    game = playing()
    game.plan = []
    game.ship.dual = True
    beaming_commander(game)
    run_ticks(game, 20)
    assert game.ship.alive


def test_beam_retracts_and_commander_leaves():
    game = playing()
    game.plan = []
    boss = beaming_commander(game, x=5)
    boss.beam_ticks = g.BEAM_EXTEND + g.BEAM_HOLD + g.BEAM_RETRACT - 1
    run_ticks(game, 2)
    assert boss.state == "diving" and boss.beam_extent() == 0


def test_beam_extent_grows_holds_and_shrinks():
    e = g.Enemy("commander", 0, 0, g.Path(g.ENTRY_TOP))
    e.state = "beaming"
    e.beam_ticks = g.BEAM_EXTEND // 2
    assert 0 < e.beam_extent() < g.BEAM_LENGTH
    e.beam_ticks = g.BEAM_EXTEND + 5
    assert e.beam_extent() == g.BEAM_LENGTH and e.beam_holding()
    e.beam_ticks = g.BEAM_EXTEND + g.BEAM_HOLD + g.BEAM_RETRACT // 2
    assert 0 < e.beam_extent() < g.BEAM_LENGTH and not e.beam_holding()


def test_shooting_a_diving_captor_rescues_the_fighter():
    game = playing()
    game.plan = []
    boss = place_enemy(game, "commander", state="diving", x=20, y=20)
    boss.captive, boss.hp = True, 1
    game._kill(boss, by_player=True)
    assert game.freed is not None
    events = run_ticks(game, 200)
    assert "docked" in kinds(events)
    assert game.ship.dual and game.freed is None


def test_killing_a_captor_at_home_loses_the_fighter():
    game = playing()
    boss = place_enemy(game, "commander", state="home")
    boss.captive = True
    game._kill(boss)
    assert game.freed is None
    assert "captive_lost" in kinds(game.drain())


def test_shooting_the_captive_destroys_it():
    game = playing()
    boss = place_enemy(game, "commander", state="home", x=30, y=12)
    boss.captive = True
    assert game._shot_hits([30, 12 - 6, 0])
    assert not boss.captive and boss.alive and "captive_lost" in kinds(game.drain())


def test_dual_fighter_fires_double_and_loses_one_half():
    game = playing()
    game.plan = []
    game.ship.dual = True
    game.fire()
    assert len(game.shots) == 2
    game.bullets.append([game.ship.x + g.DUAL_GAP, game.ship.y, 0.0, 0.0])
    events = run_ticks(game, 1)
    assert "dual_lost" in kinds(events) and not game.ship.dual
    assert game.lives == g.START_LIVES and game.ship.alive


def test_rescue_while_dead_becomes_the_next_ship():
    game = playing()
    game.plan = []
    game.ship.state = "dead"
    game.freed = g.Freed(20, 20)
    lives = game.lives
    events = run_ticks(game, 400)
    assert "docked" in kinds(events) and game.ship.alive and game.lives == lives


# --- stages -------------------------------------------------------------------------

def test_challenge_stages_come_every_fourth_stage():
    assert [s for s in range(1, 16) if g.is_challenge(s)] == [3, 7, 11, 15]


def test_challenge_stage_has_forty_passers_that_never_shoot_or_dive():
    game = playing(stage=3)
    assert game.challenge and game.challenge_total == 40
    for _ in range(1200):
        game.tick()
        assert not game.bullets
        assert all(e.state == "passing" for e in game.enemies)
        if game.phase != "play":
            break
    assert game.phase == "results"


def test_perfect_challenge_pays_the_bonus():
    game = playing(stage=3)
    game.plan = []
    game.hits = game.challenge_total
    score = game.score
    events = game.tick()
    result = next(e for e in events if e.kind == "results")
    assert result.detail == "perfect"
    assert game.score - score == game.challenge_total * g.CHALLENGE_HIT_POINTS + g.PERFECT_BONUS


def test_challenge_hit_scores_flat_points():
    game = playing(stage=3)
    e = place_enemy(game, "commander", state="passing")
    e.hp = 1
    game._kill(e, by_player=True)
    assert game.hits == 1 and game.score == g.CHALLENGE_HIT_POINTS


def test_clearing_a_stage_moves_on():
    game = playing()
    game.plan = []
    events = run_ticks(game, 1)
    assert "clear" in kinds(events)
    events = run_ticks(game, g.CLEAR_TICKS + 1)
    stage = next(e for e in events if e.kind == "stage")
    assert stage.value == 2 and game.stage == 2 and game.phase == "intro"


def test_stage_waits_for_a_rescued_fighter_to_dock():
    game = playing()
    game.plan = []
    game.freed = g.Freed(20, 10)
    assert "clear" not in kinds(run_ticks(game, 1))


# --- bot ----------------------------------------------------------------------------

def test_bot_dodges_a_falling_bullet():
    game = playing()
    game.plan = []
    game.bullets.append([game.ship.x, game.ship.y - 20, 0.0, g.ENEMY_BULLET_SPEED])
    bot = Bot()
    for _ in range(25):
        bot.update(game)
        game.tick()
    assert game.ship.alive and game.lives == g.START_LIVES


def test_bot_does_not_shoot_its_captured_fighter():
    game = playing()
    game.plan = []
    boss = place_enemy(game, "commander", state="home", x=game.ship.x, y=12)
    boss.captive = True
    assert not Bot()._should_fire(game)


def test_bot_spares_the_beamer_when_it_wants_a_capture():
    game = playing()
    game.plan = []
    beaming_commander(game)
    bot = Bot()
    assert bot.wants_capture(game) and not bot._should_fire(game)
    assert not Bot(allow_capture=False).wants_capture(game)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_bot_clears_several_stages(seed):
    game, bot = g.Game(seed), Bot()
    run_ticks(game, 90 * g.TICK_RATE, bot)
    assert game.stage >= 5


# --- rendering ----------------------------------------------------------------------

def test_sprites_are_five_by_five_and_use_their_palette():
    for kind, frames in SPRITES.items():
        assert len(frames) == 2
        for frame in frames:
            assert len(frame) == 5 and all(len(row) == 5 for row in frame)
            assert set("".join(frame)) - {"."} <= set(PALETTES[kind])


def test_renderer_draws_every_phase():
    game, bot, renderer = g.Game(4), Bot(), Renderer(4)
    seen = set()
    for _ in range(30 * 40):
        events = run_ticks(game, 2, bot)
        renderer.observe(game, events)
        image = renderer.draw(game)
        seen.add(game.phase)
        assert image.size == (64, 64)
    assert {"intro", "play"} <= seen


def test_game_over_screen():
    game, renderer = playing(), Renderer(0)
    game.lives = 1
    game._lose_life()
    for _ in range(40):
        image = renderer.draw(game)
    assert image.getpixel((4, 18)) != (0, 0, 0)


def test_banner_on_stage_start_fades_out():
    renderer = Renderer(0)
    renderer.observe(g.Game(0), [g.Event("stage", value=2)])
    assert renderer.banner is not None
    game = playing()
    for _ in range(120):
        renderer.draw(game)
    assert renderer.banner is None


# --- run ----------------------------------------------------------------------------

def test_demo_run_draws_and_clears():
    matrix = create_autospec(RGBMatrix)
    with patch.object(galaga, "FRAME_DUR", 0):
        galaga.run(matrix, duration=0.3)
    assert matrix.SetImage.call_count > 0
    matrix.Clear.assert_called_once()


def test_demo_restarts_after_game_over():
    clock = [0.0]

    class Matrix:
        frames = 0

        def SetImage(self, _image):
            Matrix.frames += 1
            clock[0] += 1 / 30

        def Clear(self):
            pass

    real = g.Game.__init__

    def doomed(self, seed=None, stage=1):
        real(self, seed, stage)
        self.lives = 1

    with patch.object(galaga.time, "time", lambda: clock[0]), \
            patch.object(galaga.time, "sleep", lambda s: None), \
            patch.object(g.Game, "__init__", doomed), \
            patch.object(galaga, "Game", g.Game):
        galaga._run_demo(Matrix(), 120, 0.0, seed=1)
    assert Matrix.frames > 30 * 60


def test_math_helpers_are_sane():
    pts = g.bezier((0, 0), (0, 10), (10, 10), (10, 0), n=4)
    assert pts[0] == (0, 0) and pts[-1] == (10, 0)
    assert math.isclose(pts[2][1], 7.5)
