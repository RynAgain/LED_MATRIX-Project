"""Tuning constants for the dungeon crawl."""

WIDTH, HEIGHT = 64, 64
FPS = 30
DT = 1.0 / FPS
FRAME_INTERVAL = DT

# --- map ---------------------------------------------------------------------
MAP_W, MAP_H = 24, 24

# Tile codes. Anything >= T_FLOOR is walkable once open.
T_WALL = 0
T_FLOOR = 1
T_DOOR = 2        # plain door: lifts when the hero faces it and pushes
T_LOCKED = 3      # needs the floor's key
T_STAIRS = 4      # descend to the next floor

DIRS = ((1, 0), (0, 1), (-1, 0), (0, -1))   # facing 0..3: east, south, west, north

# --- isometric view ----------------------------------------------------------
TILE_W, TILE_H = 16, 8                      # one cell is a 16x8 diamond
WALL_H = 16                                 # full wall height in pixels
STUB_H = 3                                  # walls on the near side of a room are cut down
CAM_X, CAM_Y = WIDTH // 2, 40               # where the hero stands on screen
VIEW_RADIUS = 7.0                           # cells the hero can see
FLOOR_TEX = 8                               # floor texels per cell

# Light: the hero's torch falls off with distance; wall sconces add pools.
TORCH_RADIUS = 4.4
TORCH_POWER = 1.45
SCONCE_RADIUS = 2.2
SCONCE_POWER = 1.0
AMBIENT = 0.17
FLICKER = 0.07
LIGHT_LEVELS = 20          # quantised light steps for wall shading
SEEN_DIM = 0.4             # how much of its light a remembered, unseen cell keeps

# --- actions (seconds) -------------------------------------------------------
STEP_TIME = 0.34
TURN_TIME = 0.12
ATTACK_TIME = 0.42
ATTACK_HIT = 0.45          # fraction of the swing when the blade connects
DRINK_TIME = 0.7
DOOR_SPEED = 1.6           # door open_t per second
THINK_TIME = 0.12          # pause between hero decisions

# --- hero --------------------------------------------------------------------
HERO_MAX_HP = 6            # drawn as 3 hearts (2 hp each)
POTION_HEAL = 3
MAX_POTIONS = 2
LOW_HP = 2                 # drink threshold
SIGHT = 7                  # cells the hero notices through open space

# --- enemies -----------------------------------------------------------------
ENEMY_STATS = {
    # kind: (hp, seconds per step, damage, aggro cells, windup s, gold chance)
    "slime":    (2, 0.85, 1, 4, 0.55, 0.5),
    "bat":      (1, 0.36, 1, 6, 0.35, 0.3),
    "skeleton": (3, 0.55, 2, 7, 0.60, 0.8),
    "ghost":    (2, 0.70, 1, 8, 0.50, 0.6),
}
ENEMY_BASE = 3             # enemies on floor 1
ENEMY_PER_FLOOR = 1.4      # + per floor (rounded)
ENEMY_CAP = 10

# --- phases ------------------------------------------------------------------
PHASE_PLAY = "play"
PHASE_DESCEND = "descend"  # fade out -> new floor -> fade in
PHASE_DEATH = "death"      # red fade + epitaph, then a fresh run
DESCEND_TIME = 2.0
DEATH_TIME = 4.0
TOAST_TIME = 1.6
