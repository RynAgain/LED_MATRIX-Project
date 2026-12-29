"""Every feature run logs how it ended, so a game that drops back to the menu can be explained."""

import logging
import sys
import types

import pytest

import src.main as main_module
from src.display import _pause, _shared


@pytest.fixture
def feature(monkeypatch, tmp_path):
    mod = types.ModuleType("fake_feature_for_end_reason")
    monkeypatch.setitem(sys.modules, mod.__name__, mod)
    monkeypatch.setitem(main_module.LAUNCHABLE_MODULES, "fake", mod.__name__)
    monkeypatch.setattr(main_module, "PROJECT_ROOT", str(tmp_path))
    (tmp_path / "logs").mkdir()
    _shared.clear_stop()
    _pause.take_exit_reason()
    yield mod
    _shared.clear_stop()
    _pause.take_exit_reason()


def _ended(caplog):
    lines = [r.getMessage() for r in caplog.records if "ended after" in r.getMessage()]
    assert len(lines) == 1
    return lines[0]


def test_crash_on_the_feature_thread_is_logged_and_reported(feature, caplog, tmp_path):
    def run(matrix, duration):
        raise KeyError("missing_asset")
    feature.run = run
    with caplog.at_level(logging.INFO, logger=main_module.logger.name):
        assert main_module.run_feature("fake", object(), 1) is False
    assert "crashed (KeyError" in _ended(caplog)
    assert any(r.exc_info for r in caplog.records if "crashed: " in r.getMessage())
    assert (tmp_path / "logs" / "feature_error.json").exists()


def test_quit_gesture_is_named(feature, caplog):
    def run(matrix, duration):
        _pause._exit("START+SELECT")
    feature.run = run
    with caplog.at_level(logging.INFO, logger=main_module.logger.name):
        assert main_module.run_feature("fake", object(), 1) is True
    assert _ended(caplog).endswith(": START+SELECT")


def test_stop_request_reason_is_named(feature, caplog):
    def run(matrix, duration):
        _shared.request_stop("A pressed -> menu")
    feature.run = run
    with caplog.at_level(logging.INFO, logger=main_module.logger.name):
        main_module.run_feature("fake", object(), 1)
    assert _ended(caplog).endswith(": A pressed -> menu")


def test_plain_return_says_so(feature, caplog):
    feature.run = lambda matrix, duration: None
    with caplog.at_level(logging.INFO, logger=main_module.logger.name):
        assert main_module.run_feature("fake", object(), 1) is True
    assert "returned" in _ended(caplog)
