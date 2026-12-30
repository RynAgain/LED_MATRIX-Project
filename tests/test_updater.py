"""scripts/updater.py against real git repos, with systemd, the clock and the venv faked."""

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
WIFI = {"networks": [{"ssid": "Home", "password": "secret"}]}

pytestmark = pytest.mark.skipif(not shutil.which("cp"), reason="needs a POSIX system")


class PowerCut(BaseException):
    pass


class Pi:
    """A display that works when src/main.py says GOOD and the venv is intact."""

    def __init__(self, tmp_path, module):
        self.up = module
        self.clock = 10000.0
        self.disk = tmp_path
        self.origin = tmp_path / "origin"
        self.repo = tmp_path / "pi"
        self.since = self.started_as = None
        self.stopped_by_hand = False
        self.restarts = self.starts = 0
        self.online = True
        self.pip_works = True
        self.driver = True
        self.steps_left = None

        self.origin.mkdir()
        self.git("init", "-q", "-b", "main")
        self.push("GOOD 1", {
            "config/config.json": json.dumps({"brightness": 80, "speed": 1}),
            "config/wifi.json": json.dumps({"networks": [{"ssid": "PLACEHOLDER"}]}),
            "requirements.txt": "a\n",
            "scripts/updater.py": (ROOT / "scripts/updater.py").read_text(),
            "scripts/led-matrix-find.sh": "find\n",
            **{"services/" + p.name: p.read_text() for p in (ROOT / "services").iterdir()},
        })
        subprocess.run(["git", "clone", "-q", "file://%s" % self.origin, self.repo], check=True)
        (self.repo / "config/wifi.json").write_text(json.dumps(WIFI))
        (self.repo / "config/controller.json").write_text('{"invert": true}')
        (self.repo / "venv/bin").mkdir(parents=True)
        (self.repo / "venv/bin/pip").write_text("#!%s/venv/bin/python3\n" % self.repo)
        (self.repo / "venv/packages").write_text("a\n")
        self.boot()

    def git(self, *args, where=None):
        out = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=where or self.origin, check=True, capture_output=True, text=True)
        return out.stdout.strip()

    def push(self, main, files=None):
        for name, content in {"src/main.py": main, **(files or {})}.items():
            path = self.origin / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", main)
        return self.git("rev-parse", "HEAD")

    # what is on the matrix
    def boot(self):
        self.starts += 1
        self.since = self.clock
        try:
            self.started_as = (self.repo / "src/main.py").read_text()
            json.loads((self.repo / "config/config.json").read_text())
            packages = (self.repo / "venv/packages").read_text()
            if "NEEDS b" in self.started_as and "b" not in packages:
                self.started_as = "BAD missing package"
        except (OSError, ValueError):
            self.started_as = "BAD unreadable"

    @property
    def showing(self):
        return self.started_as if self.since is not None and "GOOD" in self.started_as else None

    def head(self):
        return self.git("rev-parse", "HEAD", where=self.repo)

    def config(self, name):
        return json.loads((self.repo / "config" / name).read_text())

    def state(self):
        return json.loads((self.up.VAR / "state.json").read_text())

    # the machine
    def step(self):
        if self.steps_left is not None:
            self.steps_left -= 1
            if self.steps_left < 0:
                raise PowerCut()

    def run(self, args, timeout=60, **kwargs):
        self.step()
        args = [str(a) for a in args]
        ok = SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
        fail = SimpleNamespace(returncode=1, stdout=b"", stderr=b"failed")
        if args[0] == "systemctl":
            return SimpleNamespace(returncode=0, stdout=self.systemctl(args).encode(), stderr=b"")
        if args[0] == "journalctl":
            return SimpleNamespace(returncode=0, stdout=b"Traceback: boom", stderr=b"")
        if args[0].endswith("bin/python3"):
            venv = Path(args[0]).parents[1]
            if "pip" in args:
                if not self.pip_works:
                    (venv / "packages").write_text("half")
                    return fail
                shutil.copy(args[args.index("-r") + 1], str(venv / "packages"))
                return ok
            if "rgbmatrix" in args[-1]:
                return ok if self.driver else fail
            packages = venv / "packages"
            return ok if packages.exists() and packages.read_text() != "half" else fail
        if args[0] == "git" and not self.online and {"fetch", "ls-remote", "clone"} & set(args):
            return fail
        return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)

    def systemctl(self, args):
        if args[1] == "stop":
            self.since = None
        elif args[1] in ("start", "restart") and args[-1] == self.up.DISPLAY:
            if self.since is None or args[1] == "restart":
                self.boot()
        elif args[1] == "show":
            bad = self.since is not None and not self.showing
            if bad and self.clock - self.since > 5:
                self.restarts += 1
                self.boot()
            frozen = self.showing and "FROZEN" in self.showing
            state = "inactive" if self.since is None else "activating" if bad else "active"
            frame = self.since if frozen else self.clock
            return "\n".join((
                "ActiveState=" + state, "Result=success", "MainPID=42", "Job=",
                "NRestarts=%d" % self.restarts,
                "StatusText=" + ("matrix" if self.driver else "simulator"),
                "ActiveEnterTimestampMonotonic=%d" % ((self.since or 0) * 1e6),
                "WatchdogTimestampMonotonic=%d" % ((frame or 0) * 1e6)))
        return ""

    def update(self, now=False):
        self.clock += 1800
        if now:
            (self.up.RUN / "update-now").touch()
        self.up.main(["run", str(self.repo)])
        return json.loads((self.up.RUN / "progress").read_text())["text"]


@pytest.fixture
def pi(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("led_updater", ROOT / "scripts/updater.py")
    up = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(up)
    for name in ("VAR", "RUN", "LIB", "BIN", "UNITS"):
        monkeypatch.setattr(up, name, tmp_path / "system" / name)
    monkeypatch.setattr(up, "SUDOERS", tmp_path / "system/sudoers")
    boot = tmp_path / "system/bootfs"
    boot.mkdir(parents=True)
    monkeypatch.setattr(up, "BOOT_DIRS", (boot,))
    model = tmp_path / "system/model"
    model.write_text("Raspberry Pi 4")
    monkeypatch.setattr(up, "PI_MODEL", model)
    monkeypatch.setattr(up.os.path, "ismount", lambda p: p == str(boot))
    monkeypatch.setattr(up.os, "geteuid", lambda: 0)
    pi = Pi(tmp_path, up)
    pi.boot_file = boot / "led-matrix-status.txt"
    monkeypatch.setattr(up, "run", pi.run)

    def sleep(seconds):
        pi.clock += seconds
    monkeypatch.setattr(up, "time", SimpleNamespace(
        monotonic=lambda: pi.clock, sleep=sleep, strftime=lambda f: "now"))
    return pi


def test_good_update_is_applied_and_settings_survive(pi):
    new = pi.push("GOOD 2", {"config/config.json": json.dumps({"brightness": 80, "speed": 2}),
                             "config/wifi.json": json.dumps({"networks": []})})
    (pi.repo / "config/config.json").write_text(json.dumps({"brightness": 30, "speed": 1}))
    assert pi.update() == "UPDATED!"
    assert pi.head() == new and pi.showing == "GOOD 2"
    assert pi.config("wifi.json") == WIFI
    assert pi.config("controller.json") == {"invert": True}
    assert pi.config("config.json") == {"brightness": 30, "speed": 2}
    assert (pi.up.LIB / "updater.py").read_text() == (ROOT / "scripts/updater.py").read_text()


def test_settings_survive_when_the_repo_stops_shipping_them(pi):
    (pi.origin / "config/wifi.json").unlink()
    pi.push("GOOD 2")
    assert pi.update() == "UPDATED!"
    assert pi.config("wifi.json") == WIFI


def test_healthy_display_is_never_restarted_without_an_update(pi):
    for _ in range(3):
        assert pi.update() == "UP TO DATE"
    assert pi.starts == 1


@pytest.mark.parametrize("broken", ["BAD crash", "GOOD but FROZEN"])
def test_bad_update_is_undone_and_skipped_until_something_newer(pi, broken):
    old = pi.head()
    bad = pi.push(broken)
    assert pi.update() == "KEPT OLD"
    assert pi.head() == old and pi.showing == "GOOD 1"
    assert pi.config("wifi.json") == WIFI
    assert bad[:8] in pi.boot_file.read_text() and "boom" in pi.boot_file.read_text()
    starts = pi.starts
    assert pi.update() == "KEPT OLD" and pi.starts == starts
    pi.push("GOOD 3")
    assert pi.update() == "UPDATED!" and pi.showing == "GOOD 3"


def test_new_packages_are_installed_before_the_switch(pi):
    pi.push("GOOD 2 NEEDS b", {"requirements.txt": "a\nb\n"})
    assert pi.update() == "UPDATED!"
    assert pi.showing == "GOOD 2 NEEDS b"
    assert (pi.repo / "venv/bin/pip").read_text() == "#!%s/venv/bin/python3\n" % pi.repo


def test_failed_package_install_leaves_the_display_running(pi):
    pi.push("GOOD 2 NEEDS b", {"requirements.txt": "a\nb\n"})
    pi.pip_works = False
    for _ in range(3):
        assert pi.update() == "NOT UPDATED"
    assert pi.update() == "KEPT OLD"
    assert pi.starts == 1 and pi.showing == "GOOD 1"
    assert (pi.repo / "venv/packages").read_text() == "a\n"
    pi.pip_works = True
    assert pi.update(now=True) == "UPDATED!"


def test_bad_update_with_new_packages_restores_the_old_ones(pi):
    pi.push("BAD", {"requirements.txt": "a\nb\n"})
    assert pi.update() == "KEPT OLD"
    assert (pi.repo / "venv/packages").read_text() == "a\n"


def test_game_in_progress_is_not_interrupted_unless_asked(pi):
    pi.update()
    pi.push("GOOD 2")
    (pi.up.RUN / "busy").write_text("42")
    assert pi.update() == "WAITING" and pi.starts == 1
    assert pi.update(now=True) == "UPDATED!"


def test_offline_display_with_broken_files_is_repaired(pi):
    pi.update()
    pi.online = False
    (pi.repo / "src/main.py").write_text("BAD edit")
    pi.boot()
    assert pi.update() == "REPAIRED" and pi.showing == "GOOD 1"


def test_corrupt_settings_are_repaired(pi):
    (pi.repo / "config/config.json").write_text('{"brigh')
    pi.boot()
    assert pi.update() == "REPAIRED"
    assert pi.config("wifi.json") == WIFI


def test_broken_packages_are_reinstalled(pi):
    (pi.repo / "venv/packages").unlink()
    pi.boot()
    assert pi.update() == "REPAIRED" and pi.showing == "GOOD 1"


def test_installed_version_that_stopped_working_falls_back_offline(pi):
    good = pi.head()
    pi.update()
    pi.push("BAD")
    pi.git("pull", "-q", where=pi.repo)
    pi.boot()
    pi.online = False
    assert pi.update() == "REPAIRED" and pi.head() == good
    pi.online = True
    assert pi.update() == "KEPT OLD" and pi.head() == good


def test_first_run_on_a_dark_display_updates_to_the_fix(pi):
    pi.push("BAD")
    pi.git("pull", "-q", where=pi.repo)
    pi.boot()
    pi.push("GOOD 3")
    assert pi.update() == "UPDATED!" and pi.showing == "GOOD 3"


def test_unfixable_display_is_reported_and_not_hammered(pi):
    pi.driver = False
    assert pi.update() == "BROKEN"
    assert "install.sh" in pi.boot_file.read_text()
    starts = pi.starts
    pi.update()
    assert pi.starts <= starts + 1
    pi.driver = True
    pi.boot()
    assert pi.update() == "UP TO DATE"
    assert pi.state()["gave_up"] is None


def test_display_stopped_by_hand_stays_stopped(pi):
    pi.push("GOOD 2")
    pi.since = None
    assert pi.update() == "STOPPED" and pi.since is None


def test_no_internet_changes_nothing(pi):
    pi.online = False
    assert pi.update() == "NO GITHUB" and pi.starts == 1


def test_damaged_git_data_is_downloaded_again(pi):
    new = pi.push("GOOD 2")
    for pack in (pi.repo / ".git").rglob("*"):
        if pack.is_file() and "objects" in pack.parts:
            pack.chmod(0o644)
            pack.write_bytes(b"junk")
    assert pi.update() == "UPDATED!"
    assert pi.head() == new and pi.config("wifi.json") == WIFI


def test_version_from_before_this_updater_cannot_bring_the_old_one_back(pi):
    pi.update()
    unit = (pi.up.UNITS / pi.up.UPDATER).read_text()
    (pi.origin / "scripts/updater.py").unlink()
    pi.push("GOOD old style", {"services/led-matrix-updater.service": "User=ryn\n"})
    assert pi.update() == "UPDATED!"
    assert (pi.up.UNITS / pi.up.UPDATER).read_text() == unit


@pytest.mark.parametrize("damaged", [True, False])
@pytest.mark.parametrize("version, shown", [("GOOD new", "UPDATED!"), ("BAD", "KEPT OLD")])
def test_first_switch_from_the_old_updater(pi, damaged, version, shown):
    """Run once from a fresh clone, after GitHub's history was rewritten."""
    script = (ROOT / "scripts/updater.py").read_text()
    (pi.origin / "scripts/updater.py").unlink()
    pi.push("GOOD old", {"requirements.txt": "a\n"})
    pi.git("pull", "-q", where=pi.repo)
    pi.boot()
    (pi.repo / "config/config.json").write_text(
        json.dumps({"brightness": 30, "speed": 1, "github_branch": "next"}))
    pi.up.SUDOERS.write_text("old rights")
    pi.git("checkout", "-q", "--orphan", "rewritten")
    (pi.origin / "config/wifi.json").unlink()
    pi.push("GOOD old")
    pi.git("branch", "-M", "rewritten", "main")
    pi.git("checkout", "-q", "-b", "next")
    new = pi.push(version, {"scripts/updater.py": script})
    if damaged:
        for path in (pi.repo / ".git/objects").rglob("*"):
            if path.is_file():
                path.chmod(0o644)
                path.write_bytes(b"")

    assert pi.update() == shown
    assert pi.config("wifi.json") == WIFI
    assert pi.config("controller.json") == {"invert": True}
    assert pi.config("config.json")["brightness"] == 30
    works = version != "BAD"
    assert pi.showing == ("GOOD new" if works else "GOOD old")
    assert (pi.head() == new) == works
    assert (pi.up.LIB / "updater.py").exists() == works
    assert pi.up.SUDOERS.exists() != works
    if works:
        assert pi.update() == "UP TO DATE"


def test_updater_that_cannot_start_is_not_installed(pi):
    pi.update()
    pi.push("GOOD 2", {"scripts/updater.py": "syntax error("})
    real = pi.up.run
    pi.up.run = lambda args, *a, **k: subprocess.run(
        [str(x) for x in args], capture_output=True) if "self-test" in args else real(args, *a, **k)
    assert pi.update() == "UPDATED!"
    assert "syntax error(" not in (pi.up.LIB / "updater.py").read_text()


def test_branch_that_was_merged_and_deleted_falls_back_to_main(pi):
    (pi.repo / "config/config.json").write_text('{"github_branch": "gone"}')
    pi.push("GOOD 2")
    assert pi.update() == "UPDATED!"


@pytest.mark.timeout(3600)
@pytest.mark.parametrize("version", ["GOOD 2 NEEDS b", "BAD"])
def test_power_cut_at_any_moment_recovers(pi, version, monkeypatch):
    """Cut the power before a command or file swap, then check it recovers.

    Samples every 12th moment; POWER_CUT_STEP=1 tries them all (about 20 minutes).
    """
    old = pi.head()
    new = pi.push(version, {"requirements.txt": "a\nb\n"})
    saved = pi.disk / "saved"
    shutil.copytree(str(pi.repo), str(saved / "pi"), symlinks=True)
    shutil.copytree(str(pi.disk / "system"), str(saved / "system"))
    real_replace = pi.up.os.replace

    def replace(src, dst):
        pi.step()
        real_replace(src, dst)
    monkeypatch.setattr(pi.up.os, "replace", replace)

    for cut in range(0, 1000, int(os.environ.get("POWER_CUT_STEP", 12))):
        for name in ("pi", "system"):
            shutil.rmtree(str(pi.disk / name))
            shutil.copytree(str(saved / name), str(pi.disk / name), symlinks=True)
        pi.boot()
        pi.steps_left = cut
        try:
            pi.update()
            finished = True
        except PowerCut:
            finished = False
        pi.steps_left = None
        if finished:
            break
        shutil.rmtree(str(pi.up.RUN), ignore_errors=True)
        pi.boot()
        for _ in range(3):
            pi.update()
        assert pi.head() == (old if version == "BAD" else new), "cut at step %d" % cut
        assert pi.showing, "cut at step %d" % cut
        assert pi.config("wifi.json") == WIFI, "cut at step %d" % cut
        assert pi.config("controller.json") == {"invert": True}, "cut at step %d" % cut
        assert pi.state()["pending"] is None
    assert finished and cut > 30


def test_merge_keeps_my_changes_and_takes_new_defaults(pi):
    merge = pi.up.merge
    base = {"a": 1, "b": 1, "gone": 1, "seq": [{"name": "x", "on": True}, {"name": "y", "on": True}]}
    mine = {"a": 5, "b": 1, "gone": 1, "own": 1,
            "seq": [{"name": "y", "on": False}, {"name": "x", "on": True}]}
    new = {"a": 2, "b": 2, "c": 3,
           "seq": [{"name": "x", "on": True, "t": 9}, {"name": "y", "on": True}, {"name": "z"}]}
    assert merge(base, mine, new) == {
        "a": 5, "b": 2, "own": 1, "c": 3,
        "seq": [{"name": "y", "on": False}, {"name": "x", "on": True, "t": 9}, {"name": "z"}]}
