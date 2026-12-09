"""Tests for the dungeon crawl.

The layout contract from worldgen is the load-bearing part: the autopilot
can only be as reliable as the guarantee that every floor is beatable. The
rest pins grid movement, telegraphed combat, the hero's priorities, the
phase machine, visibility, and the isometric projection the renderer is
built on.
"""

import random

import pytest
from PIL import Image

from src.display import dungeon
from src.display.dungeon import DungeonGame, Renderer, WIDTH, HEIGHT
from src.display.dungeon import art, render
from src.display.dungeon.constants import (
    DT, MAP_W, MAP_H, T_WALL, T_DOOR, T_LOCKED, T_STAIRS, T_FLOOR,
    HERO_MAX_HP, MAX_POTIONS, LOW_HP, PHASE_PLAY, PHASE_DESCEND, PHASE_DEATH,
    DESCEND_TIME, DEATH_TIME, ENEMY_STATS, STEP_TIME, ATTACK_TIME,
    TILE_W, TILE_H, WALL_H, STUB_H, CAM_X, CAM_Y, FLOOR_TEX,
)
from src.display.dungeon.entities import Monster, Pickup, ease
from src.display.dungeon.hero import Hero
from src.display.dungeon.worldgen import Door, FloorMap, generate, _flood


class _Recorder:
    def __init__(self):
        self.frames = 0
        self.last = None
        self.cleared = 0

    def SetImage(self, image, *a, **k):
        self.frames += 1
        self.last = image.copy()

    def Clear(self):
        self.cleared += 1


@pytest.fixture(autouse=True)
def _clear_stop():
    from src.display import _shared
    _shared.clear_stop()
    yield
    _shared.clear_stop()


def _game(seed=2):
    return DungeonGame(rng=random.Random(seed))


def _arena(game, w=8, h=6, hero=(2, 2), facing=0):
    """Swap in a plain walled room with nothing in it."""
    fm = FloorMap(1)
    for y in range(1, 1 + h):
        for x in range(1, 1 + w):
            fm.grid[y][x] = T_FLOOR
    fm.rooms = [(1, 1, w, h)]
    fm.stairs = (w, h)
    fm.grid[h][w] = T_STAIRS
    fm.key_pos = None
    game.fm = fm
    game.monsters = []
    game.pickups = []
    game.hero.place(*hero, facing)
    game.hero.has_key = True
    game.seen = set()
    game.visible = set()
    game._sight_key = None
    game.look()
    return fm


def _tick(game, seconds):
    for _ in range(int(round(seconds / DT))):
        game.update(DT)


# --- worldgen contract -------------------------------------------------------

@pytest.mark.parametrize("seed", range(12))
def test_every_floor_is_beatable(seed):
    """Key reachable without the key; stairs locked until you have it."""
    fm = generate(1, random.Random(seed))
    start = (int(fm.start[0]), int(fm.start[1]))
    no_lock = _flood(fm, start, locked_block=True)
    open_world = _flood(fm, start, locked_block=False)
    all_floor = {(x, y) for y in range(MAP_H) for x in range(MAP_W)
                 if fm.tile(x, y) != T_WALL}
    assert open_world == all_floor, "unreachable floor cells"
    if fm.key_pos is not None:
        assert fm.key_pos in no_lock, "key is behind a locked door"
        assert fm.stairs not in no_lock, "stairs not actually guarded"
    assert fm.tile(*fm.stairs) == T_STAIRS


@pytest.mark.parametrize("seed", range(6))
def test_spawns_are_on_open_floor(seed):
    fm = generate(3, random.Random(seed))
    for kind, x, y in fm.enemy_spawns + fm.pickup_spawns:
        assert fm.tile(int(x), int(y)) == T_FLOOR


def test_deeper_floors_spawn_more_enemies():
    counts = []
    for depth in (1, 5):
        n = []
        for seed in range(5):
            fm = generate(depth, random.Random(seed))
            n.append(len(fm.enemy_spawns))
        counts.append(sum(n) / len(n))
    assert counts[1] > counts[0]


def test_door_opens_over_time_and_reports_passable():
    d = Door(locked=True)
    assert not d.passable
    d.opening = True
    for _ in range(60):
        d.update(1 / 30)
    assert d.open_t == pytest.approx(1.0)
    assert d.passable


# --- entities ----------------------------------------------------------------

def test_ease_is_clamped_and_smooth():
    assert ease(-1) == 0 and ease(2) == 1
    assert ease(0.5) == pytest.approx(0.5)


def test_pickup_snaps_to_its_cell():
    p = Pickup("gold", 3.5, 4.5)
    assert (p.x, p.y) == (3, 4)


def test_monster_dies_and_puffs_out():
    m = Monster("skeleton", 4.5, 4.5)
    for _ in range(ENEMY_STATS["skeleton"][0]):
        m.hit(1)
    assert not m.alive and not m.gone
    g = _game()
    _arena(g)
    for _ in range(30):
        m.update(g, DT, random.Random(0))
    assert m.gone


def test_monster_walks_cell_to_cell_toward_the_hero():
    g = _game()
    _arena(g, hero=(1, 3))
    m = Monster("skeleton", 7, 3)
    m.awake = True
    g.monsters = [m]
    cells = set()
    for _ in range(int(3 / DT)):
        m.update(g, DT, g.rng)
        cells.add((m.x, m.y))
        x, y = m.pos()
        assert abs(x - (m.x + 0.5)) <= 1 and abs(y - (m.y + 0.5)) <= 1
    assert (2, 3) in cells
    assert all(isinstance(c, int) for cell in cells for c in cell)


def test_monster_telegraphs_before_it_hurts():
    g = _game()
    _arena(g, hero=(2, 2))
    m = Monster("slime", 3, 2)
    g.monsters = [m]
    m.update(g, DT, g.rng)
    assert m.windup is not None and g.hero.hp == HERO_MAX_HP
    hp_seen = []
    for _ in range(int(ENEMY_STATS["slime"][4] / DT) + 2):
        m.update(g, DT, g.rng)
        hp_seen.append(g.hero.hp)
    assert 0 < m.lunge or m.windup is None
    assert hp_seen[0] == HERO_MAX_HP
    assert hp_seen[-1] == HERO_MAX_HP - ENEMY_STATS["slime"][2]


def test_windup_whiffs_if_the_hero_stepped_away():
    g = _game()
    _arena(g, hero=(2, 2))
    m = Monster("slime", 3, 2)
    g.monsters = [m]
    m.update(g, DT, g.rng)
    g.hero.place(2, 5, 0)
    for _ in range(40):
        m.update(g, DT, g.rng)
    assert g.hero.hp == HERO_MAX_HP


def test_sleeping_monster_wakes_on_sight():
    g = _game()
    _arena(g, hero=(1, 1))
    m = Monster("bat", 4, 1)
    g.monsters = [m]
    m.update(g, DT, g.rng)
    assert m.awake


def test_monsters_never_share_a_cell():
    g = _game()
    _arena(g, hero=(1, 1))
    g.monsters = [Monster("bat", 6, 4), Monster("bat", 7, 5), Monster("slime", 6, 6)]
    for m in g.monsters:
        m.awake = True
    for _ in range(int(6 / DT)):
        for m in g.monsters:
            m.update(g, DT, g.rng)
        cells = [(m.x, m.y) for m in g.monsters]
        assert len(cells) == len(set(cells))
        assert (g.hero.x, g.hero.y) not in cells


# --- hero ----------------------------------------------------------------------

def test_hero_pos_eases_through_a_step():
    h = Hero(2, 2, facing=0)
    assert h.pos() == (2.5, 2.5)
    h.action = ("step", STEP_TIME / 2, STEP_TIME, (1, 2))
    x, y = h.pos()
    assert 1.5 < x < 2.5 and y == pytest.approx(2.5)
    h.action = ("step", STEP_TIME * 0.01, STEP_TIME, (1, 2))
    assert h.pos()[0] < 1.6


def test_hero_occupies_both_cells_mid_step():
    h = Hero(3, 3)
    h.action = ("step", 0.1, STEP_TIME, (2, 3))
    assert h.occupies((3, 3)) and h.occupies((2, 3)) and h.in_transit()
    assert not h.occupies((4, 3))


def test_hero_turns_then_attacks_an_adjacent_monster():
    g = _game()
    _arena(g, hero=(3, 3), facing=0)
    m = Monster("skeleton", 3, 4)
    g.monsters = [m]
    g.hero.think = 0
    g.hero.decide(g)
    assert g.hero.kind == "turn" and g.hero.facing == 1
    g.hero.action = None
    g.hero.decide(g)
    assert g.hero.kind == "attack"
    for _ in range(int(ATTACK_TIME / DT) + 1):
        g.hero.update(g, DT)
    assert m.hp == ENEMY_STATS["skeleton"][0] - 1


def test_hero_turns_the_short_way():
    g = _game()
    _arena(g, hero=(3, 3), facing=0)
    g.monsters = [Monster("slime", 3, 2)]
    g.hero.decide(g)
    assert g.hero.facing == 3 and g.hero.action[3] == -1


def test_hero_drinks_at_low_hp():
    g = _game()
    _arena(g)
    g.hero.hp, g.hero.potions = LOW_HP, 1
    g.hero.decide(g)
    assert g.hero.kind == "drink"
    _tick(g, 1.0)
    assert g.hero.potions == 0 and g.hero.hp > LOW_HP


def test_hero_walks_to_loot_and_collects_it():
    g = _game()
    _arena(g, hero=(2, 2), facing=0)
    g.pickups = [Pickup("gold", 5, 2)]
    _tick(g, 3)
    assert g.pickups == [] and g.hero.gold > 0
    assert any(e[1] == "pickup" for e in g.events)


def test_hero_opens_a_door_before_walking_through():
    g = _game()
    fm = _arena(g, hero=(2, 2), facing=0)
    for y in range(1, 7):
        fm.grid[y][4] = T_WALL
    fm.grid[2][4] = T_DOOR
    fm.doors[(4, 2)] = Door()
    g.pickups = [Pickup("gold", 6, 2)]
    positions = []
    for _ in range(int(5 / DT)):
        g.update(DT)
        if g.hero.x == 4:
            positions.append(fm.doors[(4, 2)].passable)
    assert positions and all(positions)
    assert g.hero.gold > 0


def test_hero_needs_the_key_for_a_locked_door():
    g = _game()
    fm = _arena(g, hero=(2, 2), facing=0)
    fm.doors[(3, 2)] = Door(locked=True)
    fm.grid[2][3] = T_LOCKED
    g.hero.has_key = False
    g.open_door((3, 2))
    assert not fm.doors[(3, 2)].opening
    g.hero.has_key = True
    g.open_door((3, 2))
    assert fm.doors[(3, 2)].opening


def test_hero_goes_for_the_key_then_the_stairs():
    g = _game()
    fm = _arena(g, hero=(2, 2), facing=0)
    fm.key_pos = (2, 5)
    g.pickups = [Pickup("key", 2, 5)]
    g.hero.has_key = False
    _tick(g, 12)
    assert g.depth == 2
    names = [e[1] for e in g.events]
    assert names.index("pickup") < names.index("descend")


def test_hero_never_walks_through_walls_or_monsters():
    g = _game(7)
    for _ in range(int(120 / DT)):
        g.update(DT)
        if g.phase != PHASE_PLAY:
            continue
        h = g.hero
        assert g.fm.tile(h.x, h.y) != T_WALL
        for m in g.monsters:
            assert not (m.alive and (m.x, m.y) == (h.x, h.y))


@pytest.mark.parametrize("seed", range(3))
def test_hero_keeps_busy_and_makes_progress(seed):
    g = _game(seed)
    worst = 0.0
    for _ in range(int(180 / DT)):
        g.update(DT)
        worst = max(worst, g.hero.idle)
    assert worst < 2.0
    assert g.deepest >= 3


# --- game ----------------------------------------------------------------------

def test_strike_kills_and_may_drop_gold():
    g = _game()
    _arena(g)
    g.rng = random.Random(1)
    m = Monster("slime", 4, 4)
    m.gold_chance = 1.0
    g.monsters = [m]
    g.strike((4, 4))
    g.strike((4, 4))
    assert not m.alive
    assert any(p.kind == "gold" and (p.x, p.y) == (4, 4) for p in g.pickups)
    g.strike((5, 5))
    assert g.events[-1][1] == "miss"


def test_potion_pickup_respects_cap():
    g = _game()
    g.hero.potions = MAX_POTIONS
    g.hero.hp = 1
    g.collect("potion")
    assert g.hero.potions == MAX_POTIONS and g.hero.hp > 1
    g.hero.potions = 0
    g.collect("potion")
    assert g.hero.potions == 1


def test_key_pickup_sets_flag():
    g = _game()
    g.collect("key")
    assert g.hero.has_key and g.fm.key_pos is None and g.toast[0] == "KEY"


def test_descend_loads_a_deeper_floor_once():
    g = _game()
    fm = _arena(g, hero=(8, 6))
    g.arrive(g.hero)
    assert g.phase == PHASE_DESCEND
    _tick(g, DESCEND_TIME / 2 + DT)
    assert g.depth == 2 and g.fm is not fm
    deeper = g.fm
    _tick(g, DESCEND_TIME / 2)
    assert g.phase == PHASE_PLAY and g.fm is deeper and g.depth == 2


def test_death_restarts_the_run():
    g = _game()
    g.load_floor(4)
    g.hurt_hero(HERO_MAX_HP)
    assert g.phase == PHASE_DEATH
    _tick(g, DEATH_TIME + DT)
    assert g.phase == PHASE_PLAY and g.depth == 1 and g.runs == 2
    assert g.hero.hp == HERO_MAX_HP and g.deepest == 4


def test_line_of_sight_is_blocked_by_walls():
    g = _game()
    fm = _arena(g)
    assert g.line_of_sight(1, 1, 6, 1)
    fm.grid[1][3] = T_WALL
    assert not g.line_of_sight(1, 1, 6, 1)


def test_hero_starts_facing_open_space():
    g = _game(4)
    dx, dy = [(1, 0), (0, 1), (-1, 0), (0, -1)][g.hero.facing]
    assert not g.fm.is_solid(g.hero.x + dx, g.hero.y + dy)


def test_event_log_is_bounded():
    g = _game()
    for i in range(700):
        g.event("x", i)
    assert len(g.events) <= 500


# --- art -----------------------------------------------------------------------

def test_themes_cycle_every_three_floors():
    names = [art.theme_for(d)["name"] for d in range(1, 14)]
    assert names[:3] == ["crypt"] * 3 and names[3] == "sewer"
    assert names[12] == "crypt"


def test_block_pixels_cover_a_closed_diamond_and_two_faces():
    px = art.block_pixels(WALL_H)
    faces = {}
    for x, y, face, u, v in px:
        faces.setdefault(face, []).append((x, y))
        assert 0 <= x < TILE_W and 0 <= y < TILE_H + WALL_H
    assert len(faces) == 3
    assert len(faces["top"]) == TILE_W * TILE_H // 2
    assert len(px) == len(set((x, y) for x, y, *_ in px)), "overlapping pixels"
    assert min(y for _, y, *_ in px) == 0


def test_stub_block_is_shorter_than_a_full_one():
    theme = art.theme_for(1)
    tall, _ = art.build_block(theme, WALL_H)
    stub, _ = art.build_block(theme, STUB_H)
    assert tall.height == TILE_H + WALL_H and stub.height == TILE_H + STUB_H
    assert tall.getchannel("A").getbbox()[3] == tall.height


def test_block_faces_are_shaded_differently():
    img, _ = art.build_block(art.theme_for(1), WALL_H)
    left = img.getpixel((2, TILE_H + 6))
    right = img.getpixel((TILE_W - 3, TILE_H + 6))
    assert left[3] == right[3] == 255
    assert sum(left[:3]) > sum(right[:3]), "right face should be the darker one"


def test_ember_cracks_glow_and_other_themes_do_not():
    ember = [t for t in art.THEMES if t["name"] == "ember"][0]
    crypt = art.theme_for(1)
    _, glow = art.build_block(ember, WALL_H, left=art.CRACK)
    assert glow.getbbox() is not None
    _, dull = art.build_block(crypt, WALL_H, left=art.CRACK)
    assert dull.getbbox() is None


def test_locked_door_differs_from_a_plain_one():
    theme = art.theme_for(1)
    plain, _ = art.build_block(theme, WALL_H, door=T_DOOR)
    locked, _ = art.build_block(theme, WALL_H, door=T_LOCKED)
    assert list(plain.getdata()) != list(locked.getdata())


def test_floor_texture_is_black_under_walls_and_glows_on_stairs():
    fm = generate(1, random.Random(5))
    floor, glow = art.floor_texture(fm, 1)
    assert floor.size == (MAP_W * FLOOR_TEX, MAP_H * FLOOR_TEX)
    wall = next((x, y) for y in range(MAP_H) for x in range(MAP_W) if fm.tile(x, y) == T_WALL)
    assert floor.getpixel((wall[0] * FLOOR_TEX + 4, wall[1] * FLOOR_TEX + 4)) == (0, 0, 0)
    sx, sy = fm.stairs
    assert glow.crop((sx * FLOOR_TEX, sy * FLOOR_TEX,
                      (sx + 1) * FLOOR_TEX, (sy + 1) * FLOOR_TEX)).getbbox() is not None


def test_sprites_are_well_formed():
    everything = [s for frames in art.SPRITES.values() for s in frames]
    everything += art.HERO["front"] + art.HERO["back"] + art.FLAMES
    for s in everything:
        assert s.img.mode == "RGBA" and s.glow.mode == "RGB"
        assert s.img.size == s.glow.size == (s.w, s.h)
        assert s.alpha.getbbox() is not None


def test_sprite_mirror_flips_art_and_anchor():
    s = art.HERO["front"][0]
    m = s.mirror()
    assert m.anchor[0] == s.w - 1 - s.anchor[0]
    assert m.mirror() is s
    assert list(m.img.transpose(Image.Transpose.FLIP_LEFT_RIGHT).getdata()) == list(s.img.getdata())


def test_light_map_glows_near_sconces_only():
    fm = generate(1, random.Random(3))
    lm = art.light_map(fm)
    wx, wy = next(iter(fm.torches))
    near = max(lm.getpixel((int((wx + 0.5 + dx * 0.8) * art.LIGHT_RES),
                            int((wy + 0.5 + dy * 0.8) * art.LIGHT_RES)))[0]
               for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)) if fm.tile(wx + dx, wy + dy) != T_WALL)
    assert near > 60
    assert lm.getpixel((0, 0)) == (0, 0, 0)


# --- visibility ------------------------------------------------------------------

def test_visibility_is_a_radius_and_memory_only_grows():
    g = _game()
    fm = _arena(g, w=16, h=12, hero=(2, 2))
    g.hero.place(2, 2, 0)
    g.look()
    assert (2, 2) in g.visible
    assert (15, 11) not in g.visible
    remembered = set(g.seen)
    g.hero.place(12, 9, 0)
    g.look()
    assert remembered <= g.seen
    assert (2, 2) in g.seen and (2, 2) not in g.visible
    assert fm.tile(12, 9) == T_FLOOR


def test_a_wall_hides_what_is_behind_it():
    g = _game()
    fm = _arena(g, w=12, h=8, hero=(2, 4))
    for y in range(1, 9):
        fm.grid[y][5] = T_WALL
    g.look(force=True)
    assert (4, 4) in g.visible
    assert (7, 4) not in g.visible


# --- isometric projection --------------------------------------------------------

def test_projection_puts_the_hero_on_the_camera_point():
    ox = CAM_X - (3.5 - 4.5) * TILE_W // 2
    oy = CAM_Y - (3.5 + 4.5) * TILE_H // 2
    assert render.project(3.5, 4.5, ox, oy) == (CAM_X, CAM_Y)


def test_projection_moves_x_down_right_and_y_down_left():
    x0, y0 = render.project(0, 0, 0, 0)
    assert render.project(1, 0, 0, 0) == (x0 + TILE_W // 2, y0 + TILE_H // 2)
    assert render.project(0, 1, 0, 0) == (x0 - TILE_W // 2, y0 + TILE_H // 2)


@pytest.mark.parametrize("gx,gy", [(5.0, 5.0), (7.25, 3.5), (11.0, 9.75)])
def test_affine_is_the_exact_inverse_of_the_projection(gx, gy):
    """The floor transform must land each screen pixel on the right texel."""
    ox, oy = 7.0, -13.0
    a, b, c, d, e, f = render._affine(ox, oy, FLOOR_TEX)
    sx, sy = render.project(gx, gy, ox, oy)
    px, py = sx - 0.5, sy - 0.5
    assert a * px + b * py + c == pytest.approx(gx * FLOOR_TEX)
    assert d * px + e * py + f == pytest.approx(gy * FLOOR_TEX)


def test_near_side_walls_are_cut_down_so_you_can_see_the_room():
    g = _game()
    fm = _arena(g, w=8, h=6, hero=(2, 2))
    floor = render._Floor(fm, 1)
    assert floor.height[(9, 3)] == STUB_H, "wall in front of the room"
    assert floor.height[(0, 3)] == WALL_H, "wall behind the room"


# --- render --------------------------------------------------------------------

def test_render_full_frame():
    g = _game()
    img = Renderer().render(g)
    assert img.size == (WIDTH, HEIGHT) and img.mode == "RGB"


def test_fog_is_full_where_visible_dim_where_remembered_black_elsewhere():
    g = _game()
    _arena(g, w=20, h=16, hero=(2, 2))
    g.hero.place(17, 13, 0)
    g.look()
    mask = Renderer()._fog_mask(g).load()

    def sample(cell):
        return mask[cell[0] * art.LIGHT_RES + 1, cell[1] * art.LIGHT_RES + 1]

    here, remembered, never = (17, 13), (2, 2), (2, 13)
    assert here in g.visible and remembered in g.seen and remembered not in g.visible
    assert never not in g.seen
    assert sample(here) > 200
    assert 0 < sample(remembered) < sample(here)
    assert sample(never) == 0


def test_the_hero_cell_is_lit_and_unseen_rooms_stay_black():
    g = _game()
    img = Renderer().render(g)
    assert sum(img.getpixel((CAM_X, CAM_Y + 2))) > 0, "the hero's own cell is lit"
    black = sum(1 for p in img.getdata() if p == (0, 0, 0))
    assert black > 200, "rooms the hero has never seen are black"
    for _ in range(int(30 / DT)):
        g.update(DT)
    assert sum(1 for p in Renderer().render(g).getdata() if p == (0, 0, 0)) < black


def test_torch_lights_the_hero_cell_more_than_the_view_edge():
    g = _game()
    _arena(g, w=16, h=12, hero=(6, 6))
    g.look()
    img = Renderer().render(g)
    near = sum(img.getpixel((CAM_X - 6, CAM_Y + 3)))
    far = sum(img.getpixel((CAM_X - 6, CAM_Y - 22)))
    assert near > far


def test_walls_draw_above_their_floor_diamond():
    g = _game()
    fm = _arena(g, w=8, h=6, hero=(4, 3))
    fm.grid[3][2] = T_WALL
    g.look(force=True)
    img = Renderer().render(g)
    px, py = render.project(2, 3, CAM_X - (4.5 - 3.5) * 8, CAM_Y - (4.5 + 3.5) * 4)
    assert sum(img.getpixel((int(px), int(py) - WALL_H // 2))) > 0


def test_sprites_are_hidden_outside_the_hero_sight():
    g = _game()
    _arena(g, w=16, h=12, hero=(2, 2))
    g.look()
    r = Renderer()
    bare = r.render(g)
    g.pickups = [Pickup("gold", 14, 10)]
    assert list(r.render(g).getdata()) == list(bare.getdata())
    g.pickups = [Pickup("gold", 3, 2)]
    assert list(r.render(g).getdata()) != list(bare.getdata())


def test_monster_is_drawn_and_flashes_brighter_when_hit():
    g = _game()
    _arena(g, hero=(2, 3), facing=0)
    m = Monster("skeleton", 4, 3)
    g.monsters = [m]
    g.look()
    r = Renderer()
    plain = r.render(g)
    m.flash = 0.2
    flashed = r.render(g)
    assert sum(sum(p) for p in flashed.getdata()) > sum(sum(p) for p in plain.getdata())


def test_closer_things_paint_over_further_ones():
    g = _game()
    _arena(g, w=10, h=8, hero=(4, 4))
    g.look()
    near = Monster("skeleton", 5, 5)
    g.monsters = [near, Monster("skeleton", 3, 3)]
    order = []
    r = Renderer()
    original = r._monster

    def spy(screen, game, m, ox, oy, flicker):
        order.append((m.x, m.y))
        original(screen, game, m, ox, oy, flicker)

    r._monster = spy
    r.render(g)
    assert order == [(3, 3), (5, 5)]


@pytest.mark.parametrize("facing", range(4))
def test_hero_is_drawn_for_every_facing(facing):
    g = _game()
    _arena(g, hero=(3, 3), facing=facing)
    g.look()
    assert Renderer().render(g).getbbox() is not None


@pytest.mark.parametrize("kind", ["attack", "drink", "step"])
def test_render_hero_actions(kind):
    g = _game()
    _arena(g, hero=(3, 3), facing=0)
    g.look()
    r = Renderer()
    for p in (0.1, 0.3, 0.5, 0.7, 0.95):
        g.hero.action = (kind, p * 0.4, 0.4, (2, 3))
        assert r.render(g).size == (WIDTH, HEIGHT)


def test_render_doors_sconces_lunges_and_dying_monsters():
    g = _game()
    fm = _arena(g, w=10, h=8, hero=(3, 4), facing=0)
    fm.grid[4][5] = T_DOOR
    fm.doors[(5, 4)] = Door()
    fm.torches.add((0, 4))
    g.look()
    ghost = Monster("ghost", 4, 4)
    ghost.hit(5)
    ghost.dying = 0.1
    bat = Monster("bat", 3, 5)
    bat.windup = ENEMY_STATS["bat"][4]
    g.monsters = [ghost, bat]
    g.pickups = [Pickup("key", 2, 4), Pickup("potion", 2, 5)]
    g.hero.hurt = 0.2
    g.toast = ("+5", (255, 200, 0), 0.3)
    r = Renderer()
    assert r.render(g).size == (WIDTH, HEIGHT)
    for open_t in (0.2, 0.5, 0.9, 1.0):
        fm.doors[(5, 4)].open_t = open_t
        assert r.render(g).size == (WIDTH, HEIGHT)


def test_hud_shows_hearts_potions_key_and_floor():
    g = _game()
    r = Renderer()
    g.hero.hp, g.hero.potions, g.hero.has_key = HERO_MAX_HP, MAX_POTIONS, True
    full = r.render(g).crop((0, 0, WIDTH, 8))
    g.hero.hp, g.hero.potions, g.hero.has_key = 1, 0, False
    hurt = r.render(g).crop((0, 0, WIDTH, 8))
    assert list(full.getdata()) != list(hurt.getdata())
    reds = sum(1 for p in full.getdata() if p[0] > 150 and p[1] < 90)
    assert reds > sum(1 for p in hurt.getdata() if p[0] > 150 and p[1] < 90)


def test_render_descend_title_and_death_screen():
    g = _game()
    r = Renderer()
    g.phase, g.phase_t = PHASE_DESCEND, DESCEND_TIME * 0.6
    assert r.render(g).getbbox() is not None
    g.phase, g.phase_t = PHASE_DESCEND, DESCEND_TIME * 0.1
    assert r.render(g).size == (WIDTH, HEIGHT)
    g.phase, g.phase_t = PHASE_DEATH, DEATH_TIME * 0.7
    dead = r.render(g)
    reds = sum(1 for p in dead.getdata() if p[0] > 150 and p[1] < 80)
    assert reds > 20
    g.phase_t = DEATH_TIME * 0.95
    assert r.render(g).size == (WIDTH, HEIGHT)


def test_render_is_deterministic_for_same_state():
    g = _game()
    r = Renderer()
    assert list(r.render(g).getdata()) == list(r.render(g).getdata())


def test_theme_art_is_built_once_per_theme():
    g = _game()
    r = Renderer()
    r.render(g)
    built = len(r._blocks)
    g.load_floor(2)
    r.render(g)
    assert len(r._blocks) == built
    g.load_floor(4)
    r.render(g)
    assert len(r._blocks) == built + 1


def test_render_is_fast():
    import time
    g = _game()
    r = Renderer()
    for _ in range(10):
        g.update(DT)
        r.render(g)
    start = time.perf_counter()
    for _ in range(30):
        g.update(DT)
        r.render(g)
    assert (time.perf_counter() - start) / 30 < 0.02


# --- run() -------------------------------------------------------------------

def test_run_pushes_frames_and_clears():
    m = _Recorder()
    dungeon.run(m, duration=0.4)
    assert m.frames > 0
    assert m.cleared == 1
    assert m.last.size == (WIDTH, HEIGHT)


def test_run_honours_zero_duration():
    m = _Recorder()
    dungeon.run(m, duration=0.0)
    assert m.frames == 0
    assert m.cleared == 1


def test_run_stops_on_request():
    from src.display import _shared
    m = _Recorder()
    _shared.request_stop()
    dungeon.run(m, duration=30)
    assert m.frames == 0
    assert m.cleared == 1


def test_run_survives_a_broken_matrix():
    class Broken:
        def SetImage(self, *a, **k):
            raise RuntimeError("panel gone")

        def Clear(self):
            raise RuntimeError("still gone")

    dungeon.run(Broken(), duration=0.2)   # must not raise
