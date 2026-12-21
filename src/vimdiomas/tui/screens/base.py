import subprocess
from collections.abc import Sequence
from functools import partial
from pathlib import Path
from threading import Lock
from typing import Callable, Literal, TypeVar

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.events import Key, Resize
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static, Tree
from textual.widgets._tree import TreeNode

from vimdiomas.compile import compile_file, failure_message, notebook_path_for
from vimdiomas.languages import LanguageKind
from vimdiomas.platform import open_file
from vimdiomas.store import DirNode, FileNode
from vimdiomas.tui.palette import ACCENT, MODE_FLASHCARDS, MODE_MD, MODE_PDF


def literal(text: str) -> Text:
    """`text` as literal content for a widget: the single route by which
    anything derived from the user's tree — a file or directory name, a
    category, an entry's text, file content, an error message
    quoting any of those — reaches a Textual widget.

    A `str` handed to `Static`, `Tree` or `Option` is parsed as markup, so
    `[/]` in a translation raises and `[b]x.md` draws as a bold `x`. This is a
    Rich `Text` rather than an escaped string because no string escape
    round-trips a backslash: `a\\[b]` and a name ending in `\\` both come out
    with the backslash doubled. A `Text` never reaches a markup parser at all.
    `app.notify` takes only a `str`, so a notification carrying user text
    passes `markup=False` instead.
    """
    return Text(text)


def path_after_rename(path: Path, old_root: Path, new_root: Path) -> Path:
    """Where `path` is once `old_root`, which may be it or a directory above
    it, has been renamed to `new_root`."""
    if path == old_root or old_root in path.parents:
        return new_root / path.relative_to(old_root)
    return path


WARNING_MARKER = "⚠"


def file_leaf_label(file_node: FileNode) -> Text:
    """A file's label in either tree: its stem, plus a dim marker when the
    file holds something the app would not have written.

    The stem goes through `literal()` like every other piece of the user's
    text; the marker is the app's own, appended as a styled run so the two
    never mix. One helper for both trees, so a file is marked in every mode.
    """
    label = literal(file_node.path.stem)
    if file_node.warnings:
        label.append(f" {WARNING_MARKER}", style="dim")
    return label


class VimOptionList(OptionList):
    """An OptionList with j/k aliases for the arrow keys it already binds."""

    BINDINGS = [
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
    ]


TreeDataT = TypeVar("TreeDataT")


def build_dir_tree(
    tree_node: TreeNode[TreeDataT],
    dir_node: DirNode,
    make_dir_data: Callable[[DirNode], TreeDataT],
    on_file: Callable[[TreeNode[TreeDataT], FileNode], None],
) -> None:
    """Recursively add `dir_node`'s directories and files as children of
    `tree_node`, expanding each directory as it's added.

    The Tree screen's two trees walk the same `DirNode`/`FileNode` shape but
    want different node data and different leaves per file (mode 1 adds
    category/uncategorized/new-category leaves under a file; modes 2, 3
    and 4 add the file itself as a leaf) — `make_dir_data` and `on_file` are
    where that per-screen difference lives, so the walk itself is written
    once.
    """
    for child_dir in dir_node.dirs:
        child_node = tree_node.add(
            literal(child_dir.path.name), data=make_dir_data(child_dir), expand=True
        )
        build_dir_tree(child_node, child_dir, make_dir_data, on_file)

    for file_node in dir_node.files:
        on_file(tree_node, file_node)


def autocompile_one(
    app: App,
    source_path: Path,
    notebook_path: Path,
    *,
    kind: LanguageKind,
) -> None:
    """Compile one file, reporting failure back to the UI thread.

    Runs inside a worker thread owned by `app` (not a screen — a switch to
    another screen must not cancel a compile already in flight), so any
    UI-touching call must go through `app.call_from_thread`. `kind` is the
    notebook language's, which the caller already knows.

    The file can be renamed or deleted while this runs: then there is nothing
    to report, and a PDF written after it went is removed.
    """
    try:
        compile_file(source_path, notebook_path, kind=kind)
    except (subprocess.CalledProcessError, OSError) as exc:
        if not source_path.exists():
            return
        app.call_from_thread(
            app.notify,
            f"Compile failed for {source_path.name}: {exc}",
            severity="error",
            markup=False,
        )
        return
    if not source_path.exists():
        notebook_path.unlink(missing_ok=True)


class CompileQueue:
    """Runs autocompiles one at a time, each file once however many changes
    it is waiting with.

    Every change to a file asks for a compile, and one takes about a second:
    two of the same file running at once could finish in either order and
    leave the older PDF, and two of any files would lose each other's stamp
    in the staleness cache. `ask` is called on the event loop, and `run` in
    the thread that does the work; a request already covered by a compile
    that started after it is skipped."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._waiting: set[Path] = set()
        self._running: Path | None = None

    def ask(self, source_path: Path) -> None:
        self._waiting.add(source_path)

    def run(self, source_path: Path, compile_it: Callable[[], None]) -> None:
        with self._lock:
            if source_path not in self._waiting:
                return
            # Running before it stops waiting, so that `unfinished`, on
            # another thread, always finds it in one of the two.
            self._running = source_path
            self._waiting.discard(source_path)
            try:
                compile_it()
            finally:
                self._running = None

    def unfinished(self, path: Path) -> list[Path]:
        """The files at or under `path` waiting to be compiled or compiling.
        Asked for right before `path` is renamed: their compiles look for them
        under the old name, so they are to be asked for again."""
        asked = self._waiting | ({self._running} if self._running else set())
        return sorted(source for source in asked if source.is_relative_to(path))


# One for the whole app: the staleness cache is one file.
_COMPILE_QUEUE = CompileQueue()


def unfinished_autocompiles(path: Path) -> list[Path]:
    return _COMPILE_QUEUE.unfinished(path)


def request_autocompile(
    app: App,
    source_path: Path,
    *,
    kind: LanguageKind,
    then: Callable[[Path], None],
) -> None:
    """Compile `source_path` in the background, and call `then` with it on the
    UI thread when that is over, whether or not it compiled."""

    def _compile() -> None:
        autocompile_one(app, source_path, notebook_path_for(source_path), kind=kind)
        app.call_from_thread(then, source_path)

    _COMPILE_QUEUE.ask(source_path)
    app.run_worker(
        partial(_COMPILE_QUEUE.run, source_path, _compile),
        thread=True,
        exclusive=False,
        group="autocompile",
    )


def open_source_pdf(app: App, source_path: Path, *, kind: LanguageKind) -> None:
    """Open `source_path`'s compiled PDF, compiling it first if it has none.
    Shared by the Tree screen's PDF mode and Browse (both modes) so the two
    can't drift apart. A compile failure notifies and opens nothing."""
    pdf_path = notebook_path_for(source_path)
    if not pdf_path.exists():
        try:
            compile_file(source_path, pdf_path, kind=kind)
        except (subprocess.CalledProcessError, OSError) as exc:
            app.notify(
                f"Compile failed for {source_path.name}:\n{failure_message(exc)}",
                severity="error",
                markup=False,
            )
            return
    open_file(pdf_path)


class GoesHomeOnGg:
    """Mixin for a widget that goes to its first line with `gg`. The widget
    binds `g` to the `g` action itself: Textual reads no bindings here."""

    # Whether the last key was a `g` still waiting for its second one.
    _g_pressed = False

    def on_key(self, event: Key) -> None:
        if event.key != "g":
            self._g_pressed = False

    def action_g(self) -> None:
        if self._g_pressed:
            self.action_scroll_home()
        self._g_pressed = not self._g_pressed


class VimTree(GoesHomeOnGg, Tree[TreeDataT]):
    """The shared aesthetic and vim motion for every tree in the app.

    `Tree` has no default binding for plain left/right (only shift+left/
    right, for parent/ancestor jumps), so h/l — which should do "whatever the
    arrow key already does" per the key-map convention — have nothing to
    alias and are left unbound here.

    Generic over the node data type, the same way `Tree` itself is — a
    subclass declares its own data (`class EntryTree(VimTree[NodeData])`)
    and is free to add whatever tree-building/selection logic is specific to
    it. This base carries only what every tree in the app shares: j/k, gg/G,
    and the bordered/content-sized/no-horizontal-scroll look in `app.tcss`'s
    `VimTree` rule.
    """

    BINDINGS = [
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("G", "scroll_end", "Last line", show=False),
        Binding("g", "g", "First line (gg)", show=False),
    ]


class NoShiftArrowsTree(VimTree[TreeDataT]):
    """`VimTree` with `Tree`'s own shift-arrow defaults (parent/ancestor/
    sibling jumps) overridden to a no-op, for a tree living inside a `Panel`,
    which claims shift-arrows for panel movement instead: shift-arrows must
    mimic the letter panel-move keys (H/L/J/K) exactly, including doing nothing
    on content. Used by `EntryTree` and `InspectTree`, the Tree screen's two.
    """

    BINDINGS = [
        Binding("shift+left", "nothing", "Nothing", show=False),
        Binding("shift+right", "nothing", "Nothing", show=False),
        Binding("shift+up", "nothing", "Nothing", show=False),
        Binding("shift+down", "nothing", "Nothing", show=False),
    ]

    def action_nothing(self) -> None:
        pass


class FooterHint(Static):
    """A muted, single-line reminder of a screen's keybindings.

    One place for every screen's footer hint to share its look
    (`.footer-hint` in `app.tcss`), the same rationale as `VimTree` for tree
    styling.
    """

    def __init__(self, text: str, **kwargs) -> None:
        super().__init__(text, **kwargs)
        self.add_class("footer-hint")


class KeyLegend(FooterHint):
    """A legend of keys: one per line, the key in its own column and what it
    does beside it. `keys` is the app's own text, never the user's."""

    def __init__(self, keys: list[tuple[str, str]], **kwargs) -> None:
        super().__init__(self._text(keys), **kwargs)
        self.add_class("key-legend")

    @staticmethod
    def _text(keys: list[tuple[str, str]]) -> str:
        width = max(len(key) for key, _ in keys)
        return "\n".join(f"[$accent]{key:<{width}}[/]  {action}" for key, action in keys)

    def show_keys(self, keys: list[tuple[str, str]]) -> None:
        """List `keys` instead, for a window whose keys change."""
        self.update(self._text(keys))


# The Tree screen's modes, each with the key that enters it and its colour.
FileMode = Literal["pdf", "md", "flashcards"]
Mode = Literal["vocabulary"] | FileMode
MODES: list[tuple[str, Mode, str, str]] = [
    ("1", "vocabulary", "Vocabulary", ACCENT),
    ("2", "pdf", "PDF", MODE_PDF),
    ("3", "md", "MD", MODE_MD),
    ("4", "flashcards", "Flashcards", MODE_FLASHCARDS),
]


class ModeBar(Static):
    """The line naming a screen's modes and their keys, the current one lit:
    the Tree screen's unless told others, in the shape of `MODES`. In a
    panel too narrow for all of them it goes on to another line, between one
    mode and the next."""

    GAP = "  "

    def __init__(
        self, mode: str, modes: Sequence[tuple[str, str, str, str]] = MODES, **kwargs
    ) -> None:
        super().__init__(**kwargs)
        self._modes = modes
        self.add_class("mode-bar")
        self.mode = mode

    @property
    def mode(self) -> str:
        return self._mode

    @mode.setter
    def mode(self, mode: str) -> None:
        self._mode = mode
        self._show_modes()

    def on_resize(self, event: Resize) -> None:
        self._show_modes()

    def _show_modes(self) -> None:
        available = self.content_size.width
        text, used = "", 0
        for key, name, label, color in self._modes:
            plain = f"{key} {label}"
            if text and available and used + len(self.GAP) + len(plain) > available:
                text, used = text + "\n", 0
            elif text:
                text, used = text + self.GAP, used + len(self.GAP)
            text += f"[b {color}]{plain}[/]" if name == self._mode else plain
            used += len(plain)
        self.update(text)


class MenuLegend(FooterHint):
    """The line under a menu's option list that describes the highlighted
    option. A `FooterHint` for the muted look; the
    `menu-legend` class adds italic, the list's width and a fixed two-line
    height (`app.tcss`). Never focusable — `tab` on a menu has nothing to
    land on but the list.
    """

    can_focus = False

    def __init__(self, text: str = "", **kwargs) -> None:
        super().__init__(text, **kwargs)
        self.add_class("menu-legend")


class ConfirmDialog(ModalScreen[bool]):
    """A modal yes/no prompt. Dismisses with True (confirmed) or False.

    The app's one reusable shape for "are you sure", rather than one invented
    per keypress. Only `y` confirms and `n`/`escape` cancels — `enter` is
    deliberately left unbound so it can never be a way to accidentally confirm
    a destructive action.
    """

    BINDINGS = [
        Binding("y", "confirm", "Yes", show=False),
        Binding("n,escape", "cancel", "No", show=False),
    ]

    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            # Every caller's message names something in the user's tree.
            yield Static(literal(self.message))
            yield Static("y / n", classes="dialog-hint")

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


class PromptDialog(ModalScreen[str | None]):
    """A modal single-field text prompt. Dismisses with the submitted text,
    or None if cancelled (escape).

    The app's one reusable shape for "ask for a name" (`e`/`n`/`m`
    all need one) — a variant of the same dialog family as
    `ConfirmDialog` rather than a one-off per key. Uses a plain `Input`, not
    `vimdiomas.tui.screens.panels.TextField` — this modal has no `Panel` for a
    field to relate to, so the panel-model widgets have nothing to offer it.
    """

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=False),
    ]

    def __init__(self, label: str, initial: str = "") -> None:
        super().__init__()
        self.label = label
        self.initial = initial

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(self.label)
            yield Input(value=self.initial, id="dialog-input")

    def on_mount(self) -> None:
        self.query_one("#dialog-input", Input).focus()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)
