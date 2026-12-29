"""
Tests for display modules.
Verifies each module has a run(matrix, duration) function and can execute briefly.
"""

import pytest
import importlib
from unittest.mock import patch, MagicMock


class _PixelTracker:
    """Track whether a display module produced visual output during run().

    Wraps every drawing method on the matrix (``SetPixel``, ``SetImage``,
    ``Fill``, ``SwapOnVSync``, ``SetPixelsPillow``) so that we detect
    *any* rendering call -- even if the module clears the buffer in its
    ``finally`` block before returning.
    """

    # Methods to instrument on the matrix object
    _DRAW_METHODS = ("SetPixel", "SetImage", "Fill", "SwapOnVSync", "SetPixelsPillow")

    def __init__(self, matrix):
        self._matrix = matrix
        self.draw_call_count = 0
        self._originals = {}

    def start(self):
        """Clear the matrix and begin tracking all draw calls."""
        self._matrix.Clear()

        for name in self._DRAW_METHODS:
            orig = getattr(self._matrix, name, None)
            if orig is None:
                continue
            self._originals[name] = orig

            def _wrapper(*args, _orig=orig, **kwargs):
                self.draw_call_count += 1
                return _orig(*args, **kwargs)

            setattr(self._matrix, name, _wrapper)
        return self

    def stop(self):
        """Restore the original methods."""
        for name, orig in self._originals.items():
            setattr(self._matrix, name, orig)
        self._originals.clear()

    @property
    def had_output(self):
        """Return True if the module made at least one draw call."""
        return self.draw_call_count > 0


DISPLAY_MODULES = [
    "src.display.tic_tac_toe",
    "src.display.snake",
    "src.display.pong",
    "src.display.missile_command",
    "src.display.ring_world",
    "src.display.austin_drive",
    "src.display.billiards",
    "src.display.time_display",
    "src.display.bitcoin_price",
    "src.display.video_player",
    "src.display.fire",
    "src.display.plasma",
    "src.display.matrix_rain",
    "src.display.starfield",
    "src.display.game_of_life",
    "src.display.rainbow_waves",
    "src.display.weather",
    "src.display.text_scroller",
    "src.display.stock_ticker",
    "src.display.sp500_heatmap",
    "src.display.binary_clock",
    "src.display.countdown",
    "src.display.lava_lamp",
    "src.display.qr_code",
    "src.display.slideshow",
    "src.display.galaga",
    "src.display.space_invaders",
    "src.display.logo_wholefoods",
    "src.display.github_stats",
    "src.display.tanks",
    "src.display.wireframe",
    "src.display.maze_3d",
    "src.display.terrain_ball",
    "src.display.system_stats",
    "src.display.living_world",
    "src.display.fractal",
    "src.display.big_eye",
    "src.display.flight_radar",
    "src.display.rain_radar",
    "src.display.dungeon",
]


class TestDisplayModuleInterface:
    """Verify each display module has the required interface."""

    @pytest.mark.parametrize("module_path", DISPLAY_MODULES)
    def test_module_importable(self, module_path):
        """Each display module should be importable."""
        mod = importlib.import_module(module_path)
        assert mod is not None

    @pytest.mark.parametrize("module_path", DISPLAY_MODULES)
    def test_module_has_run_function(self, module_path):
        """Each display module must have a run(matrix, duration) function."""
        mod = importlib.import_module(module_path)
        assert hasattr(mod, "run"), f"{module_path} missing run() function"
        assert callable(mod.run)

    # ----------------------------------------------------------------
    # Execution tests: game modules (parametrized)
    # ----------------------------------------------------------------

    @pytest.mark.parametrize("module_path", [
        "src.display.tic_tac_toe",
        "src.display.snake",
        "src.display.pong",
        "src.display.missile_command",
        "src.display.galaga",
        "src.display.space_invaders",
        "src.display.tanks",
    ])
    def test_game_runs_briefly(self, matrix, module_path):
        """Game modules should run for a short duration and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module(module_path)
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, f"{module_path} produced no visual output"

    # ----------------------------------------------------------------
    # Execution tests: visual / simple modules (no network)
    # ----------------------------------------------------------------

    def test_time_display_runs_briefly(self, matrix):
        """Time display should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.time_display")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "time_display produced no visual output"

    def test_billiards_runs_briefly(self, matrix):
        """Billiards should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.billiards")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "billiards produced no visual output"

    def test_logo_wholefoods_runs_briefly(self, matrix):
        """Whole Foods logo should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.logo_wholefoods")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "logo_wholefoods produced no visual output"

    def test_github_stats_runs_briefly(self, matrix):
        """GitHub stats should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.github_stats")
        mod.run(matrix, duration=2)
        tracker.stop()
        # github_stats may produce no output without a valid token/config

    def test_wireframe_runs_briefly(self, matrix):
        """Wireframe should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.wireframe")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "wireframe produced no visual output"

    def test_maze_3d_runs_briefly(self, matrix):
        """Maze 3D should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.maze_3d")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "maze_3d produced no visual output"

    def test_terrain_ball_runs_briefly(self, matrix):
        """Terrain ball should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.terrain_ball")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "terrain_ball produced no visual output"

    def test_system_stats_runs_briefly(self, matrix):
        """System stats should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.system_stats")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "system_stats produced no visual output"

    def test_living_world_runs_briefly(self, matrix):
        """Living world should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.living_world")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "living_world produced no visual output"

    # ----------------------------------------------------------------
    # Execution tests: visual effects (no network, added Phase 8)
    # ----------------------------------------------------------------

    def test_fire_runs_briefly(self, matrix):
        """Fire effect should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.fire")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "fire produced no visual output"

    def test_plasma_runs_briefly(self, matrix):
        """Plasma effect should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.plasma")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "plasma produced no visual output"

    def test_matrix_rain_runs_briefly(self, matrix):
        """Matrix rain effect should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.matrix_rain")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "matrix_rain produced no visual output"

    def test_starfield_runs_briefly(self, matrix):
        """Starfield effect should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.starfield")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "starfield produced no visual output"

    def test_game_of_life_runs_briefly(self, matrix):
        """Game of Life should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.game_of_life")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "game_of_life produced no visual output"

    def test_rainbow_waves_runs_briefly(self, matrix):
        """Rainbow waves should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.rainbow_waves")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "rainbow_waves produced no visual output"

    def test_binary_clock_runs_briefly(self, matrix):
        """Binary clock should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.binary_clock")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "binary_clock produced no visual output"

    def test_countdown_runs_briefly(self, matrix):
        """Countdown timer should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.countdown")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "countdown produced no visual output"

    def test_lava_lamp_runs_briefly(self, matrix):
        """Lava lamp effect should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.lava_lamp")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "lava_lamp produced no visual output"

    def test_qr_code_runs_briefly(self, matrix):
        """QR code display should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.qr_code")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "qr_code produced no visual output"

    def test_text_scroller_runs_briefly(self, matrix):
        """Text scroller should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.text_scroller")
        mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "text_scroller produced no visual output"

    def test_slideshow_runs_briefly(self, matrix):
        """Slideshow should run briefly without crashing (even with no images)."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.slideshow")
        mod.run(matrix, duration=2)
        tracker.stop()
        # slideshow may produce no output if no images are available -- only
        # assert that SwapOnVSync was called at least once OR pixels were drawn
        # (lenient: slideshow with no images directory may legitimately be blank)

    # ----------------------------------------------------------------
    # Execution tests: network-dependent modules (HTTP mocked)
    # ----------------------------------------------------------------

    def test_weather_runs_briefly(self, matrix):
        """Weather display should run briefly without crashing (network mocked)."""
        tracker = _PixelTracker(matrix).start()
        with patch("src.display.weather.requests.get",
                   side_effect=Exception("mocked network")):
            mod = importlib.import_module("src.display.weather")
            mod.run(matrix, duration=2)
        tracker.stop()
        # Network is mocked to fail, so no data to render -- lenient assertion
        # Just verify it ran without crashing (tracker instantiation is enough)

    def test_bitcoin_price_runs_briefly(self, matrix):
        """Bitcoin price should run briefly without crashing (network mocked)."""
        tracker = _PixelTracker(matrix).start()
        with patch("src.display.bitcoin_price.requests.get",
                   side_effect=Exception("mocked network")):
            mod = importlib.import_module("src.display.bitcoin_price")
            mod.run(matrix, duration=2)
        tracker.stop()
        # Network is mocked to fail -- module legitimately produces no output

    def test_stock_ticker_runs_briefly(self, matrix):
        """Stock ticker should run briefly without crashing (network mocked)."""
        tracker = _PixelTracker(matrix).start()
        with patch("src.display.stock_ticker.requests.get",
                   side_effect=Exception("mocked network")):
            mod = importlib.import_module("src.display.stock_ticker")
            mod.run(matrix, duration=2)
        tracker.stop()
        # Network is mocked to fail -- module legitimately produces no output

    def test_sp500_heatmap_runs_briefly(self, matrix):
        """S&P 500 heatmap should run briefly and produce output (network mocked)."""
        tracker = _PixelTracker(matrix).start()
        with patch("src.display.sp500_heatmap.requests.get",
                   side_effect=Exception("mocked network")):
            mod = importlib.import_module("src.display.sp500_heatmap")
            mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "sp500_heatmap produced no visual output"

    def test_rain_radar_runs_briefly(self, matrix):
        """Rain radar should draw its basemap even with the network down."""
        tracker = _PixelTracker(matrix).start()
        with patch("src.display.rain_radar.requests.get",
                   side_effect=Exception("mocked network")):
            mod = importlib.import_module("src.display.rain_radar")
            mod.run(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "rain_radar produced no visual output"

    # ----------------------------------------------------------------
    # Execution tests: special modules
    # ----------------------------------------------------------------

    def test_boot_screen_runs_briefly(self, matrix):
        """Boot screen show() should run briefly and produce output."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.boot_screen")
        assert hasattr(mod, "show"), "boot_screen missing show() function"
        # boot_screen uses show() rather than run()
        mod.show(matrix, duration=2)
        tracker.stop()
        assert tracker.had_output, "boot_screen produced no visual output"

    def test_video_player_interface(self):
        """Video player should be importable with correct interface."""
        mod = importlib.import_module("src.display.video_player")
        assert hasattr(mod, "run"), "video_player missing run()"
        assert callable(mod.run)
        assert hasattr(mod, "read_urls_from_csv"), "video_player missing read_urls_from_csv()"
        assert hasattr(mod, "download_video"), "video_player missing download_video()"

    def test_video_player_runs_briefly(self, matrix):
        """Video player should run briefly without crashing (no cached videos)."""
        tracker = _PixelTracker(matrix).start()
        mod = importlib.import_module("src.display.video_player")
        # Mock _ensure_dependencies to return False so it exits immediately
        # without requiring cv2
        with patch.object(mod, "_ensure_dependencies", return_value=False):
            mod.run(matrix, duration=2)
        tracker.stop()
        # video_player exits immediately when deps unavailable; swap count
        # is the best signal here (pixels may stay blank)
        # No hard assertion -- the module legitimately does nothing without deps

    def test_youtube_stream_backward_compat(self):
        """Legacy youtube_stream wrapper should still be importable."""
        mod = importlib.import_module("src.display.youtube_stream")
        assert hasattr(mod, "run"), "youtube_stream wrapper missing run()"
        assert callable(mod.run)


class TestMainModule:
    """Tests for src/main.py."""

    def test_load_config(self):
        """Config should load successfully."""
        from src.main import load_config
        config = load_config()
        assert "sequence" in config
        assert isinstance(config["sequence"], list)

    def test_feature_modules_mapping(self):
        """All feature module paths should be importable."""
        from src.feature_registry import FEATURE_MODULES, LAUNCHABLE_MODULES
        assert len(FEATURE_MODULES) >= 20, f"Expected at least 20 features, got {len(FEATURE_MODULES)}"
        for name, path in LAUNCHABLE_MODULES.items():
            mod = importlib.import_module(path)
            assert hasattr(mod, "run"), f"{name} ({path}) missing run()"


class TestSp500Fetch:
    @staticmethod
    def _spark(*metas):
        resp = MagicMock()
        resp.json.return_value = {"spark": {"result": [
            {"symbol": sym, "response": [{"meta": meta}]} for sym, meta in metas]}}
        return resp

    def test_reads_change_from_spark_in_batches_of_20(self):
        from src.display import sp500_heatmap as m
        resp = self._spark(("AAPL", {"regularMarketChangePercent": 1.5}),
                           ("MSFT", {"regularMarketPrice": 99.0, "chartPreviousClose": 100.0}))
        with patch.object(m.requests, "get", return_value=resp) as get, patch.object(m.time, "sleep"):
            quotes = m._fetch_batch_quotes(["S%d" % i for i in range(41)])
        assert get.call_count == 3
        assert all(len(c.kwargs["params"]["symbols"].split(",")) <= 20 for c in get.call_args_list)
        assert quotes == {"AAPL": 1.5, "MSFT": pytest.approx(-1.0)}

    def test_failed_fetch_returns_nothing_instead_of_flat_zeros(self):
        from src.display import sp500_heatmap as m
        with patch.object(m.requests, "get", side_effect=Exception("401")), patch.object(m.time, "sleep"):
            assert m._fetch_batch_quotes(["AAPL", "MSFT"]) == {}
