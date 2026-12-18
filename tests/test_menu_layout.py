"""Menu revamp: icon grid, demo categories, tiny-font lists, paging, slides."""

import pytest
from PIL import Image

from src.feature_registry import LAUNCHABLE_MODULES
from src.input import Button
from src.menu import menu_icons
from src.menu import menu_system as msys
from src.menu.menu_data import (
    DEMO_CATEGORIES,
    MENU_DEMOS_ALL,
    ItemAction,
    Menu,
    MenuItem,
    build_demo_categories_menu,
    build_main_menu,
    build_menu_registry,
    demo_category_members,
)
from src.menu.menu_system import MenuSystem


class FakeMatrix:
    def __init__(self):
        self.images = []

    def SetImage(self, image, *a, **kw):
        self.images.append(image.copy())


def _list(n, label="ITEM"):
    return Menu("big", "BIG", [MenuItem(f"{label}{i}", ItemAction.RESUME_IDLE) for i in range(n)])


def _menu_on(menu, sel=0, fps=0):
    ms = MenuSystem({}, fps=fps)
    ms._stack = [[menu, sel]]
    return ms


class TestDemoCategories:
    def test_every_feature_in_exactly_one_category(self):
        members = demo_category_members()
        flat = [n for names in members.values() for n in names]
        assert sorted(flat) == sorted(LAUNCHABLE_MODULES)
        assert len(flat) == len(set(flat))

    def test_category_lists_only_name_real_features(self):
        for _key, _label, names in DEMO_CATEGORIES:
            assert set(names) <= set(LAUNCHABLE_MODULES)

    def test_playable_games_join_game_demos(self):
        members = demo_category_members(playable={"snake"})
        assert "snake" in members["game_demos"]

    def test_unclaimed_feature_falls_back_to_scenes(self, monkeypatch):
        import src.feature_registry as reg
        monkeypatch.setitem(reg.LAUNCHABLE_MODULES, "brand_new_thing", "src.display.fire")
        assert "brand_new_thing" in demo_category_members()["scenes"]

    def test_categories_menu_order_and_registry(self):
        menu = build_demo_categories_menu()
        labels = [i.label for i in menu.items]
        assert labels == ["CLOCKS", "DATA", "MEDIA", "SCENES", "GAME DEMOS",
                          "SEASONAL", "ALL A-Z", "BACK"]
        reg = build_menu_registry()
        for item in menu.items[:-1]:
            assert item.payload in reg
        assert menu.items[-2].payload == MENU_DEMOS_ALL

    def test_category_menus_sorted_by_label(self):
        reg = build_menu_registry()
        for key, _label, _names in DEMO_CATEGORIES:
            labels = [i.label for i in reg["demos_" + key].items[:-1]]
            assert labels == sorted(labels)


class TestIcons:
    @pytest.mark.parametrize("item", build_main_menu().items, ids=lambda i: i.label)
    def test_icon_draws_inside_its_cell(self, item):
        img = Image.new("RGB", (40, 40))
        assert menu_icons.draw_icon(img, item.icon, 10, 10, tick=7, active=True)
        box = img.getbbox()
        assert box is not None
        assert box[0] >= 10 and box[1] >= 10 and box[2] <= 26 and box[3] <= 26

    @pytest.mark.parametrize("item", build_main_menu().items, ids=lambda i: i.label)
    def test_selected_icon_animates(self, item):
        def frame(tick, active=True):
            img = Image.new("RGB", (16, 16))
            menu_icons.draw_icon(img, item.icon, 0, 0, tick=tick, active=active)
            return img.tobytes()
        assert len({frame(t) for t in range(40)}) > 1
        assert len({frame(t, active=False) for t in range(40)}) == 1

    def test_unknown_icon_reports_false(self):
        assert not menu_icons.draw_icon(Image.new("RGB", (16, 16)), "nope", 0, 0)


class TestGridRender:
    def test_selected_cell_is_ringed(self):
        for sel in range(6):
            ms = _menu_on(build_main_menu(), sel)
            m = FakeMatrix()
            ms._render(m)
            x = msys.GRID_X0 + (sel % 3) * msys.GRID_DX - 2
            y = msys.GRID_Y0 + (sel // 3) * msys.GRID_DY - 2
            assert m.images[-1].getpixel((x + 8, y)) == msys.GRID_RING

    def test_no_version_on_main_menu(self):
        ms = _menu_on(build_main_menu(), 0)
        m = FakeMatrix()
        ms._render(m)
        bottom = m.images[-1].crop((0, msys.GRID_LABEL_Y + 8, 64, 64))
        assert bottom.getbbox() is None


class TestListRender:
    def test_eight_rows_and_scrollbar(self):
        ms = _menu_on(_list(20), 0)
        m = FakeMatrix()
        ms._render(m)
        img = m.images[-1]
        assert msys.VISIBLE_ROWS == 8
        last_row_y = msys.LIST_TOP + 7 * msys.ROW_HEIGHT
        assert img.crop((0, last_row_y, msys.SCROLL_X - 1, last_row_y + 5)).getbbox()
        assert img.getpixel((msys.SCROLL_X, msys.LIST_TOP)) == msys.SCROLL_THUMB
        assert img.getpixel((msys.SCROLL_X + 1, msys.LIST_TOP + 46)) == msys.SCROLL_TRACK

    def test_scrollbar_thumb_reaches_bottom_at_end(self):
        ms = _menu_on(_list(20), 19)
        m = FakeMatrix()
        ms._render(m)
        assert m.images[-1].getpixel((msys.SCROLL_X, msys.LIST_TOP + 46)) == msys.SCROLL_THUMB

    def test_no_scrollbar_when_list_fits(self):
        ms = _menu_on(_list(4), 0)
        m = FakeMatrix()
        ms._render(m)
        strip = m.images[-1].crop((msys.SCROLL_X, msys.LIST_TOP, 64, 64))
        assert strip.getbbox() is None

    def test_long_selected_label_marquees(self):
        menu = Menu("m", "M", [MenuItem("A VERY LONG DEMO NAME HERE", ItemAction.RESUME_IDLE)])
        ms = _menu_on(menu, 0)
        assert ms._animating()
        frames = []
        for tick in (0, msys.MARQUEE_HOLD + 20):
            ms._tick = tick
            m = FakeMatrix()
            ms._render(m)
            frames.append(m.images[-1].tobytes())
        assert frames[0] != frames[1]
        overflow = msys._fonts._tiny_width("A VERY LONG DEMO NAME HERE") - msys.TEXT_W
        ms._tick = msys.MARQUEE_HOLD + overflow + 5
        assert ms._marquee_offset("A VERY LONG DEMO NAME HERE") == overflow

    def test_short_label_does_not_animate(self):
        assert not _menu_on(_list(3), 0)._animating()


class TestListNavigation:
    def test_right_left_jump_a_page_and_clamp(self):
        ms = _menu_on(_list(20), 0)
        ms._navigate(Button.RIGHT, False)
        assert ms._selected == msys.VISIBLE_ROWS
        ms._navigate(Button.RIGHT, False)
        ms._navigate(Button.RIGHT, False)
        assert ms._selected == 19
        ms._navigate(Button.LEFT, False)
        assert ms._selected == 19 - msys.VISIBLE_ROWS
        for _ in range(4):
            ms._navigate(Button.LEFT, False)
        assert ms._selected == 0

    def test_page_jump_skips_disabled_target(self):
        items = [MenuItem(f"I{i}", ItemAction.RESUME_IDLE, enabled=(i != 8)) for i in range(12)]
        ms = _menu_on(Menu("m", "M", items), 0)
        ms._navigate(Button.RIGHT, False)
        assert ms._selected == 9

    def test_press_wraps_but_repeat_stops_at_end(self):
        ms = _menu_on(_list(5), 4)
        ms._navigate(Button.DOWN, True)
        assert ms._selected == 4
        ms._navigate(Button.DOWN, False)
        assert ms._selected == 0

    def test_held_repeat_accelerates(self):
        ms = _menu_on(_list(200), 0)
        positions = []
        for _ in range(3 * msys.ACCEL_AFTER):
            before = ms._selected
            ms._navigate(Button.DOWN, True)
            positions.append(ms._selected - before)
        assert positions[0] == 1
        assert positions[msys.ACCEL_AFTER] == 2
        assert positions[-1] == 4

    def test_fresh_press_resets_acceleration(self):
        ms = _menu_on(_list(200), 0)
        for _ in range(3 * msys.ACCEL_AFTER):
            ms._navigate(Button.DOWN, True)
        ms._navigate(Button.DOWN, False)
        before = ms._selected
        ms._navigate(Button.DOWN, True)
        assert ms._selected - before == 1


class TestSlide:
    def test_push_slides_in_when_animating(self, monkeypatch):
        monkeypatch.setattr(msys.time, "sleep", lambda s: None)
        ms = _menu_on(build_main_menu(), 0, fps=30)
        m = FakeMatrix()
        ms._render(m)
        ms._push(build_menu_registry()["games"])
        ms._render(m)
        assert len(m.images) == 1 + msys.SLIDE_FRAMES
        mid = m.images[1 + msys.SLIDE_FRAMES // 2]
        assert mid.tobytes() not in (m.images[0].tobytes(), m.images[-1].tobytes())

    def test_no_slide_at_fps_zero(self):
        ms = _menu_on(build_main_menu(), 0)
        m = FakeMatrix()
        ms._render(m)
        ms._push(build_menu_registry()["games"])
        ms._render(m)
        assert len(m.images) == 2
