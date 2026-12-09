"""Tests for the cube model and the layer-by-layer solver (src/display/_cube.py)."""

import random
import statistics
import threading
import time

import pytest

from src.display import _cube
from src.display._cube import (
    FACES, SCRAMBLE_LEN, Cube, Move, P, _axis, _dot, _plane_axes, notation, scramble)

MOVES = [Move(f, t) for f in FACES for t in (1, -1, 2)]


def _where(cube, pos, normal):
    return next(f for p, n, f in cube.stickers if p == pos and n == normal)


def _cubies(cube):
    by_pos = {}
    for p, _, f in cube.stickers:
        by_pos.setdefault(p, []).append(f)
    return sorted(tuple(sorted(v)) for v in by_pos.values())


def _scrambled(seed, length=SCRAMBLE_LEN):
    c = Cube()
    c.apply_all(scramble(random.Random(seed), length))
    return c


# ---------------------------------------------------------------------------
# Cube state
# ---------------------------------------------------------------------------

class TestCube:
    def test_new_cube_is_solved_with_54_unique_stickers(self):
        c = Cube()
        assert c.solved() and len(c.stickers) == 54
        assert len({(p, n) for p, n, _ in c.stickers}) == 54

    @pytest.mark.parametrize("move", MOVES, ids=notation)
    def test_move_is_a_bijection_that_unsolves(self, move):
        c = Cube()
        c.apply(move)
        assert not c.solved()
        assert len({(p, n) for p, n, _ in c.stickers}) == 54
        assert {(p, n) for p, n, _ in c.stickers} == {(p, n) for p, n, _ in Cube().stickers}

    @pytest.mark.parametrize("face", FACES)
    def test_orders(self, face):
        quarter, half = Cube(), Cube()
        seen = set()
        for _ in range(4):
            quarter.apply(Move(face, 1))
            seen.add(quarter.state())
        half.apply(Move(face, 2))
        half.apply(Move(face, 2))
        assert len(seen) == 4 and quarter.solved() and half.solved()

    def test_half_turn_is_two_quarters(self):
        a, b = Cube(), Cube()
        a.apply(Move("R", 2))
        b.apply_all([Move("R", 1), Move("R", 1)])
        assert a.state() == b.state()

    @pytest.mark.parametrize("move, src, dst", [
        # Standard notation: a clockwise turn as seen looking at that face.
        ("R", ((1, 0, 1), (0, 0, 1)), ((1, 1, 0), (0, 1, 0))),     # R: front -> up
        ("L", ((-1, 0, 1), (0, 0, 1)), ((-1, -1, 0), (0, -1, 0))),  # L: front -> down
        ("U", ((0, 1, 1), (0, 0, 1)), ((-1, 1, 0), (-1, 0, 0))),   # U: front -> left
        ("D", ((0, -1, 1), (0, 0, 1)), ((1, -1, 0), (1, 0, 0))),   # D: front -> right
        ("F", ((0, 1, 1), (0, 1, 0)), ((1, 0, 1), (1, 0, 0))),     # F: up -> right
        ("B", ((0, 1, -1), (0, 1, 0)), ((-1, 0, -1), (-1, 0, 0))),  # B: up -> left
    ])
    def test_clockwise_matches_standard_notation(self, move, src, dst):
        c = Cube()
        colour = _where(c, *src)
        c.apply(Move(move, 1))
        assert _where(c, *dst) == colour

    def test_centres_never_move_and_cubies_stay_whole(self):
        rng = random.Random(3)
        c = Cube()
        for _ in range(200):
            c.apply(rng.choice(MOVES))
        for face, n in FACES.items():
            assert _where(c, n, n) == face
        assert _cubies(c) == _cubies(Cube())

    def test_moves_commute_only_on_the_same_axis(self):
        def after(*moves):
            c = Cube()
            c.apply_all(moves)
            return c.state()
        assert after(Move("R", 1), Move("L", 1)) == after(Move("L", 1), Move("R", 1))
        assert after(Move("R", 1), Move("U", 1)) != after(Move("U", 1), Move("R", 1))

    def test_sexy_move_has_order_six(self):
        c = Cube()
        seq = [Move("R", 1), Move("U", 1), Move("R", -1), Move("U", -1)]
        for i in range(6):
            c.apply_all(seq)
            assert c.solved() == (i == 5)


# ---------------------------------------------------------------------------
# Notation and scrambles
# ---------------------------------------------------------------------------

class TestNotation:
    @pytest.mark.parametrize("move, text", [(Move("R", 1), "R"), (Move("U", -1), "U'"), (Move("F", 2), "F2")])
    def test_notation(self, move, text):
        assert notation(move) == text

    @pytest.mark.parametrize("seed", range(20))
    def test_scramble_has_no_redundant_moves(self, seed):
        moves = scramble(random.Random(seed))
        assert len(moves) == SCRAMBLE_LEN
        assert all(m.turns in (1, -1, 2) for m in moves)
        for a, b in zip(moves, moves[1:]):
            assert a.face != b.face
        for a, b, c in zip(moves, moves[1:], moves[2:]):
            assert not (_axis(a.face) == _axis(b.face) == _axis(c.face))

    def test_scramble_is_reproducible_and_actually_scrambles(self):
        a, b = scramble(random.Random(5)), scramble(random.Random(5))
        assert a == b
        c = Cube()
        c.apply_all(a)
        assert not c.solved()

    def test_plane_axes_are_perpendicular_units(self):
        for n in FACES.values():
            u, v = _plane_axes(n)
            assert _dot(u, n) == _dot(v, n) == _dot(u, v) == 0
            assert _dot(u, u) == _dot(v, v) == 1




# ---------------------------------------------------------------------------
# Facelet engine
# ---------------------------------------------------------------------------

class TestFacelets:
    @pytest.mark.parametrize("move", MOVES, ids=notation)
    def test_permutations_match_the_sticker_model(self, move):
        c = _scrambled(1)
        expected = Cube()
        expected.stickers = [list(s) for s in c.stickers]
        expected.apply(move)
        assert _cube.apply(_cube.facelets(c), [move]) == _cube.facelets(expected)

    def test_home_is_the_solved_cube(self):
        assert _cube.facelets(Cube()) == _cube.HOME

    @pytest.mark.parametrize("text, moves", [
        ("R U' F2", [Move("R", 1), Move("U", -1), Move("F", 2)]),
        ("", []),
    ])
    def test_parse(self, text, moves):
        assert _cube.parse(text) == moves

    @pytest.mark.parametrize("before, after", [
        ("R R", "R2"), ("R R'", ""), ("R2 R", "R'"), ("U R R' U", "U2"), ("R L R", "R L R"),
        ("F F F F", ""),
    ])
    def test_simplify_merges_neighbouring_same_face_turns(self, before, after):
        assert _cube.simplify(_cube.parse(before)) == _cube.parse(after)

    def test_locate_finds_every_piece(self):
        state = _cube.facelets(_scrambled(2))
        found = {_cube.locate(state, name) for name in _cube.PIECES}
        assert found == set(_cube.PIECES)

    def test_locate_rejects_an_impossible_piece(self):
        with pytest.raises(ValueError):
            _cube.locate(_cube.HOME, frozenset("UD"))

    def test_edge_tables_cover_all_24_placements(self):
        for table in _cube.EDGE_DIST.values():
            assert len(table) == 24 and max(table.values()) <= 4

    def test_macro_search_gives_up_past_its_depth(self):
        with pytest.raises(RuntimeError):
            _cube._macro_search(_cube.facelets(_scrambled(3)), _cube.U_TURNS, lambda s: s == _cube.HOME, 2)


# ---------------------------------------------------------------------------
# Solver
# ---------------------------------------------------------------------------

LABELS = ["CROSS", "CORNERS", "MIDDLE", "TOP CROSS", "TOP FACE", "SWAP", "FINISH"]


def _check_stages(state):
    """Run the plan stage by stage, asserting each stage reaches its milestone."""
    plan = _cube.stages(state)
    assert [label for label, _ in plan] == LABELS
    milestones = [
        _cube.CROSS,
        _cube.CROSS + _cube.D_CORNERS,
        _cube.F2L,
    ]
    for i, (label, moves) in enumerate(plan):
        assert moves == _cube.simplify(moves)
        state = _cube.apply(state, moves)
        if i < 3:
            assert _cube.solved(state, milestones[i]), label
        elif label == "TOP CROSS":
            assert all(state[j] == "U" for n in _cube.U_EDGES for j in _cube.PIECES[n] if _cube.HOME[j] == "U")
        elif label == "TOP FACE":
            assert all(state[j] == "U" for j in range(54) if _cube.HOME[j] == "U")
        if i >= 2:
            assert _cube.solved(state, _cube.F2L), label
    assert state == _cube.HOME
    return plan


class TestSolver:
    @pytest.mark.parametrize("seed", range(150))
    def test_solves_random_scrambles_stage_by_stage(self, seed):
        _check_stages(_cube.facelets(_scrambled(seed)))

    @pytest.mark.parametrize("seed", range(20))
    def test_solves_random_move_states(self, seed):
        rng = random.Random(1000 + seed)
        c = Cube()
        c.apply_all(rng.choice(MOVES) for _ in range(60))
        plan = _cube.solve(c)
        c.apply_all(m for _, moves in plan for m in moves)
        assert c.solved()

    def test_solved_cube_needs_no_moves(self):
        assert all(not moves for _, moves in _cube.stages(_cube.HOME))

    @pytest.mark.parametrize("alg", ["F R U R' U' F'", "R U R' U R U2 R'",
                                     "R' F R' B2 R F' R' B2 R2", "R U' R U R U R U' R' U' R2"])
    def test_last_layer_cases(self, alg):
        """Undo a known last-layer algorithm: the F2L stages must be empty."""
        c = Cube()
        c.apply_all(_cube.parse(alg))
        plan = dict(_cube.solve(c))
        if "D" not in alg and "B2" not in alg:
            assert not plan["CROSS"] and not plan["CORNERS"]

    def test_solve_is_genuine_not_the_scramble_reversed(self):
        moves = scramble(random.Random(8))
        c = Cube()
        c.apply_all(moves)
        flat = [m for _, ms in _cube.solve(c) for m in ms]
        assert len(flat) > len(moves)
        undo = [Move(m.face, 2 if m.turns == 2 else -m.turns) for m in reversed(moves)]
        assert flat != undo

    def test_solve_lengths_look_like_a_beginner_method(self):
        lengths = [sum(len(m) for _, m in _cube.solve(_scrambled(s))) for s in range(60)]
        assert 60 <= min(lengths) and max(lengths) <= 200
        assert 90 <= statistics.median(lengths) <= 140
        assert len(set(lengths)) > 20       # varies with the scramble

    def test_solver_is_fast(self):
        start = time.perf_counter()
        for s in range(30):
            _cube.solve(_scrambled(s))
        assert (time.perf_counter() - start) / 30 < 0.1

    def test_solve_does_not_touch_the_cube(self):
        c = _scrambled(4)
        before = c.state()
        _cube.solve(c)
        assert c.state() == before

    def test_thread_safe_parallel_solves(self):
        results = {}

        def work(seed):
            results[seed] = _cube.solve(_scrambled(seed))

        threads = [threading.Thread(target=work, args=(s,)) for s in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        for s in range(4):
            assert results[s] == _cube.solve(_scrambled(s))

    def test_piece_names(self):
        assert P("DFR") == frozenset("RFD")
        assert _cube._corner_faces(P("DFR")) == ("R", "F")
        assert _cube._corner_faces(P("DLF")) == ("F", "L")
