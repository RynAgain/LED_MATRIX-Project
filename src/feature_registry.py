"""
Canonical registry of feature names and their module paths.

Shared between src/main.py and src/config_validator.py to avoid
duplication and circular imports.
"""

# Map of feature names to their module paths
FEATURE_MODULES = {
    "tic_tac_toe": "src.display.tic_tac_toe",
    "snake": "src.display.snake",
    "pong": "src.display.pong",
    "billiards": "src.display.billiards",
    "time_display": "src.display.time_display",
    "bitcoin_price": "src.display.bitcoin_price",
    "video_player": "src.display.video_player",
    "youtube_stream": "src.display.youtube_stream",  # legacy alias -> video_player
    "fire": "src.display.fire",
    "plasma": "src.display.plasma",
    "matrix_rain": "src.display.matrix_rain",
    "starfield": "src.display.starfield",
    "game_of_life": "src.display.game_of_life",
    "rainbow_waves": "src.display.rainbow_waves",
    "weather": "src.display.weather",
    "text_scroller": "src.display.text_scroller",
    "stock_ticker": "src.display.stock_ticker",
    "sp500_heatmap": "src.display.sp500_heatmap",
    "binary_clock": "src.display.binary_clock",
    "countdown": "src.display.countdown",
    "lava_lamp": "src.display.lava_lamp",
    "living_world": "src.display.living_world",
    "qr_code": "src.display.qr_code",
    "slideshow": "src.display.slideshow",
    "galaga": "src.display.galaga",
    "missile_command": "src.display.missile_command",
    "ring_world": "src.display.ring_world",
    "austin_drive": "src.display.austin_drive",
    "space_invaders": "src.display.space_invaders",
    "logo_wholefoods": "src.display.logo_wholefoods",
    "github_stats": "src.display.github_stats",
    "tanks": "src.display.tanks",
    "wireframe": "src.display.wireframe",
    "maze_3d": "src.display.maze_3d",
    "terrain_ball": "src.display.terrain_ball",
    "system_stats": "src.display.system_stats",
    "base6_clock": "src.display.base6_clock",
    "tetris": "src.display.tetris",
    "hail_mary_clock": "src.display.hail_mary_clock",
    "album_art": "src.display.album_art",
    "starfox": "src.display.starfox",
    "fractal": "src.display.fractal",
    "flight_radar": "src.display.flight_radar",
    "rain_radar": "src.display.rain_radar",
    "dungeon": "src.display.dungeon",
    "zelda_woods": "src.display.zelda_quest.woods",
    "barricade": "src.display.barricade",
    "package_boy": "src.display.package_boy",
    "death_ball": "src.display.death_ball",
    "fish_tank": "src.display.fish_tank",
    "icy_tower": "src.display.icy_tower",
    "moon_tracker": "src.display.moon_tracker",
    "portal_arena": "src.display.portal_arena",
    "rubiks_cube": "src.display.rubiks_cube",
    "super_breakout": "src.display.super_breakout",
    "pinball": "src.display.pinball",
    "month_calendar": "src.display.month_calendar",
    "dvd_logo": "src.display.dvd_logo",
    "holiday": "src.display.holidays",
}

# Seasonal scenes. They join the carousel only through the "holiday" slot,
# which picks from the upcoming holiday (src.display.holidays.HOLIDAYS), but
# stay launchable on their own from the Demos and Lock Demo menus.
HOLIDAY_MODULES = {
    "cupid": "src.display.holidays.cupid",
    "pot_of_gold": "src.display.holidays.pot_of_gold",
    "egg_hunt": "src.display.holidays.egg_hunt",
    "flag_wave": "src.display.holidays.flag_wave",
    "pumpkin": "src.display.pumpkin",
    "skeleton": "src.display.skeleton",
    "big_eye": "src.display.big_eye",
    "turkey": "src.display.holidays.turkey",
    "santa_sleigh": "src.display.holidays.santa_sleigh",
    "snowman": "src.display.holidays.snowman",
    "fireworks": "src.display.holidays.fireworks",
    "ball_drop": "src.display.holidays.ball_drop",
}

LAUNCHABLE_MODULES = {**FEATURE_MODULES, **HOLIDAY_MODULES}


# Features that require internet connectivity (canonical location).
# Imported by main.py and app_state.py.
INTERNET_FEATURES = {"bitcoin_price", "weather", "stock_ticker", "sp500_heatmap",
                     "video_player", "github_stats"}
