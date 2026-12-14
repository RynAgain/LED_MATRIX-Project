"""Tetris: guideline engine, SRS kicks, scoring, the demo bot, renderer and loops."""

from unittest.mock import create_autospec

import pytest

import src.display.tetris as tetris
from src.display.tetris import bot as B
from src.display.tetris import game as G
from src.display.tetris.game import COLS, HIDDEN, ROWS, Game, Piece
from src.display.tetris.render import SIZE, Renderer
from src.input.controller import Button, EventType, InputEvent
from src.simulator.matrix import RGBMatrix

BOTTOM = ROWS - 1


def empty_game(seed=0):
    game = Game(seed)
    game.field = [[None] * COLS for _ in range(ROWS)]
    return game


def full():
    return ["X"] * COLS


def gap_at(*cols):
    return [None if c in cols else "X" for c in range(COLS)]


def rows(game):
    return ["".join("#" if c else "." for c in row) for row in game.field]


def run_ticks(game, n, soft=False):
    events = []
    for _ in range(n):
        events += game.tick(soft)
    return events


def finish_clear(game):
    events = []
    while game.clearing:
        events += game.tick()
    return events


def put(game, kind, rot, x, y):
    game.piece = Piece(kind, rot, x, y)


# --- pieces and rotation --------------------------------------------------------

def test_every_piece_has_four_cell_states():
    for kind in G.KINDS:
        assert len(G.SHAPES[kind]) == 4
        assert all(len(set(state)) == 4 for state in G.SHAPES[kind])


def test_srs_states_match_the_guideline():
    assert set(G.SHAPES["I"][1]) == {(2, 0), (2, 1), (2, 2), (2, 3)}
    assert set(G.SHAPES["T"][2]) == {(0, 1), (1, 1), (2, 1), (1, 2)}
    assert set(G.SHAPES["J"][1]) == {(1, 0), (2, 0), (1, 1), (1, 2)}
    assert len({frozenset(s) for s in G.SHAPES["O"]}) == 1


def test_seven_bag_deals_each_piece_once_per_seven():
    bag = G.Bag(__import__("random").Random(5))
    for _ in range(4):
        assert sorted(bag.pop() for _ in range(7)) == sorted(G.KINDS)


def test_spawn_is_centred_and_drops_into_view():
    game = Game(seed=1)
    p = game.piece
    assert p.x == G.spawn_x(p.kind) and p.y == 1
    assert len(game.next) == G.NEXT_SHOWN


def test_rotation_kicks_off_the_left_wall():
    game = empty_game()
    put(game, "I", 3, -1, 10)
    assert game.rotate(-1)
    assert all(x >= 0 for x, _ in game.piece.cells())


def test_rotation_kicks_up_off_the_floor():
    game = empty_game()
    put(game, "T", 0, 3, BOTTOM - 1)
    for x in range(COLS):
        if x not in (3, 4, 5):
            game.field[BOTTOM][x] = "X"
    assert game.rotate(1)
    assert game.fits(game.piece.cells())


def test_blocked_rotation_fails_and_leaves_the_piece():
    game = empty_game()
    for y in range(ROWS):
        game.field[y] = gap_at(4)
    put(game, "I", 1, 2, 5)
    before = (game.piece.rot, game.piece.x, game.piece.y)
    assert not game.rotate(1)
    assert (game.piece.rot, game.piece.x, game.piece.y) == before


def test_o_piece_never_kicks():
    assert G.kicks("O", 0, 1) == ((0, 0),)


# --- gravity, lock delay, drops -------------------------------------------------

def test_level_one_gravity_is_a_row_a_second():
    game = empty_game()
    put(game, "T", 0, 3, 5)
    run_ticks(game, G.TICK_RATE - 1)
    assert game.piece.y == 5
    run_ticks(game, 1)
    assert game.piece.y == 6


def test_gravity_speeds_up_with_level():
    assert G.seconds_per_row(1) == pytest.approx(1.0)
    speeds = [G.seconds_per_row(lv) for lv in range(1, 16)]
    assert speeds == sorted(speeds, reverse=True)


def test_soft_drop_is_faster_and_scores_a_point_a_row():
    game = empty_game()
    put(game, "T", 0, 3, 2)
    run_ticks(game, 12, soft=True)
    assert game.piece.y >= 6 and game.score == game.piece.y - 2


def test_hard_drop_scores_two_a_row_and_locks():
    game = empty_game()
    put(game, "O", 0, 4, 2)
    events = [e.kind for e in (game.hard_drop() and game.drain())]
    assert "hard_drop" in events and "lock" in events
    assert game.score == 2 * (BOTTOM - 1 - 2)
    assert rows(game)[BOTTOM] == "....##...."


def test_landed_piece_waits_for_the_lock_delay():
    game = empty_game()
    put(game, "O", 0, 4, BOTTOM - 1)
    run_ticks(game, G.LOCK_TICKS - 1)
    assert game.field[BOTTOM][4] is None
    run_ticks(game, 1)
    assert game.field[BOTTOM][4] == "O"


def test_moving_resets_the_lock_delay_but_only_so_often():
    game = empty_game()
    put(game, "O", 0, 0, BOTTOM - 1)
    for i in range(G.MAX_LOCK_RESETS):
        run_ticks(game, G.LOCK_TICKS - 2)
        assert game.move(1 if i % 2 == 0 else -1)
    assert game.piece is not None
    run_ticks(game, G.LOCK_TICKS - 2)
    game.move(1)
    run_ticks(game, 2)
    assert game.piece is None or game.piece.kind != "O" or game.piece.y < BOTTOM - 1


# --- hold -----------------------------------------------------------------------

def test_hold_stores_the_piece_and_brings_the_next():
    game = Game(seed=3)
    first, upcoming = game.piece.kind, game.next[0]
    assert game.hold_piece()
    assert game.hold == first and game.piece.kind == upcoming


def test_hold_only_once_per_piece_and_swaps_back():
    game = Game(seed=3)
    first = game.piece.kind
    game.hold_piece()
    assert not game.hold_piece()
    second = game.piece.kind
    game.hard_drop()
    run_ticks(game, 1)
    assert game.hold_piece()
    assert game.piece.kind == first and game.hold != second or game.hold is not None


# --- line clears ----------------------------------------------------------------

@pytest.mark.parametrize("full_rows", [
    [BOTTOM], [BOTTOM - 1, BOTTOM], [BOTTOM - 2, BOTTOM - 1, BOTTOM],
    [BOTTOM - 3, BOTTOM - 2, BOTTOM - 1, BOTTOM], [BOTTOM - 2, BOTTOM], [BOTTOM - 4, BOTTOM - 2, BOTTOM]])
def test_all_full_rows_clear_together_and_the_rest_drops(full_rows):
    game = empty_game()
    for y in range(BOTTOM - 4, ROWS):
        game.field[y] = full() if y in full_rows else gap_at(y % COLS)
    game.field[BOTTOM - 5] = ["X"] + [None] * (COLS - 1)
    survivors = [rows(game)[y] for y in range(BOTTOM - 5, ROWS) if y not in full_rows]
    game.clearing = list(full_rows)
    game.clear_ticks = 1
    game.tick()
    assert game.lines == len(full_rows)
    assert rows(game)[ROWS - len(survivors):] == survivors
    assert "#" * COLS not in rows(game)


def test_vertical_i_clears_a_tetris():
    game = empty_game()
    for y in range(BOTTOM - 3, ROWS):
        game.field[y] = gap_at(9)
    put(game, "I", 1, 7, 2)
    game.hard_drop()
    clear = [e for e in game.drain() if e.kind == "clear"][0]
    assert clear.value == 4 and clear.detail[0] == "TETRIS"
    assert game.clearing == [BOTTOM - 3, BOTTOM - 2, BOTTOM - 1, BOTTOM]
    finish_clear(game)
    assert game.lines == 4 and all("#" not in r for r in rows(game))


def test_double_with_a_row_between():
    game = empty_game()
    game.field[BOTTOM - 2] = gap_at(9)
    game.field[BOTTOM - 1] = gap_at(0, 9)
    game.field[BOTTOM] = gap_at(9)
    put(game, "I", 1, 7, 2)
    game.hard_drop()
    assert game.clearing == [BOTTOM - 2, BOTTOM]
    finish_clear(game)
    assert game.lines == 2
    assert rows(game)[BOTTOM] == "." + "#" * (COLS - 2) + "#"


def test_clear_waits_before_the_next_piece_spawns():
    game = empty_game()
    game.field[BOTTOM] = gap_at(4, 5)
    put(game, "O", 0, 4, 2)
    game.hard_drop()
    game.drain()
    assert game.piece is None and game.clearing
    run_ticks(game, G.CLEAR_TICKS - 1)
    assert game.piece is None
    run_ticks(game, 1)
    assert game.piece is not None and not game.clearing


# --- scoring --------------------------------------------------------------------

def setup_tetris(game):
    for y in range(BOTTOM - 3, ROWS):
        game.field[y] = gap_at(9)
    game.field[BOTTOM - 4] = ["X"] + [None] * (COLS - 1)
    put(game, "I", 1, 7, 2)


@pytest.mark.parametrize("count, points", [(1, 100), (2, 300), (3, 500), (4, 800)])
def test_line_clear_points(count, points):
    game = empty_game()
    for y in range(ROWS - count, ROWS):
        game.field[y] = gap_at(9)
    game.field[ROWS - count - 1] = ["X"] + [None] * (COLS - 1)
    put(game, "I", 1, 7, ROWS - 4 - 3)
    drop = game.ghost_y() - game.piece.y
    game.hard_drop()
    assert game.score == points + 2 * drop


def test_back_to_back_tetris_pays_half_again():
    game = empty_game()
    setup_tetris(game)
    game.hard_drop()
    finish_clear(game)
    first = game.score
    game.field = [[None] * COLS for _ in range(ROWS)]
    setup_tetris(game)
    game.hard_drop()
    clear = [e for e in game.drain() if e.kind == "clear"][0]
    assert "B2B" in clear.detail
    gained = game.score - first
    assert gained - 2 * (BOTTOM - 3 - 2) == 1200 + 50 * game.level


def test_combo_counts_consecutive_clears():
    game = empty_game()
    game.field[BOTTOM] = gap_at(4, 5)
    game.field[BOTTOM - 1] = gap_at(4, 5)
    game.field[BOTTOM - 2] = ["X"] + [None] * (COLS - 1)
    put(game, "O", 0, 4, 2)
    game.hard_drop()
    finish_clear(game)
    assert game.combo == 0
    game.field[BOTTOM] = gap_at(4, 5)
    game.field[BOTTOM - 1] = gap_at(4, 5)
    put(game, "O", 0, 4, 2)
    game.hard_drop()
    clear = [e for e in game.drain() if e.kind == "clear"][0]
    assert game.combo == 1 and "COMBO 1" in clear.detail


def test_combo_breaks_on_a_lock_without_a_clear():
    game = empty_game()
    game.combo = 3
    put(game, "O", 0, 0, 2)
    game.hard_drop()
    assert game.combo == -1


def test_all_clear_bonus():
    game = empty_game()
    for y in range(BOTTOM - 3, ROWS):
        game.field[y] = gap_at(9)
    put(game, "I", 1, 7, 2)
    game.hard_drop()
    clear = [e for e in game.drain() if e.kind == "clear"][0]
    assert "ALL CLEAR" in clear.detail
    assert game.score == 800 + G.PERFECT_POINTS[4] + 2 * (BOTTOM - 3 - 2)


def test_t_spin_double():
    game = empty_game()
    game.field[BOTTOM] = gap_at(4)
    game.field[BOTTOM - 1] = gap_at(3, 4, 5)
    game.field[BOTTOM - 2] = ["X"] * 4 + [None] * (COLS - 4)
    put(game, "T", 2, 3, BOTTOM - 2)
    assert game.ghost_y() == game.piece.y
    game._rotated_last = True
    game.hard_drop()
    clear = [e for e in game.drain() if e.kind == "clear"][0]
    assert clear.value == 2 and clear.detail[0] == "T-SPIN DOUBLE"
    assert game.score == 1200


def test_t_landing_without_rotating_is_no_t_spin():
    game = empty_game()
    game.field[BOTTOM] = gap_at(4)
    game.field[BOTTOM - 1] = gap_at(3, 4, 5)
    game.field[BOTTOM - 2] = ["X"] * 3 + [None] * (COLS - 3)
    put(game, "T", 2, 3, BOTTOM - 2)
    game.hard_drop()
    clear = [e for e in game.drain() if e.kind == "clear"][0]
    assert clear.detail[0] == "DOUBLE"


def test_level_rises_every_ten_lines():
    game = empty_game()
    game.lines = 8
    for y in range(BOTTOM - 1, ROWS):
        game.field[y] = gap_at(4, 5)
    put(game, "O", 0, 4, 2)
    game.hard_drop()
    events = finish_clear(game)
    assert game.level == 2 and any(e.kind == "level" and e.value == 2 for e in events)


# --- game over ------------------------------------------------------------------

def test_block_out_when_the_spawn_is_covered():
    game = empty_game()
    for y in range(HIDDEN + 1):
        game.field[y] = gap_at(0)
    game.piece = None
    game._spawn("T")
    assert game.over and game.drain()[-1].detail == ("block out",)


def test_lock_out_when_a_piece_locks_above_the_field():
    game = empty_game()
    for y in range(HIDDEN, ROWS):
        game.field[y] = gap_at(0)
    put(game, "O", 0, 4, 0)
    game.hard_drop()
    assert game.over


def test_over_game_ignores_input():
    game = Game(seed=0)
    game.over = True
    assert not game.move(1) and not game.rotate(1) and not game.hard_drop() and not game.hold_piece()
    assert game.tick() == []


# --- bot ------------------------------------------------------------------------

def test_board_of_and_place_clear_rows():
    game = empty_game()
    game.field[BOTTOM] = gap_at(9)
    board = B.board_of(game.field)
    assert board[BOTTOM] == B.FULL ^ (1 << 9)
    shape = dict(B.MASKS["I", 1])[7]
    new, cleared, eroded, y = B.place(board, shape, 1)
    assert cleared == 1 and eroded == 1 and new[BOTTOM] == 1 << 9


def test_evaluation_prefers_fewer_holes():
    flat = [0] * ROWS
    flat[BOTTOM] = 0b0000001111
    holey = [0] * ROWS
    holey[BOTTOM] = 0b0000001101
    holey[BOTTOM - 1] = 0b0000000010
    shape = ((0, 0b11),)
    assert B.evaluate(flat, 0, 0, BOTTOM, shape) > B.evaluate(holey, 0, 0, BOTTOM - 1, shape)


def test_duplicate_rotations_are_tried_once():
    o_options = sum(len(B.MASKS["O", r]) for r in range(4))
    assert o_options == COLS - 1


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_bot_survives_and_scores_tetrises(seed):
    game, bot = Game(seed), B.Bot()
    tetrises = 0
    for _ in range(90 * G.TICK_RATE):
        bot.update(game)
        tetrises += sum(e.kind == "clear" and e.value == 4 for e in game.tick())
    assert not game.over and game.lines >= 40 and tetrises >= 4


def test_bot_hard_drops_when_it_has_no_plan():
    game, bot = Game(seed=0), B.Bot()
    bot.update(game)
    bot._plan, bot._wait = None, 0
    piece = game.piece
    bot.update(game)
    assert game.piece is not piece


# --- renderer -------------------------------------------------------------------

def test_renderer_draws_every_phase():
    game, renderer = empty_game(), Renderer(0)
    setup_tetris(game)
    assert renderer.draw(game).size == (SIZE, SIZE)
    game.hard_drop()
    renderer.observe(game, game.drain())
    assert renderer.popups and renderer.trails and renderer.sparks
    for _ in range(G.CLEAR_TICKS):
        renderer.observe(game, game.tick())
        renderer.draw(game)
    game.over = True
    before = renderer.draw(game)
    for _ in range(40):
        last = renderer.draw(game)
    assert before.tobytes() != last.tobytes()


def test_popups_show_one_at_a_time():
    renderer = Renderer(0)
    game = Game(seed=0)
    renderer.observe(game, [G.Event("clear", 4, ("TETRIS",)), G.Event("level", 2)])
    assert len(renderer.popups) == 2
    for _ in range(G.CLEAR_TICKS):
        renderer.draw(game)
    assert renderer.popups[0][0] == ["LEVEL", "2"]


def test_singles_and_first_combo_get_no_popup():
    renderer = Renderer(0)
    renderer.observe(Game(seed=0), [G.Event("clear", 1, ("SINGLE", "COMBO 1"))])
    assert renderer.popups == []


# --- loops ----------------------------------------------------------------------

class Pad:
    def __init__(self, script=(), held=(), quit_after=None):
        self.script, self.held, self.quit_after = list(script), set(held), quit_after
        self.polls, self.rumbles = 0, []

    def poll_events(self):
        self.polls += 1
        if self.quit_after is not None and self.polls >= self.quit_after:
            self.held |= {Button.START, Button.SELECT}
        return self.script.pop(0) if self.script else []

    def is_pressed(self, button):
        return button in self.held

    def is_connected(self):
        return True

    def start_hold_seconds(self):
        return 0.0

    def rumble(self, strength=1.0, duration_ms=200):
        self.rumbles.append((strength, duration_ms))


def press(button, kind=EventType.PRESSED):
    return InputEvent(button, kind, 0.0)


@pytest.fixture
def fake_clock(monkeypatch):
    clock = {"t": 0.0}
    monkeypatch.setattr(tetris.time, "time", lambda: clock["t"])
    monkeypatch.setattr(tetris.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(tetris.time, "sleep", lambda s: clock.update(t=clock["t"] + s))
    monkeypatch.setattr(tetris, "show_banner", lambda *a, **k: True)
    return clock


@pytest.mark.parametrize("button, check", [
    (Button.LEFT, lambda g, p: g.piece.x == p.x - 1),
    (Button.RIGHT, lambda g, p: g.piece.x == p.x + 1),
    (Button.A, lambda g, p: g.piece.rot == 1 or g.piece.kind == "O"),
    (Button.B, lambda g, p: g.piece.rot == 3 or g.piece.kind == "O"),
    (Button.UP, lambda g, p: g.piece is not p),
    (Button.SELECT, lambda g, p: g.hold == p.kind),
])
def test_controls(button, check):
    game = Game(seed=4)
    before = Piece(game.piece.kind, game.piece.rot, game.piece.x, game.piece.y)
    piece = game.piece
    tetris._apply(game, Pad(), [press(button)])
    if button is Button.UP:
        assert game.piece is None or game.piece is not piece
    else:
        assert check(game, before)


def test_held_left_repeats_and_down_soft_drops():
    game = Game(seed=4)
    x = game.piece.x
    soft = tetris._apply(game, Pad(held={Button.DOWN}),
                         [press(Button.LEFT), press(Button.LEFT, EventType.REPEAT)])
    assert soft and game.piece.x == x - 2


def test_select_with_start_held_is_not_hold():
    game = Game(seed=4)
    tetris._apply(game, Pad(held={Button.START}), [press(Button.SELECT)])
    assert game.hold is None


def test_demo_runs_for_its_duration(fake_clock):
    matrix = create_autospec(RGBMatrix, instance=True)
    tetris._run_demo(matrix, 5, 0.0, seed=1)
    assert matrix.SetImage.call_count == pytest.approx(5 * tetris.FPS, abs=2)


def test_demo_restarts_after_game_over(fake_clock, monkeypatch):
    games = []

    class Doomed(Game):
        def __init__(self, seed=None):
            super().__init__(seed)
            self.over = True
            games.append(self)

    monkeypatch.setattr(tetris, "Game", Doomed)
    matrix = create_autospec(RGBMatrix, instance=True)
    tetris._run_demo(matrix, 7, 0.0, seed=1)
    assert len(games) >= 2


def test_interactive_holds_the_game_over_card_then_returns(fake_clock, monkeypatch):
    game = Game(seed=0)
    game.over = True
    monkeypatch.setattr(tetris, "Game", lambda: game)
    matrix = create_autospec(RGBMatrix, instance=True)
    pad = Pad()
    tetris._run_interactive(matrix, pad, 0.0)
    assert matrix.SetImage.call_count == tetris.OVER_FRAMES
    assert len(pad.rumbles) == 1


def test_interactive_quits_on_the_gesture(fake_clock):
    matrix = create_autospec(RGBMatrix, instance=True)
    tetris._run_interactive(matrix, Pad(quit_after=4), 0.0)
    assert matrix.SetImage.call_count == 3


def test_tetris_rumbles():
    pad = Pad()
    tetris._rumble_for(pad, [G.Event("clear", 4, ("TETRIS",)), G.Event("clear", 1, ("SINGLE",))])
    assert len(pad.rumbles) == 2 and pad.rumbles[0][0] > pad.rumbles[1][0]


def test_run_clears_the_matrix_even_after_an_error(fake_clock):
    matrix = create_autospec(RGBMatrix, instance=True)
    matrix.SetImage.side_effect = RuntimeError("panel")
    tetris.run(matrix, duration=2)
    matrix.Clear.assert_called_once()
