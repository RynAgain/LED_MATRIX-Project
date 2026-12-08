"""Tests for the month calendar, focused on the January and December snow scenes.

Both scenes keep all state changes in ``update`` so the snow pile, the
snowman build timeline and the January characters can be soaked headlessly
with a seeded RNG.
"""

import random
from datetime import datetime

import pytest
from PIL import Image, ImageDraw

from src.display.month_calendar import (
    BAND_Y,
    DecemberScene,
    HEIGHT,
    JanuaryScene,
    NewYearScene,
    MonthScene,
    WIDTH,
    _render,
)


def _soak(ticks, seed=1, cls=DecemberScene):
    scene = cls(rng=random.Random(seed))
    for _ in range(ticks):
        scene.update()
    return scene


def _pixel(scene, x, local_y):
    img = Image.new("RGB", (WIDTH, HEIGHT))
    scene.draw(ImageDraw.Draw(img))
    return img.getpixel((x, BAND_Y + local_y))


def test_snow_depth_stays_within_caps_over_a_long_soak():
    scene = DecemberScene(rng=random.Random(2))
    for _ in range(3000):
        scene.update()
        for x, h in enumerate(scene.depth):
            assert 0.0 <= h <= scene.cap(x) + 1e-9


def test_snow_piles_up_over_time():
    early = sum(_soak(30).depth) / WIDTH
    late = sum(_soak(400).depth) / WIDTH
    assert early < 1.0
    assert late > 1.5


def test_drifts_respect_angle_of_repose_away_from_the_packed_snowman_spot():
    scene = _soak(600)
    for x in range(WIDTH - 1):
        if scene.cap(x) == scene.cap(x + 1):
            assert abs(scene.depth[x] - scene.depth[x + 1]) <= scene.REPOSE + 0.5


def test_snowman_builds_in_order():
    scene = DecemberScene(rng=random.Random(3))
    assert scene.base_ball() is None and scene.mid_ball() is None and scene.head_ball() is None
    seen = []
    while not scene.snowman_complete():
        scene.update()
        parts = [name for name, ball in (("base", scene.base_ball()),
                                         ("mid", scene.mid_ball()),
                                         ("head", scene.head_ball())) if ball]
        for p in parts + list(scene.details_shown()):
            if p not in seen:
                seen.append(p)
    assert seen == ["base", "mid", "head"] + list(DecemberScene.DETAILS)


def test_finished_snowman_is_stacked_at_its_spot():
    scene = _soak(DecemberScene.T_DONE + 30)
    bx, by, br, rolling = scene.base_ball()
    mx, my, mr, mid_rolling = scene.mid_ball()
    hx, hy, hr = scene.head_ball()
    assert not rolling and not mid_rolling
    assert bx == mx == hx == scene.SNOWMAN_X
    assert by > my > hy
    assert br > mr > hr


def test_rolling_ball_grows_and_moves_left():
    scene = DecemberScene(rng=random.Random(4))
    for _ in range(scene.T_BASE + 5):
        scene.update()
    x0, _, r0, rolling = scene.base_ball()
    assert rolling
    for _ in range(30):
        scene.update()
    x1, _, r1, _ = scene.base_ball()
    assert x1 < x0 and r1 > r0


def test_finished_snowman_renders_carrot_and_hat():
    scene = _soak(DecemberScene.T_DONE + 30)
    sx, head_y = scene.SNOWMAN_X, round(scene.HEAD_CY)
    r, g, b = _pixel(scene, sx + 1, head_y)
    assert r > 200 and 80 < g < 160 and b < 40, "carrot nose"
    brim_y = round(scene.HEAD_CY - scene.HEAD_R)
    assert _pixel(scene, sx, brim_y - 2) == (50, 50, 66), "hat crown"


def test_january_snow_stays_off_the_pond_and_within_caps():
    scene = JanuaryScene(rng=random.Random(5))
    for _ in range(2000):
        scene.update()
        for x, h in enumerate(scene.depth):
            assert 0.0 <= h <= scene.cap(x) + 1e-9
    assert all(scene.depth[x] == 0.0 for x in range(scene.POND[0], scene.POND[1] + 1))
    assert max(scene.depth) > scene.START_DEPTH


def test_january_hill_slopes_down_to_flat_ground():
    scene = JanuaryScene(rng=random.Random(6))
    heights = [scene.terrain(x) for x in range(WIDTH)]
    assert heights[0] == pytest.approx(scene.HILL_H)
    assert all(a >= b for a, b in zip(heights, heights[1:]))
    assert all(h == 0.0 for h in heights[scene.HILL_W:])


def test_sledder_slides_down_then_walks_back_up_each_cycle():
    scene = JanuaryScene(rng=random.Random(7))
    modes = []
    for _ in range(scene.SLED_CYCLE):
        scene.update()
        x, mode = scene.sled()
        assert scene.SLED_TOP <= x <= scene.SLED_BOTTOM
        if not modes or modes[-1] != mode:
            modes.append(mode)
    assert modes[:4] == ["ready", "slide", "stopped", "walk"]
    xs = []
    for _ in range(50):
        scene.update()
        xs.append(scene.sled())
    slide = [x for x, m in xs if m == "slide"]
    assert slide == sorted(slide) and len(slide) > 5


def test_skater_stays_on_the_ice_and_pauses_to_spin():
    scene = JanuaryScene(rng=random.Random(8))
    spun = False
    for _ in range(600):
        before = scene.skate_phase
        scene.update()
        assert scene.on_pond(round(scene.skater_x()))
        if scene.spinning():
            spun = True
            assert scene.skate_phase == before
    assert spun
    assert scene.trail, "skates should leave marks on the ice"


def test_cardinal_flies_in_perches_on_the_arm_and_leaves():
    scene = JanuaryScene(rng=random.Random(9))
    states = []
    for _ in range(scene.BIRD_CYCLE - 1):
        scene.update()
        b = scene.bird()
        state = "away" if b is None else ("flying" if b[2] else "perched")
        if state == "perched":
            assert abs(b[0] - scene.PERCH[0]) < 1e-9 and scene.PERCH[1] - 1 <= b[1] <= scene.PERCH[1]
        if not states or states[-1] != state:
            states.append(state)
    assert states == ["away", "flying", "perched", "flying"]


def test_january_snowman_has_carrot_and_beanie():
    scene = _soak(10, cls=JanuaryScene)
    sx, hy = scene.SNOWMAN_X, round(scene.HEAD_CY)
    r, g, b = _pixel(scene, sx - 1, hy)
    assert r > 200 and 80 < g < 160 and b < 40, "carrot nose"
    top = round(scene.HEAD_CY - scene.HEAD_R)
    assert _pixel(scene, sx, top - 1) == (40, 110, 210), "beanie"


def test_new_years_day_gets_the_fireworks_scene_and_other_days_do_not():
    assert isinstance(MonthScene(1, 1).january, NewYearScene)
    jan2 = MonthScene(1, 2).january
    assert isinstance(jan2, JanuaryScene) and not isinstance(jan2, NewYearScene)


def test_fireworks_launch_burst_and_stay_bounded():
    scene = NewYearScene(rng=random.Random(11))
    for _ in range(1500):
        scene.update()
        assert len(scene.sparks) <= scene.MAX_PARTICLES + 60
        assert all(p[1] < scene.GROUND for p in scene.sparks)
    assert scene.bursts > 30


def test_burst_lights_up_the_sky_then_fades():
    scene = NewYearScene(rng=random.Random(12))
    scene.burst({"x": 30.0, "y": 6.0, "kind": "peony", "color": (255, 70, 70)})
    assert scene.flash == 1.0 and len(scene.sparks) >= 20
    scene.next_launch = 10 ** 6
    for _ in range(60):
        scene.update()
    assert scene.flash < 0.01
    assert not [p for p in scene.sparks if p[7] == "peony"]


@pytest.mark.parametrize("cls", [JanuaryScene, NewYearScene, DecemberScene])
def test_snow_scenes_draw_through_a_full_rotation(cls):
    scene = cls(rng=random.Random(10))
    img = Image.new("RGB", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(img)
    for tick in range(600):
        scene.update()
        if tick % 5 == 0:
            scene.draw(draw)
    assert img.getbbox() is not None


@pytest.mark.parametrize("month", range(1, 13))
def test_every_month_renders(month):
    scene = MonthScene(month)
    now = datetime(2026, month, 15, 12, 0)
    for tick in range(0, 400, 7):
        img = _render(now, scene, tick)
        assert img.size == (WIDTH, HEIGHT)
