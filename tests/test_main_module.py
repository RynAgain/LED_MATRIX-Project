"""main.py run as a script and imported as src.main must be one module."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CHECK = """
import logging, runpy, sys
def check(**kwargs):
    from src.main import _last_frame_ts
    assert _last_frame_ts is sys.modules["__main__"]._last_frame_ts
    print("SAME")
    raise SystemExit
logging.basicConfig = check
runpy.run_path("src/main.py", run_name="__main__")
"""


def test_the_running_program_shares_its_heartbeat_with_importers():
    result = subprocess.run([sys.executable, "-c", CHECK], cwd=ROOT,
                            env={"PYTHONPATH": str(ROOT)}, capture_output=True, text=True)
    assert result.stdout.strip().endswith("SAME"), result.stderr
