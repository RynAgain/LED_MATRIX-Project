"""Downtown Austin map: road graph, lanes, routing and a spatial index.

Coordinates are metres: x east, y north, origin at the Texas State Capitol.
Map data (c) OpenStreetMap contributors, ODbL 1.0 (see scripts/build_austin_map.py).
Signal inventory and traffic counts: City of Austin Open Data.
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
U_TURN = math.radians(150)
RIGHT_TURN_COST = 3.0
SIGNAL_COST = 6.0
SIGNAL_CLUSTER = 32.0
CITY_MATCH = 45.0
BEACON_SNAP = 12.0
CROSSING_SNAP = 6.0
JUNCTION_SNAP = 3.0
TURN_LEFT, TURN_THROUGH, TURN_RIGHT = 1, 2, 4
EDGE_SIDEWALK, EDGE_LIT, EDGE_CYCLE = 1, 2, 4

# Timing model. "Lights turn green in succession about every 7 or 8 seconds
# downtown" with a "25 second time window" (City of Austin, Traffic
# Synchronization in Austin, 2004); downtown blocks are ~108 m apart, so the
# green wave travels at about 108 / 7.5 m/s. The cycle length and splits are
# modelled, not published per signal.
CYCLE = 60.0
YELLOW = 3.5
ALL_RED = 1.0
MIN_GREEN = 14.0
LPI = 4.0
PROGRESSION_SPEED = 108.0 / 7.5
PHB_PERIOD = 80.0
PHB_YELLOW, PHB_RED = 4.0, 16.0
CLASS_WEIGHT = {"motorway": 1.6, "trunk": 1.5, "primary": 1.3, "secondary": 1.15, "tertiary": 1.0}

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
    __slots__ = ("id", "x", "y", "signal", "stop", "outs", "ins", "controller", "beacon")

    def __init__(self, nid, x, y, flag):
        self.id, self.x, self.y = nid, x, y
        self.signal = flag == 1
        self.stop = flag == 2
        self.outs, self.ins = [], []
        self.controller = None
        self.beacon = False


class Edge:
    """One travel direction of a road between two graph nodes."""

    __slots__ = ("id", "a", "b", "pts", "cum", "length", "lanes", "speed", "name", "cls",
                 "two_way", "twin", "start_heading", "end_heading", "turns", "bus", "flags")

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
        self.turns = None
        self.bus = ()
        self.flags = EDGE_SIDEWALK
        self.start_heading = math.atan2(pts[1][1] - pts[0][1], pts[1][0] - pts[0][0])
        self.end_heading = math.atan2(pts[-1][1] - pts[-2][1], pts[-1][0] - pts[-2][0])

    def allows(self, lane, turn):
        """Whether *lane* may make *turn* (TURN_LEFT/THROUGH/RIGHT) per OSM turn:lanes."""
        if self.turns is None:
            return True
        return bool(self.turns[max(0, min(self.lanes - 1, int(lane)))] & turn)

    def general_lanes(self):
        """Lanes open to cars (bus lanes excluded unless every lane is one)."""
        lanes = [k for k in range(self.lanes) if k not in self.bus]
        return lanes or list(range(self.lanes))

    def lane_offset(self, lane):
        """Metres to the right of the centreline for *lane* (0 = leftmost)."""
        if self.two_way:
            return (lane + 0.5) * LANE_WIDTH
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


class Controller:
    """One signalised intersection: a fixed-time two-phase plan, or a pedestrian hybrid beacon."""

    __slots__ = ("id", "axis", "members", "cycle", "split", "offset", "lpi", "phb", "zone", "x", "y")

    def __init__(self, cid, axis, members):
        self.id, self.axis, self.members = cid, axis, members
        self.x = sum(n.x for n in members) / len(members)
        self.y = sum(n.y for n in members) / len(members)
        self.cycle, self.offset = CYCLE, 0.0
        self.split = (CYCLE - 2 * (YELLOW + ALL_RED)) / 2
        self.lpi, self.phb, self.zone = False, False, ""

    def group(self, heading):
        d = abs(angle_diff(heading % math.pi, self.axis))
        return 0 if min(d, math.pi - d) < math.pi / 4 else 1

    def window(self, group):
        """(start, green) of *group*'s vehicle green; each green follows its walk-only lead."""
        lead = self.lead()
        if group == 0:
            return lead, self.split
        start = lead + self.split + YELLOW + ALL_RED + lead
        return start, self.cycle - start - YELLOW - ALL_RED

    def state(self, group, t):
        if self.phb:
            local = (t + self.offset) % PHB_PERIOD
            if local < PHB_YELLOW:
                return "yellow"
            return "red" if local < PHB_YELLOW + PHB_RED else "green"
        start, green = self.window(group)
        local = (t + self.offset - start) % self.cycle
        if local < green:
            return "green"
        return "yellow" if local < green + YELLOW else "red"

    def lead(self):
        """Leading pedestrian interval: walkers start before the parallel cars get green."""
        return LPI if self.lpi else 0.0

    def walk(self, road_group, t):
        """Whether people may cross roads of *road_group* (they walk with the other phase)."""
        if self.phb:
            local = (t + self.offset) % PHB_PERIOD
            return PHB_YELLOW + 1.0 <= local < PHB_YELLOW + PHB_RED - 4.0
        start, green = self.window(1 - road_group)
        lead = self.lead()
        local = (t + self.offset - start + lead) % self.cycle
        return local < max(lead + 5.0, lead + green * 0.5)

    def green_at(self, group, t):
        """Shift the offset so *group* turns green at time *t*."""
        if self.phb:
            return
        start, _green = self.window(group)
        self.offset = (start - t) % self.cycle


class Crosswalk:
    """A real OSM crossing on a drivable road; people walk across *edge* at *s*."""

    __slots__ = ("x", "y", "heading", "kind", "edge", "s", "width", "controller")

    def __init__(self, x, y, heading, kind, edge, s, width, controller):
        self.x, self.y, self.heading, self.kind = x, y, heading, kind
        self.edge, self.s, self.width, self.controller = edge, s, width, controller


def _ring(flat, q):
    return [(flat[i] / q, flat[i + 1] / q) for i in range(0, len(flat), 2)]


def _junction_inset(e, s):
    """Signed shift along *e* moving a crossing tagged on a junction node out of the cross street."""
    at_start = s < e.length / 2
    gap = s if at_start else e.length - s
    if gap > JUNCTION_SNAP:
        return 0.0
    node = e.a if at_start else e.b
    h = e.sample(s)[2]
    cross = 0.0
    for o in node.outs + node.ins:
        if o is e or o is e.twin:
            continue
        if abs(math.sin(o.sample(0 if o.a is node else o.length)[2] - h)) < 0.5:
            continue
        cross = max(cross, (o.lanes + (o.twin.lanes if o.twin is not None else 0)) * LANE_WIDTH)
    if not cross:
        return 0.0
    want = min(cross / 2 + 2.0, e.length / 2)
    shift = max(0.0, want - gap)
    return shift if at_start else -shift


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
        extras = data.get("edge_extra") or [None] * len(data["edges"])
        for (a, b, cls, fwd, back, speed, name, mid), extra in zip(data["edges"], extras):
            pa, pb = self.nodes[a], self.nodes[b]
            pts = [(pa.x, pa.y)] + _ring(mid, q) + [(pb.x, pb.y)]
            pts = [p for i, p in enumerate(pts) if i == 0 or math.dist(p, pts[i - 1]) > 0.05]
            if len(pts) < 2:
                continue
            two_way = back > 0
            fwd_edge = self._add_edge(a, b, pts, fwd, speed, names[name], classes[cls], two_way)
            pair = [fwd_edge]
            if two_way:
                back_edge = self._add_edge(b, a, pts[::-1], back, speed, names[name], classes[cls], True)
                fwd_edge.twin, back_edge.twin = back_edge, fwd_edge
                pair.append(back_edge)
            if extra:
                for edge, turns, bus in zip(pair, extra[1:3], extra[3:5]):
                    edge.flags = extra[0]
                    if len(turns) == edge.lanes:
                        edge.turns = tuple(int(c) for c in turns)
                    edge.bus = tuple(k for k, c in enumerate(bus) if c == "1") if len(bus) == edge.lanes else ()
            self.roads.append((pts, (fwd + back) * LANE_WIDTH + 1.0, two_way, classes[cls], fwd_edge))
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
        self.lamps = _ring(data.get("lamps", []), q)
        self.trees = _ring(data.get("trees", []), q)
        self.bus_stops = _ring(data.get("bus_stops", []), q)
        self.profile = data.get("traffic_profile")
        self.max_speed = max(e.speed for e in self.edges) if self.edges else 1.0
        city = data.get("city_signals", [])
        self._add_beacons(city, q)
        self._cluster_signals()
        self._index()
        self._match_city(city, data.get("zones", []), q)
        self._time_signals()
        self.crosswalks = self._crosswalks(data.get("crossings", []), q)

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
            self.controllers.append(Controller(len(self.controllers), axis or 0.0, members))

    def _add_beacons(self, rows, q):
        """OSM maps pedestrian hybrid beacons as plain crossings; the City inventory knows them."""
        for x, y, _zone, _lpi, phb in rows:
            if not phb or not self.nodes:
                continue
            node = self.nearest_node(x / q, y / q)
            if not node.signal and math.dist((node.x, node.y), (x / q, y / q)) < BEACON_SNAP:
                node.signal = node.beacon = True
                node.stop = False

    def _match_city(self, rows, zones, q):
        """Tag controllers with the City of Austin record for the same intersection."""
        for x, y, zone, lpi, phb in rows:
            x, y = x / q, y / q
            best = min(self.controllers, key=lambda c: (c.x - x) ** 2 + (c.y - y) ** 2, default=None)
            if best is not None and math.dist((best.x, best.y), (x, y)) < CITY_MATCH:
                best.zone = zones[zone] if zone < len(zones) else ""
                best.lpi = bool(lpi) and not phb
        for c in self.controllers:
            c.phb = any(n.beacon for n in c.members)

    def _time_signals(self):
        """Busier approaches get the longer green; offsets form a green wave along each axis."""
        for c in self.controllers:
            weight = [0.0, 0.0]
            for n in c.members:
                for e in n.ins:
                    if e.a.controller == c.id:
                        continue
                    g = c.group(e.end_heading)
                    weight[g] = max(weight[g], e.lanes * CLASS_WEIGHT.get(e.cls.replace("_link", ""), 0.8))
            green = c.cycle - 2 * (YELLOW + ALL_RED + c.lead())
            share = weight[0] / (weight[0] + weight[1]) if weight[0] + weight[1] else 0.5
            c.split = min(green - MIN_GREEN, max(MIN_GREEN, green * share))
            along = c.x * math.cos(c.axis) + c.y * math.sin(c.axis)
            c.offset = (-along / PROGRESSION_SPEED) % c.cycle
            if c.phb:
                c.offset = (c.id * 37.0) % PHB_PERIOD
        self.base_offsets = [c.offset for c in self.controllers]

    def reset_timing(self):
        """Undo green_wave retiming: the cached world is shared by every drive."""
        for c, offset in zip(self.controllers, self.base_offsets):
            c.offset = offset

    def _crosswalks(self, rows, q):
        out = []
        for x, y, kind, deg in rows:
            x, y = x / q, y / q
            best = None
            for e in self.edge_grid.query(x, y, CROSSING_SNAP):
                if e.two_way and e.twin is not None and e.id > e.twin.id:
                    continue
                s, d = _project(e, x, y)
                if d < CROSSING_SNAP and (best is None or d < best[2]):
                    best = (e, s, d)
            if best is None:
                continue
            e, s, _d = best
            h = e.sample(s)[2]
            inset = _junction_inset(e, s)
            if inset:
                x, y = x + math.cos(h) * inset, y + math.sin(h) * inset
                s += inset
            width = (e.lanes + (e.twin.lanes if e.twin is not None else 0)) * LANE_WIDTH + 1.0
            near = [n for n in self.signal_grid.query(x, y, SIGNAL_CLUSTER) if math.dist((n.x, n.y), (x, y)) < SIGNAL_CLUSTER]
            ctrl = self.controllers[near[0].controller] if kind == 1 and near else None
            out.append(Crosswalk(x, y, e.sample(s)[2], kind, e, s, width, ctrl))
        return out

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
        for pts, width, two_way, cls, _edge in self.roads:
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
        c = self.controllers[node.controller]
        return c.state(c.group(heading), t)

    def green_wave(self, path, t, speed, skip_near=None, keep=150.0):
        """Retime controllers along *path* so a car at *speed* meets green (a coordinated corridor).

        Controllers within *keep* metres of *skip_near* keep their timing so no visible light jumps.
        """
        dist = 0.0
        seen = set()
        for e in path:
            dist += e.length
            node = e.b
            if node.controller is None or node.controller in seen or e.a.controller == node.controller:
                continue
            seen.add(node.controller)
            c = self.controllers[node.controller]
            if skip_near is not None and math.dist((c.x, c.y), skip_near) < keep:
                continue
            c.green_at(c.group(e.end_heading), t + dist / speed - 2.0)

    def turn_cost(self, inc, out):
        d = angle_diff(out.start_heading, inc.end_heading)
        cost = 0.0
        if d > math.radians(35):
            cost += LEFT_TURN_COST
        elif d < -math.radians(35):
            cost += RIGHT_TURN_COST
        if out.a.signal:
            cost += SIGNAL_COST * 0.5
        if out.bus and len(out.bus) == out.lanes:
            cost += SIGNAL_COST
        return cost

    def successors(self, edge):
        return successors(edge)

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


@lru_cache(maxsize=16384)
def successors(edge):
    """Edges a car may take after *edge*; U-turns only where nothing else leads on."""
    outs = tuple(e for e in edge.b.outs if e is not edge.twin)
    ahead = tuple(e for e in outs if abs(angle_diff(e.start_heading, edge.end_heading)) < U_TURN)
    return ahead or outs or tuple(edge.b.outs)


def _project(edge, x, y):
    """(s, distance) of the closest point on *edge* to (x, y)."""
    best = (0.0, math.inf)
    for i in range(len(edge.pts) - 1):
        (ax, ay), (bx, by) = edge.pts[i], edge.pts[i + 1]
        dx, dy = bx - ax, by - ay
        seg = dx * dx + dy * dy
        u = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / seg)) if seg else 0.0
        d = math.hypot(ax + dx * u - x, ay + dy * u - y)
        if d < best[1]:
            best = (edge.cum[i] + u * math.sqrt(seg), d)
    return best


def traffic_level(world, hour, weekend=False):
    """0-1 traffic volume for *hour* from the City radar counts (flat 0.7 without data)."""
    profile = world.profile
    if not profile:
        return 0.7
    values = profile["weekend" if weekend else "weekday"]
    h0 = int(hour) % 24
    k = hour - int(hour)
    return values[h0] + (values[(h0 + 1) % 24] - values[h0]) * k


@lru_cache(maxsize=2)
def load(path=DATA_PATH):
    with gzip.open(path, "rt") as fh:
        return World(json.load(fh))
