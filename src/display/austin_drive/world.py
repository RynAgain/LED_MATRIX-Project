"""Downtown Austin map: road graph, lanes, routing and a spatial index.

Coordinates are metres: x east, y north, origin at the Texas State Capitol.
Map data (c) OpenStreetMap contributors, ODbL 1.0 (see scripts/build_austin_map.py).
"""

import gzip
import heapq
import json
import math
import os
from functools import lru_cache

DATA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "downtown.json.gz")
LANE_WIDTH = 3.3
CELL = 64.0
MPH = 0.44704
LEFT_TURN_COST = 8.0
RIGHT_TURN_COST = 3.0
SIGNAL_COST = 6.0
SIGNAL_CLUSTER = 32.0

_ABBREVIATIONS = [
    (" AVENUE", " AVE"), (" STREET", " ST"), (" BOULEVARD", " BLVD"), (" DRIVE", " DR"),
    (" ROAD", " RD"), (" LANE", " LN"), (" PLACE", " PL"), ("EAST ", "E "), ("WEST ", "W "),
    ("NORTH ", "N "), ("SOUTH ", "S "), ("INTERSTATE 35", "I-35"), ("CESAR CHAVEZ", "CHAVEZ"),
    ("MARTIN LUTHER KING JR", "MLK"), ("PURPLE HEART TRAIL", "I-35"), (" TRAIL", " TRL"), (" FRONTAGE RD", " FRTG"), ("SERVICE ROAD", "SVC RD"),
]
_TINY_CHARS = set(" !+-.0123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ")


def short_name(name):
    for long, short in _ABBREVIATIONS:
        name = name.replace(long, short)
    return "".join(c for c in name if c in _TINY_CHARS).strip()


def angle_diff(a, b):
    """Signed smallest difference a - b in (-pi, pi]."""
    d = (a - b) % (2 * math.pi)
    return d - 2 * math.pi if d > math.pi else d


class Node:
    __slots__ = ("id", "x", "y", "signal", "stop", "outs", "ins", "controller")

    def __init__(self, nid, x, y, flag):
        self.id, self.x, self.y = nid, x, y
        self.signal = flag == 1
        self.stop = flag == 2
        self.outs, self.ins = [], []
        self.controller = None


class Edge:
    """One travel direction of a road between two graph nodes."""

    __slots__ = ("id", "a", "b", "pts", "cum", "length", "lanes", "speed", "name", "cls",
                 "two_way", "twin", "start_heading", "end_heading")

    def __init__(self, eid, a, b, pts, lanes, speed, name, cls, two_way):
        self.id, self.a, self.b = eid, a, b
        self.pts = pts
        self.cum = [0.0]
        for p, q in zip(pts, pts[1:]):
            self.cum.append(self.cum[-1] + math.dist(p, q))
        self.length = self.cum[-1]
        self.lanes, self.speed, self.name, self.cls = lanes, speed, name, cls
        self.two_way = two_way
        self.twin = None
        self.start_heading = math.atan2(pts[1][1] - pts[0][1], pts[1][0] - pts[0][0])
        self.end_heading = math.atan2(pts[-1][1] - pts[-2][1], pts[-1][0] - pts[-2][0])

    def lane_offset(self, lane):
        """Metres to the right of the centreline for *lane* (0 = leftmost)."""
        if self.two_way:
            return (self.lanes - lane - 0.5) * LANE_WIDTH
        return (lane - (self.lanes - 1) / 2) * LANE_WIDTH

    def sample(self, s):
        """(x, y, heading) on the centreline at distance *s*."""
        s = max(0.0, min(self.length, s))
        lo, hi = 0, len(self.cum) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if self.cum[mid] <= s:
                lo = mid
            else:
                hi = mid
        p, q = self.pts[lo], self.pts[hi]
        seg = self.cum[hi] - self.cum[lo]
        f = (s - self.cum[lo]) / seg if seg else 0.0
        return p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f, math.atan2(q[1] - p[1], q[0] - p[0])


class Building:
    __slots__ = ("kind", "base", "height", "ring", "cx", "cy", "radius", "seed")

    def __init__(self, kind, base, height, ring, seed):
        self.kind, self.base, self.height, self.ring = kind, base, height, ring
        self.cx = sum(p[0] for p in ring) / len(ring)
        self.cy = sum(p[1] for p in ring) / len(ring)
        self.radius = max(math.dist((self.cx, self.cy), p) for p in ring)
        self.seed = seed


class Grid:
    def __init__(self, cell=CELL):
        self.cell = cell
        self.cells = {}

    def add(self, item, x0, y0, x1, y1):
        c = self.cell
        for i in range(int(x0 // c), int(x1 // c) + 1):
            for j in range(int(y0 // c), int(y1 // c) + 1):
                self.cells.setdefault((i, j), []).append(item)

    def query(self, x, y, radius):
        c = self.cell
        seen, out = set(), []
        for i in range(int((x - radius) // c), int((x + radius) // c) + 1):
            for j in range(int((y - radius) // c), int((y + radius) // c) + 1):
                for item in self.cells.get((i, j), ()):
                    if id(item) not in seen:
                        seen.add(id(item))
                        out.append(item)
        return out


def _ring(flat, q):
    return [(flat[i] / q, flat[i + 1] / q) for i in range(0, len(flat), 2)]


def _bbox(pts, pad=0.0):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad


def _offset_polyline(pts, offset):
    out = []
    n = len(pts)
    for i in range(n):
        if i == 0:
            dx, dy = pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]
        elif i == n - 1:
            dx, dy = pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1]
        else:
            dx, dy = pts[i + 1][0] - pts[i - 1][0], pts[i + 1][1] - pts[i - 1][1]
        norm = math.hypot(dx, dy) or 1.0
        out.append((pts[i][0] + dy / norm * offset, pts[i][1] - dx / norm * offset))
    return out


class World:
    def __init__(self, data):
        q = data["quant"]
        self.attribution = data["attribution"]
        x0, y0, x1, y1 = (v / q for v in data["bounds"])
        self.bounds = (x0, y0, x1, y1)
        names = [short_name(n) for n in data["names"]]
        classes = data["classes"]
        self.nodes = [Node(i, x / q, y / q, flag) for i, (x, y, flag) in enumerate(data["nodes"])]
        self.edges = []
        self.roads = []
        for a, b, cls, fwd, back, speed, name, mid in data["edges"]:
            pa, pb = self.nodes[a], self.nodes[b]
            pts = [(pa.x, pa.y)] + _ring(mid, q) + [(pb.x, pb.y)]
            pts = [p for i, p in enumerate(pts) if i == 0 or math.dist(p, pts[i - 1]) > 0.05]
            if len(pts) < 2:
                continue
            two_way = back > 0
            fwd_edge = self._add_edge(a, b, pts, fwd, speed, names[name], classes[cls], two_way)
            if two_way:
                back_edge = self._add_edge(b, a, pts[::-1], back, speed, names[name], classes[cls], True)
                fwd_edge.twin, back_edge.twin = back_edge, fwd_edge
            self.roads.append((pts, (fwd + back) * LANE_WIDTH + 1.0, two_way, classes[cls]))
        # OSM height and min_height are both measured from the ground.
        self.buildings = [Building(k, base, max(0.5, top - base), _ring(r, q), i)
                          for i, (k, base, top, r) in enumerate(data["buildings"])]
        self.water = [_ring(r, q) for r in data["water"]]
        self.islands = [_ring(r, q) for r in data["islands"]]
        self.parks = [_ring(r, q) for r in data["parks"]]
        self.landmarks = []
        for name, x, y in data["landmarks"]:
            node = self.nearest_node(x / q, y / q)
            self.landmarks.append((name, node))
        self.max_speed = max(e.speed for e in self.edges)
        self._cluster_signals()
        self._index()

    def _add_edge(self, a, b, pts, lanes, speed_mph, name, cls, two_way):
        edge = Edge(len(self.edges), self.nodes[a], self.nodes[b], pts, max(1, lanes),
                    speed_mph * MPH, name, cls, two_way)
        self.edges.append(edge)
        self.nodes[a].outs.append(edge)
        self.nodes[b].ins.append(edge)
        return edge

    def _cluster_signals(self):
        """Signals on both sides of a median run as one intersection."""
        self.controllers = []
        for node in self.nodes:
            if not node.signal or node.controller is not None:
                continue
            members, stack = [], [node]
            node.controller = len(self.controllers)
            while stack:
                n = stack.pop()
                members.append(n)
                for other in self.nodes:
                    if other.signal and other.controller is None and math.dist((n.x, n.y), (other.x, other.y)) < SIGNAL_CLUSTER:
                        other.controller = node.controller
                        stack.append(other)
            axis = None
            for n in members:
                for e in n.ins:
                    axis = e.end_heading % math.pi
                    break
                if axis is not None:
                    break
            self.controllers.append((axis or 0.0, members))

    def _index(self):
        self.building_grid = Grid()
        for b in self.buildings:
            self.building_grid.add(b, b.cx - b.radius, b.cy - b.radius, b.cx + b.radius, b.cy + b.radius)
        self.ground_grid = Grid(128.0)
        for kind, polys in (("water", self.water), ("island", self.islands), ("park", self.parks)):
            for ring in polys:
                self.ground_grid.add((kind, ring), *_bbox(ring))
        self.road_grid = Grid()
        self.road_quads = []
        for pts, width, two_way, cls in self.roads:
            left = _offset_polyline(pts, -width / 2)
            right = _offset_polyline(pts, width / 2)
            for i in range(len(pts) - 1):
                quad = (left[i], left[i + 1], right[i + 1], right[i])
                item = (quad, cls, two_way, pts[i], pts[i + 1])
                self.road_quads.append(item)
                self.road_grid.add(item, *_bbox(quad))
        self.edge_grid = Grid()
        for e in self.edges:
            self.edge_grid.add(e, *_bbox(e.pts, 4.0))
        self.signal_grid = Grid()
        for n in self.nodes:
            if n.signal:
                self.signal_grid.add(n, n.x, n.y, n.x, n.y)

    # --- queries ---

    def nearest_node(self, x, y):
        return min(self.nodes, key=lambda n: (n.x - x) ** 2 + (n.y - y) ** 2)

    def signal_state(self, node, heading, t):
        """'green', 'yellow' or 'red' for traffic approaching *node* on *heading*."""
        if node.controller is None:
            return "green"
        axis, _members = self.controllers[node.controller]
        d = abs(angle_diff(heading % math.pi, axis))
        group = 0 if min(d, math.pi - d) < math.pi / 4 else 1
        offset = (node.controller * 7.31) % CYCLE
        phase = (t + offset) % CYCLE
        start = group * HALF
        local = (phase - start) % CYCLE
        if local < GREEN:
            return "green"
        if local < GREEN + YELLOW:
            return "yellow"
        return "red"

    def turn_cost(self, inc, out):
        d = angle_diff(out.start_heading, inc.end_heading)
        cost = 0.0
        if d > math.radians(35):
            cost += LEFT_TURN_COST
        elif d < -math.radians(35):
            cost += RIGHT_TURN_COST
        if out.a.signal:
            cost += SIGNAL_COST * 0.5
        return cost

    def successors(self, edge):
        outs = [e for e in edge.b.outs if e is not edge.twin]
        return outs or list(edge.b.outs)

    def route(self, start_edge, goal_node):
        """Edges after *start_edge* leading to *goal_node* (A* on travel time)."""
        gx, gy = goal_node.x, goal_node.y
        vmax = self.max_speed
        best = {start_edge.id: 0.0}
        parent = {start_edge.id: None}
        heap = [(0.0, 0.0, start_edge.id)]
        while heap:
            _f, g, eid = heapq.heappop(heap)
            edge = self.edges[eid]
            if edge.b is goal_node and eid != start_edge.id:
                path = []
                while eid != start_edge.id:
                    path.append(self.edges[eid])
                    eid = parent[eid]
                return path[::-1]
            if g > best.get(eid, math.inf):
                continue
            for nxt in self.successors(edge):
                cost = g + nxt.length / nxt.speed + self.turn_cost(edge, nxt)
                if cost < best.get(nxt.id, math.inf):
                    best[nxt.id] = cost
                    parent[nxt.id] = eid
                    h = math.dist((nxt.b.x, nxt.b.y), (gx, gy)) / vmax
                    heapq.heappush(heap, (cost + h, cost, nxt.id))
        return None


GREEN, YELLOW, ALL_RED = 12.0, 3.0, 1.0
HALF = GREEN + YELLOW + ALL_RED
CYCLE = 2 * HALF


@lru_cache(maxsize=2)
def load(path=DATA_PATH):
    with gzip.open(path, "rt") as fh:
        return World(json.load(fh))
