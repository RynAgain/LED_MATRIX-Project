"""Traffic on the downtown graph: one planned ego car plus wandering NPC cars."""

import math
import random

from src.display.austin_drive.world import angle_diff

CAR_LENGTH = 4.6
ACCEL = 2.0
BRAKE = 2.5
HEADWAY = 1.2
MIN_GAP = 2.5
STOP_BACK = 3.0
STOP_SIGN_WAIT = 1.2
LOOKAHEAD = 90.0
LANE_CHANGE_RATE = 0.6
LANE_CHANGE_ZONE = 70.0
CORNER = 6.0
TURN = math.radians(35)
NPC_COUNT = 22
NPC_RADIUS = 260.0
NPC_STUCK = 25.0
MERGE_ZONE = 12.0


def turn_speed(inc, out, cap):
    d = abs(angle_diff(out.start_heading, inc.end_heading))
    if d < math.radians(20):
        return cap
    return max(4.5, min(cap, 4.5 + 9.0 * max(0.0, 1.0 - d / (math.pi / 2))))


def turn_lane(inc, out):
    d = angle_diff(out.start_heading, inc.end_heading)
    if d > TURN:
        return 0
    if d < -TURN:
        return inc.lanes - 1
    return None


class Vehicle:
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
        d = angle_diff(nxt.start_heading, self.edge.end_heading)
        if d > TURN:
            return 0
        if d < -TURN:
            return nxt.lanes - 1
        return min(self.lane, nxt.lanes - 1)

    # --- driving ---

    def target_lane(self):
        if not self.route or self.edge.length - self.s > LANE_CHANGE_ZONE:
            return min(self.lane, self.edge.lanes - 1)
        tl = turn_lane(self.edge, self.route[0])
        return self.lane if tl is None else tl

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
            nxt = self.route.pop(0)
            lane = self._entry_lane(nxt)
            self.prev, self.prev_offset = self.edge, self.offset()
            self.edge = nxt
            self.lane, self.lane_pos = lane, float(lane)
            self.stop_wait = 0.0
        return True


def idm(v, v0, gap, dv):
    if v0 <= 0.01:
        return -BRAKE * 2
    free = 1.0 - (v / v0) ** 4
    if gap is None:
        return ACCEL * free
    gap = max(gap, 0.1)
    star = MIN_GAP + max(0.0, v * HEADWAY + v * dv / (2 * math.sqrt(ACCEL * BRAKE)))
    return max(-9.0, ACCEL * (free - (star / gap) ** 2))


class Traffic:
    def __init__(self, world, seed=None, npc_count=NPC_COUNT):
        self.world = world
        self.rng = random.Random(seed)
        self.t = 0.0
        self.npc_count = npc_count
        self.destination = None
        self.arrived_at = -99.0
        self.trips = 0
        self.claims = {}
        start = self.rng.choice([e for e in world.edges if e.lanes >= 2 and e.length > 40] or world.edges)
        self.ego = Vehicle(start, start.length * 0.3, start.lanes - 1, 0.0, (230, 230, 240), self.rng)
        self._plan()
        self.npcs = []
        for _ in range(npc_count):
            npc = self._spawn(20.0, NPC_RADIUS * 0.8)
            if npc:
                self.npcs.append(npc)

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
                self.destination = name
                ego.route = path
                return True
        ego.route = self._random_continuation(ego.edge, 4)
        self.destination = None
        return False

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

    def _spawn(self, rmin, rmax, attempts=25):
        ex, ey, _ = self.ego.pose()
        candidates = self.world.edge_grid.query(ex, ey, rmax)
        rng = self.rng
        for _ in range(attempts):
            if not candidates:
                return None
            edge = rng.choice(candidates)
            s = rng.uniform(0, edge.length)
            x, y, _ = edge.sample(s)
            if not rmin <= math.hypot(x - ex, y - ey) <= rmax:
                continue
            lane = rng.randrange(edge.lanes)
            if any(o.edge is edge and o.lane == lane and abs(o.s - s) < CAR_LENGTH * 3 for o in self.vehicles):
                continue
            shade = rng.choice([(200, 40, 40), (40, 90, 200), (220, 220, 220), (60, 60, 70),
                                (200, 160, 40), (90, 160, 90), (150, 150, 160)])
            npc = Vehicle(edge, s, lane, edge.speed * 0.6, shade, rng)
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
        """(gap, lead speed) to the nearest car ahead in the same lane, looking across edges."""
        dist = -veh.s
        edge = veh.edge
        lane = veh.lane_pos
        path = [edge] + veh.route
        for i, e in enumerate(path):
            if dist > LOOKAHEAD:
                break
            if i:
                lane = min(round(lane), e.lanes - 1)
            best = None
            for o in by_edge.get(e.id, ()):
                if o is veh:
                    continue
                crossing = i > 0 and o.s < CAR_LENGTH * 2
                same = abs(o.lane_pos - lane) < 0.7 or (i == 0 and (o.lane == veh.lane or abs(o.lane_pos - veh.lane) < 0.7))
                if not same and not crossing:
                    continue
                if i == 0 and o.s <= veh.s:
                    continue
                gap = dist + o.s - CAR_LENGTH
                if best is None or gap < best[0]:
                    best = (gap, o.v)
            if best is not None:
                return best
            dist += e.length
        return None, 0.0

    def _stop_line(self, veh):
        """Distance to where *veh* must stop (signal or stop sign), or None."""
        world = self.world
        dist = -veh.s
        path = [veh.edge] + veh.route
        for e in path:
            if dist > LOOKAHEAD:
                break
            node = e.b
            to_line = dist + e.length - STOP_BACK
            inside = node.signal and e.a.controller is not None and e.a.controller == node.controller
            if node.signal and not inside:
                state = world.signal_state(node, e.end_heading, self.t)
                if state == "red" and veh.committed is not e:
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
                if e is veh.edge and to_line < 1.5 and veh.v < 0.3:
                    if veh.stop_wait >= STOP_SIGN_WAIT:
                        veh.cleared_stop = e
                        dist += e.length
                        continue
                veh.reason = "STOP"
                return max(to_line, 0.05)
            dist += e.length
        return None

    def _lane_clear(self, veh, lane, by_edge):
        for o in by_edge.get(veh.edge.id, ()):
            if o is veh or not (o.lane == lane or abs(o.lane_pos - lane) < 0.7):
                continue
            ahead = o.s - veh.s
            need = CAR_LENGTH + MIN_GAP + (veh.v ** 2 / (2 * BRAKE) if ahead >= 0 else o.v)
            if abs(ahead) < need:
                return False
        return True

    def _merge_wait(self, veh, nxt):
        """Only one car at a time may merge into a given lane of the next edge."""
        d_end = veh.edge.length - veh.s
        if d_end > MERGE_ZONE:
            return None
        key = (nxt.id, veh._entry_lane(nxt))
        holder = self.claims.get(key)
        if holder is None or holder is veh or not self._holding(holder, nxt):
            self.claims[key] = veh
            return None
        return max(0.05, d_end - 1.0)

    def _holding(self, holder, nxt):
        if holder is not self.ego and holder not in self.npcs:
            return False
        if holder.edge is nxt:
            return holder.s < CAR_LENGTH * 1.5
        return bool(holder.route) and holder.route[0] is nxt and holder.edge.length - holder.s <= MERGE_ZONE

    def _accel(self, veh, by_edge):
        veh.reason = ""
        v0 = veh.edge.speed
        nxt = veh.route[0] if veh.route else None
        if nxt is not None:
            d_end = veh.edge.length - veh.s
            vt = turn_speed(veh.edge, nxt, min(veh.edge.speed, nxt.speed))
            v0 = min(v0, math.sqrt(vt * vt + 2 * 1.5 * max(0.0, d_end)))
        elif veh is not self.ego:
            v0 = min(v0, math.sqrt(2 * 1.5 * max(0.0, veh.edge.length - veh.s)))
        gap, lead_v = self._lead_gap(veh, by_edge)
        line = self._stop_line(veh)
        if nxt is not None and (line is None or line > veh.edge.length - veh.s):
            wait = self._merge_wait(veh, nxt)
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
            target = veh.target_lane()
            if target != veh.lane and self._lane_clear(veh, target, by_edge):
                veh.lane = target
            if veh.reason == "STOP" and veh.v < 0.3:
                veh.stop_wait += dt
            veh.advance(dt, a)
        ego = self.ego
        if len(ego.route) < 1:
            self.trips += 1
            self.arrived_at = self.t
            self._plan()
        ex, ey, _ = ego.pose()
        keep = []
        for npc in self.npcs:
            if len(npc.route) < 2:
                tail = npc.route[-1] if npc.route else npc.edge
                npc.route += self._random_continuation(tail, 3)
            x, y, _ = npc.pose()
            far = math.hypot(x - ex, y - ey) > NPC_RADIUS
            if far or npc.still > NPC_STUCK or (not npc.route and npc.v == 0):
                npc = self._spawn(120.0, NPC_RADIUS * 0.9, attempts=6)
            if npc:
                keep.append(npc)
        self.npcs = keep
        while len(self.npcs) < self.npc_count:
            npc = self._spawn(120.0, NPC_RADIUS * 0.9, attempts=6)
            if not npc:
                break
            self.npcs.append(npc)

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
                d = angle_diff(nxt.start_heading, edge.end_heading)
                lane = 0 if d > TURN else (nxt.lanes - 1 if d < -TURN else min(round(lane), nxt.lanes - 1))
                edge = nxt
            x, y, h = edge.sample(s)
            off = edge.lane_offset(lane)
            pts.append((x + math.sin(h) * off, y - math.cos(h) * off))
        return pts
