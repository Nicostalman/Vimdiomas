from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Callable, Literal

from rich.style import Style
from rich.text import Text
from textual import on
from textual.actions import SkipAction
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.events import Blur, Focus
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Button, Input, Static, Tree
from textual.widgets._tree import TreeNode

from vimdiomas.compile import notebook_path_for
from vimdiomas.config import NotebookConfig
from vimdiomas.input_method import LatestSwitch, switch_to
from vimdiomas.models import (
    GRAMMAR_MARKER,
    Category,
    Deck,
    Entry,
    Explanation,
    explanation_problem,
)
from vimdiomas.parser import parse
from vimdiomas.pinyin import (
    grammar_syllables,
    is_hanzi,
    is_syllable,
    normalise,
    normalise_grammar,
    syllable_count,
)
from vimdiomas.store import (
    DirNode,
    FileNode,
    SourceReadError,
    read_source,
    validate_name,
    walk,
)
from vimdiomas.tui.screens.base import (
    FooterHint,
    NoShiftArrowsTree,
    PromptDialog,
    autocompile_one,
    build_dir_tree,
    file_leaf_label,
    literal,
)
from vimdiomas.tui.screens.panels import (
    Backpanel,
    ClickToggle,
    ExplanationField,
    Panel,
    PanelScreen,
    SelectField,
    TextField,
)
from vimdiomas.writer import save

NodeKind = Literal["dir", "file", "category", "uncategorized", "new_category"]

VALID_TARGET_KINDS = {"category", "uncategorized", "new_category"}

# `parser.py` reserves the literal heading `## Tags` and nothing else, so a
# category by this exact name would write a heading the parser reads back as
# the file's tag block instead. Matched case-sensitively for
# the same reason: `## tags` parses as an ordinary category and works, so
# refusing it would reject a name that isn't broken.
RESERVED_CATEGORY_NAMES = {"Tags"}

# The new-category type field's options. A grammar category is written with
# `GRAMMAR_MARKER` after its name; a vocabulary one without.
CATEGORY_TYPES = [("vocabulary", "Vocabulary"), ("grammar", "Grammar")]
DEFAULT_CATEGORY_TYPE = "vocabulary"

FIELD_ORDER = [
    "category-name",
    "category-type",
    "explanation",
    "word",
    "reading",
    "translation",
    "note",
]

# The reading (pinyin, for Chinese) is auto-filled from the word and only
# reached with the mouse: it never takes part in tab navigation
# between fields. The exception is a grammar structure, whose reading is the
# one thing left to check after the word (`EntryScreen._visible_field_ids`).
TAB_SKIP_IDS = {"reading"}

FOOTER_HINT = (
    "Enter go in · Esc go out · Shift+H/L switch panel · "
    "Tab next field · Enter on Create: save · "
    "n/m: new dir/new file · o: grab/drop a category"
)


# One for the whole app: the input source is the machine's, not a field's.
_INPUT_SWITCH = LatestSwitch()


class WordInput(TextField):
    """The word field (hanzi, for Chinese): switches the system input source
    on focus/blur.

    Which sources it switches between comes from the config, read off the
    screen's own `NotebookConfig` at focus/blur time rather than captured at
    construction — so a change made in Settings › Input methods takes effect
    without relaunching. An unconfigured language switches
    nothing; see `input_method.switch_to`.

    In effect on macOS and Linux only (input_method.py no-ops elsewhere).

    Switching the input source itself makes the terminal briefly lose and
    regain OS-level focus (observed with `macism`, which simulates the
    input-switching hotkey rather than calling a silent API) — Textual
    reports that round trip as this widget's own Blur/Focus, which would
    otherwise re-trigger the switch and loop forever. `Focus.from_app_focus`
    and `App.app_focus` (both set by Textual before either event reaches a
    widget — see `App._watch_app_focus`) distinguish that OS-level blip from
    a real user-driven focus change and are used to ignore it. They aren't
    enough for a quick round trip: the window can be back, and `app_focus`
    true again, before this widget handles its Blur. The screen has given it
    the focus back by then, so a Blur that finds it still focused is ignored
    too.

    `macism` itself takes 80-300ms per call (it simulates a keypress, not a
    silent API call). Run synchronously, that stalls Textual's event loop —
    every keypress and redraw — for the same span, felt as a stutter right
    when the field gains or loses focus. Both switches run in a worker
    thread instead, owned by `self.app` (not `self`) so a switch started on
    blur still finishes even if leaving the screen right after unmounts this
    widget — see M3's identical `run_worker` ownership call in this same
    module. `LatestSwitch` keeps two of those threads from overlapping.
    """

    def _switch(self, source_id: str) -> None:
        _INPUT_SWITCH.ask(source_id)
        self.app.run_worker(
            partial(_INPUT_SWITCH.run, switch_to), thread=True, group="input-method"
        )

    def _on_focus(self, event: Focus) -> None:
        super()._on_focus(event)
        if not event.from_app_focus:
            self._switch(self.screen.config.input_method)

    def _on_blur(self, event: Blur) -> None:
        super()._on_blur(event)
        if self.app.app_focus and self.screen.focused is not self:
            self._switch(self.screen.config.translation_input_method)


@dataclass
class NodeData:
    kind: NodeKind
    file_path: Path | None = None
    category_name: str | None = None
    # Whether this is a grammar category (`## Name [grammar]`), read from
    # the file when the tree is built. Only ever true on a category leaf.
    grammar: bool = False
    # A directory node's own path, where `m` creates a file. Only ever set
    # on a directory.
    dir_path: Path | None = None


class EntryTree(NoShiftArrowsTree[NodeData]):
    """The entry screen's tree: categories/uncategorized/new-category leaves.

    Keys and aesthetic are inherited from `NoShiftArrowsTree`; this class
    adds the category-selection semantics specific to the entry screen, the
    `n`/`m` keys (handled by the screen, as in Inspect Tree) and grab mode.

    Grab mode: `o` on a category picks it up; `j`/`k` (or the arrows) then
    move it among its file's categories of the same kind — a vocabulary one
    between `(uncategorized)` and the first grammar category, a grammar one
    between the last vocabulary category and `(new category)`, the bounds
    `models.ordered_categories` keeps in the file anyway. `o` again drops it
    where it stands and posts `CategoriesReordered`; `escape`, or focus
    leaving the tree, puts every category back where it was. While a
    category is held the cursor can't leave it, and everything outside its
    file is dimmed.

    A move swaps the label and data of two adjacent leaves rather than
    moving the nodes themselves, which `Tree` has no API for.
    """

    BINDINGS = [
        Binding("o", "toggle_grab", "Grab/drop category", show=False),
        Binding("escape", "cancel_grab", "Cancel move", show=False),
        Binding("n", "screen.new_dir", "New directory", show=False),
        Binding("m", "screen.new_file", "New file", show=False),
    ]

    class CategoriesReordered(Message):
        """A held category was dropped somewhere other than where it was
        picked up. `order` is every category of `file_path`, as the tree now
        lists them."""

        def __init__(self, file_path: Path, order: list[str], moved: str) -> None:
            super().__init__()
            self.file_path = file_path
            self.order = order
            self.moved = moved

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        # The leaf the held category currently stands on, or `None`.
        self._grabbed: TreeNode[NodeData] | None = None
        # The file's children as (label, data) when the category was picked
        # up, for a cancel to put back.
        self._grab_snapshot: list[tuple[Text, NodeData | None]] = []
        # Set only while the tree itself moves the cursor with the held
        # category; any other cursor move is refused during a grab.
        self._moving = False

    @property
    def grabbing(self) -> bool:
        return self._grabbed is not None

    # -- grab mode ----------------------------------------------------------

    def action_toggle_grab(self) -> None:
        if self._grabbed is not None:
            self._drop()
            return
        node = self.cursor_node
        if node is None or node.data is None or node.data.kind != "category":
            self.app.notify("Only a category can be moved.", severity="warning")
            return
        self._grabbed = node
        self._grab_snapshot = [
            (child.label.copy(), child.data) for child in node.parent.children
        ]
        self._set_grab_look(True)

    def action_cancel_grab(self) -> None:
        if self._grabbed is None:
            # Not holding anything: escape goes on to the panel as usual.
            raise SkipAction()
        self._cancel_grab()

    def _cancel_grab(self) -> None:
        node = self._grabbed
        if node is None:
            return
        file_node = node.parent
        held = node.data
        for child, (label, data) in zip(file_node.children, self._grab_snapshot):
            child.set_label(label)
            child.data = data
        home = next(child for child in file_node.children if child.data is held)
        self._end_grab()
        self.move_cursor(home)

    def _drop(self) -> None:
        node = self._grabbed
        file_node = node.parent
        before = [data for _, data in self._grab_snapshot]
        after = [child.data for child in file_node.children]
        self._end_grab()
        if before == after:
            return
        order = [
            data.category_name
            for data in after
            if data is not None and data.kind == "category"
        ]
        self.post_message(
            self.CategoriesReordered(file_node.data.file_path, order, node.data.category_name)
        )

    def _end_grab(self) -> None:
        self._grabbed = None
        self._grab_snapshot = []
        self._set_grab_look(False)

    def _set_grab_look(self, on: bool) -> None:
        self.set_class(on, "grabbing")
        self._invalidate()

    def _shift(self, step: int) -> None:
        node = self._grabbed
        siblings = node.parent.children
        index = siblings.index(node) + step
        if not 0 <= index < len(siblings):
            return
        neighbour = siblings[index]
        data = neighbour.data
        # A category only ever trades places with another of its own kind:
        # anything else is the end of the range it can move in.
        if data is None or data.kind != "category" or data.grammar != node.data.grammar:
            return
        node_label, neighbour_label = node.label.copy(), neighbour.label.copy()
        node.set_label(neighbour_label)
        neighbour.set_label(node_label)
        node.data, neighbour.data = neighbour.data, node.data
        self._grabbed = neighbour
        self._moving = True
        try:
            self.move_cursor(neighbour)
        finally:
            self._moving = False
        # The bold mark moved with the category: redraw both lines.
        self._invalidate()

    def action_cursor_down(self) -> None:
        if self._grabbed is not None:
            self._shift(1)
        else:
            super().action_cursor_down()

    def action_cursor_up(self) -> None:
        if self._grabbed is not None:
            self._shift(-1)
        else:
            super().action_cursor_up()

    def action_select_cursor(self) -> None:
        if self._grabbed is None:
            super().action_select_cursor()

    def _toggle_node(self, node: TreeNode[NodeData]) -> None:
        # Collapsing the held category's file would hide it.
        if self._grabbed is None:
            super()._toggle_node(node)

    def validate_cursor_line(self, value: int) -> int:
        value = super().validate_cursor_line(value)
        # A page key, a jump or a click would leave the held category
        # behind: the cursor stays on it.
        if self._grabbed is not None and not self._moving and self._grabbed.line >= 0:
            return self._grabbed.line
        return value

    def on_blur(self, event: Blur) -> None:
        # Not for the blip of the terminal itself losing focus, only for
        # focus moving elsewhere in the app (see `WordInput`).
        if self._grabbed is not None and self.app.app_focus:
            self._cancel_grab()
            self.app.notify("Move cancelled.", severity="warning")

    def render_label(self, node: TreeNode[NodeData], base_style: Style, style: Style) -> Text:
        label = super().render_label(node, base_style, style)
        grabbed = self._grabbed
        if grabbed is not None:
            file_node = grabbed.parent
            if node is grabbed:
                label.stylize("bold")
            elif node is not file_node and node.parent is not file_node:
                label.stylize("dim")
        return label


def build_tree(tree: EntryTree, dir_node: DirNode) -> None:
    tree.root.data = NodeData(kind="dir", dir_path=dir_node.path)
    build_dir_tree(
        tree.root,
        dir_node,
        lambda child_dir: NodeData(kind="dir", dir_path=child_dir.path),
        _add_file_leaves,
    )
    tree.root.expand()


def category_leaf_label(category_name: str, grammar: bool) -> Text:
    """A category's label in the tree: its name, plus a dim `grammar` marker
    for a grammar category so the two kinds can be told apart."""
    label = literal(category_name)
    if grammar:
        label.append(" · grammar", style="dim")
    return label


def _add_file_leaves(tree_node: TreeNode[NodeData], file_node: FileNode) -> None:
    node = tree_node.add(
        file_leaf_label(file_node),
        data=NodeData(kind="file", file_path=file_node.path),
    )
    node.add_leaf(
        "(uncategorized)",
        data=NodeData(kind="uncategorized", file_path=file_node.path),
    )
    for category_name in file_node.categories:
        grammar = category_name in file_node.grammar_categories
        node.add_leaf(
            category_leaf_label(category_name, grammar),
            data=NodeData(
                kind="category",
                file_path=file_node.path,
                category_name=category_name,
                grammar=grammar,
            ),
        )
    node.add_leaf(
        "(new category)",
        data=NodeData(kind="new_category", file_path=file_node.path),
    )


def _walk_nodes(node: TreeNode[NodeData]):
    """`node` and every node under it, depth first, in the tree's order."""
    yield node
    for child in node.children:
        yield from _walk_nodes(child)


def explanation_paragraphs(text: str) -> list[str]:
    """The explanations the explanation field's `text` holds: one per
    paragraph, a blank line separating two. A single line break inside a
    paragraph is a space, and so is a tab, which would make the line read
    back as an entry row."""
    paragraphs: list[str] = []
    current: list[str] = []
    for line in text.replace("\t", " ").splitlines() + [""]:
        if line.strip():
            current.append(line.strip())
        elif current:
            paragraphs.append(" ".join(current))
            current = []
    return paragraphs


class EntryScreen(PanelScreen):
    BINDINGS = [
        Binding("tab", "next_field", "Next field", show=False),
    ]

    def __init__(self, config: NotebookConfig) -> None:
        super().__init__()
        self.config = config
        self.tree_root = config.tree_root
        self._active_target: NodeData | None = None
        self._dirty_files: set[Path] = set()
        # The last reading guessed from the word; `_is_hand_edit` compares
        # the field against it.
        self._last_guess = ""

    def on_unmount(self) -> None:
        self._autocompile_dirty_files()

    def _autocompile_dirty_files(self) -> None:
        dirty_files = list(self._dirty_files)
        self._dirty_files.clear()
        for source_path in dirty_files:
            notebook_path = notebook_path_for(source_path)
            self.app.run_worker(
                partial(
                    autocompile_one,
                    self.app,
                    source_path,
                    notebook_path,
                    kind=self.config.kind,
                ),
                thread=True,
                exclusive=False,
                group="autocompile",
            )

    def compose(self) -> ComposeResult:
        with Backpanel():
            with Horizontal():
                with Panel(id="tree-panel"):
                    yield EntryTree(f"{self.config.language} notebook", id="entry-tree")
                with Panel(id="entry-form"):
                    yield Static("Choose a category", id="target-warning")
                    yield TextField(placeholder="new category name", id="category-name")
                    yield SelectField(
                        "Type", CATEGORY_TYPES, value=DEFAULT_CATEGORY_TYPE, id="category-type"
                    )
                    yield ExplanationField(placeholder="Explanation", id="explanation")
                    yield ClickToggle("Structure", id="structure")
                    kind = self.config.kind
                    yield WordInput(placeholder=kind.word_label, id="word")
                    if kind.has_reading:
                        yield TextField(placeholder=kind.reading_label, id="reading")
                    yield TextField(placeholder="Translation", id="translation")
                    yield TextField(placeholder="Note", id="note")
                    yield Button("Create", id="create-button")
                    yield FooterHint(FOOTER_HINT, id="footer-hint")

    @property
    def focus_chain(self) -> list[Widget]:
        """The structure toggle is for the mouse: shift+tab skips it too."""
        return [w for w in super().focus_chain if not isinstance(w, ClickToggle)]

    def on_mount(self) -> None:
        super().on_mount()
        tree = self.query_one("#entry-tree", EntryTree)
        build_tree(tree, walk(self.tree_root, kind=self.config.kind))
        self._apply_target_state(None)

    def _rebuild_tree(self, select: Callable[[NodeData], bool] | None = None) -> None:
        """Rebuild the tree from disk, keeping open the files that were open,
        and land on the first node whose data `select` accepts."""
        tree = self.query_one("#entry-tree", EntryTree)
        expanded = {
            node.data.file_path
            for node in _walk_nodes(tree.root)
            if node.data is not None and node.data.kind == "file" and node.is_expanded
        }
        tree.clear()
        build_tree(tree, walk(self.tree_root, kind=self.config.kind))
        target = None
        for node in _walk_nodes(tree.root):
            data = node.data
            if data is None:
                continue
            if data.kind == "file" and data.file_path in expanded:
                node.expand()
            if target is None and select is not None and select(data):
                target = node
        if target is None:
            self._active_target = None
            self._clear_form()
            self._apply_target_state(None)
            return
        ancestor = target.parent
        while ancestor is not None:
            ancestor.expand()
            ancestor = ancestor.parent
        # As in `_select_category_leaf`: a node added this pass has no line
        # until the next render.
        tree.call_after_refresh(tree.move_cursor, target)

    # -- new directory / new file (n / m) -----------------------------------

    def _refuse_name(self, name: str) -> bool:
        """Notify and return `True` if `name` can't be a name in the tree."""
        problem = validate_name(name)
        if problem is None:
            return False
        self.notify(problem, severity="error", markup=False)
        return True

    def _report_os_error(self, what: str, exc: OSError) -> None:
        reason = exc.strerror or str(exc)
        self.notify(f"{what}: {reason}.", severity="error", markup=False)

    def _target_dir_for_new_file(self) -> Path:
        """The directory `m` creates into: the cursor's own directory, or the
        directory of the file the cursor is in or under."""
        node = self.query_one("#entry-tree", EntryTree).cursor_node
        data = node.data if node is not None else None
        if data is None:
            return self.tree_root
        if data.kind == "dir":
            return data.dir_path or self.tree_root
        return data.file_path.parent

    def _refuse_while_grabbing(self) -> bool:
        if self.query_one("#entry-tree", EntryTree).grabbing:
            self.notify("Drop the category first (o).", severity="warning")
            return True
        return False

    def action_new_dir(self) -> None:
        if self._refuse_while_grabbing():
            return

        def _handle(name: str | None) -> None:
            if not name or self._refuse_name(name):
                return
            new_path = self.tree_root / name
            if new_path.exists():
                self.notify(f"{name} already exists.", severity="error", markup=False)
                return
            try:
                new_path.mkdir()
            except OSError as exc:
                self._report_os_error(f"Could not create {name}", exc)
                return
            self._rebuild_tree(lambda data: data.kind == "dir" and data.dir_path == new_path)

        self.app.push_screen(PromptDialog("New directory name:"), _handle)

    def action_new_file(self) -> None:
        if self._refuse_while_grabbing():
            return
        target_dir = self._target_dir_for_new_file()

        def _handle(name: str | None) -> None:
            if not name or self._refuse_name(name):
                return
            new_md = target_dir / f"{name}.md"
            new_pdf = target_dir / f"{name}.pdf"
            if new_md.exists() or new_pdf.exists():
                self.notify(f"{name} already exists.", severity="error", markup=False)
                return
            try:
                new_md.write_text(f"# {name}\n", encoding="utf-8")
            except OSError as exc:
                self._report_os_error(f"Could not create {name}", exc)
                return
            # Compiled on leaving the screen, with every file written here.
            self._dirty_files.add(new_md)
            self._rebuild_tree(lambda data: data.kind == "file" and data.file_path == new_md)

        self.app.push_screen(PromptDialog("New file name:"), _handle)

    # -- moving a category (o) ----------------------------------------------

    @on(EntryTree.CategoriesReordered)
    def _on_categories_reordered(self, event: EntryTree.CategoriesReordered) -> None:
        path = event.file_path

        def _moved(data: NodeData) -> bool:
            return (
                data.kind == "category"
                and data.file_path == path
                and data.category_name == event.moved
            )

        deck = self._read_deck(NodeData(kind="file", file_path=path))
        if deck is None:
            # Nothing written: the tree goes back to what the file says.
            self._rebuild_tree(_moved)
            return
        remaining = list(deck.categories)
        reordered = []
        for name in event.order:
            match = next((c for c in remaining if c.name == name), None)
            if match is not None:
                remaining.remove(match)
                reordered.append(match)
        # Anything the tree didn't list (the file changed since it was
        # read) keeps its place after the rest rather than being lost.
        deck.categories = reordered + remaining
        save(deck, path, kind=self.config.kind)
        self._dirty_files.add(path)
        if remaining:
            self._rebuild_tree(_moved)
        self.notify(f"{event.moved} moved.", markup=False)

    # -- tree selection -----------------------------------------------

    @on(Tree.NodeHighlighted)
    def _on_node_highlighted(self, event: Tree.NodeHighlighted[NodeData]) -> None:
        data = event.node.data
        new_target = data if data is not None and data.kind in VALID_TARGET_KINDS else None

        if new_target != self._active_target:
            self._active_target = new_target
            self._clear_form()
            self._apply_target_state(new_target)

    def _apply_target_state(self, target: NodeData | None) -> None:
        is_valid = target is not None
        is_new_category = bool(target and target.kind == "new_category")
        is_grammar_category = self._is_grammar_target()

        self.query_one("#target-warning", Static).display = not is_valid
        self.query_one("#category-name", Input).display = is_new_category
        category_type_field = self.query_one("#category-type", SelectField)
        category_type_field.display = is_new_category
        category_type_field.disabled = not is_new_category
        for reading in self.query("#reading"):
            reading.display = not is_new_category
            reading.disabled = not is_valid
        # A grammar category takes no notes, and a structure no translation.
        hidden = {
            "word": is_new_category,
            "translation": is_new_category or self._is_structure(),
            "note": is_new_category or is_grammar_category,
        }
        for field_id, is_hidden in hidden.items():
            field = self.query_one(f"#{field_id}", Input)
            field.display = not is_hidden
            field.disabled = not is_valid

        explanation_field = self.query_one("#explanation", ExplanationField)
        explanation_field.display = is_grammar_category
        explanation_field.disabled = not is_grammar_category
        self.query_one("#structure", ClickToggle).display = is_grammar_category

        self.query_one("#create-button", Button).disabled = not is_valid

    def _read_deck(self, target: NodeData) -> Deck | None:
        """The target's file, freshly parsed. A file that can't be read is
        reported and gives `None`: every caller stops there, writes nothing
        and leaves the form as it is."""
        try:
            text = read_source(target.file_path)
        except SourceReadError as exc:
            self.notify(
                f"{target.file_path.name} {exc}", severity="error", markup=False
            )
            return None
        deck, _ = parse(text, target.file_path.stem, kind=self.config.kind)
        return deck

    @on(Tree.NodeSelected)
    def _on_node_selected(self, event: Tree.NodeSelected[NodeData]) -> None:
        if self._active_target is not None:
            self._focus_first_field()

    # -- form fields ----------------------------------------------------

    def _visible_field_ids(self) -> list[str]:
        skipped = set() if self._is_structure() else TAB_SKIP_IDS
        return [
            field_id
            for field_id in FIELD_ORDER
            if field_id not in skipped
            for field in self.query(f"#{field_id}")
            if field.display and not field.disabled
        ]

    def _focus_first_field(self) -> None:
        fields = self._visible_field_ids()
        if fields:
            self.query_one(f"#{fields[0]}").focus()

    def action_next_field(self) -> None:
        # `Panel.action_focus_content` claims `tab` whenever a panel itself
        # (rather than its content) has focus, so this is only ever reached
        # with a field or the create button focused.
        chain = self._visible_field_ids()
        create_button = self.query_one("#create-button", Button)
        if not create_button.disabled:
            chain = chain + ["create-button"]
        focused = self.focused
        focused_id = focused.id if focused is not None else None
        if focused_id == "reading":
            after_reading = FIELD_ORDER[FIELD_ORDER.index("reading") + 1 :]
            next_id = next((id_ for id_ in after_reading if id_ in chain), "create-button")
            self.query_one(f"#{next_id}").focus()
            return
        if focused_id not in chain:
            return
        next_index = (chain.index(focused_id) + 1) % len(chain)
        self.query_one(f"#{chain[next_index]}").focus()

    def _clear_form(self) -> None:
        # The category type goes back to its default rather than to empty,
        # which is not one of its options.
        for field_id in FIELD_ORDER:
            for field in self.query(f"#{field_id}"):
                field.value = DEFAULT_CATEGORY_TYPE if field_id == "category-type" else ""
        self._last_guess = ""
        # Off again: a structure is usually followed by its examples.
        self.query_one("#structure", ClickToggle).value = False

    def _is_grammar_target(self) -> bool:
        target = self._active_target
        return bool(target and target.kind == "category" and target.grammar)

    def _is_structure(self) -> bool:
        return self.query_one("#structure", ClickToggle).value

    @on(ClickToggle.Changed, "#structure")
    def _on_structure_toggled(self) -> None:
        """The focus goes to the word: it is what comes next."""
        self._apply_target_state(self._active_target)
        self.query_one("#word", Input).focus()

    @on(Input.Changed, "#word")
    def _on_word_changed(self, event: Input.Changed) -> None:
        # The field's live value, not `event.value`: `TextField` sanitises
        # control characters out of its own value, so
        # reading the widget makes this handler independent of which `Changed`
        # arrives first rather than able to guess a reading off a raw paste.
        self._update_reading()

    def _update_reading(self) -> None:
        """Guess the word's reading, and show it unless it was edited by
        hand."""
        kind = self.config.kind
        guess_reading = kind.guess_grammar if self._is_grammar_target() else kind.guess_reading
        if guess_reading is None:
            return
        word = self.query_one("#word", Input).value
        follows_word = not self._is_hand_edit()
        self._last_guess = guess_reading(word) if word else ""
        if follows_word:
            self.query_one("#reading", Input).value = self._last_guess

    def _read_reading(self) -> str:
        """The reading field's value; `""` for a kind that has none."""
        for reading in self.query("#reading"):
            return reading.value
        return ""

    def _is_hand_edit(self) -> bool:
        """Whether the reading is the user's own rather than the guess. An
        empty field never is: it goes back to following the word."""
        reading = self._read_reading()
        return bool(reading) and reading != self._last_guess

    def _reading_to_store(self, word: str) -> str | None:
        """The reading to save with `word`. A hand edit is normalised and
        checked first; one that fails is reported, the field
        takes focus, and this gives `None`: the caller writes nothing and
        leaves the form as it is. In a grammar category only the hanzi's
        syllables are checked: any other text is kept as typed."""
        reading = self._read_reading()
        if not self._is_hand_edit():
            return reading
        if self._is_grammar_target():
            normalised = normalise_grammar(word, reading)
            found = grammar_syllables(word, normalised)
            wrong = next((s for s in found if not is_syllable(s)), None)
            if wrong is not None:
                self._refuse_reading(f'"{wrong}" isn\'t pinyin.')
                return None
            syllables = len(found)
        else:
            try:
                normalised = normalise(reading)
            except ValueError:
                self._refuse_reading(f'"{reading}" isn\'t pinyin.')
                return None
            syllables = syllable_count(normalised)
        hanzi = sum(map(is_hanzi, word))
        if syllables != hanzi:
            unit = "syllable" if syllables == 1 else "syllables"
            self._refuse_reading(f'"{reading}" has {syllables} {unit} for {hanzi} hanzi.')
            return None
        return normalised

    def _refuse_reading(self, message: str) -> None:
        self.notify(message, severity="error", markup=False)
        self.query_one("#reading", Input).focus()

    # -- create -----------------------------------------------------------

    @on(Button.Pressed, "#create-button")
    def _on_create_pressed(self, event: Button.Pressed) -> None:
        self._create_entry()

    def _create_entry(self) -> None:
        target = self._active_target
        if target is None or target.file_path is None:
            return

        if target.kind == "new_category":
            self._create_category(target)
            return

        if target.kind == "category" and target.grammar:
            self._create_grammar_entry(target)
            return

        word = self.query_one("#word", Input).value
        translation = self.query_one("#translation", Input).value
        note = self.query_one("#note", Input).value or None

        if not word:
            return

        reading = self._reading_to_store(word)
        if reading is None:
            return

        entry = Entry(word=word, reading=reading, translation=translation, note=note)
        path = target.file_path
        deck = self._read_deck(target)
        if deck is None:
            return

        if target.kind == "category":
            category = next(c for c in deck.categories if c.name == target.category_name)
            category.entries.append(entry)
        elif target.kind == "uncategorized":
            deck.uncategorized.append(entry)

        save(deck, path, kind=self.config.kind)
        self._dirty_files.add(path)

        self._clear_form()
        self.notify(f"{word} added successfully!", markup=False)
        self._focus_first_field()

    def _create_grammar_entry(self, target: NodeData) -> None:
        """Create on a grammar category target. Everything in a category is
        taken to belong together, so whatever the form holds is appended to
        the end of the category: the explanation, the entry, or both, the
        explanation first. With neither, nothing happens; an entry, as on any
        target, needs its word. A structure is an entry with no
        translation."""
        explanation_field = self.query_one("#explanation", ExplanationField)
        paragraphs = explanation_paragraphs(explanation_field.value)
        for paragraph in paragraphs:
            problem = explanation_problem(paragraph)
            if problem is not None:
                self.notify(problem, severity="error", markup=False)
                explanation_field.focus()
                return

        word = self.query_one("#word", Input).value
        translation = "" if self._is_structure() else self.query_one("#translation", Input).value

        if not paragraphs and not word:
            return

        entry = None
        if word:
            reading = self._reading_to_store(word)
            if reading is None:
                return
            entry = Entry(word=word, reading=reading, translation=translation)

        path = target.file_path
        deck = self._read_deck(target)
        if deck is None:
            return
        category = next(c for c in deck.categories if c.name == target.category_name)
        category.entries.extend(Explanation(paragraph) for paragraph in paragraphs)
        if entry is not None:
            category.entries.append(entry)

        save(deck, path, kind=self.config.kind)
        self._dirty_files.add(path)

        self._clear_form()
        self._apply_target_state(target)
        if entry is None:
            message = "Explanation added successfully!"
        elif paragraphs:
            message = f"Explanation and {word} added successfully!"
        else:
            message = f"{word} added successfully!"
        self.notify(message, markup=False)
        self._focus_first_field()

    def _create_category(self, target: NodeData) -> None:
        # The name is required: an empty (or whitespace-only) name is a
        # no-op, so a category can't be created without one.
        category_name = self.query_one("#category-name", Input).value.strip()
        if not category_name:
            return

        if category_name in RESERVED_CATEGORY_NAMES:
            # Nothing is read and nothing written: unlike a duplicate there is
            # no existing category to fall back on, because the heading this
            # would emit is unreachable by construction.
            self.notify(
                f"{category_name} is reserved and can't be a category name.",
                severity="error",
                markup=False,
            )
            return

        if category_name.endswith(GRAMMAR_MARKER):
            # Written as a heading, the name would read back as a grammar
            # category with the marker taken off.
            self.notify(
                f"A category name can't end with {GRAMMAR_MARKER}.",
                severity="error",
                markup=False,
            )
            return

        grammar = self.query_one("#category-type", SelectField).value == "grammar"
        path = target.file_path
        tree = self.query_one("#entry-tree", EntryTree)
        cursor_node = tree.cursor_node
        parent = cursor_node.parent

        existing_node = self._existing_category_leaf(parent, category_name)
        if existing_node is not None:
            # A second `## Food` would be a heading nothing can
            # ever reach, so the one already there is selected
            # instead
            # and nothing is written. It keeps the type it has: the type field
            # only applies to a category this creates.
            self._select_category_leaf(
                tree, existing_node, path, category_name, existing_node.data.grammar
            )
            self.notify(f"{category_name} already exists — selected.", markup=False)
            return

        deck = self._read_deck(target)
        if deck is None:
            return
        deck.categories.append(Category(name=category_name, entries=[], grammar=grammar))
        save(deck, path, kind=self.config.kind)
        self._dirty_files.add(path)

        # Listed where the file lays it out: a grammar category last, a
        # vocabulary one after the other vocabulary categories, before the
        # first grammar one (`models.ordered_categories`).
        before = cursor_node
        if not grammar:
            before = next(
                (
                    child
                    for child in parent.children
                    if child.data is not None and child.data.kind == "category" and child.data.grammar
                ),
                cursor_node,
            )
        new_node = parent.add_leaf(
            category_leaf_label(category_name, grammar),
            data=NodeData(
                kind="category",
                file_path=path,
                category_name=category_name,
                grammar=grammar,
            ),
            before=before,
        )
        self._select_category_leaf(tree, new_node, path, category_name, grammar)
        self.notify(f"{category_name} added successfully!", markup=False)

    @staticmethod
    def _existing_category_leaf(
        file_node: TreeNode[NodeData], category_name: str
    ) -> TreeNode[NodeData] | None:
        """The `file_node` child already standing for `category_name`, if any.

        Compared exactly, not case-insensitively: two categories differing only
        in case are two headings the parser and every lookup treat as distinct,
        so neither is unreachable and there is nothing to refuse.
        """
        for child in file_node.children:
            data = child.data
            if data is not None and data.kind == "category" and data.category_name == category_name:
                return child
        return None

    def _select_category_leaf(
        self,
        tree: EntryTree,
        node: TreeNode[NodeData],
        path: Path,
        category_name: str,
        grammar: bool,
    ) -> None:
        """Land on `node` as the active target, form cleared and focused.

        Shared by the create and the already-exists paths, which differ only in
        whether anything is written and which leaf they land on.
        """
        # A freshly-added node's line number isn't resolved until the next
        # render pass, so move_cursor() must be deferred or it silently
        # fails (cursor jumps to the root instead).
        tree.call_after_refresh(tree.move_cursor, node)

        # Update the form state to match the category right away rather
        # than waiting on the tree's own (deferred) NodeHighlighted for the
        # move above — otherwise focus is left on the Create button instead
        # of moving into the now-visible form, same as landing on any other
        # valid target. `_on_node_highlighted` still fires once the cursor
        # move lands, but is a no-op then since the target already matches.
        self._active_target = NodeData(
            kind="category", file_path=path, category_name=category_name, grammar=grammar
        )
        self._clear_form()
        self._apply_target_state(self._active_target)
        self._focus_first_field()
