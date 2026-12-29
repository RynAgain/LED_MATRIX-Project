"""The display's side of updating: the menu's UPDATE screen and the busy flag."""

import json
import os
from unittest.mock import MagicMock

import pytest

from src import updater
from src.menu import update_screen


@pytest.fixture
def service(tmp_path, monkeypatch):
    """Pretend systemd started us, and record what is asked of it."""
    calls = []
    monkeypatch.setenv("NOTIFY_SOCKET", "/nowhere")
    monkeypatch.setattr(updater, "RUN", tmp_path / "run")
    monkeypatch.setattr(updater.subprocess, "run",
                        lambda args, **k: calls.append(args) or MagicMock(returncode=0))
    return calls


@pytest.fixture
def shown(monkeypatch):
    messages = []
    monkeypatch.setattr(update_screen, "_show_message",
                        lambda matrix, text, color, sub=None: messages.append(text))
    return messages


def test_shows_progress_until_the_updater_is_done(service, shown, monkeypatch):
    steps = iter([("CHECKING..", False), ("UPDATING...", False), ("KEPT OLD", True)])

    def sleep(seconds):
        step = next(steps, None)
        if step:
            (updater.RUN / "progress").write_text(json.dumps({"text": step[0], "done": step[1]}))
    monkeypatch.setattr(update_screen.time, "sleep", sleep)
    update_screen.run_force_update(MagicMock())
    assert service == [["systemctl", "start", "--no-block", "led-matrix-updater.service"]]
    assert (updater.RUN / "update-now").exists()
    assert shown[-3:] == ["CHECKING..", "UPDATING...", "KEPT OLD"]


def test_result_of_an_earlier_update_is_not_shown(service, shown, monkeypatch):
    updater.RUN.mkdir()
    (updater.RUN / "progress").write_text('{"text": "UPDATED!", "done": true}')
    clock = [0.0]
    monkeypatch.setattr(update_screen.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(update_screen.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    update_screen.run_force_update(MagicMock())
    assert "UPDATED!" not in shown and shown[-1] == "NO UPDATER"


def test_outside_the_service_nothing_is_started(shown, monkeypatch):
    run = MagicMock()
    monkeypatch.setattr(updater.subprocess, "run", run)
    monkeypatch.setattr(update_screen.time, "sleep", lambda s: None)
    update_screen.run_force_update(MagicMock())
    assert updater.request_update() is False
    run.assert_not_called()
    assert shown[-1] == "UPDATE:"


def test_busy_flag_names_this_process(service):
    updater.set_busy(True)
    assert (updater.RUN / "busy").read_text() == str(os.getpid())
    updater.set_busy(False)
    updater.set_busy(False)
    assert not (updater.RUN / "busy").exists()
