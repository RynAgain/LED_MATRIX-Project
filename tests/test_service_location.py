"""The services find the repo wherever it lives, and updates can reinstall them."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDER = "/home/ryn/LED_MATRIX-Project"
UNITS = {"led-matrix.service": "start.sh", "led-matrix-updater.service": "updater.py"}

pytestmark = pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="needs bash")


def _repo(path):
    for rel in ("src/main.py", "services/led-matrix.service"):
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text("")
    (path / ".git").mkdir()
    (path / "scripts").mkdir()
    for name in UNITS.values():
        (path / "scripts" / name).write_text(
            'print("RAN", __file__)\n' if name.endswith(".py") else 'echo "RAN $0"\n')
    return path


@pytest.fixture
def env(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "timeout"
    stub.write_text('#!/bin/bash\nshift\nexec "$@"\n')
    stub.chmod(0o755)
    return {**os.environ, "PATH": "%s:%s" % (bin_dir, os.environ["PATH"])}


def _start(unit, saved, search, env, lib="/missing"):
    """Run a unit's ExecStart the way systemd does ($$ is a literal $)."""
    text = (ROOT / "services" / unit).read_text()
    script = re.search(r"^ExecStart=/bin/bash -c '(.*)'$", text, re.M).group(1)
    script = script.replace("$$", "$").replace(PLACEHOLDER, str(saved)).replace(
        "/usr/local/lib/led-matrix", str(lib)).replace(
        "/usr/local/bin/led-matrix-find",
        'bash "%s" "%s"' % (ROOT / "scripts/led-matrix-find.sh", search))
    return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)


@pytest.mark.parametrize("unit", UNITS)
def test_saved_location_is_used_without_searching(unit, tmp_path, env):
    repo = _repo(tmp_path / "disk" / "matrix")
    result = _start(unit, repo, tmp_path / "missing", env)
    assert "RAN %s/scripts/%s" % (repo, UNITS[unit]) in result.stdout
    assert "led-matrix-find" not in result.stderr


@pytest.mark.parametrize("unit", UNITS)
def test_moved_and_renamed_repo_is_found(unit, tmp_path, env):
    repo = _repo(tmp_path / "disk" / "some where" / "deep" / "renamed")
    result = _start(unit, tmp_path / "old", tmp_path / "disk", env)
    assert "RAN %s/scripts/%s" % (repo, UNITS[unit]) in result.stdout


@pytest.mark.parametrize("count", [0, 2])
def test_missing_or_duplicate_repo_is_a_clear_error(count, tmp_path, env):
    (tmp_path / "disk").mkdir()
    for i in range(count):
        _repo(tmp_path / "disk" / str(i))
    result = _start("led-matrix.service", tmp_path / "old", tmp_path / "disk", env)
    assert result.returncode == 1 and "RAN" not in result.stdout
    assert "found %d" % count in result.stderr


def test_previous_updater_takes_over_when_the_installed_one_fails(tmp_path, env):
    repo = _repo(tmp_path / "matrix")
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "updater.py").write_text("raise SystemExit(1)")
    (lib / "updater.prev.py").write_text("import sys; print('PREV', *sys.argv[1:])")
    result = _start("led-matrix-updater.service", repo, tmp_path, env, lib)
    assert result.stdout == "PREV run %s\n" % repo
    (lib / "updater.py").write_text("print('CURRENT')")
    assert _start("led-matrix-updater.service", repo, tmp_path, env, lib).stdout == "CURRENT\n"


def test_updater_can_execute_the_service_installer():
    """update.sh runs it by path through sudo, so git must carry the exec bit."""
    assert os.access(ROOT / "scripts/install-service-files.sh", os.X_OK)


def test_start_does_not_run_pip_when_dependencies_are_present(tmp_path, env):
    scripts, venv = tmp_path / "scripts", tmp_path / "venv" / "bin"
    scripts.mkdir()
    venv.mkdir(parents=True)
    shutil.copy(ROOT / "scripts/start.sh", scripts)
    shutil.copy(ROOT / "requirements.txt", tmp_path)
    python = venv / "python3"
    python.write_text('#!/bin/bash\necho "PY $*"\n')
    python.chmod(0o755)
    env["GIT_CONFIG_SYSTEM"] = str(tmp_path / "gitconfig")
    result = subprocess.run(["bash", str(scripts / "start.sh")], env=env, capture_output=True, text=True)
    assert "src/main.py" in result.stdout and "-m pip" not in result.stdout
