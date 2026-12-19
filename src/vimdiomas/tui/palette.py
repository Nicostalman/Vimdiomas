"""Every colour of the interface, and the base of the apps that use them.

A colour is changed here and nowhere else: the stylesheet (`app.tcss`) and the
screens only name them. Textual derives the rest (panel backgrounds, muted
text) from the theme below.
"""

from pathlib import Path

from textual.app import App
from textual.theme import Theme

GREEN = "#27ae60"
GREEN_SHADOW = "#14582f"
GREY = "#c0c0c0"
GREY_SHADOW = "#666666"
BLACK = "#121212"
WHITE = "#e0e0e0"
AZURE = "#0178d4"
RED = "#ff0000"
SKY_BLUE = "#5bc8fa"
CRIMSON = "#ba3c5b"
ORANGE = "#ffa62b"
YELLOW = "#ffe600"

# What each one is for.
ACCENT = GREEN  # frames, the keys of a legend, the current mode
WARNING = GREEN  # warnings, and the prompt to choose a category
ERROR = CRIMSON
OK = GREEN  # the wizard's checks
FAILED = RED
HIGHLIGHT = GREY  # the row the cursor is on
HIGHLIGHT_TEXT = BLACK
HELD = ORANGE  # the category being moved in mode 1
FIELD = AZURE  # the field being written in
MODE_PDF = RED
MODE_MD = SKY_BLUE
MODE_FLASHCARDS = YELLOW
KNOWN = GREEN  # a flashcard's answers
NOT_KNOWN = RED
CARD_TEXT = WHITE
CARD_NOTE = GREY

THEME = Theme(
    name="vimdiomas",
    primary=FIELD,
    accent=ACCENT,
    warning=WARNING,
    error=ERROR,
    success=OK,
    foreground=WHITE,
    background=BLACK,
    variables={
        "block-cursor-background": HIGHLIGHT,
        "block-cursor-foreground": HIGHLIGHT_TEXT,
        # Faint (30%) where the focus is elsewhere.
        "block-cursor-blurred-background": f"{HIGHLIGHT}4d",
    },
)

# Names for `app.tcss` that Textual doesn't have.
EXTRA_VARIABLES = {
    "held": HELD,
    "mode-pdf": MODE_PDF,
    "mode-md": MODE_MD,
    "mode-flashcards": MODE_FLASHCARDS,
}


class ThemedApp[ReturnType](App[ReturnType]):
    """An app with Vimdiomas's stylesheet and colours: the notebook and the
    installation wizard."""

    CSS_PATH = Path(__file__).parent / "app.tcss"

    def __init__(self) -> None:
        super().__init__()
        self.register_theme(THEME)
        self.theme = THEME.name

    def get_theme_variable_defaults(self) -> dict[str, str]:
        return EXTRA_VARIABLES
