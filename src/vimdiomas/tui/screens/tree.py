"""The Tree screen: one notebook's files, in four modes.

1. Vocabulary: add entries to a category, and work on the categories.
2. PDF: look at the compiled files, and work on the files.
3. MD: look at the markdown files, and work on the files.
4. Flashcards: choose a file to study its vocabulary, on a screen of its own.

What changes a category is mode 1's, and what changes a file or a directory is
modes 2 and 3's. Each side is a view with its own panels, tree and keys
(`EntryView`, `InspectView`); this screen shows one at a time and carries what
one did over to the other.
"""

from pathlib import Path

from textual.app import ComposeResult
from textual.binding import Binding
from textual.widget import Widget
from textual.widgets import Input

from vimdiomas.config import NotebookConfig
from vimdiomas.tui.screens.base import Mode, request_autocompile
from vimdiomas.tui.screens.entry import EntryView
from vimdiomas.tui.screens.inspect import InspectView
from vimdiomas.tui.screens.panels import Backpanel, ClickToggle, PanelScreen


class TreeScreen(PanelScreen):
    """Opens in mode 1 every time: the mode is not remembered."""

    BINDINGS = [
        Binding("1", "set_mode('vocabulary')", "Vocabulary mode", show=False),
        Binding("2", "set_mode('pdf')", "PDF mode", show=False),
        Binding("3", "set_mode('md')", "MD mode", show=False),
        Binding("4", "set_mode('flashcards')", "Flashcards mode", show=False),
    ]

    def __init__(self, config: NotebookConfig) -> None:
        super().__init__()
        self.config = config
        self.mode: Mode = "vocabulary"

    def compose(self) -> ComposeResult:
        with Backpanel():
            yield EntryView(self.config, compile_source=self._compile)
            inspect = InspectView(
                self.config.tree_root, kind=self.config.kind, compile_source=self._compile
            )
            inspect.display = False
            yield inspect

    @property
    def entry(self) -> EntryView:
        return self.query_one(EntryView)

    @property
    def inspect(self) -> InspectView:
        return self.query_one(InspectView)

    @property
    def focus_chain(self) -> list[Widget]:
        """The structure toggle is for the mouse: shift+tab skips it too."""
        return [w for w in super().focus_chain if not isinstance(w, ClickToggle)]

    def action_set_mode(self, mode: Mode) -> None:
        previous, self.mode = self.mode, mode
        if mode == previous:
            return
        if mode == "vocabulary":
            file_path = self.inspect.current_file()
            changed, renames = self.inspect.take_changes()
            self.inspect.deactivate()
            self.inspect.display = False
            self.entry.display = True
            self.entry.activate(
                file_path,
                changed=changed,
                hidden=self.inspect.hidden_paths(),
                renames=renames,
            )
        elif previous == "vocabulary":
            self.entry.display = False
            self.inspect.display = True
            self.inspect.activate(mode, self.entry.current_file())
        else:
            self.inspect.switch_mode(mode)

    def _compile(self, source_path: Path) -> None:
        request_autocompile(
            self.app, source_path, kind=self.config.kind, then=self._on_compiled
        )

    def _on_compiled(self, source_path: Path) -> None:
        if self.is_attached:
            self.inspect.source_compiled(source_path)

    # -- the page of mode 2, which Textual can't paint over -----------------

    def on_screen_suspend(self) -> None:
        self.inspect.take_page_away()

    def on_screen_resume(self) -> None:
        self.inspect.show_page_again()

    def action_back_or_quit(self) -> None:
        # Here, while the widgets are still mounted, rather than in the view's
        # `on_unmount`: Textual unmounts a screen's children first, so by then
        # there is nothing left to clear it with.
        if not isinstance(self.focused, Input):
            self.inspect.deactivate()
        super().action_back_or_quit()
