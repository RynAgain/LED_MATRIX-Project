"""
Shared test fixtures for LED Matrix Project tests.
"""

import sys
import os
import glob
import types
import pytest

# Ensure project root is on path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def _register_simulator():
    """Register the simulator as rgbmatrix in sys.modules for testing."""
    try:
        import rgbmatrix
        return  # Real rgbmatrix available
    except ImportError:
        pass

    import src.simulator as sim
    import src.simulator.matrix as sim_matrix
    import src.simulator.graphics as sim_graphics

    mock_rgbmatrix = types.ModuleType("rgbmatrix")
    mock_rgbmatrix.RGBMatrix = sim_matrix.RGBMatrix
    mock_rgbmatrix.RGBMatrixOptions = sim_matrix.RGBMatrixOptions
    mock_rgbmatrix.FrameCanvas = sim_matrix.FrameCanvas
    mock_rgbmatrix.graphics = sim_graphics

    sys.modules["rgbmatrix"] = mock_rgbmatrix
    sys.modules["rgbmatrix.graphics"] = sim_graphics


# Register simulator before any display imports
_register_simulator()


@pytest.fixture(autouse=True)
def _never_run_real_updater(monkeypatch):
    """Make it impossible for a test to run the real auto-updater.

    AppStateMachine's idle cycle fires _trigger_update_check() in a daemon
    thread; unmocked, that constructs a real AutoUpdater whose pull_updates()
    runs `git fetch` + `git reset --hard origin/main` against THIS repository.
    A test run once reset a dev checkout and orphaned three local commits.
    Tests that want to exercise the update flow must monkeypatch these back in
    explicitly with their own fakes.
    """
    from src.app_state import DemoCarousel
    from src.updater.auto_update import AutoUpdater

    monkeypatch.setattr(DemoCarousel, "_trigger_update_check",
                        lambda self: None)
    # Belt and braces: even a directly-constructed AutoUpdater must not touch
    # the network or move refs from inside the test suite.
    monkeypatch.setattr(AutoUpdater, "fetch_remote", lambda self: False)
    monkeypatch.setattr(AutoUpdater, "pull_updates",
                        lambda self: (_ for _ in ()).throw(
                            AssertionError("real AutoUpdater.pull_updates() "
                                           "called from a test")))


@pytest.fixture(autouse=True)
def preserve_config_files():
    """Backup and restore config files to prevent tests from polluting the repo.

    Tests that exercise the settings screen or other config writers may modify
    config/*.json or config/*.csv (e.g. config.json, controller.json,
    schedule.json). This fixture snapshots all config data files before the test
    and restores them afterward so that ``git diff config/`` stays clean.
    """
    config_dir = os.path.join(PROJECT_ROOT, "config")
    backups = {}

    # Snapshot every JSON and CSV file in config/
    for pattern in ("*.json", "*.csv"):
        for filepath in glob.glob(os.path.join(config_dir, pattern)):
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    backups[filepath] = f.read()
            except OSError:
                pass

    # Record which files existed before the test
    pre_existing = set(backups.keys())

    try:
        yield
    finally:
        # Restore original content for files that existed before the test
        for filepath, content in backups.items():
            try:
                with open(filepath, "w", encoding="utf-8") as f:
                    f.write(content)
            except OSError:
                pass

        # Remove any *new* config files that a test may have created
        for pattern in ("*.json", "*.csv"):
            for filepath in glob.glob(os.path.join(config_dir, pattern)):
                if filepath not in pre_existing:
                    try:
                        os.remove(filepath)
                    except OSError:
                        pass


@pytest.fixture(autouse=True)
def _no_controls_card_hold(monkeypatch):
    """Game launches show a 3 s controls card; tests that need it pass ``hold``."""
    from src.menu import controls_card

    monkeypatch.setattr(controls_card, "HOLD_SECONDS", 0.0)


@pytest.fixture(autouse=True)
def _sdl_videodriver_dummy(monkeypatch):
    """Set SDL_VIDEODRIVER=dummy for every test and restore the original value
    on teardown via monkeypatch (guarantees cleanup even on test failure)."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")


@pytest.fixture
def matrix():
    """Provide a simulated RGBMatrix for testing."""
    from src.simulator.matrix import RGBMatrix, RGBMatrixOptions

    options = RGBMatrixOptions()
    options.rows = 64
    options.cols = 64
    m = RGBMatrix(options=options)
    yield m
    try:
        m.Clear()
    except Exception:
        pass


@pytest.fixture
def canvas(matrix):
    """Provide a simulated FrameCanvas for testing."""
    return matrix.CreateFrameCanvas()
