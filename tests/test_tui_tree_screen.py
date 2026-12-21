"""The Tree screen's modes: changing between them, and what one carries over to
the other. What each mode does on its own is in `test_tui_entry_screen.py`
(mode 1), `test_tui_inspect_tree.py` (modes 2 and 3) and
`test_tui_flashcards.py` (mode 4)."""

import asyncio
import threading
from pathlib import Path

import pytest

from vimdiomas.config import Config, LanguageConfig
from vimdiomas.tui.app import VimdiomasApp
from vimdiomas.tui.screens.base import CompileQueue, KeyLegend, ModeBar
from vimdiomas.tui.screens.main_menu import MainMenuScreen
from vimdiomas.tui.screens.panels import Panel
from vimdiomas.tui.screens.tree import TreeScreen


@pytest.fixture
def config(tmp_path):
    config = Config(
        user_name="Nico", root=tmp_path, languages=[LanguageConfig(name="Chinese")]
    )
    vocab = config.tree_root("Chinese") / "Vocabulary"
    vocab.mkdir(parents=True)
    (vocab / "Drinks.md").write_text("# Drinks\n\n## Hot\n\n茶\tcha2\ttea\n", encoding="utf-8")
    (vocab / "Food.md").write_text(
        "# Food\n\n## Meat\n\n牛肉\tniu2rou4\tbeef\n\n## Fruit\n\n苹果\tping2guo3\tapple\n",
        encoding="utf-8",
    )
    return config


@pytest.fixture
def vocab(config):
    return config.tree_root("Chinese") / "Vocabulary"


async def _open(pilot):
    """The Tree screen, opened from the menu the way a user does."""
    await pilot.pause()
    await pilot.app.push_screen(MainMenuScreen("Chinese"))
    await pilot.pause()
    await _press(pilot, "enter")
    assert isinstance(pilot.app.screen, TreeScreen)
    return pilot.app.screen


async def _press(pilot, *keys):
    await pilot.press(*keys)
    await pilot.pause()
    await pilot.pause()


async def _cursor_on(pilot, label):
    """Move the focused tree's cursor to the line reading `label`, opening
    every file on the way."""
    tree = pilot.app.focused
    tree.root.expand_all()
    await pilot.pause()
    for line in range(tree.last_line + 1):
        if str(tree.get_node_at_line(line).label) == label:
            tree.cursor_line = line
            await pilot.pause()
            return tree
    raise AssertionError(f"{label} is not in the tree")


def _shown_panels(screen):
    return [p.id for p in screen.query(Panel) if p.region.width]


def _labels(tree):
    return [str(tree.get_node_at_line(i).label) for i in range(tree.last_line + 1)]


async def test_1_2_3_and_4_change_the_mode_with_the_tree_focused(config):
    async with VimdiomasApp(config).run_test() as pilot:
        screen = await _open(pilot)
        assert screen.mode == "vocabulary"
        assert _shown_panels(screen) == ["tree-panel", "entry-form"]

        for key, mode, panels, tree_id in [
            ("2", "pdf", ["inspect-panel", "preview-panel"], "inspect-tree"),
            ("3", "md", ["inspect-panel", "preview-panel"], "inspect-tree"),
            ("4", "flashcards", ["inspect-panel", "preview-panel"], "inspect-tree"),
            ("1", "vocabulary", ["tree-panel", "entry-form"], "entry-tree"),
            ("3", "md", ["inspect-panel", "preview-panel"], "inspect-tree"),
        ]:
            await _press(pilot, key)
            assert screen.mode == mode
            assert _shown_panels(screen) == panels
            assert pilot.app.focused.id == tree_id
            [bar] = [b for b in screen.query(ModeBar) if b.region.width]
            assert bar.mode == mode


async def test_the_screen_always_opens_in_mode_1(config):
    async with VimdiomasApp(config).run_test() as pilot:
        await _open(pilot)
        await _press(pilot, "3", "q")
        await _press(pilot, "enter")
        assert pilot.app.screen.mode == "vocabulary"


async def test_the_panels_and_the_legend_stay_put_across_modes(config):
    async with VimdiomasApp(config).run_test(size=(120, 40)) as pilot:
        screen = await _open(pilot)
        regions, legends = [], []
        for key in "123":
            await _press(pilot, key)
            regions.append([p.region for p in screen.query(Panel) if p.region.width])
            [legend] = [w for w in screen.query(KeyLegend) if w.region.width]
            assert isinstance(legend.parent, Panel)
            legends.append((legend.region.x, legend.region.bottom))
            # One key per line.
            lines = str(legend.render()).splitlines()
            assert [line.split()[0] for line in lines] == (
                list("druo") if key == "1" else list("drunm")
            )
        assert regions[0] == regions[1] == regions[2]
        assert legends[0] == legends[1] == legends[2]


@pytest.mark.parametrize("width, lines", [(80, 2), (120, 1)])
async def test_the_mode_bar_shows_every_mode_however_narrow(config, width, lines):
    async with VimdiomasApp(config).run_test(size=(width, 40)) as pilot:
        screen = await _open(pilot)
        for key in "1234":
            await _press(pilot, key)
            [bar] = [b for b in screen.query(ModeBar) if b.region.width]
            assert str(bar.render()).split() == "1 Vocabulary 2 PDF 3 MD 4 Flashcards".split()
            shown = str(bar.render()).splitlines()
            assert len(shown) == bar.content_size.height == lines
            assert max(map(len, shown)) <= bar.content_size.width


async def test_the_legend_stays_in_view_under_a_long_tree(config, vocab):
    for number in range(40):
        (vocab / f"U{number}.md").write_text(f"# U{number}\n", encoding="utf-8")
    async with VimdiomasApp(config).run_test() as pilot:
        screen = await _open(pilot)
        for key in "123":
            await _press(pilot, key, "G")
            [legend] = [w for w in screen.query(KeyLegend) if w.region.width]
            assert legend.parent.region.contains_region(legend.region)


async def test_a_category_is_followed_to_its_file_and_back(config):
    async with VimdiomasApp(config).run_test() as pilot:
        screen = await _open(pilot)
        await _cursor_on(pilot, "Fruit")
        await _press(pilot, "2")
        assert screen.inspect.current_file().name == "Food.md"
        # Modes 2 and 3 show files, not categories.
        assert _labels(pilot.app.focused) == ["Files", "Vocabulary", "Drinks", "Food"]

        # Same file: the cursor is where it was.
        await _press(pilot, "1")
        assert pilot.app.focused.cursor_node.data.category_name == "Fruit"

        await _press(pilot, "3")
        await _cursor_on(pilot, "Drinks")
        await _press(pilot, "1")
        assert screen.entry.current_file().name == "Drinks.md"


async def test_a_half_filled_form_survives_a_look_at_another_file(config, vocab):
    async with VimdiomasApp(config).run_test() as pilot:
        screen = await _open(pilot)
        await _cursor_on(pilot, "Fruit")
        screen.query_one("#word").value = "梨"
        await _press(pilot, "2")
        await _cursor_on(pilot, "Food")
        # Even with its own file renamed meanwhile.
        await _press(pilot, "r")
        pilot.app.screen.query_one("#dialog-input").value = "Meals"
        await _press(pilot, "enter")
        await _cursor_on(pilot, "Drinks")
        await _press(pilot, "1")

        assert screen.query_one("#word").value == "梨"
        screen.entry._create_entry()
        await pilot.pause()
        assert "梨\tli2\t" in (vocab / "Meals.md").read_text(encoding="utf-8")


async def test_a_file_deleted_in_mode_2_is_gone_from_mode_1_until_undone(config, vocab):
    async with VimdiomasApp(config).run_test() as pilot:
        await _open(pilot)
        await _press(pilot, "2")
        await _cursor_on(pilot, "Food")
        await _press(pilot, "d")
        await _press(pilot, "y")
        await _press(pilot, "1")
        assert "Food" not in _labels(pilot.app.focused)
        assert (vocab / "Food.md").exists()

        await _press(pilot, "2", "u")
        await _press(pilot, "1")
        assert "Food" in _labels(pilot.app.focused)


async def test_u_only_undoes_its_own_modes_changes(config, vocab):
    async with VimdiomasApp(config).run_test() as pilot:
        await _open(pilot)
        await _cursor_on(pilot, "Hot")
        await _press(pilot, "d")
        await _press(pilot, "y")
        assert "## Hot" not in (vocab / "Drinks.md").read_text(encoding="utf-8")

        await _press(pilot, "2", "u")
        assert "## Hot" not in (vocab / "Drinks.md").read_text(encoding="utf-8")
        await _cursor_on(pilot, "Food")
        await _press(pilot, "d")
        await _press(pilot, "y")

        # Mode 1's undo is the category, not the file deleted after it.
        await _press(pilot, "1", "u")
        assert "## Hot" in (vocab / "Drinks.md").read_text(encoding="utf-8")
        assert "Food" not in _labels(pilot.app.focused)


async def test_a_category_delete_can_be_undone_after_its_file_is_renamed(config, vocab):
    async with VimdiomasApp(config).run_test() as pilot:
        await _open(pilot)
        await _cursor_on(pilot, "Hot")
        await _press(pilot, "d")
        await _press(pilot, "y")
        await _press(pilot, "2", "r")
        pilot.app.screen.query_one("#dialog-input").value = "Beverages"
        await _press(pilot, "enter")
        await _press(pilot, "1", "u")
        assert "## Hot" in (vocab / "Beverages.md").read_text(encoding="utf-8")
        assert not (vocab / "Drinks.md").exists()


async def test_a_category_in_a_deleted_file_is_not_restored(config, vocab):
    async with VimdiomasApp(config).run_test() as pilot:
        await _open(pilot)
        await _cursor_on(pilot, "Hot")
        await _press(pilot, "d")
        await _press(pilot, "y")
        await _press(pilot, "2", "d")
        await _press(pilot, "y")
        await _press(pilot, "1", "u")
        # Writing it would also have kept the file from being deleted.
        assert [n.message for n in pilot.app._notifications][-1] == "Nothing to undo."
        await _press(pilot, "q")
    assert not (vocab / "Drinks.md").exists()


async def test_the_page_of_mode_2_is_redrawn_when_a_create_finishes_compiling(
    config, vocab, monkeypatch
):
    """Create and go straight to mode 2: the compile ends after the preview
    has looked for the PDF."""
    release = threading.Event()

    def _slow_compile(source, pdf, **kwargs):
        release.wait(10)
        pdf.write_bytes(b"%PDF")

    inspect = "vimdiomas.tui.screens.inspect"
    monkeypatch.setattr("vimdiomas.tui.screens.base.compile_file", _slow_compile)
    monkeypatch.setattr(f"{inspect}.pdftoppm_available", lambda: True)
    monkeypatch.setattr(f"{inspect}.supports_kitty_graphics", lambda: False)
    monkeypatch.setattr(f"{inspect}.extract_text", lambda pdf: "the new page")
    async with VimdiomasApp(config).run_test() as pilot:
        screen = await _open(pilot)
        await _cursor_on(pilot, "Hot")
        screen.query_one("#word").value = "咖啡"
        screen.entry._create_entry()
        await _press(pilot, "escape", "2")  # out of the word field first
        message = screen.query_one("#preview-message")
        assert str(message.render()) == "No compiled PDF for this file."

        release.set()
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()
        assert str(message.render()) == "the new page"


async def test_a_file_deleted_while_it_compiles_leaves_no_pdf(config, vocab, monkeypatch):
    release = threading.Event()

    def _slow_compile(source, pdf, **kwargs):
        release.wait(10)
        pdf.write_bytes(b"%PDF")

    monkeypatch.setattr("vimdiomas.tui.screens.base.compile_file", _slow_compile)
    async with VimdiomasApp(config).run_test() as pilot:
        screen = await _open(pilot)
        await _cursor_on(pilot, "Hot")
        screen.query_one("#word").value = "咖啡"
        screen.entry._create_entry()
        await _press(pilot, "escape", "2", "d")
        await _press(pilot, "y")
        await _press(pilot, "q")
        assert not (vocab / "Drinks.md").exists()

        release.set()
        await pilot.app.workers.wait_for_complete()
        assert not (vocab / "Drinks.pdf").exists()


def test_the_compile_queue_compiles_a_file_once_for_the_changes_waiting():
    queue, done = CompileQueue(), []
    food, drinks = Path("Food.md"), Path("Drinks.md")
    for path in (food, food, drinks):
        queue.ask(path)
    for path in (food, food, drinks):
        queue.run(path, lambda path=path: done.append(path))
    assert done == [food, drinks]


def test_the_compile_queue_compiles_again_for_a_change_made_meanwhile():
    queue, done = CompileQueue(), []
    food = Path("Food.md")

    def _changed_while_compiling():
        done.append("old")
        queue.ask(food)

    queue.ask(food)
    queue.run(food, _changed_while_compiling)
    queue.run(food, lambda: done.append("new"))
    assert done == ["old", "new"]


# -- A rename while a file is being compiled --------------------------------


@pytest.fixture
def held_pandoc(monkeypatch):
    """pandoc waits for `release`, then does what the real one does: it
    creates the directory of its output if that isn't there."""
    started, release = threading.Event(), threading.Event()

    def _run(args, **kwargs):
        started.set()
        release.wait(10)
        output = Path(args[args.index("-o") + 1])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"%PDF new")

    monkeypatch.setattr("vimdiomas.compile.subprocess.run", _run)
    yield started, release
    release.set()


async def _rename_to(pilot, name):
    await _press(pilot, "r")
    pilot.app.screen.query_one("#dialog-input").value = name
    await _press(pilot, "enter")


async def test_a_directory_renamed_during_a_compile_gets_the_new_pdf(config, vocab, held_pandoc):
    started, release = held_pandoc
    (vocab / "Drinks.pdf").write_bytes(b"%PDF old")
    async with VimdiomasApp(config).run_test() as pilot:
        screen = await _open(pilot)
        await _cursor_on(pilot, "Hot")
        screen.query_one("#word").value = "咖啡"
        screen.entry._create_entry()
        assert await asyncio.to_thread(started.wait, 5)
        await _press(pilot, "escape", "3")
        await _cursor_on(pilot, "Vocabulary")
        await _rename_to(pilot, "Words")

        release.set()
        await pilot.app.workers.wait_for_complete()
        assert (vocab.parent / "Words" / "Drinks.pdf").read_bytes() == b"%PDF new"
        assert not vocab.exists()


async def test_a_new_file_renamed_during_its_first_compile_gets_a_pdf(config, vocab, held_pandoc):
    started, release = held_pandoc
    async with VimdiomasApp(config).run_test() as pilot:
        await _open(pilot)
        await _press(pilot, "3")
        await _cursor_on(pilot, "Drinks")
        await _press(pilot, "m")
        pilot.app.screen.query_one("#dialog-input").value = "New"
        await _press(pilot, "enter")
        assert await asyncio.to_thread(started.wait, 5)
        await _cursor_on(pilot, "New")
        await _rename_to(pilot, "Newer")

        release.set()
        await pilot.app.workers.wait_for_complete()
        assert (vocab / "Newer.pdf").exists()
        assert not (vocab / "New.pdf").exists()


def test_the_compile_queue_names_what_is_unfinished_under_a_path():
    queue, seen = CompileQueue(), []
    food, drinks, other = Path("Vocab/Food.md"), Path("Vocab/Drinks.md"), Path("Vocab2/Food.md")
    for path in (food, drinks, other):
        queue.ask(path)
    queue.run(food, lambda: seen.extend(queue.unfinished(Path("Vocab"))))
    assert seen == [drinks, food]
    assert queue.unfinished(Path("Vocab")) == [drinks]


# -- Leaving while the page of mode 2 is being read -------------------------


@pytest.mark.parametrize("fails", [False, True])
@pytest.mark.parametrize("kitty", [False, True])
async def test_q_while_the_page_is_being_read_goes_back(config, vocab, monkeypatch, kitty, fails):
    started, release = threading.Event(), threading.Event()

    def _slow_page(*args):
        started.set()
        release.wait(10)
        if fails:
            raise OSError("no page")
        return b"png" if kitty else "text"

    inspect = "vimdiomas.tui.screens.inspect"
    monkeypatch.setattr(f"{inspect}.pdftoppm_available", lambda: True)
    monkeypatch.setattr(f"{inspect}.supports_kitty_graphics", lambda: kitty)
    monkeypatch.setattr(f"{inspect}.extract_text", _slow_page)
    monkeypatch.setattr(f"{inspect}.RasterCache.get_or_rasterise", _slow_page)
    (vocab / "Drinks.pdf").write_bytes(b"%PDF")
    async with VimdiomasApp(config).run_test() as pilot:
        await _open(pilot)
        await _cursor_on(pilot, "Hot")
        await _press(pilot, "2")
        assert await asyncio.to_thread(started.wait, 5)
        await _press(pilot, "q")

        release.set()
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(pilot.app.screen, MainMenuScreen)
