#!/usr/bin/env python3
"""Updates the LED matrix and keeps it running. Standard library only: it has to
work when the venv is broken.

A verified copy runs as root from /usr/local/lib/led-matrix, outside the repo, so a
bad commit cannot take the updater down with it. Every change is written to
state.json before it starts, so a run after a power cut can undo or finish it.

    updater.py run <repo>                    check the display, update, repair
    updater.py install <repo> [--no-start]   install the services and this script
"""

import contextlib
import fcntl
import hashlib
import json
import os
import pwd
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

DISPLAY = "led-matrix.service"
UPDATER = "led-matrix-updater.service"
TIMER = "led-matrix-updater.timer"
PLACEHOLDER = "/home/ryn/LED_MATRIX-Project"
DEFAULT_URL = "https://github.com/RynAgain/LED_MATRIX-Project.git"

VAR = Path("/var/lib/led-matrix")
RUN = Path("/run/led-matrix")
LIB = Path("/usr/local/lib/led-matrix")
BIN = Path("/usr/local/bin")
UNITS = Path("/etc/systemd/system")
SUDOERS = Path("/etc/sudoers.d/led-matrix-updater")
BOOT_DIRS = (Path("/boot/firmware"), Path("/boot"))
PI_MODEL = Path("/proc/device-tree/model")

STEADY_SECONDS = 60      # how long a version must keep drawing to count as good
START_LIMIT = 240        # longest wait for that, including a slow boot
FRAME_LIMIT = 90         # matches WatchdogSec in led-matrix.service
KEEP_GOOD = 3
MAX_INSTALL_TRIES = 3
# Without this git leaves new data in memory, and a power cut corrupts the repo.
FSYNC = ("-c", "core.fsync=all")
IMPORTS = "import PIL, numpy, psutil, pygame, qrcode, requests"


class UpdateError(Exception):
    """This update cannot be applied; the running version was not touched."""


def run(args, timeout=60, **kwargs):
    """Run a command. A missing program or a timeout is a failed result."""
    try:
        return subprocess.run([str(a) for a in args], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout, **kwargs)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(args, 1, b"", str(e).encode())


def text(data):
    return data.decode("utf-8", "replace").strip()


def write_file(path, data, mode=None):
    """Replace a file so a power cut leaves the old or the new one, never half."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if mode:  # the boot partition is FAT, where chmod fails
        os.chmod(tmp, mode)
    os.replace(tmp, path)


def merge(base, mine, theirs):
    """Three-way merge of parsed JSON: my changes win, the rest follows theirs."""
    if mine == base:
        return theirs
    if isinstance(mine, dict) and isinstance(theirs, dict):
        base = base if isinstance(base, dict) else {}
        out = {}
        for key in list(mine) + [k for k in theirs if k not in mine]:
            if key not in mine:
                if key not in base:
                    out[key] = theirs[key]
            elif key not in theirs:
                if key not in base or mine[key] != base[key]:
                    out[key] = mine[key]
            else:
                out[key] = merge(base.get(key), mine[key], theirs[key])
        return out
    if _named(mine) and _named(theirs):
        base = base if _named(base) else []
        merged = merge(*({i["name"]: i for i in part} for part in (base, mine, theirs)))
        return list(merged.values())
    return mine


def _named(value):
    if not isinstance(value, list) or not value:
        return False
    if not all(isinstance(i, dict) and isinstance(i.get("name"), str) for i in value):
        return False
    return len({i["name"] for i in value}) == len(value)


class Updater:
    def __init__(self, repo):
        self.repo = Path(repo)
        self.venv = self.repo / "venv"
        self.venv_next = self.repo / "venv.next"
        self.venv_prev = self.repo / "venv.prev"
        self.state = {"good": [], "bad": [], "pending": None, "gave_up": None,
                      "failed_installs": {}, "error": ""}
        try:
            saved = json.loads((VAR / "state.json").read_text())
            self.state.update({k: v for k, v in saved.items() if k in self.state})
        except (OSError, ValueError, AttributeError):
            pass

    # ----- reporting ----------------------------------------------------------
    def log(self, message):
        print(message, flush=True)
        path = self.repo / "logs" / "updater.log"
        with contextlib.suppress(OSError):
            path.parent.mkdir(exist_ok=True)
            if path.exists() and path.stat().st_size > 1000000:
                os.replace(path, path.with_name("updater.log.old"))
            with open(path, "a") as f:
                f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message))

    def progress(self, message, done=False):
        """Short text the menu's UPDATE screen shows."""
        with contextlib.suppress(OSError):
            write_file(RUN / "progress", json.dumps({"text": message, "done": done}).encode())

    def finish(self, short, message):
        self.log(message)
        self.progress(short, done=True)
        self.write_status(message)

    def write_status(self, message):
        """Put the outcome on the SD card's boot partition, readable on any computer."""
        boot = next((d for d in BOOT_DIRS if os.path.ismount(str(d))), None)
        if boot is None:
            return
        body = "Status: %s\nVersion: %s\nFolder: %s\n" % (
            message, (self.head() or "unknown")[:8], self.repo)
        if self.state["error"]:
            body += "\nLast error:\n%s\n" % self.state["error"]
        path = boot / "led-matrix-status.txt"
        with contextlib.suppress(OSError):
            # Written only on a change, to spare the card.
            if path.exists() and path.read_text(errors="replace").split("\n", 1)[-1] == body:
                return
            stamp = "LED matrix, %s\n" % time.strftime("%Y-%m-%d %H:%M")
            write_file(path, (stamp + body).encode())

    def save(self, **changes):
        self.state.update(changes)
        write_file(VAR / "state.json", json.dumps(self.state, indent=2).encode())

    # ----- git ----------------------------------------------------------------
    def git(self, *args, timeout=60):
        # Root in a user-owned repo: git only trusts safe.directory from a global
        # or system config, so point HOME at one of our own.
        config = VAR / "home" / ".gitconfig"
        if not config.exists():
            write_file(config, b"[safe]\n\tdirectory = *\n")
        env = dict(os.environ, HOME=str(config.parent), GIT_TERMINAL_PROMPT="0")
        env.pop("GIT_CONFIG_GLOBAL", None)
        return run(["git", *FSYNC, "-c", "core.hooksPath=/dev/null", "-c", "gc.autoDetach=false"]
                   + list(args), timeout, cwd=str(self.repo), env=env)

    def commit(self, ref):
        result = self.git("rev-parse", "--verify", "--quiet", ref + "^{commit}")
        return text(result.stdout) if result.returncode == 0 else None

    def head(self):
        return self.commit("HEAD")

    def blob(self, commit, path):
        result = self.git("show", "%s:%s" % (commit, path))
        return result.stdout if commit and result.returncode == 0 else None

    def branch(self):
        try:
            return json.loads((self.repo / "config/config.json").read_text())["github_branch"]
        except (OSError, ValueError, KeyError, TypeError):
            return "main"

    def fetch(self):
        """Return the newest commit on GitHub, or None when it is unreachable."""
        lock = self.repo / ".git" / "index.lock"
        with contextlib.suppress(OSError):
            lock.unlink()
        for branch in dict.fromkeys([self.branch(), "main"]):
            ref = "refs/remotes/origin/" + branch
            for attempt in range(3):
                result = self.git("fetch", "origin", "+refs/heads/%s:%s" % (branch, ref),
                                  timeout=300)
                if result.returncode == 0:
                    return self.commit(ref)
                error = text(result.stderr)
                if "couldn't find remote ref" in error:
                    self.log("Branch %s is not on GitHub" % branch)
                    break
                time.sleep(10)
            else:
                self.log("Fetch failed: " + error[-300:])
                return self.reclone()
        return None

    def reclone(self):
        """Replace a damaged .git, if GitHub is reachable. Local files stay put."""
        url = text(self.git("config", "remote.origin.url").stdout) or DEFAULT_URL
        if run(["git", "ls-remote", url, "HEAD"], cwd="/").returncode != 0:
            return None
        self.log("GitHub is reachable but the local git data is damaged; downloading it again")
        old = self.head()
        fresh = self.repo / ".git.fresh"
        shutil.rmtree(str(fresh), ignore_errors=True)
        result = run(["git", *FSYNC, "clone", "--no-checkout", url, fresh], 1200, cwd="/")
        if result.returncode != 0:
            self.log("Download failed: " + text(result.stderr)[-300:])
            return None
        os.sync()
        broken = self.repo / ".git.broken"
        shutil.rmtree(str(broken), ignore_errors=True)
        os.replace(str(self.repo / ".git"), str(broken))
        os.replace(str(fresh / ".git"), str(self.repo / ".git"))
        shutil.rmtree(str(fresh), ignore_errors=True)
        shutil.rmtree(str(broken), ignore_errors=True)
        target = self.commit("refs/remotes/origin/" + self.branch()) or self.head()
        old = old or next(iter(self.state["good"]), None)
        if old and self.commit(old):
            self.git("reset", "-q", "--mixed", old)
        elif target:
            # The running version is not on GitHub, so its files on disk are the only
            # copy. Commit them, or a bad update would have nothing to go back to.
            self.git("reset", "-q", "--mixed", target)
            self.git("add", "-u", "--", ".", ":!config")
            if self.git("diff", "--cached", "--quiet").returncode:
                self.git("-c", "user.name=updater", "-c", "user.email=updater@localhost",
                         "commit", "-q", "-m", "Running version when git was repaired")
        return target

    # ----- the display --------------------------------------------------------
    def systemctl(self, *args, timeout=60):
        return run(("systemctl",) + args, timeout)

    def show(self):
        out = self.systemctl("show", DISPLAY, "-p", ",".join((
            "ActiveState", "Result", "MainPID", "Job", "NRestarts", "StatusText",
            "ActiveEnterTimestampMonotonic", "WatchdogTimestampMonotonic"))).stdout
        info = dict(line.split("=", 1) for line in text(out).splitlines() if "=" in line)
        for key in ("NRestarts", "ActiveEnterTimestampMonotonic", "WatchdogTimestampMonotonic"):
            info[key] = int(info.get(key) or 0)
        info["up"] = time.monotonic() - info["ActiveEnterTimestampMonotonic"] / 1e6
        info["frame_age"] = time.monotonic() - info["WatchdogTimestampMonotonic"] / 1e6
        return info

    def on_simulator(self, info):
        """The matrix driver is missing, so frames go to an invisible window."""
        if info.get("StatusText") != "simulator":
            return False
        try:
            return b"raspberry" in PI_MODEL.read_bytes().lower()
        except OSError:
            return False

    def problem(self):
        """Watch the display until it proves itself. Returns "" or what is wrong."""
        deadline = time.monotonic() + START_LIMIT
        restarts = None
        while time.monotonic() < deadline:
            info = self.show()
            if restarts is not None and info["NRestarts"] > restarts:
                return "the display crashed while starting"
            restarts = info["NRestarts"]
            if info.get("ActiveState") == "failed":
                return "the display failed to start"
            if info.get("ActiveState") == "active":
                if self.on_simulator(info):
                    return "the matrix driver is missing; run: sudo bash scripts/install.sh"
                first_frame_due = info["up"] - STEADY_SECONDS / 2
                if info["up"] >= STEADY_SECONDS and info["frame_age"] <= first_frame_due:
                    return ""
            time.sleep(2)
        return "the display stopped drawing"

    def running_fine(self):
        info = self.show()
        return (info.get("ActiveState") == "active" and info["up"] > 2 * STEADY_SECONDS
                and info["frame_age"] < FRAME_LIMIT and not self.on_simulator(info))

    def stop(self):
        # Tells a later run that this stop was ours, not the owner's.
        write_file(VAR / "stopped", b"")
        self.systemctl("stop", DISPLAY)

    def start(self):
        self.systemctl("reset-failed", DISPLAY)
        self.systemctl("start", "--no-block", DISPLAY)
        with contextlib.suppress(OSError):
            (VAR / "stopped").unlink()

    def start_and_check(self):
        """One retry, so a single hiccup does not condemn a good version."""
        for _ in range(2):
            self.start()
            problem = self.problem()
            if not problem:
                return ""
            journal = run(["journalctl", "-u", DISPLAY, "-n", "30", "--no-pager", "-o", "cat"])
            self.state["error"] = "%s\n%s" % (problem, text(journal.stdout)[-3000:])
            self.log("Check failed: " + problem)
            self.stop()
        return problem

    def busy(self):
        """True while someone is in the menu or a game (src/updater writes the file)."""
        try:
            return (RUN / "busy").read_text().strip() == self.show().get("MainPID")
        except OSError:
            return False

    # ----- packages -----------------------------------------------------------
    def imports(self, venv, code):
        return run([venv / "bin/python3", "-c", code], 120, cwd="/").returncode == 0

    def build_venv(self, commit, reinstall=False):
        """Install packages into a copy, so the running display is never affected."""
        if not self.venv.is_dir():
            raise UpdateError("venv is missing; run: sudo bash scripts/install.sh")
        for leftover in (self.venv_next, self.venv_prev):
            shutil.rmtree(str(leftover), ignore_errors=True)
        size = sum(f.lstat().st_size for f in self.venv.rglob("*") if not f.is_dir())
        if shutil.disk_usage(str(self.repo)).free < size * 1.5 + 200e6:
            raise UpdateError("not enough free space on the SD card to install packages")
        self.progress("PACKAGES..")
        self.log("Installing packages")
        has_driver = self.imports(self.venv, "import rgbmatrix")
        result = run(["cp", "-a", self.venv, self.venv_next], 1200)
        if result.returncode == 0:
            requirements = VAR / "requirements.txt"
            write_file(requirements, self.blob(commit, "requirements.txt") or b"")
            args = [self.venv_next / "bin/python3", "-m", "pip", "install", "--no-cache-dir",
                    "--disable-pip-version-check", "-q", "-r", requirements]
            result = run(args + ["--force-reinstall"] * reinstall, 1800, cwd="/")
        if result.returncode != 0:
            raise UpdateError("package install failed: " + text(result.stderr)[-500:])
        if not self.imports(self.venv_next, IMPORTS) or (
                has_driver and not self.imports(self.venv_next, "import rgbmatrix")):
            raise UpdateError("the new packages do not load")
        for script in (self.venv_next / "bin").iterdir():
            if script.is_file() and not script.is_symlink():
                data = script.read_bytes()
                if data.startswith(b"#!"):
                    old, new = (str(p).encode() for p in (self.venv_next, self.venv))
                    script.write_bytes(data.replace(old, new))

    def restore_venv(self):
        if self.venv_prev.is_dir():
            if self.venv.is_dir():
                shutil.rmtree(str(self.venv))
            os.replace(str(self.venv_prev), str(self.venv))

    # ----- changing version ---------------------------------------------------
    def snapshot_config(self, commit):
        """Save this device's settings outside the repo before anything is changed."""
        config = self.repo / "config"
        tracked = text(self.git("ls-tree", "-r", "--name-only", commit, "config/").stdout)
        paths = {self.repo / p for p in tracked.splitlines()}
        paths.update(p for p in config.glob("*") if p.suffix in (".json", ".csv"))
        fresh, saved = VAR / "config.new", VAR / "config"
        shutil.rmtree(str(fresh), ignore_errors=True)
        fresh.mkdir(parents=True)
        for path in paths:
            if path.is_file():
                target = fresh / path.relative_to(config)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(str(path), str(target))
        os.sync()
        shutil.rmtree(str(saved), ignore_errors=True)
        os.replace(str(fresh), str(saved))

    def restore_config(self, base=None, new=None):
        """Put the saved settings back, merged with the new version's when given one."""
        saved = VAR / "config"
        for path in saved.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(saved)
            mine = path.read_bytes()
            if new:
                mine = self.merged(mine, self.blob(base, "config/%s" % rel),
                                   self.blob(new, "config/%s" % rel))
            target = self.repo / "config" / rel
            if mine is not None and not (target.is_file() and target.read_bytes() == mine):
                write_file(target, mine)

    @staticmethod
    def merged(mine, base, theirs):
        if mine == base or not mine.strip():
            return theirs
        if theirs is None:
            return mine
        try:
            theirs_json = json.loads(theirs)
        except ValueError:
            return mine
        try:
            mine_json = json.loads(mine)
        except ValueError:
            return theirs
        try:
            base_json = json.loads(base or b"null")
        except ValueError:
            base_json = None
        result = merge(base_json, mine_json, theirs_json)
        return mine if result == mine_json else json.dumps(result, indent=2).encode()

    def checkout(self, commit):
        for repair in (None, "index", "clone"):
            if repair == "index":
                for name in ("index.lock", "index"):
                    with contextlib.suppress(OSError):
                        (self.repo / ".git" / name).unlink()
            elif repair == "clone" and not self.reclone():
                break
            result = self.git("reset", "--hard", commit, timeout=300)
            if result.returncode == 0:
                return
        raise RuntimeError("git reset failed: " + text(result.stderr)[-300:])

    def apply(self, new):
        """Try a version. Keep it if the display proves itself, else go back."""
        if self.waiting(new):
            return
        old = self.head() or new
        requirements = [self.blob(c, "requirements.txt") for c in (old, new)]
        with_venv = requirements[0] != requirements[1]
        if with_venv:
            self.build_venv(new)
            if self.waiting(new):
                return
        self.log("Updating %s -> %s" % (old[:8], new[:8]))
        self.progress("UPDATING...")
        self.snapshot_config(old)
        self.save(pending={"from": old, "to": new, "phase": "switching", "venv": with_venv})
        self.stop()
        self.switch()
        problem = self.start_and_check()
        if problem:
            return self.roll_back(problem)
        self.accept(new)
        self.finish("UPDATED!", "Updated to %s" % new[:8])

    def waiting(self, new):
        if not self.busy() or self.requested():
            return False
        self.finish("WAITING", "Update %s is waiting for the game or menu to close" % new[:8])
        return True

    def switch(self):
        pending = self.state["pending"]
        if pending["venv"]:
            os.replace(str(self.venv), str(self.venv_prev))
            os.replace(str(self.venv_next), str(self.venv))
        self.checkout(pending["to"])
        self.restore_config(pending["from"], pending["to"])
        self.install_files(pending["to"], [DISPLAY])
        self.fix_owner()
        os.sync()
        self.save(pending=dict(pending, phase="testing"))

    def roll_back(self, problem, blame=True):
        """Return to the version before the pending one. Safe to repeat."""
        pending = self.state["pending"]
        old, new = pending["from"], pending["to"]
        self.log("Going back to %s" % old[:8])
        self.progress("GOING BACK")
        bad = self.state["bad"]
        if blame and new != old and new not in bad:
            bad = bad + [new]
        self.save(pending=dict(pending, phase="rolling back"), bad=bad)
        self.stop()
        if pending["venv"]:
            self.restore_venv()
        self.checkout(old)
        self.restore_config()
        self.install_files(old, [DISPLAY])
        self.fix_owner()
        os.sync()
        self.save(pending=None)
        still_broken = self.start_and_check()
        if still_broken:
            # The old version fails too, so the new one is not proven guilty.
            self.save(bad=[b for b in self.state["bad"] if b != new])
            return self.repair(still_broken)
        self.finish("KEPT OLD", "Version %s did not work (%s); running %s"
                    % (new[:8], problem, old[:8]))

    def accept(self, commit):
        good = [commit] + [g for g in self.state["good"] if g != commit]
        self.save(good=good[:KEEP_GOOD], bad=[b for b in self.state["bad"] if b != commit],
                  pending=None, gave_up=None, error="")
        self.git("update-ref", "refs/led-matrix/%s" % commit, commit)
        shutil.rmtree(str(self.venv_prev), ignore_errors=True)
        self.install_files(commit)
        # Only the old updater, which ran as the login user, needed these rights.
        if self.blob(commit, "scripts/updater.py"):
            with contextlib.suppress(OSError):
                SUDOERS.unlink()

    def recover(self):
        """Settle a change that a power cut or a crash interrupted."""
        git_dir = self.repo / ".git"
        if not git_dir.exists() and git_dir.with_name(".git.broken").exists():
            os.replace(str(git_dir.with_name(".git.broken")), str(git_dir))
        pending = self.state["pending"]
        if not pending:
            if not self.venv.is_dir():
                self.restore_venv()
            return False
        self.log("The last run was interrupted while %s" % pending["phase"])
        if pending["phase"] == "testing" and self.head() == pending["to"]:
            problem = self.start_and_check()
            if not problem:
                self.accept(pending["to"])
                return False
            self.roll_back(problem)
        else:
            self.roll_back("interrupted", blame=self.count_failure(pending["to"]))
        return True

    def repair(self, problem):
        """Fix the display without a newer version to go to."""
        current = self.head()
        if not current or (self.state["gave_up"] == current and not self.requested()):
            self.start()
            return self.finish("BROKEN", "The display is not working: " + problem)
        self.log("Repairing: " + problem)
        self.progress("REPAIRING")
        self.snapshot_config(current)
        with_venv = False
        if not self.imports(self.venv, IMPORTS):
            try:
                self.build_venv(current, reinstall=True)
                with_venv = True
            except UpdateError as e:
                self.log(str(e))
        for version in [current] + [g for g in self.state["good"] if g != current]:
            if not self.commit(version):
                continue
            self.log("Trying %s" % version[:8])
            self.save(pending={"from": current, "to": version, "phase": "switching",
                               "venv": with_venv})
            self.stop()
            self.switch()
            with_venv = False
            if not self.start_and_check():
                bad = self.state["bad"]
                error = self.state["error"]
                self.accept(version)
                if version != current:
                    self.save(bad=bad + [current], error=error)
                return self.finish("REPAIRED", "Repaired; running %s" % version[:8])
        self.stop()
        self.checkout(current)
        self.restore_config()
        self.install_files(current, [DISPLAY])
        self.fix_owner()
        self.save(pending=None, gave_up=current)
        self.start()
        self.finish("BROKEN", "The display is not working: " + problem)

    # ----- installed files ----------------------------------------------------
    def install_files(self, commit, units=(DISPLAY, UPDATER, TIMER)):
        """Install this commit's copies. Only files that differ are written."""
        owner = pwd.getpwuid(self.repo.stat().st_uid)
        script = self.blob(commit, "scripts/updater.py")
        if not script:
            # A version from before this updater must not bring the old one back.
            units = (DISPLAY,)
        changed = False
        for unit in units:
            data = self.blob(commit, "services/" + unit)
            if data:
                data = data.replace(b"HOME=/home/ryn\n", b"HOME=%s\n" % owner.pw_dir.encode())
                data = data.replace(PLACEHOLDER.encode(), str(self.repo).encode())
                changed |= self.install_file(UNITS / unit, data, 0o644)
        if changed:
            self.systemctl("daemon-reload")
        if UPDATER not in units:
            return
        find = self.blob(commit, "scripts/led-matrix-find.sh")
        if find:
            self.install_file(BIN / "led-matrix-find", find, 0o755)
        current = LIB / "updater.py"
        if not (current.is_file() and current.read_bytes() == script):
            candidate = LIB / "updater.next.py"
            write_file(candidate, script)
            result = run([sys.executable, candidate, "self-test"])
            if result.returncode != 0:
                self.log("Kept the current updater; the new one fails its self-test")
                return
            if current.is_file():
                write_file(LIB / "updater.prev.py", current.read_bytes())
            os.replace(str(candidate), str(current))
            self.log("Installed updater %s" % hashlib.sha256(script).hexdigest()[:8])

    def install_file(self, path, data, mode):
        if path.is_file() and path.read_bytes() == data:
            return False
        write_file(path, data, mode)
        self.log("Installed %s" % path.name)
        return True

    def fix_owner(self):
        """Hand files root created in the repo back to its owner."""
        owner = self.repo.stat()
        skip = {"venv", "venv.next", "venv.prev", "logs", "downloaded_videos"}
        for folder, dirs, files in os.walk(str(self.repo)):
            if folder == str(self.repo):
                dirs[:] = [d for d in dirs if d not in skip]
            for name in dirs + files:
                path = os.path.join(folder, name)
                with contextlib.suppress(OSError):
                    if os.lstat(path).st_uid != owner.st_uid:
                        os.chown(path, owner.st_uid, owner.st_gid, follow_symlinks=False)

    def install(self, start=True):
        commit = self.head()
        if not commit:
            raise UpdateError("%s is not a working git clone" % self.repo)
        self.install_files(commit)
        self.systemctl("enable", DISPLAY, TIMER)
        if start:
            self.systemctl("reset-failed", DISPLAY)
            self.systemctl("restart", "--no-block", DISPLAY)
            self.systemctl("restart", TIMER)
            self.systemctl("start", "--no-block", UPDATER)

    # ----- one run ------------------------------------------------------------
    def requested(self):
        return (RUN / "update-now").exists()

    def run_once(self):
        self.progress("CHECKING..")
        if self.recover():
            return
        if (VAR / "stopped").exists():
            self.start()
        info = self.show()
        if (info.get("ActiveState") == "inactive" and info.get("Result") == "success"
                and info.get("Job", "0") in ("", "0")):
            return self.finish("STOPPED", "The display was stopped by hand; leaving it alone")

        current = self.head()
        problem = ""
        if not (self.running_fine() and current and current in self.state["good"][:1]
                and not self.state["gave_up"]):
            problem = self.problem()
            if not problem and current:
                self.accept(current)
        if problem:
            self.log("The display is not healthy: " + problem)
        elif current:
            self.install_files(current)

        target = self.fetch()
        self.fix_owner()
        if not target:
            if problem:
                return self.repair(problem)
            return self.finish("NO GITHUB", "Running; GitHub could not be reached")
        if target == current and not problem:
            return self.finish("UP TO DATE", "Running and up to date")
        if target == current:
            return self.repair(problem)
        if target in self.state["bad"] and not self.requested():
            if problem:
                return self.repair(problem)
            return self.finish("KEPT OLD", "Running; skipping %s because it did not work"
                               % target[:8])
        try:
            self.apply(target)
        except UpdateError as e:
            self.install_failed(target, str(e), problem)

    def count_failure(self, target):
        """True once this version has failed to install too often to try again."""
        tries = self.state["failed_installs"].get(target, 0) + 1
        self.save(failed_installs={target: tries})
        return tries >= MAX_INSTALL_TRIES

    def install_failed(self, target, error, problem):
        bad = self.state["bad"]
        if self.count_failure(target) and target not in bad:
            bad = bad + [target]
        self.save(bad=bad, error=error)
        shutil.rmtree(str(self.venv_next), ignore_errors=True)
        if problem:
            return self.repair(problem)
        self.finish("NOT UPDATED", "Running; could not update to %s: %s" % (target[:8], error))


def main(argv):
    if argv == ["self-test"]:
        return 0
    if len(argv) < 2 or argv[0] not in ("run", "install"):
        print(__doc__)
        return 2
    if os.geteuid() != 0:
        print("Please run as root (sudo)")
        return 2
    RUN.mkdir(parents=True, exist_ok=True)
    VAR.mkdir(parents=True, exist_ok=True)
    VAR.chmod(0o700)  # the settings snapshot holds the Wi-Fi password
    updater = Updater(os.path.realpath(argv[1]))
    if argv[0] == "install":
        try:
            updater.install(start="--no-start" not in argv)
        except UpdateError as e:
            print("ERROR: %s" % e)
            return 1
        return 0
    with open(str(RUN / "lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("Another update is running")
            return 0
        try:
            updater.run_once()
        except Exception:
            updater.state["error"] = traceback.format_exc()
            updater.start()
            updater.finish("ERROR", "The updater crashed")
            return 1
        finally:
            with contextlib.suppress(OSError):
                (RUN / "update-now").unlink()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
