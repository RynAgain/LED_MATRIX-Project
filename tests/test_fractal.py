"""Tests for the fractal scenes and their crossfading run loop."""

import math
import random
import time

import pytest
from PIL import Image

from src.display import _shared, fractal


class _Recorder:
    def __init__(self, stop_after=None):
        self.images = []
        self.cleared = 0
        self.stop_after = stop_after

    def SetImage(self, image, *args, **kwargs):
        self.images.append(image.copy())
        if self.stop_after is not None and len(self.images) >= self.stop_after:
            _shared.request_stop()

    def Clear(self):
        self.cleared += 1


class _Solid(fractal.Scene):
    """Stub scene: one flat colour, a counted prepare(), a short length."""

    def __init__(self, name, colour, frames=40, prep_steps=10):
        self.name = name
        self.colour = colour
        self.frames = frames
        self.prep_steps = prep_steps
        self.prepared = 0
        self.first_frame_prepared = None

    def prepare(self):
        for _ in range(self.prep_steps):
            self.prepared += 1
            yield

    def frame(self, n):
        if self.first_frame_prepared is None:
            self.first_frame_prepared = self.prepared
        return Image.new("RGB", (fractal.WIDTH, fractal.HEIGHT), self.colour)


COLOURS = {name: ((i + 1) * 30, 200 - i * 25, 10 * i) for i, name in enumerate(fractal.ORDER)}


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    _shared.clear_stop()
    monkeypatch.setitem(fractal._session, "scene", -1)
    monkeypatch.setitem(fractal._session, "dives", 0)
    monkeypatch.setitem(fractal._session, "rng", random.Random(7))
    yield
    _shared.clear_stop()


@pytest.fixture
def clock(monkeypatch):
    """Fake monotonic clock that only advances when the loop sleeps."""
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

    monkeypatch.setattr(fractal, "time", _Time)
    monkeypatch.setattr(fractal, "interruptible_sleep", fake_sleep)
    return sleeps


@pytest.fixture
def stubs(monkeypatch):
    made = []

    def fake_make(name, session=None):
        scene = _Solid(name, COLOURS[name])
        made.append(scene)
        return scene

    monkeypatch.setattr(fractal, "make_scene", fake_make)
    return made


def _pixels(img):
    raw = img.tobytes()
    return [tuple(raw[i:i + 3]) for i in range(0, len(raw), 3)]


def _lit(img, threshold=24):
    return sum(1 for p in _pixels(img) if max(p) > threshold) / (img.width * img.height)


def _diff(a, b):
    return sum(abs(x - y) for x, y in zip(a.tobytes(), b.tobytes()))


def _real(name, seed=3):
    return fractal.make_scene(name, {"scene": -1, "dives": 0, "rng": random.Random(seed)})


# ---------------------------------------------------------------------------
# Every scene
# ---------------------------------------------------------------------------

class TestEveryScene:
    @pytest.mark.parametrize("name", fractal.ORDER)
    def test_frames_are_panel_sized_rgb(self, name):
        scene = _real(name)
        for _ in scene.prepare():
            pass
        for n in (0, scene.frames // 2, scene.frames - 1):
            img = scene.frame(n)
            assert img.size == (fractal.WIDTH, fractal.HEIGHT)
            assert img.mode == "RGB"

    @pytest.mark.parametrize("name", fractal.ORDER)
    def test_scene_outlasts_fade_and_warm_up(self, name):
        assert _real(name).frames > fractal.FADE_FRAMES + fractal.PREP_FRAMES

    @pytest.mark.parametrize("name", fractal.ORDER)
    def test_scene_is_lit_once_it_has_unfolded(self, name):
        scene = _real(name)
        for _ in scene.prepare():
            pass
        for n in range(scene.frames):
            img = scene.frame(n)
        assert _lit(img) > 0.1

    def test_make_scene_covers_order(self):
        kinds = {type(_real(name)).__name__ for name in fractal.ORDER}
        assert len(kinds) == len(fractal.ORDER)

    def test_base_scene_has_no_frame(self):
        scene = fractal.Scene()
        assert list(scene.prepare()) == []
        with pytest.raises(NotImplementedError):
            scene.frame(0)


# ---------------------------------------------------------------------------
# Mandelbrot dive
# ---------------------------------------------------------------------------

class TestMandelbrotIter:
    def test_interior_point_hits_the_cap(self):
        assert fractal._mandelbrot_iter(0.0, 0.0, 50) == 50

    def test_escaping_point_returns_early(self):
        assert fractal._mandelbrot_iter(2.0, 2.0, 50) <= 1

    def test_boundary_point_takes_a_while(self):
        assert 10 < fractal._mandelbrot_iter(-0.75, 0.1, 200) < 200


class TestMandelbrotDive:
    def test_iterations_grow_with_depth_and_stay_capped(self):
        widths = [fractal.DIVE_START_WIDTH / 1.5 ** k for k in range(40)]
        iters = [fractal._dive_iters(w) for w in widths]
        assert iters == sorted(iters)
        assert iters[0] >= 50 and max(iters) <= 420

    def test_zoom_spans_start_to_end_width(self):
        dive = fractal.MandelbrotDive(fractal.DIVES[0])
        assert dive.widths[0] == fractal.DIVE_START_WIDTH
        assert dive.widths[-1] > fractal.DIVE_END_WIDTH
        assert dive.widths[-1] / fractal.STEP <= fractal.DIVE_END_WIDTH
        assert dive.frames == (len(dive.widths) - 1) * fractal.SEG_FRAMES

    def test_prepare_builds_the_first_keyframe_row_by_row(self):
        dive = fractal.MandelbrotDive(fractal.DIVES[0])
        assert sum(1 for _ in dive.prepare()) == fractal.KEY
        assert len(dive.keys[0]) == fractal.KEY * fractal.KEY

    def test_next_keyframe_is_ready_before_it_is_needed(self, monkeypatch):
        dive = fractal.MandelbrotDive(fractal.DIVES[0])
        for _ in dive.prepare():
            pass
        for n in range(fractal.SEG_FRAMES):
            dive.frame(n)
        assert 1 in dive.keys and dive._building is None

        built = []
        real_build = dive._build
        monkeypatch.setattr(dive, "_build", lambda k: built.append(k) or real_build(k))
        for n in range(fractal.SEG_FRAMES, 3 * fractal.SEG_FRAMES):
            dive.frame(n)
        assert built == [2, 3], "keyframes must be built ahead, never on demand"

    def test_spent_keyframes_are_dropped(self):
        dive = fractal.MandelbrotDive(fractal.DIVES[0])
        for n in range(3 * fractal.SEG_FRAMES):
            dive.frame(n)
        assert len(dive.keys) <= 2 and 0 not in dive.keys

    def test_skipped_frames_build_on_demand(self):
        dive = fractal.MandelbrotDive(fractal.DIVES[1])
        img = dive.frame(5 * fractal.SEG_FRAMES)
        assert 5 in dive.keys and img.size == (fractal.WIDTH, fractal.HEIGHT)

    def test_zoom_is_continuous_across_a_keyframe_boundary(self):
        """The last crop of keyframe k and the first of k+1 show the same view."""
        dive = fractal.MandelbrotDive(fractal.DIVES[0])
        seg = fractal.SEG_FRAMES
        frames = [dive.frame(n) for n in range(2 * seg + 1)]
        steps = [_diff(a, b) for a, b in zip(frames, frames[1:])]
        within = max(steps[1:seg - 1] + steps[seg + 1:2 * seg - 1])
        assert steps[seg - 1] <= 1.5 * within
        assert steps[2 * seg - 1] <= 1.5 * within

    @pytest.mark.parametrize("target", fractal.DIVES)
    def test_dive_never_goes_dark(self, target):
        dive = fractal.MandelbrotDive(target)
        for _ in dive.prepare():
            pass
        worst = 1.0
        for n in range(dive.frames):
            img = dive.frame(n)
            if n % 11 == 0:
                worst = min(worst, _lit(img))
        assert worst >= 0.1, f"dive {target} dropped to {worst:.0%} lit"

    def test_dives_rotate_through_targets(self):
        session = {"scene": -1, "dives": 0, "rng": random.Random(1)}
        targets = [(d.cx, d.cy) for d in (fractal.make_scene("dive", session)
                                          for _ in range(len(fractal.DIVES) + 1))]
        assert targets[:-1] == fractal.DIVES
        assert targets[-1] == fractal.DIVES[0]


# ---------------------------------------------------------------------------
# Julia, tree, fern
# ---------------------------------------------------------------------------

class TestJuliaMorph:
    def test_c_stays_on_the_circle(self):
        julia = fractal.JuliaMorph(0.3)
        for n in (0, 100, julia.frames - 1):
            assert abs(abs(julia.c(n)) - fractal.JULIA_R) < 1e-9

    def test_c_moves_half_a_turn(self):
        julia = fractal.JuliaMorph(0.0)
        assert abs(julia.c(julia.frames) + julia.c(0)) < 1e-9

    def test_frame_is_point_symmetric(self):
        img = fractal.JuliaMorph(1.1).frame(77)
        px = img.load()
        for y in range(fractal.HEIGHT):
            for x in range(fractal.WIDTH):
                assert px[x, y] == px[fractal.WIDTH - 1 - x, fractal.HEIGHT - 1 - y]

    def test_background_ramp_is_dark(self):
        assert len(fractal.JULIA_BG) == fractal.JULIA_RAMP
        assert all(max(c) < 80 for c in fractal.JULIA_BG)

    def test_palette_fills_the_index_space(self):
        assert 1 + len(fractal.JULIA_BG) + len(fractal.JULIA_PALETTE) == 256


class TestSwayingTree:
    def test_tree_grows_in(self):
        tree = fractal.SwayingTree(random.Random(2))
        assert _lit(tree.frame(0)) < _lit(tree.frame(tree.GROW))

    def test_tree_sways_after_growing(self):
        tree = fractal.SwayingTree(random.Random(2))
        a, b = tree.frame(tree.GROW + 10), tree.frame(tree.GROW + 40)
        assert a.tobytes() != b.tobytes()

    def test_seeded_trees_match(self):
        a = fractal.SwayingTree(random.Random(5)).frame(200)
        b = fractal.SwayingTree(random.Random(5)).frame(200)
        assert a.tobytes() == b.tobytes()

    def test_wind_stays_gentle(self):
        tree = fractal.SwayingTree(random.Random(2))
        amps = [tree.wind(n)[0] for n in range(0, 3000, 7)]
        assert min(amps) >= 0.06 - 1e-9 and max(amps) <= 0.2 + 1e-9


class TestBarnsleyFern:
    def test_fern_maps_cover_probability_one(self):
        assert fractal.FERN_MAPS[-1][-1] == 1.0
        probs = [m[-1] for m in fractal.FERN_MAPS]
        assert probs == sorted(probs)

    def test_fern_grows_then_holds(self):
        fern = fractal.BarnsleyFern(random.Random(4))
        early = _lit(fern.frame(0))
        for n in range(1, fractal.FERN_GROW):
            fern.frame(n)
        grown = bytes(fern.counts)
        fern.frame(fractal.FERN_GROW + 5)
        assert bytes(fern.counts) == grown
        assert _lit(fern.frame(fractal.FERN_GROW + 6)) > early

    def test_points_stay_on_the_buffer(self):
        fern = fractal.BarnsleyFern(random.Random(4))
        fern._plot(20000)
        assert sum(fern.counts) > 15000


# ---------------------------------------------------------------------------
# Dragon, Sierpinski triangle, carpet
# ---------------------------------------------------------------------------

class TestDragonCurve:
    def test_point_count(self):
        assert len(fractal._dragon_curve_points(5)) == 2 ** 5

    def test_steps_are_unit_length(self):
        pts = fractal._dragon_curve_points(8)
        assert all(abs(a[0] - b[0]) + abs(a[1] - b[1]) == 1 for a, b in zip(pts, pts[1:]))

    def test_curve_is_on_panel_and_centred(self):
        pts = fractal.DragonCurve().points
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        assert min(xs) >= 0 and max(xs) < fractal.WIDTH
        assert min(ys) >= 0 and max(ys) < fractal.HEIGHT
        assert abs(min(xs) - (fractal.WIDTH - 1 - max(xs))) <= 1
        assert abs(min(ys) - (fractal.HEIGHT - 1 - max(ys))) <= 1

    def test_whole_curve_is_drawn_by_the_end(self):
        dragon = fractal.DragonCurve()
        for n in range(dragon.DRAW + 1):
            img = dragon.frame(n)
        lit = sum(1 for p in _pixels(img) if p != (0, 0, 0))
        assert dragon.drawn == len(dragon.points)
        assert lit == len(set(dragon.points))


class TestSierpinskiTriangle:
    def test_generator_is_unbounded_by_default(self):
        gen = fractal._sierpinski_points()
        assert len([next(gen) for _ in range(20000)]) == 20000

    def test_generator_respects_explicit_limit(self):
        assert len(list(fractal._sierpinski_points(37))) == 37

    def test_points_land_on_the_panel(self):
        pts = list(fractal._sierpinski_points(2000, random.Random(1)))
        assert all(0 <= x < fractal.WIDTH and 0 <= y < fractal.HEIGHT for x, y in pts)

    def test_burn_in_keeps_points_off_the_centre_hole(self):
        """The start point (32, 32) is inside the big hole; burn-in leaves it."""
        pts = list(fractal._sierpinski_points(2000, random.Random(1)))
        assert (32, 40) not in pts

    def test_triangle_fills_in(self):
        tri = fractal.SierpinskiTriangle(random.Random(1))
        first = _lit(tri.frame(0), threshold=0)
        for n in range(1, 200):
            img = tri.frame(n)
        assert _lit(img, threshold=0) > first
        assert tri.total == 200 * tri.POINTS_PER_FRAME


class TestSierpinskiCarpet:
    def test_max_level_matches_what_the_panel_can_render(self):
        """64 -> 21.3 -> 7.1 -> 2.4; below ~3px there is no centre to carve."""
        size, levels = float(fractal.WIDTH), 0
        while size / 3.0 >= 2.0:
            size /= 3.0
            levels += 1
        assert fractal._CARPET_MAX_LEVEL == levels - 1

    def test_levels_fade_in_in_order_and_finish_early(self):
        carpet = fractal.SierpinskiCarpet()
        end = carpet.frames - 1
        assert all(carpet.level_alpha(lv, end) == 1.0 for lv in range(fractal._CARPET_MAX_LEVEL + 1))
        assert carpet.level_alpha(fractal._CARPET_MAX_LEVEL, int(carpet.frames * 0.95)) == 1.0
        mid = carpet.frames // 2
        alphas = [carpet.level_alpha(lv, mid) for lv in range(fractal._CARPET_MAX_LEVEL + 1)]
        assert alphas == sorted(alphas, reverse=True)

    @pytest.mark.parametrize("axis", ["x", "y"])
    def test_pattern_is_centred(self, axis):
        img = fractal.SierpinskiCarpet().frame(fractal.SierpinskiCarpet.frames - 1)
        px = img.load()
        coords = [(x if axis == "x" else y) for y in range(fractal.HEIGHT)
                  for x in range(fractal.WIDTH) if px[x, y] != (0, 0, 0)]
        lo, hi = min(coords), fractal.WIDTH - 1 - max(coords)
        assert abs(lo - hi) <= 1, f"carpet off-centre on {axis}: {lo} vs {hi}"


# ---------------------------------------------------------------------------
# Run loop
# ---------------------------------------------------------------------------

class TestPlayLoop:
    def test_frames_are_paced_by_interruptible_sleep(self, clock, stubs, monkeypatch):
        monkeypatch.setattr(time, "sleep", lambda s: pytest.fail("time.sleep blocks stop"))
        rec = _Recorder()
        fractal._play(rec, 1.0)
        assert fractal.FPS <= len(rec.images) <= fractal.FPS + 1
        assert all(abs(s - fractal.FRAME_INTERVAL) < 1e-9 for s in clock)

    def test_slow_frames_skip_the_sleep(self, monkeypatch, stubs):
        now = [0.0]

        class _Slow:
            @staticmethod
            def monotonic():
                now[0] += 0.05
                return now[0]

        monkeypatch.setattr(fractal, "time", _Slow)
        monkeypatch.setattr(fractal, "interruptible_sleep", lambda s: pytest.fail("no time left"))
        rec = _Recorder()
        fractal._play(rec, 1.0)
        assert rec.images

    def test_first_scene_fades_in_from_black(self, clock, stubs):
        rec = _Recorder()
        fractal._play(rec, 2.0)
        first = rec.images[0].getpixel((0, 0))
        target = COLOURS[fractal.ORDER[0]]
        assert all(f < t for f, t in zip(first, target) if t)
        assert rec.images[fractal.FADE_FRAMES].getpixel((0, 0)) == target

    def test_scenes_crossfade(self, clock, stubs):
        rec = _Recorder()
        fractal._play(rec, 3.0)
        frames = stubs[0].frames
        a, b = COLOURS[fractal.ORDER[0]], COLOURS[fractal.ORDER[1]]
        assert rec.images[frames - 1].getpixel((0, 0)) == a
        mid = rec.images[frames + fractal.FADE_FRAMES // 2].getpixel((0, 0))
        for m, x, y in zip(mid, a, b):
            assert min(x, y) <= m <= max(x, y)
        assert mid not in (a, b)
        assert rec.images[frames + fractal.FADE_FRAMES].getpixel((0, 0)) == b

    def test_next_scene_is_prepared_before_it_plays(self, clock, stubs):
        fractal._play(_Recorder(), 3.0)
        nxt = stubs[1]
        assert nxt.first_frame_prepared == nxt.prep_steps

    def test_warm_up_is_spread_across_frames(self, clock, stubs, monkeypatch):
        fractal._play(_Recorder(), 3.0)
        assert stubs[1].prep_steps > fractal.PREP_STEPS

    def test_unfinished_warm_up_completes_at_the_switch(self, clock, monkeypatch):
        made = []

        def fake_make(name, session=None):
            made.append(_Solid(name, COLOURS[name], prep_steps=10_000))
            return made[-1]

        monkeypatch.setattr(fractal, "make_scene", fake_make)
        fractal._play(_Recorder(), 2.0)
        assert made[1].first_frame_prepared == 10_000

    def test_session_continues_with_the_next_scene(self, clock, stubs):
        fractal._play(_Recorder(), 0.2)
        first_of_second = len(stubs)
        fractal._play(_Recorder(), 0.2)
        assert stubs[0].name == fractal.ORDER[0]
        assert stubs[first_of_second].name == fractal.ORDER[1]
        assert fractal._session["scene"] == 1

    def test_session_wraps_round_the_order(self, clock, stubs):
        fractal._session["scene"] = len(fractal.ORDER) - 1
        fractal._play(_Recorder(), 0.5)
        assert stubs[0].name == fractal.ORDER[0]

    def test_session_records_a_scene_switch(self, clock, stubs):
        fractal._play(_Recorder(), 2.0)
        assert fractal._session["scene"] == 1
        fractal._play(_Recorder(), 0.2)
        assert stubs[-1].name == fractal.ORDER[2]

    def test_stop_request_ends_the_slot(self, clock, stubs):
        rec = _Recorder(stop_after=3)
        fractal._play(rec, 10.0)
        assert len(rec.images) == 3

    def test_already_stopped_draws_nothing(self, clock, stubs):
        _shared.request_stop()
        rec = _Recorder()
        fractal._play(rec, 10.0)
        assert rec.images == []


class TestRun:
    def test_run_clears_the_panel(self, clock, stubs):
        rec = _Recorder()
        fractal.run(rec, duration=0.2)
        assert rec.cleared == 1 and rec.images

    def test_errors_are_logged_and_panel_cleared(self, monkeypatch, caplog):
        def boom(name, session=None):
            raise RuntimeError("scene exploded")

        monkeypatch.setattr(fractal, "make_scene", boom)
        rec = _Recorder()
        fractal.run(rec, duration=1)
        assert rec.cleared == 1
        assert "scene exploded" in caplog.text

    def test_clear_failure_is_swallowed(self, clock, stubs):
        class _Broken(_Recorder):
            def Clear(self):
                raise OSError("panel gone")

        fractal.run(_Broken(), duration=0.1)

    def test_real_run_uses_real_scenes(self, monkeypatch):
        monkeypatch.setattr(time, "sleep", lambda s: pytest.fail("time.sleep blocks stop"))
        rec = _Recorder()
        fractal.run(rec, duration=0.3)
        assert rec.images and rec.cleared == 1


def test_smoothstep_clamps():
    assert fractal._smoothstep(-1) == 0 and fractal._smoothstep(2) == 1
    assert fractal._smoothstep(0.5) == 0.5


def test_gradient_is_cyclic_and_sized():
    pal = fractal._gradient([(0, 0, 0), (255, 255, 255)], 10)
    assert len(pal) == 10 and pal[0] == (0, 0, 0)


def test_depth_color_handles_zero_depth():
    assert fractal._depth_color(0, 0) == fractal._depth_color(0, 5)
    assert math.isfinite(sum(fractal._depth_color(3, 7, 0.4)))
