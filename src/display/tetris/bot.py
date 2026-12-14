"""Demo player: El-Tetris (Dellacherie) evaluation with a one-piece lookahead.

Boards are lists of row bitmasks (bit c = column c filled), so a placement can
be tried, its lines cleared and the result scored without touching the game.
"""

from src.display.tetris.game import COLS, KINDS, ROWS, SHAPES

FULL = (1 << COLS) - 1
WALLS = 1 | (1 << (COLS + 1))

W_LANDING = -4.500158825082766
W_ERODED = 3.4181268101392694
W_ROW_TRANSITIONS = -3.2178882868487753
W_COL_TRANSITIONS = -9.348695305445199
W_HOLES = -7.899265427351652
W_WELLS = -3.3855972247263626

# While the stack is low the bot keeps the right column open and saves its
# lines for tetrises; once it gets tall it goes back to clearing anything.
SAFE_HEIGHT = 10
W_TETRIS = 60.0
W_SMALL_CLEAR = -14.0
W_WELL_COLUMN = -4.0
WELL_BIT = 1 << (COLS - 1)

BEAM = 4
THINK_TICKS = 8
ACTION_TICKS = 4

try:
    popcount = int.bit_count
except AttributeError:  # Python < 3.10
    def popcount(v):
        return bin(v).count("1")


def _masks():
    """(kind, rot) -> [(x, ((dy, rowmask), ...), height_centre)] for every legal x."""
    table = {}
    for kind in KINDS:
        seen = set()
        for rot, cells in enumerate(SHAPES[kind]):
            min_x = min(dx for dx, _ in cells)
            max_x = max(dx for dx, _ in cells)
            options = []
            for x in range(-min_x, COLS - max_x):
                rows = {}
                for dx, dy in cells:
                    rows[dy] = rows.get(dy, 0) | (1 << (x + dx))
                shape = tuple(sorted(rows.items()))
                key = tuple((dy - shape[0][0], m) for dy, m in shape)
                if key in seen:
                    continue
                seen.add(key)
                options.append((x, shape))
            table[kind, rot] = options
    return table


MASKS = _masks()


def board_of(field):
    return [sum(1 << c for c, cell in enumerate(row) if cell is not None) for row in field]


def _fits(board, shape, y):
    for dy, m in shape:
        r = y + dy
        if r >= ROWS or r < 0 or board[r] & m:
            return False
    return True


def place(board, shape, y0):
    """Drops ``shape`` from row ``y0``; returns (board, rows cleared, eroded cells, landing y) or None."""
    if not _fits(board, shape, y0):
        return None
    y = y0
    while _fits(board, shape, y + 1):
        y += 1
    new = board[:]
    for dy, m in shape:
        new[y + dy] |= m
    full = [r for r in range(ROWS) if new[r] == FULL]
    eroded = 0
    if full:
        eroded = sum(popcount(m) for dy, m in shape if y + dy in full)
        kept = [row for r, row in enumerate(new) if row != FULL]
        new = [0] * len(full) + kept
    return new, len(full), eroded, y


def evaluate(board, cleared, eroded, y, shape):
    top = next((r for r, row in enumerate(board) if row), ROWS)
    style = 0.0
    if ROWS - top <= SAFE_HEIGHT:
        style += W_TETRIS if cleared == 4 else W_SMALL_CLEAR * cleared
        style += W_WELL_COLUMN * sum(1 for row in board if row & WELL_BIT)
        # Judge the rest of the stack as if the well were a wall.
        board = board[:top] + [row | WELL_BIT for row in board[top:]]
    centre = y + (shape[0][0] + shape[-1][0]) / 2
    landing = ROWS - centre
    row_t = 0
    for row in board:
        ext = (row << 1) | WALLS
        row_t += popcount(ext ^ (ext >> 1))
    col_t = popcount(board[-1] ^ FULL)
    holes = 0
    covered = 0
    depth = [0] * COLS
    wells = 0
    prev = 0
    for row in board:
        col_t += popcount(row ^ prev)
        prev = row
        holes += popcount(covered & ~row & FULL)
        covered |= row
        well = ~row & ((row << 1) | 1) & ((row >> 1) | (1 << (COLS - 1))) & FULL
        if well or any(depth):
            for c in range(COLS):
                if well >> c & 1:
                    depth[c] += 1
                    wells += depth[c]
                else:
                    depth[c] = 0
    return (style + W_LANDING * landing + W_ERODED * cleared * eroded + W_ROW_TRANSITIONS * row_t
            + W_COL_TRANSITIONS * col_t + W_HOLES * holes + W_WELLS * wells)


def placements(board, kind, y0=1):
    out = []
    for rot in range(4):
        for x, shape in MASKS[kind, rot]:
            result = place(board, shape, y0) or place(board, shape, 0)
            if result is None:
                continue
            new, cleared, eroded, y = result
            out.append((evaluate(new, cleared, eroded, y, shape), rot, x, new))
    return out


def best_plan(board, first, second):
    """Best (score, rot, x) for ``first`` given ``second`` comes next."""
    firsts = sorted(placements(board, first), key=lambda p: p[0], reverse=True)[:BEAM]
    best = None
    for score, rot, x, new in firsts:
        follow = max((p[0] for p in placements(new, second)), default=-1e9)
        total = score + follow
        if best is None or total > best[0]:
            best = (total, rot, x)
    return best


class Bot:
    def __init__(self):
        self._piece = None
        self._plan = None
        self._wait = 0
        self._stuck = 0

    def _decide(self, game):
        board = board_of(game.field)
        upcoming = game.next
        options = []
        plan = best_plan(board, game.piece.kind, upcoming[0])
        if plan:
            options.append((plan[0], False, plan[1], plan[2]))
        if not game.hold_used:
            swap = game.hold or upcoming[0]
            after = upcoming[0] if game.hold else upcoming[1]
            if swap != game.piece.kind:
                plan = best_plan(board, swap, after)
                if plan:
                    options.append((plan[0], True, plan[1], plan[2]))
        return max(options) if options else None

    def update(self, game):
        """Advances the bot one tick: at most one action every ACTION_TICKS."""
        if game.over or game.piece is None:
            return
        if game.piece is not self._piece:
            self._piece = game.piece
            self._plan = self._decide(game)
            self._wait = THINK_TICKS
            self._stuck = 0
        if self._wait > 0:
            self._wait -= 1
            return
        self._wait = ACTION_TICKS
        if self._plan is None or self._stuck > 2:
            game.hard_drop()
            return
        _, use_hold, rot, x = self._plan
        p = game.piece
        if use_hold:
            game.hold_piece()
        elif p.rot != rot:
            turn = 1 if (rot - p.rot) % 4 <= 2 else -1
            if not game.rotate(turn):
                self._stuck += 1
        elif p.x != x:
            if not game.move(1 if x > p.x else -1):
                self._stuck += 1
        else:
            game.hard_drop()
