from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Static

from vimdiomas.tui.screens.base import GoesHomeOnGg
from vimdiomas.tui.screens.panels import Backpanel, Panel, PanelScreen


class ReportPanel(GoesHomeOnGg, Panel):
    """A panel of text to read, no taller than the screen: a longer text
    scrolls inside it, with the keys that move a tree."""

    BINDINGS = [
        Binding("j,down", "scroll_down", "Down", show=False),
        Binding("k,up", "scroll_up", "Up", show=False),
        Binding("g", "g", "First line (gg)", show=False),
        Binding("G,end", "scroll_end", "Last line", show=False),
        Binding("home", "scroll_home", "First line", show=False),
        Binding("pagedown", "page_down", "Page down", show=False),
        Binding("pageup", "page_up", "Page up", show=False),
    ]


class PlaceholderScreen(PanelScreen):
    def __init__(self, message: str | Text) -> None:
        # A `str` is the app's own text; a message quoting the user's tree or
        # a tool's output arrives as `literal()`.
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        with Backpanel():
            with ReportPanel():
                yield Static(self.message)
