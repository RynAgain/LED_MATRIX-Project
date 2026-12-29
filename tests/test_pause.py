"""Shared in-game pause overlay, the controls card, and the restart path in the app."""

import time

import pytest

from src.display import _pause, _shared
from src.input import Button, EventType, InputEvent
from src.menu import controls_card
from src.menu.menu_data import GAME_CONTROLS, _GAME_ORDER
from src.display._fonts import TINY_3X5


class Pad:
    def __init__(self, script=(), held=(), start_hold=0.0):
        self.script = [list(b) for b in script]
        self.held = set(held)
        self.start_hold = start_hold
        self.polls = 0

    def poll_events(self):
        self.polls += 1
        batch = self.script.pop(0) if self.script else []
        for ev in batch:
            if ev.type is EventType.PRESSED:
                self.held.add(ev.button)
            elif ev.type is EventType.RELEASED:
                self.held.discard(ev.button)
        return batch

    def is_pressed(self, button):
        return button in self.held

    def start_hold_seconds(self):
        return self.start_hold


class Screen:
    def __init__(self):
        self.images = []

    def SetImage(self, image, *a, **k):
        self.images.append(image)

    def Clear(self):
        pass


def _p(button):
    return InputEvent(button, EventType.PRESSED, 0.0)


def _r(button):
    return InputEvent(button, EventType.RELEASED, 0.0)


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda *a, **k: None)
    _shared.clear_stop()
    _pause._state["latched"] = False
    _pause.take_restart()
    _pause.take_exit_reason()
    yield
    _shared.clear_stop()
    _pause._state["latched"] = False
    _pause.take_restart()
    _pause.take_exit_reason()


class TestGameShouldExit:
    def test_no_buttons_keeps_playing(self):
        assert _pause.game_should_exit(Screen(), Pad()) is False

    def test_start_select_quits_without_overlay(self):
        screen = Screen()
        assert _pause.game_should_exit(screen, Pad(held={Button.START, Button.SELECT})) is True
        assert screen.images == []

    def test_holding_start_quits(self):
        assert _pause.game_should_exit(Screen(), Pad(held={Button.START}, start_hold=2.0)) is True

    def test_start_then_resume_with_a(self):
        screen = Screen()
        pad = Pad(script=[[_r(Button.START)], [_p(Button.A)]], held={Button.START})
        assert _pause.game_should_exit(screen, pad) is False
        assert screen.images, "overlay never drawn"
        assert not _pause.take_restart()

    def test_b_or_start_resumes(self):
        for button in (Button.B, Button.START):
            _pause._state["latched"] = False
            pad = Pad(script=[[_r(Button.START)], [_p(button)]], held={Button.START})
            assert _pause.game_should_exit(Screen(), pad) is False

    def test_restart_requests_a_relaunch(self):
        pad = Pad(script=[[_r(Button.START)], [_p(Button.DOWN)], [_p(Button.A)]], held={Button.START})
        assert _pause.game_should_exit(Screen(), pad) is True
        assert _pause.take_restart() is True
        assert _pause.take_restart() is False

    def test_quit_option(self):
        pad = Pad(script=[[_r(Button.START)], [_p(Button.UP)], [_p(Button.A)]], held={Button.START})
        assert _pause.game_should_exit(Screen(), pad) is True
        assert not _pause.take_restart()

    def test_exit_reason_names_how_the_game_was_left(self):
        assert _pause.game_should_exit(Screen(), Pad(held={Button.START, Button.SELECT}))
        assert _pause.take_exit_reason() == "START+SELECT"
        assert _pause.take_exit_reason() is None
        assert _pause.game_should_exit(Screen(), Pad(held={Button.START}, start_hold=2.0))
        assert _pause.take_exit_reason().startswith("START held")
        pad = Pad(script=[[_r(Button.START)], [_p(Button.UP)], [_p(Button.A)]], held={Button.START})
        assert _pause.game_should_exit(Screen(), pad)
        assert _pause.take_exit_reason() == "pause menu QUIT"
        _shared.request_stop("A pressed -> menu")
        _shared.request_stop("later")
        assert _pause.game_should_exit(Screen(), Pad())
        assert _pause.take_exit_reason() == "stop requested"
        assert _shared.stop_reason() == "A pressed -> menu"
        _shared.clear_stop()
        assert _shared.stop_reason() is None

    def test_still_held_start_after_resume_does_not_repause(self):
        pad = Pad(script=[[_r(Button.START)], [_p(Button.START)]], held={Button.START})
        assert _pause.game_should_exit(Screen(), pad) is False
        assert Button.START in pad.held
        polls = pad.polls
        assert _pause.game_should_exit(Screen(), pad) is False
        assert pad.polls == polls
        pad.held.discard(Button.START)
        assert _pause.game_should_exit(Screen(), pad) is False
        assert _pause._state["latched"] is False

    def test_paused_time_is_counted(self, monkeypatch):
        clock = iter(range(0, 1000, 5))
        monkeypatch.setattr(_pause.time, "monotonic", lambda: float(next(clock)))
        before = _pause.paused_seconds()
        pad = Pad(script=[[_r(Button.START)], [_p(Button.A)]], held={Button.START})
        _pause.game_should_exit(Screen(), pad)
        assert _pause.paused_seconds() > before

    def test_stop_request_exits(self):
        _shared.request_stop()
        assert _pause.game_should_exit(Screen(), Pad()) is True

    def test_overlay_dims_the_last_game_frame(self):
        from PIL import Image

        memo = _pause.FrameMemo(Screen())
        memo.SetImage(Image.new("RGB", (64, 64), (200, 200, 200)))
        backdrop = _pause._backdrop(memo)
        assert backdrop.getpixel((0, 0)) == (50, 50, 50)
        frame = _pause.render(backdrop, 0)
        assert frame.size == (64, 64)
        assert frame.getpixel((0, 0)) == (50, 50, 50)
        assert frame.getpixel((10, 20)) != (50, 50, 50)

    def test_frame_memo_delegates(self):
        screen = Screen()
        memo = _pause.FrameMemo(screen)
        memo.Clear()
        memo.SetImage("x")
        assert screen.images == ["x"] and memo.last_image == "x"


class TestControlsCard:
    def test_every_game_has_a_card_that_fits(self):
        assert set(_GAME_ORDER) <= set(GAME_CONTROLS)
        for name, rows in GAME_CONTROLS.items():
            assert 1 <= len(rows) <= 6, name
            for row in rows:
                assert len(row) <= 16 and "  " in row, (name, row)
                assert all(c in TINY_3X5 for c in row), (name, row)

    def test_card_renders(self):
        img = controls_card.render("tetris")
        assert img.size == (64, 64)
        assert len(set(img.getdata())) > 3

    def test_a_skips_the_card(self):
        screen = Screen()
        pad = Pad(script=[[], [_p(Button.A)]])
        controls_card.show(screen, pad, "galaga", hold=1.0)
        assert pad.polls == 2 and len(screen.images) == 1

    def test_card_times_out(self):
        screen = Screen()
        controls_card.show(screen, Pad(), "pong", hold=0.5)
        assert len(screen.images) == int(0.5 * controls_card.FPS)

    def test_unknown_feature_has_no_card(self):
        screen = Screen()
        controls_card.show(screen, Pad(), "fire")
        assert screen.images == []


class TestRestartInApp:
    def test_restart_relaunches_then_returns_to_menu(self, monkeypatch):
        import threading

        import src.main as main_module
        from src.app_state import AppMode, AppStateMachine

        runs = []

        def fake_run_feature(name, matrix, duration, controller=None):
            runs.append((name, matrix))
            if len(runs) == 1:
                _pause.request_restart()
            return True

        monkeypatch.setattr(main_module, "run_feature", fake_run_feature)
        monkeypatch.setattr(controls_card, "show", lambda *a, **k: None)
        sm = AppStateMachine.__new__(AppStateMachine)
        sm.matrix, sm.controller, sm._shutdown = Screen(), Pad(), threading.Event()
        sm._pending_game, sm.mode = "snake", AppMode.IN_GAME
        sm._AppStateMachine__run_game_inner()
        assert [r[0] for r in runs] == ["snake", "snake"]
        assert isinstance(runs[0][1], _pause.FrameMemo)
        assert sm.mode is AppMode.MENU
