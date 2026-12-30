"""Tests for the aquarium."""

import itertools
import math
import random
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from src.display import fish_tank
from src.display.fish_tank import Tank, life, scene, sprites
from src.display.fish_tank.scene import HEIGHT, SAND_Y, WIDTH

DT = 1 / 30


def tank(seed=1, hour=12, quiet=True):
    t = Tank(random.Random(seed), hour)
    if quiet:
        t.next_event = 1e9
    return t


def swim(t, seconds):
    for _ in range(int(seconds / DT)):
        t.step(DT)


class TestSprites:
    @pytest.mark.parametrize("name", sprites.ART)
    def test_art_is_rectangular_and_uses_known_colours(self, name):
        art = sprites.ART[name]
        assert len({len(row) for row in art["rows"]}) == 1
        assert set("".join(art["rows"])) - {"."} <= set(art["colors"])

    def test_tail_beat_only_changes_the_tail(self):
        still, beat = sprites.base("clown"), sprites.base("clown", 2)
        tail = sprites.ART["clown"]["tail"]
        body = (tail, 0) + still.size
        assert still.crop(body).tobytes() == beat.crop(body).tobytes()
        assert still.tobytes() != beat.tobytes()

    def test_flip_mirrors(self):
        right, left = sprites.frame("shark"), sprites.frame("shark", flip=True)
        assert right.transpose(Image.FLIP_LEFT_RIGHT).tobytes() == left.tobytes()

    def test_haze_moves_colour_toward_the_water_and_keeps_the_outline(self):
        water = (0, 0, 200)
        clear, hazy = sprites.frame("clown"), sprites.frame("clown", haze=5, water=water)
        assert clear.getchannel("A").tobytes() == hazy.getchannel("A").tobytes()
        assert clear.getpixel((7, 3)) != hazy.getpixel((7, 3))


class TestLight:
    def test_night_is_darker_than_day(self):
        day, night = scene.Light(12), scene.Light(23)
        assert sum(night.top) < sum(day.top) / 2
        assert day.night == 0 and night.night == 1

    @pytest.mark.parametrize("hour", [0, 5.5, 7.5, 12, 18.5, 20.5, 23.99, 24])
    def test_every_hour_gives_valid_colours(self, hour):
        light = scene.Light(hour)
        assert len(light.lut) == 768 and 0 <= min(light.lut) and max(light.lut) <= 255

    def test_no_sudden_jump_during_the_day(self):
        tops = [scene.Light(h / 10).top for h in range(240)]
        assert max(abs(a - b) for p, q in itertools.pairwise(tops) for a, b in zip(p, q)) < 10


class TestFeeding:
    def test_fish_eat_the_food(self):
        t = tank()
        t.trigger("feed")
        swim(t, 25)
        assert t.food == []

    def test_fish_heads_for_a_flake(self):
        rng = random.Random(3)
        fish = life.Fish(rng, "yellow_tang", 8)
        fish.x, fish.y, fish.vx = 20.0, 30.0, 0.0
        flake = life.Flake(rng, 40)
        flake.x, flake.y = 42, 30
        for _ in range(45):
            fish.update(DT, [fish], [flake], None, (10, 44))
        assert fish.x > 25 and fish.facing == 1

    def test_uneaten_food_is_cleared_from_the_sand(self):
        flake = life.Flake(random.Random(1), 30)
        for _ in range(int(40 / DT)):
            if not flake.update(DT, lambda x: SAND_Y):
                break
        assert flake.landed and flake.age >= flake.LANDED_SECONDS

    def test_crab_walks_to_food_on_the_sand(self):
        crab = life.Crab(random.Random(1), lambda x: SAND_Y)
        crab.x = 12
        flake = life.Flake(random.Random(1), 40)
        flake.x, flake.y, flake.landed = 40, SAND_Y, True
        for _ in range(int(6 / DT)):
            crab.update(DT, [flake])
        assert flake.eaten


class TestShark:
    def test_puffer_inflates_then_calms_down(self):
        t = tank()
        puffer = next(f for f in t.fish if f.species == "puffer")
        t.trigger("shark")
        peak = 0
        while t.visitor:
            t.step(DT)
            peak = max(peak, puffer.puff)
        swim(t, 5)
        assert peak > 0.9 and puffer.puff == 0

    def test_clownfish_go_home(self):
        t = tank()
        t.trigger("shark")
        clowns = [f for f in t.fish if f.home]
        while abs(t.visitor.x - clowns[0].x) > 5:
            t.step(DT)
        assert all(math.hypot(f.x - f.home[0], f.y - f.home[1]) < 12 for f in clowns)

    @pytest.mark.parametrize("kind", ["shark", "turtle"])
    def test_visitors_leave(self, kind):
        t = tank()
        t.trigger(kind)
        swim(t, 20)
        assert t.visitor is None


class TestSwimming:
    @pytest.mark.parametrize("seed", range(4))
    def test_everyone_stays_in_the_tank(self, seed):
        t = tank(seed, quiet=False)
        for _ in range(int(60 / DT)):
            t.step(DT)
            for f in t.fish + t.far_fish:
                assert 0 <= f.x - f.w / 2 and f.x + f.w / 2 <= WIDTH
                assert 0 <= f.y - f.h / 2 and f.y + f.h / 2 <= SAND_Y + 2
            for x, y, *_ in t.school.fish:
                assert 0 <= x < WIDTH and 0 <= y < SAND_Y

    def test_turns_pass_through_a_narrow_view(self):
        t = tank()
        seen = set()
        for _ in range(int(40 / DT)):
            t.step(DT)
            seen.add(round(t.fish[2].facing, 1))
        assert {-1, 1} <= seen and any(abs(v) < 0.4 for v in seen)

    def test_fish_do_not_flicker_between_directions(self):
        t = tank()
        turns, sides = 0, [f.side for f in t.fish]
        for _ in range(int(60 / DT)):
            t.step(DT)
            now = [f.side for f in t.fish]
            turns += sum(a != b for a, b in zip(sides, now))
            sides = now
        assert turns / len(t.fish) < 40

    def test_school_stays_together(self):
        t = tank()
        swim(t, 30)
        assert all(math.hypot(f[0] - t.school.x, f[1] - t.school.y) < 20 for f in t.school.fish)


class TestTank:
    @pytest.mark.parametrize("hour", [2, 7, 12, 19, 23])
    @pytest.mark.parametrize("event", fish_tank.EVENTS)
    def test_renders_at_any_hour_with_any_event(self, hour, event):
        t = tank(hour, hour)
        t.trigger(event)
        for _ in range(60):
            t.step(DT)
            image = t.render()
        assert image.size == (WIDTH, HEIGHT) and image.mode == "RGB"

    def test_every_event_comes_round(self):
        t = tank(quiet=False)
        with patch.object(t, "trigger", wraps=t.trigger) as trigger:
            swim(t, 110)
        assert {c.args[0] for c in trigger.call_args_list} == set(fish_tank.EVENTS)

    def test_jellyfish_only_at_night(self):
        assert tank(hour=12).jellies == [] and tank(hour=23).jellies

    def test_open_chest_bubbles(self):
        t = tank()
        t.trigger("chest")
        swim(t, 2)
        assert sum(abs(b.x - t.chest_x) < 6 for b in t.bubbles) >= 4

    def test_lists_do_not_grow(self):
        t = tank(quiet=False)
        swim(t, 180)
        assert len(t.bubbles) < 80 and len(t.food) <= 24


class TestRun:
    def test_draws_and_clears(self):
        matrix = MagicMock()
        with patch.object(fish_tank, "should_stop", return_value=False):
            fish_tank.run(matrix, duration=0.4)
        assert matrix.SetImage.call_count >= 3
        matrix.Clear.assert_called_once()

    def test_stops_when_asked(self):
        matrix = MagicMock()
        with patch.object(fish_tank, "should_stop", return_value=True):
            fish_tank.run(matrix, duration=60)
        matrix.SetImage.assert_not_called()
