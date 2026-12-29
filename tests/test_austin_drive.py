"""Tests for the downtown Austin self-driving demo.

Most driving tests use a tiny hand-built map (a 200 m block loop with one
signal) so stop lines, gaps and routes can be checked exactly; a few run on
the shipped OpenStreetMap extract to prove it loads, routes and renders.
"""

import gzip
import importlib.util
import json
import math
import os
from unittest.mock import create_autospec, patch

import pytest
from PIL import Image

from src.display import austin_drive
from src.display.austin_drive import Drive, local_hour
from src.display.austin_drive import render as render_mod
from src.display.austin_drive import sim as sim_mod
from src.display.austin_drive import world as world_mod
from src.display.austin_drive.render import Camera, Renderer, clip_project, palette
from src.display.austin_drive.sim import (CAR_LENGTH, CLAIM_STALL, LANE_CHANGE_ZONE, MIN_GAP, NPC_HIDDEN,
                                          SPAWN_CLEAR, STOP_BACK, Traffic, Vehicle, density, entry_lane, idm,
                                          route_turn, turn_kind, turn_lane, turn_speed)
from src.display.austin_drive.world import (ALL_RED, CYCLE, LANE_WIDTH, LPI, TURN_LEFT, TURN_RIGHT,
                                            TURN_THROUGH, YELLOW, Grid, World, angle_diff, short_name,
                                            traffic_level)
from src.simulator.matrix import RGBMatrix

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_austin_map", os.path.join(ROOT, "scripts", "build_austin_map.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


builder = _load_builder()


def block_data(signal=True, stop=False, lanes=1, buildings=True):
    """A 200 x 100 m one-block loop of two-way roads (quant 2 = half metres)."""
    q = 2
    pts = [(0, 0), (200, 0), (400, 0), (400, 100), (200, 100), (0, 100)]
    flags = [0] * 6
    if signal:
        flags[1] = 1
    if stop:
        flags[1] = 2
    nodes = [[x * q, y * q, f] for (x, y), f in zip(pts, flags)]
    ring = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 0), (1, 4)]
    edges = [[a, b, 0, lanes, lanes, 30, 1 + (i % 2), []] for i, (a, b) in enumerate(ring)]
    blds = [[0, 0, 40, [50 * q, 20 * q, 150 * q, 20 * q, 150 * q, 80 * q, 50 * q, 80 * q]],
            [3, 0, 20, [250 * q, 20 * q, 350 * q, 20 * q, 350 * q, 80 * q, 250 * q, 80 * q]]] if buildings else []
    return {
        "attribution": "test", "origin": [0, 0], "quant": q,
        "bounds": [-50 * q, -50 * q, 450 * q, 150 * q],
        "classes": ["secondary"], "names": ["", "EAST STREET", "CONGRESS AVENUE"],
        "nodes": nodes, "edges": edges, "buildings": blds,
        "water": [[-40 * q, -40 * q, 440 * q, -40 * q, 440 * q, -20 * q, -40 * q, -20 * q]],
        "islands": [], "parks": [[0, 110 * q, 100 * q, 110 * q, 100 * q, 140 * q, 0, 140 * q]],
        "landmarks": [["WEST", 0, 0], ["EAST", 400 * q, 0], ["NORTH", 200 * q, 100 * q]],
        "area": "",
    }


@pytest.fixture
def block():
    return World(block_data())


@pytest.fixture(scope="module")
def austin():
    return world_mod.load()


def edge_between(world, a, b):
    return next(e for e in world.edges if e.a.id == a and e.b.id == b)


def solo(world, edge, s=1.0, lane=0, v=0.0, route=None):
    tr = Traffic(world, seed=1, npc_count=0)
    ego = tr.ego
    ego.edge, ego.s, ego.v, ego.lane, ego.lane_pos, ego.prev = edge, s, v, lane, float(lane), None
    ego.route = list(route or [])
    return tr


# --- world ------------------------------------------------------------------------------

class TestWorld:
    def test_short_name_abbreviates_to_tiny_font(self):
        assert short_name("EAST CESAR CHAVEZ STREET") == "E CHAVEZ ST"
        assert short_name("PURPLE HEART TRAIL") == "I-35"
        assert short_name("SOUTH CONGRESS AVENUE") == "S CONGRESS AVE"
        assert short_name("CAFÉ (NORTH) LANE") == "CAF NORTH LN"

    def test_angle_diff_wraps(self):
        assert angle_diff(0.1, -0.1) == pytest.approx(0.2)
        assert angle_diff(math.pi - 0.1, -math.pi + 0.1) == pytest.approx(-0.2)

    def test_graph_and_twins(self, block):
        assert len(block.edges) == 14
        e = edge_between(block, 0, 1)
        assert e.twin.a is e.b and e.twin.twin is e
        assert e.length == pytest.approx(200)
        assert e.name == "E ST"

    def test_lane_offsets_drive_on_the_right(self):
        w = World(block_data(lanes=2))
        e = edge_between(w, 0, 1)
        assert e.lane_offset(0) == pytest.approx(0.5 * LANE_WIDTH)
        assert e.lane_offset(1) == pytest.approx(1.5 * LANE_WIDTH)
        data = block_data(lanes=3)
        data["edges"][0][4] = 0
        one_way = edge_between(World(data), 0, 1)
        assert not one_way.two_way
        assert [one_way.lane_offset(k) for k in range(3)] == pytest.approx([-LANE_WIDTH, 0, LANE_WIDTH])

    def test_sample_interpolates_and_clamps(self, block):
        e = edge_between(block, 0, 1)
        assert e.sample(50) == pytest.approx((50, 0, 0))
        assert e.sample(-5)[:2] == pytest.approx((0, 0))
        assert e.sample(1e6)[:2] == pytest.approx((200, 0))

    def test_signal_cycles_and_cross_traffic_is_opposite(self, block):
        node = block.nodes[1]
        ctrl = block.controllers[node.controller]
        states = [block.signal_state(node, 0.0, t / 4) for t in range(int(CYCLE * 4))]
        assert {"green", "yellow", "red"} == set(states)
        greens = [ctrl.window(g)[1] for g in (0, 1)]
        assert states.count("green") / 4 == pytest.approx(greens[0], abs=0.5)
        assert sum(greens) + 2 * (YELLOW + ALL_RED) == pytest.approx(CYCLE)
        for t in range(int(CYCLE * 4)):
            ew = block.signal_state(node, 0.0, t / 4)
            ns = block.signal_state(node, math.pi / 2, t / 4)
            assert not (ew != "red" and ns != "red")
        assert block.signal_state(node, 0.0, 3.0) == block.signal_state(node, math.pi, 3.0)
        assert block.signal_state(block.nodes[0], 0.0, 1.0) == "green"

    def test_busier_approach_gets_the_longer_green(self):
        data = block_data()
        data["edges"][0][3] = data["edges"][0][4] = 3
        data["edges"][1][3] = data["edges"][1][4] = 3
        w = World(data)
        ctrl = w.controllers[w.nodes[1].controller]
        east_west = ctrl.group(0.0)
        assert ctrl.window(east_west)[1] > ctrl.window(1 - east_west)[1]

    def test_leading_pedestrian_interval_and_walk_phase(self, block):
        ctrl = block.controllers[0]
        ctrl.lpi = True
        ctrl.green_at(0, 100.0)
        assert ctrl.state(0, 100.0 - 0.5) == "red" and ctrl.state(0, 100.0 + 0.5) == "green"
        assert ctrl.walk(1, 100.0 - LPI + 0.5)
        assert ctrl.state(1, 100.0 - LPI + 0.5) == "red"
        assert not ctrl.walk(0, 100.0 + 1.0)

    def test_green_wave_times_signals_for_arrival(self, block):
        path = [edge_between(block, 0, 1), edge_between(block, 1, 2)]
        block.green_wave(path, 50.0, 10.0)
        assert block.signal_state(block.nodes[1], 0.0, 50.0 + 200 / 10.0) == "green"
        before = block.controllers[0].offset
        block.green_wave(path, 80.0, 10.0, skip_near=(190.0, 0.0))
        assert block.controllers[0].offset == before

    def test_turn_lanes_bus_lanes_and_furniture_load(self):
        data = block_data(lanes=2)
        data["edge_extra"] = [[0, "", "", "", ""] for _ in data["edges"]]
        data["edge_extra"][0] = [5, "13", "26", "01", ""]
        data["crossings"] = [[100 * 2, 0, 2, 0], [199 * 2, 0, 1, 0], [100 * 2, 60 * 2, 2, 0]]
        data["lamps"] = [10, 10]
        data["trees"] = [20, 20, 30, 30]
        data["bus_stops"] = [40, 0]
        w = World(data)
        e = edge_between(w, 0, 1)
        assert e.turns == (1, 3) and e.allows(0, TURN_LEFT) and not e.allows(0, TURN_THROUGH)
        assert e.twin.turns == (2, 6) and e.twin.allows(1, TURN_RIGHT)
        assert e.bus == (1,) and e.general_lanes() == [0] and e.twin.bus == ()
        assert e.flags == 5 and edge_between(w, 1, 2).turns is None
        assert len(w.crosswalks) == 2
        signalled = [c for c in w.crosswalks if c.kind == 1]
        assert signalled[0].controller is w.controllers[w.nodes[1].controller]
        assert len(w.lamps) == 1 and len(w.trees) == 2 and len(w.bus_stops) == 1

    def test_city_records_tag_signals_and_add_beacons(self):
        data = block_data()
        data["city_signals"] = [[200 * 2, 2, 0, 1, 0], [100 * 2 + 4, 100 * 2, 0, 0, 1]]
        data["zones"] = ["Downtown"]
        data["nodes"].append([100 * 2, 100 * 2, 0])
        data["edges"][4] = [4, 6, 0, 1, 1, 30, 1, []]
        data["edges"].append([6, 5, 0, 1, 1, 30, 1, []])
        w = World(data)
        ctrl = w.controllers[w.nodes[1].controller]
        assert ctrl.zone == "Downtown" and ctrl.lpi and not ctrl.phb
        beacon = w.controllers[w.nodes[6].controller]
        assert beacon.phb and w.nodes[6].beacon
        states = {beacon.state(0, t) for t in range(int(world_mod.PHB_PERIOD))}
        assert states == {"green", "yellow", "red"}

    def test_traffic_level_follows_the_radar_profile(self, austin):
        assert traffic_level(austin, 17) > traffic_level(austin, 12) > traffic_level(austin, 3)
        assert traffic_level(austin, 1, weekend=True) > traffic_level(austin, 1)
        assert traffic_level(World(block_data()), 8) == pytest.approx(0.7)

    def test_route_reaches_goal_without_u_turns(self, block):
        start = edge_between(block, 0, 1)
        path = block.route(start, block.nodes[3])
        assert path[-1].b is block.nodes[3]
        prev = start
        for e in path:
            assert e.a is prev.b and e is not prev.twin
            prev = e

    def test_route_unreachable_returns_none(self):
        data = block_data()
        data["nodes"].append([2000, 2000, 0])
        w = World(data)
        assert w.route(w.edges[0], w.nodes[-1]) is None

    def test_grid_query_dedupes(self):
        g = Grid(10)
        item = object()
        g.add(item, 0, 0, 35, 35)
        assert g.query(15, 15, 30) == [item]
        assert g.query(500, 500, 5) == []

    def test_building_height_is_measured_from_ground(self):
        data = block_data()
        data["buildings"] = [[0, 20, 50, [0, 0, 40, 0, 40, 40, 0, 40]]]
        b = World(data).buildings[0]
        assert (b.base, b.height) == (20, 30)

    def test_signals_on_a_median_share_a_controller(self):
        data = block_data()
        data["nodes"][4][2] = 1
        data["nodes"][1][1] = 20
        w = World(data)
        assert w.nodes[1].controller is not None and w.nodes[4].controller is not None
        data["nodes"][4][1] = 2 * 20
        data["nodes"][4][0] = 2 * 205
        w = World(data)
        assert w.nodes[1].controller == w.nodes[4].controller

    def test_shipped_map_has_real_lanes_crossings_and_city_signals(self, austin):
        assert sum(e.turns is not None for e in austin.edges) > 150
        assert sum(bool(e.bus) for e in austin.edges) > 20
        assert len(austin.crosswalks) > 500 and len(austin.lamps) > 200 and len(austin.trees) > 1000
        assert len(austin.bus_stops) > 50
        assert sum(c.zone == "Downtown" for c in austin.controllers) > 100
        assert sum(c.lpi for c in austin.controllers) > 80 and any(c.phb for c in austin.controllers)

    def test_shipped_map_loads_and_every_landmark_is_reachable(self, austin):
        assert "OpenStreetMap" in austin.attribution
        assert len(austin.buildings) > 2000 and len(austin.edges) > 1500
        assert any(b.kind == 3 and b.base + b.height > 80 for b in austin.buildings)
        names = [n for n, _node in austin.landmarks]
        assert "CAPITOL" in names and "CONGRESS BRIDGE" in names
        _name, home = austin.landmarks[0]
        start = home.outs[0]
        for name, node in austin.landmarks[1:]:
            assert austin.route(start, node), name


# --- driving ----------------------------------------------------------------------------

class TestDriving:
    def test_idm_accelerates_when_free_and_brakes_when_close(self):
        assert idm(0.0, 13.0, None, 0.0) == pytest.approx(sim_mod.ACCEL)
        assert idm(13.0, 13.0, None, 0.0) == pytest.approx(0.0)
        assert idm(10.0, 13.0, 3.0, 10.0) < -5
        assert idm(5.0, 0.0, None, 0.0) < 0

    def test_turn_helpers(self, block):
        east = edge_between(block, 1, 2)
        north = edge_between(block, 2, 3)
        west_back = edge_between(block, 2, 1)
        inc = edge_between(block, 0, 1)
        assert turn_lane(east, north) == 0
        assert turn_lane(inc, east) is None
        assert turn_lane(edge_between(block, 4, 1), east) == 0
        assert turn_lane(edge_between(block, 4, 1), edge_between(block, 1, 0)) == 0
        assert turn_lane(edge_between(block, 3, 2), west_back) == east.lanes - 1
        assert turn_speed(inc, east, 13.0) == 13.0
        assert turn_speed(east, north, 13.0) < 7

    def test_stops_at_red_then_goes_on_green(self, block):
        e = edge_between(block, 0, 1)
        tr = solo(block, e, route=[edge_between(block, 1, 2)])
        with patch.object(block, "signal_state", return_value="red"):
            for _ in range(int(60 / 0.05)):
                tr.step(0.05)
        ego = tr.ego
        assert ego.edge is e
        assert ego.v < 0.05
        assert e.length - STOP_BACK - 1.5 < ego.s <= e.length - STOP_BACK + 0.6
        assert ego.reason == "RED"
        with patch.object(block, "signal_state", return_value="green"):
            for _ in range(int(10 / 0.05)):
                tr.step(0.05)
        assert ego.edge is not e

    def test_runs_a_late_yellow_but_stops_for_an_early_one(self, block):
        e = edge_between(block, 0, 1)
        fast = solo(block, e, s=e.length - 8, v=13.0, route=[edge_between(block, 1, 2)])
        with patch.object(block, "signal_state", return_value="yellow"):
            fast.step(0.05)
            assert fast.ego.committed is e
            early = solo(block, e, s=20, v=13.0, route=[edge_between(block, 1, 2)])
            early.step(0.05)
            assert early.ego.reason == "YELLOW"

    def test_stop_sign_full_stop_then_proceeds(self):
        w = World(block_data(signal=False, stop=True))
        e = edge_between(w, 0, 1)
        tr = solo(w, e, route=[edge_between(w, 1, 2), edge_between(w, 2, 3)])
        speeds_near_line = []
        for _ in range(int(40 / 0.05)):
            tr.step(0.05)
            if tr.ego.edge is e and e.length - tr.ego.s < STOP_BACK + 3:
                speeds_near_line.append(tr.ego.v)
        assert min(speeds_near_line) < 0.3
        assert tr.ego.edge is not e

    def test_stops_back_of_the_crosswalk_at_a_red(self):
        data = block_data()
        data["crossings"] = [[195 * 2, 0, 2, 0]]
        w = World(data)
        e = edge_between(w, 0, 1)
        tr = solo(w, e, route=[edge_between(w, 1, 2)])
        (cross_s, cw), = tr.crossings[e.id]
        with patch.object(w, "signal_state", return_value="red"):
            for _ in range(int(60 / 0.05)):
                tr.step(0.05)
        front = tr.ego.s + CAR_LENGTH / 2
        assert tr.ego.v < 0.05 and tr.ego.reason == "RED"
        assert front < cross_s - cw.width / 2 or front < cross_s - sim_mod.CROSS_BACK
        assert cross_s - sim_mod.CROSSWALK_STOP - 1.0 < front

    def test_stop_sign_stop_is_back_of_the_crosswalk_too(self):
        data = block_data(signal=False, stop=True)
        data["crossings"] = [[195 * 2, 0, 2, 0]]
        w = World(data)
        e = edge_between(w, 0, 1)
        tr = solo(w, e, route=[edge_between(w, 1, 2), edge_between(w, 2, 3)])
        (cross_s, _cw), = tr.crossings[e.id]
        stops = []
        for _ in range(int(40 / 0.05)):
            tr.step(0.05)
            if tr.ego.edge is e and tr.ego.v < 0.05 and tr.ego.reason == "STOP":
                stops.append(tr.ego.s + CAR_LENGTH / 2)
        assert stops and max(stops) < cross_s - sim_mod.CROSS_BACK
        assert tr.ego.edge is not e

    def test_car_already_past_the_line_on_red_clears_the_junction(self, block):
        e = edge_between(block, 0, 1)
        tr = solo(block, e, s=e.length - 1.0, v=3.0, route=[edge_between(block, 1, 2)])
        with patch.object(block, "signal_state", return_value="red"):
            for _ in range(int(3 / 0.05)):
                tr.step(0.05)
        assert tr.ego.edge is not e

    def test_keeps_a_kerb_bus_lane_it_turns_right_from(self):
        w = World(block_data(lanes=2))
        e, right = edge_between(w, 2, 1), edge_between(w, 1, 4)
        e.bus = (1,)
        tr = solo(w, e, s=e.length - 60.0, lane=1, v=10.0, route=[right])
        assert tr.ego.needed_lane() is None
        assert turn_kind(e, right) == TURN_RIGHT and tr.ego.target_lane() == 1

    def test_no_lane_change_while_still_in_the_turn(self):
        w = World(block_data(lanes=2))
        inc, out = edge_between(w, 0, 1), edge_between(w, 1, 4)
        tr = solo(w, out, s=2.0, lane=1, v=5.0, route=[edge_between(w, 4, 5), edge_between(w, 5, 0)])
        tr.ego.prev = inc
        by = tr._occupancy()
        assert not tr._lane_clear(tr.ego, 0, by)
        tr.ego.s = 30.0
        assert tr._lane_clear(tr.ego, 0, by)

    def test_follows_a_stopped_car_without_touching_it(self, block):
        e = edge_between(block, 0, 1)
        tr = solo(block, e, v=10.0, route=[edge_between(block, 1, 2)])
        blocker = Vehicle(e, 120.0, 0, 0.0, (200, 0, 0), tr.rng)
        blocker.route = [edge_between(block, 1, 2), edge_between(block, 2, 3)]
        tr.npcs = [blocker]
        tr.npc_count = 1
        gaps = []
        with patch.object(block, "signal_state", return_value="red"):
            for _ in range(int(20 / 0.05)):
                tr.step(0.05)
                blocker.s, blocker.v = 120.0, 0.0
                gaps.append(blocker.s - tr.ego.s - CAR_LENGTH)
        assert blocker in tr.npcs
        assert min(gaps) > MIN_GAP * 0.5
        assert tr.ego.v < 0.1

    def test_lane_change_waits_for_a_gap(self):
        w = World(block_data(lanes=2))
        e = edge_between(w, 0, 1)
        tr = solo(w, e, s=150.0, lane=1, v=0.0, route=[edge_between(w, 1, 4)])
        side = Vehicle(e, 151.0, 0, 0.0, (0, 0, 200), tr.rng)
        tr.npcs, tr.npc_count = [side], 1
        by_edge = tr._occupancy()
        assert tr.ego.target_lane() == 0
        assert not tr._lane_clear(tr.ego, 0, by_edge)
        side.s = 20.0
        assert tr._lane_clear(tr.ego, 0, tr._occupancy())

    def test_only_one_car_merges_into_a_lane_at_a_time(self, block):
        out = edge_between(block, 1, 2)
        a = solo(block, edge_between(block, 0, 1), s=195.0, v=5.0, route=[out])
        other = Vehicle(edge_between(block, 4, 1), 95.0, 0, 5.0, (0, 200, 0), a.rng)
        other.route = [out]
        a.npcs, a.npc_count = [other], 1
        by_edge = a._occupancy()
        assert a._merge_wait(a.ego, out, by_edge) is None
        assert a._merge_wait(other, out, by_edge) is not None

    def test_arrives_and_replans(self, block):
        tr = Traffic(block, seed=3, npc_count=0)
        first = tr.destination
        for _ in range(int(400 / 0.05)):
            tr.step(0.05)
            if tr.trips >= 2:
                break
        assert first is not None and tr.trips >= 2
        assert tr.ego.route

    def test_corner_pose_is_continuous(self, block):
        tr = solo(block, edge_between(block, 1, 2), s=190.0, v=8.0,
                  route=[edge_between(block, 2, 3), edge_between(block, 3, 4)])
        last = tr.ego.pose()
        for _ in range(60):
            tr.step(0.05)
            now = tr.ego.pose()
            assert math.dist(last[:2], now[:2]) < 1.2
            last = now

    def test_planned_path_starts_at_the_car(self, block):
        tr = solo(block, edge_between(block, 0, 1), s=10.0, route=[edge_between(block, 1, 2)])
        pts = tr.planned_path(length=100, step=4)
        assert pts[0] == pytest.approx(tr.ego.pose()[:2])
        assert len(pts) == 26
        short = solo(block, edge_between(block, 0, 1), s=190.0)
        assert len(short.planned_path()) < 5

    def test_npcs_respawn_near_the_ego(self, austin):
        tr = Traffic(austin, seed=5, npc_count=12)
        far = tr.npcs[0]
        far.edge, far.s = max(austin.edges, key=lambda e: math.dist((e.a.x, e.a.y), tr.ego.pose()[:2])), 0.0
        tr.step(0.05)
        ex, ey, _ = tr.ego.pose()
        assert far not in tr.npcs
        assert all(math.dist(n.pose()[:2], (ex, ey)) < sim_mod.NPC_RADIUS + 20 for n in tr.npcs)
        assert len(tr.npcs) == 12

    def test_downtown_traffic_no_rear_ending_and_trips_complete(self, austin):
        tr = Traffic(austin, seed=4)
        for _ in range(int(150 / 0.1)):
            tr.step(0.1)
            ego = tr.ego
            for o in tr.npcs:
                if o.edge is ego.edge and abs(o.lane_pos - ego.lane_pos) < 0.5:
                    assert abs(o.s - ego.s) > CAR_LENGTH * 0.6
        assert tr.trips >= 1
        assert tr.ego.still < 40


# --- rendering --------------------------------------------------------------------------

class TestRender:
    def test_palette_day_night_and_dusk_blend(self):
        day, night, dusk = palette(12), palette(1), palette(19.5)
        assert day["light"] == 1.0 and night["light"] < 0.5
        assert not day["windows"] and night["windows"]
        assert night["light"] < dusk["light"] < day["light"]
        assert palette(6.5)["light"] < 1.0

    def test_clip_project_near_plane(self):
        assert clip_project([(0, 10, 0), (1, 10, 0), (1, 10, 1)])[0] == (32.0, 30.0)
        assert clip_project([(0, -5, 0), (1, -5, 0), (0, -6, 1)]) == []
        assert len(clip_project([(0, -5, 0), (2, 10, 0), (0, 10, 2)])) == 4

    def test_camera_trails_and_smooths_heading(self):
        cam = Camera(0, 0, 0)
        assert (cam.x, cam.y) == pytest.approx((-render_mod.CAM_BACK, 0))
        r, d, v = cam.to_cam(100, 0, cam.z)
        assert abs(r) < 1e-6 and d > 0
        cam.update(0, 0, math.pi / 2, 0.05)
        assert 0 < cam.heading < math.pi / 2
        assert cam.horizon() < render_mod.CENTER_Y

    def test_block_frame_has_sky_road_buildings_and_hud(self, block):
        tr = solo(block, edge_between(block, 0, 1), s=10.0, route=[edge_between(block, 1, 2)])
        x, y, h = tr.ego.pose()
        img = Renderer(block).render(tr, Camera(x, y, h), hour=12)
        assert img.size == (64, 64) and img.mode == "RGB"
        assert any(p[2] > p[0] + 20 for p in (img.getpixel((x, 9)) for x in range(64)))
        car = [img.getpixel((x, y)) for x in range(24, 40) for y in range(28, 50)]
        assert sum(min(p) > 150 for p in car) > 5
        colors = set(img.getdata())
        assert render_mod.HUD_BG in colors
        assert len(colors) > 20

    def test_night_is_darker_than_day(self, block):
        tr = solo(block, edge_between(block, 0, 1), s=10.0, route=[edge_between(block, 1, 2)])
        cam = Camera(*tr.ego.pose())
        r = Renderer(block)

        def mean(img):
            return sum(sum(p) for p in img.getdata()) / (64 * 64 * 3)
        assert mean(r.render(tr, cam, hour=23)) < mean(r.render(tr, cam, hour=12)) * 0.6

    def test_lead_car_is_outlined(self, block):
        e = edge_between(block, 0, 1)
        tr = solo(block, e, s=10.0, route=[edge_between(block, 1, 2)])
        lead = Vehicle(e, 25.0, 0, 0.0, (200, 40, 40), tr.rng)
        tr.npcs = [lead]
        r = Renderer(block)
        assert r._lead(tr) is lead
        img = r.render(tr, Camera(*tr.ego.pose()), hour=12)
        assert render_mod.LEAD in set(img.getdata())

    def test_overview_shows_route_and_credit(self, block):
        tr = solo(block, edge_between(block, 0, 1), s=10.0,
                  route=[edge_between(block, 1, 2), edge_between(block, 2, 3)])
        img = Renderer(block).overview(tr, hour=12)
        colors = set(img.getdata())
        assert render_mod.PATH in colors and render_mod.SIGNAL_RGB["green"] in colors

    def test_empty_world_renders(self):
        data = block_data(buildings=False)
        data["water"], data["parks"] = [], []
        w = World(data)
        tr = solo(w, edge_between(w, 0, 1), s=10.0)
        assert Renderer(w).render(tr, Camera(*tr.ego.pose()), hour=3).size == (64, 64)

    def test_hud_text_fits_and_flags_arrival(self, block):
        tr = solo(block, edge_between(block, 0, 1), s=10.0, route=[edge_between(block, 1, 2)])
        tr.destination = "CONVENTION CTR"
        tr.ego.v = 13.4
        r = Renderer(block)
        cam = Camera(*tr.ego.pose())
        r.render(tr, cam, hour=12)
        tr.arrived_at = tr.t
        img = r.render(tr, cam, hour=12)
        assert render_mod.SIGNAL_RGB["green"] in set(img.crop((0, 0, 64, 7)).getdata())

    def test_downtown_frames_are_fast_enough(self, austin):
        import time
        drive = Drive(austin, seed=4, hour=13)
        for _ in range(24 * 6):
            drive.step(1 / 24)
        start = time.process_time()
        for _ in range(48):
            drive.step(1 / 24)
            frame = drive.frame()
        per_frame = (time.process_time() - start) / 48
        assert frame.size == (64, 64)
        assert per_frame < 0.05


# --- drive loop and run ------------------------------------------------------------------

class TestRun:
    def test_local_hour(self):
        from datetime import datetime
        assert local_hour(datetime(2026, 1, 1, 18, 30)) == 18.5

    def test_drive_opens_with_overview_then_drives(self, block):
        drive = Drive(block, seed=1, hour=12)
        first = drive.frame()
        assert render_mod.PATH in set(first.getdata())
        t0 = drive.traffic.ego.s
        for _ in range(int((austin_drive.OVERVIEW_SECONDS + 3) * 24)):
            drive.step(1 / 24)
        assert drive.traffic.ego.s != t0 or drive.traffic.ego.edge is not None
        assert drive.frame().size == (64, 64)

    def test_run_draws_frames_and_clears(self, block):
        matrix = create_autospec(RGBMatrix, instance=True)
        clock = iter(i * 0.05 for i in range(10000))
        with patch.object(austin_drive, "show_banner"), \
                patch.object(world_mod, "load", return_value=block), \
                patch.object(austin_drive.time, "time", side_effect=lambda: next(clock)), \
                patch.object(austin_drive.time, "sleep"):
            austin_drive.run(matrix, duration=2)
        assert matrix.SetImage.call_count > 10
        assert isinstance(matrix.SetImage.call_args[0][0], Image.Image)
        matrix.Clear.assert_called_once()

    def test_run_stops_on_signal(self, block):
        matrix = create_autospec(RGBMatrix, instance=True)
        with patch.object(austin_drive, "show_banner"), \
                patch.object(world_mod, "load", return_value=block), \
                patch.object(austin_drive, "should_stop", return_value=True):
            austin_drive.run(matrix, duration=60)
        matrix.SetImage.assert_not_called()
        matrix.Clear.assert_called_once()

    def test_run_logs_errors_and_still_clears(self):
        matrix = create_autospec(RGBMatrix, instance=True)
        with patch.object(austin_drive, "show_banner"), \
                patch.object(world_mod, "load", side_effect=RuntimeError("boom")), \
                patch.object(austin_drive.logger, "error") as err:
            austin_drive.run(matrix, duration=1)
        err.assert_called_once()
        matrix.Clear.assert_called_once()


# --- map builder ------------------------------------------------------------------------

OSM = """<?xml version="1.0"?>
<osm version="0.6">
 <node id="1" lat="30.2700" lon="-97.7450"/>
 <node id="2" lat="30.2700" lon="-97.7420"><tag k="highway" v="traffic_signals"/></node>
 <node id="3" lat="30.2700" lon="-97.7390"/>
 <node id="4" lat="30.2720" lon="-97.7420"><tag k="highway" v="stop"/></node>
 <node id="5" lat="30.2720" lon="-97.7450"/>
 <node id="6" lat="30.2720" lon="-97.7390"/>
 <node id="10" lat="30.2705" lon="-97.7445"/>
 <node id="11" lat="30.2705" lon="-97.7435"/>
 <node id="12" lat="30.2712" lon="-97.7435"/>
 <node id="13" lat="30.2712" lon="-97.7445"/>
 <node id="20" lat="30.2705" lon="-97.7410"/>
 <node id="21" lat="30.2705" lon="-97.7400"/>
 <node id="22" lat="30.2712" lon="-97.7400"/>
 <node id="23" lat="30.2712" lon="-97.7410"/>
 <node id="30" lat="30.2600" lon="-97.7500"/>
 <node id="31" lat="30.2600" lon="-97.7350"/>
 <node id="32" lat="30.2620" lon="-97.7350"/>
 <node id="33" lat="30.2620" lon="-97.7500"/>
 <node id="40" lat="30.2730" lon="-97.7450"/>
 <node id="41" lat="30.2735" lon="-97.7450"/>
 <way id="100"><nd ref="1"/><nd ref="2"/><nd ref="3"/><tag k="highway" v="primary"/><tag k="name" v="West 5th Street"/><tag k="lanes" v="4"/><tag k="maxspeed" v="35 mph"/></way>
 <way id="101"><nd ref="5"/><nd ref="4"/><nd ref="6"/><tag k="highway" v="residential"/><tag k="name" v="West 7th Street"/></way>
 <way id="102"><nd ref="2"/><nd ref="4"/><tag k="highway" v="secondary"/><tag k="name" v="Lavaca Street"/></way>
 <way id="103"><nd ref="1"/><nd ref="5"/><tag k="highway" v="tertiary"/></way>
 <way id="104"><nd ref="3"/><nd ref="6"/><tag k="highway" v="tertiary"/></way>
 <way id="105"><nd ref="5"/><nd ref="40"/><nd ref="41"/><tag k="highway" v="service"/><tag k="oneway" v="yes"/></way>
 <way id="106"><nd ref="1"/><nd ref="3"/><tag k="highway" v="footway"/></way>
 <way id="200"><nd ref="10"/><nd ref="11"/><nd ref="12"/><nd ref="13"/><nd ref="10"/><tag k="building" v="yes"/><tag k="height" v="300 ft"/></way>
 <way id="201"><nd ref="20"/><nd ref="21"/><nd ref="22"/><nd ref="23"/><nd ref="20"/><tag k="building:part" v="yes"/><tag k="roof:shape" v="dome"/><tag k="height" v="60"/><tag k="min_height" v="20"/><tag k="name" v="Texas State Capitol"/></way>
 <way id="300"><nd ref="30"/><nd ref="31"/></way>
 <way id="301"><nd ref="31"/><nd ref="32"/><nd ref="33"/></way>
 <way id="302"><nd ref="33"/><nd ref="30"/></way>
 <relation id="32671"><member type="way" ref="300" role="outer"/><member type="way" ref="301" role="outer"/><member type="way" ref="302" role="outer"/></relation>
</osm>
"""


class TestBuilder:
    def test_parse_height_and_speed(self):
        assert builder.parse_height("12") == 12
        assert builder.parse_height("100 ft") == pytest.approx(30.48)
        assert builder.parse_height("3,5 m") == 3.5
        assert builder.parse_height("tall") is None and builder.parse_height(None) is None
        assert builder.parse_speed("30 mph") == 30
        assert builder.parse_speed("50") == 31
        assert builder.parse_speed("none") is None

    def test_simplify_drops_collinear_points(self):
        assert builder.simplify([(0, 0), (1, 0.01), (2, 0), (3, 0)], 0.1) == [(0, 0), (3, 0)]
        assert builder.simplify([(0, 0), (1, 5), (2, 0)], 0.1) == [(0, 0), (1, 5), (2, 0)]
        ring = builder.simplify_ring([(0, 0), (5, 0), (10, 0), (10, 10), (0, 10), (0, 0)], 0.1)
        assert sorted(ring) == [(0, 0), (0, 10), (10, 0), (10, 10)]

    def test_clip_ring_to_box(self):
        clipped = builder.clip_ring([(-5, -5), (5, -5), (5, 5), (-5, 5)], 0, 0, 10, 10)
        assert abs(builder.signed_area(clipped)) == pytest.approx(25)
        assert builder.clip_ring([(20, 20), (30, 20), (30, 30)], 0, 0, 10, 10) == []

    def test_assemble_rings_joins_reversed_pieces(self):
        rings = builder.assemble_rings([["a", "b"], ["c", "b"], ["c", "a"], ["x", "y"]])
        assert len(rings) == 1
        assert rings[0][0] == rings[0][-1] and set(rings[0]) == {"a", "b", "c"}

    def test_largest_component_drops_one_way_dead_ends(self):
        edges = [["a", "b", 0, 1, 1], ["b", "c", 0, 1, 1], ["c", "d", 0, 1, 0]]
        assert builder._largest_component(edges) == edges[:2]

    def test_dome_tiers_shrink_upward(self):
        tiers = builder.dome_tiers([(0, 0), (10, 0), (10, 10), (0, 10)], 40, 0)
        tops = [z1 for _r, _z0, z1 in tiers]
        assert tops == sorted(tops) and tops[-1] == pytest.approx(40)
        assert all(len(r) == 8 for r, _z0, _z1 in tiers)

    def test_build_synthetic_osm(self, tmp_path):
        path = tmp_path / "t.osm"
        path.write_text(OSM)
        data = builder.build([str(path)], builder.DEFAULT_BOUNDS)
        assert data["names"][0] in ("", "WEST 5TH STREET")
        assert "WEST 5TH STREET" in data["names"]
        flags = sorted(n[2] for n in data["nodes"])
        assert 1 in flags and 2 in flags
        kinds = [b[0] for b in data["buildings"]]
        assert kinds.count(builder.KIND_LANDMARK) == 4
        tower = next(b for b in data["buildings"] if b[0] == builder.KIND_TOWER)
        assert tower[2] == pytest.approx(91.4, abs=0.1)
        fifth = [e for e in data["edges"] if data["names"][e[6]] == "WEST 5TH STREET"]
        assert fifth and all(e[3] == 2 and e[4] == 2 and e[5] == 35 for e in fifth)
        assert not any(data["classes"][e[2]] == "service" for e in data["edges"])
        assert len(data["water"]) == 1
        world = World(json.loads(json.dumps(data)))
        assert world.route(world.edges[0], world.edges[-1].b) is not None

    def test_lane_tags(self):
        assert builder.parse_turns("left|through;right|", 3) == "162"
        assert builder.parse_turns("left|through", 3) == "" and builder.parse_turns(None, 2) == ""
        assert builder.parse_bus({"lanes:bus:forward": "1"}, ":forward", 3) == "001"
        assert builder.parse_bus({"bus:lanes": "designated|no"}, "", 2) == "10"
        assert builder.parse_bus({"lanes:bus": "2"}, "", 2) == ""
        assert builder.edge_flags({"sidewalk": "separate", "lit": "yes", "cycleway:right": "lane"}) == 7
        assert builder.edge_flags({"sidewalk": "no"}) == 0

    def test_crossing_kinds(self):
        assert builder.crossing_kind({"highway": "crossing", "crossing": "traffic_signals"}) == 1
        assert builder.crossing_kind({"highway": "crossing", "crossing:markings": "zebra"}) == 2
        assert builder.crossing_kind({"highway": "crossing", "crossing": "unmarked"}) == 0
        assert builder.crossing_kind({"highway": "stop"}) == 0

    def test_city_open_data(self):
        rows = [{"hour": "8", "day_of_week": "2", "v": "100", "n": "4"},
                {"hour": "8", "day_of_week": "6", "v": "50", "n": "2"},
                {"hour": "3", "day_of_week": "3", "v": "10", "n": "4"}]
        prof = builder.traffic_profile(rows)
        assert prof["weekday"][8] == 1.0 and prof["weekend"][8] == 0.5 and prof["weekday"][3] == 0.1
        signals = [{"signal_status": "TURNED_ON", "location": {"coordinates": [-97.7404, 30.2747]},
                    "corridor_retiming_zone": "Downtown", "leading_pedestrian_interval": "True",
                    "signal_type": "TRAFFIC"},
                   {"signal_status": "REMOVED_PERMANENTLY", "location": {"coordinates": [-97.74, 30.27]}},
                   {"signal_status": "TURNED_ON", "location": {"coordinates": [-97.7404, 30.2747]},
                    "signal_type": "PHB"}]
        out = builder.city_extras(signals, rows, builder.Projection(*builder.ORIGIN))
        assert out["city_signals"] == [[0, 0, 0, 1, 0], [0, 0, 1, 0, 1]]
        assert out["zones"] == ["Downtown", ""] and out["traffic_profile"] == prof

    def test_build_keeps_street_furniture(self, tmp_path):
        osm = OSM.replace('<node id="41" lat="30.2735" lon="-97.7450"/>', """<node id="41" lat="30.2735" lon="-97.7450"/>
 <node id="50" lat="30.2700" lon="-97.7435"><tag k="highway" v="crossing"/><tag k="crossing" v="marked"/></node>
 <node id="51" lat="30.2701" lon="-97.7430"><tag k="highway" v="street_lamp"/></node>
 <node id="52" lat="30.2702" lon="-97.7430"><tag k="natural" v="tree"/></node>
 <node id="53" lat="30.2702" lon="-97.7425"><tag k="highway" v="bus_stop"/></node>""").replace(
            '<nd ref="1"/><nd ref="2"/><nd ref="3"/><tag k="highway" v="primary"/>',
            '<nd ref="1"/><nd ref="50"/><nd ref="2"/><nd ref="3"/><tag k="highway" v="primary"/><tag k="turn:lanes:forward" v="left|through"/>')
        path = tmp_path / "t.osm"
        path.write_text(osm)
        data = builder.build([str(path)], builder.DEFAULT_BOUNDS)
        assert len(data["crossings"]) == 1 and data["crossings"][0][2] == 2 and data["crossings"][0][3] == 0
        assert len(data["lamps"]) == len(data["trees"]) == len(data["bus_stops"]) == 2
        assert len(data["edge_extra"]) == len(data["edges"])
        assert any(x[1] == "12" for x in data["edge_extra"])
        assert "city_signals" not in data
        w = World(json.loads(json.dumps(data)))
        assert len(w.crosswalks) == 1 and any(e.turns == (1, 2) for e in w.edges)

    def test_shipped_data_is_compact(self):
        path = world_mod.DATA_PATH
        assert os.path.getsize(path) < 200_000
        with gzip.open(path, "rt") as fh:
            assert json.load(fh)["attribution"].startswith("Map data (c) OpenStreetMap")


# --- traffic realism (part A) -------------------------------------------------------------

class TestTrafficRealism:
    def test_osm_turn_lanes_pick_the_lane(self):
        w = World(block_data(lanes=3))
        inc, straight, left = edge_between(w, 0, 1), edge_between(w, 1, 2), edge_between(w, 1, 4)
        assert turn_kind(inc, straight) == TURN_THROUGH and turn_kind(inc, left) == TURN_LEFT
        inc.turns = [TURN_LEFT, TURN_LEFT | TURN_THROUGH, TURN_THROUGH | TURN_RIGHT]
        assert turn_lane(inc, left, current=2) == 1
        assert turn_lane(inc, straight, current=0) == 1
        assert turn_lane(inc, straight, current=2) is None
        inc.bus = (2,)
        assert turn_lane(inc, straight, current=2) == 1
        assert turn_lane(inc, straight, current=2, bus=True) is None

    def test_double_turn_lanes_keep_their_order(self):
        w = World(block_data(lanes=3))
        inc, left = edge_between(w, 0, 1), edge_between(w, 1, 4)
        inc.turns = [TURN_LEFT, TURN_LEFT, TURN_THROUGH]
        assert entry_lane(inc, left, 0) == 0
        assert entry_lane(inc, left, 1) == 1

    def test_bus_lanes_are_left_to_buses(self):
        w = World(block_data(lanes=2))
        e = edge_between(w, 0, 1)
        e.bus = (1,)
        tr = solo(w, e, s=20.0, lane=1, v=5.0)
        assert tr.ego.target_lane() == 0
        assert e.general_lanes() == [0]

    def test_npc_count_follows_city_volume_profile(self, austin):
        assert density(austin, 3) < density(austin, 8) <= density(austin, 17)
        tr = Traffic(austin, seed=2, hour=3)
        assert tr.npc_count == density(austin, 3)
        tr.set_hour(17)
        assert tr.npc_count == density(austin, 17)
        fixed = Traffic(austin, seed=2, npc_count=5)
        fixed.set_hour(17)
        assert fixed.npc_count == 5

    def test_new_cars_appear_out_of_view_and_apart(self, austin):
        tr = Traffic(austin, seed=4, npc_count=0)
        ex, ey, eh = tr.ego.pose()
        made = []
        for _ in range(40):
            npc = tr._spawn(20.0, 200.0, pending=made)
            if npc:
                made.append(npc)
        assert len(made) >= 20
        for i, npc in enumerate(made):
            x, y, _ = npc.pose()
            dist = math.hypot(x - ex, y - ey)
            fwd = (x - ex) * math.cos(eh) + (y - ey) * math.sin(eh)
            side = abs((x - ex) * math.sin(eh) - (y - ey) * math.cos(eh))
            assert not (dist < NPC_HIDDEN and fwd > -15 and side < fwd * 0.9 + 15)
            assert npc.bus or npc.lane in npc.edge.general_lanes()
            for other in made[:i]:
                ox, oy, _ = other.pose()
                assert math.hypot(x - ox, y - oy) >= SPAWN_CLEAR

    def test_new_cars_start_in_a_lane_for_their_next_turn(self, austin):
        tr = Traffic(austin, seed=4, npc_count=0)
        made = []
        for _ in range(60):
            npc = tr._spawn(20.0, 200.0, pending=made)
            if npc:
                made.append(npc)
        cars = [n for n in made if not n.bus]
        assert any(route_turn(n.edge, n.route) != TURN_THROUGH for n in cars)
        for npc in cars:
            need = npc._turn_lane()
            assert need in (None, npc.lane) or need in npc.edge.bus
            assert npc.lane in npc.edge.general_lanes() and npc.lane_pos == npc.lane

    def test_no_two_cars_share_a_lane_spot_downtown(self, austin):
        tr = Traffic(austin, seed=1)
        overlaps = set()
        for _ in range(int(240 / 0.05)):
            tr.step(0.05)
            lanes = {}
            for v in tr.vehicles:
                lanes.setdefault((v.edge.id, round(v.lane_pos)), []).append(v)
            for vs in lanes.values():
                vs.sort(key=lambda v: v.s)
                for a, b in zip(vs, vs[1:]):
                    if b.s - a.s < CAR_LENGTH * 0.8:
                        overlaps.add((id(a), id(b)))
        assert not overlaps

    def test_stalled_claim_lapses(self, block):
        out = edge_between(block, 1, 2)
        a = solo(block, edge_between(block, 0, 1), s=195.0, v=5.0, route=[out])
        other = Vehicle(edge_between(block, 4, 1), 95.0, 0, 5.0, (0, 200, 0), a.rng)
        other.route = [out]
        a.npcs, a.npc_count = [other], 1
        by_edge = a._occupancy()
        assert a._merge_wait(a.ego, out, by_edge) is None
        assert a._merge_wait(other, out, by_edge) is not None
        a.ego.v, a.ego.still, a.ego.reason = 0.0, CLAIM_STALL + 0.5, "CAR"
        a.t += CLAIM_STALL + 0.5
        assert a._merge_wait(other, out, by_edge) is None

    def test_closer_moving_car_merges_first(self, block):
        out = edge_between(block, 1, 2)
        a = solo(block, edge_between(block, 0, 1), s=192.0, v=5.0, route=[out])
        other = Vehicle(edge_between(block, 4, 1), 98.0, 0, 5.0, (0, 200, 0), a.rng)
        other.route = [out]
        a.npcs, a.npc_count = [other], 1
        by_edge = a._occupancy()
        assert a._merge_wait(a.ego, out, by_edge) is not None
        assert a._merge_wait(other, out, by_edge) is None
        a.claims.clear()
        other.v, other.reason = 0.0, "RED"
        assert a._merge_wait(a.ego, out, a._occupancy()) is None

    def test_trip_start_times_every_light_on_the_route(self, austin):
        tr = Traffic(austin, seed=3, npc_count=0)
        assert tr.destination
        with patch.object(austin, "green_wave") as wave:
            tr.start_trip()
        assert wave.call_args.kwargs["skip_near"] is None
        assert wave.call_args.args[0][0] is tr.ego.edge


# --- ego car and night look (part B) ------------------------------------------------------

def junction_data():
    """A 4-lane one-way street whose right turn sits past a 7 m OSM junction link.

    Nodes: 0 -> 1 (150 m), 1 -> 2 (the 7 m link), then 2 -> 3 straight on, 2 -> 4 right,
    2 -> 5 a separate way straight back (a U-turn), and 3 -> 6 a lone 40 degree bend.
    """
    q = 2
    pts = [(0, 0), (150, 0), (157, 0), (257, 0), (157, -100), (0, 6), (334, -64)]
    nodes = [[x * q, y * q, 0] for x, y in pts]
    edges = [[0, 1, 0, 4, 0, 30, 1, []], [1, 2, 0, 4, 0, 30, 1, []], [2, 3, 0, 2, 0, 30, 1, []],
             [2, 4, 0, 2, 0, 30, 2, []], [2, 5, 0, 2, 0, 30, 1, []], [3, 6, 0, 2, 0, 30, 1, []]]
    data = block_data(signal=False, buildings=False)
    data.update(nodes=nodes, edges=edges, bounds=[-50 * q, -150 * q, 400 * q, 50 * q],
                landmarks=[["EAST", 334 * q, -64 * q], ["SOUTH", 157 * q, -100 * q]])
    return data


class TestTurnLanes:
    @pytest.fixture
    def junction(self):
        w = World(junction_data())
        return w, {(e.a.id, e.b.id): e for e in w.edges}

    def test_turn_is_judged_past_short_junction_links(self, junction):
        w, e = junction
        inc, link, right, straight = e[0, 1], e[1, 2], e[2, 4], e[2, 3]
        assert turn_kind(inc, link) == TURN_THROUGH
        assert route_turn(inc, [link, right]) == TURN_RIGHT
        assert route_turn(inc, [link, straight]) == TURN_THROUGH

    def test_no_lane_is_needed_where_the_road_only_goes_one_way(self, junction):
        w, e = junction
        assert turn_kind(e[2, 3], e[3, 6]) == TURN_RIGHT
        assert route_turn(e[2, 3], [e[3, 6]]) == TURN_THROUGH

    def test_no_u_turn_where_another_way_leads_on(self, junction):
        w, e = junction
        assert e[2, 5] not in w.successors(e[1, 2])
        assert set(w.successors(e[1, 2])) == {e[2, 3], e[2, 4]}

    def test_crossing_three_lanes_starts_before_the_usual_zone(self, junction):
        w, e = junction
        far = 150.0 - LANE_CHANGE_ZONE - 25.0
        tr = solo(w, e[0, 1], s=far, lane=0, v=10.0, route=[e[1, 2], e[2, 4]])
        assert tr.ego.target_lane() == 1
        tr.ego.route = [e[1, 2], e[2, 3]]
        assert tr.ego.target_lane() == 0

    def test_car_reaches_the_turn_lane_beyond_a_junction_link(self, junction):
        w, e = junction
        tr = solo(w, e[0, 1], s=20.0, lane=0, v=12.0, route=[e[1, 2], e[2, 4]])
        lanes = []
        for _ in range(int(20 / 0.05)):
            if tr.ego.edge is e[0, 1]:
                lanes.append(tr.ego.lane)
            tr.step(0.05)
            if tr.ego.edge is e[2, 4]:
                break
        assert tr.ego.edge is e[2, 4]
        assert lanes[-1] == 3

    def test_car_boxed_out_of_its_turn_lane_goes_straight_instead(self, junction):
        w, e = junction
        tr = solo(w, e[0, 1], s=125.0, lane=0, v=12.0, route=[e[1, 2], e[2, 4]])
        tr.goal = None
        beside = Vehicle(e[0, 1], 125.0, 1, 12.0, (0, 0, 200), tr.rng)
        beside.route = [e[1, 2], e[2, 3]]
        tr.npcs, tr.npc_count = [beside], 1
        tr.step(0.05)
        assert e[2, 4] not in tr.ego.route
        assert tr.ego.route[:2] == [e[1, 2], e[2, 3]]

    def test_ego_turns_from_a_lane_that_allows_the_turn(self, austin):
        """The ego never makes a turn at a real junction from a lane that may not turn that way."""
        bad = []
        for seed in (2, 5):
            tr = Traffic(austin, seed=seed)
            last = None
            for _ in range(int(240 / 0.1)):
                edge, lane, route = tr.ego.edge, tr.ego.lane, list(tr.ego.route)
                tr.step(0.1)
                if tr.ego.edge is edge or not route or edge.length < sim_mod.LINK:
                    continue
                turn = route_turn(edge, route)
                if turn != TURN_THROUGH and turn_lane(edge, route[0], lane, turn=turn) not in (None, lane):
                    bad.append((seed, round(tr.t), edge.name, lane, turn))
                last = edge
            assert last is not None
        assert bad == []


def crossroads_data(signal=False, lanes=1, east=100):
    """Two two-way roads crossing at node 0; arms end at 1 (west), 2 (east), 3 (south), 4 (north)."""
    q = 2
    pts = [(0, 0), (-150, 0), (east, 0), (0, -100), (0, 100), (east, -100), (east + 100, 0)]
    nodes = [[x * q, y * q, 1 if signal and i == 0 else 0] for i, (x, y) in enumerate(pts)]
    edges = [[1, 0, 0, lanes, lanes, 30, 1, []], [0, 2, 0, lanes, lanes, 30, 1, []],
             [3, 0, 0, lanes, lanes, 30, 2, []], [0, 4, 0, lanes, lanes, 30, 2, []],
             [2, 5, 0, lanes, lanes, 30, 2, []], [2, 6, 0, lanes, lanes, 30, 1, []]]
    data = block_data(signal=False, buildings=False)
    data.update(nodes=nodes, edges=edges, bounds=[-200 * q, -150 * q, (east + 150) * q, 150 * q],
                landmarks=[["EAST", (east + 100) * q, 0], ["NORTH", 0, 100 * q]])
    return data


def _overlap(a, b):
    """Whether two cars' bodies intersect (separating-axis test on their rectangles)."""
    boxes = []
    for veh in (a, b):
        x, y, h = veh.pose()
        c, s = math.cos(h), math.sin(h)
        hl, hw = veh.length / 2 - 0.15, render_mod.CAR_WIDTH / 2 - 0.15
        boxes.append([(x + u * c - v * s, y + u * s + v * c) for u, v in ((hl, hw), (hl, -hw), (-hl, -hw), (-hl, hw))])
    for poly in boxes:
        for i in range(4):
            (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % 4]
            nx, ny = y2 - y1, x1 - x2
            pa = [nx * x + ny * y for x, y in boxes[0]]
            pb = [nx * x + ny * y for x, y in boxes[1]]
            if max(pa) < min(pb) or max(pb) < min(pa):
                return False
    return True


class TestJunctions:
    @pytest.fixture
    def cross(self):
        w = World(crossroads_data())
        return w, {(e.a.id, e.b.id): e for e in w.edges}

    @staticmethod
    def _rival(tr, edge, s, v, route):
        o = Vehicle(edge, s, edge.lanes - 1 if not edge.two_way else 0, v, (0, 0, 200), tr.rng)
        o.route = list(route)
        tr.npcs, tr.npc_count = [o], 1
        return o

    @staticmethod
    def _drive(tr, o, seconds):
        hits, order = 0, []
        for _ in range(int(seconds / 0.05)):
            tr.step(0.05)
            hits += _overlap(tr.ego, o)
            for veh in (tr.ego, o):
                if veh.prev is not None and veh.prev.b.id == 0 and veh not in order:
                    order.append(veh)
        return hits, order

    def test_crossing_paths_never_overlap(self, cross):
        w, e = cross
        tr = solo(w, e[1, 0], s=130.0, v=10.0, route=[e[0, 2], e[2, 6]])
        tr.goal = None
        o = self._rival(tr, e[3, 0], 80.0, 10.0, [e[0, 4]])
        hits, order = self._drive(tr, o, 8.0)
        assert hits == 0
        assert len(order) == 2

    def test_left_turn_waits_for_oncoming_traffic_at_a_green(self):
        w = World(crossroads_data(signal=True))
        e = {(x.a.id, x.b.id): x for x in w.edges}
        with patch.object(w, "signal_state", return_value="green"):
            tr = solo(w, e[1, 0], s=135.0, v=8.0, route=[e[0, 4]])
            tr.goal = None
            o = self._rival(tr, e[2, 0], 80.0, 12.0, [e[0, 1]])
            hits, order = self._drive(tr, o, 10.0)
        assert hits == 0
        assert order == [o, tr.ego]

    def test_car_waits_out_of_the_box_when_the_exit_is_full(self, cross):
        w, e = cross
        tr = solo(w, e[1, 0], s=110.0, v=10.0, route=[e[0, 2], e[2, 6]])
        tr.goal = None
        o = self._rival(tr, e[0, 2], 7.0, 0.0, [e[2, 6]])
        o.top_speed = 0.0
        for _ in range(int(10 / 0.05)):
            tr.step(0.05)
        assert tr.ego.edge is e[1, 0] and tr.ego.v < 0.1
        assert tr.ego.reason == "BOX"
        assert tr.ego.s + tr.ego.length / 2 < e[1, 0].length - STOP_BACK

    def test_straight_onto_a_short_block_lines_up_for_its_turn(self):
        w = World(crossroads_data(lanes=3, east=40))
        e = {(x.a.id, x.b.id): x for x in w.edges}
        tr = solo(w, e[1, 0], s=100.0, lane=0, v=10.0, route=[e[0, 2], e[2, 5]])
        assert turn_kind(e[0, 2], e[2, 5]) == TURN_RIGHT
        assert tr.ego.target_lane() == 1

    def test_two_way_lanes_count_out_from_the_centre_line(self):
        wide = World(crossroads_data(lanes=3))
        arm = next(x for x in wide.edges if x.a.id == 1 and x.b.id == 0)
        assert [arm.lane_offset(k) for k in range(3)] == pytest.approx([0.5 * LANE_WIDTH, 1.5 * LANE_WIDTH, 2.5 * LANE_WIDTH])


class TestNightLook:
    def _scene(self, block, v=8.0, accel=0.0):
        tr = solo(block, edge_between(block, 0, 1), s=20.0, v=v, route=[edge_between(block, 1, 2)])
        tr.ego.accel = accel
        return tr, Camera(*tr.ego.pose())

    def test_brake_lights_glow_when_stopping(self, block):
        r = Renderer(block)
        tr, cam = self._scene(block, v=8.0)
        bright = (255, 40, 30)
        assert bright not in set(r.render(tr, cam, hour=12, hud=False).getdata())
        tr.ego.accel = -3.0
        assert bright in set(r.render(tr, cam, hour=12, hud=False).getdata())

    def test_ego_has_a_glass_cabin_over_a_white_body(self, block):
        tr, cam = self._scene(block)
        img = Renderer(block).render(tr, cam, hour=12, hud=False)
        car = [img.getpixel((x, y)) for x in range(24, 40) for y in range(30, 52)]
        assert sum(min(p) > 150 for p in car) > 5
        assert sum(max(p) < 60 and p[2] >= p[0] for p in car) > 4

    def test_headlights_light_the_road_at_night(self, block):
        tr, cam = self._scene(block)
        r = Renderer(block)
        lit = r.render(tr, cam, hour=23, hud=False)
        with patch.object(Renderer, "_night", staticmethod(lambda pal: 0.0)):
            dark = r.render(tr, cam, hour=23, hud=False)

        def road(img):
            return sum(sum(img.getpixel((x, y))) for x in range(20, 44) for y in range(26, 34))
        assert road(lit) > road(dark) * 1.1

    def test_street_lamps_from_osm_and_lit_ways(self):
        data = block_data()
        data["lamps"] = [100 * 2, 8 * 2]
        w = World(data)
        e = edge_between(w, 0, 1)
        e.flags |= world_mod.EDGE_LIT
        e.twin.flags |= world_mod.EDGE_LIT
        lamps = Renderer(w).lamps
        assert (100, 8) in [tuple(p) for p in lamps.tolist()]
        along = [p for p in lamps.tolist() if 0 <= p[0] <= 200 and abs(p[1]) < 10]
        assert len(along) >= 4
        assert all(math.dist(p, (100, 8)) >= 15 or tuple(p) == (100, 8) for p in along)
        tr = solo(w, e, s=10.0, route=[edge_between(w, 1, 2)])
        img = Renderer(w).render(tr, Camera(*tr.ego.pose()), hour=23, hud=False)
        assert render_mod.LAMP_RGB in set(img.getdata())

    def test_windows_glow_at_night_not_by_day(self, block):
        tr, cam = self._scene(block)
        r = Renderer(block)

        def warm(img):
            return sum(p[0] > 120 and p[0] > p[2] + 50 for p in img.getdata())
        assert warm(r.render(tr, cam, hour=23, hud=False)) > 5
        assert warm(r.render(tr, cam, hour=12, hud=False)) < warm(r.render(tr, cam, hour=23, hud=False))


# --- streets and buildings (part C) -------------------------------------------------------

class TestStreets:
    def test_sidewalks_and_curbs_line_streets_but_not_highways(self):
        data = block_data()
        data["classes"] = ["secondary", "motorway"]
        data["edges"][2][2] = 1
        r = Renderer(World(data))
        assert len(r.s_quad) == 2 * (len(data["edges"]) - 1)
        assert (r.m_kind == 2).sum() == len(r.s_quad)
        hw = edge_between(r.world, 2, 3)
        assert not any(abs(x - 400) < 1 and 10 < y < 90 for x, y in r.s_mid.tolist()) and hw.cls == "motorway"

    def test_marked_crossings_get_zebra_stripes(self):
        data = block_data()
        data["crossings"] = [[100 * 2, 0, 2, 0], [300 * 2, 0, 0, 0]]
        w = World(data)
        r = Renderer(w)
        marked = [cw for cw in w.crosswalks if cw.kind == 2]
        assert len(marked) == 1 and len(w.crosswalks) == 2
        assert len(r.c_quad) == int(marked[0].width / render_mod.CROSS_PITCH)
        assert all(abs(x - 100) <= render_mod.CROSS_DEPTH for x, _y in r.c_mid.tolist())
        tr = solo(w, edge_between(w, 0, 1), s=70.0, route=[edge_between(w, 1, 2)])
        cam = Camera(*tr.ego.pose())

        def white():
            return sum(min(p) > 140 for p in r.render(tr, cam, hour=12, hud=False).getdata())
        striped = white()
        r.c_quad, r.c_mid, r.c_rad = r.c_quad[:0], r.c_mid[:0], r.c_rad[:0]
        r._local_at = None
        assert striped > white() + 5

    def test_osm_trees_are_drawn(self):
        data = block_data()
        data["trees"] = [60 * 2, -8 * 2, 80 * 2, -8 * 2]
        w = World(data)
        r = Renderer(w)
        assert r.trees.tolist() == [[60, -8], [80, -8]]
        tr = solo(w, edge_between(w, 0, 1), s=30.0, route=[edge_between(w, 1, 2)])
        cam = Camera(*tr.ego.pose())
        green = sum(p[1] > p[0] + 25 and p[1] > p[2] + 25 for p in r.render(tr, cam, hour=12, hud=False).getdata())
        r.trees = r.trees[:0]
        r._local_at = None
        bare = sum(p[1] > p[0] + 25 and p[1] > p[2] + 25 for p in r.render(tr, cam, hour=12, hud=False).getdata())
        assert green > bare

    def test_day_walls_get_a_window_grid(self, block):
        r = Renderer(block)
        b = block.buildings[0]
        cam_r, cam_d, cam_v = [-10.0, 10.0, 10.0, -10.0], [30.0, 30.0, 30.0, 30.0], [-5.0, -5.0, 35.0, 35.0]
        day = r._stripes(b, cam_r, cam_d, cam_v, 0.0, 40.0, 30.0, (150, 140, 130), palette(12), 20.0, 0)
        floors = int((40.0 - 1.0 - render_mod.FLOOR * 0.6) / render_mod.FLOOR) + 1
        assert len(day) == floors * int(20.0 / render_mod.WINDOW)
        far = r._stripes(b, cam_r, cam_d, cam_v, 0.0, 40.0, 200.0, (150, 140, 130), palette(12), 20.0, 0)
        assert len(far) < len(day)


# --- HUD (part D) -------------------------------------------------------------------------

class TestHud:
    def test_distance_labels_read_like_us_road_signs(self):
        assert render_mod.distance_label(10) == "50FT"
        assert render_mod.distance_label(100) == "350FT"
        assert render_mod.distance_label(161) == "0.1MI"
        assert render_mod.distance_label(800) == "0.5MI"

    def test_next_turn_names_the_street_and_direction(self, block):
        data = block_data()
        data["names"] = ["", "EAST STREET", "CONGRESS AVENUE", "LAVACA STREET"]
        data["edges"][0][6] = 1
        data["edges"][1][6] = 1
        data["edges"][6][6] = 3
        w = World(data)
        tr = solo(w, edge_between(w, 0, 1), s=50.0, route=[edge_between(w, 1, 2)])
        assert render_mod.next_turn(tr.ego) is None
        tr.ego.route = [edge_between(w, 1, 4)]
        kind, metres, street = render_mod.next_turn(tr.ego)
        assert kind == TURN_LEFT and metres == pytest.approx(150) and street == "LAVACA ST"
        assert render_mod.next_turn(tr.ego, limit=100) is None

    def test_speed_slot_keeps_mph_in_place(self, block):
        tr = solo(block, edge_between(block, 0, 1), s=10.0, route=[edge_between(block, 1, 2)])
        tr.destination = "CONVENTION CTR"
        r = Renderer(block)
        cam = Camera(*tr.ego.pose())
        slots = []
        for mph in (5, 25):
            tr.ego.v = mph * 0.44704
            img = r.render(tr, cam, hour=12)
            slots.append([img.getpixel((x, 3)) for x in range(10, 22)])
        assert slots[0] == slots[1]
        assert render_mod.HUD_DIM in slots[0]

    def test_long_names_scroll_inside_their_box(self):
        long = "SOUTH CONGRESS AVENUE BRIDGE"
        frames = []
        for t in (0.0, 2.0, 3.0):
            img = Image.new("RGB", (64, 7), (0, 0, 0))
            render_mod._marquee(img, long, 10, 40, 1, (255, 255, 255), t)
            frames.append(img)
        assert frames[0].tobytes() != frames[1].tobytes() != frames[2].tobytes()
        for img in frames:
            assert all(img.getpixel((x, y)) == (0, 0, 0) for x in list(range(10)) + list(range(40, 64)) for y in range(7))
        still = []
        for t in (0.0, 9.0):
            img = Image.new("RGB", (64, 7), (0, 0, 0))
            render_mod._marquee(img, "5TH ST", 0, 64, 1, (255, 255, 255), t)
            still.append(img.tobytes())
        assert still[0] == still[1]

    def test_hud_shows_turn_arrow_and_distance(self):
        data = block_data()
        data["names"] = ["", "EAST STREET", "LAVACA STREET"]
        data["edges"][0][6] = 1
        data["edges"][6][6] = 2
        w = World(data)
        tr = solo(w, edge_between(w, 0, 1), s=120.0, route=[edge_between(w, 1, 4)])
        tr.t = 5.0
        img = Renderer(w).render(tr, Camera(*tr.ego.pose()), hour=12)
        arrow = [img.getpixel((1 + x, 58 + y)) for x in range(5) for y in range(5)]
        assert arrow.count(render_mod.PATH) == sum(r.count("1") for r in render_mod.ARROW[TURN_LEFT])
        assert render_mod.HUD_TEXT in set(img.crop((7, 57, 30, 64)).getdata())


class TestStreetLife:
    def _walker(self, w, u=0.0, walking=True, color=(180, 90, 200)):
        p = sim_mod.Pedestrian(w.crosswalks[0], 1, color, __import__("random").Random(1))
        p.u, p.walking, p.along = u, walking, 0.0
        return p

    def test_foot_traffic_follows_the_hour(self, austin):
        assert sim_mod.walkers(austin, 4) < sim_mod.walkers(austin, 17) <= sim_mod.PED_MAX
        assert Traffic(austin, seed=1, hour=17).ped_count == sim_mod.walkers(austin, 17)
        assert Traffic(austin, seed=1, npc_count=3).ped_count == 0

    def test_walkers_wait_for_the_walk_signal(self):
        data = block_data()
        data["crossings"] = [[195 * 2, 0, 1, 0]]
        w = World(data)
        cw = w.crosswalks[0]
        assert cw.controller is not None
        tr = solo(w, edge_between(w, 3, 4), s=50.0)
        p = self._walker(w, u=cw.width / 2 + sim_mod.PED_KERB, walking=False)
        group = cw.controller.group(cw.heading)
        states = set()
        for k in range(int(CYCLE * 2)):
            tr.t = k * 1.0
            states.add((tr._may_cross(p, []), cw.controller.walk(group, tr.t)))
        assert states == {(True, True), (False, False)}

    def test_cars_stop_for_someone_in_the_crossing(self):
        data = block_data(signal=False)
        data["crossings"] = [[100 * 2, 0, 2, 0]]
        w = World(data)
        tr = solo(w, edge_between(w, 0, 1), s=40.0, v=10.0, route=[edge_between(w, 1, 2)])
        p = self._walker(w, u=w.crosswalks[0].width / 2)
        tr.peds = [p]
        (cross_s, _cw), = tr.crossings[tr.ego.edge.id]
        reasons = set()
        while not p.done:
            tr.step(0.05)
            reasons.add(tr.ego.reason)
            if p.on_road():
                assert tr.ego.s + CAR_LENGTH / 2 < cross_s
        assert "PED" in reasons
        for _ in range(200):
            tr.step(0.05)
        assert tr.ego.edge is not edge_between(w, 0, 1) or tr.ego.s > cross_s

    def test_nearer_busy_crossing_is_not_hidden_by_a_farther_one(self):
        data = block_data(signal=False)
        data["crossings"] = [[150 * 2, 0, 2, 0], [60 * 2, 0, 2, 0]]
        w = World(data)
        tr = solo(w, edge_between(w, 0, 1), s=5.0, v=10.0, route=[edge_between(w, 1, 2)])
        far, near = w.crosswalks
        assert [cw for _, cw in tr.crossings[tr.ego.edge.id]] == [near, far]
        tr.peds = []
        for cw in (far, near):
            p = self._walker(w)
            p.crosswalk = cw
            tr.peds.append(p)
        line = tr._stop_line(tr.ego)
        assert tr.ego.reason == "PED" and line < 60.0 - tr.ego.s

    def test_crossing_that_only_reaches_the_outer_lanes_still_counts(self):
        e = edge_between(World(block_data(lanes=4)), 0, 1)
        outer = -e.lane_offset(e.lanes - 1)
        a, b = (100.0, outer - 1.5), (100.0, outer + 1.5)
        assert sim_mod._cross_s(e, a, b) is None
        assert sim_mod._cross_s_lanes(e, a, b) == pytest.approx(100.0)

    def test_walkers_never_step_in_front_of_a_close_car(self):
        data = block_data(signal=False)
        data["crossings"] = [[100 * 2, 0, 2, 0]]
        w = World(data)
        tr = solo(w, edge_between(w, 0, 1), s=85.0, v=12.0, route=[edge_between(w, 1, 2)])
        p = self._walker(w, u=w.crosswalks[0].width / 2 + sim_mod.PED_KERB, walking=False)
        poses = [(v, v.pose()) for v in tr.vehicles]
        assert not tr._may_cross(p, poses)
        tr.ego.edge, tr.ego.s = edge_between(w, 3, 4), 50.0
        assert tr._may_cross(p, [(v, v.pose()) for v in tr.vehicles])

    def test_crossing_tagged_on_a_junction_moves_out_of_the_cross_street(self):
        data = block_data(signal=False)
        data["crossings"] = [[200 * 2, 0, 2, 0]]
        w = World(data)
        cw, = w.crosswalks
        assert abs(abs(cw.x - 200) - (world_mod.LANE_WIDTH + 2.0)) < 0.01
        tr = solo(w, edge_between(w, 4, 5), s=100.0)
        north = edge_between(w, 1, 4), edge_between(w, 4, 1)
        assert not any(tr.crossings.get(e.id) for e in north)
        assert tr.crossings[cw.edge.id] and tr.crossings[cw.edge.twin.id]

    def test_no_car_appears_in_front_of_someone_stepping_off_the_kerb(self):
        data = block_data(signal=False)
        data["crossings"] = [[100 * 2, 0, 2, 0]]
        w = World(data)
        tr = solo(w, edge_between(w, 4, 5), s=100.0)
        p = self._walker(w, u=w.crosswalks[0].width / 2 + 0.5)
        assert not p.on_road()
        tr.peds = [p]
        car = sim_mod.Vehicle(edge_between(w, 0, 1), 90.0, 0, 10.0, (200, 200, 200), tr.rng)
        assert tr._near_walker(car, *car.pose()[:2])

    def test_bus_dwells_at_the_osm_stop_then_leaves(self):
        data = block_data(signal=False)
        data["bus_stops"] = [100 * 2, -6 * 2]
        w = World(data)
        tr = solo(w, edge_between(w, 4, 5), s=100.0)
        edge = edge_between(w, 0, 1)
        assert [round(s) for s in tr.stops[edge.id]] == [100]
        bus = sim_mod.Bus(edge, 40.0, 0, 8.0, (236, 236, 240), tr.rng)
        bus.route = [edge_between(w, 1, 2)]
        tr.npcs = [bus]
        reasons, held = set(), 0.0
        for _ in range(int(40 / 0.05)):
            tr.step(0.05)
            reasons.add(bus.reason)
            if bus.edge is edge and abs(bus.s + bus.length / 2 - 100 - sim_mod.BUS_DOOR) < 1.5 and bus.v < 0.3:
                held += 0.05
        assert "BUS" in reasons
        assert held >= sim_mod.BUS_DWELL - 0.5
        assert bus.edge is not edge

    def test_scooters_keep_to_scooter_speed(self):
        block = World(block_data(signal=False))
        tr = solo(block, edge_between(block, 4, 5), s=100.0)
        edge = edge_between(block, 0, 1)
        assert edge.speed > sim_mod.SCOOTER_SPEED
        sc = sim_mod.Scooter(edge, 5.0, 0, 0.0, (60, 200, 90), tr.rng)
        sc.route = [edge_between(block, 1, 2)]
        tr.npcs = [sc]
        top = 0.0
        for _ in range(int(12 / 0.05)):
            tr.step(0.05)
            top = max(top, sc.v)
        assert sim_mod.SCOOTER_SPEED - 0.5 < top <= sim_mod.SCOOTER_SPEED + 0.01

    def test_walkers_and_buses_are_drawn(self):
        data = block_data(signal=False, buildings=False)
        data["crossings"] = [[100 * 2, 0, 2, 0]]
        w = World(data)
        r = Renderer(w)
        tr = solo(w, edge_between(w, 0, 1), s=80.0, v=8.0, route=[edge_between(w, 1, 2)])
        cam = Camera(*tr.ego.pose())

        def purple():
            img = r.render(tr, cam, hour=12, hud=False)
            return sum(p[0] > 140 and p[2] > 150 and p[1] < 120 for p in img.getdata())
        assert purple() == 0
        tr.peds = [self._walker(w, u=-2.0)]
        assert purple() > 0
        tr.peds = []

        tr.npcs = []
        empty = r.render(tr, cam, hour=12, hud=False)

        def drawn(kind):
            npc = kind(edge_between(w, 0, 1), 110.0, 0, 8.0, (236, 236, 240), tr.rng)
            npc.route = [edge_between(w, 1, 2)]
            tr.npcs = [npc]
            img = r.render(tr, cam, hour=12, hud=False)
            rows = [y for y in range(64) for x in range(64) if img.getpixel((x, y)) != empty.getpixel((x, y))]
            return len(rows), min(rows)
        (bus_px, bus_top), (car_px, car_top) = drawn(sim_mod.Bus), drawn(Vehicle)
        assert bus_px > car_px * 2 and bus_top < car_top
