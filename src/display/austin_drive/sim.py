"""Traffic on the downtown graph: one planned ego car plus wandering NPC cars."""

import functools
import math
import random

from src.display.austin_drive.world import (TURN_LEFT, TURN_RIGHT, TURN_THROUGH, angle_diff, successors,
                                          traffic_level)

CAR_LENGTH = 4.6
ACCEL = 2.0
BRAKE = 2.5
HEADWAY = 1.2
MIN_GAP = 2.5
STOP_BACK = 3.0
STOP_ZONE = 25.0
CROSSWALK_STOP = 4.0
JUNCTION_EXIT = 6.0
STOP_SIGN_WAIT = 1.2
LOOKAHEAD = 90.0
LANE_CHANGE_RATE = 0.6
LANE_CHANGE_ZONE = 70.0
CORNER = 6.0
TURN = math.radians(35)
NPC_COUNT = 22
NPC_MIN, NPC_MAX = 10, 40
NPC_RADIUS = 230.0
NPC_SPAWN_MIN = 35.0
NPC_HIDDEN = 140.0
NPC_STUCK = 40.0
SPAWN_CLEAR = 14.0
MERGE_ZONE = 12.0
CLAIM_STALL = 1.0
SHORT_EDGE = 60.0
MAX_OFFSET = 20.0
LINK = 30.0
LANE_SPAN = 35.0
WAVE_SPEED = 11.0
WAVE_EVERY = 12.0
BUS_LENGTH = 12.2
BUS_SHARE = 0.08
BUS_STOP_SNAP = 14.0
BUS_DWELL = 8.0
BUS_DOOR = 1.5
SCOOTER_LENGTH = 1.3
SCOOTER_SHARE = 0.08
SCOOTER_SPEED = 6.7
PED_MIN, PED_MAX = 4, 22
PED_RADIUS = 160.0
PED_SPEED = 1.35
PED_KERB = 1.2
PED_GAP = 30.0
CROSS_BACK = 2.5


def turn_speed(inc, out, cap):
    d = abs(angle_diff(out.start_heading, inc.end_heading))
    if d < math.radians(20):
        return cap
    return max(4.5, min(cap, 4.5 + 9.0 * max(0.0, 1.0 - d / (math.pi / 2))))


def turn_kind(inc, out):
    d = angle_diff(out.start_heading, inc.end_heading)
    if d > TURN:
        return TURN_LEFT
    if d < -TURN:
        return TURN_RIGHT
    return TURN_THROUGH


def route_turn(edge, route):
    """Turn made at the end of *edge*, judged against the road past any short junction links.

    Where the road only leads one way there is no choice to make, so no lane to be in.
    """
    out, choice = route[0], len(successors(edge)) > 1
    for nxt in route[1:]:
        if out.length >= LINK:
            break
        choice = choice or len(successors(out)) > 1
        out = nxt
    return turn_kind(edge, out) if choice else TURN_THROUGH


def lane_for(edge, turn, current, bus=False):
    """Lane on *edge* for *turn*, nearest *current*: OSM turn:lanes first, else left/right-most."""
    lanes = [k for k in range(edge.lanes) if edge.allows(k, turn)] or list(range(edge.lanes))
    if not bus:
        general = [k for k in lanes if k not in edge.bus or turn == TURN_RIGHT and k == edge.lanes - 1]
        lanes = general or lanes
    if edge.turns is None:
        if turn == TURN_LEFT:
            return lanes[0]
        if turn == TURN_RIGHT:
            return lanes[-1]
    return min(lanes, key=lambda k: (abs(k - current), -k))


def turn_lane(inc, out, current=None, bus=False, turn=None):
    """Lane *inc* traffic needs for the turn onto *out*, or None to stay in lane."""
    turn = turn_kind(inc, out) if turn is None else turn
    cur = inc.lanes - 1 if current is None else min(int(current), inc.lanes - 1)
    if turn == TURN_THROUGH and inc.allows(cur, turn) and (bus or cur not in inc.bus):
        return None
    return lane_for(inc, turn, cur, bus)


def entry_lane(inc, out, lane, after=None, bus=False):
    """Lane taken on *out*: turns enter the near lane; short edges pre-position for the next turn."""
    return _entry_lane(inc, out, min(round(lane), inc.lanes - 1), after, bus)


@functools.lru_cache(maxsize=8192)
def _entry_lane(inc, out, lane, after, bus):
    turn = turn_kind(inc, out)
    general = list(range(out.lanes)) if bus else out.general_lanes()
    if turn != TURN_THROUGH:
        # Multi-lane turns keep their order: the second turn lane enters the second lane.
        turners = [k for k in range(inc.lanes) if inc.allows(k, turn)] if inc.turns else list(range(inc.lanes))
        if turn == TURN_RIGHT:
            turners, general = turners[::-1], general[::-1]
        rank = turners.index(lane) if lane in turners else 0
        pick = general[min(rank, len(general) - 1)]
    else:
        pick = min(general, key=lambda k: abs(k - min(lane, out.lanes - 1)))
    if after is not None and out.length < SHORT_EDGE:
        want = turn_lane(out, after, pick, bus)
        if want is not None:
            pick = want
    return pick


class Vehicle:
    kind = "car"
    length = CAR_LENGTH
    bus = False
    top_speed = None

    def __init__(self, edge, s, lane, v, color, rng):
        self.edge, self.s, self.v = edge, s, v
        self.lane = lane
        self.lane_pos = float(lane)
        self.color = color
        self.rng = rng
        self.route = []
        self.prev = None
        self.prev_offset = 0.0
        self.stop_wait = 0.0
        self.cleared_stop = None
        self.committed = None
        self.still = 0.0
        self.accel = 0.0
        self.reason = ""
        self.dwell = 0.0
        self.served = set()

    # --- geometry ---

    def offset(self):
        return self.edge.lane_offset(self.lane_pos)

    def _lane_point(self, edge, s, offset):
        x, y, h = edge.sample(s)
        return x + math.sin(h) * offset, y - math.cos(h) * offset, h

    def pose(self):
        """(x, y, heading); corners are rounded with a quadratic curve."""
        edge, s = self.edge, self.s
        off = self.offset()
        nxt = self.route[0] if self.route else None
        if nxt is not None and edge.length - s < min(CORNER, edge.length / 2):
            return self._corner(edge, off, nxt, nxt.lane_offset(self._entry_lane(nxt)),
                                edge.length - s, False)
        if self.prev is not None and s < min(CORNER, edge.length / 2):
            return self._corner(self.prev, self.prev_offset, edge, off, s, True)
        return self._lane_point(edge, s, off)

    def _corner(self, inc, inc_off, out, out_off, d, after):
        r_in = min(CORNER, inc.length / 2)
        r_out = min(CORNER, out.length / 2)
        p0 = self._lane_point(inc, inc.length - r_in, inc_off)
        p2 = self._lane_point(out, r_out, out_off)
        e = self._lane_point(inc, inc.length, inc_off)
        x = self._lane_point(out, 0.0, out_off)
        c = ((e[0] + x[0]) / 2, (e[1] + x[1]) / 2)
        u = (r_in + d) / (r_in + r_out) if after else (r_in - d) / (r_in + r_out)
        u = max(0.0, min(1.0, u))
        a, b, w = (1 - u) ** 2, 2 * u * (1 - u), u * u
        px = a * p0[0] + b * c[0] + w * p2[0]
        py = a * p0[1] + b * c[1] + w * p2[1]
        dx = 2 * (1 - u) * (c[0] - p0[0]) + 2 * u * (p2[0] - c[0])
        dy = 2 * (1 - u) * (c[1] - p0[1]) + 2 * u * (p2[1] - c[1])
        heading = math.atan2(dy, dx) if dx or dy else p2[2]
        return px, py, heading

    def _entry_lane(self, nxt):
        after = self.route[1] if len(self.route) > 1 and self.route[0] is nxt else None
        return entry_lane(self.edge, nxt, self.lane, after, self.bus)

    # --- driving ---

    def _turn_lane(self):
        """Lane the next maneuver needs on this edge, or None for any lane that goes that way."""
        if not self.route:
            return None
        lane = min(self.lane, self.edge.lanes - 1)
        return turn_lane(self.edge, self.route[0], lane, self.bus, route_turn(self.edge, self.route))

    def needed_lane(self):
        """Lane to move to for the next maneuver, or None when the current lane will do."""
        tl = self._turn_lane()
        return None if tl == min(self.lane, self.edge.lanes - 1) else tl

    def target_lane(self):
        """Next lane to move into: one lane at a time toward the lane the route needs."""
        edge = self.edge
        lane = min(self.lane, edge.lanes - 1)
        want = lane
        need = self._turn_lane()
        zone = LANE_CHANGE_ZONE + max(0, abs(need - lane) - 1) * LANE_SPAN if need is not None else LANE_CHANGE_ZONE
        if self.route and edge.length - self.s <= zone:
            # Includes staying put: a kerb bus lane may be the lane to turn right from.
            want = lane if need is None else need
        elif lane in edge.bus and not self.bus:
            want = min(edge.general_lanes(), key=lambda k: abs(k - lane))
        elif self.bus and edge.bus and lane not in edge.bus:
            want = min(edge.bus, key=lambda k: abs(k - lane))
        if want == lane:
            return lane
        return lane + (1 if want > lane else -1)

    def advance(self, dt, accel):
        self.accel = accel
        self.v = max(0.0, self.v + accel * dt)
        self.s += self.v * dt
        self.still = self.still + dt if self.v < 0.2 else 0.0
        step = LANE_CHANGE_RATE * dt
        self.lane_pos += max(-step, min(step, self.lane - self.lane_pos))
        while self.s >= self.edge.length:
            if not self.route:
                self.s = self.edge.length
                self.v = 0.0
                return False
            self.s -= self.edge.length
            lane = self._entry_lane(self.route[0])
            nxt = self.route.pop(0)
            self.prev, self.prev_offset = self.edge, self.offset()
            self.edge = nxt
            self.lane, self.lane_pos = lane, float(lane)
            self.stop_wait = 0.0
        return True


class Bus(Vehicle):
    """A city bus: long, uses bus lanes and dwells at real OSM bus stops."""
    kind = "bus"
    length = BUS_LENGTH
    bus = True


class Scooter(Vehicle):
    """A dockless e-scooter riding in the kerb lane."""
    kind = "scooter"
    length = SCOOTER_LENGTH
    top_speed = SCOOTER_SPEED


class Pedestrian:
    """Someone waiting at, or walking over, a real OSM crossing."""

    def __init__(self, crosswalk, side, color, rng):
        self.crosswalk = crosswalk
        self.side = side
        self.u = side * (crosswalk.width / 2 + PED_KERB)
        self.along = rng.uniform(-1.0, 1.0)
        self.color = color
        self.walking = False
        self.done = False
        self.speed = PED_SPEED * rng.uniform(0.8, 1.2)

    def on_road(self):
        return self.walking and abs(self.u) < self.crosswalk.width / 2 + 0.3

    def pose(self):
        cw = self.crosswalk
        ch, sh = math.cos(cw.heading), math.sin(cw.heading)
        return cw.x + sh * self.u + ch * self.along, cw.y - ch * self.u + sh * self.along


def merge_zone(veh):
    """Claim a merge early enough to still stop if someone else holds it."""
    return max(MERGE_ZONE, veh.v * veh.v / (2 * BRAKE) + 4.0)


def density(world, hour, weekend=False):
    """NPC count for the hour, scaled by the City of Austin radar volume profile."""
    return int(round(NPC_MIN + (NPC_MAX - NPC_MIN) * traffic_level(world, hour, weekend)))


def walkers(world, hour, weekend=False):
    """Pedestrians near the car; the same volume profile stands in for foot traffic."""
    return int(round(PED_MIN + (PED_MAX - PED_MIN) * traffic_level(world, hour, weekend)))


def idm(v, v0, gap, dv):
    if v0 <= 0.01:
        return -BRAKE * 2
    free = 1.0 - (v / v0) ** 4
    if gap is None:
        return ACCEL * free
    gap = max(gap, 0.1)
    star = MIN_GAP + max(0.0, v * HEADWAY + v * dv / (2 * math.sqrt(ACCEL * BRAKE)))
    return max(-9.0, ACCEL * (free - (star / gap) ** 2))


def _cross_s(edge, a, b):
    """Distance along *edge* where it first crosses segment a-b, or None."""
    (ax, ay), (bx, by) = a, b
    rx, ry = bx - ax, by - ay
    for i, ((px, py), (qx, qy)) in enumerate(zip(edge.pts, edge.pts[1:])):
        sx, sy = qx - px, qy - py
        den = rx * sy - ry * sx
        if abs(den) < 1e-9:
            continue
        u = ((px - ax) * sy - (py - ay) * sx) / den
        w = ((px - ax) * ry - (py - ay) * rx) / den
        if 0.0 <= u <= 1.0 and 0.0 <= w <= 1.0:
            return edge.cum[i] + math.hypot(sx, sy) * w
    return None


def _cross_s_lanes(edge, a, b):
    """Like _cross_s, but along each lane's own path: wide roads put outer lanes far off the centreline."""
    centre = _cross_s(edge, a, b)
    hits = [] if centre is None else [centre]
    for lane in range(edge.lanes):
        off = edge.lane_offset(lane)
        for i, (p, q) in enumerate(zip(edge.pts, edge.pts[1:])):
            h = math.atan2(q[1] - p[1], q[0] - p[0])
            dx, dy = math.sin(h) * off, -math.cos(h) * off
            seg = ((p[0] + dx, p[1] + dy), (q[0] + dx, q[1] + dy))
            k = _cross_s(_Path(seg), a, b)
            if k is not None:
                hits.append(edge.cum[i] + k)
                break
    return min(hits) if hits else None


class _Path:
    __slots__ = ("pts", "cum")

    def __init__(self, pts):
        self.pts = pts
        self.cum = [0.0, math.dist(*pts)]


def _project_side(edge, x, y):
    """(s, distance) of (x, y) onto *edge* if it lies on the right (kerb) side, else (s, None)."""
    best = (0.0, None, 1e18)
    for i, ((ax, ay), (bx, by)) in enumerate(zip(edge.pts, edge.pts[1:])):
        dx, dy = bx - ax, by - ay
        seg = dx * dx + dy * dy or 1.0
        u = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / seg))
        px, py = ax + dx * u, ay + dy * u
        d = math.hypot(x - px, y - py)
        if d < best[2]:
            right = (x - ax) * dy - (y - ay) * dx > 0
            best = (edge.cum[i] + math.sqrt(seg) * u, d if right else None, d)
    return best[0], best[1]


class Traffic:
    def __init__(self, world, seed=None, npc_count=None, hour=13.0, weekend=False):
        self.world = world
        world.reset_timing()
        self.rng = random.Random(seed)
        self.t = 0.0
        self.auto_count = npc_count is None
        if npc_count is None:
            npc_count = density(world, hour, weekend)
        self.npc_count = npc_count
        self.ped_count = walkers(world, hour, weekend) if self.auto_count else 0
        self.peds = []
        self._index_crossings()
        self._index_stops()
        self.next_wave = 0.0
        self.destination = None
        self.goal = None
        self.arrived_at = -99.0
        self.trips = 0
        self.claims = {}
        start = self.rng.choice([e for e in world.edges if e.lanes >= 2 and e.length > 40] or world.edges)
        self.ego = Vehicle(start, start.length * 0.3, start.lanes - 1, 0.0, (230, 230, 240), self.rng)
        self._plan()
        self.npcs = []
        for _ in range(npc_count):
            npc = self._spawn(20.0, NPC_RADIUS * 0.8, hide=False)
            if npc:
                self.npcs.append(npc)

    def set_hour(self, hour, weekend=False):
        """Follow the City radar volume profile unless a fixed count was asked for."""
        if self.auto_count:
            self.npc_count = density(self.world, hour, weekend)
            self.ped_count = walkers(self.world, hour, weekend)

    def _index_crossings(self):
        """Crossings by every edge whose lane runs through the walking line: {edge id: [(s, crosswalk)]}.

        Turn links and slip lanes near a junction cross the same strip as the snapped edge.
        """
        self.crossings = {}
        for cw in self.world.crosswalks:
            reach = cw.width / 2 + PED_KERB
            nx, ny = -math.sin(cw.heading), math.cos(cw.heading)
            a = (cw.x - nx * reach, cw.y - ny * reach)
            b = (cw.x + nx * reach, cw.y + ny * reach)
            for e in self.world.edge_grid.query(cw.x, cw.y, reach + MAX_OFFSET):
                s = _cross_s_lanes(e, a, b)
                if s is not None:
                    self.crossings.setdefault(e.id, []).append((s, cw))
        # Nearest first: the stop line is the first crossing ahead with someone on it.
        for items in self.crossings.values():
            items.sort(key=lambda item: item[0])
        # Signals and stop signs hold traffic back of the crosswalk in front of the junction,
        # far enough that walkers still step out in front of the stopped car.
        self.stop_at = {}
        for eid, items in self.crossings.items():
            length = self.world.edges[eid].length
            near = [cs for cs, _ in items if cs > length - STOP_ZONE]
            if near:
                self.stop_at[eid] = min(near) - CROSSWALK_STOP

    def _index_stops(self):
        """OSM bus stops snapped to the kerb side of the edge they serve: {edge id: [s]}."""
        self.stops = {}
        for x, y in self.world.bus_stops:
            best = None
            for e in self.world.edge_grid.query(x, y, BUS_STOP_SNAP):
                s, d = _project_side(e, x, y)
                if d is not None and d < BUS_STOP_SNAP and (best is None or d < best[2]):
                    best = (e, s, d)
            if best is not None and 0 < best[1] < best[0].length:
                self.stops.setdefault(best[0].id, []).append(best[1])
    @property
    def vehicles(self):
        return [self.ego] + self.npcs

    # --- planning ---

    def _plan(self):
        world, ego = self.world, self.ego
        choices = [lm for lm in world.landmarks if lm[1] is not ego.edge.b]
        for _ in range(12):
            name, node = self.rng.choice(choices)
            path = world.route(ego.edge, node)
            if path:
                self.destination, self.goal = name, node
                ego.route = path
                self._green_wave()
                return True
        ego.route = self._random_continuation(ego.edge, 4)
        self.destination = self.goal = None
        return False

    def _green_wave(self, all_lights=False):
        """Coordinate signals ahead the way a downtown corridor is timed.

        Lights near the car keep running unless *all_lights* (the map overview hides the street).
        """
        ego = self.ego
        self.world.green_wave([ego.edge] + ego.route, self.t - ego.s / WAVE_SPEED, WAVE_SPEED,
                              skip_near=None if all_lights else ego.pose()[:2])
        self.next_wave = self.t + WAVE_EVERY

    def start_trip(self):
        """Called when the overview map gives way to the street view."""
        if self.destination:
            self._green_wave(all_lights=True)

    def _random_continuation(self, edge, n):
        out = []
        for _ in range(n):
            options = self.world.successors(edge)
            if not options:
                break
            straight = [e for e in options if abs(angle_diff(e.start_heading, edge.end_heading)) < TURN]
            pool = straight if straight and self.rng.random() < 0.6 else options
            edge = self.rng.choice(pool)
            out.append(edge)
        return out

    def _through_links(self, edge):
        """*edge* plus the straightest short junction links after it."""
        path = [edge]
        while path[-1].length < LINK and len(path) < 6:
            options = self.world.successors(path[-1])
            if not options:
                break
            path.append(min(options, key=lambda e: abs(angle_diff(e.start_heading, path[-1].end_heading))))
        return path

    def _fallback(self, veh):
        """A car that can no longer reach its turn lane takes a move its own lane allows."""
        edge, lane = veh.edge, veh.lane
        options = []
        for out in self.world.successors(edge):
            path = self._through_links(out)
            turn = route_turn(edge, path)
            if turn_lane(edge, out, lane, veh.bus, turn) in (None, lane):
                options.append((abs(angle_diff(path[-1].start_heading, edge.end_heading)), path))
        if not options:
            return False
        path = min(options, key=lambda o: o[0])[1]
        rest = None
        if veh is self.ego and self.goal is not None:
            rest = [] if path[-1].b is self.goal else self.world.route(path[-1], self.goal)
        if rest is None:
            rest = self._random_continuation(path[-1], 3)
            if veh is self.ego:
                self.destination = self.goal = None
        veh.route = path + rest
        if veh is self.ego and self.destination:
            self._green_wave()
        return True

    def _spawn(self, rmin, rmax, attempts=25, hide=True, pending=()):
        """A new NPC near the ego, out of the camera's view so it never pops in."""
        ex, ey, eh = self.ego.pose()
        ch, sh = math.cos(eh), math.sin(eh)
        candidates = self.world.edge_grid.query(ex, ey, rmax)
        rng = self.rng
        others = self.vehicles + list(pending)
        poses = [v.pose()[:2] for v in others]
        for _ in range(attempts):
            if not candidates:
                return None
            edge = rng.choice(candidates)
            s = rng.uniform(0, edge.length)
            lane = rng.choice(edge.general_lanes())
            roll = rng.random()
            if roll < BUS_SHARE and edge.cls not in ("residential", "service") and not edge.cls.endswith("_link"):
                kind, lane = Bus, (edge.bus[-1] if edge.bus else edge.lanes - 1)
            elif roll < BUS_SHARE + SCOOTER_SHARE and edge.speed < 16:
                kind, lane = Scooter, edge.lanes - 1
            else:
                kind = Vehicle
            npc = kind(edge, s, lane, edge.speed * 0.6, (0, 0, 0), rng)
            x, y, _ = npc.pose()
            dist = math.hypot(x - ex, y - ey)
            if not rmin <= dist <= rmax:
                continue
            fwd = (x - ex) * ch + (y - ey) * sh
            side = abs((x - ex) * sh - (y - ey) * ch)
            if hide and dist < NPC_HIDDEN and fwd > -15 and side < fwd * 0.9 + 15:
                continue
            if any(math.hypot(x - px, y - py) < SPAWN_CLEAR for px, py in poses):
                continue
            if any(o.edge is edge and o.lane == lane and abs(o.s - s) < (o.length + npc.length) * 1.5 for o in others):
                continue
            if self._near_walker(npc, x, y):
                continue
            if kind is Bus:
                npc.color = (236, 236, 240)
            elif kind is Scooter:
                npc.color = rng.choice([(60, 200, 90), (230, 230, 230), (240, 90, 40)])
            else:
                npc.color = rng.choice([(200, 40, 40), (40, 90, 200), (220, 220, 220), (60, 60, 70),
                                        (200, 160, 40), (90, 160, 90), (150, 150, 160)])
            npc.route = self._random_continuation(edge, 3)
            return npc
        return None

    # --- per step ---

    def _occupancy(self):
        by_edge = {}
        for veh in self.vehicles:
            by_edge.setdefault(veh.edge.id, []).append(veh)
        return by_edge

    def _lead_gap(self, veh, by_edge):
        """(gap, lead speed) to the nearest car ahead in the same lane, looking across edges.

        A car changing lanes watches both the lane it is leaving and the one it is entering.
        """
        dist = -veh.s
        edge = veh.edge
        lane = veh.lane_pos
        path = [edge] + veh.route
        prev = prev_in = edge
        for i, e in enumerate(path):
            if dist > LOOKAHEAD:
                break
            if i:
                after = path[i + 1] if i + 1 < len(path) else None
                lane = entry_lane(prev, e, lane, after, veh.bus)
                prev = e
            best = None
            for o in by_edge.get(e.id, ()):
                if o is veh:
                    continue
                crossing = i > 0 and o.s < CAR_LENGTH * 2
                if i == 0:
                    same = (abs(o.lane_pos - veh.lane_pos) < 0.9 or o.lane == veh.lane
                            or abs(o.lane_pos - veh.lane) < 0.9)
                else:
                    same = abs(o.lane_pos - lane) < 0.9 or o.lane == lane
                if not same and not crossing:
                    continue
                if i == 0 and o.s <= veh.s:
                    continue
                gap = dist + o.s - (o.length + veh.length) / 2
                if best is None or gap < best[0]:
                    best = (gap, o.v)
            if i == 1 and dist < merge_zone(veh):
                best = self._merging_leader(veh, prev_in, e, lane, dist, by_edge, best)
            if best is not None:
                return best
            dist += e.length
            prev_in = e
        return None, 0.0

    def _merging_leader(self, veh, inc, nxt, lane, dist, by_edge, best):
        """A car from another approach or lane that reaches the same lane first is followed like a leader."""
        for e in nxt.a.ins:
            for o in by_edge.get(e.id, ()):
                if not o.route or o.route[0] is not nxt or o is veh:
                    continue
                if e is inc and o.lane == veh.lane:
                    continue
                od = e.length - o.s
                if od >= dist or o._entry_lane(nxt) != lane:
                    continue
                if o.v < 0.5 and o.reason in ("RED", "YELLOW", "STOP"):
                    continue
                gap = dist - od - (o.length + veh.length) / 2
                if best is None or gap < best[0]:
                    best = (gap, o.v)
        return best

    def _bus_stop(self, veh):
        """How far the bus can roll before its front door reaches the next unserved stop, or None."""
        front = veh.s + veh.length / 2
        for s in sorted(self.stops.get(veh.edge.id, ())):
            key = (veh.edge.id, s)
            ahead = s + BUS_DOOR - front
            if key in veh.served or ahead < -1.0:
                continue
            if ahead < 1.0 and veh.v < 0.3:
                if veh.dwell >= BUS_DWELL:
                    veh.served.add(key)
                    veh.dwell = 0.0
                    continue
                return 0.05
            return max(0.05, ahead)
        return None

    def _crossing_line(self, e, dist, veh):
        """Distance to stop before a crossing on *e* where someone is walking, or None."""
        for s, cw in self.crossings.get(e.id, ()):
            line = dist + s - CROSS_BACK - veh.length / 2
            if line < -0.5 or line > LOOKAHEAD:
                continue
            if any(p.crosswalk is cw and p.walking for p in self.peds):
                return max(line, 0.05)
        return None

    def _stop_line(self, veh):
        """Distance to where *veh* must stop (signal, stop sign or walker), or None."""
        world = self.world
        dist = -veh.s
        path = [veh.edge] + veh.route
        for e in path:
            if dist > LOOKAHEAD:
                break
            walk = self._crossing_line(e, dist, veh) if self.peds else None
            if walk is not None:
                veh.reason = "PED"
                return walk
            node = e.b
            to_line = dist + self._stop_s(e, veh)
            inside = node.signal and e.a.controller is not None and e.a.controller == node.controller
            if node.signal and not inside:
                state = world.signal_state(node, e.end_heading, self.t)
                if state == "red" and veh.committed is not e:
                    if to_line < -1.0:
                        # Already past the line (e.g. spawned there): clear the junction, don't stop in it.
                        veh.committed = e
                    else:
                        veh.reason = "RED"
                        return to_line
                if state == "yellow":
                    if veh.committed is e or (to_line < veh.v ** 2 / (2 * BRAKE) + 1.0):
                        veh.committed = e
                    else:
                        veh.reason = "YELLOW"
                        return to_line
                if state == "green" and to_line < 0:
                    veh.committed = e
            elif node.stop and veh.cleared_stop is not e:
                if to_line < 1.5 and veh.v < 0.3:
                    if veh.stop_wait >= STOP_SIGN_WAIT:
                        veh.cleared_stop = e
                        dist += e.length
                        continue
                veh.reason = "STOP"
                return max(to_line, 0.05)
            dist += e.length
        return None

    def _stop_s(self, e, veh):
        """Where on *e* the car's centre stops for a signal or stop sign."""
        line = e.length - STOP_BACK
        cw = self.stop_at.get(e.id)
        if cw is not None:
            # A crosswalk at the very start of a short link puts the line back on the edge before.
            line = min(line, cw - veh.length / 2)
        return line

    def _lane_clear(self, veh, lane, by_edge):
        if abs(veh.lane_pos - veh.lane) > 0.05:
            return False
        if veh.route and veh.edge.length - veh.s < merge_zone(veh):
            return False
        # Finish a turn before changing lanes.
        if (veh.prev is not None and veh.s < min(JUNCTION_EXIT, veh.edge.length / 4)
                and turn_kind(veh.prev, veh.edge) != TURN_THROUGH):
            return False
        for o in by_edge.get(veh.edge.id, ()):
            if o is veh or not (o.lane == lane or abs(o.lane_pos - lane) < 0.9):
                continue
            ahead = o.s - veh.s
            need = (o.length + veh.length) / 2 + MIN_GAP + (veh.v ** 2 / (2 * BRAKE) if ahead >= 0 else o.v)
            if abs(ahead) < need:
                return False
        # Cars about to turn in behind us count too.
        for e in veh.edge.a.ins:
            for o in by_edge.get(e.id, ()):
                if o is veh or not o.route or o.route[0] is not veh.edge or o._entry_lane(veh.edge) != lane:
                    continue
                behind = e.length - o.s + veh.s
                if behind < (o.length + veh.length) / 2 + MIN_GAP + o.v:
                    return False
        return True

    def _merges_ahead(self, veh):
        """(prev, edge, lane, distance) for each edge *veh* enters within its merge zone.

        Short junction links (OSM splits a turn into 4 m stubs) are claimed together with the
        edge after them, so a car cannot slip onto the stub after the claim was given away.
        """
        zone = merge_zone(veh)
        dist = veh.edge.length - veh.s
        prev, lane = veh.edge, veh.lane
        route = veh.route
        for i, nxt in enumerate(route):
            if dist > zone:
                break
            after = route[i + 1] if i + 1 < len(route) else None
            lane = entry_lane(prev, nxt, lane, after, veh.bus)
            yield prev, nxt, lane, dist
            dist += nxt.length
            prev = nxt

    def _merge_wait(self, veh, nxt, by_edge):
        """Only one car at a time may merge into a given lane of the next edges.

        Cars from other approaches that are closer to the junction (and free to go) go first.
        Returns the distance to stop at, or None to go.
        """
        wanted = list(self._merges_ahead(veh))
        if not wanted:
            return None
        stop = max(0.05, veh.edge.length - veh.s - 1.0)
        keys = []
        for prev, edge, lane, dist in wanted:
            key = (edge.id, lane)
            holder, since = self.claims.get(key, (None, 0.0))
            if self._closer_rival(veh, prev, edge, lane, dist, by_edge):
                break
            if (holder is not veh and holder is not None and self._holding(holder, edge, since)
                    and not self._behind(holder, veh)):
                break
            keys.append(key)
        else:
            for key in keys:
                if self.claims.get(key, (None,))[0] is not veh:
                    self.claims[key] = (veh, self.t)
            return None
        for key in keys:
            if self.claims.get(key, (None,))[0] is veh:
                del self.claims[key]
        return stop

    @staticmethod
    def _behind(holder, veh):
        """Whether *holder* follows *veh* along the same path, so it cannot merge first."""
        if holder.edge is veh.edge:
            return holder.s < veh.s and holder.lane == veh.lane
        return veh.edge in holder.route[:3]

    def _closer_rival(self, veh, prev, nxt, lane, d_end, by_edge):
        for e in nxt.a.ins:
            if e is prev:
                continue
            for o in by_edge.get(e.id, ()):
                if not o.route or o.route[0] is not nxt:
                    continue
                od = e.length - o.s
                if od >= d_end - 0.5 or od > merge_zone(o):
                    continue
                if o.v < 0.5 and o.reason in ("RED", "YELLOW", "STOP"):
                    continue
                if o._entry_lane(nxt) == lane:
                    return True
        return False

    def _holding(self, holder, nxt, since):
        """A claim lapses once its holder is gone or stalls (other than a stop-sign stop)."""
        if holder is not self.ego and holder not in self.npcs:
            return False
        if holder.still > CLAIM_STALL and self.t - since > CLAIM_STALL and holder.reason != "STOP":
            return False
        if holder.edge is nxt:
            return holder.s < CAR_LENGTH * 1.5
        return any(edge is nxt for _, edge, _, _ in self._merges_ahead(holder))

    def _accel(self, veh, by_edge):
        veh.reason = ""
        v0 = veh.edge.speed if veh.top_speed is None else min(veh.edge.speed, veh.top_speed)
        nxt = veh.route[0] if veh.route else None
        if nxt is not None:
            d_end = veh.edge.length - veh.s
            vt = turn_speed(veh.edge, nxt, min(veh.edge.speed, nxt.speed))
            v0 = min(v0, math.sqrt(vt * vt + 2 * 1.5 * max(0.0, d_end)))
        elif veh is not self.ego:
            v0 = min(v0, math.sqrt(2 * 1.5 * max(0.0, veh.edge.length - veh.s)))
        gap, lead_v = self._lead_gap(veh, by_edge)
        line = self._stop_line(veh)
        if veh.bus:
            stop = self._bus_stop(veh)
            if stop is not None and (line is None or stop < line):
                line = stop
                veh.reason = "BUS"
        if nxt is not None and (line is None or line > veh.edge.length - veh.s):
            wait = self._merge_wait(veh, nxt, by_edge)
            if wait is not None:
                line = wait
                veh.reason = veh.reason or "YIELD"
        if line is not None and (gap is None or line < gap):
            gap, lead_v = max(line + MIN_GAP - 0.5, 0.05), 0.0
        elif gap is not None and veh.reason in ("", "STOP") and lead_v < 0.5 and gap < 15:
            veh.reason = veh.reason or "CAR"
        return idm(veh.v, v0, gap, veh.v - lead_v if gap is not None else 0.0)

    def step(self, dt):
        dt = min(dt, 0.25)
        steps = max(1, int(math.ceil(dt / 0.05)))
        for _ in range(steps):
            self._step(dt / steps)

    def _step(self, dt):
        self.t += dt
        by_edge = self._occupancy()
        accels = [(veh, self._accel(veh, by_edge)) for veh in self.vehicles]
        for veh, a in accels:
            if veh.route and veh.edge.length - veh.s < merge_zone(veh) and veh.needed_lane() is not None:
                self._fallback(veh)
            target = veh.target_lane()
            if target != veh.lane and self._lane_clear(veh, target, by_edge):
                veh.lane = target
            if veh.reason == "STOP" and veh.v < 0.3:
                veh.stop_wait += dt
            if veh.reason == "BUS" and veh.v < 0.3:
                veh.dwell += dt
            veh.advance(dt, a)
        ego = self.ego
        if len(ego.route) < 1:
            self.trips += 1
            self.arrived_at = self.t
            self._plan()
        elif self.t >= self.next_wave and self.destination:
            self._green_wave()
        ex, ey, _ = ego.pose()
        keep = []
        for npc in self.npcs:
            # Plan far enough ahead to claim merges across chains of short junction links.
            for _ in range(4):
                if len(npc.route) >= 2 and sum(e.length for e in npc.route) >= LOOKAHEAD:
                    break
                tail = npc.route[-1] if npc.route else npc.edge
                more = self._random_continuation(tail, 3)
                if not more:
                    break
                npc.route += more
            x, y, _ = npc.pose()
            far = math.hypot(x - ex, y - ey) > NPC_RADIUS
            if far or npc.still > NPC_STUCK or (not npc.route and npc.v == 0):
                npc = (self._spawn(NPC_SPAWN_MIN, NPC_RADIUS * 0.9, attempts=6, pending=keep)
                       if len(keep) < self.npc_count else None)
            if npc:
                keep.append(npc)
        self.npcs = keep
        while len(self.npcs) < self.npc_count:
            npc = self._spawn(NPC_SPAWN_MIN, NPC_RADIUS * 0.9, attempts=6)
            if not npc:
                break
            self.npcs.append(npc)
        self._walk(dt)

    # --- pedestrians ---

    def _walk(self, dt):
        ex, ey, _ = self.ego.pose()
        keep = []
        poses = None
        for p in self.peds:
            cw = p.crosswalk
            if p.done or math.hypot(cw.x - ex, cw.y - ey) > PED_RADIUS:
                continue
            if not p.walking:
                if poses is None:
                    poses = [(v, v.pose()) for v in self.vehicles]
                p.walking = self._may_cross(p, poses)
            if p.walking:
                p.u -= p.side * p.speed * dt
                if p.u * p.side <= -(cw.width / 2 + PED_KERB):
                    p.done = True
            keep.append(p)
        self.peds = keep
        tries = 3
        while len(self.peds) < self.ped_count and tries:
            tries -= 1
            p = self._spawn_ped()
            if p:
                self.peds.append(p)

    def _near_walker(self, veh, x, y):
        """A new car must not appear on, or too close to stop for, someone in the road."""
        walking = [p for p in self.peds if p.walking]
        if not walking:
            return False
        if any(math.dist(p.pose(), (x, y)) < PED_GAP for p in walking):
            return True
        line = self._crossing_line(veh.edge, -veh.s, veh)
        return line is not None and line < veh.v * veh.v / (2 * BRAKE) + 5.0

    def _may_cross(self, p, poses):
        """Signal crossings follow the walk phase; others wait for a gap in the traffic.

        Either way nobody steps out in front of a car that could not stop for them.
        """
        cw = p.crosswalk
        ctrl = cw.controller
        signal = ctrl is not None
        if signal and not ctrl.walk(ctrl.group(cw.heading), self.t):
            return False
        for v, (x, y, h) in poses:
            dx, dy = cw.x - x, cw.y - y
            if abs(dx) > 60 or abs(dy) > 60:
                continue
            ahead = dx * math.cos(h) + dy * math.sin(h)
            side = abs(dx * math.sin(h) - dy * math.cos(h))
            reach = v.v * v.v / (2 * BRAKE) + 3.0 + v.length / 2
            if not signal:
                reach = max(reach, PED_GAP, v.v * 3.0)
            if side < cw.width / 2 + 3.0 and -(v.length + 3.0) < ahead < reach:
                return False
            # Headings on short or curved edges can miss the strip, so also measure along the edge.
            for cs, c in self.crossings.get(v.edge.id, ()):
                if c is cw and -(v.length + 3.0) < cs - v.s < reach:
                    return False
            # Turning cars are not lined up with the crossing yet: measure along their route.
            dist = v.edge.length - v.s
            for e in v.route[:3]:
                if dist > reach:
                    break
                for cs, c in self.crossings.get(e.id, ()):
                    if c is cw and dist + cs < reach:
                        return False
                dist += e.length
        return True

    def _spawn_ped(self):
        ex, ey, eh = self.ego.pose()
        near = [cw for cw in self.world.crosswalks if abs(cw.x - ex) < PED_RADIUS and abs(cw.y - ey) < PED_RADIUS]
        if not near:
            return None
        rng = self.rng
        cw = rng.choice(near)
        fwd = (cw.x - ex) * math.cos(eh) + (cw.y - ey) * math.sin(eh)
        if math.hypot(cw.x - ex, cw.y - ey) < 25 and fwd > 0:
            return None
        shirt = rng.choice([(220, 60, 60), (60, 120, 220), (230, 200, 70), (240, 240, 240), (90, 170, 90),
                            (180, 90, 200), (40, 40, 48)])
        return Pedestrian(cw, rng.choice((-1, 1)), shirt, rng)

    def planned_path(self, length=140.0, step=4.0):
        """Lane-centre points the ego car is about to drive, for the path ribbon."""
        ego = self.ego
        pts = [ego.pose()[:2]]
        edge, s, lane = ego.edge, ego.s, ego.lane_pos
        route = list(ego.route)
        travelled = 0.0
        while travelled < length:
            s += step
            travelled += step
            while s > edge.length:
                if not route:
                    return pts
                s -= edge.length
                nxt = route.pop(0)
                lane = entry_lane(edge, nxt, lane, route[0] if route else None)
                edge = nxt
            x, y, h = edge.sample(s)
            off = edge.lane_offset(lane)
            pts.append((x + math.sin(h) * off, y - math.cos(h) * off))
        return pts
