"""Tests for the Icy Tower rebuild: physics, tower, combos, camera, AI, loop."""

import random
import time

import pytest
from PIL import Image

from src.display import _shared, icy_tower as it


class _Recorder:
    def __init__(self, stop_after=None):
        self.images = []
        self.cleared = 0
        self.stop_after = stop_after

    def SetImage(self, image, *args, **kwargs):
        self.images.append(image)
        if self.stop_after and len(self.images) >= self.stop_after:
            _shared.request_stop()

    def Clear(self):
        self.cleared += 1


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    _shared.clear_stop()
    monkeypatch.setitem(it._session, "game", None)
    monkeypatch.setitem(it._session, "best", 0)
    monkeypatch.setitem(it._session, "rng", random.Random(11))
    yield
    _shared.clear_stop()


@pytest.fixture
def clock(monkeypatch):
    now = [0.0]

    class _Time:
        @staticmethod
        def monotonic():
            return now[0]

    def fake_sleep(seconds):
        now[0] += seconds
        return not _shared.should_stop()

    monkeypatch.setattr(it, "time", _Time)
    monkeypatch.setattr(it, "interruptible_sleep", fake_sleep)
    return now


def _floor(x0=it.WALL, x1=it.WIDTH - it.WALL - 1, floor=1):
    return it.Platform(floor, x0, x1)


def _play(game, frames):
    for _ in range(frames):
        if game.over:
            break
        game.update()
    return game


# ---------------------------------------------------------------------------
# Physics
# ---------------------------------------------------------------------------

class TestPhysics:
    def test_running_accelerates_to_the_cap(self):
        b = it.Body(30.0, 0.0)
        floors = {0: it.Platform(0, 0, 63)}
        for _ in range(100):
            it.step(b, 1 if b.x < 40 else -1, False, floors)
        assert abs(b.vx) <= it.MAX_VX

    def test_ground_friction_stops_him(self):
        b = it.Body(30.0, 0.0, vx=1.5)
        floors = {0: it.Platform(0, 0, 63)}
        for _ in range(30):
            it.step(b, 0, False, floors)
        assert abs(b.vx) < 0.01

    def test_jump_height_grows_with_run_speed(self):
        def apex(vx):
            b = it.Body(32.0, 0.0, vx=vx)
            it.step(b, 0, True, {0: it.Platform(0, 0, 63)})
            top = 0.0
            while b.vy > 0:
                it.step(b, 0, False, {})
                top = max(top, b.y)
            return top

        still, fast = apex(0.0), apex(it.MAX_VX)
        assert still > it.FLOOR_GAP * 1.5
        assert fast > 2.2 * still
        assert fast > it.FLOOR_GAP * 4

    def test_walls_bounce_and_keep_speed(self):
        b = it.Body(it.RIGHT - 0.5, 20.0, vx=1.8, grounded=False)
        it.step(b, 0, False, {})
        assert b.vx < 0 and abs(b.vx) > 1.6
        assert it.LEFT <= b.x <= it.RIGHT
        b = it.Body(it.LEFT + 0.5, 20.0, vx=-1.8, grounded=False)
        it.step(b, 0, False, {})
        assert b.vx > 0 and it.LEFT <= b.x <= it.RIGHT

    def test_lands_only_from_above(self):
        floors = {1: _floor()}
        b = it.Body(30.0, 11.0, vy=-2.0, grounded=False)
        assert it.step(b, 0, False, floors) == 1
        assert b.grounded and b.y == 10.0 and b.floor == 1
        up = it.Body(30.0, 9.0, vy=2.0, grounded=False)
        assert it.step(up, 0, False, floors) is None and not up.grounded

    def test_misses_a_platform_to_the_side(self):
        b = it.Body(50.0, 11.0, vy=-2.0, grounded=False)
        assert it.step(b, 0, False, {1: _floor(10, 20)}) is None

    def test_walking_off_the_edge_falls(self):
        floors = {1: _floor(10, 20)}
        b = it.Body(20.5, 10.0, vx=1.0, floor=1)
        it.step(b, 1, False, floors)
        it.step(b, 1, False, floors)
        assert not b.grounded

    def test_fall_speed_is_capped(self):
        b = it.Body(30.0, 500.0, grounded=False)
        for _ in range(200):
            it.step(b, 0, False, {})
        assert b.vy == -it.MAX_FALL

    def test_body_copy_is_independent(self):
        b = it.Body(1.0, 2.0, 3.0, 4.0, False, 5)
        c = b.copy()
        c.x = 9.0
        assert b.x == 1.0 and (c.y, c.vx, c.vy, c.grounded, c.floor) == (2.0, 3.0, 4.0, False, 5)


# ---------------------------------------------------------------------------
# Tower
# ---------------------------------------------------------------------------

class TestTower:
    def test_ground_floor_spans_the_tower(self):
        g = it.Game(random.Random(1))
        assert g.platforms[0].full and g.body.floor == 0 and g.body.grounded

    def test_ground_floor_is_on_screen_at_the_start(self):
        g = it.Game(random.Random(1))
        assert 0 <= g.sy(0) + 1 <= it.HEIGHT - it.PLATFORM_H

    def test_floors_are_evenly_spaced_and_inside_the_walls(self):
        g = it.Game(random.Random(2))
        g._extend(300)
        for f, p in g.platforms.items():
            assert p.height == f * it.FLOOR_GAP
            assert 0 <= p.x0 <= p.x1 <= it.WIDTH - 1
            if not p.full:
                assert p.x0 >= it.WALL and p.x1 <= it.WIDTH - it.WALL - 1

    def test_floors_narrow_with_height(self):
        g = it.Game(random.Random(2))
        g._extend(320)

        def avg(lo, hi):
            ws = [g.platforms[f].x1 - g.platforms[f].x0 for f in range(lo, hi) if f % it.THEME_EVERY]
            return sum(ws) / len(ws)

        assert avg(1, 40) > avg(280, 320) + 8
        assert min(g.platforms[f].x1 - g.platforms[f].x0 + 1 for f in range(1, 320)) >= 7

    def test_theme_floors_are_full_width(self):
        g = it.Game(random.Random(2))
        g._extend(160)
        assert all(g.platforms[f].full for f in (50, 100, 150))

    def test_theme_cycles(self):
        assert it.theme(0)[0] == "ice"
        assert it.theme(it.THEME_EVERY)[0] == "wood"
        assert it.theme(it.THEME_EVERY * len(it.THEMES)) == it.theme(0)

    def test_old_floors_are_dropped(self):
        g = it.Game(random.Random(3))
        _play(g, it.FPS * 40)
        assert min(g.platforms) * it.FLOOR_GAP >= g.cam - 20 - it.FLOOR_GAP


# ---------------------------------------------------------------------------
# Combos and score
# ---------------------------------------------------------------------------

class TestCombos:
    def _game(self):
        g = it.Game(random.Random(4))
        g.particles = []
        return g

    def test_multi_floor_jumps_chain(self):
        g = self._game()
        g._land(2)
        g._land(5)
        assert g.combo_jumps == 2 and g.combo_floors == 5 and g.combo_timer == it.COMBO_TIME

    def test_single_floor_jump_cashes_the_combo(self):
        g = self._game()
        for f in (3, 6, 10):
            g._land(f)
        g._land(11)
        assert g.bonus == 10 ** 2 and g.combo_jumps == 0
        assert g.popup[0] == "SWEET" and g.popup[1] == 10

    def test_one_jump_combo_scores_nothing(self):
        g = self._game()
        g._land(3)
        g._land(4)
        assert g.bonus == 0 and g.popup is None

    def test_combo_timer_runs_out(self):
        g = self._game()
        g._land(3)
        g._land(6)
        g.combo_timer = 1
        g.plan = {"d": 1, "run": 999, "air": 0, "target": None, "n": 0, "jumped": False}
        g.update()
        assert g.combo_jumps == 0 and g.bonus == 36

    def test_score_is_floors_plus_combo_bonus(self):
        g = self._game()
        g.max_floor, g.bonus = 42, 81
        assert g.score == 420 + 81

    def test_landing_lower_keeps_the_record(self):
        g = self._game()
        g._land(9)
        g._land(7)
        assert g.max_floor == 9 and g.last_floor == 7

    @pytest.mark.parametrize("floors, word", [(3, None), (4, "GOOD"), (7, "SWEET"), (15, "GREAT"),
                                              (49, "WOW"), (100, "FANTASTIC"), (400, "FANTASTIC")])
    def test_combo_words(self, floors, word):
        assert it.combo_word(floors) == word

    def test_popup_fades_away(self):
        g = self._game()
        g.popup = ["GOOD", 4, 2]
        g.update()
        g.update()
        assert g.popup is None


# ---------------------------------------------------------------------------
# Camera and game over
# ---------------------------------------------------------------------------

class TestCamera:
    def test_no_scrolling_on_the_first_floors(self):
        g = it.Game(random.Random(5))
        g.update()
        assert not g.scrolling

    def test_scrolling_starts_and_speeds_up(self):
        g = it.Game(random.Random(5))
        assert g.scroll_speed() == it.SCROLL_BASE
        g.scroll_ticks = it.HURRY_EVERY * 2
        assert g.scroll_speed() == pytest.approx(it.SCROLL_BASE + 2 * it.SCROLL_STEP)
        g.scroll_ticks = it.HURRY_EVERY * 100
        assert g.scroll_speed() == it.SCROLL_MAX

    def test_hurry_banner_on_each_speed_up(self):
        g = it.Game(random.Random(5))
        g.scrolling = True
        g.scroll_ticks = it.HURRY_EVERY - 1
        g.update()
        assert g.hurry == it.FPS * 2

    def test_camera_follows_a_high_jump(self):
        cam = it.follow_camera(0.0, it.HEIGHT)
        assert cam > 0
        assert it.follow_camera(10.0, 5.0) == 10.0

    def test_falling_off_the_bottom_ends_the_game(self):
        g = it.Game(random.Random(6), best=50)
        g.max_floor = 30
        g.cam = 200.0
        g.body = it.Body(30.0, 150.0, grounded=False)
        g.update()
        assert g.over == 1 and g.best == 300

    def test_death_cashes_a_live_combo(self):
        g = it.Game(random.Random(6))
        g._land(3)
        g._land(6)
        g.cam = 500.0
        g.body = it.Body(30.0, 0.0, grounded=False)
        g.update()
        assert g.over and g.bonus == 36

    def test_game_over_holds_then_finishes(self):
        g = it.Game(random.Random(6))
        g.over = 1
        _ = [g.update() for _ in range(it.GAME_OVER_FRAMES)]
        assert g.finished
        assert isinstance(g.render(), Image.Image)


# ---------------------------------------------------------------------------
# AI
# ---------------------------------------------------------------------------

class TestAI:
    def test_plans_match_where_he_lands(self):
        hits = misses = 0
        for seed in range(3):
            g = it.Game(random.Random(seed))
            land = g._land

            def check(f, g=g, land=land):
                nonlocal hits, misses
                if g.plan and g.plan["target"] is not None:
                    hits += g.plan["target"] == f
                    misses += g.plan["target"] != f
                land(f)

            g._land = check
            _play(g, it.FPS * 40)
        assert hits > 50 and misses == 0

    def test_planning_is_spread_over_frames(self, monkeypatch):
        g = it.Game(random.Random(7))
        sims = []
        real = g._simulate
        monkeypatch.setattr(g, "_simulate", lambda *a: sims.append(1) or real(*a))
        per_frame = []
        for _ in range(it.PLAN_SPREAD + 1):
            before = len(sims)
            g.update()
            per_frame.append(len(sims) - before)
        assert sum(per_frame) == 2 * len(it.RUN_FRAMES) * len(it.AIR_MODES)
        assert max(per_frame) <= sum(per_frame) / it.PLAN_SPREAD + 1

    def test_climbs_with_multi_floor_combos(self):
        g = _play(it.Game(random.Random(8)), it.FPS * 40)
        assert g.max_floor >= 40 and g.bonus > 0

    def test_games_last_a_good_while(self):
        lengths = []
        for seed in range(6):
            g = _play(it.Game(random.Random(seed)), it.FPS * 300)
            lengths.append(g.tick / it.FPS)
        lengths.sort()
        assert lengths[len(lengths) // 2] >= 40
        assert all(t < 300 for t in lengths), "the hurry-up must end every game"

    def test_brakes_instead_of_running_off_a_narrow_floor(self):
        g = it.Game(random.Random(9))
        g.platforms[3] = _floor(20, 30, floor=3)
        assert g._lead_move(it.Body(29.0, 30.0, vx=1.5, floor=3)) == 0
        assert g._lead_move(it.Body(22.0, 30.0, vx=0.5, floor=3)) == 1
        assert g._lead_move(it.Body(22.0, 30.0, vx=-1.5, floor=3)) == 0

    def test_keeps_running_into_a_wall_bounce(self):
        g = it.Game(random.Random(9))
        assert g._lead_move(it.Body(it.RIGHT - 1, 0.0, vx=1.5, floor=0)) == 1

    def test_no_landing_means_a_random_attempt(self):
        g = it.Game(random.Random(9))
        plan = g._choose([], 0)
        assert plan["target"] is None and plan["d"] in (-1, 1)

    def test_prefers_combo_jumps(self):
        g = it.Game(random.Random(9))
        g.skill = 1.2
        results = [(1, 30, 30.0, 1, 0, 0), (3, 40, 30.0, -1, 8, 1)]
        assert g._choose(results, 0)["target"] == 3

    def test_avoids_landings_near_the_bottom(self):
        g = it.Game(random.Random(9))
        g.skill = 1.2
        results = [(4, 40, 1.0, 1, 0, 0), (3, 40, 30.0, -1, 8, 1)]
        assert g._choose(results, 0)["target"] == 3

    def test_no_plan_in_the_air(self):
        g = it.Game(random.Random(9))
        g.body = it.Body(30.0, 40.0, grounded=False)
        assert g._ai() == (0, False)


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

class TestRender:
    def test_frames_are_panel_sized(self):
        g = it.Game(random.Random(10))
        for _ in range(it.FPS * 20):
            g.update()
            if g.tick % 60 == 0:
                img = g.render()
                assert img.size == (it.WIDTH, it.HEIGHT) and img.mode == "RGB"

    def test_harold_is_drawn_where_he_stands(self):
        g = it.Game(random.Random(10))
        img = g.render()
        x, y = int(round(g.body.x)), g.sy(g.body.y)
        colours = {img.getpixel((x + dx, y - dy)) for dx in range(-2, 3) for dy in range(8)}
        assert it.HAT in colours and it.SKIN in colours

    def test_harold_stays_on_screen(self):
        g = it.Game(random.Random(12))
        off = frames = 0
        while not g.over and frames < it.FPS * 60:
            g.update()
            frames += 1
            off += not 7 <= g.sy(g.body.y) < it.HEIGHT
        assert off / frames < 0.02

    @pytest.mark.parametrize("frame", sorted(it.SPRITES))
    def test_sprites_are_five_by_eight(self, frame):
        rows = it.SPRITES[frame]
        assert len(rows) == 8 and all(len(r) == 5 for r in rows)
        assert set("".join(rows)) <= set(it.SPRITE_COLOURS) | {"."}

    def test_every_pose_renders(self):
        g = it.Game(random.Random(10))
        g.body.vx = 1.0
        g.render()
        g.body = it.Body(30.0, 20.0, vy=1.0, grounded=False)
        g.render()
        g.body.vy = -1.0
        g.spin = 1.0
        g.facing = -1
        assert g.render().size == (64, 64)

    def test_hud_shows_combo_hurry_and_popup(self):
        g = it.Game(random.Random(10))
        g.combo_timer, g.combo_floors = it.COMBO_TIME // 2, 12
        g.scrolling, g.hurry = True, 5
        g.popup = ["SWEET", 8, 20]
        img = g.render()
        assert img.getpixel((0, it.HEIGHT - 3)) == (255, 200, 40)

    def test_floor_labels_every_ten(self):
        g = it.Game(random.Random(10))
        g.cam = 10 * it.FLOOR_GAP - 20
        g._extend(20)
        img = g.render()
        p = g.platforms[10]
        y = g.sy(p.height) + 1 + it.PLATFORM_H + 1
        lo = it.theme(10)[3]
        row = [img.getpixel((x, y)) for x in range(p.x0, p.x1 + 1)]
        assert lo in row

    def test_digits_clip_to_the_panel(self):
        img = Image.new("RGB", (64, 64))
        it._digits(img, "12x", 60, 62, (255, 255, 255))
        assert img.getpixel((60, 62)) == (0, 0, 0)
        assert img.getpixel((61, 62)) == (255, 255, 255)

    def test_game_over_screen(self):
        g = it.Game(random.Random(10))
        g.over = 30
        img = g.render()
        assert img.getpixel((32, 1)) != (255, 255, 255)
        assert any(img.getpixel((x, 12))[0] > 200 for x in range(64))


# ---------------------------------------------------------------------------
# Run loop
# ---------------------------------------------------------------------------

class TestRun:
    def test_paced_by_interruptible_sleep(self, clock, monkeypatch):
        monkeypatch.setattr(time, "sleep", lambda s: pytest.fail("time.sleep blocks stop"))
        rec = _Recorder()
        it.run(rec, duration=1.0)
        assert it.FPS <= len(rec.images) <= it.FPS + 1 and rec.cleared == 1

    def test_game_carries_over_between_slots(self, clock):
        it.run(_Recorder(), duration=2.0)
        game = it._session["game"]
        tick = game.tick
        it.run(_Recorder(), duration=1.0)
        assert it._session["game"] is game and game.tick > tick

    def test_finished_game_restarts_and_keeps_best(self, clock):
        old = it.Game(random.Random(1), best=700)
        old.over = it.GAME_OVER_FRAMES + 1
        it._session["game"] = old
        it.run(_Recorder(), duration=0.2)
        assert it._session["game"] is not old
        assert it._session["best"] == 700 and it._session["game"].best == 700

    def test_stop_ends_the_slot(self, clock):
        rec = _Recorder(stop_after=5)
        it.run(rec, duration=30)
        assert len(rec.images) == 5

    def test_slow_frames_skip_the_sleep(self, monkeypatch):
        now = [0.0]

        class _Slow:
            @staticmethod
            def monotonic():
                now[0] += 0.05
                return now[0]

        monkeypatch.setattr(it, "time", _Slow)
        monkeypatch.setattr(it, "interruptible_sleep", lambda s: pytest.fail("no time left"))
        rec = _Recorder()
        it.run(rec, duration=1.0)
        assert rec.images

    def test_errors_are_logged_and_cleared(self, clock, monkeypatch, caplog):
        monkeypatch.setattr(it.Game, "update", lambda self: (_ for _ in ()).throw(RuntimeError("tower fell")))
        rec = _Recorder()
        it.run(rec, duration=1)
        assert rec.cleared == 1 and "tower fell" in caplog.text

    def test_clear_failure_is_swallowed(self, clock):
        class _Broken(_Recorder):
            def Clear(self):
                raise OSError("gone")

        it.run(_Broken(), duration=0.1)

    def test_frame_cost_is_small(self):
        g = it.Game(random.Random(13))
        start = time.perf_counter()
        for _ in range(600):
            g.update()
            g.render()
        assert (time.perf_counter() - start) / 600 < 0.01
