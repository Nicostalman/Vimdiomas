"""The app's name over the landing and main menus."""

import re
from pathlib import Path

import pytest
from textual.color import Color

from vimdiomas import tui
from vimdiomas.config import Config, LanguageConfig
from vimdiomas.tui.app import VimdiomasApp
from vimdiomas.languages import LANGUAGES
from vimdiomas.tui.palette import GREEN, GREY
from vimdiomas.tui.screens.banner import (
    BANNER_HEIGHT,
    BANNER_WIDTH,
    Banner,
    banner_text,
)
from vimdiomas.tui.screens.base import MenuLegend
from vimdiomas.tui.screens.main_menu import MainMenuScreen
from vimdiomas.tui.screens.settings import SettingsScreen


@pytest.fixture
def app(tmp_path):
    config = Config(
        user_name="Nico",
        root=tmp_path,
        languages=[LanguageConfig(name="Chinese"), LanguageConfig(name="German")],
    )
    config.tree_root("Chinese").mkdir()
    return VimdiomasApp(config)


def test_every_row_of_the_banner_has_the_same_width():
    rows = banner_text().plain.split("\n")
    assert [len(row) for row in rows] == [BANNER_WIDTH] * BANNER_HEIGHT


async def test_the_banner_is_centered_over_both_menus_but_not_over_settings(app):
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        for _ in range(2):  # the landing menu, then the notebook's
            banner = app.screen.query_one(Banner)
            option_list = app.screen.query_one("OptionList")
            assert banner.region.size == (BANNER_WIDTH, BANNER_HEIGHT)
            assert banner.region.bottom < option_list.region.y
            assert banner.region.center[0] == option_list.region.center[0]
            assert app.focused is option_list
            await app.push_screen(MainMenuScreen("Chinese"))
            await pilot.pause()
        await app.push_screen(SettingsScreen())
        await pilot.pause()
        assert not app.screen.query(Banner)


# The smallest window that holds the banner over a three-option menu.
WIDTH, HEIGHT = 72, 18


@pytest.mark.parametrize(
    "size, shown",
    [
        ((WIDTH, HEIGHT), True),
        ((WIDTH - 1, HEIGHT), False),
        ((WIDTH, HEIGHT - 1), False),
    ],
)
async def test_the_banner_hides_rather_than_crowd_the_menu(app, size, shown):
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.resize_terminal(*size)
        await pilot.pause()
        screen = app.screen
        assert screen.query_one(Banner).display is shown
        # Nothing overflows: the legend, the last row, is inside the frame.
        assert screen.query_one(MenuLegend).region.bottom <= size[1] - 1
        assert screen.query_one("Backpanel").max_scroll_y == 0


async def test_the_frame_and_the_highlight_are_the_banners_colours(app):
    async with app.run_test() as pilot:
        await pilot.pause()
        _, color = app.screen.query_one("Backpanel").styles.border.top
        assert color == Color.parse(GREEN)
        option_list = app.screen.query_one("OptionList")
        highlighted = option_list.get_component_styles("option-list--option-highlighted")
        assert highlighted.background == Color.parse(GREY)


def test_no_colour_is_written_outside_the_palette():
    folder = Path(tui.__file__).parent
    for path in [*folder.rglob("*.py"), *folder.rglob("*.tcss")]:
        if path.name != "palette.py":
            assert not re.findall(r"#[0-9a-fA-F]{6}\b", path.read_text("utf-8")), path


@pytest.mark.parametrize("count", [0, 1, 2, 3, 6])
async def test_the_banner_stays_put_between_the_two_menus(tmp_path, count):
    names = [language.name for language in LANGUAGES][:count]
    assert len(names) == count
    config = Config(
        user_name="Nico",
        root=tmp_path,
        languages=[LanguageConfig(name=name) for name in names],
    )
    app = VimdiomasApp(config)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        menus = [app.screen]
        await app.push_screen(MainMenuScreen("Chinese"))
        await pilot.pause()
        menus.append(app.screen)
        assert menus[0].query_one(Banner).region == menus[1].query_one(Banner).region
        # At the height the longer menu gives it: centered, with no rows to spare.
        longer = max(menus, key=lambda menu: menu.query_one("OptionList").option_count)
        above = longer.query_one(Banner).region.y
        below = 40 - longer.query_one(MenuLegend).region.bottom
        assert abs(above - below) <= 1
