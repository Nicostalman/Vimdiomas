from dataclasses import dataclass, replace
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
from textual.widgets import Button, Input, Static, Tree
from textual.widgets._tree import TreeNode

from vimdiomas.config import NotebookConfig
from vimdiomas.input_method import LatestSwitch, switch_to
from vimdiomas.models import (
    GRAMMAR_MARKER,
    Category,
    Deck,
    Entry,
    Explanation,
    explanation_problem,
    ordered_categories,
    subtitle_text,
    word_problem,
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
    without,
    walk,
)
from vimdiomas.tui.screens.base import (
    ConfirmDialog,
    KeyLegend,
    ModeBar,
    NoShiftArrowsTree,
    PromptDialog,
    build_dir_tree,
    file_leaf_label,
    literal,
    path_after_rename,
)
from vimdiomas.tui.screens.panels import (
    ClickToggle,
    ExplanationField,
    Panel,
    SelectField,
    TextField,
    sanitise_field_text,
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
# one thing left to check after the word (`EntryView._visible_field_ids`).
TAB_SKIP_IDS = {"reading"}

# Only this mode's own keys: the ones that work everywhere are listed in
# Settings › Navigation.
LEGEND = [
    ("d", "delete category"),
    ("r", "rename category"),
    ("u", "undo delete / rename"),
    ("o", "grab / drop category"),
]

CATEGORY_ACTIONS = {"delete_category", "rename_category", "undo_category"}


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

    def after_rename(self, old_root: Path, new_root: Path) -> "NodeData":
        def _follow(path: Path | None) -> Path | None:
            return None if path is None else path_after_rename(path, old_root, new_root)

        return replace(self, file_path=_follow(self.file_path), dir_path=_follow(self.dir_path))


class CategoryChange:
    """A delete or rename of a category, kept so `u` can take it back.

    It undoes that one change on the file as it is by then, rather than
    putting the old file back, which would lose whatever was added since."""

    path: Path
    # Whether `u` has already said why it can't be undone.
    refused = False

    @property
    def name_before(self) -> str:
        """The category's name before the change, and after undoing it."""
        raise NotImplementedError

    def undo(self, deck: Deck) -> str | None:
        """Undo the change in `deck`, or say why it can't be undone."""
        raise NotImplementedError

    def remap(self, old_root: Path, new_root: Path) -> None:
        """Follow a rename of the file, or of a directory above it."""
        self.path = path_after_rename(self.path, old_root, new_root)


@dataclass(eq=False)
class DeletedCategory(CategoryChange):
    path: Path
    category: Category
    index: int

    @property
    def name_before(self) -> str:
        return self.category.name

    def undo(self, deck: Deck) -> str | None:
        if any(category.name == self.category.name for category in deck.categories):
            return f"There is a new {self.category.name}: the deleted one can't be restored."
        deck.categories.insert(self.index, self.category)
        return None


@dataclass(eq=False)
class RenamedCategory(CategoryChange):
    path: Path
    old_name: str
    new_name: str

    @property
    def name_before(self) -> str:
        return self.old_name

    def undo(self, deck: Deck) -> str | None:
        if any(category.name == self.old_name for category in deck.categories):
            return f"There is a new {self.old_name}: the rename can't be undone."
        for category in deck.categories:
            if category.name == self.new_name:
                category.name = self.old_name
                return None
        return f"{self.new_name} is no longer in {self.path.name}."


class EntryTree(NoShiftArrowsTree[NodeData]):
    """Mode 1's tree: categories/uncategorized/new-category leaves.

    Keys and aesthetic are inherited from `NoShiftArrowsTree`; this class
    adds grab mode. The other category keys are `EntryView`'s.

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


def _is_category(path: Path, name: str) -> Callable[[NodeData], bool]:
    """Accepts the node of the category called `name` in the file at `path`."""
    return lambda data: (
        data.kind == "category" and data.file_path == path and data.category_name == name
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
    back as an entry row. A line starting with `*` is a subtitle, always an
    explanation of its own."""
    paragraphs: list[str] = []
    current: list[str] = []
    for line in text.replace("\t", " ").splitlines() + [""]:
        if subtitle_text(line) is not None:
            if current:
                paragraphs.append(" ".join(current))
                current = []
            paragraphs.append(line.strip())
        elif line.strip():
            current.append(line.strip())
        elif current:
            paragraphs.append(" ".join(current))
            current = []
    return paragraphs


class EntryView(Horizontal):
    """Mode 1 of the Tree screen: categories on the left, the form that adds
    to the one under the cursor on the right.

    Everything here acts on categories; files and directories are modes 2 and
    3's (`InspectView`). `compile_source` is asked to compile a file every
    time one is written.
    """

    BINDINGS = [
        Binding("tab", "next_field", "Next field", show=False),
        Binding("d", "delete_category", "Delete category", show=False),
        Binding("r", "rename_category", "Rename category", show=False),
        Binding("u", "undo_category", "Undo", show=False),
    ]

    def __init__(self, config: NotebookConfig, compile_source: Callable[[Path], None]) -> None:
        super().__init__()
        self.config = config
        self.tree_root = config.tree_root
        self._compile = compile_source
        self._active_target: NodeData | None = None
        # The category deletes and renames `u` can still take back, oldest
        # first. Gone when the screen is left, as a file's are.
        self._undo: list[CategoryChange] = []
        # Files and directories deleted in modes 2 and 3 but still on disk.
        self._hidden: set[Path] = set()
        # The last reading guessed from the word; `_is_hand_edit` compares
        # the field against it.
        self._last_guess = ""

    def compose(self) -> ComposeResult:
        with Panel(id="tree-panel", classes="panel tree-panel"):
            yield ModeBar("vocabulary")
            yield EntryTree(f"{self.config.language} notebook", id="entry-tree")
            yield KeyLegend(LEGEND)
        with Panel(id="entry-form", classes="panel content-panel"):
            yield Static("Choose a category", id="target-warning")
            yield TextField(placeholder="new category name", id="category-name")
            yield SelectField(
                "Type", CATEGORY_TYPES, value=DEFAULT_CATEGORY_TYPE, id="category-type"
            )
            yield ExplanationField(placeholder="Explanation (start a line with * for a subtitle)", id="explanation")
            yield ClickToggle("Structure", id="structure")
            kind = self.config.kind
            yield WordInput(placeholder=kind.word_label, id="word")
            if kind.has_reading:
                yield TextField(placeholder=kind.reading_label, id="reading")
            yield TextField(placeholder="Translation", id="translation")
            yield TextField(placeholder="Note", id="note")
            yield Button("Create", id="create-button")

    def on_mount(self) -> None:
        self._build_tree()
        self._apply_target_state(None)

    def _build_tree(self) -> None:
        dir_node = without(walk(self.tree_root, kind=self.config.kind), self._hidden)
        build_tree(self.query_one("#entry-tree", EntryTree), dir_node)

    # -- changing modes -----------------------------------------------------

    def current_file(self) -> Path | None:
        """The file the cursor is on or in."""
        node = self.query_one("#entry-tree", EntryTree).cursor_node
        return node.data.file_path if node is not None and node.data is not None else None

    def activate(
        self,
        file_path: Path | None,
        *,
        changed: bool,
        hidden: set[Path],
        renames: list[tuple[Path, Path]],
    ) -> None:
        """Come back from modes 2 and 3, landing on `file_path`, the file the
        cursor was on there. `changed` says whether anything was done to the
        files; `hidden` and `renames` are what. A form with something typed in
        it keeps its place and its text for as long as its category exists."""
        tree = self.query_one("#entry-tree", EntryTree)
        self._hidden = hidden
        for old_path, new_path in renames:
            self._follow_rename(old_path, new_path)
        staying = None if self._form_is_empty() else self._active_target

        def _is_file(data: NodeData) -> bool:
            return data.kind == "file" and data.file_path == file_path

        if changed:
            self._rebuild_tree(lambda data: data == staying, _is_file)
        elif staying is None and file_path not in (None, self.current_file()):
            node = self._find(_is_file)
            if node is not None:
                self._land_on(node)
            else:
                # Made outside the app since this tree was built.
                self._rebuild_tree(_is_file)
        tree.focus()

    def _follow_rename(self, old_path: Path, new_path: Path) -> None:
        """Point everything that names a path at where a rename in modes 2
        and 3 left it, so the files that were open stay open and the form
        keeps its category."""
        for change in self._undo:
            change.remap(old_path, new_path)
        tree = self.query_one("#entry-tree", EntryTree)
        for node in _walk_nodes(tree.root):
            if node.data is not None:
                node.data = node.data.after_rename(old_path, new_path)
        if self._active_target is not None:
            self._active_target = self._active_target.after_rename(old_path, new_path)

    def _find(self, select: Callable[[NodeData], bool]) -> TreeNode[NodeData] | None:
        tree = self.query_one("#entry-tree", EntryTree)
        return next(
            (n for n in _walk_nodes(tree.root) if n.data is not None and select(n.data)), None
        )

    def _form_is_empty(self) -> bool:
        return not any(
            field.value
            for field_id in FIELD_ORDER
            if field_id != "category-type"
            for field in self.query(f"#{field_id}")
        )

    def _rebuild_tree(self, *selects: Callable[[NodeData], bool]) -> None:
        """Rebuild the tree from disk, keeping open the files that were open,
        and land on the first node whose data the first of `selects` accepts;
        with none, on the next one's, and in the end on the root."""
        tree = self.query_one("#entry-tree", EntryTree)
        expanded = {
            node.data.file_path
            for node in _walk_nodes(tree.root)
            if node.data is not None and node.data.kind == "file" and node.is_expanded
        }
        tree.clear()
        self._build_tree()
        for node in _walk_nodes(tree.root):
            data = node.data
            if data is not None and data.kind == "file" and data.file_path in expanded:
                node.expand()
        targets = (self._find(select) for select in selects)
        self._land_on(next((node for node in targets if node is not None), tree.root))

    def _land_on(self, node: TreeNode[NodeData]) -> None:
        """Put the cursor on `node`, opening whatever it is inside of, and
        point the form at it."""
        ancestor = node.parent
        while ancestor is not None:
            ancestor.expand()
            ancestor = ancestor.parent
        tree = self.query_one("#entry-tree", EntryTree)
        # Reading the lines is what gives a node just added its own.
        _ = tree.last_line
        tree.move_cursor(node)
        # The tree says nothing when the cursor stays on the same line, even
        # if another node is on it now.
        tree.watch_cursor_line(tree.cursor_line, tree.cursor_line)
        self._set_target(node.data)

    # -- category keys (d / r / u / o) --------------------------------------

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        # Only on the tree itself: with a form button focused they would act
        # on a category the user isn't looking at.
        if action in CATEGORY_ACTIONS:
            return self.query_one("#entry-tree", EntryTree).has_focus
        return super().check_action(action, parameters)

    def _refuse_while_grabbing(self) -> bool:
        if self.query_one("#entry-tree", EntryTree).grabbing:
            self.notify("Drop the category first (o).", severity="warning")
            return True
        return False

    def _category_under_cursor(self, verb: str) -> tuple[NodeData, Deck, int] | None:
        """The category the cursor is on, with its file freshly parsed and its
        index in it, or `None` having said why there is none to `verb`. Files
        and directories are never this mode's to change."""
        if self._refuse_while_grabbing():
            return None
        node = self.query_one("#entry-tree", EntryTree).cursor_node
        data = node.data if node is not None else None
        if data is None or data.kind != "category":
            self.notify(f"Only a category can be {verb}.", severity="warning")
            return None
        deck = self._read_deck(data)
        if deck is None:
            return None
        # The order the tree lists them in, and the file will be saved in.
        deck.categories = ordered_categories(deck.categories)
        index = self._category_index(deck, data)
        return None if index is None else (data, deck, index)

    def _category_index(self, deck: Deck, data: NodeData) -> int | None:
        """Where the category `data` names is in `deck`, or `None` having said
        why it can't be told."""
        found = [i for i, c in enumerate(deck.categories) if c.name == data.category_name]
        if len(found) == 1:
            return found[0]
        # A file written by hand can repeat a name, and the tree can't tell
        # the two apart: better none than the wrong one.
        problem = "appears more than once" if found else "is no longer"
        self.notify(
            f"{data.category_name} {problem} in {data.file_path.name}.",
            severity="error",
            markup=False,
        )
        return None

    def _category_to_fill(self, deck: Deck, target: NodeData) -> Category | None:
        """The category of `deck` the form adds to, or `None` having said why
        there is none. The file may have been edited outside the app while the
        form was being filled in, the category's type included, and the form
        is made for one type."""
        index = self._category_index(deck, target)
        if index is None:
            return None
        category = deck.categories[index]
        if category.grammar != target.grammar:
            now = "a grammar" if category.grammar else "a vocabulary"
            self.notify(
                f"{category.name} is now {now} category in {target.file_path.name}.",
                severity="error",
                markup=False,
            )
            return None
        return category

    def _save(self, deck: Deck, path: Path) -> bool:
        """Write `deck` and have it compiled. A file that can't be written is
        reported, stays as it was and gives `False`: every caller stops there,
        with the form and the history as they are."""
        try:
            save(deck, path, kind=self.config.kind)
        except OSError as exc:
            self.notify(
                f"Could not save {path.name}: {exc.strerror or exc}.",
                severity="error",
                markup=False,
            )
            return False
        self._compile(path)
        return True

    def action_delete_category(self) -> None:
        found = self._category_under_cursor("deleted")
        if found is None:
            return
        data, deck, index = found
        name = data.category_name
        count = len(deck.categories[index].entries)
        noun = "entry" if count == 1 else "entries"
        contents = f" and its {count} {noun}" if count else ""

        def _handle(confirmed: bool | None) -> None:
            # Read again: the file may have been edited outside the app while
            # the dialog was open.
            found = self._category_under_cursor("deleted") if confirmed else None
            if found is None:
                return
            _, deck, index = found
            category = deck.categories.pop(index)
            if not self._save(deck, data.file_path):
                return
            self._undo.append(DeletedCategory(data.file_path, category, index))
            if deck.categories:
                # The next category, or the one before when it was the last.
                nearest = deck.categories[min(index, len(deck.categories) - 1)]
                self._rebuild_tree(_is_category(data.file_path, nearest.name))
            else:
                self._rebuild_tree(
                    lambda d: d.kind == "uncategorized" and d.file_path == data.file_path
                )
            self.notify(f"Deleted {name}. Press u to undo.", markup=False)

        self.app.push_screen(ConfirmDialog(f"Delete {name}{contents}?"), _handle)

    def action_rename_category(self) -> None:
        found = self._category_under_cursor("renamed")
        if found is None:
            return
        data, _, _ = found
        old_name = data.category_name

        def _handle(name: str | None) -> None:
            name = sanitise_field_text(name or "").strip()
            if not name or name == old_name or self._refuse_category_name(name):
                return
            found = self._category_under_cursor("renamed")
            if found is None:
                return
            _, deck, index = found
            if any(category.name == name for category in deck.categories):
                self.notify(f"{name} already exists.", severity="error", markup=False)
                return
            deck.categories[index].name = name
            if not self._save(deck, data.file_path):
                return
            self._undo.append(RenamedCategory(data.file_path, old_name, name))
            self._rebuild_tree(_is_category(data.file_path, name))
            self.notify(f"{old_name} renamed to {name}.", markup=False)

        self.app.push_screen(PromptDialog("New name:", old_name), _handle)

    def action_undo_category(self) -> None:
        """Take back the last delete or rename of a category. One in a file
        that is itself deleted (modes 2 and 3) waits until it is restored.

        A change leaves the history only once it is undone and saved. One that
        can't be undone says why and stays, for when what is in its way is
        gone; until then, the next `u` goes on to the change before it."""
        if self._refuse_while_grabbing():
            return
        problem = None
        for change in reversed(self._undo):
            if self._is_hidden(change.path):
                continue
            deck = self._read_deck(NodeData(kind="file", file_path=change.path))
            if deck is None:
                return
            refusal = change.undo(deck)
            if refusal is None:
                if self._save(deck, change.path):
                    self._undo.remove(change)
                    self._rebuild_tree(_is_category(change.path, change.name_before))
                    self.notify(f"Restored {change.name_before}.", markup=False)
                return
            problem = problem or refusal
            if not change.refused:
                change.refused = True
                break
        if problem is None:
            self.notify("Nothing to undo.", severity="warning")
        else:
            self.notify(problem, severity="error", markup=False)

    def _is_hidden(self, path: Path) -> bool:
        return any(hidden == path or hidden in path.parents for hidden in self._hidden)

    # -- moving a category (o) ----------------------------------------------

    @on(EntryTree.CategoriesReordered)
    def _on_categories_reordered(self, event: EntryTree.CategoriesReordered) -> None:
        path = event.file_path
        _moved = _is_category(path, event.moved)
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
        if not self._save(deck, path):
            self._rebuild_tree(_moved)
            return
        if remaining:
            self._rebuild_tree(_moved)
        self.notify(f"{event.moved} moved.", markup=False)

    # -- tree selection -----------------------------------------------

    @on(Tree.NodeHighlighted)
    def _on_node_highlighted(self, event: Tree.NodeHighlighted[NodeData]) -> None:
        self._set_target(event.node.data)

    def _set_target(self, data: NodeData | None) -> None:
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
        focused = self.screen.focused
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
                normalised = normalise(reading, word)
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

        word = self.query_one("#word", Input).value.strip()
        translation = self.query_one("#translation", Input).value
        note = self.query_one("#note", Input).value or None

        if not word or self._refuse_word(word):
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
            category = self._category_to_fill(deck, target)
            if category is None:
                return
            category.entries.append(entry)
        elif target.kind == "uncategorized":
            deck.uncategorized.append(entry)

        if not self._save(deck, path):
            return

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

        word = self.query_one("#word", Input).value.strip()
        translation = "" if self._is_structure() else self.query_one("#translation", Input).value

        if (not paragraphs and not word) or self._refuse_word(word):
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
        category = self._category_to_fill(deck, target)
        if category is None:
            return
        category.entries.extend(Explanation(paragraph) for paragraph in paragraphs)
        if entry is not None:
            category.entries.append(entry)

        if not self._save(deck, path):
            return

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

    def _refuse_word(self, word: str) -> bool:
        """Notify and return `True` if `word` would not read back from the
        file as a word."""
        problem = word_problem(word)
        if problem is None:
            return False
        self.notify(problem, severity="error", markup=False)
        self.query_one("#word", Input).focus()
        return True

    def _refuse_category_name(self, name: str) -> bool:
        """Notify and return `True` if `name` would not read back from the
        file as this category's name."""
        if name in RESERVED_CATEGORY_NAMES:
            problem = f"{name} is reserved and can't be a category name."
        elif name.endswith(GRAMMAR_MARKER):
            # It would read back as a grammar category with the marker off.
            problem = f"A category name can't end with {GRAMMAR_MARKER}."
        else:
            return False
        self.notify(problem, severity="error", markup=False)
        return True

    def _create_category(self, target: NodeData) -> None:
        # The name is required: an empty (or whitespace-only) name is a
        # no-op, so a category can't be created without one.
        category_name = self.query_one("#category-name", Input).value.strip()
        if not category_name:
            return

        if self._refuse_category_name(category_name):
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
            self._select_category_leaf(existing_node)
            self.notify(f"{category_name} already exists — selected.", markup=False)
            return

        deck = self._read_deck(target)
        if deck is None:
            return
        if any(category.name == category_name for category in deck.categories):
            # Added outside the app since the tree was built: the tree is read
            # again, and the category selected as above.
            self._rebuild_tree(_is_category(path, category_name))
            self._clear_form()
            self._focus_first_field()
            self.notify(f"{category_name} already exists — selected.", markup=False)
            return
        deck.categories.append(Category(name=category_name, entries=[], grammar=grammar))
        if not self._save(deck, path):
            return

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
        self._select_category_leaf(new_node)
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

    def _select_category_leaf(self, node: TreeNode[NodeData]) -> None:
        """Land on `node` with the form cleared and focused. Shared by the
        create and the already-exists paths, which differ only in whether
        anything is written and which leaf they land on."""
        self._land_on(node)
        self._clear_form()
        self._focus_first_field()
