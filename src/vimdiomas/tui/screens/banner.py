"""The app's name in large letters, over the landing and main menus."""

from rich.text import Text
from textual.widgets import Static

from vimdiomas.tui.palette import GREEN, GREEN_SHADOW, GREY, GREY_SHADOW

# figlet's "ANSI Shadow" font, only the letters of the name.
_LETTERS = {
    "v": (
        "██╗   ██╗",
        "██║   ██║",
        "██║   ██║",
        "╚██╗ ██╔╝",
        " ╚████╔╝ ",
        "  ╚═══╝  ",
    ),
    "i": (
        "██╗",
        "██║",
        "██║",
        "██║",
        "██║",
        "╚═╝",
    ),
    "m": (
        "███╗   ███╗",
        "████╗ ████║",
        "██╔████╔██║",
        "██║╚██╔╝██║",
        "██║ ╚═╝ ██║",
        "╚═╝     ╚═╝",
    ),
    "d": (
        "██████╗ ",
        "██╔══██╗",
        "██║  ██║",
        "██║  ██║",
        "██████╔╝",
        "╚═════╝ ",
    ),
    "o": (
        " ██████╗ ",
        "██╔═══██╗",
        "██║   ██║",
        "██║   ██║",
        "╚██████╔╝",
        " ╚═════╝ ",
    ),
    "a": (
        " █████╗ ",
        "██╔══██╗",
        "███████║",
        "██╔══██║",
        "██║  ██║",
        "╚═╝  ╚═╝",
    ),
    "s": (
        "███████╗",
        "██╔════╝",
        "███████╗",
        "╚════██║",
        "███████║",
        "╚══════╝",
    ),
}

# Green and grey, after Vim's logo: (text, face, shadow).
_PARTS = (
    ("vim", GREEN, GREEN_SHADOW),
    ("diomas", GREY, GREY_SHADOW),
)

BANNER_HEIGHT = 6
BANNER_WIDTH = sum(len(_LETTERS[letter][0]) for text, _, _ in _PARTS for letter in text)


def banner_text() -> Text:
    banner = Text(no_wrap=True)
    for row in range(BANNER_HEIGHT):
        if row:
            banner.append("\n")
        for text, face, shadow in _PARTS:
            for char in "".join(_LETTERS[letter][row] for letter in text):
                banner.append(char, face if char == "█" else shadow)
    return banner


class Banner(Static):
    """Decoration only: it never takes focus, and `MenuScreen` hides it in a
    window too small to hold it along with the menu."""

    can_focus = False

    def __init__(self, **kwargs) -> None:
        super().__init__(banner_text(), **kwargs)
