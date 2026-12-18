"""Portal Arena: maps, portal rules, respawn, bot play, rendering and the run loops."""

import math
import time

import pytest

from src.display import _shared
from src.input import Button, EventType, InputEvent

import src.display.portal_arena as pa
from src.display.portal_arena import game as rules
from src.display.portal_arena.bot import Bot
from src.display.portal_arena.game import Game, Portal, rotate, rotation
from src.display.portal_arena.maps import ARENAS, COLS, ROWS, Arena
from src.display.portal_arena.render import PORTAL, Renderer

NORMALS = [(1, 0), (-1, 0), (0, 1), (0, -1)]
LEFT_FACE = (0, 4, 1, 0)
TOP_FACE = (5, 0, 0, 1)


class FakeController:
    def __init__(self, events_script=None, directions=None, held=None, quit_after=None):
        self._events = list(events_script or [])
        self._directions = directions
        self._held = dict(held or {})
        self._quit_after = quit_after
        self.poll_count = 0
        self.rumble_calls = []

    def poll_events(self):
        self.poll_count += 1
        if self._quit_after is not None and self.poll_count >= self._quit_after:
            self._held[Button.START] = True
            self._held[Button.SELECT] = True
        if self._events:
            return self._events.pop(0)
        return []

    def get_direction(self):
        if isinstance(self._directions, list):
            return self._directions.pop(0) if self._directions else None
        return self._directions

    def is_pressed(self, button):
        return bool(self._held.get(button, False))

    def is_connected(self):
        return True

    def start_hold_seconds(self):
        return 0.0

    def rumble(self, strength=1.0, duration_ms=200):
        self.rumble_calls.append((strength, duration_ms))


class RecordingMatrix:
    def __init__(self):
        self.images = []
        self.cleared = 0

    def SetImage(self, image, *args, **kwargs):
        self.images.append(image)

    def Clear(self):
        self.cleared += 1


@pytest.fixture(autouse=True)
def _fast_clock(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda *a, **k: None)
    monkeypatch.setattr(pa, "show_banner", lambda *a, **k: True)
    _shared.clear_stop()
    yield
    _shared.clear_stop()


def _ev(button, etype=EventType.PRESSED):
    return InputEvent(button, etype, 0.0)


def _pair(game, owner, a=LEFT_FACE, b=TOP_FACE):
    game.portals[(owner, "A")] = Portal(owner, "A", *a)
    game.portals[(owner, "B")] = Portal(owner, "B", *b)


def _place(player, cell):
    player.x, player.y = Arena.center(*cell)


class TestMaps:
    @pytest.mark.parametrize("index", range(len(ARENAS)))
    def test_arena_is_closed_symmetric_and_connected(self, index):
        name, rows = ARENAS[index]
        assert len(rows) == ROWS and all(len(r) == COLS for r in rows), name
        for r in range(ROWS):
            for c in range(COLS):
                assert rows[r][c] == rows[ROWS - 1 - r][COLS - 1 - c], (name, r, c)
        assert all(ch == "#" for ch in rows[0] + rows[-1])
        assert all(r[0] == "#" and r[-1] == "#" for r in rows)
        arena = Arena(index)
        assert len(arena.spawns) == 4
        reach = arena.distances(arena.spawns[0])
        assert set(reach) == set(arena.open_cells())


class TestPortalRules:
    @pytest.mark.parametrize("n_in", NORMALS)
    @pytest.mark.parametrize("n_out", NORMALS)
    def test_straight_in_comes_straight_out(self, n_in, n_out):
        c, s = rotation(n_in, n_out)
        vx, vy = rotate(c, s, -n_in[0], -n_in[1])
        assert vx == pytest.approx(n_out[0]) and vy == pytest.approx(n_out[1])

    def test_bullet_through_own_portal_leaves_the_exit_face(self):
        game = Game(0)
        _pair(game, 0)
        x, y = Arena.center(3, 4)
        path = game.trace(0, x, y, math.pi, 30)
        through = [(px, py) for px, py, hops in path if hops == 1]
        assert through, "bullet never warped"
        exit_x = Portal(0, "B", *TOP_FACE).center[0]
        assert all(abs(px - exit_x) < 1.7 for px, _ in through)
        assert through[-1][1] > through[0][1]

    def test_opponent_portal_is_a_plain_wall(self):
        game = Game(0)
        _pair(game, 1)
        x, y = Arena.center(3, 4)
        path = game.trace(0, x, y, math.pi, 30)
        assert path and all(h == 0 for _, _, h in path)

    def test_walking_into_own_portal_teleports(self):
        game = Game(0)
        _pair(game, 0)
        p = game.players[0]
        _place(p, (1, 4))
        events = []
        for _ in range(10):
            events += game.move(0, -1, 0)
            if events:
                break
        assert [e.kind for e in events] == ["teleport"]
        assert game.arena.cell_of(p.x, p.y) == (5, 1)
        assert (p.fx, p.fy) == pytest.approx((0.0, 1.0))

    def test_portal_shot_opens_on_the_wall_face_it_hits(self):
        game = Game(0)
        p = game.players[0]
        _place(p, (1, 4))
        assert game.fire_portal(0, "A", math.pi)
        for _ in range(10):
            game.tick()
        portal = game.portal(0, "A")
        assert portal is not None and portal.face == LEFT_FACE
        assert game.arena.wall(portal.gx, portal.gy)
        assert not game.arena.wall(*portal.exit_cell)
        assert game.arena.wall_at(portal.center[0] - 0.5, portal.center[1])

    def test_new_portal_replaces_the_same_kind(self):
        game = Game(0)
        p = game.players[0]
        _place(p, (1, 4))
        game.fire_portal(0, "A", math.pi)
        for _ in range(20):
            game.tick()
        game.fire_portal(0, "A", -math.pi / 2)
        for _ in range(20):
            game.tick()
        assert game.portal(0, "A").face == (1, 0, 0, 1)
        assert len(game.portals) == 1

    def test_cannot_open_on_the_opponents_portal(self):
        game = Game(0)
        game.portals[(1, "A")] = Portal(1, "A", *LEFT_FACE)
        _place(game.players[0], (1, 4))
        game.fire_portal(0, "A", math.pi)
        events = []
        for _ in range(10):
            events += game.tick()
        assert "fizzle" in [e.kind for e in events]
        assert game.portal(0, "A") is None


class TestCombat:
    def _shoot_at(self, game, target_id):
        target = game.players[target_id]
        game.bullets.append(rules.Bullet(target.x - 3, target.y, rules.BULLET_SPEED, 0.0, 1 - target_id))
        return game.tick()

    def test_shield_blocks_a_hit(self):
        game = Game(0)
        events = self._shoot_at(game, 1)
        assert "block" in [e.kind for e in events]
        assert game.players[1].hp == rules.MAX_HP

    def test_respawn_is_far_from_the_enemy(self):
        for foe_cell, expected in (((1, 1), (14, 12)), ((14, 12), (1, 1))):
            game = Game(0)
            _place(game.players[0], foe_cell)
            victim = game.players[1]
            victim.alive, victim.respawn = False, 1
            events = game.tick()
            assert "spawn" in [e.kind for e in events]
            assert game.arena.cell_of(victim.x, victim.y) == expected
            assert victim.shield > 0 and victim.hp == rules.MAX_HP

    def test_kill_scores_clears_victim_bullets_and_fifth_wins(self):
        game = Game(0)
        shooter, victim = game.players
        shooter.score = rules.WIN_SCORE - 1
        victim.shield, victim.hp = 0, 1
        game.bullets.append(rules.Bullet(1.0 * 30, 40.0, 0.0, 0.0, 1))
        events = self._shoot_at(game, 1)
        kinds = [e.kind for e in events]
        assert "kill" in kinds and "win" in kinds
        assert game.over and game.winner == 0 and shooter.score == rules.WIN_SCORE
        assert not any(b.owner == 1 for b in game.bullets)


class TestBot:
    def _play(self, seed, ticks):
        game = Game(seed, arena=seed)
        bots = (Bot(seed), Bot(seed + 7))
        for _ in range(ticks):
            for pid in (0, 1):
                pa._apply(game, pid, *bots[pid].update(game, pid))
            game.tick()
            if game.over:
                break
        return game

    def test_bots_finish_a_match_with_deliberate_portal_kills(self):
        portal_kills = 0
        for seed in range(2):
            game = self._play(seed, 2400)
            assert game.over, "match did not finish in 2 minutes"
            portal_kills += game.stats["portal_kills"]
        assert portal_kills >= 1

    def test_bot_returns_a_valid_command(self):
        game = Game(0)
        dx, dy, fire, portal = Bot(0).update(game, 0)
        assert dx in (-1, 0, 1) and dy in (-1, 0, 1)
        assert fire is None or isinstance(fire, float)
        assert portal is None or portal[0] in rules.KINDS


class TestRender:
    def test_frame_is_64_square_and_shows_portals(self):
        game = Game(0)
        _pair(game, 0)
        renderer = Renderer(0)
        game.portals[(0, "A")].age = 10
        img = renderer.draw(game)
        assert img.size == (64, 64) and img.mode == "RGB"
        pixels = set(img.getdata())
        lit = {px for px in pixels if px != (0, 0, 0)}
        assert len(lit) > 5
        near = [c for c in pixels if c[0] > 150 and 50 < c[1] < 150 and c[2] < 40]
        assert near, "orange portal not drawn: %s" % (PORTAL[(0, 'A')],)

    def test_events_drive_effects(self):
        game = Game(0)
        renderer = Renderer(0)
        renderer.observe(game, [rules.Event("kill", 30, 30, 0, True)])
        assert renderer.popups and renderer.popups[0][2] == "PORTAL"
        renderer.draw(game)
        assert renderer.particles


class TestRunLoops:
    def _capture(self, monkeypatch):
        made = []

        def factory(*args, **kwargs):
            made.append(Game(*args, **kwargs))
            return made[-1]

        monkeypatch.setattr(pa, "Game", factory)
        return made

    def test_demo_draws_and_clears(self):
        matrix = RecordingMatrix()
        pa.run(matrix, duration=0.3)
        assert matrix.images and matrix.images[0].size == (64, 64)
        assert matrix.cleared == 1

    def test_start_select_quits(self):
        matrix = RecordingMatrix()
        controller = FakeController(quit_after=4)
        pa.run(matrix, controller=controller)
        assert controller.poll_count == 4
        assert matrix.cleared == 1

    def test_a_fires(self, monkeypatch):
        made = self._capture(monkeypatch)
        controller = FakeController(events_script=[[], [_ev(Button.A)]], quit_after=4)
        pa.run(RecordingMatrix(), controller=controller)
        assert made[0].stats["shots"] >= 1

    def test_tap_b_fires_a_portal_and_alternates(self, monkeypatch):
        made = self._capture(monkeypatch)
        script = [[], [_ev(Button.B)]] + [[]] * 18 + [[_ev(Button.B)]]
        turn_down = [None] * 5 + [(0, 1)] * 3 + [None] * 60
        controller = FakeController(events_script=script, directions=turn_down, quit_after=len(script) + 30)
        pa.run(RecordingMatrix(), controller=controller)
        game = made[0]
        a, b = game.portal(0, "A"), game.portal(0, "B")
        assert a is not None and b is not None and a.face != b.face

    def test_hold_b_aims_without_moving(self):
        pad = pa._Pad()
        player = Game(0).players[0]
        controller = FakeController(directions=(0, 1), held={Button.B: True})
        dx, dy, fire, portal = pad.read(controller, [], player)
        assert (dx, dy, fire, portal) == (0, 0, None, None)
        controller._held[Button.B] = False
        controller._directions = None
        _, _, _, portal = pad.read(controller, [], player)
        assert portal == (None, pytest.approx(math.pi / 2))
