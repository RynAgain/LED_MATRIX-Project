"""Guideline-style Tetris engine: SRS rotation and kicks, 7-bag, hold, lock delay.

The field is ``ROWS`` rows of ``COLS`` cells; the top ``HIDDEN`` rows are above
the visible playfield, where pieces spawn. Cells hold a piece letter or None.
Time advances in fixed ticks (``TICK_RATE`` per second) through :meth:`Game.tick`.
"""

import random
from dataclasses import dataclass

COLS = 10
VISIBLE = 20
HIDDEN = 2
ROWS = VISIBLE + HIDDEN

TICK_RATE = 60
LOCK_TICKS = 30
MAX_LOCK_RESETS = 15
CLEAR_TICKS = 24
SOFT_DROP_FACTOR = 20
LINES_PER_LEVEL = 10
MAX_LEVEL = 20
NEXT_SHOWN = 3

KINDS = "IJLOSTZ"

_SPAWN = {
    "I": ((0, 1), (1, 1), (2, 1), (3, 1)),
    "J": ((0, 0), (0, 1), (1, 1), (2, 1)),
    "L": ((2, 0), (0, 1), (1, 1), (2, 1)),
    "O": ((0, 0), (1, 0), (0, 1), (1, 1)),
    "S": ((1, 0), (2, 0), (0, 1), (1, 1)),
    "T": ((1, 0), (0, 1), (1, 1), (2, 1)),
    "Z": ((0, 0), (1, 0), (1, 1), (2, 1)),
}
_BOX = {"I": 4, "O": 2}


def _rotations(kind):
    n = _BOX.get(kind, 3)
    states = [tuple(sorted(_SPAWN[kind]))]
    for _ in range(3):
        states.append(tuple(sorted((n - 1 - y, x) for x, y in states[-1])))
    return tuple(states)


# SHAPES[kind][rot] = ((dx, dy), ...) inside the piece's box, y pointing down.
SHAPES = {k: _rotations(k) for k in KINDS}


def _down(table):
    """SRS tables are published with y up; flip them to screen rows."""
    return {key: tuple((x, -y) for x, y in kicks) for key, kicks in table.items()}


_KICKS_JLSTZ = _down({
    (0, 1): ((0, 0), (-1, 0), (-1, 1), (0, -2), (-1, -2)),
    (1, 0): ((0, 0), (1, 0), (1, -1), (0, 2), (1, 2)),
    (1, 2): ((0, 0), (1, 0), (1, -1), (0, 2), (1, 2)),
    (2, 1): ((0, 0), (-1, 0), (-1, 1), (0, -2), (-1, -2)),
    (2, 3): ((0, 0), (1, 0), (1, 1), (0, -2), (1, -2)),
    (3, 2): ((0, 0), (-1, 0), (-1, -1), (0, 2), (-1, 2)),
    (3, 0): ((0, 0), (-1, 0), (-1, -1), (0, 2), (-1, 2)),
    (0, 3): ((0, 0), (1, 0), (1, 1), (0, -2), (1, -2)),
})
_KICKS_I = _down({
    (0, 1): ((0, 0), (-2, 0), (1, 0), (-2, -1), (1, 2)),
    (1, 0): ((0, 0), (2, 0), (-1, 0), (2, 1), (-1, -2)),
    (1, 2): ((0, 0), (-1, 0), (2, 0), (-1, 2), (2, -1)),
    (2, 1): ((0, 0), (1, 0), (-2, 0), (1, -2), (-2, 1)),
    (2, 3): ((0, 0), (2, 0), (-1, 0), (2, 1), (-1, -2)),
    (3, 2): ((0, 0), (-2, 0), (1, 0), (-2, -1), (1, 2)),
    (3, 0): ((0, 0), (1, 0), (-2, 0), (1, -2), (-2, 1)),
    (0, 3): ((0, 0), (-1, 0), (2, 0), (-1, 2), (2, -1)),
})


def kicks(kind, rot, new_rot):
    if kind == "O":
        return ((0, 0),)
    return (_KICKS_I if kind == "I" else _KICKS_JLSTZ)[(rot, new_rot)]


def spawn_x(kind):
    return 4 if kind == "O" else 3


def seconds_per_row(level):
    """Guideline gravity curve."""
    level = min(level, MAX_LEVEL)
    return (0.8 - (level - 1) * 0.007) ** (level - 1)


LINE_POINTS = {1: 100, 2: 300, 3: 500, 4: 800}
T_SPIN_POINTS = {0: 400, 1: 800, 2: 1200, 3: 1600}
PERFECT_POINTS = {1: 800, 2: 1200, 3: 1800, 4: 2000}
CLEAR_NAMES = {1: "SINGLE", 2: "DOUBLE", 3: "TRIPLE", 4: "TETRIS"}


@dataclass
class Piece:
    kind: str
    rot: int
    x: int
    y: int

    def cells(self, rot=None, x=None, y=None):
        rot = self.rot if rot is None else rot
        x = self.x if x is None else x
        y = self.y if y is None else y
        return [(x + dx, y + dy) for dx, dy in SHAPES[self.kind][rot]]


@dataclass(frozen=True)
class Event:
    kind: str
    value: int = 0
    detail: tuple = ()


class Bag:
    """The 7-bag randomiser: every run of seven holds each piece once."""

    def __init__(self, rng):
        self._rng = rng
        self._queue = []

    def peek(self, n):
        while len(self._queue) < n:
            bag = list(KINDS)
            self._rng.shuffle(bag)
            self._queue += bag
        return self._queue[:n]

    def pop(self):
        self.peek(1)
        return self._queue.pop(0)


class Game:
    def __init__(self, seed=None, level=1):
        self.rng = random.Random(seed)
        self.bag = Bag(self.rng)
        self.field = [[None] * COLS for _ in range(ROWS)]
        self.start_level = level
        self.level = level
        self.score = 0
        self.lines = 0
        self.combo = -1
        self.back_to_back = False
        self.hold = None
        self.hold_used = False
        self.over = False
        self.piece = None
        self.clearing = []
        self.clear_ticks = 0
        self.ticks = 0
        self.events = []
        self._spawn(self.bag.pop())

    # --- queries ---------------------------------------------------------

    @property
    def next(self):
        return self.bag.peek(NEXT_SHOWN)

    def fits(self, cells):
        for x, y in cells:
            if not (0 <= x < COLS and 0 <= y < ROWS) or self.field[y][x] is not None:
                return False
        return True

    def grounded(self):
        return self.piece is not None and not self.fits(self.piece.cells(y=self.piece.y + 1))

    def ghost_y(self):
        y = self.piece.y
        while self.fits(self.piece.cells(y=y + 1)):
            y += 1
        return y

    def full_rows(self):
        return [y for y, row in enumerate(self.field) if all(c is not None for c in row)]

    def drain(self):
        events, self.events = self.events, []
        return events

    # --- player actions --------------------------------------------------

    def _active(self):
        return self.piece is not None and not self.over

    def move(self, dx):
        if not self._active() or not self.fits(self.piece.cells(x=self.piece.x + dx)):
            return False
        self.piece.x += dx
        self._rotated_last = False
        self._reset_lock()
        return True

    def rotate(self, direction=1):
        if not self._active():
            return False
        p = self.piece
        new_rot = (p.rot + direction) % 4
        for dx, dy in kicks(p.kind, p.rot, new_rot):
            if self.fits(p.cells(new_rot, p.x + dx, p.y + dy)):
                p.rot, p.x, p.y = new_rot, p.x + dx, p.y + dy
                self._rotated_last = True
                self._reset_lock()
                self.events.append(Event("rotate", direction))
                return True
        return False

    def hard_drop(self):
        if not self._active():
            return False
        start = self.piece.y
        self.piece.y = self.ghost_y()
        fell = self.piece.y - start
        if fell:
            self._rotated_last = False
        self.score += 2 * fell
        self.events.append(Event("hard_drop", fell, tuple(self.piece.cells())))
        self._lock()
        return True

    def hold_piece(self):
        if not self._active() or self.hold_used:
            return False
        kind, self.hold = self.hold, self.piece.kind
        self.events.append(Event("hold"))
        self._spawn(kind or self.bag.pop())
        self.hold_used = True
        return True

    def _reset_lock(self):
        if self.grounded() and self._lock_resets < MAX_LOCK_RESETS:
            self._lock_ticks = 0
            self._lock_resets += 1

    # --- time ------------------------------------------------------------

    def tick(self, soft=False):
        if self.over:
            return self.drain()
        self.ticks += 1
        if self.clearing:
            self.clear_ticks -= 1
            if self.clear_ticks <= 0:
                self._collapse()
            return self.drain()

        if self.grounded():
            self._gravity = 0.0
            self._lock_ticks += 1
            if self._lock_ticks >= LOCK_TICKS:
                self._lock()
            return self.drain()

        rate = 1.0 / (seconds_per_row(self.level) * TICK_RATE)
        if soft:
            rate = max(rate * SOFT_DROP_FACTOR, 0.5)
        self._gravity += rate
        while self._gravity >= 1.0 and not self.grounded():
            self._gravity -= 1.0
            self.piece.y += 1
            self._rotated_last = False
            if soft:
                self.score += 1
            if self.piece.y > self._lowest:
                self._lowest = self.piece.y
                self._lock_resets = 0
                self._lock_ticks = 0
        return self.drain()

    # --- internals -------------------------------------------------------

    def _spawn(self, kind):
        self.piece = Piece(kind, 0, spawn_x(kind), 0)
        self._gravity = 0.0
        self._lock_ticks = 0
        self._lock_resets = 0
        self._rotated_last = False
        if not self.fits(self.piece.cells()):
            self._game_over("block out")
            return
        if self.fits(self.piece.cells(y=1)):
            self.piece.y = 1
        self._lowest = self.piece.y

    def _t_spin(self):
        """A T that last rotated into place with 3 of its 4 corners blocked."""
        p = self.piece
        if p.kind != "T" or not self._rotated_last:
            return False
        corners = ((p.x, p.y), (p.x + 2, p.y), (p.x, p.y + 2), (p.x + 2, p.y + 2))
        blocked = sum(not (0 <= x < COLS and 0 <= y < ROWS) or self.field[y][x] is not None
                      for x, y in corners)
        return blocked >= 3

    def _lock(self):
        p = self.piece
        t_spin = self._t_spin()
        cells = p.cells()
        for x, y in cells:
            self.field[y][x] = p.kind
        self.piece = None
        self.hold_used = False
        self.events.append(Event("lock", 0, tuple(cells)))
        if all(y < HIDDEN for _, y in cells):
            self._game_over("lock out")
            return
        rows = self.full_rows()
        self._score_lock(rows, t_spin)
        if rows:
            self.clearing = rows
            self.clear_ticks = CLEAR_TICKS
        else:
            self._spawn(self.bag.pop())

    def _score_lock(self, rows, t_spin):
        count, level = len(rows), self.level
        if count == 0:
            self.combo = -1
            if t_spin:
                self.score += T_SPIN_POINTS[0] * level
                self.events.append(Event("clear", 0, ("T-SPIN",)))
            return
        self.combo += 1
        difficult = count == 4 or t_spin
        base = T_SPIN_POINTS[count] if t_spin else LINE_POINTS[count]
        b2b = difficult and self.back_to_back
        if b2b:
            base = base * 3 // 2
        points = base * level + 50 * self.combo * level
        cleared = set(rows)
        perfect = all(y in cleared or all(c is None for c in row)
                      for y, row in enumerate(self.field))
        if perfect:
            points += PERFECT_POINTS[count] * level
        self.score += points
        tags = (("T-SPIN " if t_spin else "") + CLEAR_NAMES[count],)
        if b2b:
            tags += ("B2B",)
        if self.combo > 0:
            tags += (f"COMBO {self.combo}",)
        if perfect:
            tags += ("ALL CLEAR",)
        self.back_to_back = difficult
        self.events.append(Event("clear", count, tags))

    def _collapse(self):
        cleared = set(self.clearing)
        kept = [row for y, row in enumerate(self.field) if y not in cleared]
        self.field = [[None] * COLS for _ in cleared] + kept
        self.lines += len(cleared)
        self.clearing = []
        level = min(MAX_LEVEL, self.start_level + self.lines // LINES_PER_LEVEL)
        if level > self.level:
            self.level = level
            self.events.append(Event("level", level))
        self._spawn(self.bag.pop())

    def _game_over(self, why):
        self.over = True
        self.piece = None
        self.events.append(Event("over", self.score, (why,)))
