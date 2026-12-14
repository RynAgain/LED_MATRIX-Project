"""Tests for the rotating-shapes display (src/display/wireframe)."""

import json
import math
from unittest.mock import create_autospec, patch

import pytest

from src.display import wireframe
from src.display.wireframe import Show, render, shapes
from src.simulator.matrix import RGBMatrix

SOLIDS = [k for k in shapes.ORDER if shapes.get(k).solid]


def signed_volume(shape):
    vol = 0.0
    for face in shape.faces:
        p = [shape.vertices[i] for i in face]
        for i in range(1, len(p) - 1):
            vol += shapes._dot(p[0], shapes._cross(p[i], p[i + 1])) / 6
    return vol


def lit_pixels(image):
    return sum(1 for px in image.getdata() if sum(px) > 60)


# --- geometry -------------------------------------------------------------------

@pytest.mark.parametrize("key", shapes.ORDER)
def test_every_shape_fits_the_unit_sphere(key):
    shape = shapes.get(key)
    r = max(math.sqrt(sum(c * c for c in p)) for p in shape.points())
    assert 0.7 < r <= 1.0 + 1e-9


@pytest.mark.parametrize("key", SOLIDS)
def test_faces_wind_outward(key):
    assert signed_volume(shapes.get(key)) > 0


@pytest.mark.parametrize("key", SOLIDS)
def test_solids_are_closed(key):
    """Every edge of a closed mesh is shared by exactly two faces in opposite directions."""
    directed = {}
    for face in shapes.get(key).faces:
        for i, a in enumerate(face):
            directed[(a, face[(i + 1) % len(face)])] = directed.get((a, face[(i + 1) % len(face)]), 0) + 1
    assert all(n == 1 for n in directed.values())
    assert all((b, a) in directed for a, b in directed)


@pytest.mark.parametrize("key, faces, edges", [
    ("cube", 6, 12), ("tetrahedron", 4, 6), ("octahedron", 8, 12),
    ("icosahedron", 20, 30), ("dodecahedron", 12, 30), ("sphere", 80, 120),
])
def test_platonic_counts(key, faces, edges):
    shape = shapes.get(key)
    assert (len(shape.faces), len(shape.edges)) == (faces, edges)


def test_dodecahedron_has_pentagons():
    assert {len(f) for f in shapes.get("dodecahedron").faces} == {5}


def test_star_has_five_points_and_twenty_faces():
    star = shapes.get("star")
    assert len(star.faces) == 20
    tips = [v for v in star.vertices[:10] if math.hypot(v[0], v[1]) > 0.9]
    assert len(tips) == 5


def test_tesseract_is_a_4d_wireframe():
    t = shapes.get("tesseract")
    assert t.is_4d and not t.solid
    assert len(t.vertices) == 16 and len(t.edges) == 32


def test_tesseract_changes_shape_when_rotating_in_4d():
    t = shapes.get("tesseract")
    assert t.points(0.0, 0.0) != t.points(0.8, 0.3)


def test_tube_wire_mode_uses_fewer_edges():
    for key in ("torus", "knot"):
        shape = shapes.get(key)
        assert 0 < len(shape.wire_edges) < len(shape.edges)


def test_hull_faces_of_a_square_pyramid():
    pyramid = shapes.get("pyramid")
    assert sorted(len(f) for f in pyramid.faces) == [3, 3, 3, 3, 4]


# --- rendering ------------------------------------------------------------------

def test_rotation_is_orthonormal():
    m = render.rotation(0.3, 1.1, -0.7)
    for i in range(3):
        for j in range(3):
            dot = sum(m[i][k] * m[j][k] for k in range(3))
            assert dot == pytest.approx(1.0 if i == j else 0.0)


def test_back_faces_are_culled():
    cube = shapes.get("cube")
    faces = render.visible_faces(cube, list(cube.vertices))
    assert len(faces) == 1
    assert all(cube.vertices[i][2] == pytest.approx(-1 / math.sqrt(3)) for i in faces[0][0])


def test_about_half_the_sphere_is_drawn():
    sphere = shapes.get("sphere")
    assert 30 <= len(render.visible_faces(sphere, list(sphere.vertices))) <= 50


def test_faces_are_painted_far_to_near():
    cube = shapes.get("cube")
    pts = render.transform(cube.vertices, render.rotation(0.5, 0.7, 0.2))
    depths = [sum(pts[i][2] for i in f) / len(f) for f, _l, _s in render.visible_faces(cube, pts)]
    assert depths == sorted(depths, reverse=True) and len(depths) == 3


def test_light_is_brighter_on_lit_faces():
    sphere = shapes.get("sphere")
    image = render.draw_solid(sphere, list(sphere.vertices))
    lit = sum(image.getpixel((24, 22)))
    shadow = sum(image.getpixel((42, 42)))
    assert lit > shadow


def test_brightness_dims_the_whole_shape():
    cube = shapes.get("cube")
    pts = render.transform(cube.vertices, render.rotation(0.4, 0.6, 0.1))
    full = render.draw_solid(cube, pts, 1.0)
    dim = render.draw_solid(cube, pts, 0.3)
    assert sum(map(sum, dim.getdata())) < sum(map(sum, full.getdata()))


@pytest.mark.parametrize("style", ["solid", "wire"])
@pytest.mark.parametrize("key", shapes.ORDER)
def test_every_shape_draws_in_both_styles(key, style):
    show = Show([shapes.get(key)], 5, 1.0, style)
    image = show.frame(3.0)
    assert image.size == (64, 64)
    assert lit_pixels(image) > 80


def test_shapes_are_bigger_than_before():
    image = Show([shapes.get("cube")], 5, 1.0, "solid").frame(3.0)
    xs = [i % 64 for i, px in enumerate(image.getdata()) if sum(px) > 60]
    assert max(xs) - min(xs) >= 36


def test_match_is_a_permutation():
    a = [(math.cos(i), math.sin(i), 0.0) for i in range(30)]
    b = [(0.0, math.cos(i), math.sin(i)) for i in range(30)]
    assert sorted(render.match(a, b)) == list(range(30))


def test_edge_samples_lie_on_edges():
    cube = shapes.get("cube")
    samples = render.edge_samples(cube, cube.vertices)
    assert len(samples) == render.MORPH_POINTS
    for edge, frac in samples:
        assert edge in cube.edges and 0.0 <= frac <= 1.0


# --- timeline -------------------------------------------------------------------

def make_show(keys=("cube", "tetrahedron"), period=5):
    return Show([shapes.get(k) for k in keys], period, 1.0, "solid")


def test_label_only_flashes_after_a_change():
    assert Show.label_level(-1.0) == 0.0
    assert Show.label_level(0.5) == 1.0
    assert Show.label_level(wireframe.LABEL_SECONDS + 0.1) == 0.0
    assert 0 < Show.label_level(0.1) < 1


def label_rows_lit(image):
    return sum(1 for x in range(64) for y in range(wireframe.LABEL_Y, wireframe.LABEL_Y + 7)
               if sum(image.getpixel((x, y))) > 200)


def test_label_visible_after_morph_and_gone_later():
    show = make_show()
    with_label = show.frame(5 + wireframe.MORPH_SECONDS + 0.6)
    later = show.frame(5 + wireframe.MORPH_SECONDS + wireframe.LABEL_SECONDS + 0.5)
    assert label_rows_lit(with_label) > label_rows_lit(later)


def test_first_shape_has_no_morph():
    show = make_show()
    with patch.object(render, "draw_morph", side_effect=AssertionError):
        show.frame(0.2)


def test_shape_change_morphs():
    show = make_show()
    with patch.object(render, "draw_morph", wraps=render.draw_morph) as morph:
        show.frame(5.4)
    assert morph.call_count == 1


def test_single_shape_never_morphs():
    show = make_show(("cube",))
    with patch.object(render, "draw_morph", side_effect=AssertionError):
        show.frame(5.4)


def test_shapes_cycle():
    show = make_show(("cube", "tetrahedron", "octahedron"))
    assert [show.slot(t)[0] % 3 for t in (1, 6, 11, 16)] == [0, 1, 2, 0]


def test_short_periods_still_leave_time_after_the_morph():
    assert make_show(period=0.1).period > wireframe.MORPH_SECONDS


# --- config ---------------------------------------------------------------------

def test_shipped_config_lists_every_shape():
    cfg = wireframe.load_config()
    assert set(cfg["shapes"]) == set(shapes.ORDER)
    assert cfg["style"] in wireframe.STYLES


def test_config_defaults_fill_missing_keys(tmp_path):
    path = tmp_path / "w.json"
    path.write_text(json.dumps({"seconds_per_shape": 3, "style": "neon"}))
    cfg = wireframe.load_config(str(path))
    assert cfg["seconds_per_shape"] == 3
    assert cfg["style"] == "solid"
    assert cfg["rotation_speed"] == 1.0


def test_missing_config_uses_defaults(tmp_path):
    cfg = wireframe.load_config(str(tmp_path / "nope.json"))
    assert cfg == wireframe.DEFAULTS


def test_disabled_shapes_are_skipped():
    cfg = {"shapes": {k: k == "knot" for k in shapes.ORDER}}
    assert [s.key for s in wireframe.active_shapes(cfg)] == ["knot"]


def test_all_disabled_falls_back_to_everything():
    cfg = {"shapes": {k: False for k in shapes.ORDER}}
    assert len(wireframe.active_shapes(cfg)) == len(shapes.ORDER)


# --- run ------------------------------------------------------------------------

def test_run_draws_and_clears():
    matrix = create_autospec(RGBMatrix)
    with patch.object(wireframe, "FRAME_INTERVAL", 0):
        wireframe.run(matrix, duration=0.3)
    assert matrix.SetImage.call_count > 0
    matrix.Clear.assert_called_once()


def test_run_stops_when_asked():
    matrix = create_autospec(RGBMatrix)
    with patch.object(wireframe, "should_stop", return_value=True):
        wireframe.run(matrix, duration=5)
    matrix.SetImage.assert_not_called()
    matrix.Clear.assert_called_once()
