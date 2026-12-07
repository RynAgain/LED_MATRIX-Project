"""Tests for the month calendar, focused on the December snow scene.

``DecemberScene`` keeps all state changes in ``update`` so the snow pile and
the snowman build timeline can be soaked headlessly with a seeded RNG.
"""

import random
from datetime import datetime

import pytest
from PIL import Image, ImageDraw

from src.display.month_calendar import (
    BAND_Y,
    DecemberScene,
    HEIGHT,
    MonthScene,
    WIDTH,
    _render,
)


def _soak(ticks, seed=1):
    scene = DecemberScene(rng=random.Random(seed))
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


@pytest.mark.parametrize("month", range(1, 13))
def test_every_month_renders(month):
    scene = MonthScene(month)
    now = datetime(2026, month, 15, 12, 0)
    for tick in range(0, 400, 7):
        img = _render(now, scene, tick)
        assert img.size == (WIDTH, HEIGHT)
