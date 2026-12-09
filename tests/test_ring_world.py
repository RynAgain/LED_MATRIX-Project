"""Tests for the ring world flight.

The load-bearing part is the projection: a 180 degree fisheye aimed along
the ring's axis is only worth the trouble if the arch really does land on
the frame's inscribed circle, the horizon really is the centre line, and a
point phi around the ring really does appear at elevation phi/2.  The rest
pins the shadow-square clock, the streaming ground patch, and the shot
sequence.
"""

import math

from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from src.display import ring_world
from src.display.ring_world import Director, SIZE
from src.display.ring_world import director as director_mod
from src.display.ring_world import exterior as exterior_mod
from src.display.ring_world import ring, terrain
from src.display.ring_world.constants import (
    ARCH_MAX_PX,
    ARCH_MIN_PX,
    BEHIND,
    CELL,
    CYCLE,
    DAY_SECONDS,
    EXT_TIME,
    EYE_H,
    FADE,
    HORIZON_Y,
    NIGHT_FLOOR,
    NIGHT_FRACTION,
    PATCH_D,
    PATCH_W,
    PX_PER_RAD,
    RING_RADIUS_KM,
    RING_WIDTH_KM,
    SHADOW_SQUARES,
    SURF_TIME,
)
from src.display.ring_world.surface import (
    ARCH_R,
    CX,
    CY,
    SurfaceShot,
    arc_point,
    build_haze_mask,
    build_mesh,
    build_sun,
    ground_point,
    ring_angle,
    ring_texture,
)

TWO_PI = 2.0 * math.pi


class TestRingGeometry:
    def test_far_side_is_two_radii_away(self):
        assert ring.chord_km(math.pi) == pytest.approx(2 * RING_RADIUS_KM)

    def test_underfoot_is_zero_distance(self):
        assert ring.chord_km(0.0) == pytest.approx(0.0)

    def test_chord_is_symmetric(self):
        assert ring.chord_km(-1.2) == pytest.approx(ring.chord_km(1.2))

    def test_elevation_is_half_the_ring_angle(self):
        for phi in (0.0, 0.5, math.pi / 2, math.pi):
            assert ring.elevation(phi) == pytest.approx(phi / 2.0)

    def test_far_side_sits_at_the_zenith(self):
        assert ring.elevation(math.pi) == pytest.approx(math.pi / 2)

    def test_zenith_band_is_a_third_of_a_degree(self):
        width = math.degrees(ring.band_width_rad(math.pi))
        assert width == pytest.approx(0.306, abs=0.01)

    def test_band_narrows_with_elevation(self):
        widths = [ring.band_width_rad(p) for p in (0.1, 0.5, 1.5, math.pi)]
        for a, b in zip(widths, widths[1:]):
            assert b < a

    def test_band_width_matches_width_over_chord(self):
        phi = 1.0
        expected = RING_WIDTH_KM / ring.chord_km(phi)
        assert ring.band_width_rad(phi) == pytest.approx(expected)

    def test_band_width_saturates_underfoot(self):
        assert ring.band_width_rad(0.0) == pytest.approx(math.pi)

    def test_drawn_band_is_clamped_both_ways(self):
        assert ring.band_half_px(math.pi) == pytest.approx(ARCH_MIN_PX)
        assert ring.band_half_px(1e-6) == pytest.approx(ARCH_MAX_PX)

    def test_drawn_band_is_subpixel_overhead(self):
        """The real arch is a hairline; ARCH_GAIN only rescues it."""
        true_px = ring.band_width_rad(math.pi) * PX_PER_RAD
        assert true_px < 0.2


class TestShadowClock:
    def test_phase_stays_in_unit_range(self):
        for i in range(200):
            p = ring.local_phase(i * 0.11, i * 0.37)
            assert 0.0 <= p < 1.0

    def test_one_day_is_one_turn_of_the_clock(self):
        for t in (0.0, 3.0, 11.5):
            assert ring.local_phase(0.0, t) == pytest.approx(
                ring.local_phase(0.0, t + DAY_SECONDS), abs=1e-9)

    def test_twenty_bands_around_the_ring(self):
        step = TWO_PI / SHADOW_SQUARES
        for k in range(1, SHADOW_SQUARES):
            assert ring.local_phase(k * step, 0.0) == pytest.approx(
                ring.local_phase(0.0, 0.0), abs=1e-9)

    def test_band_spacing_is_nine_degrees_of_elevation(self):
        step = TWO_PI / SHADOW_SQUARES
        assert math.degrees(ring.elevation(step)) == pytest.approx(9.0)

    def test_daylight_is_bounded(self):
        for i in range(400):
            v = ring.daylight(i * 0.017, i * 0.041)
            assert NIGHT_FLOOR - 1e-9 <= v <= 1.0 + 1e-9

    def test_night_lasts_the_configured_fraction(self):
        samples = 2000
        midpoint = NIGHT_FLOOR + (1.0 - NIGHT_FLOOR) * 0.5
        dark = sum(1 for i in range(samples)
                   if ring.daylight(0.0, i * DAY_SECONDS / samples) < midpoint)
        assert dark / samples == pytest.approx(NIGHT_FRACTION, abs=0.01)

    def test_terminator_is_half_lit(self):
        dawn = ring.local_phase(0.0, 0.0) * DAY_SECONDS
        midpoint = NIGHT_FLOOR + (1.0 - NIGHT_FLOOR) * 0.5
        assert ring.daylight(0.0, dawn) == pytest.approx(midpoint)

    def test_terminators_are_soft(self):
        dawn = ring.local_phase(0.0, 0.0) * DAY_SECONDS
        steps = [ring.daylight(0.0, dawn + 0.3 * i) for i in range(6)]
        for a, b in zip(steps, steps[1:]):
            assert b > a
            assert b - a < 0.3

    def test_midnight_is_the_floor(self):
        t = (ring.local_phase(0.0, 0.0) - NIGHT_FRACTION / 2) * DAY_SECONDS
        assert ring.daylight(0.0, t) == pytest.approx(NIGHT_FLOOR, abs=1e-6)

    def test_noon_is_full_sun(self):
        offset = 0.5 + NIGHT_FRACTION / 2
        t = (ring.local_phase(0.0, 0.0) - offset) * DAY_SECONDS
        assert ring.daylight(0.0, t) == pytest.approx(1.0)


class TestColourHelpers:
    def test_mix_ends(self):
        assert ring.mix((0, 0, 0), (10, 20, 30), 0.0) == (0, 0, 0)
        assert ring.mix((0, 0, 0), (10, 20, 30), 1.0) == (10, 20, 30)

    def test_mix_clamps_out_of_range(self):
        assert ring.mix((0, 0, 0), (10, 20, 30), 4.0) == (10, 20, 30)
        assert ring.mix((5, 5, 5), (10, 20, 30), -2.0) == (5, 5, 5)

    def test_scale_clamps_to_byte(self):
        assert ring.scale((200, 200, 200), 4.0) == (255, 255, 255)
        assert ring.scale((200, 200, 200), -1.0) == (0, 0, 0)

    def test_tint_lut_shape_and_clamp(self):
        lut = ring.tint_lut(1.0, 0.5, 0.0)
        assert len(lut) == 768
        assert lut[255] == 255
        assert lut[256 + 255] == 127
        assert lut[512 + 255] == 0


class TestTerrain:
    def test_hash_is_deterministic_and_bounded(self):
        for args in ((0, 0, 1), (5, -9, 3), (1000, 1000, 7)):
            v = terrain._hash(*args)
            assert v == terrain._hash(*args)
            assert 0.0 <= v <= 1.0

    def test_hash_decorrelates_neighbours(self):
        a = [terrain._hash(i, 0, 1) for i in range(64)]
        assert len(set(round(v, 4) for v in a)) > 55

    def test_value_noise_is_bounded(self):
        for i in range(200):
            assert 0.0 <= terrain.value_noise(i * 0.37, i * 0.11, 2) <= 1.0

    def test_value_noise_is_continuous(self):
        prev = terrain.value_noise(0.0, 0.0, 2)
        for i in range(1, 100):
            cur = terrain.value_noise(i * 0.01, 0.0, 2)
            assert abs(cur - prev) < 0.06
            prev = cur

    def test_value_noise_hits_lattice_points(self):
        assert terrain.value_noise(3.0, 4.0, 5) == pytest.approx(
            terrain._hash(3, 4, 5))

    def test_height_is_bounded(self):
        heights = [terrain.height(i * 0.7, i * 1.3) for i in range(400)]
        assert 0.0 <= min(heights)
        assert max(heights) <= 1.0

    def test_height_spans_water_and_land(self):
        heights = [terrain.height(i * 0.9, (i * 7) % 211) for i in range(600)]
        wet = sum(1 for h in heights if h < terrain.SEA_LEVEL)
        assert 0.05 < wet / len(heights) < 0.6

    def test_biome_bands_are_ordered(self):
        limits = [limit for limit, _ in terrain.BIOMES]
        assert limits == sorted(limits)

    def test_biome_picks_the_first_band_above(self):
        assert terrain.biome(0.0) == terrain.BIOMES[0][1]
        assert terrain.biome(0.91) == terrain.BIOMES[-2][1]
        assert terrain.biome(0.99) == terrain.BIOMES[-1][1]
        assert terrain.biome(5.0) == terrain.BIOMES[-1][1]

    def test_no_cities_at_sea_or_on_peaks(self):
        assert terrain.city_strength(0.0, 0.0, 0.1) == 0.0
        assert terrain.city_strength(0.0, 0.0, 0.95) == 0.0

    def test_city_strength_is_bounded(self):
        for i in range(300):
            s = terrain.city_strength(i * 1.7, i * 0.9, 0.5)
            assert 0.0 <= s <= 1.0

    def test_row_shape_and_determinism(self):
        a = terrain.Terrain(PATCH_W, CELL)
        b = terrain.Terrain(PATCH_W, CELL)
        rgb, lit = a.row(12.5)
        assert len(rgb) == PATCH_W * 3
        assert len(lit) == PATCH_W
        assert (rgb, lit) == b.row(12.5)

    def test_row_reuses_the_previous_row_for_the_gradient(self):
        a = terrain.Terrain(PATCH_W, CELL)
        a.row(0.0)
        cached = a.row(CELL)
        fresh = terrain.Terrain(PATCH_W, CELL).row(CELL)
        assert cached == fresh

    def test_city_lights_are_sparse(self):
        t = terrain.Terrain(PATCH_W, CELL)
        lit = 0
        total = 0
        for i in range(60):
            _, mask = t.row(i * CELL)
            lit += sum(1 for v in mask if v)
            total += len(mask)
        assert 0.0 < lit / total < 0.08

    def test_slopes_are_shaded_down(self):
        """Sun at the zenith forever: flat ground is lit, steep ground is not."""
        flat = terrain._shade((200, 200, 200), 1.0)
        steep = terrain._shade((200, 200, 200), terrain.RELIEF_FLOOR)
        assert sum(steep) < sum(flat)

    def test_light_colour_scales_with_level(self):
        assert terrain.light_color(0) == (0, 0, 0)
        assert sum(terrain.light_color(255)) > sum(terrain.light_color(120))


class TestProjection:
    def test_arch_lands_on_the_inscribed_circle(self):
        for deg in range(0, 181, 5):
            x, y = arc_point(deg, ARCH_R)
            assert math.hypot(x - CX, y - CY) == pytest.approx(ARCH_R)

    def test_arch_ends_and_apex(self):
        assert arc_point(0.0, ARCH_R) == pytest.approx((CX - ARCH_R, CY))
        assert arc_point(180.0, ARCH_R) == pytest.approx((CX + ARCH_R, CY))
        assert arc_point(90.0, ARCH_R) == pytest.approx((CX, CY - ARCH_R))

    def test_arch_apex_is_the_top_of_the_frame(self):
        _, y = arc_point(90.0, ARCH_R)
        assert y < 0.5

    def test_ring_angle_folds_both_halves_onto_the_arc(self):
        assert ring_angle(0.0) == pytest.approx(0.0)
        assert ring_angle(180.0) == pytest.approx(0.0)
        assert ring_angle(90.0) == pytest.approx(math.pi)
        assert ring_angle(30.0) == pytest.approx(ring_angle(150.0))

    def test_horizon_is_the_centre_line(self):
        for x in range(SIZE):
            assert ground_point(x + 0.5, HORIZON_Y - 0.5) is None
            assert ground_point(x + 0.5, HORIZON_Y + 0.5) is not None

    def test_straight_down_is_underfoot(self):
        x, z = ground_point(CX, SIZE - 0.5)
        assert abs(x) < 0.3
        assert abs(z) < 0.3

    def test_depth_grows_towards_the_horizon(self):
        depths = [ground_point(CX, y + 0.5)[1]
                  for y in range(SIZE - 1, HORIZON_Y, -1)]
        for a, b in zip(depths, depths[1:]):
            assert b >= a - 1e-9

    def test_depth_is_clamped_to_the_patch(self):
        limit = (PATCH_D - 2) * CELL - BEHIND
        for y in range(HORIZON_Y, SIZE):
            _, z = ground_point(CX, y + 0.5)
            assert z <= limit + 1e-6

    def test_perspective_matches_eye_height(self):
        """At 45 degrees of depression the ground is one eye-height away."""
        rho = PX_PER_RAD * math.radians(45.0)
        _, z = ground_point(CX, CY + rho)
        assert z == pytest.approx(EYE_H, abs=0.05)

    def test_patch_coords_fall_back_above_the_horizon(self):
        from src.display.ring_world.surface import _patch_coords
        assert _patch_coords(CX, 2.0) == (PATCH_W / 2.0, PATCH_D - 2.0)

    def test_behind_the_camera_is_clamped_to_the_patch_edge(self):
        _, z = ground_point(0.5, SIZE - 0.5)
        assert z == pytest.approx(-BEHIND + 0.05)

    def test_degenerate_centre_pixel(self):
        assert ground_point(CX, CY) is None


class TestWarpTables:
    def test_mesh_covers_the_ground_half(self):
        mesh = build_mesh()
        covered = set()
        for (x0, y0, x1, y1), _ in mesh:
            for y in range(y0, y1):
                for x in range(x0, x1):
                    covered.add((x, y))
        assert len(covered) == SIZE * (SIZE - HORIZON_Y)

    def test_mesh_sources_stay_inside_the_patch(self):
        for _, quad in build_mesh():
            for i in range(0, 8, 2):
                assert 0.0 <= quad[i] <= PATCH_W - 1
                assert 0.0 <= quad[i + 1] <= PATCH_D - 2

    def test_haze_is_opaque_at_the_horizon_and_clear_underfoot(self):
        mask = build_haze_mask()
        assert mask.getpixel((SIZE // 2, HORIZON_Y)) > 220
        assert mask.getpixel((SIZE // 2, SIZE - 1)) < 40

    def test_haze_thickens_with_distance(self):
        mask = build_haze_mask()
        column = [mask.getpixel((SIZE // 2, y))
                  for y in range(SIZE - 1, HORIZON_Y - 1, -1)]
        for a, b in zip(column, column[1:]):
            assert b >= a

    def test_haze_fades_up_into_the_sky(self):
        mask = build_haze_mask()
        assert mask.getpixel((SIZE // 2, HORIZON_Y - 1)) > 0
        assert mask.getpixel((SIZE // 2, 0)) == 0

    def test_sun_sprite_is_solid_in_the_core_and_clear_at_the_corner(self):
        body, mask = build_sun()
        mid = mask.size[0] // 2
        assert mask.getpixel((mid, mid)) == 255
        assert mask.getpixel((0, 0)) == 0
        assert sum(body.getpixel((mid, mid))) > 600

    def test_ring_texture_is_an_albedo_from_the_biome_table(self):
        palette = {color for _, color in terrain.BIOMES}
        for i in range(60):
            assert ring_texture(i * 0.1, i * 0.5) in palette


class TestSurfaceShot:
    def test_patch_is_filled_on_construction(self):
        shot = SurfaceShot()
        assert shot.far_row == PATCH_D
        assert shot.patch.getbbox() is not None

    def test_render_is_a_full_frame(self):
        img = SurfaceShot().render(0.0)
        assert img.size == (SIZE, SIZE)
        assert img.mode == "RGB"

    def test_update_streams_one_row_per_cell(self):
        shot = SurfaceShot()
        before = shot.far_row
        shot.update(10 * CELL / 7.0)
        assert shot.far_row - before == pytest.approx(10, abs=1)

    def test_rows_are_not_rerendered_without_motion(self):
        shot = SurfaceShot()
        before = shot.far_row
        for _ in range(20):
            shot.update(0.0)
        assert shot.far_row == before

    def test_ground_scrolls_towards_the_camera(self):
        shot = SurfaceShot()
        first = shot.patch.crop((0, PATCH_D - 1, PATCH_W, PATCH_D)).tobytes()
        shot.update(CELL / 7.0 + 1e-6)
        moved = shot.patch.crop((0, PATCH_D - 2, PATCH_W, PATCH_D - 1)).tobytes()
        assert moved == first

    def test_sky_above_and_ground_below_the_horizon(self):
        img = SurfaceShot().render(0.0)
        sky = img.getpixel((2, 4))
        ground = img.getpixel((2, SIZE - 2))
        assert sum(ground) > sum(sky)

    def test_arch_is_drawn_on_the_inscribed_circle(self):
        img = SurfaceShot().render(0.0)
        # clear of the shadow squares, which hang within 26 degrees of the apex
        for deg in (15, 30, 45, 135, 150, 165):
            x, y = arc_point(deg, ARCH_R - 1.0)
            px = img.getpixel((int(round(x)), max(0, int(round(y)))))
            assert sum(px) > 45, deg

    def test_sun_burns_at_the_apex(self):
        img = SurfaceShot().render(0.0)
        assert sum(img.getpixel((SIZE // 2, 0))) > 500

    def test_night_is_darker_than_day(self):
        shot = SurfaceShot()
        offset = ring.local_phase(0.0, 0.0)
        noon = (offset - 0.5 - NIGHT_FRACTION / 2) * DAY_SECONDS
        midnight = (offset - NIGHT_FRACTION / 2) * DAY_SECONDS
        bright = sum(sum(p) for p in shot.render(noon).getdata())
        dark = sum(sum(p) for p in shot.render(midnight).getdata())
        assert dark < bright * 0.45

    def test_stars_only_come_out_at_night(self):
        shot = SurfaceShot()
        offset = ring.local_phase(0.0, 0.0)
        noon = (offset - 0.5 - NIGHT_FRACTION / 2) * DAY_SECONDS
        img = shot.render(noon)
        for x, y, _ in shot.stars:
            assert img.getpixel((x, y)) != (255, 255, 255)

    def test_shadow_square_eclipses_the_sun(self):
        shot = SurfaceShot()
        offset = ring.local_phase(0.0, 0.0)
        midnight = (offset - NIGHT_FRACTION / 2) * DAY_SECONDS
        apex = shot.render(midnight).getpixel((SIZE // 2, 0))
        assert sum(apex) < 60

    def test_render_is_deterministic(self):
        a = SurfaceShot().render(3.0).tobytes()
        b = SurfaceShot().render(3.0).tobytes()
        assert a == b

    def test_a_full_day_never_breaks(self):
        shot = SurfaceShot()
        t = 0.0
        for _ in range(int(DAY_SECONDS * 8)):
            shot.update(0.125)
            t += 0.125
            assert shot.render(t).size == (SIZE, SIZE)


class TestExterior:
    def test_render_is_a_full_frame(self):
        img = exterior_mod.ExteriorShot().render(0.0, 0.0)
        assert img.size == (SIZE, SIZE)

    def test_progress_is_clamped(self):
        shot = exterior_mod.ExteriorShot()
        assert shot.render(0.0, -3.0).tobytes() == shot.render(0.0, 0.0).tobytes()
        assert shot.render(0.0, 9.0).tobytes() == shot.render(0.0, 1.0).tobytes()

    def test_closing_in_adds_detail(self):
        shot = exterior_mod.ExteriorShot()
        assert len(shot._quads(0.0, 1.0)) > len(shot._quads(0.0, 0.0))

    def test_every_shadow_square_is_drawn(self):
        shot = exterior_mod.ExteriorShot()
        squares = [q for q in shot._quads(0.0, 0.5) if q[3] == "square"]
        assert len(squares) == SHADOW_SQUARES

    def test_only_the_far_half_shows_its_inner_surface(self):
        shot = exterior_mod.ExteriorShot()
        quads = [q for q in shot._quads(0.0, 0.5) if q[3] != "square"]
        inner = [q for q in quads if q[3] == "inner"]
        assert len(inner) == pytest.approx(len(quads) / 2, abs=2)
        assert all(q[0] <= 1e-6 for q in inner)

    def test_the_star_sits_at_the_centre(self):
        img = exterior_mod.ExteriorShot().render(0.0, 0.0)
        assert sum(img.getpixel((SIZE // 2, SIZE // 2))) > 600

    def test_render_is_deterministic(self):
        a = exterior_mod.ExteriorShot().render(2.0, 0.3).tobytes()
        b = exterior_mod.ExteriorShot().render(2.0, 0.3).tobytes()
        assert a == b

    def test_the_ring_turns(self):
        shot = exterior_mod.ExteriorShot()
        assert shot.render(0.0, 0.4).tobytes() != shot.render(6.0, 0.4).tobytes()


class TestDirector:
    def test_opens_on_the_exterior(self):
        shot, local, nxt, blend = director_mod.schedule(0.0)
        assert shot == director_mod.EXTERIOR
        assert nxt == director_mod.SURFACE
        assert local == 0.0
        assert blend == 0.0

    def test_cuts_to_the_surface(self):
        shot, local, _, blend = director_mod.schedule(EXT_TIME)
        assert shot == director_mod.SURFACE
        assert local == pytest.approx(0.0)
        assert blend == 0.0

    def test_fade_ramps_up_before_each_cut(self):
        _, _, _, blend = director_mod.schedule(EXT_TIME - FADE / 2)
        assert blend == pytest.approx(0.5)
        _, _, _, blend = director_mod.schedule(CYCLE - FADE / 2)
        assert blend == pytest.approx(0.5)

    def test_schedule_loops(self):
        assert director_mod.schedule(0.5) == director_mod.schedule(CYCLE + 0.5)

    def test_surface_shot_gets_the_longer_slot(self):
        assert SURF_TIME > EXT_TIME
        assert CYCLE == pytest.approx(EXT_TIME + SURF_TIME)

    def test_renders_both_shots_across_a_cycle(self):
        d = Director()
        seen = set()
        for _ in range(int(CYCLE * 4)):
            d.update(0.25)
            frame = d.render()
            assert frame.size == (SIZE, SIZE)
            seen.add(director_mod.schedule(d.t)[0])
        assert seen == {director_mod.EXTERIOR, director_mod.SURFACE}

    def test_fade_blends_the_two_shots(self):
        d = Director()
        d.t = EXT_TIME - FADE / 2
        blended = d.render()
        pure = d.exterior.render(d.t, d.t / EXT_TIME)
        assert blended.tobytes() != pure.tobytes()

    def test_update_advances_the_flight(self):
        d = Director()
        before = d.surface.cam_z
        d.update(1.0)
        assert d.surface.cam_z > before
        assert d.t == pytest.approx(1.0)


class TestRun:
    def test_draws_frames_and_clears(self):
        matrix = MagicMock()
        with patch("src.display.ring_world.should_stop", return_value=False):
            ring_world.run(matrix, duration=0.3)
        assert matrix.SetImage.call_count >= 2
        matrix.Clear.assert_called()

    def test_frames_are_matrix_sized(self):
        matrix = MagicMock()
        with patch("src.display.ring_world.should_stop", return_value=False):
            ring_world.run(matrix, duration=0.15)
        img = matrix.SetImage.call_args[0][0]
        assert isinstance(img, Image.Image)
        assert img.size == (SIZE, SIZE)

    def test_stop_request_ends_the_demo(self):
        matrix = MagicMock()
        with patch("src.display.ring_world.should_stop", return_value=True):
            ring_world.run(matrix, duration=30)
        assert matrix.SetImage.call_count == 0
        matrix.Clear.assert_called()

    def test_interrupted_sleep_ends_the_demo(self):
        matrix = MagicMock()
        with patch("src.display.ring_world.should_stop", return_value=False), \
                patch("src.display.ring_world.interruptible_sleep",
                      return_value=False):
            ring_world.run(matrix, duration=30)
        assert matrix.SetImage.call_count == 1
        matrix.Clear.assert_called()

    def test_draw_failure_is_logged_not_raised(self):
        matrix = MagicMock()
        matrix.SetImage.side_effect = RuntimeError("panel gone")
        with patch("src.display.ring_world.should_stop", return_value=False):
            ring_world.run(matrix, duration=0.2)
        matrix.Clear.assert_called()

    def test_clear_failure_is_swallowed(self):
        matrix = MagicMock()
        matrix.Clear.side_effect = RuntimeError("bus error")
        with patch("src.display.ring_world.should_stop", return_value=True):
            ring_world.run(matrix, duration=0.1)
