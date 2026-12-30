#!/usr/bin/env python3
"""
Data-driven menu definitions (CONTROLLER_OVERHAUL.md §4.1 / §4.2).

A menu is purely **data**: a :class:`Menu` (title + list of :class:`MenuItem`).
Each :class:`MenuItem` pairs a label with an :class:`ItemAction` and an optional
payload. The :class:`src.menu.menu_system.MenuSystem` engine renders and
navigates these structures generically -- it never hard-codes any specific menu.

**Extensibility contract:** adding a new game or menu entry should mean editing
*this* file only (e.g. extending :func:`build_games_menu`), never the engine in
``menu_system.py``. The playable-game list is derived from
:data:`src.app_state.PLAYABLE_GAMES` so converting a demo into a playable game
later is a one-line change there.

Menu hierarchy (§4.2)::

    Main Menu (3x2 icon grid; B or START resumes the carousel)
      ├── Games      -> Games submenu
      ├── Demos      -> Demo categories (Clocks, Data, Media, Scenes,
      │                 Game demos, Seasonal, All A-Z)
      ├── Lock Demo  -> Lock submenu (pin one demo for a chosen time)
      ├── Carousel   -> Carousel config screen (toggle demos on/off)
      ├── Settings   -> Settings submenu (General, Controls, Update)
      └── About      -> version + Wi-Fi and controller status

    Lock Demo submenu
      ├── Fire       -> duration menu (5 MIN ... 8 HOURS) -> launch_locked
      ├── ...        -> (all features from the registry)
      └── Back       -> pop to Main Menu

    Games submenu
      ├── Snake      -> launch_game("snake")
      ├── Tetris     -> launch_game("tetris")
      ├── Pong       -> launch_game("pong")
      └── Back       -> pop to Main Menu

    Demos > All A-Z (each category lists its subset the same way)
      ├── Fire       -> launch_demo("fire")
      ├── Plasma     -> launch_demo("plasma")
      ├── ...        -> (all features from the registry)
      └── Back       -> pop to Main Menu
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


# ---------------------------------------------------------------------------
# Menu IDs -- stable string identifiers used as OPEN_SUBMENU payloads so the
# engine can look submenus up in the menu registry without circular references.
# ---------------------------------------------------------------------------
MENU_MAIN = "main"
MENU_GAMES = "games"
MENU_DEMOS = "demos"
MENU_DEMOS_ALL = "demos_all"
MENU_LOCK = "lock"
MENU_LOCK_DURATION = "lock_duration"
MENU_SETTINGS = "settings"


class ItemAction(Enum):
    """What activating (pressing **A** on) a :class:`MenuItem` does.

    The engine maps each action to a concrete behavior:

    * ``LAUNCH_GAME``  -> return ``MenuResult.launch_game(payload)`` (enter game).
    * ``LAUNCH_DEMO``  -> return ``MenuResult.launch_demo(payload)`` (watch demo).
    * ``PICK_LOCK_DEMO`` -> push a duration menu for the chosen demo (payload).
    * ``LAUNCH_LOCKED``-> return ``MenuResult.launch_locked_demo(...)``; the
      payload is ``"<demo_name>:<seconds>"``.
    * ``OPEN_SUBMENU`` -> push the submenu identified by ``payload``.
    * ``OPEN_SETTINGS``-> push the inline Settings screen.
    * ``OPEN_CAROUSEL``-> push the inline Carousel config screen.
    * ``OPEN_CONTROLS``-> push the inline Controller mapping screen.
    * ``OPEN_ABOUT``   -> push the inline About screen.
    * ``FORCE_UPDATE`` -> trigger the led-matrix-updater service.
    * ``RESUME_IDLE``  -> return ``MenuResult.resume()`` (back to demo carousel).
    * ``BACK``         -> pop one level (or resume at the root).
    """

    LAUNCH_GAME = "LAUNCH_GAME"
    LAUNCH_DEMO = "LAUNCH_DEMO"
    PICK_LOCK_DEMO = "PICK_LOCK_DEMO"
    LAUNCH_LOCKED = "LAUNCH_LOCKED"
    OPEN_SUBMENU = "OPEN_SUBMENU"
    OPEN_SETTINGS = "OPEN_SETTINGS"
    OPEN_CAROUSEL = "OPEN_CAROUSEL"
    OPEN_CONTROLS = "OPEN_CONTROLS"
    OPEN_ABOUT = "OPEN_ABOUT"
    FORCE_UPDATE = "FORCE_UPDATE"
    RESUME_IDLE = "RESUME_IDLE"
    BACK = "BACK"


@dataclass
class MenuItem:
    """A single selectable row in a :class:`Menu`.

    :param label: display text (rendered uppercase via the 5x7 font).
    :param action: the :class:`ItemAction` performed when activated.
    :param payload: action-specific data -- a game name for ``LAUNCH_GAME`` or a
        submenu id for ``OPEN_SUBMENU``.
    :param enabled: ``False`` renders the row greyed-out and makes it
        non-selectable/non-activatable (e.g. telegraphing future games).
    """

    label: str
    action: ItemAction
    payload: Optional[str] = None
    enabled: bool = True
    icon: Optional[str] = None


@dataclass
class Menu:
    """A complete menu screen: a title plus an ordered list of items."""

    id: str
    title: str
    items: List[MenuItem] = field(default_factory=list)
    layout: str = "list"


# ---------------------------------------------------------------------------
# Builders -- functions (not module-level constants) so the playable-game list
# is resolved fresh from PLAYABLE_GAMES every time, keeping the data current
# even if PLAYABLE_GAMES is extended at runtime/in tests.
# ---------------------------------------------------------------------------
# Pretty labels for the known playable games; unknown names fall back to the
# game name uppercased so adding a game to PLAYABLE_GAMES "just works".
_GAME_LABELS = {
    "snake": "SNAKE",
    "tetris": "TETRIS",
    "pong": "PONG",
    "starfox": "STARFOX",
    "barricade": "BARRICADE",
    "package_boy": "PKG BOY",
    "death_ball": "DEATHBALL",
    "super_breakout": "S.BREAKOUT",
    "portal_arena": "PORTAL",
    "pinball": "PINBALL",
    "galaga": "GALAGA",
    "missile_command": "MISSILES",
    "space_invaders": "INVADERS",
    "tanks": "TANKS",
}

# Controls card shown before each game: "KEYS  ACTION" rows in the 3x5 font
# (16 chars max, two spaces split key from action). START PAUSE is added.
GAME_CONTROLS = {
    "snake": ["L R  TURN", "UP   FORWARD"],
    "tetris": ["L R  MOVE", "DOWN  SOFT DROP", "UP   HARD DROP", "A B  ROTATE", "SEL  HOLD"],
    "pong": ["UP DN  PADDLE"],
    "pinball": ["L R  FLIPPERS", "A    HOLD PLUNGE", "UP B  NUDGE"],
    "starfox": ["PAD  FLY", "A    LASERS", "B    ROLL", "SEL  BOOST"],
    "galaga": ["PAD  MOVE", "A B  FIRE"],
    "missile_command": ["PAD  AIM", "A    FIRE"],
    "space_invaders": ["L R  MOVE", "A    FIRE"],
    "tanks": ["L R  DRIVE", "UP DN  AIM", "A    HOLD FIRE"],
    "barricade": ["PAD  CURSOR", "A    CONFIRM", "B    WALL MODE", "SEL  TURN WALL"],
    "package_boy": ["L R  STEER", "UP DN  SPEED", "B    THROW LEFT", "A    THROW RIGHT"],
    "death_ball": ["L R  MOVE", "A UP  JUMP", "DOWN  DIVE", "B    BLAST"],
    "super_breakout": ["L R  PADDLE", "A    LAUNCH", "B SEL  ROTATE"],
    "portal_arena": ["PAD  MOVE", "A    FIRE", "B    PORTAL", "HOLD B  AIM"],
}

# A stable display order for games so the menu does not jitter run-to-run
# (PLAYABLE_GAMES is a set, which is unordered).
_GAME_ORDER = ["snake", "tetris", "pong", "pinball", "starfox", "galaga",
               "missile_command", "space_invaders", "tanks", "barricade",
               "package_boy",
               "death_ball", "super_breakout", "portal_arena"]


def _ordered_games(playable) -> List[str]:
    """Return playable game names in a stable order.

    Names present in :data:`_GAME_ORDER` come first (in that order); any extra
    games not yet listed there are appended alphabetically so newly-added
    playable games still appear without touching this module.
    """
    playable = set(playable)
    ordered = [g for g in _GAME_ORDER if g in playable]
    extras = sorted(g for g in playable if g not in _GAME_ORDER)
    return ordered + extras


def build_games_menu(playable=None) -> Menu:
    """Build the **Games** submenu from the playable-game set.

    :param playable: iterable of playable game names; defaults to
        :data:`src.app_state.PLAYABLE_GAMES`. Each becomes a ``LAUNCH_GAME``
        item. A trailing ``Back`` item pops to the Main Menu (B also works).
    """
    if playable is None:
        # Imported lazily to avoid a hard import cycle at module load.
        from src.app_state import PLAYABLE_GAMES as playable  # noqa: N811

    items: List[MenuItem] = []
    for name in _ordered_games(playable):
        label = _GAME_LABELS.get(name, name.upper())
        items.append(MenuItem(label, ItemAction.LAUNCH_GAME, payload=name))
    items.append(MenuItem("BACK", ItemAction.BACK))
    return Menu(MENU_GAMES, "GAMES", items)


# Friendly labels for demos whose module name reads poorly as a label.
_DEMO_LABELS = {
    "big_eye": "BIG EYE",
    "flight_radar": "AIR RADAR",
    "rain_radar": "RAINRADAR",
    "dungeon": "DUNGEON",
    "zelda_woods": "ZELDA WOODS",
    "month_calendar": "CALENDAR",
    "bitcoin_price": "BITCOIN",
    "space_invaders": "INVADERS",
    "missile_command": "MISSILES",
    "hail_mary_clock": "HAIL MARY",
    "logo_wholefoods": "WFM LOGO",
    "system_stats": "SYS STATS",
    "youtube_stream": "YT STREAM",
    "terrain_ball": "TERRABALL",
    "github_stats": "GITHUB",
    "sp500_heatmap": "SP500 MAP",
    "rainbow_waves": "RAINBOW",
    "stock_ticker": "STOCKS",
    "text_scroller": "SCROLLER",
    "video_player": "VIDEO",
    "binary_clock": "BIN CLOCK",
    "base6_clock": "BASE6 CLK",
    "time_display": "CLOCK",
    "living_world": "WORLD",
    "ring_world": "RINGWORLD",
    "austin_drive": "AUSTIN FSD",
    "moon_tracker": "MOON",
    "game_of_life": "LIFE",
    "matrix_rain": "MATRIX",
    "rubiks_cube": "RUBIKS",
    "super_breakout": "S.BREAKOUT",
    "portal_arena": "PORTAL",
    "package_boy": "PKG BOY",
    "death_ball": "DEATHBALL",
    "dvd_logo": "DVD LOGO",
    "santa_sleigh": "SANTA",
    "ball_drop": "BALL DROP",
    "pot_of_gold": "POT O GOLD",
    "egg_hunt": "EGG HUNT",
    "flag_wave": "FLAG WAVE",
}


def build_demos_menu() -> Menu:
    """Build the **Demos** submenu from the feature registry.

    Lists ALL known features (sorted by label) as ``LAUNCH_DEMO`` items.
    Selecting one runs it in demo mode (no controller) for the configured
    duration, then returns to the menu.
    """
    from src.feature_registry import LAUNCHABLE_MODULES

    items: List[MenuItem] = []
    for name in _by_label(LAUNCHABLE_MODULES):
        items.append(MenuItem(_demo_label(name), ItemAction.LAUNCH_DEMO, payload=name))
    items.append(MenuItem("BACK", ItemAction.BACK))
    return Menu(MENU_DEMOS_ALL, "ALL A-Z", items)


def _demo_label(name: str) -> str:
    return _DEMO_LABELS.get(name, name.replace("_", " ").upper())


def _by_label(names) -> List[str]:
    return sorted(names, key=lambda n: (_demo_label(n), n))


# Demo categories, in menu order. Anything a category does not claim falls
# into SCENES so a newly-registered feature is never unreachable.
DEMO_CATEGORIES = [
    ("clocks", "CLOCKS", [
        "time_display", "binary_clock", "base6_clock", "hail_mary_clock",
        "countdown", "month_calendar", "moon_tracker",
    ]),
    ("data", "DATA", [
        "weather", "rain_radar", "flight_radar", "stock_ticker",
        "sp500_heatmap", "bitcoin_price", "github_stats", "system_stats",
    ]),
    ("media", "MEDIA", [
        "album_art", "slideshow", "video_player", "youtube_stream",
        "text_scroller", "qr_code", "logo_wholefoods",
    ]),
    ("scenes", "SCENES", []),
    ("game_demos", "GAME DEMOS", [
        "billiards", "dungeon", "icy_tower", "maze_3d", "terrain_ball",
        "tic_tac_toe", "zelda_woods",
    ]),
    ("seasonal", "SEASONAL", [
        "cupid", "egg_hunt", "holiday", "pot_of_gold", "pumpkin",
        "santa_sleigh", "skeleton", "snowman", "turkey",
    ]),
]
_FALLBACK_CATEGORY = "scenes"


def demo_category_members(playable=None) -> dict:
    """Return ``{category_key: [feature names by label]}`` covering every
    launchable feature exactly once; playable games join GAME DEMOS."""
    from src.feature_registry import LAUNCHABLE_MODULES
    if playable is None:
        from src.app_state import PLAYABLE_GAMES as playable  # noqa: N811

    claimed = {}
    for key, _label, names in DEMO_CATEGORIES:
        for name in names:
            claimed.setdefault(name, key)
    for name in playable:
        claimed.setdefault(name, "game_demos")

    members = {key: [] for key, _label, _names in DEMO_CATEGORIES}
    for name in _by_label(LAUNCHABLE_MODULES):
        members[claimed.get(name, _FALLBACK_CATEGORY)].append(name)
    return members


def _category_menu_id(key: str) -> str:
    return "demos_" + key


def build_demo_category_menus(playable=None) -> dict:
    """Return ``{menu_id: Menu}`` for each non-empty demo category."""
    members = demo_category_members(playable)
    menus = {}
    for key, label, _names in DEMO_CATEGORIES:
        if not members[key]:
            continue
        items = [MenuItem(_demo_label(n), ItemAction.LAUNCH_DEMO, payload=n)
                 for n in members[key]]
        items.append(MenuItem("BACK", ItemAction.BACK))
        menus[_category_menu_id(key)] = Menu(_category_menu_id(key), label, items)
    return menus


def build_demo_categories_menu(playable=None) -> Menu:
    members = demo_category_members(playable)
    items = [MenuItem(label, ItemAction.OPEN_SUBMENU, payload=_category_menu_id(key))
             for key, label, _names in DEMO_CATEGORIES if members[key]]
    items.append(MenuItem("ALL A-Z", ItemAction.OPEN_SUBMENU, payload=MENU_DEMOS_ALL))
    items.append(MenuItem("BACK", ItemAction.BACK))
    return Menu(MENU_DEMOS, "DEMOS", items)


def build_settings_menu() -> Menu:
    return Menu(MENU_SETTINGS, "SETTINGS", [
        MenuItem("GENERAL", ItemAction.OPEN_SETTINGS),
        MenuItem("CONTROLS", ItemAction.OPEN_CONTROLS),
        MenuItem("UPDATE", ItemAction.FORCE_UPDATE),
        MenuItem("BACK", ItemAction.BACK),
    ])


# Duration choices for the Lock Demo flow. Labels fit the 64px row width.
LOCK_DURATIONS = [
    ("5 MIN", 5 * 60),
    ("10 MIN", 10 * 60),
    ("15 MIN", 15 * 60),
    ("30 MIN", 30 * 60),
    ("1 HOUR", 60 * 60),
    ("2 HOURS", 2 * 60 * 60),
    ("4 HOURS", 4 * 60 * 60),
    ("8 HOURS", 8 * 60 * 60),
]


def build_lock_menu() -> Menu:
    """Build the **Lock Demo** submenu: every feature, as PICK_LOCK_DEMO items.

    Same feature list and labels as :func:`build_demos_menu`, but activating an
    item does not launch it -- the engine pushes a duration menu for it instead.
    """
    from src.feature_registry import LAUNCHABLE_MODULES

    items: List[MenuItem] = []
    for name in _by_label(LAUNCHABLE_MODULES):
        items.append(MenuItem(_demo_label(name), ItemAction.PICK_LOCK_DEMO, payload=name))
    items.append(MenuItem("BACK", ItemAction.BACK))
    return Menu(MENU_LOCK, "LOCK DEMO", items)


def build_duration_menu(name: str, label: str) -> Menu:
    """Build the duration menu for one demo picked in the Lock Demo submenu.

    Each row is a ``LAUNCH_LOCKED`` item whose payload packs the demo name and
    the duration in seconds as ``"<name>:<seconds>"`` (feature names never
    contain a colon). The title is the demo's own label so it stays obvious
    what is being locked.
    """
    items = [
        MenuItem(dlabel, ItemAction.LAUNCH_LOCKED, payload="%s:%d" % (name, secs))
        for dlabel, secs in LOCK_DURATIONS
    ]
    items.append(MenuItem("BACK", ItemAction.BACK))
    return Menu(MENU_LOCK_DURATION, label[:10], items)


def build_main_menu() -> Menu:
    """Build the top-level **Main Menu**.

    Six icons in reading order: GAMES / DEMOS / LOCK DEMO / CAROUSEL /
    SETTINGS / ABOUT. Controls and Update live in the Settings submenu.
    """
    return Menu(
        MENU_MAIN,
        "MAIN MENU",
        [
            MenuItem("GAMES", ItemAction.OPEN_SUBMENU, payload=MENU_GAMES, icon="games"),
            MenuItem("DEMOS", ItemAction.OPEN_SUBMENU, payload=MENU_DEMOS, icon="demos"),
            MenuItem("LOCK DEMO", ItemAction.OPEN_SUBMENU, payload=MENU_LOCK, icon="lock"),
            MenuItem("CAROUSEL", ItemAction.OPEN_CAROUSEL, icon="carousel"),
            MenuItem("SETTINGS", ItemAction.OPEN_SUBMENU, payload=MENU_SETTINGS, icon="settings"),
            MenuItem("ABOUT", ItemAction.OPEN_ABOUT, icon="about"),
        ],
        layout="grid",
    )


def build_menu_registry(playable=None) -> dict:
    """Return ``{menu_id: Menu}`` for every navigable submenu.

    The engine uses this to resolve ``OPEN_SUBMENU`` payloads into the actual
    :class:`Menu` to push. The Settings submenu is a plain data menu here; the
    General, Controls and Carousel screens are inline screens pushed via their
    own actions.
    """
    registry = {
        MENU_GAMES: build_games_menu(playable),
        MENU_DEMOS: build_demo_categories_menu(playable),
        MENU_DEMOS_ALL: build_demos_menu(),
        MENU_LOCK: build_lock_menu(),
        MENU_SETTINGS: build_settings_menu(),
    }
    registry.update(build_demo_category_menus(playable))
    return registry
