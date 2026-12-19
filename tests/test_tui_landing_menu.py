from dataclasses import replace
from threading import Event

import pytest

from vimdiomas.config import Config, LanguageConfig
from vimdiomas.languages import get_language
from vimdiomas.tui.app import VimdiomasApp
from vimdiomas.tui.screens.landing import LandingMenuScreen, SettingsScreen
from vimdiomas.tui.screens.main_menu import MainMenuScreen
from vimdiomas.tui.screens.placeholder import PlaceholderScreen


@pytest.fixture
def config(tmp_path):
    config = Config(
        user_name="Nico",
        root=tmp_path,
        languages=[LanguageConfig(name="Chinese"), LanguageConfig(name="German")],
    )
    config.tree_root("Chinese").mkdir()
    return config


async def _select(pilot, index):
    option_list = pilot.app.screen.query_one("OptionList")
    option_list.highlighted = index
    await pilot.press("enter")
    await pilot.pause()


async def test_landing_menu_shows_three_items_in_order(config):
    app = VimdiomasApp(config)
    async with app.run_test() as pilot:
        option_list = pilot.app.screen.query_one("OptionList")
        labels = [str(option.prompt) for option in option_list._options]
        assert labels == ["Chinese notebook", "German notebook", "Settings"]


async def test_chinese_notebook_shows_main_menu(config):
    app = VimdiomasApp(config)
    async with app.run_test() as pilot:
        await _select(pilot, 0)
        assert isinstance(pilot.app.screen, MainMenuScreen)


async def test_german_notebook_opens_the_notebook_menu(config):
    app = VimdiomasApp(config)
    async with app.run_test() as pilot:
        await _select(pilot, 1)
        assert isinstance(pilot.app.screen, MainMenuScreen)
        assert pilot.app.screen.language == "German"


async def test_menu_options_come_from_config_languages(tmp_path):
    # Only one language registered — the menu must reflect that, not a
    # hardcoded Chinese/German pair.
    config = Config(
        user_name="Nico", root=tmp_path, languages=[LanguageConfig(name="Chinese")]
    )
    config.tree_root("Chinese").mkdir()

    app = VimdiomasApp(config)
    async with app.run_test() as pilot:
        option_list = pilot.app.screen.query_one("OptionList")
        labels = [str(option.prompt) for option in option_list._options]
        assert labels == ["Chinese notebook", "Settings"]


async def test_q_on_settings_returns_to_landing_menu(config):
    app = VimdiomasApp(config)
    async with app.run_test() as pilot:
        await _select(pilot, 2)
        assert isinstance(pilot.app.screen, SettingsScreen)
        await pilot.press("q")
        await pilot.pause()
        assert isinstance(pilot.app.screen, LandingMenuScreen)


async def test_q_on_landing_menu_exits_the_app(config):
    app = VimdiomasApp(config)
    async with app.run_test() as pilot:
        await pilot.press("q")
        await pilot.pause()
        assert not pilot.app.is_running


# -- The legend -------------------------------------------------


async def _legend_texts(pilot, count):
    from vimdiomas.tui.screens.base import MenuLegend

    legend = pilot.app.screen.query_one(MenuLegend)
    shown = [str(legend.render())]
    for _ in range(count - 1):
        await pilot.press("j")
        await pilot.pause()
        shown.append(str(legend.render()))
    return shown


async def test_landing_legend_describes_each_option_as_it_is_highlighted(config):
    app = VimdiomasApp(config)
    async with app.run_test() as pilot:
        assert await _legend_texts(pilot, 3) == [
            "Add words, explore and compile your Chinese notes.",
            "Add words, explore and compile your German notes.",
            "Input methods, and adding or removing a language.",
        ]


# -- A language that isn't in the registry --------------------


async def test_an_unregistered_language_is_listed_and_opens_the_placeholder(tmp_path):
    """A hand-edited config can name a language the registry doesn't know. It
    is treated as a language that isn't functional yet, never as an error."""
    config = Config(
        user_name="Nico", root=tmp_path, languages=[LanguageConfig(name="Klingon")]
    )

    app = VimdiomasApp(config)
    async with app.run_test() as pilot:
        option_list = pilot.app.screen.query_one("OptionList")
        assert str(option_list._options[0].prompt) == "Klingon notebook"
        assert await _legend_texts(pilot, 1) == ["Not available yet."]
        await _select(pilot, 0)
        assert isinstance(pilot.app.screen, PlaceholderScreen)


async def test_what_a_language_needs_is_loaded_once_the_menu_shows(config, monkeypatch):
    loaded = Event()
    chinese = get_language("Chinese")
    fake = replace(chinese, kind=replace(chinese.kind, preload=loaded.set))
    monkeypatch.setattr(
        "vimdiomas.tui.app.get_language",
        lambda name: fake if name == "Chinese" else get_language(name),
    )
    async with VimdiomasApp(config).run_test() as pilot:
        await pilot.pause()
        assert isinstance(pilot.app.screen, LandingMenuScreen)
        assert loaded.wait(timeout=5)
