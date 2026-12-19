"""Mode 4 of the Tree screen, and the screens it opens."""

import pytest

from vimdiomas.config import Config, LanguageConfig
from vimdiomas.flashcards import Card
from vimdiomas.languages import ALPHABETICAL, CHARACTER_PHONETIC
from vimdiomas.tui.app import VimdiomasApp
from vimdiomas.tui.screens.base import KeyLegend
from vimdiomas.tui.screens.flashcards import FlashcardScreen, FlashcardsMenuScreen
from vimdiomas.tui.screens.main_menu import MainMenuScreen
from vimdiomas.tui.screens.tree import TreeScreen

BEEF = Card("牛肉", "niúròu", "beef [b]")


@pytest.fixture
def config(tmp_path):
    config = Config(
        user_name="Nico", root=tmp_path, languages=[LanguageConfig(name="Chinese")]
    )
    root = config.tree_root("Chinese")
    root.mkdir(parents=True)
    (root / "Food.md").write_text(
        "# Food\n\n## Meat\n\n牛肉\tniu2rou4\tbeef\n\n## To eat [grammar]\n\n我吃\two3chi1\tI eat\n",
        encoding="utf-8",
    )
    (root / "Grammar.md").write_text(
        "# Grammar\n\n## To be [grammar]\n\n是\tshi4\tto be\n", encoding="utf-8"
    )
    return config


async def _press(pilot, *keys):
    await pilot.press(*keys)
    await pilot.pause()
    await pilot.pause()


async def _open_mode_4(pilot):
    await pilot.pause()
    await pilot.app.push_screen(MainMenuScreen("Chinese"))
    await pilot.pause()
    await _press(pilot, "enter", "4")
    return pilot.app.screen


async def _open_cards(pilot, cards, first="word"):
    await pilot.pause()
    await pilot.app.push_screen(FlashcardScreen(cards, first=first))
    await pilot.pause()


def _text(pilot, selector):
    return str(pilot.app.screen.query_one(selector).render())


def _keys(pilot):
    return [line.split()[0] for line in _text(pilot, KeyLegend).splitlines()]


async def test_mode_4_counts_the_cards_of_the_file_under_the_cursor(config):
    async with VimdiomasApp(config).run_test() as pilot:
        await _open_mode_4(pilot)
        await _press(pilot, "j")
        assert _text(pilot, "#preview-message") == "1 card"
        await _press(pilot, "j")
        assert _text(pilot, "#preview-message") == "No vocabulary in this file."


async def test_mode_4_changes_no_file_and_has_no_legend(config):
    async with VimdiomasApp(config).run_test() as pilot:
        screen = await _open_mode_4(pilot)
        assert not [w for w in screen.query(KeyLegend) if w.region.width]
        await _press(pilot, "j")
        for key in "drnmu":
            await _press(pilot, key)
            assert pilot.app.screen is screen, key
        assert not pilot.app._notifications

        # They work again in mode 2.
        await _press(pilot, "2", "d")
        assert pilot.app.screen is not screen


async def test_enter_on_a_file_goes_through_the_menu_to_its_cards_and_q_comes_back(config):
    async with VimdiomasApp(config).run_test() as pilot:
        screen = await _open_mode_4(pilot)
        await _press(pilot, "j", "enter")
        assert isinstance(pilot.app.screen, FlashcardsMenuScreen)
        await _press(pilot, "j", "enter")
        assert isinstance(pilot.app.screen, FlashcardScreen)
        assert _text(pilot, "#card-question") == "beef"

        await _press(pilot, "q")
        assert isinstance(pilot.app.screen, FlashcardsMenuScreen)
        await _press(pilot, "q")
        assert pilot.app.screen is screen and screen.mode == "flashcards"


async def test_enter_on_a_file_without_vocabulary_says_so(config):
    async with VimdiomasApp(config).run_test() as pilot:
        await _open_mode_4(pilot)
        await _press(pilot, "j", "j", "enter")
        assert isinstance(pilot.app.screen, TreeScreen)
        assert [n.message for n in pilot.app._notifications] == ["No vocabulary in this file."]


@pytest.mark.parametrize(
    "first, question, answer",
    [("word", "牛肉", "niúròu\nbeef [b]"), ("translation", "beef [b]", "牛肉\nniúròu")],
)
async def test_enter_turns_the_card_over_and_only_then_do_the_numbers_work(
    config, first, question, answer
):
    async with VimdiomasApp(config).run_test() as pilot:
        await _open_cards(pilot, [BEEF], first)
        for key in ("1", "2", "space"):
            await _press(pilot, key)
            assert (_text(pilot, "#card-question"), _text(pilot, "#card-answer")) == (question, "")
            assert _keys(pilot) == ["Enter"]

        # A second Enter does nothing.
        for _ in range(2):
            await _press(pilot, "enter")
            assert _text(pilot, "#card-question") == question
            assert _text(pilot, "#card-answer") == answer
            assert _keys(pilot) == ["1", "2"]


@pytest.mark.parametrize("first", ["word", "translation"])
async def test_the_note_shows_only_with_the_answer_whichever_side_is_first(config, first):
    tomato = Card("番茄", "fānqié", "tomato", "西红柿 [north]")
    async with VimdiomasApp(config).run_test() as pilot:
        await _open_cards(pilot, [tomato], first)
        assert "西红柿" not in _text(pilot, "#card-question") + _text(pilot, "#card-answer")
        await _press(pilot, "enter")
        assert _text(pilot, "#card-answer").splitlines()[-1] == "西红柿 [north]"


async def test_the_cards_come_round_until_all_are_known(config):
    cards = [BEEF, Card("茶", "chá", "tea")]
    async with VimdiomasApp(config).run_test() as pilot:
        await _open_cards(pilot, cards)
        missed = _text(pilot, "#card-question")
        await _press(pilot, "enter", "2")
        assert _text(pilot, "#cards-left") == "2 cards left"
        assert _text(pilot, "#card-question") != missed

        await _press(pilot, "enter", "1")
        assert _text(pilot, "#cards-left") == "1 card left"
        assert _text(pilot, "#card-question") == missed
        assert _text(pilot, "#card-answer") == ""

        await _press(pilot, "enter", "1")
        assert _text(pilot, "#card-question") == "You knew every card."
        screen = pilot.app.screen
        await _press(pilot, "1", "2")
        assert pilot.app.screen is screen
        await _press(pilot, "enter")
        assert pilot.app.screen is not screen


async def test_nothing_moves_when_a_card_is_turned_over(config):
    async with VimdiomasApp(config).run_test() as pilot:
        await _open_cards(pilot, [Card("番茄", "fānqié", "tomato", "a note")])
        widgets = [pilot.app.screen.query_one(s) for s in ("CardFace", "#card-question", KeyLegend)]
        before = [w.region.offset for w in widgets[:2]] + [widgets[2].region.y]
        await _press(pilot, "enter")
        assert [w.region.offset for w in widgets[:2]] + [widgets[2].region.y] == before


@pytest.mark.parametrize(
    "kind, options",
    [
        (
            CHARACTER_PHONETIC,
            [
                ("Hanzi first", "See the hanzi, recall the pinyin and the translation."),
                ("Translation first", "See the translation, recall the hanzi and the pinyin."),
            ],
        ),
        (
            ALPHABETICAL,
            [
                ("Word first", "See the word, recall the translation."),
                ("Translation first", "See the translation, recall the word."),
            ],
        ),
    ],
)
def test_the_menu_names_the_sides_as_the_language_does(kind, options):
    menu = FlashcardsMenuScreen([BEEF], kind=kind)
    assert [(str(o.prompt), o.description) for o in menu.menu_options()] == options
