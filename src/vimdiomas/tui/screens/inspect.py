import os
import shutil
import stat
import subprocess
import uuid
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Callable, Literal, TypeVar

from rich.text import Text

from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.geometry import Region
from textual.widgets import Static, Tree
from textual.widgets._tree import TreeNode

from vimdiomas.compile import notebook_path_for
from vimdiomas.flashcards import cards_in
from vimdiomas.languages import LanguageKind
from vimdiomas.models import Warning
from vimdiomas.pdf_preview import RasterCache, extract_text, pdftoppm_available
from vimdiomas.store import (
    DirNode,
    FileNode,
    SourceReadError,
    read_source,
    validate_name,
    walk,
    without,
)
from vimdiomas.terminal import cell_pixel_size, supports_kitty_graphics
from vimdiomas.tui.screens.base import (
    ConfirmDialog,
    FileMode,
    KeyLegend,
    ModeBar,
    NoShiftArrowsTree,
    PromptDialog,
    build_dir_tree,
    open_source_pdf,
    WARNING_MARKER,
    file_leaf_label,
    literal,
    path_after_rename,
    unfinished_autocompiles,
)
from vimdiomas.tui.screens.flashcards import FlashcardsMenuScreen, count_text
from vimdiomas.tui.screens.image import TerminalImage
from vimdiomas.tui.screens.panels import Panel
from vimdiomas.writer import write_beside

NodeKind = Literal["dir", "file"]

T = TypeVar("T")


def is_taken(target: Path, source: Path) -> bool:
    """Whether renaming `source` to `target` would clobber another file.

    On a case-insensitive filesystem (macOS's default APFS) `food` → `Food`
    finds `Food.md` "existing" — it is the source itself under another
    spelling, so it is free."""
    if not target.exists():
        return False
    try:
        return not target.samefile(source)
    except OSError:
        return True


def move(source: Path, target: Path) -> None:
    """Rename `source` to `target`, through a unique temporary name in the
    same directory when `target` is the same file under another spelling —
    a direct case-only rename is not reliably a rename on a case-insensitive
    filesystem. If the second step fails the original name is put
    back, and the error still raised for the caller to report."""
    if not target.exists():
        source.rename(target)
        return
    temporary = source.with_name(f".{source.name}.{uuid.uuid4().hex}")
    source.rename(temporary)
    try:
        temporary.rename(target)
    except OSError:
        temporary.rename(source)
        raise

# Only modes 2 and 3's own keys: the ones that work everywhere are listed in
# Settings › Navigation. Mode 4 has none of its own, and so no legend.
LEGEND = [
    ("d", "delete"),
    ("r", "rename"),
    ("u", "undo delete"),
    ("n", "new directory"),
    ("m", "new file"),
]

# What changes a file or a directory, which mode 4 doesn't do.
FILE_ACTIONS = {"delete", "rename", "new_dir", "new_file", "undo"}

NVIM_COMMAND = ["nvim", "-c", "set noexpandtab"]


@dataclass
class NodeData:
    kind: NodeKind
    path: Path
    # A file node's warnings, so the preview can list them without re-reading
    # the file. Always empty for a directory.
    warnings: list[Warning] = field(default_factory=list)


# What tells one file from another that later takes its path: its device and
# inode, and when it was written, because some filesystems hand a freed inode
# to the next file made. `None` for a directory, whose time changes with what
# is in it.
Stamp = tuple[int, int, int | None]


def _stamp(path: Path) -> Stamp | None:
    """`path`'s stamp, or `None` if there is nothing there to read."""
    try:
        found = path.lstat()
    except OSError:
        return None
    written = None if stat.S_ISDIR(found.st_mode) else found.st_mtime_ns
    return (found.st_dev, found.st_ino, written)


def _stamps(data: NodeData) -> dict[Path, Stamp]:
    """The stamp of everything that goes when `data` does: a file and its PDF,
    or a directory and whatever is in it, the notebook's or not."""
    paths = [data.path]
    if data.kind == "file":
        paths.append(notebook_path_for(data.path))
    else:
        for parent, dirs, files in os.walk(data.path):
            paths.extend(Path(parent, name) for name in dirs + files)
    stamps = {path: _stamp(path) for path in paths}
    return {path: stamp for path, stamp in stamps.items() if stamp is not None}


@dataclass
class PendingDelete:
    """A deletion asked for in this screen but not yet committed to disk.

    Carries the stamp of everything it would remove as well as the path. A
    path is not a durable name for a file: between asking and committing, the
    path can be renamed out from under the deletion, or re-created holding
    something else entirely, and a directory can be given new files.
    `on_unmount` reads the stamps again and only removes what still has its
    own, so what goes is what the user was asked about.
    """

    data: NodeData
    stamps: dict[Path, Stamp]

    @classmethod
    def of(cls, data: NodeData) -> "PendingDelete | None":
        """`data` as it is on disk now, or `None` if it can't be read — in
        which case there is nothing to delete."""
        stamps = _stamps(data)
        # A copy: `remap` changes the path, and `data` is the tree's.
        return cls(data=replace(data), stamps=stamps) if data.path in stamps else None

    @property
    def path(self) -> Path:
        return self.data.path

    @property
    def file_count(self) -> int:
        return sum(1 for *_, written in self.stamps.values() if written is not None)

    def changed(self) -> set[Path]:
        """What is there now that wasn't when the deletion was asked for: new,
        replaced or written again. What has gone since doesn't count."""
        return {
            path for path, stamp in _stamps(self.data).items() if self.stamps.get(path) != stamp
        }

    def recompiled(self, pdf_path: Path) -> None:
        """The app itself has just written `pdf_path`: if it goes with this
        deletion, the new one goes too."""
        if self.data.kind == "file":
            included = pdf_path == notebook_path_for(self.path)
        else:
            included = self.path in pdf_path.parents
        stamp = _stamp(pdf_path)
        if included and stamp is not None:
            self.stamps[pdf_path] = stamp

    def remap(self, old_root: Path, new_root: Path) -> None:
        """Move this pending path along with a rename of `old_root`.

        The deleted item is hidden from the tree, so refusing the rename would
        name something the user cannot see; remapping is what they already
        believe happened.
        """
        self.data.path = path_after_rename(self.path, old_root, new_root)
        self.stamps = {
            path_after_rename(path, old_root, new_root): stamp
            for path, stamp in self.stamps.items()
        }


class InspectTree(NoShiftArrowsTree[NodeData]):
    """Modes 2, 3 and 4's tree: leaves are files themselves, not categories.

    Unlike `EntryTree`, no per-file selection semantics are added here — a
    file leaf is opened directly, in whichever mode the screen is in.
    """


def build_tree(tree: InspectTree, dir_node: DirNode) -> None:
    tree.root.data = NodeData(kind="dir", path=dir_node.path)
    build_dir_tree(
        tree.root, dir_node, lambda d: NodeData(kind="dir", path=d.path), _add_file_leaf
    )
    tree.root.expand()


def _add_file_leaf(tree_node: TreeNode[NodeData], file_node: FileNode) -> None:
    tree_node.add_leaf(
        file_leaf_label(file_node),
        data=NodeData(kind="file", path=file_node.path, warnings=file_node.warnings),
    )


def _retitle(text: str, new_title: str) -> str:
    """Replace the deck's `# Title` header line with `new_title`, leaving
    everything else untouched. Mirrors `parser.py`'s own header detection
    (the first line starting with `# ` but not `## `)."""
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("# ") and not stripped.startswith("## "):
            newline = "\n" if line.endswith("\n") else ""
            lines[index] = f"# {new_title}{newline}"
            break
    return "".join(lines)


def _node_for(tree: InspectTree, path: Path) -> TreeNode[NodeData] | None:
    """The displayed node for `path`, or `None` if it is no longer in the tree.

    Used to put the cursor back after a rebuild: the tree is
    rebuilt from disk when `nvim` exits, and landing back on the root would
    lose the file the user was just editing. Walks the tree's *lines* rather
    than its nodes, because reading them is also what assigns each node the
    line `move_cursor` needs — on a tree just built, every node's line is
    still unset until something asks for them.
    """
    for line in range(tree.last_line + 1):
        node = tree.get_node_at_line(line)
        if node is not None and node.data is not None and node.data.path == path:
            return node
    return None


# How many of a file's warnings the preview lists before summarising the
# rest: a file of nothing but prose has one per line, and the block
# shares the pane with the file's own content.
WARNINGS_SHOWN = 10


def warnings_text(warnings: list[Warning]) -> Text:
    """The preview pane's warnings block: a count, then each warning as
    `line N: message` with the offending line indented beneath it.

    A file-level warning (`line_number == 0`, a missing header) has no line to
    name and is shown as the message alone. Everything here quotes the file,
    so the whole block is built as a `Text` — a raw line is exactly the kind
    of text that holds brackets.
    """
    noun = "warning" if len(warnings) == 1 else "warnings"
    text = literal(f"{WARNING_MARKER} {len(warnings)} {noun}")
    for warning in warnings[:WARNINGS_SHOWN]:
        if warning.line_number:
            text.append(literal(f"\nline {warning.line_number}: {warning.message}"))
            text.append(literal(f"\n    {warning.raw_line}"))
        else:
            text.append(literal(f"\n{warning.message}"))
    remaining = len(warnings) - WARNINGS_SHOWN
    if remaining > 0:
        text.append(literal(f"\n… and {remaining} more"))
    return text


MSG_SELECT_FILE = "Select a file to preview."
MSG_NO_PDF = "No compiled PDF for this file."
MSG_NO_POPPLER = "poppler isn't installed, so there's no PDF preview."
MSG_NO_CARDS = "No vocabulary in this file."
MSG_NO_NVIM = "nvim isn't installed, so MD mode can't open files."


class InspectView(Horizontal):
    """Modes 2, 3 and 4 of the Tree screen: files on the left, a preview of the
    one under the cursor on the right. PDF mode opens a file's PDF in the OS
    viewer, MD mode opens it in nvim inside the same terminal, and Flashcards
    mode opens its vocabulary as cards on another screen.

    Everything here acts on files and directories; categories are mode 1's
    (`EntryView`). Nothing is built until `activate`, and the tree is read
    from disk each time. `compile_source` is asked to compile a file every
    time one is written.
    """

    BINDINGS = [
        # Nothing to cycle: left unbound, the screen's own `tab` would move
        # the focus off the tree.
        Binding("tab", "nothing", "Nothing", show=False),
        Binding("d", "delete", "Delete", show=False),
        Binding("r", "rename", "Rename", show=False),
        Binding("n", "new_dir", "New directory", show=False),
        Binding("m", "new_file", "New file", show=False),
        Binding("u", "undo", "Undo delete", show=False),
    ]

    def __init__(
        self, tree_root: Path, *, kind: LanguageKind, compile_source: Callable[[Path], None]
    ) -> None:
        super().__init__()
        self.tree_root = tree_root
        self.kind = kind
        self._compile = compile_source
        self.mode: FileMode = "pdf"
        # Deletions are aesthetic while this screen is open — hidden from the
        # tree immediately, undoable with `u`, and only actually removed from
        # disk when the screen is unmounted (see `on_unmount`).
        self._pending_deletes: list[PendingDelete] = []
        # The one a dialog is asking about.
        self._asked_delete: PendingDelete | None = None
        # What was done to the files since mode 1 last asked.
        self._changed = False
        self._renames: list[tuple[Path, Path]] = []
        self._raster_cache = RasterCache()
        # Bumped on every preview update; a worker's callback checks it still
        # matches before applying its result, so a stale in-flight render
        # from a cursor that has since moved on never overwrites what's
        # currently shown.
        self._preview_generation = 0
        self._preview_data: NodeData | None = None

    def compose(self) -> ComposeResult:
        with Panel(id="inspect-panel", classes="panel tree-panel"):
            yield ModeBar(self.mode)
            yield InspectTree("Files", id="inspect-tree", classes="mode-pdf")
            yield KeyLegend(LEGEND)
        with Panel(id="preview-panel", classes="panel content-panel"):
            yield Static("", id="preview-warnings")
            # The message and the image share a container of their own
            # so the warnings block takes its height from the panel
            # and the raster is sized to what is left.
            with Vertical(id="preview-body"):
                yield Static(MSG_SELECT_FILE, id="preview-message")
                yield TerminalImage(id="preview-image")

    def on_mount(self) -> None:
        self.query_one("#preview-image", TerminalImage).display = False

    def action_nothing(self) -> None:
        pass

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return not (self.mode == "flashcards" and action in FILE_ACTIONS)

    # -- changing modes -----------------------------------------------------

    def activate(self, mode: FileMode, file_path: Path | None) -> None:
        """Come from mode 1 into `mode`, landing on `file_path`, the file the
        cursor was on there."""
        self._set_mode(mode)
        self._rebuild_tree(select_path=file_path)
        # The preview panel's region is 0x0 until the layout pass that shows
        # it, so a PDF-mode rasterisation attempted from here would ask for a
        # near-zero-size image — redo it once real dimensions exist.
        self.call_after_refresh(lambda: self._update_preview(self._preview_data))

    def switch_mode(self, mode: FileMode) -> None:
        """Change between these modes, on the same tree."""
        self._set_mode(mode)
        self._update_preview(self._preview_data)

    def deactivate(self) -> None:
        """Leave for mode 1, or for another screen."""
        # A render still on its way must not draw over what comes next.
        self._preview_generation += 1
        # A kitty image sits in its own layer above the text grid, outside
        # Textual's own repaint: hiding its widget doesn't take it away.
        self.query_one("#preview-image", TerminalImage).clear_image()

    def current_file(self) -> Path | None:
        data = self._cursor_data()
        return data.path if data is not None and data.kind == "file" else None

    def hidden_paths(self) -> set[Path]:
        """The deleted files and directories that are still on disk."""
        return {pending.path for pending in self._pending_deletes}

    def take_changes(self) -> tuple[bool, list[tuple[Path, Path]]]:
        """Whether any file was changed since the last call, and the renames
        among that, in order."""
        changes = (self._changed, self._renames)
        self._changed, self._renames = False, []
        return changes

    def _is_on_top(self) -> bool:
        """Whether this view is what the user sees: not hidden behind mode 1,
        not under a dialog, not on a screen already left. Not the screen's
        `is_current`, which stays true for one visible behind a translucent
        dialog."""
        return self.is_attached and self.display and self.app.screen is self.screen

    def on_resize(self, event: events.Resize) -> None:
        self._update_preview(self._preview_data)

    def take_page_away(self) -> None:
        """A screen opened on top: the page goes, or it would cover the dialog.

        Textual can't paint over a kitty image, so any screen pushed here has
        to have the page out of its way."""
        self.query_one("#preview-image", TerminalImage).clear_image()

    def show_page_again(self) -> None:
        """The screen on top closed: bring the page back for the cursor's node.

        After the next refresh, because the screen's handler runs before
        Textual's own, which is what applies a resize made while the dialog
        was open — until then the pane still has its old size."""
        self.call_after_refresh(lambda: self._update_preview(self._cursor_data()))

    def source_compiled(self, source_path: Path) -> None:
        """A background compile of `source_path` ended: if its page is the
        one on show, show the new one. With a dialog open, its closing does."""
        for pending in [*self._pending_deletes, self._asked_delete]:
            if pending is not None:
                pending.recompiled(notebook_path_for(source_path))
        if self._is_on_top() and source_path == self.current_file():
            self._update_preview(self._cursor_data())

    def _cursor_data(self) -> NodeData | None:
        """What the tree's cursor is on. Asked for by line, because after a
        rebuild `Tree.cursor_node` is still the old node until the tree next
        lays itself out, so a renamed file would be looked up by its old name."""
        tree = self.query_one("#inspect-tree", InspectTree)
        # -1, no cursor yet, would index the tree's last line.
        node = tree.get_node_at_line(tree.cursor_line) if tree.cursor_line >= 0 else None
        return node.data if node is not None else None

    def on_unmount(self) -> None:
        """Commit any pending deletes for real now that the screen is leaving."""
        # A kitty image sits in its own layer above the text grid, outside
        # Textual's own repaint — leaving it undeleted would leave it
        # visibly covering whatever screen comes next (the menu underneath).
        # By the time this fires, children may already be gone from the DOM
        # (Textual prunes them before the screen's own on_unmount runs), so
        # this is best-effort rather than a query_one that could raise.
        previews = self.query(TerminalImage)
        if previews:
            previews.first().clear_image()
        for pending in self._pending_deletes:
            try:
                self._commit_delete(pending)
            except OSError as exc:
                # The others still go.
                self._report_os_error(f"Could not delete {pending.path.name}", exc)
        self._pending_deletes.clear()

    def _commit_delete(self, pending: PendingDelete) -> None:
        """Remove from disk what `pending` was asked for, and nothing else."""
        if not pending.path.exists():
            # Already gone — nothing to do and nothing to report.
            return
        changed = pending.changed()
        if pending.data.kind == "dir":
            if changed:
                self._notify_left_alone(pending.path)
            else:
                shutil.rmtree(pending.path)
            return
        if pending.path in changed:
            self._notify_left_alone(pending.path)
            return
        pending.path.unlink()
        pdf_path = notebook_path_for(pending.path)
        if pdf_path in changed:
            self._notify_left_alone(pdf_path)
        else:
            pdf_path.unlink(missing_ok=True)

    def _notify_left_alone(self, path: Path) -> None:
        """Something else stands at `path` now, or in it. Not deleting is
        always the recoverable direction. The notification is the app's, not
        this screen's: the screen is leaving."""
        self.app.notify(
            f"{path.name} changed since it was deleted — left alone.",
            severity="warning",
            markup=False,
        )

    def _rebuild_tree(self, select_path: Path | None = None) -> None:
        tree = self.query_one("#inspect-tree", InspectTree)
        tree.clear()
        build_tree(tree, without(walk(self.tree_root, kind=self.kind), self.hidden_paths()))
        tree.focus()
        node = _node_for(tree, select_path) if select_path is not None else None
        if node is not None:
            tree.move_cursor(node)
        self._update_preview(node.data if node is not None else self._cursor_data())

    def _set_mode(self, mode: FileMode) -> None:
        self.mode = mode
        tree = self.query_one("#inspect-tree", InspectTree)
        tree.set_class(mode == "pdf", "mode-pdf")
        tree.set_class(mode == "md", "mode-md")
        tree.set_class(mode == "flashcards", "mode-flashcards")
        self.query_one(ModeBar).mode = mode
        self.query_one(KeyLegend).display = mode != "flashcards"

    @on(Tree.NodeHighlighted)
    def _on_node_highlighted(self, event: Tree.NodeHighlighted[NodeData]) -> None:
        self._update_preview(event.node.data)

    def _show_warnings(self, warnings: list[Warning]) -> None:
        block = self.query_one("#preview-warnings", Static)
        block.display = bool(warnings)
        block.update(warnings_text(warnings) if warnings else "")

    def _show_preview_message(self, text: str | Text) -> None:
        # A `str` is the app's own message; anything quoting the user's tree
        # (file content, an error naming a file) arrives as `literal()`.
        # Always clear, even if no image was showing — harmless when there's
        # nothing to clear, and this is the one path every non-image state
        # (directory, no-PDF, no-poppler, MD mode) funnels through.
        self.query_one("#preview-image", TerminalImage).clear_image()
        self.query_one("#preview-image", TerminalImage).display = False
        message = self.query_one("#preview-message", Static)
        message.display = True
        message.update(text)

    def _show_preview_image(self, png_bytes: bytes, region: Region) -> None:
        self.query_one("#preview-message", Static).display = False
        image = self.query_one("#preview-image", TerminalImage)
        image.display = True
        # A render finishing, or a resize, while a dialog is open: the page
        # waits for `show_page_again`.
        if self._is_on_top():
            image.show_image(png_bytes, region)

    def _apply_if_current(self, generation: int, callback: Callable[[], None]) -> None:
        if generation == self._preview_generation and self.is_attached:
            callback()

    def _preview_content_region(self) -> Region:
        """The preview panel's own content area (inside its border).

        Read off `#preview-body`, not `#preview-image` itself: the container
        is always displayed, so its region is always current, while the image
        widget's `display` is flipped on and off and its `region` can still
        be the stale, pre-layout one right after `display` turns `True`.
        It is the body rather than the whole panel so that a warnings block
        above it shrinks the image instead of pushing it past the border.
        """
        return self.query_one("#preview-body", Vertical).content_region

    def _update_preview(self, data: NodeData | None) -> None:
        if not self.display:
            # Mode 1: whatever asked was overtaken by the change of mode.
            return
        self._preview_data = data
        self._preview_generation += 1
        generation = self._preview_generation

        # Before the mode branch, and MD mode only: in PDF mode the block would
        # displace the rendered page, so the mode shows the page and the
        # file's `⚠` in the tree alone.
        self._show_warnings(data.warnings if data is not None and self.mode == "md" else [])

        if data is None or data.kind == "dir":
            self._show_preview_message(MSG_SELECT_FILE)
            return

        if self.mode == "md":
            try:
                text = read_source(data.path)
            except SourceReadError as exc:
                self._show_preview_message(literal(f"{data.path.name} {exc}"))
                return
            self._show_preview_message(literal(text))
            return

        if self.mode == "flashcards":
            try:
                cards = cards_in(data.path, kind=self.kind)
            except SourceReadError as exc:
                self._show_preview_message(literal(f"{data.path.name} {exc}"))
                return
            self._show_preview_message(count_text(len(cards)) if cards else MSG_NO_CARDS)
            return

        pdf_path = notebook_path_for(data.path)
        if not pdf_path.exists():
            self._show_preview_message(MSG_NO_PDF)
            return

        if not pdftoppm_available():
            self._show_preview_message(MSG_NO_POPPLER)
            return

        if not supports_kitty_graphics():
            self._run_extract_text(generation, pdf_path)
            return

        region = self._preview_content_region()
        cell_w, cell_h = cell_pixel_size()
        width_px = max(region.width * cell_w, 1)
        height_px = max(region.height * cell_h, 1)
        self._run_rasterise(generation, pdf_path, width_px, height_px, region)

    def _run_extract_text(self, generation: int, pdf_path: Path) -> None:
        self._run_preview(
            generation,
            lambda: extract_text(pdf_path),
            lambda text: self._show_preview_message(literal(text)),
        )

    def _run_rasterise(
        self, generation: int, pdf_path: Path, width_px: int, height_px: int, region: Region
    ) -> None:
        self._run_preview(
            generation,
            lambda: self._raster_cache.get_or_rasterise(pdf_path, width_px, height_px),
            lambda png_bytes: self._show_preview_image(png_bytes, region),
        )

    def _run_preview(
        self, generation: int, read: Callable[[], T], show: Callable[[T], None]
    ) -> None:
        """`read` the page in a thread, then `show` it, or why it can't be."""
        # Asked for here: the screen may be closed by the time the page is
        # read, and a view that is on no screen can't find its app.
        app = self.app

        def _worker() -> None:
            try:
                page = read()
            except (subprocess.CalledProcessError, OSError) as exc:
                done = partial(self._show_preview_message, literal(f"Preview failed: {exc}"))
            else:
                done = partial(show, page)
            app.call_from_thread(self._apply_if_current, generation, done)

        app.run_worker(_worker, thread=True, exclusive=True, group="preview")

    @on(Tree.NodeSelected)
    def _on_node_selected(self, event: Tree.NodeSelected[NodeData]) -> None:
        data = event.node.data
        if data is None or data.kind != "file":
            return
        if self.mode == "pdf":
            open_source_pdf(self.app, data.path, kind=self.kind)
        elif self.mode == "md":
            self._open_md(data.path)
        else:
            self._open_flashcards(data.path)

    def _open_flashcards(self, source_path: Path) -> None:
        try:
            cards = cards_in(source_path, kind=self.kind)
        except SourceReadError as exc:
            self.app.notify(f"{source_path.name} {exc}", severity="error", markup=False)
            return
        if not cards:
            self.app.notify(MSG_NO_CARDS, severity="warning")
            return
        self.app.push_screen(FlashcardsMenuScreen(cards, kind=self.kind))

    def _open_md(self, source_path: Path) -> None:
        # nvim is optional (`doctor` says so), so its absence is a message —
        # checked before suspending, so the screen never goes away at all.
        if shutil.which("nvim") is None:
            self.app.notify(MSG_NO_NVIM, severity="warning")
            return
        try:
            mtime_before = source_path.stat().st_mtime
            with self.app.suspend():
                # Real tabs: a row's columns are tab-separated, and an `nvim`
                # configured with `expandtab` would turn a hand-typed Tab into
                # spaces the parser cannot read as columns.
                subprocess.run(NVIM_COMMAND + [str(source_path)])
            mtime_after = source_path.stat().st_mtime
        except (OSError, subprocess.SubprocessError) as exc:
            # `which` succeeding doesn't guarantee the exec does. The editor
            # never ran, so there is nothing to recompile.
            self.app.notify(f"Could not open nvim: {exc}", severity="error", markup=False)
            return

        if mtime_after != mtime_before:
            self._changed = True
            self._compile(source_path)
            # The file the user just edited is re-read, and the whole tree
            # with it: this is the moment the app "enters
            # through" a hand edit. A non-trivial change — a category renamed,
            # added or removed — is on screen because the tree is rebuilt from
            # disk, and a trivial one redraws the same thing, which is what
            # makes it trivial. No before/after comparison is kept.
            self._rebuild_tree(select_path=source_path)
            self._notify_warnings(source_path)

    def _notify_warnings(self, source_path: Path) -> None:
        """Say how many warnings the file now has, if any. The list itself is
        in the preview pane — a notification expires, and a raw line from a
        file is not something to read in one."""
        node = _node_for(self.query_one("#inspect-tree", InspectTree), source_path)
        count = len(node.data.warnings) if node is not None and node.data is not None else 0
        if count:
            noun = "warning" if count == 1 else "warnings"
            self.app.notify(
                f"{source_path.name}: {count} {noun} — see the preview.",
                severity="warning",
                markup=False,
            )

    def _target_dir_for_new_file(self) -> Path:
        """The directory `m` creates into: the cursor's own dir, or its file's parent."""
        tree = self.query_one("#inspect-tree", InspectTree)
        node = tree.cursor_node
        if node is None or node.data is None:
            return self.tree_root
        if node.data.kind == "dir":
            return node.data.path
        return node.data.path.parent

    def action_delete(self) -> None:
        tree = self.query_one("#inspect-tree", InspectTree)
        node = tree.cursor_node
        if node is None or node.data is None or node is tree.root:
            self.app.notify("Nothing to delete here.", severity="warning")
            return

        data = node.data
        # Read before asking, so that what goes is what the dialog names.
        pending = PendingDelete.of(data)
        if pending is None:
            self._notify_not_deleted(f"Could not read {data.path.name}")
            return
        if data.kind == "dir":
            count = pending.file_count
            noun = "file" if count == 1 else "files"
            message = f"Delete {data.path.name}/ and its {count} {noun}?"
        else:
            message = f"Delete {data.path.name}?"

        def _handle(confirmed: bool | None) -> None:
            self._asked_delete = None
            if not confirmed:
                return
            if not pending.path.exists():
                self._notify_not_deleted(f"Could not read {data.path.name}")
                return
            if pending.changed():
                self._notify_not_deleted(f"{data.path.name} has just changed")
                self._rebuild_tree(select_path=data.path)
                return
            self._pending_deletes.append(pending)
            self._changed = True
            self._rebuild_tree()
            self.app.notify(f"Deleted {data.path.name}. Press u to undo.", markup=False)

        self._asked_delete = pending
        self.app.push_screen(ConfirmDialog(message), _handle)

    def _notify_not_deleted(self, why: str) -> None:
        self.app.notify(f"{why} — not deleted.", severity="error", markup=False)

    def action_undo(self) -> None:
        if not self._pending_deletes:
            self.app.notify("Nothing to undo.", severity="warning")
            return
        pending = self._pending_deletes.pop()
        self._changed = True
        self._rebuild_tree()
        self.app.notify(f"Restored {pending.path.name}.", markup=False)

    def action_rename(self) -> None:
        tree = self.query_one("#inspect-tree", InspectTree)
        node = tree.cursor_node
        if node is None or node.data is None or node is tree.root:
            self.app.notify("Nothing to rename here.", severity="warning")
            return

        data = node.data
        current_name = data.path.name if data.kind == "dir" else data.path.stem

        def _handle(new_name: str | None) -> None:
            if not new_name or new_name == current_name or self._refuse_name(new_name):
                return
            try:
                if data.kind == "dir":
                    self._rename_dir(data, new_name)
                else:
                    self._rename_file(data, new_name)
            except OSError as exc:
                self._report_os_error(f"Could not rename {current_name}", exc)
            self._rebuild_tree()

        self.app.push_screen(PromptDialog("New name:", current_name), _handle)

    def _refuse_name(self, name: str) -> bool:
        """Notify and return `True` if `name` can't be a name in the tree —
        before anything touches the filesystem."""
        problem = validate_name(name)
        if problem is None:
            return False
        self.app.notify(problem, severity="error", markup=False)
        return True

    def _report_os_error(self, what: str, exc: OSError) -> None:
        """Validation can't rule out a permissions error, a full disk or a
        race; the screen stays up and says what happened instead."""
        reason = exc.strerror or str(exc)
        self.app.notify(f"{what}: {reason}.", severity="error", markup=False)

    def _rename_dir(self, data: NodeData, new_name: str) -> None:
        new_path = data.path.parent / new_name
        if is_taken(new_path, data.path):
            self.app.notify(f"{new_name} already exists.", severity="error", markup=False)
            return
        old_path = data.path
        unfinished = unfinished_autocompiles(old_path)
        move(old_path, new_path)
        self._follow_rename(old_path, new_path)
        for source_path in unfinished:
            self._compile(new_path / source_path.relative_to(old_path))

    def _rename_file(self, data: NodeData, new_name: str) -> None:
        parent = data.path.parent
        new_md = parent / f"{new_name}.md"
        new_pdf = parent / f"{new_name}.pdf"
        old_pdf = notebook_path_for(data.path)
        if is_taken(new_md, data.path) or is_taken(new_pdf, old_pdf):
            self.app.notify(f"{new_name} already exists.", severity="error", markup=False)
            return

        had_pdf = old_pdf.exists()
        compiles = had_pdf or bool(unfinished_autocompiles(data.path))

        # The new title goes into a copy, whole before anything is renamed: a
        # write that fails leaves the file as it was, name and header both.
        # A symbolic link stays one: the title goes to the file it points to.
        old_path = data.path
        written = old_path.resolve() if old_path.is_symlink() else new_md
        retitled, unreadable = None, None
        try:
            retitled = write_beside(_retitle(read_source(old_path), new_name), written)
        except SourceReadError as exc:
            unreadable = exc
        try:
            if retitled is not None:
                shutil.copymode(old_path, retitled)
            move(old_path, new_md)
            self._follow_rename(old_path, new_md)
            if retitled is not None:
                os.replace(retitled, written)
        except OSError:
            if retitled is not None:
                retitled.unlink(missing_ok=True)
            raise

        if unreadable is not None:
            # The file is renamed; its title can't be rewritten, and a
            # recompile could only fail the same way.
            if had_pdf:
                old_pdf.unlink()
            self.app.notify(
                f"{new_name} was renamed, but its title was left as it is: {unreadable}",
                severity="warning",
                markup=False,
            )
            return

        if compiles:
            old_pdf.unlink(missing_ok=True)
            self._compile(new_md)

    def _follow_rename(self, old_path: Path, new_path: Path) -> None:
        """Follow a rename with every pending delete at or under `old_path`,
        and note it down for mode 1.

        Without this, a rename un-deletes the file in the tree and leaves the
        pending path aimed at whatever later occupies it — so the wrong file is
        the one that goes on leaving the screen.
        """
        for pending in self._pending_deletes:
            pending.remap(old_path, new_path)
        self._changed = True
        self._renames.append((old_path, new_path))

    def action_new_dir(self) -> None:
        def _handle(name: str | None) -> None:
            if not name or self._refuse_name(name):
                return
            new_path = self.tree_root / name
            if new_path.exists():
                self.app.notify(f"{name} already exists.", severity="error", markup=False)
                return
            try:
                new_path.mkdir()
            except OSError as exc:
                self._report_os_error(f"Could not create {name}", exc)
                return
            self._changed = True
            self._rebuild_tree()

        self.app.push_screen(PromptDialog("New directory name:"), _handle)

    def action_new_file(self) -> None:
        target_dir = self._target_dir_for_new_file()

        def _handle(name: str | None) -> None:
            if not name or self._refuse_name(name):
                return
            new_md = target_dir / f"{name}.md"
            new_pdf = target_dir / f"{name}.pdf"
            if new_md.exists() or new_pdf.exists():
                self.app.notify(f"{name} already exists.", severity="error", markup=False)
                return
            try:
                new_md.write_text(f"# {name}\n", encoding="utf-8")
            except OSError as exc:
                self._report_os_error(f"Could not create {name}", exc)
                return
            self._changed = True
            self._compile(new_md)
            self._rebuild_tree()

        self.app.push_screen(PromptDialog("New file name:"), _handle)
