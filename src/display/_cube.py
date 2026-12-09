"""Rubik's cube model and a layer-by-layer solver, the way a person learns it.

The model: each sticker is [cubie position, outward normal, colour face] on
integer coordinates, and a turn rotates the stickers of one layer.

The solver: cross on D, then the D corners, the middle edges, and the U
layer in four looks: orient edges, orient corners (Sune), place corners
(A-perm), place edges (U-perm). Each step is a short search over moves or
algorithms, so the solve is real and its length depends on the scramble
(typically 75-165 moves). Search state is a tuple of 54 face letters, one per
sticker slot; a move is a permutation applied with one itemgetter call.
"""

from collections import deque, namedtuple
from operator import itemgetter

SCRAMBLE_LEN = 20

FACES = {
    "U": (0, 1, 0), "D": (0, -1, 0),
    "R": (1, 0, 0), "L": (-1, 0, 0),
    "F": (0, 0, 1), "B": (0, 0, -1),
}
FACE_OF = {n: f for f, n in FACES.items()}
Move = namedtuple("Move", "face turns")  # turns: 1 clockwise, -1 anticlockwise, 2 half


def notation(move):
    return move.face + {1: "", -1: "'", 2: "2"}[move.turns]


def _axis(face):
    return next(i for i, v in enumerate(FACES[face]) if v)


def scramble(rng, length=SCRAMBLE_LEN):
    """Random-move scramble with no redundant moves (no R R, no R L R)."""
    moves = []
    while len(moves) < length:
        face = rng.choice("UDRLFB")
        if moves and face == moves[-1].face:
            continue
        if (len(moves) >= 2 and _axis(face) == _axis(moves[-1].face) == _axis(moves[-2].face)):
            continue
        moves.append(Move(face, rng.choice((1, -1, 2))))
    return moves


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _quarter(v, n):
    """v turned +90 degrees (right hand) about unit axis n, in integers."""
    c = (n[1] * v[2] - n[2] * v[1], n[2] * v[0] - n[0] * v[2], n[0] * v[1] - n[1] * v[0])
    d = _dot(n, v)
    return (c[0] + n[0] * d, c[1] + n[1] * d, c[2] + n[2] * d)


class Cube:
    """Sticker state: each sticker is [cubie position, outward normal, colour face]."""

    def __init__(self):
        self.stickers = []
        for face, n in FACES.items():
            for a in (-1, 0, 1):
                for b in (-1, 0, 1):
                    u, v = _plane_axes(n)
                    pos = tuple(n[i] + a * u[i] + b * v[i] for i in range(3))
                    self.stickers.append([pos, n, face])

    def apply(self, move):
        n = FACES[move.face]
        quarters = -move.turns % 4  # clockwise seen from outside is -90 degrees
        for s in self.stickers:
            if _dot(s[0], n) == 1:
                for _ in range(quarters):
                    s[0], s[1] = _quarter(s[0], n), _quarter(s[1], n)

    def apply_all(self, moves):
        for m in moves:
            self.apply(m)

    def solved(self):
        return all(FACE_OF[n] == face for _, n, face in self.stickers)

    def state(self):
        return tuple(sorted((p, n, f) for p, n, f in self.stickers))


def _plane_axes(n):
    """Two unit axes spanning the plane perpendicular to axis-aligned n."""
    i = next(k for k, v in enumerate(n) if v)
    u, v = [0, 0, 0], [0, 0, 0]
    u[(i + 1) % 3] = 1
    v[(i + 2) % 3] = 1
    return tuple(u), tuple(v)



# ---------------------------------------------------------------------------
# Solver
# ---------------------------------------------------------------------------

ALL_MOVES = [Move(f, t) for f in "UDRLFB" for t in (1, -1, 2)]
SLOTS = [(p, n) for p, n, _ in Cube().stickers]
INDEX = {slot: i for i, slot in enumerate(SLOTS)}
HOME = tuple(FACE_OF[n] for _, n in SLOTS)


def _permutation(move):
    cube = Cube()
    for i, s in enumerate(cube.stickers):
        s[2] = i
    cube.apply(move)
    perm = [0] * 54
    for p, n, i in cube.stickers:
        perm[INDEX[(p, n)]] = i
    return tuple(perm)


PERM = {m: _permutation(m) for m in ALL_MOVES}
GET = {m: itemgetter(*p) for m, p in PERM.items()}
WHERE = {m: tuple(p.index(i) for i in range(54)) for m, p in PERM.items()}


def facelets(cube):
    colour = {(p, n): f for p, n, f in cube.stickers}
    return tuple(colour[slot] for slot in SLOTS)


def apply(state, moves):
    for m in moves:
        state = GET[m](state)
    return state


def parse(text):
    out = []
    for tok in text.split():
        turns = {"'": -1, "2": 2}.get(tok[1:], 1)
        out.append(Move(tok[0], turns))
    return out


def simplify(moves):
    """Merge neighbouring turns of the same face (R R -> R2, R R' -> nothing)."""
    out = []
    for m in moves:
        if out and out[-1].face == m.face:
            q = (out.pop().turns + m.turns) % 4
            if q:
                out.append(Move(m.face, {1: 1, 2: 2, 3: -1}[q]))
        else:
            out.append(m)
    return out


# ---------------------------------------------------------------------------
# Pieces: a piece is named by the faces of its home position, e.g. "DFR".
# ---------------------------------------------------------------------------

def _pieces():
    by_pos = {}
    for i, (p, n) in enumerate(SLOTS):
        by_pos.setdefault(p, []).append(i)
    pieces = {}
    for p, idx in by_pos.items():
        if len(idx) > 1:
            key = frozenset(FACE_OF[SLOTS[i][1]] for i in idx)
            pieces[key] = tuple(idx)
    return pieces


PIECES = _pieces()


def P(name):
    return frozenset(name)


def solved(state, names):
    return all(state[i] == HOME[i] for n in names for i in PIECES[n])


def locate(state, name):
    """Home name of the position where piece `name` currently sits."""
    want = sorted(name)
    for pos, idx in PIECES.items():
        if len(idx) == len(want) and sorted(state[i] for i in idx) == want:
            return pos
    raise ValueError(name)


# ---------------------------------------------------------------------------
# Search helpers
# ---------------------------------------------------------------------------

def _edge_table(name):
    """Moves needed to bring edge `name` home on its own, by sticker positions."""
    idx = PIECES[name]
    start = idx
    dist = {start: 0}
    q = deque([start])
    while q:
        cur = q.popleft()
        for m in ALL_MOVES:
            w = WHERE[m]
            nxt = tuple(w[i] for i in cur)
            if nxt not in dist:
                dist[nxt] = dist[cur] + 1
                q.append(nxt)
    return dist


CROSS = [P("DF"), P("DR"), P("DB"), P("DL")]
EDGE_DIST = {n: _edge_table(n) for n in CROSS}
OPPOSITE = {"U": "D", "D": "U", "R": "L", "L": "R", "F": "B", "B": "F"}


def _cross_edge(state, done, target):
    """IDA* for one more cross edge, keeping the ones already placed."""
    names = done + [target]
    track = {n: tuple(PIECES[n].index(i) for i in PIECES[n]) for n in names}
    # Where each tracked piece's stickers are now, in home sticker order.
    pos = []
    for n in names:
        colours = [HOME[i] for i in PIECES[n]]
        loc = PIECES[locate(state, n)]
        pos.append(tuple(next(j for j in loc if state[j] == c) for c in colours))
    del track
    tables = [EDGE_DIST[n] for n in names]

    def h(ps):
        return max(t[p] for t, p in zip(tables, ps))

    path = []

    def dfs(ps, g, bound, last):
        f = g + h(ps)
        if f > bound:
            return f
        if f == g:
            return True
        best = 99
        for m in ALL_MOVES:
            if last and (m.face == last or (OPPOSITE[m.face] == last and m.face < last)):
                continue
            w = WHERE[m]
            path.append(m)
            r = dfs(tuple(tuple(w[i] for i in p) for p in ps), g + 1, bound, m.face)
            if r is True:
                return True
            path.pop()
            best = min(best, r)
        return best

    bound = h(tuple(pos))
    while True:
        r = dfs(tuple(pos), 0, bound, None)
        if r is True:
            return list(path)
        bound = r


def _macro_search(state, macros, goal, depth):
    """Shortest list of macros (move lists) after which goal(state) holds."""
    if goal(state):
        return []
    frontier = [(state, [], None)]
    for _ in range(depth):
        nxt = []
        for s, seq, last in frontier:
            for k, mac in enumerate(macros):
                if last is not None and mac[0].face == "U" and len(mac) == 1 and \
                        len(macros[last]) == 1 and macros[last][0].face == "U":
                    continue
                s2 = apply(s, mac)
                if goal(s2):
                    return [m for x in seq + [k] for m in macros[x]]
                nxt.append((s2, seq + [k], k))
        frontier = nxt
    raise RuntimeError("no macro sequence found")


U_TURNS = [[Move("U", 1)], [Move("U", -1)], [Move("U", 2)]]
AROUND = "FRBL"                     # side faces, clockwise seen from above


def _right(x):
    return AROUND[(AROUND.index(x) + 1) % 4]


def _left(x):
    return AROUND[(AROUND.index(x) - 1) % 4]


# ---------------------------------------------------------------------------
# Stages
# ---------------------------------------------------------------------------

D_CORNERS = [P("DFR"), P("DRB"), P("DBL"), P("DLF")]
MIDDLE = [P("FR"), P("RB"), P("BL"), P("LF")]
U_EDGES = [P("UF"), P("UR"), P("UB"), P("UL")]
U_CORNERS = [P("UFR"), P("URB"), P("UBL"), P("ULF")]


def _corner_faces(name):
    """(right face, front face) of a D corner seen from its slot's front."""
    sides = [f for f in AROUND if f in name]
    a, b = sides
    return (b, a) if _right(a) == b else (a, b)


def _corner_algs():
    """Per D slot: pop out / insert from above, right-hand, left-hand and the long one."""
    algs = []
    for name in D_CORNERS:
        r, f = _corner_faces(name)
        algs.append(parse(f"{r} U {r}'"))
        algs.append(parse(f"{f}' U' {f}"))
        algs.append(parse(f"{r} U2 {r}' U' {r} U {r}'"))
    return algs


CORNER_ALGS = _corner_algs()


def _inserts():
    algs = []
    for x in AROUND:
        r, l = _right(x), _left(x)
        algs.append(parse(f"U {r} U' {r}' U' {x}' U {x}"))
        algs.append(parse(f"U' {l}' U {l} U {x} U' {x}'"))
    return algs


INSERTS = _inserts()


EO_ALG = parse("F R U R' U' F'")
SUNES = [parse("R U R' U R U2 R'"), parse("R U2 R' U' R U' R'")]
A_PERMS = [parse("R' F R' B2 R F' R' B2 R2"), parse("R2 B2 R F R' B2 R F' R")]
U_PERMS = [parse("R U' R U R U R U' R' U' R2"), parse("R2 U R U R' U' R' U' R' U R'")]
F2L = CROSS + D_CORNERS + MIDDLE
AUF = [[]] + U_TURNS


def _corners_placed(state):
    """U corners are in the right places relative to each other (any U turn)."""
    return any(all(locate(apply(state, u), c) == c for c in U_CORNERS) for u in AUF)


def stages(state):
    """[(label, moves)] that solve `state`, in the order a person would."""
    plan = []

    moves, done = [], []
    for target in CROSS:
        step = _cross_edge(state, done, target)
        state = apply(state, step)
        moves += step
        done.append(target)
    plan.append(("CROSS", moves))

    moves, done = [], list(CROSS)
    for target in D_CORNERS:
        need = done + [target]
        step = _macro_search(state, U_TURNS + CORNER_ALGS, lambda s, n=need: solved(s, n), 4)
        state = apply(state, step)
        moves += step
        done = need
    plan.append(("CORNERS", moves))

    moves, done = [], CROSS + D_CORNERS
    for target in MIDDLE:
        need = done + [target]
        step = _macro_search(state, U_TURNS + INSERTS, lambda s, n=need: solved(s, n), 3)
        state = apply(state, step)
        moves += step
        done = need
    plan.append(("MIDDLE", moves))

    def oriented(s):
        return solved(s, F2L) and all(s[i] == "U" for n in U_EDGES for i in PIECES[n] if HOME[i] == "U")

    step = _macro_search(state, U_TURNS + [EO_ALG], oriented, 6)
    state = apply(state, step)
    plan.append(("TOP CROSS", step))

    def top_face(s):
        return solved(s, F2L) and all(s[i] == "U" for i in range(54) if HOME[i] == "U")

    step = _macro_search(state, U_TURNS + SUNES, top_face, 6)
    state = apply(state, step)
    plan.append(("TOP FACE", step))

    step = _macro_search(state, U_TURNS + A_PERMS, lambda s: top_face(s) and _corners_placed(s), 4)
    state = apply(state, step)
    plan.append(("SWAP", step))

    step = _macro_search(state, U_TURNS + U_PERMS, lambda s: s == HOME, 4)
    state = apply(state, step)
    plan.append(("FINISH", step))

    assert state == HOME, "solver left the cube unsolved"
    return [(label, simplify(m)) for label, m in plan]


def solve(cube):
    return stages(facelets(cube))


