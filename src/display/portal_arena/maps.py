"""Arenas: 16 x 14 cells of 4 px, each the same after a half turn so neither side is favoured."""

CELL = 4
COLS, ROWS = 16, 14
TOP = 8

ARENAS = [
    ("PILLARS", [
        "################",
        "#..............#",
        "#..#........#..#",
        "#..#..####..#..#",
        "#..............#",
        "#.....#..#.....#",
        "#.##..#..#..##.#",
        "#.##..#..#..##.#",
        "#.....#..#.....#",
        "#..............#",
        "#..#..####..#..#",
        "#..#........#..#",
        "#..............#",
        "################",
    ]),
    ("CROSS", [
        "################",
        "#......##......#",
        "#..............#",
        "#..##......##..#",
        "#..#........#..#",
        "#......##......#",
        "###...####...###",
        "###...####...###",
        "#......##......#",
        "#..#........#..#",
        "#..##......##..#",
        "#..............#",
        "#......##......#",
        "################",
    ]),
    ("HALLS", [
        "################",
        "#..............#",
        "#.#####..#####.#",
        "#..............#",
        "#......##......#",
        "#.##...##...##.#",
        "#.##........##.#",
        "#.##........##.#",
        "#.##...##...##.#",
        "#......##......#",
        "#..............#",
        "#.#####..#####.#",
        "#..............#",
        "################",
    ]),
    ("BUNKER", [
        "################",
        "#....#....#....#",
        "#....#....#....#",
        "#..............#",
        "#.###......###.#",
        "#......##......#",
        "#...#..##..#...#",
        "#...#..##..#...#",
        "#......##......#",
        "#.###......###.#",
        "#..............#",
        "#....#....#....#",
        "#....#....#....#",
        "################",
    ]),
]

SPAWNS = [(1, 1), (14, 12), (14, 1), (1, 12)]


class Arena:
    def __init__(self, index=0):
        self.index = index % len(ARENAS)
        self.name, rows = ARENAS[self.index]
        self.walls = [[ch == "#" for ch in row] for row in rows]
        self.spawns = [c for c in SPAWNS if not self.walls[c[1]][c[0]]]

    def wall(self, gx, gy):
        return not (0 <= gx < COLS and 0 <= gy < ROWS) or self.walls[gy][gx]

    def wall_at(self, x, y):
        return self.wall(int(x // CELL), int((y - TOP) // CELL))

    @staticmethod
    def cell_of(x, y):
        return int(x // CELL), int((y - TOP) // CELL)

    @staticmethod
    def center(gx, gy):
        return gx * CELL + CELL / 2, TOP + gy * CELL + CELL / 2

    def open_cells(self):
        return [(x, y) for y in range(ROWS) for x in range(COLS) if not self.walls[y][x]]

    def distances(self, start):
        """BFS steps from *start* over open cells (4-neighbour)."""
        dist = {start: 0}
        frontier = [start]
        while frontier:
            nxt = []
            for x, y in frontier:
                for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if c not in dist and not self.wall(*c):
                        dist[c] = dist[(x, y)] + 1
                        nxt.append(c)
            frontier = nxt
        return dist

    def sight(self, x0, y0, x1, y1, step=1.0):
        """True when the straight segment crosses no wall."""
        d = max(abs(x1 - x0), abs(y1 - y0))
        n = max(1, int(d / step))
        for i in range(1, n):
            t = i / n
            if self.wall_at(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t):
                return False
        return True
