#!/usr/bin/env python3
"""Build the compact downtown Austin map used by src/display/austin_drive.

Runs on a dev machine, not the Pi. Downloads OpenStreetMap tiles from the
public API (cached), keeps buildings, drivable roads, signals, water and parks
inside the bounds, and writes a gzipped JSON in local metres.

Map data (c) OpenStreetMap contributors, ODbL 1.0. The output is a derived
database and stays under the ODbL.

Also uses City of Austin Open Data (data.austintexas.gov, public): Traffic
Signals (p53x-x73x) for retiming zones, leading pedestrian intervals and
pedestrian hybrid beacons, and Radar Traffic Counts (i626-g7ub) for the hourly
traffic profile.

    python scripts/build_austin_map.py                 # I-35 to Lamar, river to the Capitol
    python scripts/build_austin_map.py --west -97.770  # stretch west to MoPac
"""

import argparse
import gzip
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

API = "https://api.openstreetmap.org/api/0.6"
USER_AGENT = "LED_MATRIX-Project austin_drive map builder (one-off, cached)"
LAKE_RELATION = 32671
TILE_LON, TILE_LAT = 0.010, 0.0075
MARGIN = 0.0012
QUANT = 2  # coordinates stored in half metres

CITY = "https://data.austintexas.gov/resource"
CITY_SIGNALS = "p53x-x73x"
CITY_RADAR = "i626-g7ub"
# Radar detectors on the edge of the downtown map: Cesar Chavez at I-35,
# Congress at Barton Springs and N Lamar at 15th.
RADAR_SITES = ("CESAR CHAVEZIH 35 WSR", "CONGRESSBARTON SPRINGS", "N Lamar15th")

DEFAULT_BOUNDS = {"south": 30.2552, "north": 30.2785, "west": -97.7575, "east": -97.7300}
ORIGIN = (30.2747, -97.7404)  # Texas State Capitol

DRIVABLE = {
    "motorway": 55, "motorway_link": 35, "trunk": 45, "trunk_link": 30,
    "primary": 35, "primary_link": 30, "secondary": 30, "secondary_link": 25,
    "tertiary": 30, "tertiary_link": 25, "residential": 25, "unclassified": 25,
    "living_street": 15,
}
CLASS_CODE = {k: i for i, k in enumerate(DRIVABLE)}
ONEWAY_BY_DEFAULT = {"motorway", "motorway_link", "trunk_link", "primary_link"}

KIND_GENERIC, KIND_HOUSE, KIND_TOWER, KIND_LANDMARK, KIND_GARAGE, KIND_CIVIC = range(6)
HOUSE_TYPES = {"house", "residential", "detached", "terrace", "garage", "shed", "hut"}
CIVIC_TYPES = {"government", "church", "cathedral", "civic", "public", "university", "school", "museum"}
DEFAULT_HEIGHT = {KIND_HOUSE: 7.0, KIND_GARAGE: 14.0, KIND_CIVIC: 14.0, KIND_GENERIC: 10.0}

LANDMARKS = [
    ("CAPITOL", 30.2735, -97.7404),
    ("CONGRESS BRIDGE", 30.2610, -97.7451),
    ("RAINEY ST", 30.2580, -97.7385),
    ("6TH STREET", 30.2673, -97.7396),
    ("REPUBLIC SQ", 30.2685, -97.7477),
    ("CITY HALL", 30.2650, -97.7470),
    ("2ND STREET", 30.2650, -97.7455),
    ("SEAHOLM", 30.2685, -97.7535),
    ("CONVENTION CTR", 30.2640, -97.7395),
    ("SOUTH SHORE", 30.2585, -97.7470),
    ("WALLER CREEK", 30.2700, -97.7365),
    ("WEST 12TH", 30.2725, -97.7500),
]


# --- projection ---------------------------------------------------------------------

class Projection:
    def __init__(self, lat0, lon0):
        self.lat0, self.lon0 = lat0, lon0
        self.kx = 111320.0 * math.cos(math.radians(lat0))
        self.ky = 110540.0

    def __call__(self, lat, lon):
        return ((lon - self.lon0) * self.kx, (lat - self.lat0) * self.ky)


# --- download ---------------------------------------------------------------------------

def _get(url, path):
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        return path
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as resp, open(path, "wb") as fh:
                fh.write(resp.read())
            return path
        except Exception as e:  # noqa: BLE001 - retry transient API errors
            print(f"  retry {attempt + 1} for {url}: {e}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"could not download {url}")


def fetch_tiles(bounds, cache):
    os.makedirs(cache, exist_ok=True)
    s, n = bounds["south"] - MARGIN, bounds["north"] + MARGIN
    w, e = bounds["west"] - MARGIN, bounds["east"] + MARGIN
    paths = []
    lat = s
    while lat < n:
        lon = w
        while lon < e:
            box = (round(lon, 5), round(lat, 5), round(min(lon + TILE_LON, e), 5), round(min(lat + TILE_LAT, n), 5))
            path = os.path.join(cache, "tile_%s_%s_%s_%s.osm" % box)
            print("tile", box)
            paths.append(_get(f"{API}/map?bbox={box[0]},{box[1]},{box[2]},{box[3]}", path))
            lon += TILE_LON
        lat += TILE_LAT
    paths.append(_get(f"{API}/relation/{LAKE_RELATION}/full", os.path.join(cache, "lake.osm")))
    return paths


def fetch_city(bounds, cache):
    """City of Austin signal inventory and radar volumes (cached JSON)."""
    os.makedirs(cache, exist_ok=True)
    box = f"within_box(location,{bounds['north']},{bounds['west']},{bounds['south']},{bounds['east']})"
    signals = _get(f"{CITY}/{CITY_SIGNALS}.json?" + urllib.parse.urlencode({"$where": box, "$limit": 2000}),
                   os.path.join(cache, "city_signals.json"))
    sites = ",".join(f"'{s}'" for s in RADAR_SITES)
    radar = _get(f"{CITY}/{CITY_RADAR}.json?" + urllib.parse.urlencode({
        "$select": "hour,day_of_week,avg(volume) as v,count(*) as n",
        "$where": f"intname in ({sites})", "$group": "hour,day_of_week", "$limit": 500}),
        os.path.join(cache, "radar_profile.json"))
    return signals, radar


def traffic_profile(rows):
    """Mean 15-minute volume by hour, weekday and weekend, scaled so the busiest hour is 1."""
    sums = {False: [0.0] * 24, True: [0.0] * 24}
    counts = {False: [0] * 24, True: [0] * 24}
    for r in rows:
        hour, weekend, n = int(r["hour"]), int(r["day_of_week"]) in (0, 6), int(r["n"])
        sums[weekend][hour] += float(r["v"]) * n
        counts[weekend][hour] += n
    mean = {k: [s / c if c else 0.0 for s, c in zip(sums[k], counts[k])] for k in sums}
    peak = max(mean[False] + mean[True]) or 1.0
    return {"weekday": [round(v / peak, 2) for v in mean[False]],
            "weekend": [round(v / peak, 2) for v in mean[True]]}


# --- parsing --------------------------------------------------------------------------

def parse(paths):
    nodes, node_tags, ways, relations = {}, {}, {}, {}
    for path in paths:
        root = ET.parse(path).getroot()
        for el in root:
            tags = {t.get("k"): t.get("v") for t in el.findall("tag")}
            if el.tag == "node":
                nodes[el.get("id")] = (float(el.get("lat")), float(el.get("lon")))
                if tags:
                    node_tags[el.get("id")] = tags
            elif el.tag == "way":
                ways[el.get("id")] = ([nd.get("ref") for nd in el.findall("nd")], tags)
            elif el.tag == "relation":
                members = [(m.get("type"), m.get("ref"), m.get("role")) for m in el.findall("member")]
                relations[el.get("id")] = (members, tags)
    return nodes, node_tags, ways, relations


def parse_height(value):
    if not value:
        return None
    v = value.strip().lower().replace(",", ".")
    feet = v.endswith("ft") or v.endswith("'")
    num = "".join(c for c in v.split()[0] if c in "0123456789.")
    try:
        h = float(num)
    except ValueError:
        return None
    return h * 0.3048 if feet else h


def parse_speed(value):
    if not value:
        return None
    digits = "".join(c for c in value if c.isdigit())
    if not digits:
        return None
    mph = int(digits)
    return mph if "mph" in value else round(mph / 1.609)


# --- geometry ----------------------------------------------------------------------------

TURN_BITS = {"left": 1, "slight_left": 1, "sharp_left": 1, "reverse": 1, "through": 2, "none": 2, "": 2,
             "right": 4, "slight_right": 4, "sharp_right": 4, "merge_to_left": 2, "merge_to_right": 2}


def parse_turns(value, lanes):
    """'left|through;right' -> '16'-style string of per-lane bits (1 left, 2 through, 4 right)."""
    if value is None:
        return ""
    parts = value.split("|")
    if len(parts) != lanes:
        return ""
    out = []
    for part in parts:
        bits = 0
        for turn in part.split(";"):
            bits |= TURN_BITS.get(turn.strip(), 0)
        out.append(str(bits or 2))
    return "".join(out)


def parse_bus(tags, suffix, lanes):
    """Per-lane '0'/'1' bus-only string, from bus:lanes or the lanes:bus count (curb side)."""
    for key in ("bus:lanes", "psv:lanes"):
        value = tags.get(key + suffix)
        if value:
            parts = value.split("|")
            if len(parts) == lanes:
                return "".join("1" if p in ("designated", "only") else "0" for p in parts)
    count = int(parse_height(tags.get("lanes:bus" + suffix)) or parse_height(tags.get("lanes:psv" + suffix)) or 0)
    if 0 < count < lanes:
        return "0" * (lanes - count) + "1" * count
    return ""


EDGE_SIDEWALK, EDGE_LIT, EDGE_CYCLE = 1, 2, 4


def edge_flags(tags):
    flags = 0
    walk = [tags.get(k, "") for k in ("sidewalk", "sidewalk:both", "sidewalk:left", "sidewalk:right")]
    if any(v.split(";")[0] in ("both", "left", "right", "yes", "separate") for v in walk):
        flags |= EDGE_SIDEWALK
    if tags.get("lit", "no") not in ("no", ""):
        flags |= EDGE_LIT
    if any(k.startswith("cycleway") and v not in ("no", "none", "separate") for k, v in tags.items()):
        flags |= EDGE_CYCLE
    return flags


def crossing_kind(tags):
    """1 signalised, 2 marked, 0 unmarked or not a road crossing."""
    if tags.get("highway") not in ("crossing", "traffic_signals") and "crossing" not in tags:
        return 0
    if tags.get("crossing") == "traffic_signals" or tags.get("crossing:signals") == "yes":
        return 1
    marking = tags.get("crossing:markings")
    if tags.get("crossing") in ("marked", "zebra", "uncontrolled") and marking != "no":
        return 2
    if marking and marking != "no":
        return 2
    return 0


def signed_area(pts):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1])) / 2


def simplify(pts, tol):
    """Douglas-Peucker on an open polyline."""
    if len(pts) < 3:
        return pts
    a, b = pts[0], pts[-1]
    dx, dy = b[0] - a[0], b[1] - a[1]
    norm = math.hypot(dx, dy) or 1e-9
    worst, index = 0.0, 0
    for i in range(1, len(pts) - 1):
        d = abs((pts[i][0] - a[0]) * dy - (pts[i][1] - a[1]) * dx) / norm
        if d > worst:
            worst, index = d, i
    if worst <= tol:
        return [a, b]
    return simplify(pts[:index + 1], tol)[:-1] + simplify(pts[index:], tol)


def simplify_ring(pts, tol):
    if pts[0] == pts[-1]:
        pts = pts[:-1]
    if len(pts) < 4:
        return pts
    far = max(range(len(pts)), key=lambda i: math.dist(pts[0], pts[i]))
    ring = simplify(pts[:far + 1], tol)[:-1] + simplify(pts[far:] + [pts[0]], tol)[:-1]
    return ring


def clip_ring(pts, x0, y0, x1, y1):
    """Sutherland-Hodgman against an axis-aligned box."""
    def clip(poly, inside, cut):
        out = []
        for i, cur in enumerate(poly):
            prev = poly[i - 1]
            if inside(cur):
                if not inside(prev):
                    out.append(cut(prev, cur))
                out.append(cur)
            elif inside(prev):
                out.append(cut(prev, cur))
        return out

    def at_x(x):
        return lambda p, q: (x, p[1] + (q[1] - p[1]) * (x - p[0]) / (q[0] - p[0]))

    def at_y(y):
        return lambda p, q: (p[0] + (q[0] - p[0]) * (y - p[1]) / (q[1] - p[1]), y)

    for inside, cut in ((lambda p: p[0] >= x0, at_x(x0)), (lambda p: p[0] <= x1, at_x(x1)),
                        (lambda p: p[1] >= y0, at_y(y0)), (lambda p: p[1] <= y1, at_y(y1))):
        pts = clip(pts, inside, cut)
        if not pts:
            return []
    return pts


def assemble_rings(way_lists):
    """Join open ways sharing end nodes into closed rings of node ids."""
    pending = [list(w) for w in way_lists if len(w) >= 2]
    rings = []
    while pending:
        ring = pending.pop(0)
        changed = True
        while ring[0] != ring[-1] and changed:
            changed = False
            for i, w in enumerate(pending):
                if w[0] == ring[-1]:
                    ring += w[1:]
                elif w[-1] == ring[-1]:
                    ring += w[-2::-1]
                elif w[-1] == ring[0]:
                    ring = w[:-1] + ring
                elif w[0] == ring[0]:
                    ring = w[:0:-1] + ring
                else:
                    continue
                pending.pop(i)
                changed = True
                break
        if ring[0] == ring[-1]:
            rings.append(ring)
    return rings


# --- building ---------------------------------------------------------------------------

def building_kind(tags, height):
    btype = tags.get("building") or tags.get("building:part") or "yes"
    name = tags.get("name", "")
    if "State Capitol" in name:
        return KIND_LANDMARK
    if btype in HOUSE_TYPES:
        return KIND_HOUSE
    if btype == "parking" or tags.get("amenity") == "parking":
        return KIND_GARAGE
    if btype in CIVIC_TYPES:
        return KIND_CIVIC
    if height and height >= 55:
        return KIND_TOWER
    return KIND_GENERIC


def dome_tiers(ring, height, base):
    """A dome part as a drum plus shrinking tiers, so prisms read as a dome."""
    cx = sum(p[0] for p in ring) / len(ring)
    cy = sum(p[1] for p in ring) / len(ring)
    radius = max(math.dist((cx, cy), p) for p in ring)
    drum_top = max(base, height - radius * 1.1)
    tiers = [(1.0, base, drum_top)]
    steps = [(0.85, 0.45), (0.6, 0.75), (0.3, 1.0)]
    z = drum_top
    for scale, frac in steps:
        top = drum_top + (height - drum_top) * frac
        tiers.append((scale, z, top))
        z = top
    out = []
    for scale, z0, z1 in tiers:
        octagon = [(cx + radius * scale * math.cos(a * math.pi / 4),
                    cy + radius * scale * math.sin(a * math.pi / 4)) for a in range(8)]
        out.append((octagon, z0, z1))
    return out


def city_extras(signal_rows, radar_rows, proj):
    """Signals as [x, y, zone, lpi, phb] (quantised metres) plus zone names and the hourly profile."""
    zones, out = [], []
    for row in signal_rows:
        loc = row.get("location") or {}
        coords = loc.get("coordinates")
        if row.get("signal_status") != "TURNED_ON" or not coords:
            continue
        zone = row.get("corridor_retiming_zone") or ""
        if zone not in zones:
            zones.append(zone)
        x, y = proj(coords[1], coords[0])
        out.append([int(round(x * QUANT)), int(round(y * QUANT)), zones.index(zone),
                    int(row.get("leading_pedestrian_interval") == "True"), int(row.get("signal_type") == "PHB")])
    return {"city_signals": out, "zones": zones, "traffic_profile": traffic_profile(radar_rows) if radar_rows else None}


def build(paths, bounds, west_label="", city=None):
    nodes, node_tags, ways, relations = parse(paths)
    proj = Projection(*ORIGIN)
    x0, y0 = proj(bounds["south"], bounds["west"])
    x1, y1 = proj(bounds["north"], bounds["east"])
    mx0, my0 = proj(bounds["south"] - MARGIN, bounds["west"] - MARGIN)
    mx1, my1 = proj(bounds["north"] + MARGIN, bounds["east"] + MARGIN)

    def xy(ref):
        return proj(*nodes[ref])

    def inside(p, margin=False):
        if margin:
            return mx0 <= p[0] <= mx1 and my0 <= p[1] <= my1
        return x0 <= p[0] <= x1 and y0 <= p[1] <= y1

    # buildings
    buildings = []
    for refs, tags in ways.values():
        if not ("building" in tags or "building:part" in tags) or refs[0] != refs[-1]:
            continue
        if tags.get("building") in ("no", "roof") or tags.get("building:part") == "roof":
            continue
        if not all(r in nodes for r in refs):
            continue
        pts = [xy(r) for r in refs]
        if not any(inside(p, margin=True) for p in pts):
            continue
        ring = simplify_ring(pts, 0.8)
        if len(ring) < 3 or abs(signed_area(ring)) < 20:
            continue
        if signed_area(ring) < 0:
            ring.reverse()
        h = parse_height(tags.get("height"))
        levels = parse_height(tags.get("building:levels"))
        if h is None and levels:
            h = levels * 3.5 + 1.5
        kind = building_kind(tags, h)
        if h is None:
            h = DEFAULT_HEIGHT.get(kind, 10.0)
        base = parse_height(tags.get("min_height")) or 0.0
        if tags.get("roof:shape") in ("dome", "onion") and "building:part" in tags:
            for octagon, z0, z1 in dome_tiers(ring, h, base):
                buildings.append((KIND_LANDMARK if kind != KIND_HOUSE else kind, z0, z1, octagon))
        else:
            buildings.append((kind, base, h, ring))

    # roads: split at intersections, signals and the bounds
    use = {}
    road_ways = []
    for wid, (refs, tags) in ways.items():
        cls = tags.get("highway")
        if cls not in DRIVABLE or tags.get("area") == "yes" or tags.get("access") in ("private", "no"):
            continue
        refs = [r for r in refs if r in nodes]
        if len(refs) < 2:
            continue
        road_ways.append((refs, tags))
        for r in refs:
            use[r] = use.get(r, 0) + 1
    vertex = set()
    for refs, _tags in road_ways:
        vertex.add(refs[0])
        vertex.add(refs[-1])
        for r in refs:
            if use[r] > 1 or node_tags.get(r, {}).get("highway") == "traffic_signals":
                vertex.add(r)

    names, name_index = [], {}
    edges = []
    for refs, tags in road_ways:
        cls = tags["highway"]
        oneway = tags.get("oneway", "yes" if cls in ONEWAY_BY_DEFAULT or tags.get("junction") == "roundabout" else "no")
        if oneway == "-1":
            refs = refs[::-1]
        is_oneway = oneway in ("yes", "-1", "true", "1")
        lanes = int(parse_height(tags.get("lanes")) or (1 if is_oneway or cls.endswith("_link") else 2))
        if is_oneway:
            fwd, back = max(1, lanes), 0
        else:
            fwd = int(parse_height(tags.get("lanes:forward")) or max(1, lanes // 2))
            back = int(parse_height(tags.get("lanes:backward")) or max(1, lanes - fwd))
        speed = parse_speed(tags.get("maxspeed")) or DRIVABLE[cls]
        if is_oneway:
            turns = (parse_turns(tags.get("turn:lanes") or tags.get("turn:lanes:forward"), fwd), "")
            bus = (parse_bus(tags, "", fwd) or parse_bus(tags, ":forward", fwd), "")
        else:
            turns = (parse_turns(tags.get("turn:lanes:forward"), fwd), parse_turns(tags.get("turn:lanes:backward"), back))
            bus = (parse_bus(tags, ":forward", fwd), parse_bus(tags, ":backward", back))
        extra = [edge_flags(tags), turns[0], turns[1], bus[0], bus[1]]
        name = (tags.get("name") or tags.get("ref") or "").upper()
        if name not in name_index:
            name_index[name] = len(names)
            names.append(name)
        segment = [refs[0]]
        for r in refs[1:]:
            segment.append(r)
            if r in vertex:
                pts = [xy(s) for s in segment]
                if all(inside(p) for p in (pts[0], pts[-1])) and len(segment) >= 2:
                    edges.append([segment[0], segment[-1], CLASS_CODE[cls], fwd, back, speed,
                                  name_index[name], pts, extra])
                segment = [r]

    edges = _largest_component(edges)
    used = sorted({e[0] for e in edges} | {e[1] for e in edges})
    node_id = {r: i for i, r in enumerate(used)}
    signals = {r for r in used if node_tags.get(r, {}).get("highway") == "traffic_signals"}
    stops = {r for r in used if node_tags.get(r, {}).get("highway") == "stop"}

    def q(v):
        return int(round(v * QUANT))

    out_nodes = [[q(xy(r)[0]), q(xy(r)[1]), 1 if r in signals else 2 if r in stops else 0] for r in used]
    out_edges, out_extra = [], []
    for a, b, cls, fwd, back, speed, name, pts, extra in edges:
        mid = simplify(pts, 0.5)[1:-1]
        out_edges.append([node_id[a], node_id[b], cls, fwd, back, speed, name,
                          [c for p in mid for c in (q(p[0]), q(p[1]))]])
        out_extra.append(extra)

    # street furniture: crossings on drivable roads, lamps, trees and bus stops
    crossings = []
    on_road = {}
    for refs, _tags in road_ways:
        for i, r in enumerate(refs):
            if r in node_tags and r not in on_road:
                on_road[r] = (refs[max(0, i - 1)], refs[min(len(refs) - 1, i + 1)])
    for r, (before, after) in on_road.items():
        kind = crossing_kind(node_tags[r])
        p = xy(r)
        if kind and inside(p) and before != after:
            (ax, ay), (bx, by) = xy(before), xy(after)
            heading = round(math.degrees(math.atan2(by - ay, bx - ax))) % 180
            crossings.append([q(p[0]), q(p[1]), kind, heading])
    points = {"lamps": [], "trees": [], "bus_stops": []}
    for r, tags in node_tags.items():
        key = {"street_lamp": "lamps", "bus_stop": "bus_stops"}.get(tags.get("highway"))
        if tags.get("natural") == "tree":
            key = "trees"
        if key and r in nodes:
            p = xy(r)
            if inside(p):
                points[key] += [q(p[0]), q(p[1])]

    # water and parks
    water, islands = [], []
    lake = relations.get(str(LAKE_RELATION))
    if lake:
        members, _tags = lake
        for role, bucket in (("outer", water), ("inner", islands)):
            way_lists = [ways[ref][0] for typ, ref, r in members if typ == "way" and r == role and ref in ways]
            for ring in assemble_rings(way_lists):
                if not all(r in nodes for r in ring):
                    continue
                pts = clip_ring(simplify_ring([xy(r) for r in ring], 1.5), mx0, my0, mx1, my1)
                if len(pts) >= 3:
                    bucket.append(pts)
    parks = []
    for refs, tags in ways.values():
        green = tags.get("leisure") in ("park", "garden", "pitch") or tags.get("landuse") in ("grass", "recreation_ground")
        if not green or refs[0] != refs[-1] or not all(r in nodes for r in refs):
            continue
        pts = clip_ring(simplify_ring([xy(r) for r in refs], 1.0), mx0, my0, mx1, my1)
        if len(pts) >= 3 and abs(signed_area(pts)) > 300:
            parks.append(pts)

    def ring_out(pts):
        return [c for p in pts for c in (q(p[0]), q(p[1]))]

    landmarks = []
    for name, lat, lon in LANDMARKS:
        p = proj(lat, lon)
        if inside(p):
            landmarks.append([name, q(p[0]), q(p[1])])

    return {
        "attribution": "Map data (c) OpenStreetMap contributors, ODbL 1.0",
        "origin": list(ORIGIN),
        "quant": QUANT,
        "bounds": [q(x0), q(y0), q(x1), q(y1)],
        "classes": list(DRIVABLE),
        "names": names,
        "nodes": out_nodes,
        "edges": out_edges,
        "edge_extra": out_extra,
        "crossings": crossings,
        "lamps": points["lamps"],
        "trees": points["trees"],
        "bus_stops": points["bus_stops"],
        "buildings": [[k, round(b, 1), round(h, 1), ring_out(r)] for k, b, h, r in buildings],
        "water": [ring_out(r) for r in water],
        "islands": [ring_out(r) for r in islands],
        "parks": [ring_out(r) for r in parks],
        "landmarks": landmarks,
        "area": west_label,
        **(city_extras(*city, proj) if city else {}),
    }


def _largest_component(edges):
    """Keep the strongly connected part of the directed road graph (Kosaraju)."""
    adj, radj = {}, {}

    def link(a, b):
        adj.setdefault(a, []).append(b)
        radj.setdefault(b, []).append(a)
        adj.setdefault(b, [])
        radj.setdefault(a, [])

    for a, b, _c, fwd, back, *_rest in edges:
        if fwd:
            link(a, b)
        if back:
            link(b, a)
    order, seen = [], set()
    for start in adj:
        if start in seen:
            continue
        stack = [(start, iter(adj[start]))]
        seen.add(start)
        while stack:
            node, it = stack[-1]
            nxt = next((n for n in it if n not in seen), None)
            if nxt is None:
                order.append(node)
                stack.pop()
            else:
                seen.add(nxt)
                stack.append((nxt, iter(adj[nxt])))
    comp, best = {}, None
    for start in reversed(order):
        if start in comp:
            continue
        members, stack = [], [start]
        comp[start] = start
        while stack:
            node = stack.pop()
            members.append(node)
            for prev in radj[node]:
                if prev not in comp:
                    comp[prev] = start
                    stack.append(prev)
        if best is None or len(members) > len(best):
            best = set(members)
    return [e for e in edges if e[0] in best and e[1] in best]


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for side, value in DEFAULT_BOUNDS.items():
        ap.add_argument(f"--{side}", type=float, default=value)
    ap.add_argument("--cache", default=os.path.expanduser("~/.cache/led_matrix_osm"))
    ap.add_argument("--out", default=os.path.join(here, "..", "src", "display", "austin_drive", "data", "downtown.json.gz"))
    ap.add_argument("--tiles", nargs="*", help="use these .osm files instead of downloading")
    ap.add_argument("--no-city", action="store_true", help="skip the City of Austin open data")
    args = ap.parse_args()
    bounds = {k: getattr(args, k) for k in DEFAULT_BOUNDS}
    paths = args.tiles or fetch_tiles(bounds, args.cache)
    city = None
    if not args.no_city:
        city = tuple(json.load(open(p)) for p in fetch_city(bounds, args.cache))
    data = build(paths, bounds, city=city)
    raw = json.dumps(data, separators=(",", ":")).encode()
    packed = gzip.compress(raw, 9, mtime=0)
    with open(args.out, "wb") as fh:
        fh.write(packed)
    w = (data["bounds"][2] - data["bounds"][0]) / QUANT / 1000
    h = (data["bounds"][3] - data["bounds"][1]) / QUANT / 1000
    print(f"{w:.2f} x {h:.2f} km: {len(data['buildings'])} prisms, {len(data['edges'])} road edges, "
          f"{len(data['nodes'])} nodes ({sum(n[2] == 1 for n in data['nodes'])} signals), "
          f"{len(data['water'])} water, {len(data['parks'])} parks, {len(data['crossings'])} crossings, "
          f"{len(data['lamps']) // 2} lamps, {len(data['trees']) // 2} trees, {len(data['bus_stops']) // 2} bus stops, "
          f"{len(data.get('city_signals', []))} city signals")
    print(f"json {len(raw) / 1e6:.2f} MB, gzip {len(packed) / 1e3:.0f} KB -> {os.path.normpath(args.out)}")


if __name__ == "__main__":
    main()
