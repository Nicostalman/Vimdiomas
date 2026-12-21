"""The navigation contract, checked on every real screen at once.

`test_tui_panels.py` proves the backpanel/panel/content model on host
screens; this file proves each real screen still honours it, so a screen
that overrides a binding (or forgets `super().on_mount()`) breaks here, by
name. A screen added to the app belongs in one of the lists below.

Behaviour that only one screen has (Entry's form, Browse's two panels,
Tree's modes) stays in that screen's own test file.
"""

import pytest
from textual.widgets import Input, OptionList

from vimdiomas.config import Config, LanguageConfig, NotebookConfig
from vimdiomas.flashcards import Card
from vimdiomas.languages import CHARACTER_PHONETIC
from vimdiomas.tui.app import VimdiomasApp
from vimdiomas.tui.screens.browse import BrowseScreen
from vimdiomas.tui.screens.flashcards import CardFace, FlashcardScreen, FlashcardsMenuScreen
from vimdiomas.tui.screens.landing import LandingMenuScreen
from vimdiomas.tui.screens.main_menu import MainMenuScreen
from vimdiomas.tui.screens.panels import Backpanel, Panel
from vimdiomas.tui.screens.placeholder import PlaceholderScreen
from vimdiomas.tui.screens.settings import (
    AddLanguageScreen,
    InputMethodLanguagesScreen,
    RemoveLanguageScreen,
    SettingsScreen,
)
from vimdiomas.tui.screens.tree import TreeScreen


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setattr("vimdiomas.config.CONFIG_PATH", tmp_path / "config.toml")
    config = Config(
        user_name="Nico",
        root=tmp_path,
        languages=[LanguageConfig(name="Chinese"), LanguageConfig(name="German")],
    )
    vocab = config.tree_root("Chinese") / "Vocabulary"
    vocab.mkdir(parents=True)
    (vocab / "Food.md").write_text("# Food\n\n## Meat\n\n牛肉\tniu2rou4\tbeef\n", encoding="utf-8")
    (vocab / "Food.pdf").write_bytes(b"%PDF-fake")
    (vocab / "Numbers.md").write_text("# Numbers\n\n一\tyi1\tone\n", encoding="utf-8")
    return config


def _notebook(config):
    return NotebookConfig(
        tree_root=config.tree_root("Chinese"), language="Chinese", kind=CHARACTER_PHONETIC
    )


CARDS = [Card("牛肉", "niúròu", "beef"), Card("一", "yī", "one")]


# Every menu but the landing one, which is the app's first screen.
MENUS = {
    "main menu": lambda config: MainMenuScreen("Chinese"),
    "settings": lambda config: SettingsScreen(),
    "add language": lambda config: AddLanguageScreen(),
    "remove language": lambda config: RemoveLanguageScreen(),
    "input method languages": lambda config: InputMethodLanguagesScreen(),
    "flashcards menu": lambda config: FlashcardsMenuScreen(CARDS, kind=CHARACTER_PHONETIC),
}

# The screens with panels, and the id of the widget each one opens on.
PANEL_SCREENS = {
    "tree, mode 1": (lambda config: TreeScreen(_notebook(config)), "entry-tree"),
    "tree, mode 2": (lambda config: TreeScreen(_notebook(config)), "inspect-tree"),
    "tree, mode 3": (lambda config: TreeScreen(_notebook(config)), "inspect-tree"),
    "tree, mode 4": (lambda config: TreeScreen(_notebook(config)), "inspect-tree"),
    "browse": (
        lambda config: BrowseScreen(config.tree_root("Chinese"), kind=CHARACTER_PHONETIC),
        "query",
    ),
}

TREE_SCREENS = ["tree, mode 1", "tree, mode 2", "tree, mode 3", "tree, mode 4"]


async def _open(pilot, screen):
    """Push `screen` over the landing menu and let it land its focus."""
    await pilot.pause()
    await pilot.app.push_screen(screen)
    await pilot.pause()
    assert pilot.app.screen is screen


async def _open_panels(pilot, config, name):
    """Open a panel screen, in the mode its name says; returns its content."""
    factory, content_id = PANEL_SCREENS[name]
    await _open(pilot, factory(config))
    if name in TREE_SCREENS:
        await pilot.press(name[-1])
        await pilot.pause()
    return pilot.app.screen.query_one(f"#{content_id}")


# -- menus -------------------------------------------------------------------


async def _open_menu(pilot, config, name):
    if name == "landing":
        await pilot.pause()
    else:
        await _open(pilot, MENUS[name](config))
    return pilot.app.screen.query_one(OptionList)


@pytest.mark.parametrize("name", ["landing", *MENUS])
async def test_a_menu_opens_on_its_list_and_jk_move_the_highlight(config, name):
    async with VimdiomasApp(config).run_test() as pilot:
        option_list = await _open_menu(pilot, config, name)
        assert pilot.app.focused is option_list
        assert option_list.highlighted == 0

        await pilot.press("j")
        await pilot.pause()
        assert option_list.highlighted == 1
        await pilot.press("k")
        await pilot.pause()
        assert option_list.highlighted == 0


@pytest.mark.parametrize("name", ["landing", *MENUS])
async def test_escape_tab_and_shift_hjkl_leave_a_menu_on_its_list(config, name):
    # A menu has nothing to climb to, unlike a screen with panels.
    async with VimdiomasApp(config).run_test() as pilot:
        option_list = await _open_menu(pilot, config, name)

        for key in ("escape", "tab", "H", "J", "K", "L"):
            await pilot.press(key)
            await pilot.pause()
            assert pilot.app.focused is option_list, key


@pytest.mark.parametrize("name", list(MENUS))
async def test_q_on_a_menu_goes_back(config, name):
    async with VimdiomasApp(config).run_test() as pilot:
        await _open_menu(pilot, config, name)

        await pilot.press("q")
        await pilot.pause()
        assert isinstance(pilot.app.screen, LandingMenuScreen)


async def test_a_flashcard_keeps_the_focus_and_q_goes_back(config):
    """Like a menu, it has nothing to climb to."""
    async with VimdiomasApp(config).run_test() as pilot:
        await _open(pilot, FlashcardScreen(CARDS, first="word"))
        card = pilot.app.screen.query_one(CardFace)
        assert pilot.app.focused is card
        for key in ("escape", "tab", "H", "J", "K", "L"):
            await pilot.press(key)
            await pilot.pause()
            assert pilot.app.focused is card, key

        await pilot.press("q")
        await pilot.pause()
        assert isinstance(pilot.app.screen, LandingMenuScreen)


async def test_a_long_report_scrolls_with_the_keys_of_a_tree_and_q_goes_back(config):
    """What a Compile did, say. Nothing in it takes the focus but its panel."""
    lines = [f"line {number} {'long ' * 30}" for number in range(60)]
    async with VimdiomasApp(config).run_test(size=(80, 24)) as pilot:
        await _open(pilot, PlaceholderScreen("\n".join(lines)))
        panel = pilot.app.screen.query_one(Panel)
        assert pilot.app.focused is panel
        # All of it is within reach: no line goes on past the right edge.
        assert panel.region.right <= 80 and panel.max_scroll_x == 0
        assert panel.max_scroll_y > 60

        async def _after(*keys):
            await pilot.press(*keys)
            await pilot.pause(0.3)  # the scroll is animated
            return panel.scroll_y

        assert await _after("j") == 1
        assert await _after("down") == 2
        assert await _after("k", "up") == 0
        assert await _after("pagedown") > 10
        assert await _after("G") == panel.max_scroll_y
        assert await _after("g", "k", "g") == panel.max_scroll_y - 1
        assert await _after("g") == 0

        await pilot.press("q")
        await pilot.pause()
        assert isinstance(pilot.app.screen, LandingMenuScreen)


# -- screens with panels -----------------------------------------------------


@pytest.mark.parametrize("name", list(PANEL_SCREENS))
async def test_escape_climbs_content_panel_backpanel_and_enter_comes_back(config, name):
    async with VimdiomasApp(config).run_test() as pilot:
        content = await _open_panels(pilot, config, name)
        assert pilot.app.focused is content

        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(pilot.app.focused, Panel)

        await pilot.press("escape")
        await pilot.pause()
        backpanel = pilot.app.screen.query_one(Backpanel)
        assert pilot.app.focused is backpanel

        await pilot.press("escape")
        await pilot.pause()
        assert pilot.app.focused is backpanel

        await pilot.press("enter")
        await pilot.pause()
        assert pilot.app.focused is content


@pytest.mark.parametrize("name", list(PANEL_SCREENS))
async def test_q_from_a_panel_goes_back(config, name):
    async with VimdiomasApp(config).run_test() as pilot:
        await _open_panels(pilot, config, name)
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(pilot.app.focused, Panel)

        await pilot.press("q")
        await pilot.pause()
        assert isinstance(pilot.app.screen, LandingMenuScreen)


@pytest.mark.parametrize("name", TREE_SCREENS)
async def test_jk_move_a_tree_and_shift_moves_neither_it_nor_the_focus(config, name):
    async with VimdiomasApp(config).run_test() as pilot:
        tree = await _open_panels(pilot, config, name)
        assert pilot.app.focused is tree
        line = tree.cursor_line

        await pilot.press("j")
        await pilot.pause()
        assert tree.cursor_line == line + 1
        await pilot.press("k")
        await pilot.pause()
        assert tree.cursor_line == line

        for key in ("shift+left", "shift+right", "shift+up", "shift+down", "H", "J", "K", "L"):
            await pilot.press(key)
            await pilot.pause()
            assert pilot.app.focused is tree, key
            assert tree.cursor_line == line, key


@pytest.mark.parametrize("name", TREE_SCREENS)
async def test_G_goes_to_the_last_line_of_a_tree_and_gg_to_the_first(config, name):
    async with VimdiomasApp(config).run_test() as pilot:
        tree = await _open_panels(pilot, config, name)
        await pilot.press("G")
        await pilot.pause()
        assert tree.cursor_line == tree.last_line > 1

        # One g, or two with another key between them, is not gg.
        await pilot.press("g", "k", "g")
        await pilot.pause()
        assert tree.cursor_line == tree.last_line - 1
        await pilot.press("g")
        await pilot.pause()
        assert tree.cursor_line == 0

        # The next gg starts over.
        await pilot.press("G", "g")
        await pilot.pause()
        assert tree.cursor_line == tree.last_line


async def test_browse_opens_on_a_text_field_that_takes_q(config):
    """Browse is the one panel screen that opens on an `Input`: there, q is
    a letter, not Back."""
    async with VimdiomasApp(config).run_test() as pilot:
        await _open(pilot, PANEL_SCREENS["browse"][0](config))
        query = pilot.app.focused
        assert isinstance(query, Input)

        await pilot.press("q")
        await pilot.pause()
        assert query.value == "q"
        assert isinstance(pilot.app.screen, BrowseScreen)
