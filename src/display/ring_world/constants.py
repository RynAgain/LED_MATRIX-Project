"""Tunables and real Ringworld numbers for the ring world demo."""

import math

SIZE = 64
FPS = 24
DT = 1.0 / FPS
FRAME_INTERVAL = DT

# --- the real object (Niven, 1970) ----------------------------------------
RING_RADIUS_KM = 1.496e8        # 1 AU
RING_WIDTH_KM = 1.6e6           # ~997,000 miles
RIM_WALL_KM = 1600.0            # 1000 miles tall
SHADOW_SQUARES = 20

# --- camera ---------------------------------------------------------------
# 180 degree azimuthal-equidistant (fisheye) projection whose optical axis
# points along the ring's axis, i.e. across its width.  The arch's great
# circle then sits exactly 90 degrees off axis for its whole length, so it
# maps to the frame's inscribed circle: a true semicircle from the left
# horizon over the zenith to the right horizon.  The horizon is the straight
# line through the frame centre.
FOV = math.pi
PX_PER_RAD = (SIZE / 2) / (FOV / 2)     # 32 px per 90 degrees
HORIZON_Y = SIZE // 2                   # first ground row

EYE_H = 2.4             # camera altitude, world units
FLY_SPEED = 7.0         # world units per second

# --- ground patch ---------------------------------------------------------
CELL = 0.5              # world units per patch cell
PATCH_W = 128           # lateral cells
PATCH_D = 160           # depth cells
BEHIND = 2.0            # world units of ground kept behind the camera
MESH_COLS = 16
# Output row boundaries below the horizon, packed near the horizon where the
# perspective compresses hardest.
MESH_ROWS = (32, 33, 34, 36, 39, 43, 48, 56, 64)

# --- the arch -------------------------------------------------------------
# True angular width of the band is RING_WIDTH / chord: 0.31 degrees at the
# zenith, i.e. 0.11 px.  The band is a sub-pixel hairline above about 10
# degrees of elevation, so its width is exaggerated by ARCH_GAIN purely for
# legibility; the path, the shading and the shadow bands stay true.
ARCH_GAIN = 9.0
ARCH_MIN_PX = 0.6
ARCH_MAX_PX = 9.0
ARCH_SPIN = 0.004       # radians of ring rotation per second (texture creep)
ARCH_STEP_DEG = 1.1     # arc sampling step

# Shadow squares orbit inside the ring, in its plane, so they appear on the
# same inscribed circle as the arch but only within ~25 degrees of the
# zenith, and thicker because they are far closer.  One slides over the sun
# per day; its neighbours flank it.
SQUARE_ZONE_DEG = 26.0
SQUARE_PERIOD_DEG = 40.0
SQUARE_HALF_PX = 4.5

# The sun subtends 0.53 degrees from 1 AU (0.19 px); drawn far bigger.
SUN_R = 4
SUN_BLOOM = 9

# --- day / night ----------------------------------------------------------
DAY_SECONDS = 26.0      # compressed from the 30 hour ringworld day
NIGHT_FRACTION = 0.40   # of the cycle spent inside a shadow square's shade
TWILIGHT = 0.06         # phase units of terminator softness
NIGHT_FLOOR = 0.10      # darkest ground multiplier
DAY_OFFSET = 0.72       # local time at t=0, so the demo opens in afternoon

# --- palette --------------------------------------------------------------
SKY_ZENITH = (10, 22, 58)
SKY_HORIZON = (118, 160, 205)
SKY_NIGHT_ZENITH = (2, 3, 10)
SKY_NIGHT_HORIZON = (10, 14, 32)
HAZE_DAY = (150, 182, 216)
HAZE_NIGHT = (14, 18, 38)
SUN_CORE = (255, 250, 226)
SUN_EDGE = (255, 206, 120)
SHADOW_SQUARE = (6, 6, 11)
STAR_COLOR = (205, 214, 255)
SCRITH = (26, 26, 33)
RIM_WALL = (150, 150, 162)
CITY_LIGHT = (255, 176, 86)

# --- shot sequence --------------------------------------------------------
EXT_TIME = 16.0
SURF_TIME = 40.0
FADE = 2.0
CYCLE = EXT_TIME + SURF_TIME
