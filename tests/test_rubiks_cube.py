"""Tests for the Rubik's cube demo: exact two-block rendering, the
inspect/solve/celebrate/scramble show around the real solver, and the loop."""

import math
import random
import time

import pytest
from PIL import ImageChops

from src.display import _shared, rubiks_cube as rc
from src.display import _cube
from src.display._cube import Cube, Move, FACES

MOVES = [Move(f, t) for f in FACES for t in (1, -1, 2)]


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
    monkeypatch.setitem(rc._session, "show", None)
    monkeypatch.setitem(rc._session, "best", None)
    monkeypatch.setitem(rc._session, "rng", random.Random(11))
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

    monkeypatch.setattr(rc, "time", _Time)
    monkeypatch.setattr(rc, "interruptible_sleep", fake_sleep)
    return now


def _run_show(show, until, limit=rc.FPS * 120):
    for _ in range(limit):
        show.update()
        if until(show):
            return show
    pytest.fail("show never reached the expected state")


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def _image(cube, move=None, angle=0.0):
    return rc.cube_image(cube, 0.7, 0.45, move, angle)


def _diff(a, b):
    hist = ImageChops.difference(a, b).convert("L").histogram()
    return sum(count for level, count in enumerate(hist) if level > 40)


class _CountingDraw:
    def __init__(self):
        self.fills = []

    def polygon(self, points, fill):
        self.fills.append(fill)


class TestRender:
    def test_rotate_matches_integer_quarter_turn(self):
        for n in FACES.values():
            v = (1, 2, 3)
            got = rc._rotate(v, n, math.pi / 2)
            assert all(abs(a - b) < 1e-9 for a, b in zip(got, _cube._quarter(v, n)))

    def test_three_faces_and_27_stickers_visible_from_a_corner(self):
        d = _CountingDraw()
        rc.draw_cube(d, Cube(), rc.View(0.6, 0.5))
        assert len(d.fills) == 3 + 27

    def test_mid_turn_draws_two_blocks(self):
        d = _CountingDraw()
        rc.draw_cube(d, Cube(), rc.View(0.6, 0.5), Move("U", 1), -math.pi / 4)
        bodies = [f for f in d.fills if max(f) < 40]
        assert len(bodies) >= 5   # both blocks show sides, and the cut face is plastic

    @pytest.mark.parametrize("move", MOVES, ids=_cube.notation)
    def test_turn_animation_ends_on_the_new_state(self, move):
        animated = _image(Cube(), move, -move.turns * math.pi / 2)
        after = Cube()
        after.apply(move)
        assert _diff(animated, _image(after)) == 0

    def test_turn_animation_moves_pixels(self):
        assert _diff(_image(Cube(), Move("U", 1), -0.6), _image(Cube())) > 20

    @pytest.mark.parametrize("face, in_front", [("U", True), ("D", False), ("F", True), ("B", False)])
    def test_layer_nearer_the_camera_is_drawn_last(self, face, in_front, monkeypatch):
        order = []
        monkeypatch.setattr(rc, "_draw_box", lambda d, v, lo, hi, st, spin: order.append(spin is not None))
        rc.draw_cube(None, Cube(), rc.View(0.3, 0.5), Move(face, 1), 0.3)
        assert order == ([False, True] if in_front else [True, False])

    def test_lighting_brightens_faces_toward_the_light(self):
        lit = rc._shade((200, 200, 200), (0, 1, 0))
        dark = rc._shade((200, 200, 200), (0, -1, 0))
        assert sum(lit) > sum(dark) and dark == (100, 100, 100)

    def test_cube_fits_between_ticker_and_timer(self):
        show = rc.Show(random.Random(2))
        for _ in range(rc.FPS * 20):
            show.update()
            img = show.render()
            assert img.crop((0, 8, 64, 56)).getbbox() is not None
            ys = [y for y in range(64) for x in range(4, 60)
                  if sum(img.getpixel((x, y))) > 120 and 8 <= y < 56]
            assert not ys or (min(ys) >= 8 and max(ys) <= 55)

    def test_clock_formats(self):
        assert rc._clock(0) == "0.00"
        assert rc._clock(rc.FPS * 9 + 3) == "9.10"
        assert rc._clock(rc.FPS * 75) == "1:15.00"


# ---------------------------------------------------------------------------
# The show
# ---------------------------------------------------------------------------

class TestShow:
    def test_starts_scrambled_and_inspecting(self):
        show = rc.Show(random.Random(1))
        assert show.phase == "inspect" and not show.cube.solved()
        assert show.ticker == ([], -1)
        assert show.stage_label is None

    def test_inspection_then_solve(self):
        show = rc.Show(random.Random(1))
        for _ in range(rc.INSPECT_FRAMES):
            show.update()
        assert show.phase == "solve" and show.timer == 0

    def test_solve_ends_solved_and_records_best(self):
        show = rc.Show(random.Random(1))
        _run_show(show, lambda s: s.phase == "celebrate")
        assert show.cube.solved() and show.last_moves == sum(len(m) for _, m in show.plan)
        assert show.best == show.last_time == show.timer and show.new_best and show.solves == 1

    def test_solve_plays_the_solver_plan(self):
        show = rc.Show(random.Random(1))
        start = show.cube.state()
        _run_show(show, lambda s: s.phase == "solve")
        cube = Cube()
        cube.stickers = [list(x) for x in show.cube.stickers]
        assert cube.state() == start
        assert [label for label, _ in show.plan] == [label for label, m in _cube.solve(cube) if m]

    def test_ticker_follows_the_current_stage(self):
        show = rc.Show(random.Random(1))
        _run_show(show, lambda s: s.phase == "solve" and s.stage == 2 and s.done == 3)
        moves, current = show.ticker
        assert current == 3 and moves == show.plan[2][1] and show.stage_label == show.plan[2][0]

    def test_each_stage_opens_with_a_look_showing_its_name(self, monkeypatch):
        texts = []
        monkeypatch.setattr(rc, "_centre", lambda d, text, y, colour: texts.append(text))
        show = rc.Show(random.Random(1))
        _run_show(show, lambda s: s.phase == "solve")
        labels = []
        while show.phase == "solve":
            if show.done == 0 and show.wait and show.turn is None:
                texts.clear()
                show.render()
                if texts[0] not in labels:
                    labels.append(texts[0])
            show.update()
        assert labels == [label for label, _ in show.plan]

    def test_scramble_ticker_shows_the_scramble(self):
        show = rc.Show(random.Random(1))
        _run_show(show, lambda s: s.phase == "scramble" and s.done == 4)
        assert show.ticker == (show.moves, 4)

    def test_solve_time_is_human(self):
        show = rc.Show(random.Random(4))
        _run_show(show, lambda s: s.phase == "celebrate")
        tps = show.last_moves / (show.last_time / rc.FPS)
        assert 2.0 < tps < rc.TPS_RANGE[1]

    def test_half_turns_take_longer(self):
        show = rc.Show(random.Random(1))
        show.tps = 3.0
        show.phase = "solve"
        assert show._turn_frames(Move("R", 2)) > show._turn_frames(Move("R", 1))
        show.phase = "scramble"
        assert show._turn_frames(Move("R", 1)) == rc.SCRAMBLE_TURN

    def test_full_cycle_rescrambles_on_screen(self):
        show = rc.Show(random.Random(1))
        _run_show(show, lambda s: s.phase == "scramble")
        assert show.cube.solved() and show.moves != []
        _run_show(show, lambda s: s.phase == "inspect")
        expected = Cube()
        expected.apply_all(show.moves)
        assert show.cube.state() == expected.state()

    def test_best_only_improves(self):
        show = rc.Show(random.Random(1), best=1)
        _run_show(show, lambda s: s.phase == "celebrate")
        assert show.best == 1 and not show.new_best and show.last_time > 1

    def test_pauses_happen_but_keep_the_clock_running(self):
        show = rc.Show(random.Random(1))
        _run_show(show, lambda s: s.phase == "solve" and s.wait > 0)
        t = show.timer
        show.update()
        assert show.timer == t + 1 and show.turn is None

    def test_celebration_sparkles_then_fade(self):
        show = rc.Show(random.Random(1))
        _run_show(show, lambda s: s.phase == "celebrate" and s.phase_tick == 20)
        assert show.sparkles
        _run_show(show, lambda s: s.phase == "scramble" and s.phase_tick == 20)
        assert not show.sparkles

    def test_celebration_spins_faster(self):
        show = rc.Show(random.Random(1))
        _run_show(show, lambda s: s.phase == "celebrate" and s.phase_tick == rc.FPS)
        y = show.yaw
        show.update()
        assert (show.yaw - y) % (2 * math.pi) > 0.1

    def test_every_phase_renders(self):
        show = rc.Show(random.Random(1))
        seen = set()
        for _ in range(rc.FPS * 40):
            show.update()
            img = show.render()
            assert img.size == (64, 64)
            seen.add(show.phase)
        assert seen == {"inspect", "solve", "celebrate", "scramble"}

    def test_render_before_first_update(self):
        assert rc.Show(random.Random(1)).render().size == (64, 64)

    def test_footer_alternates_time_and_move_count(self, monkeypatch):
        texts = []
        monkeypatch.setattr(rc, "_centre", lambda d, text, y, colour: texts.append(text))
        show = rc.Show(random.Random(1))
        show.render()
        assert "0.00" in texts
        _run_show(show, lambda s: s.phase == "celebrate")
        for _ in range(rc.FPS * 3):
            show.update()
            show.render()
        assert f"{show.last_moves} MOVES" in texts and "SOLVED!" in texts and "INSPECT" in texts
        _run_show(show, lambda s: s.phase == "scramble")
        show.render()
        _run_show(show, lambda s: s.phase == "inspect")
        texts.clear()
        show.render()
        assert texts == ["INSPECT", "BEST " + rc._clock(show.best)]

    def test_frame_cost_is_small(self):
        show = rc.Show(random.Random(13))
        start = time.perf_counter()
        for _ in range(300):
            show.update()
            show.render()
        assert (time.perf_counter() - start) / 300 < rc.FRAME_INTERVAL / 3


# ---------------------------------------------------------------------------
# Loop
# ---------------------------------------------------------------------------

class TestRun:
    def test_paced_by_interruptible_sleep(self, clock, monkeypatch):
        monkeypatch.setattr(time, "sleep", lambda s: pytest.fail("time.sleep blocks stop"))
        rec = _Recorder()
        rc.run(rec, duration=1.0)
        assert rc.FPS <= len(rec.images) <= rc.FPS + 1 and rec.cleared == 1

    def test_show_and_best_carry_over_between_slots(self, clock):
        rc.run(_Recorder(), duration=60)
        show, best = rc._session["show"], rc._session["best"]
        assert best is not None and best == show.best
        tick = show.tick
        rc.run(_Recorder(), duration=1)
        assert rc._session["show"] is show and show.tick > tick

    def test_a_crash_drops_the_show(self, clock, monkeypatch):
        monkeypatch.setattr(rc.Show, "render", lambda self: 1 / 0)
        rc.run(_Recorder(), duration=1)
        assert rc._session["show"] is None

    def test_stop_ends_the_slot(self, clock):
        rec = _Recorder(stop_after=5)
        rc.run(rec, duration=30)
        assert len(rec.images) == 5

    def test_slow_frames_skip_the_sleep(self, monkeypatch):
        now = [0.0]

        class _Slow:
            @staticmethod
            def monotonic():
                now[0] += 0.05
                return now[0]

        monkeypatch.setattr(rc, "time", _Slow)
        monkeypatch.setattr(rc, "interruptible_sleep", lambda s: pytest.fail("no time left"))
        rec = _Recorder()
        rc.run(rec, duration=1.0)
        assert rec.images

    def test_errors_are_logged_and_cleared(self, clock, monkeypatch, caplog):
        monkeypatch.setattr(rc.Show, "update", lambda self: (_ for _ in ()).throw(RuntimeError("cube popped")))
        rec = _Recorder()
        rc.run(rec, duration=1)
        assert rec.cleared == 1 and "cube popped" in caplog.text

    def test_clear_failure_is_swallowed(self, clock):
        class _Broken(_Recorder):
            def Clear(self):
                raise OSError("gone")

        rc.run(_Broken(), duration=0.1)
