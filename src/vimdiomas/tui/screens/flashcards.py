"""Mode 4's own screens: which side of the cards to see first, and the cards."""

from typing import Literal

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Center, Vertical
from textual.widgets import OptionList, Static

from vimdiomas.flashcards import Card, Pile
from vimdiomas.languages import LanguageKind
from vimdiomas.tui.screens.base import KeyLegend, literal
from vimdiomas.tui.screens.panels import Backpanel, MenuOption, MenuScreen, PanelScreen

Side = Literal["word", "translation"]

QUESTION_KEYS = [("Enter", "turn the card over")]
ANSWER_KEYS = [("1", "I knew it"), ("2", "I didn't know it")]
DONE_KEYS = [("Enter", "go back")]


def count_text(count: int) -> str:
    return "1 card" if count == 1 else f"{count} cards"


class FlashcardsMenuScreen(MenuScreen):
    """Which side of a file's cards is the question."""

    def __init__(self, cards: list[Card], *, kind: LanguageKind) -> None:
        super().__init__()
        self.cards = cards
        self.kind = kind

    def menu_options(self) -> list[MenuOption]:
        label = self.kind.word_label
        word, word_back, translation_back = label.lower(), "translation", label.lower()
        if self.kind.has_reading:
            reading = self.kind.reading_label.lower()
            word_back = f"{reading} and the translation"
            translation_back = f"{word} and the {reading}"
        return [
            MenuOption(
                f"{label} first", f"See the {word}, recall the {word_back}.", id="word"
            ),
            MenuOption(
                "Translation first",
                f"See the translation, recall the {translation_back}.",
                id="translation",
            ),
        ]

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.app.push_screen(FlashcardScreen(self.cards, first=event.option_id))


class CardFace(Vertical):
    """The card on top of the pile: its question and, once turned over, the
    answer below it. Holds the screen's only focus and its keys."""

    can_focus = True

    BINDINGS = [
        Binding("enter", "screen.enter", "Turn over", show=False),
        Binding("1", "screen.answer(True)", "Known", show=False),
        Binding("2", "screen.answer(False)", "Not known", show=False),
        Binding("tab", "screen.nothing", "Nothing", show=False),
    ]

    def compose(self) -> ComposeResult:
        yield Static(id="card-question")
        yield Static(id="card-answer")


class FlashcardScreen(PanelScreen):
    """Goes through a shuffled pile of `cards` until every one is known.

    With the question on show, Enter is the only key; with the answer on show,
    the numbers are."""

    def __init__(self, cards: list[Card], *, first: Side) -> None:
        super().__init__()
        self.pile = Pile(cards)
        self.first = first
        self.turned = False

    def compose(self) -> ComposeResult:
        with Backpanel():
            with Center():
                yield Static(id="cards-left")
            with Center():
                yield CardFace()
            with Center():
                yield KeyLegend(QUESTION_KEYS)

    def on_mount(self) -> None:
        super().on_mount()
        self._show_card()

    def _show_card(self) -> None:
        card = self.pile.top
        question, answer = self.query_one("#card-question"), self.query_one("#card-answer")
        left, legend = self.query_one("#cards-left"), self.query_one(KeyLegend)
        if card is None:
            left.update("")
            question.update("You knew every card.")
            answer.update("")
            legend.show_keys(DONE_KEYS)
            return
        left.update(f"{count_text(len(self.pile))} left")
        if self.first == "word":
            front, back = card.word, [card.reading, card.translation]
        else:
            front, back = card.translation, [card.word, card.reading]
        question.update(literal(front))
        text = literal("\n".join(filter(None, back)) if self.turned else "")
        if self.turned and card.note:
            # Always with the answer: a note can give the word away.
            text.append(f"\n{card.note}", style="italic dim")
        answer.update(text)
        legend.show_keys(ANSWER_KEYS if self.turned else QUESTION_KEYS)

    def action_enter(self) -> None:
        if self.pile.top is None:
            self.app.pop_screen()
        elif not self.turned:
            self.turned = True
            self._show_card()

    def action_answer(self, known: bool) -> None:
        if not self.turned:
            return
        if known:
            self.pile.known()
        else:
            self.pile.not_known()
        self.turned = False
        self._show_card()

    def action_nothing(self) -> None:
        pass
