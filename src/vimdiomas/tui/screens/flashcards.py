"""Mode 4's own screens: which side of the cards to see first, and the cards."""

from typing import Literal

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Center, Vertical
from textual.events import Resize
from textual.widgets import OptionList, Static

from vimdiomas.card_image import Piece, draw_card
from vimdiomas.flashcards import Card, Pile
from vimdiomas.languages import LanguageKind
from vimdiomas.terminal import cell_pixel_size, supports_kitty_graphics
from vimdiomas.tui.palette import BLACK, CARD_NOTE, CARD_TEXT, KNOWN, NOT_KNOWN, WHITE
from vimdiomas.tui.screens.base import KeyLegend, literal
from vimdiomas.tui.screens.image import TerminalImage
from vimdiomas.tui.screens.panels import Backpanel, MenuOption, MenuScreen, PanelScreen

Side = Literal["word", "translation"]

QUESTION_KEYS = [("Enter", "turn the card over")]
DONE_KEYS = [("Enter", "go back")]
# Not a list of keys like the others: side by side and each in its own colour,
# to be told apart at a glance.
ANSWER_LEGEND = (
    f"[b {WHITE} on {NOT_KNOWN}] j  ✗ [/]  [b {NOT_KNOWN}]I didn't know it[/]    "
    f"[b {BLACK} on {KNOWN}] k  ✓ [/]  [b {KNOWN}]I knew it[/]"
)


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
    answer below it. Holds the screen's only focus and its keys.

    In a terminal that shows images its text is drawn as one, larger than the
    terminal's letters; in any other it is ordinary text."""

    can_focus = True

    BINDINGS = [
        Binding("enter", "screen.enter", "Turn over", show=False),
        Binding("j", "screen.answer(False)", "Not known", show=False),
        Binding("k", "screen.answer(True)", "Known", show=False),
        Binding("tab", "screen.nothing", "Nothing", show=False),
    ]

    def compose(self) -> ComposeResult:
        yield Static(id="card-question")
        yield Static(id="card-answer")
        image = TerminalImage(id="card-image")
        image.display = False
        yield image

    def show(self, pieces: list[Piece], shown: int) -> None:
        """Show the first `shown` pieces of a card, its question being the
        first of them."""
        question, *answer = pieces[:shown]
        self.query_one("#card-question", Static).update(literal(question.text))
        text = literal("")
        for piece in answer:
            style = "italic dim" if piece.style == "note" else ""
            text.append(("\n" if text else "") + piece.text, style=style)
        self.query_one("#card-answer", Static).update(text)
        self._pieces, self._shown = pieces, shown
        self.draw_again()

    def draw_again(self) -> None:
        # After a refresh, which is what puts the card in its place.
        self.call_after_refresh(self._draw)

    def on_resize(self, event: Resize) -> None:
        self.draw_again()

    def clear(self) -> None:
        self.query_one(TerminalImage).clear_image()

    def _set_drawn(self, drawn: bool) -> None:
        self.set_class(drawn, "drawn")
        self.query_one(TerminalImage).display = drawn
        for text in self.query("#card-question, #card-answer"):
            text.display = not drawn

    def _draw(self) -> None:
        # The screen may be gone by now, and its image would stay.
        if not supports_kitty_graphics() or self.app.screen is not self.screen:
            return
        if not self.region:
            return
        if not self.screen.region.contains_region(self.region):
            # An image can't be scrolled or cut by the window's edge.
            self.clear()
            self._set_drawn(False)
            return
        self._set_drawn(True)
        # Not `content_region`, which still has the padding of the text until
        # the next refresh.
        region = self.region.shrink(self.styles.border.spacing)
        cell_width, cell_height = cell_pixel_size()
        try:
            png = draw_card(
                self._pieces,
                shown=self._shown,
                width=region.width * cell_width,
                height=region.height * cell_height,
                row=cell_height,
                colour=CARD_TEXT,
                note_colour=CARD_NOTE,
            )
        except OSError:
            # No font to draw with.
            self.clear()
            self._set_drawn(False)
            return
        self.query_one(TerminalImage).show_image(png, region)


class FlashcardScreen(PanelScreen):
    """Goes through a shuffled pile of `cards` until every one is known.

    With the question on show, Enter is the only key; with the answer on show,
    j and k are."""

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

    def on_resize(self, event: Resize) -> None:
        # The card moves with the window even when its own size is the same.
        self.query_one(CardFace).draw_again()

    def _show_card(self) -> None:
        card = self.pile.top
        face, legend = self.query_one(CardFace), self.query_one(KeyLegend)
        left = self.query_one("#cards-left", Static)
        if card is None:
            left.update("")
            face.show([Piece("You knew every card.")], 1)
            legend.show_keys(DONE_KEYS)
            return
        left.update(f"{count_text(len(self.pile))} left")
        word, translation = Piece(card.word, "word"), Piece(card.translation)
        reading = Piece(card.reading)
        # The note is always with the answer: it can give the word away.
        note = Piece(card.note, "note")
        if self.first == "word":
            pieces = [word, reading, translation, note]
        else:
            pieces = [translation, word, reading, note]
        pieces = [piece for piece in pieces if piece.text]
        face.show(pieces, len(pieces) if self.turned else 1)
        if self.turned:
            legend.update(ANSWER_LEGEND)
        else:
            legend.show_keys(QUESTION_KEYS)

    def _leave(self) -> None:
        # The image is in a layer of its own, over whatever comes next.
        self.query_one(CardFace).clear()
        self.app.pop_screen()

    def action_back_or_quit(self) -> None:
        self._leave()

    def action_enter(self) -> None:
        if self.pile.top is None:
            self._leave()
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
