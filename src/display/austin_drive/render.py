"""Chase-camera 3D view of downtown Austin, FSD-visualiser style, for 64x64."""

import math
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw

from src.display._fonts import _draw_tiny, _tiny_width
from src.display.austin_drive.sim import turn_kind
from src.display.austin_drive.world import (EDGE_LIT, EDGE_SIDEWALK, LANE_WIDTH, TURN_LEFT, TURN_THROUGH, Grid,
                                            _offset_polyline)

WIDTH = HEIGHT = 64
FOCAL = 44.0
CENTER_X = 32.0
CENTER_Y = 30.0
NEAR = 0.4
CAM_BACK = 13.0
CAM_UP = 5.5
CAM_PITCH = math.radians(9)
CAM_TURN_RATE = 3.5
VIEW = 520.0
ROAD_VIEW = 230.0
MARK_VIEW = 70.0
CAR_VIEW = 160.0
SIGNAL_VIEW = 140.0
SHORT_FAR = 170.0
CAR_WIDTH = 1.9
CAR_HEIGHT = 1.45
PATH_WIDTH = 1.6
FLOOR = 3.6
DASH = 3.0
LANE_HALF = 1.65
LOCAL_STEP = 60.0
LANDMARK = 3
FLOODLIGHT = 0.8
BODY_TOP = 0.8
LAMP_VIEW = 120.0
LAMP_HEIGHT = 7.0
LAMP_POOL = 6.0
LAMP_SPACING = 35.0
BEAM_LENGTH = 24.0
BEAM_VIEW = 60.0
WINDOW = 3.2
GLASS = (26, 32, 42)
LAMP_RGB = (255, 200, 120)
BEAM_RGB = (255, 236, 190)
SIDEWALK = 2.2
CROSS_DEPTH = 3.0
CROSS_PITCH = 1.2
CROSS_VIEW = 90.0
TREE_VIEW = 120.0
TREE_TRUNK = 2.6
TREE_TOP = 4.6
TREE_RADIUS = 2.2
WINDOW_VIEW = 110.0
BUS_WIDTH = 2.55
BUS_HEIGHT = 3.1
BUS_GLASS = (1.55, 2.6)
SCOOTER_WIDTH = 0.5
RIDER_WIDTH = 0.45
RIDER_TOP = 1.75
PED_HEIGHT = 1.7
PED_VIEW = 90.0
SKIN = (196, 150, 118)
STOP_VIEW = 90.0
STOP_POLE = 2.6
STOP_SIGN = (40, 110, 200)
HIGHWAYS = ("motorway", "trunk", "motorway_link", "trunk_link")

KIND_COLORS = {
    0: (150, 138, 124), 1: (176, 150, 120), 2: (112, 132, 152),
    3: (212, 150, 120), 4: (128, 126, 120), 5: (178, 160, 130),
}
SUN = (0.55, -0.62, 0.56)

DAY = {
    "sky_top": (40, 90, 170), "sky_low": (150, 185, 215), "ground": (104, 98, 88),
    "road": (46, 46, 52), "highway": (54, 54, 60), "water": (40, 90, 140), "park": (54, 96, 50),
    "island": (60, 92, 52), "mark": (190, 190, 190), "yellow": (200, 170, 40),
    "sidewalk": (132, 128, 120), "curb": (170, 166, 158), "tree": (46, 92, 40), "trunk": (84, 64, 44),
    "light": 1.0, "windows": False,
}
NIGHT = {
    "sky_top": (4, 6, 18), "sky_low": (22, 26, 52), "ground": (26, 25, 28),
    "road": (14, 14, 18), "highway": (18, 18, 22), "water": (10, 20, 44), "park": (12, 26, 14),
    "island": (14, 26, 16), "mark": (90, 90, 90), "yellow": (110, 90, 20),
    "sidewalk": (36, 35, 38), "curb": (54, 53, 56), "tree": (12, 24, 12), "trunk": (26, 20, 16),
    "light": 0.32, "windows": True,
}
DUSK = {
    "sky_top": (40, 40, 100), "sky_low": (220, 120, 80), "ground": (70, 62, 60),
    "road": (34, 32, 36), "highway": (40, 38, 42), "water": (40, 60, 110), "park": (40, 64, 40),
    "island": (44, 64, 40), "mark": (150, 140, 130), "yellow": (170, 130, 40),
    "sidewalk": (88, 80, 78), "curb": (116, 108, 104), "tree": (30, 56, 30), "trunk": (56, 42, 32),
    "light": 0.7, "windows": True,
}
PATH = (40, 130, 255)
LEAD = (60, 230, 255)
EGO = (235, 235, 240)
SIGNAL_RGB = {"green": (40, 230, 90), "yellow": (250, 200, 30), "red": (255, 40, 30)}
HUD_BG = (0, 0, 0)
HUD_TEXT = (220, 230, 240)
HUD_DIM = (120, 140, 160)
CREDIT = "MAP: OSM"
SPEED_SLOT = _tiny_width("88")
SCROLL_SPEED = 10.0
SCROLL_PAUSE = 1.2
SCROLL_GAP = 12
TURN_AHEAD = 400.0
TURN_SHOW = 650.0
FEET = 3.28084
MILE = 1609.344
# 5x5 turn arrows, rows top to bottom.
ARROW = {TURN_LEFT: ("01000", "11110", "01010", "00010", "00010")}
ARROW[-TURN_LEFT] = tuple(row[::-1] for row in ARROW[TURN_LEFT])


@lru_cache(maxsize=256)
def _tiny_mask(text):
    mask = Image.new("L", (max(1, _tiny_width(text)), 5), 0)
    _draw_tiny(mask, text, 0, 0, 255)
    return mask


def _tiny(image, text, x, y, color):
    """Cached-mask version of _draw_tiny; returns the text width."""
    if text:
        image.paste(color, (int(x), int(y)), _tiny_mask(text))
    return _tiny_width(text)


def _marquee(image, text, x0, x1, y, color, t, align="center"):
    """Text in the box [x0, x1); too-long text pauses, then scrolls left and wraps around."""
    room = x1 - x0
    width = _tiny_width(text)
    if width <= room:
        x = {"left": x0, "right": x1 - width}.get(align, x0 + (room - width) // 2)
        _tiny(image, text, x, y, color)
        return
    span = width + SCROLL_GAP
    period = SCROLL_PAUSE + span / SCROLL_SPEED
    shift = int(max(0.0, (t % period) - SCROLL_PAUSE) * SCROLL_SPEED)
    strip = image.crop((x0, y, x1, y + 5))
    for start in (-shift, span - shift):
        if start < room:
            strip.paste(color, (start, 0), _tiny_mask(text))
    image.paste(strip, (x0, y))


def distance_label(metres):
    """US road-sign style: feet in 50s under 0.1 mi, else tenths of a mile."""
    feet = metres * FEET
    if feet < 528:
        return "%dFT" % max(50, int(round(feet / 50.0)) * 50)
    return "%.1fMI" % (metres / MILE)


def next_turn(ego, limit=TURN_SHOW):
    """(turn, metres, street) for the next turn onto a differently named street within *limit*.

    Short unnamed OSM junction links are skipped, so the turn is judged street to street.
    """
    dist = ego.edge.length - ego.s
    inc, name = ego.edge, ego.edge.name
    for out in ego.route:
        if dist > limit:
            return None
        if out.name and out.name != name:
            kind = turn_kind(inc, out)
            if kind != TURN_THROUGH and name:
                return kind, dist, out.name
            name = out.name
        if out.name or out.length >= 15:
            inc = out
        dist += out.length
    return None


def _mix(a, b, k):
    return tuple(int(x + (y - x) * k) for x, y in zip(a, b))


def palette(hour):
    """Lighting for *hour* (0-24, local time)."""
    if 7.5 <= hour < 18.5:
        return dict(DAY)
    if hour < 5.5 or hour >= 20.5:
        return dict(NIGHT)
    if hour < 7.5:
        lo, hi, k = NIGHT, DAY, (hour - 5.5) / 2.0
    else:
        lo, hi, k = DAY, NIGHT, (hour - 18.5) / 2.0
    mid = DUSK
    if k < 0.5:
        a, b, f = lo, mid, k * 2
    else:
        a, b, f = mid, hi, (k - 0.5) * 2
    out = {}
    for key in DAY:
        va, vb = a[key], b[key]
        if isinstance(va, tuple):
            out[key] = _mix(va, vb, f)
        elif isinstance(va, bool):
            out[key] = va if f < 0.5 else vb
        else:
            out[key] = va + (vb - va) * f
    return out


class Camera:
    def __init__(self, x, y, heading):
        self.heading = heading
        self.update(x, y, heading, 0.0)

    def update(self, x, y, heading, dt):
        d = (heading - self.heading + math.pi) % (2 * math.pi) - math.pi
        self.heading += d * min(1.0, CAM_TURN_RATE * dt) if dt else d
        ch, sh = math.cos(self.heading), math.sin(self.heading)
        self.ch, self.sh = ch, sh
        self.x, self.y, self.z = x - ch * CAM_BACK, y - sh * CAM_BACK, CAM_UP
        self.cp, self.sp = math.cos(CAM_PITCH), math.sin(CAM_PITCH)

    def to_cam(self, x, y, z):
        dx, dy = x - self.x, y - self.y
        fwd = dx * self.ch + dy * self.sh
        right = dx * self.sh - dy * self.ch
        up = z - self.z
        return right, fwd * self.cp - up * self.sp, fwd * self.sp + up * self.cp

    def horizon(self):
        return CENTER_Y - FOCAL * self.sp / self.cp


def clip_project(cam_pts):
    """Clip a camera-space polygon to the near plane and project to pixels."""
    out = []
    n = len(cam_pts)
    for i in range(n):
        a = cam_pts[i]
        b = cam_pts[(i + 1) % n]
        a_in, b_in = a[1] >= NEAR, b[1] >= NEAR
        if a_in:
            out.append(a)
        if a_in != b_in:
            t = (NEAR - a[1]) / (b[1] - a[1])
            out.append((a[0] + (b[0] - a[0]) * t, NEAR, a[2] + (b[2] - a[2]) * t))
    return [(CENTER_X + FOCAL * r / d, CENTER_Y - FOCAL * v / d) for r, d, v in out]


def _clip_segment(a, b):
    if a[1] < NEAR and b[1] < NEAR:
        return None
    if a[1] < NEAR or b[1] < NEAR:
        t = (NEAR - a[1]) / (b[1] - a[1])
        c = (a[0] + (b[0] - a[0]) * t, NEAR, a[2] + (b[2] - a[2]) * t)
        a, b = (c, b) if a[1] < NEAR else (a, c)
    return [(CENTER_X + FOCAL * p[0] / p[1], CENTER_Y - FOCAL * p[2] / p[1]) for p in (a, b)]


def _dashes(edge, offset, dashed, kind):
    out = []
    s, on, prev = 0.0, True, None
    while s <= edge.length + 1e-6:
        x, y, h = edge.sample(s)
        p = (x + math.sin(h) * offset, y - math.cos(h) * offset)
        if prev is not None and on:
            out.append((prev[0], prev[1], p[0], p[1], kind))
        prev = p
        s += DASH
        if dashed:
            on = not on
    return out


def _cam_np(cam, x, y, z):
    dx, dy = x - cam.x, y - cam.y
    fwd = dx * cam.ch + dy * cam.sh
    right = dx * cam.sh - dy * cam.ch
    up = z - cam.z
    return right, fwd * cam.cp - up * cam.sp, fwd * cam.sp + up * cam.cp


def _in_view(cam, pts, radius, max_dist):
    d = pts - (cam.x, cam.y)
    fwd = d[:, 0] * cam.ch + d[:, 1] * cam.sh
    side = np.abs(d[:, 0] * cam.sh - d[:, 1] * cam.ch)
    dist = np.hypot(d[:, 0], d[:, 1])
    return (fwd > -radius) & (side < fwd * 0.85 + radius + 2) & (dist < max_dist + radius), dist


def _ring(x, y, h, back, front, half):
    ch, sh = math.cos(h), math.sin(h)
    return [(x + ch * fx - sh * fy, y + sh * fx + ch * fy)
            for fx, fy in ((front, -half), (front, half), (back, half), (back, -half))]


def _fog_np(rgb, dist, pal):
    k = (np.minimum(1.0, dist / VIEW) ** 1.4 * 0.8)[:, None]
    return (rgb + (np.array(pal["sky_low"], dtype=float) - rgb) * k).astype(int)


class Renderer:
    def __init__(self, world):
        self.world = world
        self.b_center = np.array([(b.cx, b.cy) for b in world.buildings], dtype=float).reshape(-1, 2)
        self.b_radius = np.array([b.radius for b in world.buildings], dtype=float)
        self.b_top = np.array([b.base + b.height for b in world.buildings], dtype=float)
        self.b_colors = [self._building_color(b) for b in world.buildings]
        self.b_rgb = np.array(self.b_colors, dtype=float).reshape(-1, 3)
        self._ego = None
        self._build_faces()
        self._build_roads()
        self._build_marks()
        self._build_lamps()
        self._local_at = None

    def _local(self, cam):
        """Index subsets near the camera, refreshed only after it moves LOCAL_STEP metres."""
        at = self._local_at
        if at is None or math.hypot(cam.x - at[0], cam.y - at[1]) > LOCAL_STEP:
            c = np.array([cam.x, cam.y])

            def near(pts, reach):
                return np.nonzero(np.hypot(*(pts - c).T) < reach + LOCAL_STEP)[0] if len(pts) else np.zeros(0, int)
            self._local_at = (cam.x, cam.y)
            self._near_b = near(self.b_center, VIEW + self.b_radius)
            self._near_r = near(self.r_mid, ROAD_VIEW + 40)
            self._near_m = near((self.m_a + self.m_b) / 2, MARK_VIEW + DASH)
            self._near_l = near(self.lamps, LAMP_VIEW)
            self._near_s = near(self.s_mid, ROAD_VIEW + 40)
            self._near_c = near(self.c_mid, CROSS_VIEW + 10)
            self._near_t = near(self.trees, TREE_VIEW)
            mask = np.zeros(len(self.b_radius), bool)
            mask[self._near_b] = True
            self._near_f = np.nonzero(mask[self.f_bld])[0] if len(self.f_bld) else np.zeros(0, int)
        return self._near_b, self._near_r, self._near_m, self._near_f, self._near_l

    def _build_faces(self):
        rows = []
        for i, b in enumerate(self.world.buildings):
            ring = b.ring
            n = len(ring)
            for k in range(n):
                (ax, ay), (bx, by) = ring[k], ring[(k + 1) % n]
                nx, ny = by - ay, -(bx - ax)
                norm = math.hypot(nx, ny) or 1.0
                lam = max(0.0, (nx * SUN[0] + ny * SUN[1]) / norm)
                rows.append((ax, ay, bx, by, nx / norm, ny / norm, lam, i))
        f = np.array(rows, dtype=float).reshape(-1, 8)
        self.f_a, self.f_b = f[:, 0:2], f[:, 2:4]
        self.f_mid = (self.f_a + self.f_b) / 2
        self.f_n, self.f_lam = f[:, 4:6], f[:, 6]
        self.f_bld = f[:, 7].astype(int)
        kinds = np.array([b.kind for b in self.world.buildings], dtype=int).reshape(-1)
        self.f_landmark = kinds[self.f_bld] == LANDMARK if len(kinds) else np.zeros(0, bool)
        base = np.array([b.base for b in self.world.buildings], dtype=float).reshape(-1)
        self.f_z0 = base[self.f_bld] if len(base) else np.zeros(0)
        self.f_z1 = self.b_top[self.f_bld] if len(base) else np.zeros(0)

    def _build_roads(self):
        quads = [item[0] for item in self.world.road_quads]
        self.r_quad = np.array(quads, dtype=float).reshape(-1, 4, 2)
        self.r_mid = self.r_quad.mean(axis=1)
        self.r_rad = np.max(np.hypot(*(self.r_quad - self.r_mid[:, None, :]).transpose(2, 0, 1)), axis=1) \
            if len(quads) else np.zeros(0)
        self.r_highway = np.array([item[1] in HIGHWAYS for item in self.world.road_quads], dtype=bool)
        walks, curbs = [], []
        for pts, width, _two_way, cls, edge in self.world.roads:
            if cls in HIGHWAYS or edge is None or not edge.flags & EDGE_SIDEWALK:
                continue
            for sign in (-1, 1):
                inner = _offset_polyline(pts, sign * width / 2)
                outer = _offset_polyline(pts, sign * (width / 2 + SIDEWALK))
                for i in range(len(pts) - 1):
                    walks.append((inner[i], inner[i + 1], outer[i + 1], outer[i]))
                    curbs.append((inner[i][0], inner[i][1], inner[i + 1][0], inner[i + 1][1], 2))
        self.s_quad = np.array(walks, dtype=float).reshape(-1, 4, 2)
        self.s_mid = self.s_quad.mean(axis=1)
        self.s_rad = (np.max(np.hypot(*(self.s_quad - self.s_mid[:, None, :]).transpose(2, 0, 1)), axis=1)
                      if len(walks) else np.zeros(0))
        self._curbs = curbs
        stripes = []
        for cw in self.world.crosswalks:
            if cw.kind not in (1, 2):
                continue
            ch, sh = math.cos(cw.heading), math.sin(cw.heading)
            n = max(1, int(cw.width / CROSS_PITCH))
            for k in range(n):
                o = -cw.width / 2 + (k + 0.5) * cw.width / n
                cx, cy = cw.x + sh * o, cw.y - ch * o
                a, w = CROSS_DEPTH / 2, CROSS_PITCH * 0.25
                stripes.append([(cx + ch * fx + sh * fy, cy + sh * fx - ch * fy)
                                for fx, fy in ((-a, -w), (a, -w), (a, w), (-a, w))])
        self.c_quad = np.array(stripes, dtype=float).reshape(-1, 4, 2)
        self.c_mid = self.c_quad.mean(axis=1)
        self.c_rad = np.full(len(stripes), CROSS_DEPTH / 2 + 0.5)
        self.trees = np.array(self.world.trees, dtype=float).reshape(-1, 2)
        self.bus_stops = np.array(self.world.bus_stops, dtype=float).reshape(-1, 2)

    def _build_marks(self):
        segs = []
        for edge in self.world.edges:
            if edge.two_way and edge.twin is not None and edge.id > edge.twin.id:
                segs.extend(_dashes(edge, 0.0, False, 1))
            for k in range(1, edge.lanes):
                off = edge.lane_offset(k) + LANE_HALF if edge.two_way else edge.lane_offset(k) - LANE_HALF
                segs.extend(_dashes(edge, off, True, 0))
        segs.extend(self._curbs)
        m = np.array(segs, dtype=float).reshape(-1, 5)
        self.m_a, self.m_b, self.m_kind = m[:, 0:2], m[:, 2:4], m[:, 4].astype(int)

    def _build_lamps(self):
        """OSM street lamps, plus kerbside lamps along ways tagged lit=yes that have none mapped."""
        pts = list(self.world.lamps)
        mapped = Grid(32.0)
        for x, y in pts:
            mapped.add((x, y), x, y, x, y)
        for edge in self.world.edges:
            if not edge.flags & EDGE_LIT or (edge.twin is not None and edge.id > edge.twin.id):
                continue
            side = (edge.lanes + 0.5) * LANE_WIDTH if edge.two_way else (edge.lanes / 2 + 0.5) * LANE_WIDTH
            s, k = LAMP_SPACING / 2, 0
            while s < edge.length:
                x, y, h = edge.sample(s)
                off = side if k % 2 == 0 else -side
                lx, ly = x + math.sin(h) * off, y - math.cos(h) * off
                if not any(math.dist(p, (lx, ly)) < 15 for p in mapped.query(lx, ly, 15)):
                    pts.append((lx, ly))
                s += LAMP_SPACING
                k += 1
        self.lamps = np.array(pts, dtype=float).reshape(-1, 2)

    @staticmethod
    def _building_color(b):
        base = KIND_COLORS.get(b.kind, KIND_COLORS[0])
        jitter = ((b.seed * 2654435761) % 41) - 20
        return tuple(max(0, min(255, c + jitter)) for c in base)

    # --- frame ---

    def render(self, traffic, cam, hour=12.0, hud=True):
        pal = palette(hour)
        self._ego = traffic.ego
        image = Image.new("RGB", (WIDTH, HEIGHT), pal["ground"])
        draw = ImageDraw.Draw(image)
        self._sky(draw, cam, pal)
        self._ground(draw, cam, pal)
        self._markings(draw, cam, pal)
        night = self._night(pal)
        if night:
            image = self._glow(image, cam, traffic, night)
            draw = ImageDraw.Draw(image)
        self._path(draw, cam, traffic)
        self._objects(draw, cam, traffic, pal, hour)
        if hud:
            self._hud(image, draw, traffic)
        return image

    @staticmethod
    def _night(pal):
        """0 by day, 1 at full night."""
        return max(0.0, min(1.0, (1.0 - pal["light"]) / (1.0 - NIGHT["light"])))

    def _glow(self, image, cam, traffic, night):
        """Headlight beams and lamp pools brighten the ground additively."""
        mask = Image.new("L", (WIDTH, HEIGHT), 0)
        md = ImageDraw.Draw(mask)
        for i in self._lamps_in_view(cam):
            x, y = self.lamps[i]
            if (x - cam.x) * cam.ch + (y - cam.y) * cam.sh < LAMP_POOL + 4.0:
                continue
            for radius, level in ((LAMP_POOL, 16), (LAMP_POOL * 0.5, 34)):
                ring = [(x + radius * math.cos(a), y + radius * math.sin(a))
                        for a in np.linspace(0, 2 * math.pi, 10, endpoint=False)]
                poly = clip_project([cam.to_cam(px, py, 0.0) for px, py in ring])
                if len(poly) >= 3:
                    md.polygon(poly, fill=level)
        for veh in traffic.vehicles:
            x, y, h = veh.pose()
            # Cars behind the camera would wash the whole foreground.
            if math.hypot(x - cam.x, y - cam.y) > BEAM_VIEW or (x - cam.x) * cam.ch + (y - cam.y) * cam.sh < 2.0:
                continue
            ch, sh = math.cos(h), math.sin(h)
            # Oncoming beams would sweep across the near plane; those cars show their lamps instead.
            if ch * cam.ch + sh * cam.sh < 0.3:
                continue
            front = veh.length / 2
            for k, (near, far, width, level) in enumerate(((0.0, 0.45, 1.0, 120), (0.45, 1.0, 1.6, 70))):
                a, b = front + BEAM_LENGTH * near, front + BEAM_LENGTH * far
                wa, wb = 0.9 + width * near * 3, 0.9 + width * far * 3
                quad = [(x + ch * a + sh * wa, y + sh * a - ch * wa), (x + ch * b + sh * wb, y + sh * b - ch * wb),
                        (x + ch * b - sh * wb, y + sh * b + ch * wb), (x + ch * a - sh * wa, y + sh * a + ch * wa)]
                poly = clip_project([cam.to_cam(px, py, 0.0) for px, py in quad])
                if len(poly) >= 3:
                    md.polygon(poly, fill=level)
        glow = np.asarray(mask, dtype=float)[:, :, None] * (night / 255.0)
        base = np.asarray(image, dtype=float)
        out = base + glow * (np.array(BEAM_RGB, float) * 0.55)
        return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB")

    def _lamps_in_view(self, cam):
        near = self._local(cam)[4]
        if not len(near):
            return []
        keep, _dist = _in_view(cam, self.lamps[near], LAMP_POOL, LAMP_VIEW)
        return near[keep].tolist()

    def _fog(self, color, dist, pal):
        k = min(1.0, dist / VIEW) ** 1.4 * 0.8
        return _mix(color, pal["sky_low"], k)

    def _sky(self, draw, cam, pal):
        horizon = int(cam.horizon())
        for y in range(max(0, horizon + 2)):
            k = y / max(1, horizon + 1)
            draw.line([(0, y), (WIDTH - 1, y)], fill=_mix(pal["sky_top"], pal["sky_low"], k))

    def _visible(self, cam, x, y, radius):
        dx, dy = x - cam.x, y - cam.y
        fwd = dx * cam.ch + dy * cam.sh
        if fwd < -radius:
            return False
        side = abs(dx * cam.sh - dy * cam.ch)
        return side < fwd * 0.85 + radius + 2

    def _ground_poly(self, draw, cam, ring, color):
        pts = clip_project([cam.to_cam(x, y, 0.0) for x, y in ring])
        if len(pts) >= 3:
            draw.polygon(pts, fill=color)

    def _ground(self, draw, cam, pal):
        world = self.world
        fx, fy = cam.x + cam.ch * VIEW * 0.45, cam.y + cam.sh * VIEW * 0.45
        items = world.ground_grid.query(fx, fy, VIEW * 0.55)
        for kind in ("water", "island", "park"):
            for k, ring in items:
                if k == kind:
                    self._ground_poly(draw, cam, ring, pal[kind])
        self._roads(draw, cam, pal)

    def _roads(self, draw, cam, pal):
        self._quads(draw, cam, pal, self.s_quad, self.s_mid, self.s_rad, self._near_s_idx(cam), ROAD_VIEW,
                    np.array(pal["sidewalk"], float), 0.0)
        base = np.where(self.r_highway[:, None], np.array(pal["highway"], float), np.array(pal["road"], float)) \
            if len(self.r_highway) else np.zeros((0, 3))
        self._quads(draw, cam, pal, self.r_quad, self.r_mid, self.r_rad, self._local(cam)[1], ROAD_VIEW, base, 0.0)

    def _near_s_idx(self, cam):
        self._local(cam)
        return self._near_s

    def _quads(self, draw, cam, pal, quads, mids, rads, near, view, colors, z):
        """Ground quads near *cam*, painted far to near; *colors* is one RGB or one per quad."""
        if not len(near):
            return
        keep, dist = _in_view(cam, mids[near], rads[near], view)
        idx = near[keep]
        dist = dist[keep]
        if not len(idx):
            return
        q = quads[idx]
        r, d, v = _cam_np(cam, q[:, :, 0], q[:, :, 1], z)
        ok = (d >= NEAR).all(axis=1)
        dd = np.where(ok[:, None], d, 1.0)
        sx = CENTER_X + FOCAL * r / dd
        sy = CENTER_Y - FOCAL * v / dd
        rgb = colors[idx] if colors.ndim == 2 else np.broadcast_to(colors, (len(idx), 3))
        fill = [tuple(c) for c in _fog_np(rgb, dist, pal).tolist()]
        coords = np.stack([sx, sy], axis=2).tolist()
        for k in np.argsort(-dist).tolist():
            if ok[k]:
                draw.polygon([tuple(p) for p in coords[k]], fill=fill[k])
            else:
                poly = clip_project(list(zip(r[k].tolist(), d[k].tolist(), v[k].tolist())))
                if len(poly) >= 3:
                    draw.polygon(poly, fill=fill[k])

    def _markings(self, draw, cam, pal):
        near = self._local(cam)[2]
        if not len(near):
            return
        mid = (self.m_a[near] + self.m_b[near]) / 2
        keep, _dist = _in_view(cam, mid, DASH, MARK_VIEW)
        idx = near[keep]
        if not len(idx):
            return
        ra, da, va = _cam_np(cam, self.m_a[idx, 0], self.m_a[idx, 1], 0.02)
        rb, db, vb = _cam_np(cam, self.m_b[idx, 0], self.m_b[idx, 1], 0.02)
        ok = (da >= NEAR) & (db >= NEAR)
        da, db = np.where(ok, da, 1.0), np.where(ok, db, 1.0)
        seg = np.stack([CENTER_X + FOCAL * ra / da, CENTER_Y - FOCAL * va / da,
                        CENTER_X + FOCAL * rb / db, CENTER_Y - FOCAL * vb / db], axis=1)[ok].tolist()
        kinds = self.m_kind[idx][ok].tolist()
        colors = (pal["mark"], pal["yellow"], pal["curb"])
        for (x0, y0, x1, y1), kind in zip(seg, kinds):
            draw.line([(x0, y0), (x1, y1)], fill=colors[kind])
        self._local(cam)
        self._quads(draw, cam, pal, self.c_quad, self.c_mid, self.c_rad, self._near_c, CROSS_VIEW,
                    np.array(pal["mark"], float), 0.02)

    def _path(self, draw, cam, traffic):
        pts = traffic.planned_path()
        if len(pts) < 2:
            return
        half = PATH_WIDTH / 2
        for i in range(len(pts) - 1):
            (ax, ay), (bx, by) = pts[i], pts[i + 1]
            dx, dy = bx - ax, by - ay
            norm = math.hypot(dx, dy) or 1.0
            nx, ny = dy / norm * half, -dx / norm * half
            quad = [(ax - nx, ay - ny), (bx - nx, by - ny), (bx + nx, by + ny), (ax + nx, ay + ny)]
            fade = 1.0 - i / len(pts) * 0.6
            color = tuple(int(c * fade) for c in PATH)
            poly = clip_project([cam.to_cam(x, y, 0.03) for x, y in quad])
            if len(poly) >= 3:
                draw.polygon(poly, fill=color)

    # --- buildings, cars and signals, painted far to near ---

    def _objects(self, draw, cam, traffic, pal, hour):
        others = []
        lead = self._lead(traffic)
        for veh in traffic.vehicles:
            x, y, h = veh.pose()
            dist = math.hypot(x - cam.x, y - cam.y)
            if dist < CAR_VIEW and self._visible(cam, x, y, veh.length):
                others.append((dist, veh.kind, (veh, x, y, h, veh is lead)))
        for p in getattr(traffic, "peds", ()):
            x, y = p.pose()
            dist = math.hypot(x - cam.x, y - cam.y)
            if dist < PED_VIEW and self._visible(cam, x, y, 1.0):
                others.append((dist, "ped", (p, x, y)))
        if len(self.bus_stops):
            keep, dist = _in_view(cam, self.bus_stops, 1.0, STOP_VIEW)
            for (x, y), ds in zip(self.bus_stops[keep].tolist(), dist[keep].tolist()):
                others.append((ds, "stop", (x, y)))
        for node in self.world.signal_grid.query(cam.x + cam.ch * SIGNAL_VIEW * 0.5,
                                                 cam.y + cam.sh * SIGNAL_VIEW * 0.5, SIGNAL_VIEW * 0.6):
            if not node.ins:
                continue
            dist = math.hypot(node.x - cam.x, node.y - cam.y)
            if dist < SIGNAL_VIEW and self._visible(cam, node.x, node.y, 2.0):
                others.append((dist, "signal", node))
        for i in self._lamps_in_view(cam):
            x, y = self.lamps[i]
            others.append((math.hypot(x - cam.x, y - cam.y), "lamp", (x, y)))
        near_t = self._near_t
        if len(near_t):
            keep, dist = _in_view(cam, self.trees[near_t], TREE_RADIUS, TREE_VIEW)
            for i, dt in zip(near_t[keep].tolist(), dist[keep].tolist()):
                others.append((dt, "tree", tuple(self.trees[i])))
        others.sort(key=lambda it: -it[0])
        pending = iter(others)
        nxt = next(pending, None)

        def flush(limit):
            nonlocal nxt
            while nxt is not None and nxt[0] > limit:
                dist, kind, obj = nxt
                if kind == "car":
                    self._car(draw, cam, *obj, dist, pal)
                elif kind == "bus":
                    self._bus(draw, cam, *obj, dist, pal)
                elif kind == "scooter":
                    self._scooter(draw, cam, *obj, dist, pal)
                elif kind == "ped":
                    self._person(draw, cam, *obj, dist, pal)
                elif kind == "stop":
                    self._bus_stop(draw, cam, *obj, dist, pal)
                elif kind == "lamp":
                    self._lamp(draw, cam, *obj, dist, pal)
                elif kind == "tree":
                    self._tree(draw, cam, *obj, dist, pal)
                else:
                    self._signal(draw, cam, obj, traffic, dist)
                nxt = next(pending, None)

        for bdist, b, faces in self._building_faces(cam, pal):
            flush(bdist)
            for poly, color, stripes in faces:
                draw.polygon(poly, fill=color)
                for seg, stripe in stripes:
                    draw.line(seg, fill=stripe)
            self._roof(draw, cam, b, bdist, pal)
        flush(-1.0)

    def _building_faces(self, cam, pal):
        """[(distance, building, [(polygon, colour, stripes)])], far to near."""
        near_b, _r, _m, near_f, _l = self._local(cam)
        if not len(near_b):
            return []
        keep = np.zeros(len(self.b_radius), bool)
        bdist = np.zeros(len(self.b_radius))
        vis, dist_b = _in_view(cam, self.b_center[near_b], self.b_radius[near_b], VIEW)
        top = self.b_top[near_b]
        vis &= (dist_b < SHORT_FAR) | (top > 22.0)
        vis &= top * FOCAL / np.maximum(dist_b, 1.0) > 0.6
        keep[near_b] = vis
        bdist[near_b] = dist_b
        fb = self.f_bld
        f_mid = self.f_mid[near_f]
        front = (self.f_n[near_f] * (np.array([cam.x, cam.y]) - f_mid)).sum(axis=1) > 0
        sel = near_f[keep[fb[near_f]] & front]
        if not len(sel):
            return []
        a, b = self.f_a[sel], self.f_b[sel]
        z0, z1 = self.f_z0[sel], self.f_z1[sel]
        xs = np.stack([a[:, 0], b[:, 0], b[:, 0], a[:, 0]], axis=1)
        ys = np.stack([a[:, 1], b[:, 1], b[:, 1], a[:, 1]], axis=1)
        zs = np.stack([z0, z0, z1, z1], axis=1)
        r, d, v = _cam_np(cam, xs, ys, zs)
        ok = (d >= NEAR).all(axis=1)
        dd = np.where(ok[:, None], d, 1.0)
        coords = np.stack([CENTER_X + FOCAL * r / dd, CENTER_Y - FOCAL * v / dd], axis=2).tolist()
        fdist = np.hypot(*(self.f_mid[sel] - (cam.x, cam.y)).T)
        light = np.where(self.f_landmark[sel], max(pal["light"], FLOODLIGHT), pal["light"])
        shade = ((0.5 + 0.5 * self.f_lam[sel]) * light)[:, None]
        colors = _fog_np(self.b_rgb[fb[sel]] * shade, fdist, pal).tolist()
        bld = fb[sel]
        order = np.lexsort((-fdist, bld, -bdist[bld])).tolist()
        buildings = self.world.buildings
        out = []
        current = None
        rl, dl, vl = r.tolist(), d.tolist(), v.tolist()
        fd_l, bld_l, z0_l, z1_l = fdist.tolist(), bld.tolist(), z0.tolist(), z1.tolist()
        width_l = np.hypot(*(b - a).T).tolist()
        sel_l = sel.tolist()
        for k in order:
            bi = bld_l[k]
            if current is None or current[1] is not buildings[bi]:
                current = (float(bdist[bi]), buildings[bi], [])
                out.append(current)
            color = tuple(colors[k])
            if ok[k]:
                poly = [tuple(p) for p in coords[k]]
            else:
                poly = clip_project(list(zip(rl[k], dl[k], vl[k])))
                if len(poly) < 3:
                    continue
            stripes = []
            b_obj = current[1]
            if ok[k] and fd_l[k] < 150 and b_obj.height > 6:
                stripes = self._stripes(b_obj, rl[k], dl[k], vl[k], z0_l[k], z1_l[k], fd_l[k], color, pal,
                                        width_l[k], sel_l[k])
            current[2].append((poly, color, stripes))
        return out

    def _stripes(self, b, r, d, v, z0, z1, fd, color, pal, width, face):
        """Floor lines across a wall, or lit windows at night; camera-space values are linear on a wall."""
        spacing = FLOOR * (1 if fd < 70 else 2)
        span = z1 - z0
        out = []
        z = z0 + spacing * 0.6
        k = 0
        windows = pal["windows"]
        panes = windows or fd < WINDOW_VIEW
        if panes:
            screen = abs(FOCAL * (r[1] / d[1] - r[0] / d[0]))
            cols = max(1, min(int(width / WINDOW), int(screen / 2)))
        if windows:
            lit_rgb = self._fog(_mix((250, 200, 110), color, 0.3), fd, pal)
        else:
            glass = _mix(color, (40, 60, 90) if b.kind == 2 else (28, 30, 36), 0.45)
        while z < z1 - 1.0:
            f = (z - z0) / span
            ra, da, va = r[0], d[0] + (d[3] - d[0]) * f, v[0] + (v[3] - v[0]) * f
            rb, db, vb = r[1], d[1] + (d[2] - d[1]) * f, v[1] + (v[2] - v[1]) * f
            if panes:
                for j in range(cols):
                    if windows and (face * 131 + k * 17 + j * 29 + b.seed * 7) % 11 >= 5:
                        continue
                    u0, u1 = (j + 0.2) / cols, (j + 0.8) / cols
                    p = [(ra + (rb - ra) * u, da + (db - da) * u, va + (vb - va) * u) for u in (u0, u1)]
                    out.append(([(CENTER_X + FOCAL * pr / pd, CENTER_Y - FOCAL * pv / pd) for pr, pd, pv in p],
                                lit_rgb if windows else glass))
            else:
                seg = [(CENTER_X + FOCAL * ra / da, CENTER_Y - FOCAL * va / da),
                       (CENTER_X + FOCAL * rb / db, CENTER_Y - FOCAL * vb / db)]
                out.append((seg, _mix(color, (30, 40, 60) if b.kind == 2 else (20, 20, 20), 0.35)))
            z += spacing
            k += 1
        return out

    def _roof(self, draw, cam, b, dist, pal):
        z1 = b.base + b.height
        if cam.z <= z1 and b.kind != LANDMARK:
            return
        top = clip_project([cam.to_cam(x, y, z1) for x, y in b.ring])
        if len(top) >= 3:
            light = max(pal["light"], FLOODLIGHT) if b.kind == LANDMARK else pal["light"]
            roof = tuple(int(c * (0.9 if b.kind == LANDMARK else 0.75) * light) for c in self.b_colors[b.seed])
            draw.polygon(top, fill=self._fog(roof, dist, pal))

    def _lead(self, traffic):
        ego = traffic.ego
        best = None
        for o in traffic.npcs:
            if o.edge is ego.edge and o.s > ego.s and abs(o.lane_pos - ego.lane_pos) < 0.7:
                if best is None or o.s < best.s:
                    best = o
        if best is None and ego.route:
            nxt = ego.route[0]
            for o in traffic.npcs:
                if o.edge is nxt and abs(o.lane_pos - min(ego.lane, nxt.lanes - 1)) < 0.7:
                    if best is None or o.s < best.s:
                        best = o
        return best

    def _car(self, draw, cam, veh, x, y, h, is_lead, dist, pal):
        """A two-tier car: body, then a glass cabin; the ego gets a Model 3 style fastback."""
        ch, sh = math.cos(h), math.sin(h)
        hl, hw = veh.length / 2, CAR_WIDTH / 2

        def ring(back, front, half):
            return [(x + ch * fx - sh * fy, y + sh * fx + ch * fy)
                    for fx, fy in ((front, -half), (front, half), (back, half), (back, -half))]

        is_ego = veh is self._ego
        base = EGO if is_ego else veh.color
        light = max(pal["light"], 0.55)
        outline = LEAD if is_lead else None
        braking = veh.accel < -0.8 or veh.v < 0.3
        night = pal["windows"]
        body = ring(-hl, hl, hw)
        if is_ego:
            cabin_lo, cabin_hi = ring(-hl * 0.78, hl * 0.30, hw * 0.88), ring(-hl * 0.42, hl * 0.05, hw * 0.74)
        else:
            cabin_lo, cabin_hi = ring(-hl * 0.70, hl * 0.35, hw * 0.88), ring(-hl * 0.55, hl * 0.15, hw * 0.78)
        glass = tuple(int(g + (c - g) * 0.12) for g, c in zip(GLASS, base))
        for i, poly, lam in self._frustum(cam, body, body, 0.18, BODY_TOP):
            color = tuple(int(c * (0.55 + 0.45 * lam) * light) for c in base)
            draw.polygon(poly, fill=self._fog(color, dist, pal), outline=outline)
            if i == 2:
                self._tail_lights(draw, cam, body[2], body[3], dist, night, braking)
            elif i == 0 and night:
                self._head_lights(draw, cam, body[0], body[1])
        deck = clip_project([cam.to_cam(px, py, BODY_TOP) for px, py in body])
        if len(deck) >= 3:
            draw.polygon(deck, fill=self._fog(tuple(int(c * 0.9 * light) for c in base), dist, pal))
        top_z = CAR_HEIGHT
        for i, poly, lam in self._frustum(cam, cabin_lo, cabin_hi, BODY_TOP, top_z):
            color = tuple(int(c * (0.6 + 0.4 * lam) * light) for c in glass)
            draw.polygon(poly, fill=self._fog(color, dist, pal))
            if i == 2 and is_ego and braking:
                self._high_stop(draw, cam, cabin_hi[2], cabin_hi[3])
        roof = clip_project([cam.to_cam(px, py, top_z) for px, py in cabin_hi])
        if len(roof) >= 3:
            color = glass if is_ego else tuple(int(c * 0.85 * light) for c in base)
            draw.polygon(roof, fill=self._fog(color, dist, pal), outline=outline)

    def _bus(self, draw, cam, veh, x, y, h, is_lead, dist, pal):
        """A tall white box with a dark window band down both sides."""
        body = _ring(x, y, h, -veh.length / 2, veh.length / 2, BUS_WIDTH / 2)
        light = max(pal["light"], 0.55)
        outline = LEAD if is_lead else None
        braking = veh.accel < -0.8 or veh.v < 0.3
        night = pal["windows"]
        for i, poly, lam in self._frustum(cam, body, body, 0.3, BUS_HEIGHT):
            color = tuple(int(c * (0.55 + 0.45 * lam) * light) for c in veh.color)
            draw.polygon(poly, fill=self._fog(color, dist, pal), outline=outline)
            if i == 2:
                self._tail_lights(draw, cam, body[2], body[3], dist, night, braking)
            elif i == 0 and night:
                self._head_lights(draw, cam, body[0], body[1])
        glass = (150, 140, 90) if night else GLASS
        for _i, poly, lam in self._frustum(cam, body, body, *BUS_GLASS):
            draw.polygon(poly, fill=self._fog(tuple(int(c * (0.7 + 0.3 * lam)) for c in glass), dist, pal))
        roof = clip_project([cam.to_cam(px, py, BUS_HEIGHT) for px, py in body])
        if len(roof) >= 3:
            draw.polygon(roof, fill=self._fog(tuple(int(c * 0.8 * light) for c in veh.color), dist, pal),
                         outline=outline)

    def _scooter(self, draw, cam, veh, x, y, h, is_lead, dist, pal):
        """A low deck with a standing rider."""
        deck = _ring(x, y, h, -veh.length / 2, veh.length / 2, SCOOTER_WIDTH / 2)
        for _i, poly, lam in self._frustum(cam, deck, deck, 0.1, 0.3):
            draw.polygon(poly, fill=self._fog(tuple(int(c * (0.5 + 0.5 * lam)) for c in (70, 72, 78)), dist, pal))
        braking = veh.accel < -0.8 or veh.v < 0.3
        if braking or pal["windows"]:
            p = self._px(cam, x - math.cos(h) * veh.length / 2, y - math.sin(h) * veh.length / 2, 0.4)
            if p:
                draw.point(p, fill=(255, 40, 30) if braking else (180, 20, 14))
        self._figure(draw, cam, x, y, 0.3, RIDER_TOP, RIDER_WIDTH, veh.color, dist, pal)

    def _person(self, draw, cam, ped, x, y, dist, pal):
        self._figure(draw, cam, x, y, 0.0, PED_HEIGHT, RIDER_WIDTH, ped.color, dist, pal)

    def _figure(self, draw, cam, x, y, z0, z1, width, shirt, dist, pal):
        """A camera-facing person: dark legs, a shirt, a head."""
        foot = self._px(cam, x, y, z0)
        top = self._px(cam, x, y, z1)
        if not foot or not top:
            return
        light = max(pal["light"], 0.45)
        half = max(0.0, FOCAL * width / max(cam.to_cam(x, y, z0)[1], NEAR) / 2 - 0.5)
        span = foot[1] - top[1]
        hip, neck = foot[1] - span * 0.47, top[1] + span * 0.13
        legs = self._fog(tuple(int(c * light) for c in (40, 42, 56)), dist, pal)
        body = self._fog(tuple(int(c * light) for c in shirt), dist, pal)
        head = self._fog(tuple(int(c * light) for c in SKIN), dist, pal)
        cx = (foot[0] + top[0]) / 2
        if span < 2.0:
            draw.line([foot, top], fill=body)
            return
        draw.rectangle([cx - half, hip, cx + half, foot[1]], fill=legs)
        draw.rectangle([cx - half, neck, cx + half, hip], fill=body)
        draw.rectangle([cx - half * 0.6, top[1], cx + half * 0.6, neck], fill=head)

    def _bus_stop(self, draw, cam, x, y, dist, pal):
        seg = _clip_segment(cam.to_cam(x, y, 0.0), cam.to_cam(x, y, STOP_POLE))
        if not seg:
            return
        draw.line(seg, fill=self._fog((150, 150, 156), dist, pal))
        hx, hy = seg[1]
        sign = self._fog(tuple(int(c * max(pal["light"], 0.5)) for c in STOP_SIGN), dist, pal)
        if dist < 40:
            draw.rectangle([hx, hy, hx + 1, hy + 1], fill=sign)
        else:
            draw.point((hx, hy), fill=sign)

    def _frustum(self, cam, lo, hi, z0, z1):
        """Visible side faces (index, polygon, sun) of a box whose top ring may be inset."""
        faces = []
        for i in range(4):
            (ax, ay), (bx, by) = lo[i], lo[(i + 1) % 4]
            nx, ny = by - ay, -(bx - ax)
            mx, my = (ax + bx) / 2, (ay + by) / 2
            if nx * (cam.x - mx) + ny * (cam.y - my) <= 0:
                continue
            norm = math.hypot(nx, ny) or 1.0
            lam = max(0.0, (nx * SUN[0] + ny * SUN[1]) / norm)
            (cx, cy), (dx, dy) = hi[(i + 1) % 4], hi[i]
            poly = clip_project([cam.to_cam(ax, ay, z0), cam.to_cam(bx, by, z0),
                                 cam.to_cam(cx, cy, z1), cam.to_cam(dx, dy, z1)])
            if len(poly) >= 3:
                faces.append((math.hypot(mx - cam.x, my - cam.y), i, poly, lam))
        faces.sort(key=lambda f: -f[0])
        return [(i, poly, lam) for _d, i, poly, lam in faces]

    @staticmethod
    def _px(cam, x, y, z):
        r, d, v = cam.to_cam(x, y, z)
        if d <= NEAR:
            return None
        return CENTER_X + FOCAL * r / d, CENTER_Y - FOCAL * v / d

    def _tail_lights(self, draw, cam, a, b, dist, night, braking):
        """Red lamps at both rear corners: dim lenses by day, running lights at night, bright on the brake."""
        if braking:
            color = (255, 40, 30)
        elif night:
            color = (180, 20, 14)
        elif dist < 40:
            color = (120, 24, 22)
        else:
            return
        for f0, f1 in ((0.04, 0.3), (0.7, 0.96)):
            p = self._px(cam, a[0] + (b[0] - a[0]) * f0, a[1] + (b[1] - a[1]) * f0, 0.62)
            q = self._px(cam, a[0] + (b[0] - a[0]) * f1, a[1] + (b[1] - a[1]) * f1, 0.62)
            if p and q:
                draw.line([p, q], fill=color)

    def _head_lights(self, draw, cam, a, b):
        for f in (0.15, 0.85):
            p = self._px(cam, a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, 0.6)
            if p:
                draw.point(p, fill=BEAM_RGB)

    def _high_stop(self, draw, cam, a, b):
        p = self._px(cam, a[0] + (b[0] - a[0]) * 0.4, a[1] + (b[1] - a[1]) * 0.4, CAR_HEIGHT - 0.05)
        q = self._px(cam, a[0] + (b[0] - a[0]) * 0.6, a[1] + (b[1] - a[1]) * 0.6, CAR_HEIGHT - 0.05)
        if p and q:
            draw.line([p, q], fill=(255, 40, 30))

    def _tree(self, draw, cam, x, y, dist, pal):
        """A street tree: trunk plus a canopy disc that faces the camera."""
        r, d, v = cam.to_cam(x, y, TREE_TOP)
        if d <= NEAR + TREE_RADIUS:
            return
        cx, cy = CENTER_X + FOCAL * r / d, CENTER_Y - FOCAL * v / d
        if dist < 60:
            seg = _clip_segment(cam.to_cam(x, y, 0.0), cam.to_cam(x, y, TREE_TRUNK))
            if seg:
                draw.line(seg, fill=self._fog(pal["trunk"], dist, pal))
        rad = FOCAL * TREE_RADIUS / d
        jitter = (int(x * 7 + y * 13) % 5 - 2) * 4
        color = self._fog(tuple(max(0, c + jitter) for c in pal["tree"]), dist, pal)
        if rad < 0.8:
            draw.point((cx, cy), fill=color)
            return
        draw.ellipse([cx - rad, cy - rad * 0.85, cx + rad, cy + rad * 0.85], fill=color)
        if rad > 2.5:
            hi = self._fog(_mix(pal["tree"], (120, 170, 80), 0.25 * pal["light"]), dist, pal)
            draw.ellipse([cx - rad * 0.5, cy - rad * 0.7, cx + rad * 0.2, cy - rad * 0.1], fill=hi)

    def _lamp(self, draw, cam, x, y, dist, pal):
        seg = _clip_segment(cam.to_cam(x, y, 0.0), cam.to_cam(x, y, LAMP_HEIGHT))
        if not seg:
            return
        if dist < 70:
            draw.line(seg, fill=self._fog((60, 62, 66), dist, pal))
        if pal["windows"]:
            hx, hy = seg[1]
            if dist < 35:
                draw.rectangle([hx - 1, hy, hx, hy], fill=LAMP_RGB)
            else:
                draw.point((hx, hy), fill=LAMP_RGB)

    def _signal(self, draw, cam, node, traffic, dist):
        heading = cam.heading
        state = self.world.signal_state(node, heading, traffic.t)
        pole = cam.to_cam(node.x, node.y, 0.0)
        head = cam.to_cam(node.x, node.y, 5.5)
        seg = _clip_segment(pole, head)
        if not seg:
            return
        draw.line(seg, fill=(70, 70, 70))
        (hx, hy) = seg[1]
        color = SIGNAL_RGB[state]
        if dist < 45:
            draw.rectangle([hx - 1, hy - 1, hx, hy], fill=color)
        else:
            draw.point((hx, hy), fill=color)

    # --- HUD and overview ---

    def _hud(self, image, draw, traffic):
        ego = traffic.ego
        t = traffic.t
        draw.rectangle([0, 0, WIDTH - 1, 6], fill=HUD_BG)
        mph = str(int(round(ego.v / 0.44704)))
        waiting = ego.reason in ("RED", "YELLOW") and ego.v < 6
        speed_color = SIGNAL_RGB["red" if ego.reason == "RED" else "yellow"] if waiting else HUD_TEXT
        x = 1 + SPEED_SLOT - _tiny_width(mph)
        x += _tiny(image, mph, x, 1, speed_color) + 1
        x += _tiny(image, "MPH", x, 1, HUD_DIM) + 2
        dest = traffic.destination or "CRUISE"
        if t - traffic.arrived_at < 3.0:
            dest, color = "ARRIVED", SIGNAL_RGB["green"]
        else:
            color = PATH
        _marquee(image, dest, x, WIDTH - 1, 1, color, t, align="right")
        draw.rectangle([0, HEIGHT - 7, WIDTH - 1, HEIGHT - 1], fill=HUD_BG)
        y = HEIGHT - 6
        if int(t) % 30 >= 27:
            _tiny(image, CREDIT, (WIDTH - _tiny_width(CREDIT)) // 2, y, HUD_DIM)
            return
        turn = next_turn(ego)
        if turn is not None and turn[1] <= TURN_AHEAD:
            kind, metres, street = turn
            rows = ARROW[TURN_LEFT if kind == TURN_LEFT else -TURN_LEFT]
            for ry, row in enumerate(rows):
                for rx, bit in enumerate(row):
                    if bit == "1":
                        image.putpixel((1 + rx, y + ry), PATH)
            x = 7 + _tiny(image, distance_label(metres), 7, y, HUD_TEXT) + 2
            _marquee(image, street, x, WIDTH - 1, y, PATH, t, align="left")
            return
        name = ego.edge.name or ("RAMP" if ego.edge.cls.endswith("_link") else "")
        _marquee(image, name, 1, WIDTH - 1, y, HUD_TEXT, t)

    def overview(self, traffic, hour=12.0):
        """Top-down map of the planned trip with the route in blue."""
        pal = palette(hour)
        ego = traffic.ego
        ex, ey, _ = ego.pose()
        pts = [(ex, ey)] + [(e.b.x, e.b.y) for e in ego.route]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        span = max(max(xs) - min(xs), max(ys) - min(ys), 300.0) * 1.25
        scale = (WIDTH - 4) / span

        def px(x, y):
            return (WIDTH / 2 + (x - cx) * scale, HEIGHT / 2 + 2 - (y - cy) * scale)

        image = Image.new("RGB", (WIDTH, HEIGHT), pal["ground"])
        draw = ImageDraw.Draw(image)
        world = self.world
        for kind in ("water", "island", "park"):
            polys = {"water": world.water, "island": world.islands, "park": world.parks}[kind]
            for ring in polys:
                draw.polygon([px(*p) for p in ring], fill=pal[kind])
        dim = _mix(pal["mark"], pal["ground"], 0.5)
        for road_pts, _w, _tw, cls, _edge in world.roads:
            color = pal["mark"] if cls in ("motorway", "trunk", "primary") else dim
            draw.line([px(*p) for p in road_pts], fill=color)
        route = [(ex, ey)]
        for e in ego.route:
            route.extend(e.pts[1:])
        draw.line([px(*p) for p in route], fill=PATH, width=2)
        gx, gy = px(*route[-1])
        draw.rectangle([gx - 1, gy - 1, gx + 1, gy + 1], fill=SIGNAL_RGB["green"])
        sx, sy = px(ex, ey)
        draw.rectangle([sx - 1, sy - 1, sx + 1, sy + 1], fill=EGO)
        draw.rectangle([0, 0, WIDTH - 1, 6], fill=HUD_BG)
        dest = (traffic.destination or "CRUISE")[:16]
        _tiny(image, dest, max(0, (WIDTH - _tiny_width(dest)) // 2), 1, PATH)
        draw.rectangle([0, HEIGHT - 7, WIDTH - 1, HEIGHT - 1], fill=HUD_BG)
        _tiny(image, CREDIT, (WIDTH - _tiny_width(CREDIT)) // 2, HEIGHT - 6, HUD_DIM)
        return image
