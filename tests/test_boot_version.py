"""
Tests for the auto-bumping version scheme and the redesigned boot screen.
"""

import random
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from src.version import _describe_to_version
from src.display import boot_screen as bs


class TestAutoBumpVersion:
    def test_commits_since_tag_become_patch(self):
        assert _describe_to_version("v1.1.0-18-g95c876a") == "1.1.18"

    def test_exact_tag_passes_through(self):
        assert _describe_to_version("v1.1.0") == "1.1.0"
        assert _describe_to_version("1.2.3") == "1.2.3"

    def test_patch_base_is_added_not_replaced(self):
        assert _describe_to_version("v2.3.4-100-gdeadbee") == "2.3.104"

    def test_bare_hash_unchanged(self):
        assert _describe_to_version("95c876a") == "95c876a"

    def test_every_commit_bumps(self):
        v1 = _describe_to_version("v1.1.0-18-gaaaaaaa")
        v2 = _describe_to_version("v1.1.0-19-gbbbbbbb")
        assert v1 != v2
        assert v2 == "1.1.19"


class FakePad:
    def __init__(self, connected=True, press_at=None):
        self.connected = connected
        self.press_at = press_at
        self.polls = 0

    def is_connected(self):
        return self.connected

    def poll_events(self):
        self.polls += 1
        if self.press_at is not None and self.polls >= self.press_at:
            from src.input import Button, EventType, InputEvent
            return [InputEvent(Button.A, EventType.PRESSED, 0.0)]
        return []


def _lit(img):
    return sum(1 for px in img.convert("RGB").getdata() if sum(px) > 20)


@pytest.fixture
def particles():
    return bs._make_particles(random.Random(1234))


class TestBootScreenPhases:
    def test_total_is_about_three_seconds(self):
        assert 2.5 <= bs.TOTAL_DURATION <= 3.2

    def test_wipe_runs_along_the_diagonal_in_rgb(self):
        img = Image.new("RGB", (bs.SIZE, bs.SIZE))
        bs._draw_wipe_frame(img, 0.4)
        assert _lit(img) > 200
        colors = {max(range(3), key=lambda c: px[c])
                  for px in img.getdata() if sum(px) > 200}
        assert colors == {0, 1, 2}
        for x in range(0, 50, 7):
            assert img.getpixel((x, 20)) == img.getpixel((20, x))

    def test_particles_cover_the_logo_exactly(self, particles):
        targets = {(p[2], p[3]) for p in particles}
        assert targets == {(x, y) for x, y, _c in bs._logo_pixels()}
        assert len(particles) > 150

    def test_fly_in_converges_on_the_logo(self, particles):
        logo = Image.new("RGB", (bs.SIZE, bs.SIZE))
        bs._draw_logo(logo, particles)
        early = Image.new("RGB", (bs.SIZE, bs.SIZE))
        bs._draw_fly_frame(early, 0.0, particles)
        done = Image.new("RGB", (bs.SIZE, bs.SIZE))
        bs._draw_fly_frame(done, 1.0, particles)
        assert done.tobytes() == logo.tobytes()
        logo_px = {(p[2], p[3]) for p in particles}
        on_logo = sum(1 for x, y in logo_px if sum(early.getpixel((x, y))) > 0)
        assert on_logo < len(logo_px) // 3

    def test_shimmer_brightens_near_band_only(self):
        base = (100, 100, 100)
        assert bs._shimmer(base, 10, 10, 20) == (255, 255, 255)
        assert bs._shimmer(base, 0, 0, 20) == base

    def test_status_line_shows_version_and_pad(self, particles):
        with patch.object(bs, "get_version", return_value="1.1.18"):
            ok = Image.new("RGB", (bs.SIZE, bs.SIZE))
            bs._draw_status_frame(ok, 0.5, particles, pad_ok=True)
            no = Image.new("RGB", (bs.SIZE, bs.SIZE))
            bs._draw_status_frame(no, 0.5, particles, pad_ok=False)
        row = lambda img: img.crop((0, bs.STATUS_Y, bs.SIZE, bs.STATUS_Y + 5))
        assert _lit(row(ok).crop((0, 0, 30, 5))) > 10
        assert bs.PAD_OK_COLOR in row(ok).getdata()
        assert bs.NO_PAD_COLOR in row(no).getdata()
        assert bs.PAD_OK_COLOR not in row(no).getdata()

    def test_ready_bar_pulses(self, particles):
        def bar(progress):
            img = Image.new("RGB", (bs.SIZE, bs.SIZE))
            bs._draw_status_frame(img, progress, particles, pad_ok=True)
            return img.getpixel((bs.CENTER, bs.READY_Y))
        assert len({bar(p / 20) for p in range(7, 20)}) > 2

    def test_render_frame_walks_the_phases(self, particles):
        wipe = bs.render_frame(0.2, particles, True)
        status = bs.render_frame(bs.TOTAL_DURATION - 0.05, particles, True)
        assert _lit(wipe.crop((0, 0, 20, 20))) > 0
        assert _lit(status.crop((0, bs.STATUS_Y, bs.SIZE, bs.SIZE))) > 0

    def test_version_text_truncates_long_hash(self):
        with patch.object(bs, "get_version",
                          return_value="abcdef0123456789"):
            txt = bs._version_text()
        assert len(txt) <= 10
        assert txt.startswith("V")

    def test_show_runs_and_draws(self):
        matrix = MagicMock()
        bs.show(matrix, duration=0.5)
        assert matrix.SetImage.call_count >= 2
        matrix.Clear.assert_called()

    def test_show_survives_matrix_error(self):
        matrix = MagicMock()
        matrix.SetImage.side_effect = RuntimeError("boom")
        bs.show(matrix, duration=0.3)  # must not raise

    def test_any_button_skips(self):
        matrix = MagicMock()
        pad = FakePad(press_at=3)
        bs.show(matrix, duration=10.0, controller=pad)
        assert matrix.SetImage.call_count == 2
        matrix.Clear.assert_called()

    def test_broken_pad_does_not_break_boot(self):
        class Broken:
            def is_connected(self):
                raise RuntimeError("x")

            def poll_events(self):
                raise RuntimeError("y")
        matrix = MagicMock()
        bs.show(matrix, duration=0.2, controller=Broken())
        assert matrix.SetImage.call_count >= 1

    def test_pad_status_follows_controller(self):
        assert bs._pad_connected(FakePad(connected=True))
        assert not bs._pad_connected(FakePad(connected=False))
        assert not bs._pad_connected(None)

    def test_loading_ring_still_available(self):
        import threading
        done = threading.Event()
        done.set()
        bs.show_loading_ring(MagicMock(), lambda: ("A", "B"), done)
