"""Tests for the holiday slot and its scenes."""

import importlib
import json
import random
import time
from datetime import date

import pytest

from src.display import _shared, holidays
from src.display.holidays._scene import scale
from src.display.holidays import (_scene, ball_drop, cupid, egg_hunt, fireworks, flag_wave, pot_of_gold,
                                  santa_sleigh, snowman, turkey)
from src.feature_registry import FEATURE_MODULES, HOLIDAY_MODULES, LAUNCHABLE_MODULES

SCENES = [
    (snowman.Snowman, snowman.CYCLE),
    (santa_sleigh.SantaSleigh, _scene.FPS * 30),
    (fireworks.Fireworks, fireworks.CYCLE),
    (ball_drop.BallDrop, ball_drop.CYCLE),
    (cupid.Cupid, cupid.CYCLE),
    (pot_of_gold.PotOfGold, pot_of_gold.CYCLE),
    (egg_hunt.EggHunt, egg_hunt.CYCLE),
    (flag_wave.FlagWave, flag_wave.CYCLE),
    (turkey.Turkey, turkey.CYCLE),
]
SCENE_CLASSES = {
    snowman: snowman.Snowman, santa_sleigh: santa_sleigh.SantaSleigh, fireworks: fireworks.Fireworks,
    ball_drop: ball_drop.BallDrop, cupid: cupid.Cupid, pot_of_gold: pot_of_gold.PotOfGold,
    egg_hunt: egg_hunt.EggHunt, flag_wave: flag_wave.FlagWave, turkey: turkey.Turkey,
}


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
def _clean():
    _shared.clear_stop()
    yield
    _shared.clear_stop()


@pytest.fixture
def clock(monkeypatch):
    now = [0.0]
    sleeps = []

    class _Time:
        @staticmethod
        def monotonic():
            return now[0]

    def fake_sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds
        return not _shared.should_stop()

    monkeypatch.setattr(_scene, "time", _Time)
    monkeypatch.setattr(_scene, "interruptible_sleep", fake_sleep)
    return sleeps


def _lit(img, threshold=40):
    raw = img.tobytes()
    return sum(1 for i in range(0, len(raw), 3) if max(raw[i:i + 3]) > threshold) / (img.width * img.height)


def _play_through(scene, frames, every=1):
    out = {}
    for n in range(1, frames + 1):
        scene.update()
        img = scene.render()
        if n % every == 0:
            out[n] = img
    return out


# ---------------------------------------------------------------------------
# Calendar and slot
# ---------------------------------------------------------------------------

class TestCalendar:
    @pytest.mark.parametrize("day, expected", [
        (date(2026, 12, 8), "christmas"),
        (date(2026, 12, 1), "christmas"),
        (date(2026, 12, 26), "christmas"),
        (date(2026, 12, 27), "new_year"),
        (date(2026, 12, 31), "new_year"),
        (date(2027, 1, 1), "new_year"),
        (date(2027, 1, 2), "new_year"),
        (date(2027, 1, 3), "valentines"),
        (date(2027, 2, 1), "valentines"),
        (date(2027, 2, 14), "valentines"),
        (date(2027, 2, 15), "st_patricks"),
        (date(2027, 3, 17), "st_patricks"),
        (date(2027, 3, 18), "easter"),
        (date(2027, 3, 28), "easter"),
        (date(2027, 3, 29), "july_4th"),
        (date(2027, 6, 28), "july_4th"),
        (date(2027, 7, 5), "july_4th"),
        (date(2027, 7, 6), "halloween"),
        (date(2027, 10, 1), "halloween"),
        (date(2027, 10, 31), "halloween"),
        (date(2027, 11, 1), "thanksgiving"),
        (date(2027, 11, 25), "thanksgiving"),
        (date(2027, 11, 26), "christmas"),
        (date(2027, 11, 30), "christmas"),
        (date(2028, 3, 20), "easter"),
        (date(2028, 4, 3), "easter"),
        (date(2028, 4, 16), "easter"),
    ])
    def test_current_or_upcoming_holiday(self, day, expected):
        assert holidays.current_holiday(day) == expected

    def test_defaults_to_today(self, monkeypatch):
        class _Date(date):
            @classmethod
            def today(cls):
                return date(2026, 12, 30)

        monkeypatch.setattr(holidays, "date", _Date)
        assert holidays.current_holiday() == "new_year"

    def test_every_day_of_two_years_has_a_holiday(self):
        day = date(2026, 1, 1)
        while day.year < 2028:
            assert holidays.current_holiday(day) in holidays.HOLIDAYS
            day = date.fromordinal(day.toordinal() + 1)

    @pytest.mark.parametrize("year", range(2026, 2060))
    def test_windows_do_not_overlap(self, year):
        spans = sorted(window(year) for window, _ in holidays.HOLIDAYS.values())
        assert all(a[0] <= a[1] for a in spans)
        assert all(a[1] < b[0] for a, b in zip(spans, spans[1:]))

    @pytest.mark.parametrize("year, sunday", [
        (2026, date(2026, 4, 5)), (2027, date(2027, 3, 28)), (2028, date(2028, 4, 16)),
        (2035, date(2035, 3, 25)), (2038, date(2038, 4, 25)), (2285, date(2285, 3, 22)),
    ])
    def test_easter_dates(self, year, sunday):
        assert holidays.easter(year) == sunday

    @pytest.mark.parametrize("year, day", [(2026, 26), (2027, 25), (2028, 23), (2029, 22), (2030, 28)])
    def test_thanksgiving_is_the_fourth_thursday(self, year, day):
        assert holidays.thanksgiving(year) == date(year, 11, day)

    def test_easter_never_starts_before_st_patricks_ends(self):
        first, last = holidays._easter_window(2285)
        assert first == date(2285, 3, 18) and last == date(2285, 3, 22)


class TestRegistry:
    def test_holiday_slot_is_a_carousel_feature(self):
        assert FEATURE_MODULES["holiday"] == "src.display.holidays"

    def test_holiday_scenes_are_not_carousel_features(self):
        assert not set(HOLIDAY_MODULES) & set(FEATURE_MODULES)

    def test_holiday_scenes_stay_launchable(self):
        assert set(HOLIDAY_MODULES) <= set(LAUNCHABLE_MODULES)
        assert set(FEATURE_MODULES) <= set(LAUNCHABLE_MODULES)

    def test_groups_and_registry_list_the_same_scenes(self):
        grouped = [p for _, paths in holidays.HOLIDAYS.values() for p in paths]
        assert sorted(grouped) == sorted(HOLIDAY_MODULES.values())

    @pytest.mark.parametrize("path", sorted(HOLIDAY_MODULES.values()))
    def test_every_scene_module_has_run(self, path):
        assert callable(importlib.import_module(path).run)

    def test_default_config_has_the_slot_and_no_grouped_scenes(self):
        with open(holidays._CONFIG_PATH) as f:
            names = [i["name"] for i in json.load(f)["sequence"]]
        assert "holiday" in names
        assert not set(HOLIDAY_MODULES) & set(names)


class TestPick:
    def test_never_repeats_back_to_back(self):
        session = {"last": None, "rng": random.Random(3)}
        picks = [holidays.pick_scene("christmas", session) for _ in range(30)]
        assert all(a != b for a, b in zip(picks, picks[1:]))
        assert set(picks) == set(holidays.HOLIDAYS["christmas"][1])

    def test_varies_across_a_bigger_group(self):
        session = {"last": None, "rng": random.Random(5)}
        picks = {holidays.pick_scene("halloween", session) for _ in range(40)}
        assert picks == set(holidays.HOLIDAYS["halloween"][1])

    def test_single_scene_group_repeats(self, monkeypatch):
        monkeypatch.setitem(holidays.HOLIDAYS, "solo", (lambda y: (date(y, 5, 1), date(y, 5, 2)), ["a.b"]))
        session = {"last": "a.b", "rng": random.Random(1)}
        assert holidays.pick_scene("solo", session) == "a.b"

    def test_uses_module_session_by_default(self, monkeypatch):
        monkeypatch.setitem(holidays._session, "last", None)
        path = holidays.pick_scene("new_year")
        assert holidays._session["last"] == path


class TestOverride:
    def _config(self, tmp_path, monkeypatch, body):
        p = tmp_path / "config.json"
        p.write_text(body)
        monkeypatch.setattr(holidays, "_CONFIG_PATH", str(p))

    def test_known_override(self, tmp_path, monkeypatch):
        self._config(tmp_path, monkeypatch, json.dumps({"holiday_override": "new_year"}))
        assert holidays._override() == "new_year"

    def test_unknown_override_is_ignored(self, tmp_path, monkeypatch, caplog):
        self._config(tmp_path, monkeypatch, json.dumps({"holiday_override": "arbor_day"}))
        assert holidays._override() is None
        assert "arbor_day" in caplog.text

    @pytest.mark.parametrize("body", ["{}", "not json", "[1, 2]"])
    def test_missing_or_broken_config(self, tmp_path, monkeypatch, body):
        self._config(tmp_path, monkeypatch, body)
        assert holidays._override() is None

    def test_missing_file(self, monkeypatch):
        monkeypatch.setattr(holidays, "_CONFIG_PATH", "/nonexistent/config.json")
        assert holidays._override() is None


class TestSlotRun:
    def test_runs_the_picked_scene(self, monkeypatch):
        calls = []
        monkeypatch.setattr(holidays, "_override", lambda: "christmas")
        monkeypatch.setattr(holidays, "pick_scene", lambda h: "src.display.holidays.snowman")
        monkeypatch.setattr(snowman, "run", lambda m, duration: calls.append(duration))
        holidays.run(_Recorder(), duration=12)
        assert calls == [12]

    def test_uses_calendar_without_override(self, monkeypatch):
        seen = []
        monkeypatch.setattr(holidays, "_override", lambda: None)
        monkeypatch.setattr(holidays, "current_holiday", lambda: "new_year")
        monkeypatch.setattr(holidays, "pick_scene", lambda h: seen.append(h) or "src.display.holidays.fireworks")
        monkeypatch.setattr(fireworks, "run", lambda m, duration: None)
        holidays.run(_Recorder(), duration=1)
        assert seen == ["new_year"]

    def test_failing_scene_is_logged_and_panel_cleared(self, monkeypatch, caplog):
        monkeypatch.setattr(holidays, "_override", lambda: None)
        monkeypatch.setattr(holidays, "pick_scene", lambda h: "src.display.holidays.does_not_exist")
        rec = _Recorder()
        holidays.run(rec, duration=1)
        assert rec.cleared == 1
        assert "does_not_exist" in caplog.text

    def test_clear_failure_is_swallowed(self, monkeypatch):
        class _Broken(_Recorder):
            def Clear(self):
                raise OSError("gone")

        monkeypatch.setattr(holidays, "_override", lambda: None)
        monkeypatch.setattr(holidays, "pick_scene", lambda h: "src.display.holidays.does_not_exist")
        holidays.run(_Broken(), duration=1)


# ---------------------------------------------------------------------------
# Shared frame loop
# ---------------------------------------------------------------------------

class _Counter:
    def __init__(self, fail_at=None):
        self.n = 0
        self.fail_at = fail_at

    def update(self):
        self.n += 1
        if self.n == self.fail_at:
            raise RuntimeError("scene broke")

    def render(self):
        from PIL import Image
        return Image.new("RGB", (64, 64))


class TestPlay:
    def test_paced_by_interruptible_sleep(self, clock, monkeypatch):
        monkeypatch.setattr(time, "sleep", lambda s: pytest.fail("time.sleep blocks stop"))
        rec = _Recorder()
        _scene.play(rec, _Counter(), 1.0)
        assert _scene.FPS <= len(rec.images) <= _scene.FPS + 1
        assert rec.cleared == 1

    def test_stop_ends_the_slot(self, clock):
        rec = _Recorder(stop_after=4)
        _scene.play(rec, _Counter(), 10.0)
        assert len(rec.images) == 4

    def test_error_is_logged_and_cleared(self, clock, caplog):
        rec = _Recorder()
        _scene.play(rec, _Counter(fail_at=3), 10.0, "counter")
        assert rec.cleared == 1 and len(rec.images) == 2
        assert "scene broke" in caplog.text

    def test_clear_failure_is_swallowed(self, clock):
        class _Broken(_Recorder):
            def Clear(self):
                raise OSError("gone")

        _scene.play(_Broken(), _Counter(), 0.1)

    def test_slow_frames_skip_sleep(self, monkeypatch):
        now = [0.0]

        class _Slow:
            @staticmethod
            def monotonic():
                now[0] += 0.05
                return now[0]

        monkeypatch.setattr(_scene, "time", _Slow)
        monkeypatch.setattr(_scene, "interruptible_sleep", lambda s: pytest.fail("no time left"))
        rec = _Recorder()
        _scene.play(rec, _Counter(), 1.0)
        assert rec.images

    def test_helpers(self):
        assert _scene.lerp(0, 10, 0.25) == 2.5
        assert _scene.mix((0, 0, 0), (200, 100, 50), 2) == (200, 100, 50)
        assert _scene.scale((200, 100, 50), 2) == (255, 200, 100)
        assert _scene.scale((10, 10, 10), -1) == (0, 0, 0)
        assert _scene.smoothstep(0.5) == 0.5
        img = _scene.sky((0, 0, 0), (100, 100, 100))
        assert img.size == (64, 64) and img.getpixel((5, 63)) == (100, 100, 100)


# ---------------------------------------------------------------------------
# Every scene
# ---------------------------------------------------------------------------

class TestEveryScene:
    @pytest.mark.parametrize("cls, frames", SCENES, ids=lambda v: getattr(v, "__name__", ""))
    def test_full_cycle_renders_lit_panel_frames(self, cls, frames):
        scene = cls(random.Random(1))
        imgs = _play_through(scene, frames, every=15)
        for img in imgs.values():
            assert img.size == (64, 64) and img.mode == "RGB"
        assert min(_lit(img, 8) for img in imgs.values()) > 0.2

    @pytest.mark.parametrize("cls, frames", SCENES, ids=lambda v: getattr(v, "__name__", ""))
    def test_seeded_scenes_repeat(self, cls, frames):
        a, b = cls(random.Random(9)), cls(random.Random(9))
        for _ in range(90):
            a.update()
            b.update()
        assert a.render().tobytes() == b.render().tobytes()

    @pytest.mark.parametrize("cls, frames", SCENES, ids=lambda v: getattr(v, "__name__", ""))
    def test_animates(self, cls, frames):
        scene = cls(random.Random(2))
        imgs = _play_through(scene, 60, every=30)
        assert imgs[30].tobytes() != imgs[60].tobytes()

    @pytest.mark.parametrize("module", list(SCENE_CLASSES), ids=lambda m: m.__name__.rsplit(".", 1)[-1])
    def test_run_plays_through_the_shared_loop(self, module, clock):
        rec = _Recorder()
        module.run(rec, duration=0.5)
        assert len(rec.images) >= 10 and rec.cleared == 1

    @pytest.mark.parametrize("module", list(SCENE_CLASSES), ids=lambda m: m.__name__.rsplit(".", 1)[-1])
    def test_frame_cost_is_small(self, module):
        scene = SCENE_CLASSES[module](random.Random(4))
        start = time.perf_counter()
        for _ in range(300):
            scene.update()
            scene.render()
        assert (time.perf_counter() - start) / 300 < 0.01


# ---------------------------------------------------------------------------
# Snowman
# ---------------------------------------------------------------------------

def _snowman_at(tick, seed=1):
    s = snowman.Snowman(random.Random(seed))
    while s.tick < tick:
        s.update()
    return s


class TestSnowman:
    def test_build_order(self):
        s = snowman
        assert s.T_BASE < s.T_MID < s.T_LIFT < s.T_HEAD < s.T_DETAIL < s.T_DONE < s.T_FLURRY < s.CYCLE

    def test_nothing_built_at_first(self):
        s = _snowman_at(5)
        assert s.base() is None and s.middle() is None and s.head() is None

    def test_base_grows_as_it_rolls(self):
        a = _snowman_at(snowman.T_BASE + 20).base()
        b = _snowman_at(snowman.T_BASE + snowman.ROLL - 20).base()
        assert b[0] > a[0] and b[2] > a[2]

    def test_base_ends_at_the_snowman_spot_full_size(self):
        x, y, r, _ = _snowman_at(snowman.T_MID).base()
        assert abs(x - snowman.SNOWMAN_X) < 0.5 and abs(r - snowman.BASE_R) < 0.01

    def test_rolling_packs_a_track(self):
        s = _snowman_at(snowman.T_BASE + snowman.ROLL)
        assert any(s.packed[: snowman.SNOWMAN_X])

    def test_middle_is_lifted_onto_the_base(self):
        x, y, r, _ = _snowman_at(snowman.T_LIFT + snowman.LIFT + 1).middle()
        assert abs(x - snowman.SNOWMAN_X) < 0.01 and abs(y - snowman.MID_CY) < 0.01

    def test_middle_arcs_upward_while_lifting(self):
        mid = _snowman_at(snowman.T_LIFT + snowman.LIFT // 2).middle()
        assert mid[1] < snowman.MID_CY

    def test_head_drops_and_settles(self):
        falling = _snowman_at(snowman.T_HEAD + snowman.DROP // 2).head()
        settled = _snowman_at(snowman.T_DETAIL).head()
        assert falling[1] < snowman.HEAD_CY
        assert abs(settled[1] - snowman.HEAD_CY) < 0.01

    def test_details_arrive_in_order(self):
        s = _snowman_at(snowman.T_DETAIL + snowman.DETAIL_STEP * 3)
        progress = [s.detail(n) for n in snowman.DETAILS]
        assert progress == sorted(progress, reverse=True)
        assert progress[0] == 1.0 and progress[-1] == 0.0

    def test_finished_snowman_is_complete(self):
        s = _snowman_at(snowman.T_DONE + 5)
        assert all(s.detail(n) == 1.0 for n in snowman.DETAILS)

    def test_flurry_hides_and_restarts(self):
        s = _snowman_at(snowman.T_FLURRY + snowman.FLURRY // 2 + 1)
        assert s.flurry() > 0.5 and s.cleared and s.head() is None
        assert not any(s.packed)
        s = _snowman_at(snowman.CYCLE + 5)
        assert s.flurry() == 0.0 and s.base() is None

    def test_snow_accumulates(self):
        s = snowman.Snowman(random.Random(1))
        before = sum(s.depth)
        for _ in range(snowman.T_BASE):
            s.update()
        assert sum(s.depth) > before
        assert max(s.depth) <= snowman.MAX_DRIFT

    def test_finished_snowman_has_carrot_and_hat(self):
        img = _snowman_at(snowman.T_DONE + 5).render()
        pixels = {img.getpixel((x, y)) for x in range(64) for y in range(64)}
        assert snowman.CARROT in pixels and snowman.HAT in pixels


# ---------------------------------------------------------------------------
# Santa's sleigh
# ---------------------------------------------------------------------------

class TestSantaSleigh:
    def test_first_pass_flies_left_to_right(self):
        s = santa_sleigh.SantaSleigh(random.Random(1))
        x0 = s.x
        for _ in range(20):
            s.update()
        assert s.dir == 1 and s.x > x0

    def test_passes_alternate_direction(self):
        s = santa_sleigh.SantaSleigh(random.Random(1))
        dirs = []
        for _ in range(_scene.FPS * 40):
            s.update()
            if not dirs or dirs[-1] != s.dir:
                dirs.append(s.dir)
        assert dirs[:3] == [1, -1, 1]
        assert s.passes >= 3

    def test_reindeer_lead_the_sleigh(self):
        s = santa_sleigh.SantaSleigh(random.Random(1))
        for d in (1, -1):
            s.dir = d
            xs = [s.deer_pos(i)[0] for i in range(santa_sleigh.DEER_COUNT)]
            assert all((b - a) * d > 0 for a, b in zip([s.x] + xs, xs))

    def test_presents_go_down_chimneys_and_light_the_house(self):
        s = santa_sleigh.SantaSleigh(random.Random(1))
        dropped = 0
        for _ in range(_scene.FPS * 60):
            before = len(s.presents)
            s.update()
            dropped += max(0, len(s.presents) - before)
        assert dropped >= 3
        assert any(h.glow > 0 for h in s.houses)

    def test_present_falls_toward_its_chimney(self):
        s = santa_sleigh.SantaSleigh(random.Random(1))
        h = s.houses[0]
        s.presents.append([h.chimney_x + 6, 5.0, 0.0, 0.0, h, (255, 0, 0)])
        for _ in range(200):
            s.update()
            if not s.presents:
                break
        assert not s.presents and h.glow > 0.5

    def test_sprite_flips(self):
        right = santa_sleigh._sprite(santa_sleigh.SLEIGH, False)
        left = santa_sleigh._sprite(santa_sleigh.SLEIGH, True)
        width = len(santa_sleigh.SLEIGH[0])
        assert sorted((width - 1 - x, y, c) for x, y, c in right) == sorted(left)

    def test_rudolph_nose_blinks_red(self):
        s = santa_sleigh.SantaSleigh(random.Random(1))
        seen = set()
        for _ in range(120):
            s.update()
            img = s.render()
            seen |= {img.getpixel((x, y)) for x in range(64) for y in range(40)}
        assert santa_sleigh.PALETTE["N"] in seen

    def test_houses_sit_on_the_ground(self):
        for h in santa_sleigh.SantaSleigh(random.Random(1)).houses:
            assert h.top + h.h == santa_sleigh.GROUND
            assert h.peak < h.top and h.chimney_top < h.top
            assert h.x <= h.chimney_x < h.x + h.w


# ---------------------------------------------------------------------------
# Fireworks and ball drop
# ---------------------------------------------------------------------------

class TestFireworks:
    def test_new_year_rolls_over_in_december(self):
        assert fireworks.new_year(date(2026, 12, 31)) == 2027
        assert fireworks.new_year(date(2027, 1, 1)) == 2027

    def test_new_year_defaults_to_today(self):
        assert fireworks.new_year() in (date.today().year, date.today().year + 1)

    def test_rockets_burst_on_screen(self):
        show = fireworks.Show(random.Random(1))
        for _ in range(40):
            show.launch()
        apexes = {}
        for _ in range(200):
            for k in show.rockets:
                apexes[id(k)] = min(apexes.get(id(k), 99), k["y"])
            show.update()
        assert not show.rockets
        assert all(3 <= y < fireworks.SKYLINE for y in apexes.values())

    @pytest.mark.parametrize("kind", fireworks.KINDS)
    def test_every_burst_kind_spreads_and_fades(self, kind):
        show = fireworks.Show(random.Random(1))
        show.burst(32, 20, kind, 0.3)
        assert len(show.sparks) > 8
        for _ in range(200):
            show.update()
        assert not show.sparks

    def test_finale_launches_more(self):
        def launches(start, frames):
            f = fireworks.Fireworks(random.Random(3), year=2027)
            f.tick = start
            count = 0
            for _ in range(frames):
                before = len(f.show.rockets)
                f.update()
                count += max(0, len(f.show.rockets) - before)
            return count

        assert launches(fireworks.FINALE, _scene.FPS * 3) > 2 * launches(0, _scene.FPS * 3)

    def test_greeting_shows_the_year_only_at_the_end(self):
        f = fireworks.Fireworks(random.Random(3), year=2031)
        assert f.text_alpha() == 0.0
        f.tick = fireworks.TEXT_IN + _scene.FPS * 2
        assert f.text_alpha() == 1.0
        f.tick = fireworks.CYCLE - 1
        assert f.text_alpha() < 0.1

    def test_greeting_glyphs_fit_the_panel(self):
        lit, shadow = fireworks._greeting(2027)
        assert lit and all(0 <= x < 64 and 0 <= y < fireworks.SKYLINE for x, y in lit)
        assert not set(lit) & set(shadow)

    def test_greeting_is_drawn_in_gold(self):
        f = fireworks.Fireworks(random.Random(3), year=2027)
        f.tick = fireworks.TEXT_IN + _scene.FPS * 2
        img = f.render()
        x, y = f.text[0]
        r, g, b = img.getpixel((x, y))
        assert r > 150 and g > 90 and b < r


class TestBallDrop:
    def _at(self, phase):
        b = ball_drop.BallDrop(random.Random(1), year=2027)
        while b.tick < phase:
            b.update()
        return b

    def test_countdown_runs_ten_to_one_then_zero(self):
        b = ball_drop.BallDrop(random.Random(1), year=2027)
        seen = []
        for _ in range(ball_drop.CYCLE):
            b.update()
            n = b.count()
            if n is not None and (not seen or seen[-1] != n):
                seen.append(n)
        assert seen == list(range(10, -1, -1))

    def test_each_count_lasts_a_second(self):
        b = self._at(ball_drop.T_COUNT)
        assert b.count() == 10
        b.tick = ball_drop.T_COUNT + _scene.FPS - 1
        assert b.count() == 10
        b.tick += 1
        assert b.count() == 9

    def test_ball_descends_during_the_countdown(self):
        ys = [self._at(t).ball_y() for t in (0, ball_drop.T_COUNT + 50, ball_drop.T_ZERO)]
        assert ys[0] == ball_drop.BALL_TOP and ys[-1] == ball_drop.BALL_BOTTOM
        assert ys[0] < ys[1] < ys[2]

    def test_ball_rises_back_up(self):
        b = self._at(ball_drop.T_RISE + ball_drop.RISE // 2)
        assert ball_drop.BALL_TOP < b.ball_y() < ball_drop.BALL_BOTTOM
        b.tick = ball_drop.CYCLE
        assert b.ball_y() == ball_drop.BALL_TOP and b.count() is None

    def test_midnight_brings_confetti_and_fireworks(self):
        b = self._at(ball_drop.T_ZERO)
        assert b.celebrating()
        assert len(b.confetti) > 100 and b.show.rockets

    def test_confetti_lands_and_clears(self):
        b = self._at(ball_drop.T_RISE)
        assert b.confetti
        for _ in range(_scene.FPS * 10):
            b.update()
            assert not b.celebrating() or b.phase < ball_drop.T_RISE
        assert not b.confetti

    def test_midnight_flashes(self):
        before = _lit(self._at(ball_drop.T_ZERO - 1).render(), 150)
        flash = _lit(self._at(ball_drop.T_ZERO).render(), 150)
        assert flash > before + 0.3

    def test_year_is_shown_at_midnight(self):
        img = self._at(ball_drop.T_ZERO + _scene.FPS).render()
        band = [img.getpixel((x, y)) for x in range(64) for y in range(42, 56)]
        assert sum(1 for r, g, b in band if r > 200 and g > 150) > 40


def _scene_at(cls, tick, seed=1):
    s = cls(random.Random(seed))
    while s.tick < tick:
        s.update()
    return s


# ---------------------------------------------------------------------------
# Valentine's: Cupid
# ---------------------------------------------------------------------------

class TestCupid:
    def test_heart_mask_is_a_heart(self):
        cells = set(cupid.heart_mask(12))
        assert (0, 0) in cells and (0, 11) in cells and (0, 13) not in cells
        assert (6, -6) in cells and (0, -12) not in cells

    def test_beat_peaks_on_lub_then_dub(self):
        period = 30
        lub, dub, rest = cupid.beat(3, period), cupid.beat(9, period), cupid.beat(20, period)
        assert lub > dub > rest

    def test_arrow_is_loosed_then_hits_the_heart(self):
        assert _scene_at(cupid.Cupid, cupid.T_SHOOT - 1).arrow_x is None
        s = _scene_at(cupid.Cupid, cupid.T_SHOOT)
        assert s.arrow_x is not None and s.hit_at is None
        while s.hit_at is None:
            s.update()
        assert s.arrow_x >= cupid.ARROW_STOP and s.burst

    def test_heart_fills_then_drains(self):
        s = _scene_at(cupid.Cupid, cupid.T_SHOOT)
        assert s.fill() == 0.0
        while s.hit_at is None:
            s.update()
        for _ in range(cupid.FILL_TIME):
            s.update()
        assert s.fill() == 1.0
        while s.tick < cupid.CYCLE - 1:
            s.update()
        assert s.fill() < 0.05

    def test_message_shows_after_the_hit_and_advances(self):
        s = _scene_at(cupid.Cupid, cupid.T_SHOOT)
        assert s.text_alpha() == 0.0
        first = s.message
        while s.tick < cupid.CYCLE - cupid.DRAIN_TIME - 1:
            s.update()
        assert s.text_alpha() > 0.9
        while s.tick != 0:
            s.update()
        assert s.message == (first + 1) % len(cupid.MESSAGES)

    def test_cupid_flies_off_after_the_shot(self):
        s = _scene_at(cupid.Cupid, cupid.CYCLE - 5)
        x, y = s.cupid_pos()
        assert x > cupid.WIDTH and y < cupid.HEART_CY


# ---------------------------------------------------------------------------
# St. Patrick's: pot of gold
# ---------------------------------------------------------------------------

class TestPotOfGold:
    def test_rainbow_feet_land_on_the_hill_and_in_the_pot(self):
        lx, ly = pot_of_gold.arc_point(0.0)
        rx, ry = pot_of_gold.arc_point(1.0)
        assert ly == ry == pot_of_gold.ARC_BASE and lx < rx
        assert abs(rx - pot_of_gold.POT_X) <= 1

    def test_rainbow_paints_left_to_right(self):
        s = _scene_at(pot_of_gold.PotOfGold, pot_of_gold.T_ARC // 2)
        prog = s.arc_progress()
        assert 0.0 < prog < 1.0
        assert _scene_at(pot_of_gold.PotOfGold, pot_of_gold.T_ARC).arc_progress() == 1.0
        left = [p for x, y, p, c in s.arc if p < 0.1]
        right = [p for x, y, p, c in s.arc if p > 0.9]
        assert left and right and max(left) <= prog <= min(right)

    def test_coins_slide_into_the_pot_and_heap_up(self):
        assert _scene_at(pot_of_gold.PotOfGold, pot_of_gold.T_ARC).landed() == 0
        s = _scene_at(pot_of_gold.PotOfGold, pot_of_gold.T_ARC + pot_of_gold.COIN_EVERY // 2)
        (x, y, _spin), = s.coins()
        assert x < pot_of_gold.ARC_CX and y < pot_of_gold.ARC_BASE
        assert _scene_at(pot_of_gold.PotOfGold, pot_of_gold.T_POP).landed() == pot_of_gold.COINS

    def test_leprechaun_pops_up_tips_his_hat_and_ducks_with_the_gold(self):
        assert _scene_at(pot_of_gold.PotOfGold, pot_of_gold.T_POP - 1).leprechaun_rise() == 0.0
        up = _scene_at(pot_of_gold.PotOfGold, pot_of_gold.TIPS[0] + pot_of_gold.TIP_TIME // 2)
        assert up.leprechaun_rise() == 1.0 and up.hat_lift() > 0.9 and up.text_alpha() > 0.0
        gone = _scene_at(pot_of_gold.PotOfGold, pot_of_gold.T_DUCK + pot_of_gold.POP_TIME)
        assert gone.leprechaun_rise() == 0.0 and gone.landed() == 0

    def test_gold_glints_in_the_pot(self):
        s = _scene_at(pot_of_gold.PotOfGold, pot_of_gold.T_POP)
        heap = [s.render().getpixel((pot_of_gold.POT_X + dx, pot_of_gold.POT_Y - 1)) for dx in (-2, 0, 2)]
        assert all(r > 150 and g > 90 and b < 120 for r, g, b in heap)


# ---------------------------------------------------------------------------
# Easter: egg hunt
# ---------------------------------------------------------------------------

class TestEggHunt:
    def test_bunny_drops_one_egg_at_each_spot(self):
        assert len(egg_hunt.DROPS) == len(egg_hunt.SPOTS)
        for i, t in enumerate(egg_hunt.DROPS):
            s = _scene_at(egg_hunt.EggHunt, t)
            x, _y, hopping = s.bunny()
            assert x == egg_hunt.SPOTS[i] and not hopping and s.eggs_shown() == i + 1

    def test_bunny_hops_off_the_panel(self):
        s = _scene_at(egg_hunt.EggHunt, egg_hunt.T_GONE - 1)
        assert s.bunny()[0] > egg_hunt.WIDTH - egg_hunt.BUNNY_W
        assert _scene_at(egg_hunt.EggHunt, egg_hunt.T_GONE).bunny() is None

    def test_hops_leave_the_ground(self):
        start, end, *_ = egg_hunt.STEPS[0]
        s = _scene_at(egg_hunt.EggHunt, (start + end) // 2)
        _x, y, hopping = s.bunny()
        assert hopping and y < egg_hunt.GROUND - egg_hunt.BUNNY_H + 1

    def test_eggs_are_all_painted_differently(self):
        s = egg_hunt.EggHunt(random.Random(3))
        assert len({tuple(sorted(e.items())) for e in s.eggs}) == len(egg_hunt.SPOTS)

    def test_eggs_are_repainted_each_round(self):
        s = egg_hunt.EggHunt(random.Random(3))
        before = s.eggs
        while s.tick != egg_hunt.CYCLE - 1:
            s.update()
        s.update()
        assert s.round == 1 and s.eggs != before

    def test_egg_wobbles_cracks_then_hatches_a_chick(self):
        assert _scene_at(egg_hunt.EggHunt, egg_hunt.T_WOBBLE - 1).wobble() == 0
        assert any(_scene_at(egg_hunt.EggHunt, egg_hunt.T_WOBBLE + k).wobble() for k in range(8))

        def chick_pixels(tick):
            img = _scene_at(egg_hunt.EggHunt, tick).render()
            x0 = egg_hunt.SPOTS[egg_hunt.HATCHER]
            return sum(1 for x in range(x0 - 1, x0 + egg_hunt.EGG_W + 2) for y in range(40, egg_hunt.GROUND + 1)
                       if img.getpixel((x, y)) == egg_hunt.CHICK_COLORS["y"])

        assert chick_pixels(egg_hunt.T_HATCH - 1) == 0
        assert chick_pixels(egg_hunt.T_HATCH + egg_hunt.HATCH_TIME) > 10

    def test_greeting_and_fade_out(self):
        assert _scene_at(egg_hunt.EggHunt, egg_hunt.T_TEXT).text_alpha() == 0.0
        assert _scene_at(egg_hunt.EggHunt, egg_hunt.T_TEXT + egg_hunt.FPS).text_alpha() == 1.0
        assert _scene_at(egg_hunt.EggHunt, egg_hunt.CYCLE - 1).scene_alpha() < 0.05


# ---------------------------------------------------------------------------
# Fourth of July: flag
# ---------------------------------------------------------------------------

class TestFlagWave:
    def test_flag_has_thirteen_stripes_and_a_starry_canton(self):
        stripes = [flag_wave.flag_color(flag_wave.FLAG_W - 1, v * flag_wave.STRIPE) for v in range(13)]
        assert stripes == [flag_wave.RED if i % 2 == 0 else flag_wave.WHITE for i in range(13)]
        canton = [flag_wave.flag_color(u, v) for u in range(flag_wave.CANTON_W) for v in range(flag_wave.CANTON_H)]
        assert set(canton) == {flag_wave.BLUE, flag_wave.STAR} and canton.count(flag_wave.STAR) >= 40

    def test_flag_ripples_more_away_from_the_pole(self):
        s = flag_wave.FlagWave(random.Random(1))
        near = [abs(s.wave(1)[0]) for s.tick in range(60)]
        far = [abs(s.wave(flag_wave.FLAG_W - 1)[0]) for s.tick in range(60)]
        assert max(far) > 2 * max(near) and max(far) <= flag_wave.WAVE_AMP + 0.1

    def test_flag_moves_but_the_pole_stays(self):
        a = _scene_at(flag_wave.FlagWave, 10).render()
        b = _scene_at(flag_wave.FlagWave, 25).render()
        assert a.crop((flag_wave.FLAG_X, 0, flag_wave.FLAG_X + flag_wave.FLAG_W, 64)).tobytes() != \
            b.crop((flag_wave.FLAG_X, 0, flag_wave.FLAG_X + flag_wave.FLAG_W, 64)).tobytes()
        assert a.getpixel((flag_wave.POLE_X, 40)) == b.getpixel((flag_wave.POLE_X, 40)) == flag_wave.POLE

    def test_bursts_are_red_white_and_blue(self):
        s = flag_wave.FlagWave(random.Random(1))
        for hue in (0.1, 0.5, 0.9):
            s.show.burst(32, 12, "peony", hue)
        colors = {p.color for p in s.show.sparks}
        assert colors <= set(flag_wave.SHOW_COLORS) | {(255, 255, 255)} and len(colors) >= 3

    def test_greeting_only_after_the_finale(self):
        assert _scene_at(flag_wave.FlagWave, flag_wave.TEXT_IN).text_alpha() == 0.0
        assert _scene_at(flag_wave.FlagWave, flag_wave.TEXT_IN + flag_wave.FPS).text_alpha() == 1.0


# ---------------------------------------------------------------------------
# Thanksgiving: turkey
# ---------------------------------------------------------------------------

class TestTurkey:
    def test_walks_in_stops_and_walks_off(self):
        start = _scene_at(turkey.Turkey, 1)
        assert start.turkey_x() < 0 and start.walking()
        mid = _scene_at(turkey.Turkey, turkey.T_FAN)
        assert mid.turkey_x() == turkey.SPOT_X and not mid.walking()
        end = _scene_at(turkey.Turkey, turkey.CYCLE - 1)
        assert end.turkey_x() > turkey.WIDTH and end.walking()

    def test_tail_fans_open_then_folds(self):
        assert _scene_at(turkey.Turkey, turkey.T_FAN).fan() == 0.0
        assert _scene_at(turkey.Turkey, turkey.T_FAN + turkey.FAN_TIME).fan() == 1.0
        assert _scene_at(turkey.Turkey, turkey.T_LEAVE).fan() == 0.0

    def test_open_fan_is_wide(self):
        folded = _scene_at(turkey.Turkey, turkey.T_FAN).render()
        open_ = _scene_at(turkey.Turkey, turkey.T_FAN + turkey.FAN_TIME).render()
        cream = turkey.FEATHER_BANDS[0][1]

        def tips(img):
            return sum(1 for x in range(64) for y in range(64) if img.getpixel((x, y)) in (cream, scale(cream, 0.82)))

        assert tips(open_) > 3 * max(1, tips(folded))

    def test_gobbles_twice_with_a_bubble(self):
        assert not _scene_at(turkey.Turkey, turkey.GOBBLES[0] - 1).gobbling()
        for g in turkey.GOBBLES:
            s = _scene_at(turkey.Turkey, g + 2)
            assert s.gobbling()
            img = s.render()
            assert sum(1 for x in range(64) for y in range(20, 40) if img.getpixel((x, y)) == (255, 250, 235)) > 20

    def test_message_after_the_first_gobble(self):
        assert _scene_at(turkey.Turkey, turkey.GOBBLES[0]).text_alpha() == 0.0
        assert _scene_at(turkey.Turkey, turkey.GOBBLES[1]).text_alpha() == 1.0
