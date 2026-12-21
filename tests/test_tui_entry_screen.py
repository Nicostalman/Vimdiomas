import time
from pathlib import Path

import pytest

from vimdiomas.config import NotebookConfig
from vimdiomas.languages import ALPHABETICAL, CHARACTER_PHONETIC, LanguageKind
from vimdiomas.parser import parse
from vimdiomas.models import Entry, Explanation
from vimdiomas.tui.screens.entry import EntryTree, explanation_paragraphs
from vimdiomas.tui.screens.panels import ClickToggle, ExplanationField, Panel, SelectField
from vimdiomas.tui.screens.tree import TreeScreen
from textual import events
from textual.app import App
from textual.widgets import Button, Input


HANZI_SOURCE = "com.apple.inputmethod.SCIM.ITABC"
TRANSLATION_SOURCE = "com.apple.keylayout.USInternational-PC"


class _HostApp(App):
    def __init__(
        self,
        tree_root: Path,
        language: str = "Chinese",
        input_method: str = HANZI_SOURCE,
        translation_input_method: str = TRANSLATION_SOURCE,
        kind: LanguageKind = CHARACTER_PHONETIC,
    ) -> None:
        super().__init__()
        self._config = NotebookConfig(
            tree_root=tree_root,
            language=language,
            kind=kind,
            input_method=input_method,
            translation_input_method=translation_input_method,
        )

    def on_mount(self) -> None:
        self.push_screen(TreeScreen(self._config))


class _Calls:
    """A view onto the recorded `switch_to` arguments, counting only the
    ones for a given source — the switch used to be two separate functions
    and is now one config-driven call, so the tests
    that predate it keep asserting per-source with no rewrite."""

    def __init__(self, recorded: list[str], source_id: str) -> None:
        self._recorded = recorded
        self._source_id = source_id

    def __eq__(self, other) -> bool:
        return [1 for call in self._recorded if call == self._source_id] == other

    def __repr__(self) -> str:
        return repr([1 for call in self._recorded if call == self._source_id])


def _find_all(node, kind):
    results = []
    if node.data is not None and node.data.kind == kind:
        results.append(node)
    for child in node.children:
        results.extend(_find_all(child, kind))
    return results


def _find_one(node, kind, file_name=None, category_name=None):
    matches = _find_all(node, kind)
    if file_name is not None:
        matches = [n for n in matches if n.data.file_path.name == file_name]
    if category_name is not None:
        matches = [n for n in matches if n.data.category_name == category_name]
    return matches[0]


def _select(tree, node):
    """Move the cursor to `node`, expanding its ancestors first.

    File nodes start collapsed, so a node under one isn't in the tree's
    rendered lines until its parent is expanded — `Tree.move_cursor` on a
    hidden node silently resets the cursor instead of moving it.
    """
    ancestor = node.parent
    while ancestor is not None:
        ancestor.expand()
        ancestor = ancestor.parent
    # `expand()` only invalidates Tree's cached lines; `move_cursor` reads
    # `node._line` directly rather than forcing a rebuild, so force one here
    # or the node's line is still the stale -1 from before it was visible.
    tree._invalidate()
    _ = tree._tree_lines
    tree.move_cursor(node)


@pytest.fixture
def source_tree(tmp_path):
    vocab = tmp_path / "Vocabulary"
    vocab.mkdir()
    (vocab / "Food.md").write_text(
        "# Food\n\n苹果\tping2guo3\tapple\n\n## Meat\n\n牛肉\tniu2rou4\tbeef\n\n"
        "## Tags\n\n#food\n",
        encoding="utf-8",
    )
    (vocab / "NoUncat.md").write_text(
        "# NoUncat\n\n## OnlyCat\n\n字\tzi4\tcharacter\n", encoding="utf-8"
    )
    return tmp_path


@pytest.fixture
def grammar_tree(tmp_path):
    """A tree with a vocabulary file and a file of grammar categories, for
    the explanation-field tests. `Conjunctions` mixes entries with an
    explanation between them."""
    vocab = tmp_path / "Vocabulary"
    vocab.mkdir()
    (vocab / "V.md").write_text(
        "# V\n\n再见\tzai4jian4\tbye\n\n## Greetings\n\n你好\tni3hao3\thello\n",
        encoding="utf-8",
    )

    grammar = tmp_path / "Grammar"
    grammar.mkdir()
    (grammar / "G.md").write_text(
        "# G\n\n"
        "## Conjunctions [grammar]\n\n"
        "...\t\tellipsis\n\n"
        "A copulative conjunction joins.\n\n"
        "和\the2\tand\n\n"
        "## Empty Category [grammar]\n",
        encoding="utf-8",
    )
    return tmp_path


async def test_tree_structure(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)

        food_uncat = _find_one(tree.root, "uncategorized", file_name="Food.md")
        assert food_uncat is not None

        food_categories = [
            n.data.category_name for n in _find_all(tree.root, "category") if n.data.file_path.name == "Food.md"
        ]
        assert food_categories == ["Meat"]

        # (uncategorized) is offered for every file, even one with no loose entries
        no_uncat_file = _find_one(tree.root, "uncategorized", file_name="NoUncat.md")
        assert no_uncat_file is not None

        # (new category) always present, last, for every file
        food_node = next(
            n for n in _find_all(tree.root, "file") if n.data.file_path.name == "Food.md"
        )
        labels = [str(c.label) for c in food_node.children]
        assert labels == ["(uncategorized)", "Meat", "(new category)"]


async def test_file_nodes_start_collapsed_and_expand_on_enter(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        food_node = next(
            n for n in _find_all(tree.root, "file") if n.data.file_path.name == "Food.md"
        )
        assert food_node.is_expanded is False

        tree.move_cursor(food_node)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        assert food_node.is_expanded is True
        # the cursor stays on the file node, it doesn't jump to a child
        assert tree.cursor_node is food_node


async def test_tree_root_reads_language_notebook(source_tree):
    app = _HostApp(source_tree, language="German")
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        assert str(tree.root.label) == "German notebook"


async def test_directory_and_file_are_not_targets(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        file_node = next(n for n in _find_all(tree.root, "file") if n.data.file_path.name == "Food.md")
        _select(tree, file_node)
        await pilot.pause()
        assert pilot.app.screen.entry._active_target is None


async def test_off_target_disables_form_and_shows_warning(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        file_node = next(n for n in _find_all(tree.root, "file") if n.data.file_path.name == "Food.md")
        _select(tree, file_node)
        await pilot.pause()

        screen = pilot.app.screen.entry
        assert screen.query_one("#target-warning").display is True
        assert screen.query_one("#category-name", Input).display is False
        for field_id in ("word", "translation", "note"):
            assert screen.query_one(f"#{field_id}", Input).disabled is True
        assert screen.query_one("#create-button", Button).disabled is True


async def test_valid_target_hides_warning_and_enables_form(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()

        screen = pilot.app.screen.entry
        assert screen.query_one("#target-warning").display is False
        for field_id in ("word", "translation", "note"):
            assert screen.query_one(f"#{field_id}", Input).disabled is False
        assert screen.query_one("#create-button", Button).disabled is False


async def test_enter_on_category_focuses_form(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert pilot.app.focused.id == "word"
        assert pilot.app.screen.query_one("#category-name").display is False


async def test_new_category_shows_category_name_field(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        new_cat = _find_one(tree.root, "new_category", file_name="Food.md")
        _select(tree, new_cat)
        await pilot.pause()
        assert pilot.app.screen.query_one("#category-name").display is True
        await pilot.press("enter")
        await pilot.pause()
        assert pilot.app.focused.id == "category-name"


async def test_capital_l_from_tree_panel_lands_in_form(source_tree):
    # H/L only switch panels when focus starts on the panel itself - a
    # focused Input intercepts every printable character (H and L included)
    # for itself, so the letter keys can only ever move focus *into* the
    # form, never back out of it, and only work from the tree *panel*, not
    # the tree's own content (see test_capital_h_from_tree_panel_does_nothing
    # here, and test_tui_navigation.py for shift on a tree).
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        panel = pilot.app.screen.query_one("#tree-panel", Panel)
        assert pilot.app.focused is panel

        await pilot.press("L")
        await pilot.pause()
        assert pilot.app.focused.id == "word"


async def test_capital_h_from_tree_panel_does_nothing(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        panel = pilot.app.screen.query_one("#tree-panel", Panel)
        assert pilot.app.focused is panel

        await pilot.press("H")
        await pilot.pause()
        assert pilot.app.focused is panel


async def test_shift_left_from_form_input_does_not_switch_panel(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert pilot.app.focused.id == "word"
        await pilot.press("shift+left")
        await pilot.pause()
        assert pilot.app.focused.id == "word"


async def test_shift_right_from_tree_panel_lands_in_form(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        panel = pilot.app.screen.query_one("#tree-panel", Panel)
        assert pilot.app.focused is panel

        await pilot.press("shift+right")
        await pilot.pause()
        assert pilot.app.focused.id == "word"


async def test_escape_defocuses_field_to_the_panel(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert pilot.app.focused.id == "word"

        await pilot.press("escape")
        await pilot.pause()
        panel = pilot.app.screen.query_one("#entry-form", Panel)
        assert pilot.app.focused is panel


async def test_shift_left_from_defocused_panel_focuses_tree(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()

        await pilot.press("shift+left")
        await pilot.pause()
        assert pilot.app.focused is tree


async def test_tab_from_defocused_panel_focuses_first_field(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("tab")  # move off hanzi first, to prove tab-from-panel resets to it
        await pilot.pause()
        assert pilot.app.focused.id == "translation"

        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("tab")
        await pilot.pause()
        assert pilot.app.focused.id == "word"


async def test_tab_from_tree_panel_focuses_the_tree(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        panel = pilot.app.screen.query_one("#tree-panel", Panel)
        assert pilot.app.focused is panel

        await pilot.press("tab")
        await pilot.pause()
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        assert pilot.app.focused is tree


async def test_enter_on_form_panel_lands_in_first_field(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        panel = pilot.app.screen.query_one("#entry-form", Panel)
        assert pilot.app.focused is panel

        await pilot.press("enter")
        await pilot.pause()
        assert pilot.app.focused.id == "word"


async def test_shift_right_with_no_target_rests_on_form_panel(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        file_node = next(n for n in _find_all(tree.root, "file") if n.data.file_path.name == "Food.md")
        _select(tree, file_node)
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        tree_panel = pilot.app.screen.query_one("#tree-panel", Panel)
        assert pilot.app.focused is tree_panel

        await pilot.press("shift+right")
        await pilot.pause()
        form_panel = pilot.app.screen.query_one("#entry-form", Panel)
        assert pilot.app.focused is form_panel


async def test_capital_h_typed_into_field_is_text(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("tab")
        await pilot.pause()
        assert pilot.app.focused.id == "translation"

        await pilot.press("H")
        await pilot.pause()
        assert pilot.app.screen.query_one("#translation").value == "H"
        assert pilot.app.focused.id == "translation"


async def test_escape_from_hanzi_switches_input_method_back(source_tree, monkeypatch):
    switched = []
    monkeypatch.setattr("vimdiomas.tui.screens.entry.switch_to", switched.append)
    pinyin_calls = _Calls(switched, HANZI_SOURCE)
    english_calls = _Calls(switched, TRANSLATION_SOURCE)

    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()
        assert pilot.app.focused.id == "word"
        assert pinyin_calls == [1]
        assert english_calls == []

        await pilot.press("escape")
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()
        panel = pilot.app.screen.query_one("#entry-form", Panel)
        assert pilot.app.focused is panel
        assert english_calls == [1]


async def test_q_types_into_a_focused_input(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert pilot.app.focused.id == "word"
        await pilot.press("q")
        await pilot.pause()
        assert pilot.app.screen.query_one("#word").value == "q"
        assert pilot.app.focused.id == "word"


async def test_tab_cycles_and_wraps_without_category_field(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        expected = ["word", "translation", "note", "create-button", "word"]
        for expected_id in expected:
            assert pilot.app.focused.id == expected_id
            await pilot.press("tab")
            await pilot.pause()


async def test_new_category_hides_word_fields(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        new_cat = _find_one(tree.root, "new_category", file_name="Food.md")
        _select(tree, new_cat)
        await pilot.pause()

        screen = pilot.app.screen.entry
        assert screen.query_one("#category-name", Input).display is True
        for field_id in ("word", "reading", "translation", "note"):
            assert screen.query_one(f"#{field_id}", Input).display is False


async def test_tab_cycles_through_the_new_category_fields(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        new_cat = _find_one(tree.root, "new_category", file_name="Food.md")
        _select(tree, new_cat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        expected = ["category-name", "category-type", "create-button", "category-name"]
        for expected_id in expected:
            assert pilot.app.focused.id == expected_id
            await pilot.press("tab")
            await pilot.pause()


async def test_hanzi_prefills_pinyin(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        hanzi = pilot.app.screen.query_one("#word")
        pinyin = pilot.app.screen.query_one("#reading")

        hanzi.value = "牛"
        await pilot.pause()
        assert pinyin.value == "niu2"

        hanzi.value = "牛肉"
        await pilot.pause()
        assert pinyin.value == "niu2rou4"


async def test_pinyin_field_is_skipped_by_tab(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        await pilot.press("tab")
        await pilot.pause()
        assert pilot.app.focused.id == "translation"


async def test_create_appends_entry_to_existing_category(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()

        pilot.app.screen.query_one("#word").value = "猪肉"
        pilot.app.screen.query_one("#reading").value = "zhu1rou4"
        pilot.app.screen.query_one("#translation").value = "pork"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        path = source_tree / "Vocabulary" / "Food.md"
        deck, warnings = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
        assert warnings == []
        meat_category = next(c for c in deck.categories if c.name == "Meat")
        assert [e.word for e in meat_category.entries] == ["牛肉", "猪肉"]

        # form cleared, selection kept
        assert pilot.app.screen.query_one("#word").value == ""
        assert tree.cursor_node.label == "Meat" or str(tree.cursor_node.label) == "Meat"


async def test_create_with_new_category_name_moves_cursor_and_accepts_followup(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        new_cat = _find_one(tree.root, "new_category", file_name="Food.md")
        _select(tree, new_cat)
        await pilot.pause()

        pilot.app.screen.query_one("#category-name").value = "Vegetables"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert pilot.app.screen.entry._active_target.kind == "category"
        assert pilot.app.screen.entry._active_target.category_name == "Vegetables"
        assert str(tree.cursor_node.label) == "Vegetables"
        assert pilot.app.screen.query_one("#category-name").display is False
        # focus moves into the now-visible form's first field, not left on
        # the Create button that was just pressed
        assert pilot.app.focused.id == "word"

        path = source_tree / "Vocabulary" / "Food.md"
        deck, warnings = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
        assert warnings == []
        vegetables = next(c for c in deck.categories if c.name == "Vegetables")
        assert vegetables.entries == []

        # the normal add-word form takes over for a follow-up entry
        pilot.app.screen.query_one("#word").value = "番茄"
        pilot.app.screen.query_one("#reading").value = "fan1qie2"
        pilot.app.screen.query_one("#translation").value = "tomato"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        deck, warnings = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
        assert warnings == []
        vegetables = next(c for c in deck.categories if c.name == "Vegetables")
        assert [e.word for e in vegetables.entries] == ["番茄"]


async def test_create_with_empty_category_name_is_a_no_op(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        new_cat = _find_one(tree.root, "new_category", file_name="NoUncat.md")
        _select(tree, new_cat)
        await pilot.pause()

        path = source_tree / "Vocabulary" / "NoUncat.md"
        before = path.read_text(encoding="utf-8")

        for blank_name in ("", "   "):
            pilot.app.screen.query_one("#category-name").value = blank_name
            pilot.app.screen.entry._create_entry()
            await pilot.pause()

            assert path.read_text(encoding="utf-8") == before
            assert pilot.app.screen.entry._active_target.kind == "new_category"
            assert str(tree.cursor_node.label) == "(new category)"


async def test_note_field_is_written(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()

        pilot.app.screen.query_one("#word").value = "鸡肉"
        pilot.app.screen.query_one("#reading").value = "ji1rou4"
        pilot.app.screen.query_one("#translation").value = "chicken"
        pilot.app.screen.query_one("#note").value = "a note"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        path = source_tree / "Vocabulary" / "Food.md"
        deck, _ = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
        meat_category = next(c for c in deck.categories if c.name == "Meat")
        chicken = next(e for e in meat_category.entries if e.word == "鸡肉")
        assert chicken.note == "a note"


async def test_twenty_consecutive_creates_without_tree_navigation(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()

        for i in range(20):
            pilot.app.screen.query_one("#word").value = f"字{i}"
            pilot.app.screen.query_one("#reading").value = f"zi{i % 4 + 1}"
            pilot.app.screen.query_one("#translation").value = f"word {i}"
            pilot.app.screen.entry._create_entry()
            await pilot.pause()

        path = source_tree / "Vocabulary" / "Food.md"
        deck, warnings = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
        assert warnings == []
        meat_category = next(c for c in deck.categories if c.name == "Meat")
        # original 牛肉 plus 20 new entries
        assert len(meat_category.entries) == 21


async def test_create_compiles_the_file(source_tree, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "vimdiomas.tui.screens.base.compile_file",
        lambda src, dst, **kwargs: calls.append((src, dst)),
    )

    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()

        pilot.app.screen.query_one("#word").value = "猪肉"
        pilot.app.screen.query_one("#reading").value = "zhu1rou4"
        pilot.app.screen.query_one("#translation").value = "pork"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        await pilot.app.workers.wait_for_complete()

        source_path = source_tree / "Vocabulary" / "Food.md"
        notebook_path = source_tree / "Vocabulary" / "Food.pdf"
        assert calls == [(source_path, notebook_path)]


async def test_leaving_the_screen_compiles_nothing(source_tree, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "vimdiomas.tui.screens.base.compile_file",
        lambda src, dst, **kwargs: calls.append((src, dst)),
    )

    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        tree.focus()
        await pilot.pause()
        await pilot.press("q")
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()

        assert calls == []


async def test_each_changed_file_is_compiled(source_tree, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "vimdiomas.tui.screens.base.compile_file",
        lambda src, dst, **kwargs: calls.append((src, dst)),
    )

    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)

        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        pilot.app.screen.query_one("#word").value = "猪肉"
        pilot.app.screen.query_one("#reading").value = "zhu1rou4"
        pilot.app.screen.query_one("#translation").value = "pork"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        only_cat = _find_one(tree.root, "category", file_name="NoUncat.md", category_name="OnlyCat")
        _select(tree, only_cat)
        await pilot.pause()
        pilot.app.screen.query_one("#word").value = "书"
        pilot.app.screen.query_one("#reading").value = "shu1"
        pilot.app.screen.query_one("#translation").value = "book"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        await pilot.app.workers.wait_for_complete()

        compiled_sources = {src for src, _ in calls}
        assert compiled_sources == {
            source_tree / "Vocabulary" / "Food.md",
            source_tree / "Vocabulary" / "NoUncat.md",
        }


async def test_autocompile_failure_notifies(source_tree, monkeypatch):
    import subprocess

    def _raise(src, dst, **kwargs):
        raise subprocess.CalledProcessError(1, ["pandoc"])

    monkeypatch.setattr("vimdiomas.tui.screens.base.compile_file", _raise)

    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        notifications = []
        monkeypatch.setattr(pilot.app, "notify", lambda *a, **k: notifications.append((a, k)))

        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        pilot.app.screen.query_one("#word").value = "猪肉"
        pilot.app.screen.query_one("#reading").value = "zhu1rou4"
        pilot.app.screen.query_one("#translation").value = "pork"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        await pilot.app.workers.wait_for_complete()

        error_notifications = [(a, k) for a, k in notifications if k.get("severity") == "error"]
        assert len(error_notifications) == 1
        args, _ = error_notifications[0]
        assert "Food.md" in args[0]


async def test_hanzi_focus_and_blur_switch_input_method(source_tree, monkeypatch):
    switched = []
    monkeypatch.setattr("vimdiomas.tui.screens.entry.switch_to", switched.append)
    pinyin_calls = _Calls(switched, HANZI_SOURCE)
    english_calls = _Calls(switched, TRANSLATION_SOURCE)

    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()
        assert pilot.app.focused.id == "word"
        assert pinyin_calls == [1]
        assert english_calls == []

        pilot.app.screen.query_one("#translation").focus()
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()
        assert pinyin_calls == [1]
        assert english_calls == [1]


async def test_os_focus_roundtrip_does_not_reswitch_input_method(source_tree, monkeypatch):
    # Regression: switching the input source itself (via macism, which
    # simulates the OS hotkey) makes the terminal briefly lose and regain OS
    # focus. Textual reports that round trip as an AppBlur/AppFocus pair,
    # which unfocuses and refocuses whatever widget currently has focus —
    # without HanziInput's from_app_focus/app_focus guards, that would
    # re-trigger the switch and loop forever (only escaping the field broke
    # the loop by moving focus elsewhere).
    switched = []
    monkeypatch.setattr("vimdiomas.tui.screens.entry.switch_to", switched.append)
    pinyin_calls = _Calls(switched, HANZI_SOURCE)
    english_calls = _Calls(switched, TRANSLATION_SOURCE)

    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()
        assert pilot.app.focused.id == "word"
        assert pinyin_calls == [1]

        pilot.app.post_message(events.AppBlur())
        await pilot.pause()
        pilot.app.post_message(events.AppFocus())
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()

        assert pilot.app.focused.id == "word"
        assert pinyin_calls == [1]
        assert english_calls == []


async def test_a_fast_os_focus_roundtrip_keeps_the_hanzi_input_method(source_tree, monkeypatch):
    """The window is back before the field hears that it lost focus, so
    `app_focus` is already true by then: still not the user leaving it."""
    switched = []
    monkeypatch.setattr("vimdiomas.tui.screens.entry.switch_to", switched.append)
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        await _on_meat(pilot)
        await pilot.press("enter")
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()

        for _ in range(5):
            pilot.app.post_message(events.AppBlur())
            pilot.app.post_message(events.AppFocus())
            await pilot.pause()
        await pilot.app.workers.wait_for_complete()

        assert pilot.app.focused.id == "word"
        assert switched == [HANZI_SOURCE]


async def test_the_last_input_method_asked_for_is_the_one_left_on(source_tree, monkeypatch):
    """Each switch is a process that takes a while: two at once could finish
    in either order. The one to the translation's is the slow one here."""
    delays = iter([0, 0.3, 0])
    current = []

    def slow_switch(source_id):
        time.sleep(next(delays, 0))
        current.append(source_id)

    monkeypatch.setattr("vimdiomas.tui.screens.entry.switch_to", slow_switch)
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        await _on_meat(pilot)
        for field_id in ("word", "translation", "word"):
            pilot.app.screen.query_one(f"#{field_id}").focus()
            await pilot.pause()
        await pilot.app.workers.wait_for_complete()

        assert current[-1] == HANZI_SOURCE


async def test_unconfigured_language_switches_nothing(source_tree, monkeypatch):
    """With no input methods in the config — the only real case being a
    machine with none enabled — focusing hanzi must not reach the platform
    layer at all. Patched one level deeper than the other
    input-method tests, at `input_method`'s own call into the platform, so
    the no-op is verified end to end rather than at the screen's boundary.
    """
    switched = []
    monkeypatch.setattr("vimdiomas.input_method.switch_input_source", switched.append)

    app = _HostApp(source_tree, input_method="", translation_input_method="")
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()
        assert pilot.app.focused.id == "word"

        pilot.app.screen.query_one("#translation").focus()
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()

        assert switched == []


# -- grammar categories: the explanation and the block of 3 ----------------


def _g_items(grammar_tree):
    """`Conjunctions`' entries and explanations, freshly read."""
    path = grammar_tree / "Grammar" / "G.md"
    deck, warnings = parse(path.read_text(encoding="utf-8"), "G", kind=CHARACTER_PHONETIC)
    assert warnings == []
    return deck.categories[0].entries


async def _select_conjunctions(pilot):
    tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
    _select(tree, _find_one(tree.root, "category", file_name="G.md", category_name="Conjunctions"))
    await pilot.pause()


async def test_vocabulary_category_has_no_explanation_field(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        greetings = _find_one(tree.root, "category", file_name="V.md", category_name="Greetings")
        _select(tree, greetings)
        await pilot.pause()
        assert pilot.app.screen.query_one("#explanation", ExplanationField).display is False


async def test_grammar_category_shows_the_explanation_field_above_the_block_of_3(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        await _select_conjunctions(pilot)
        screen = pilot.app.screen.entry
        field = screen.query_one("#explanation", ExplanationField)
        assert field.display is True
        assert field.disabled is False
        assert field.value == ""
        for field_id in ("word", "reading", "translation"):
            assert screen.query_one(f"#{field_id}").display is True
        assert screen.query_one("#note").display is False
        assert field.region.y < screen.query_one("#word").region.y


async def test_grammar_uncategorized_and_new_category_have_no_explanation_field(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)

        uncat = _find_one(tree.root, "uncategorized", file_name="G.md")
        _select(tree, uncat)
        await pilot.pause()
        assert pilot.app.screen.query_one("#explanation", ExplanationField).display is False

        new_category = _find_one(tree.root, "new_category", file_name="G.md")
        _select(tree, new_category)
        await pilot.pause()
        assert pilot.app.screen.query_one("#explanation", ExplanationField).display is False


async def test_a_block_of_3_alone_is_appended_to_the_end_of_the_category(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        await _select_conjunctions(pilot)
        pilot.app.screen.query_one("#word").value = "也"
        pilot.app.screen.query_one("#reading").value = "ye3"
        pilot.app.screen.query_one("#translation").value = "also"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        items = _g_items(grammar_tree)
        assert [getattr(item, "word", None) for item in items] == ["...", None, "和", "也"]
        assert "也 added successfully!" in [n.message for n in pilot.app._notifications]


async def test_an_explanation_alone_is_appended_to_the_end_of_the_category(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        await _select_conjunctions(pilot)
        pilot.app.screen.query_one("#explanation").value = "Used to list things."
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _g_items(grammar_tree)[-1] == Explanation("Used to list things.")
        assert "Explanation added successfully!" in [n.message for n in pilot.app._notifications]
        # The form is cleared for the next one.
        assert pilot.app.screen.query_one("#explanation").value == ""


async def test_an_explanation_and_a_block_of_3_are_appended_in_that_order(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        await _select_conjunctions(pilot)
        screen = pilot.app.screen.entry
        screen.query_one("#explanation").value = "Contrast."
        screen.query_one("#word").value = "但是"
        screen.query_one("#reading").value = "dan4shi4"
        screen.query_one("#translation").value = "but"
        screen._create_entry()
        await pilot.pause()

        *_, explanation, entry = _g_items(grammar_tree)
        assert explanation == Explanation("Contrast.")
        assert entry == Entry("但是", "dan4shi4", "but")
        assert "Explanation and 但是 added successfully!" in [
            n.message for n in pilot.app._notifications
        ]
        for field_id in ("explanation", "word", "reading", "translation", "note"):
            assert screen.query_one(f"#{field_id}").value == ""

    text = (grammar_tree / "Grammar" / "G.md").read_text(encoding="utf-8")
    assert "和\the2\tand\n\nContrast.\n\n但是\tdan4shi4\tbut\n" in text


async def test_neither_an_explanation_nor_a_word_writes_nothing(grammar_tree):
    app = _HostApp(grammar_tree)
    path = grammar_tree / "Grammar" / "G.md"
    before = path.read_bytes()
    async with app.run_test() as pilot:
        await _select_conjunctions(pilot)
        pilot.app.screen.query_one("#explanation").value = "  \n\n "
        pilot.app.screen.query_one("#translation").value = "orphan"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert path.read_bytes() == before
        assert not path.with_suffix(".pdf").exists()


async def test_a_blank_line_in_the_explanation_starts_a_second_one(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        await _select_conjunctions(pilot)
        pilot.app.screen.query_one("#explanation").value = "One line\nwrapped.\n\nAnother."
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _g_items(grammar_tree)[-2:] == [
            Explanation("One line wrapped."),
            Explanation("Another."),
        ]


async def test_an_explanation_starting_with_a_hash_is_refused(grammar_tree):
    app = _HostApp(grammar_tree)
    path = grammar_tree / "Grammar" / "G.md"
    before = path.read_bytes()
    async with app.run_test() as pilot:
        await _select_conjunctions(pilot)
        pilot.app.screen.query_one("#explanation").value = "Fine.\n\n# Not a heading"
        pilot.app.screen.query_one("#word").value = "也"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert path.read_bytes() == before
        assert _errors(pilot) == ["An explanation can't start with #."]
        assert pilot.app.focused.id == "explanation"
        assert pilot.app.screen.query_one("#word").value == "也"


async def test_a_pasted_tab_in_the_explanation_is_saved_as_a_space(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        await _select_conjunctions(pilot)
        pilot.app.screen.query_one("#explanation").value = "A\tB"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _g_items(grammar_tree)[-1] == Explanation("A B")


async def test_enter_on_a_grammar_category_lands_on_the_explanation_and_tab_moves_on(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        await _select_conjunctions(pilot)
        await pilot.press("enter")
        await pilot.pause()

        assert pilot.app.focused.id == "explanation"
        await pilot.press("tab")
        await pilot.pause()
        assert pilot.app.focused.id == "word"


async def test_enter_in_the_explanation_types_a_line_break_and_saves_nothing(grammar_tree):
    app = _HostApp(grammar_tree)
    path = grammar_tree / "Grammar" / "G.md"
    before = path.read_bytes()
    async with app.run_test() as pilot:
        await _select_conjunctions(pilot)
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("a", "enter", "b")
        await pilot.pause()

        assert pilot.app.screen.query_one("#explanation").value == "a\nb"
        assert path.read_bytes() == before


async def _open_explanation(pilot):
    await _select_conjunctions(pilot)
    await pilot.press("enter")
    await pilot.pause()
    field = pilot.app.focused
    assert field.id == "explanation"
    return field


async def test_escape_in_the_explanation_goes_to_normal_mode_then_out_to_the_panel(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        field = await _open_explanation(pilot)
        assert (field.in_normal_mode, field.border_subtitle) == (False, "INSERT")

        await pilot.press("escape")
        assert pilot.app.focused is field
        assert (field.in_normal_mode, field.border_subtitle) == (True, "NORMAL")

        # A half-typed command is dropped first.
        await pilot.press("2", "d")
        assert field.border_subtitle == "NORMAL 2d"
        await pilot.press("escape")
        assert pilot.app.focused is field
        assert field.border_subtitle == "NORMAL"

        await pilot.press("escape")
        await pilot.pause()
        assert pilot.app.focused.id == "entry-form"
        assert field.border_subtitle == ""

        # Coming back is always to insert mode.
        await pilot.press("enter")
        await pilot.pause()
        assert pilot.app.focused is field
        assert field.in_normal_mode is False


async def test_normal_mode_edits_the_explanation_and_types_nothing(grammar_tree):
    """The wiring only: what each key does is `test_vim.py`'s."""
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        field = await _open_explanation(pilot)
        await pilot.press(*"one two", "enter", *"three", "escape")
        assert field.cursor_location == (1, 4)

        # q, H and z mean nothing here: not Back, not a panel move, not text.
        await pilot.press("q", "H", "z", "ctrl+w", "ctrl+k")
        assert pilot.app.focused is field
        assert field.text == "one two\nthree"

        await pilot.press("k", "$")
        assert field.cursor_location == (0, 6)
        await pilot.press("right", "backspace")
        assert field.cursor_location == (0, 5)
        await pilot.press("home", "d", "w")
        assert field.text == "two\nthree"
        await pilot.press("delete")
        assert field.text == "wo\nthree"

        await pilot.press("u")
        assert field.text == "two\nthree"
        await pilot.press("u")
        assert field.text == "one two\nthree"
        await pilot.press("ctrl+r")
        assert field.text == "two\nthree"

        await pilot.press("A", "!", "enter", "x")
        assert field.in_normal_mode is False
        assert field.text == "two!\nx\nthree"

        await pilot.press("escape", "tab")
        await pilot.pause()
        assert pilot.app.focused.id == "word"


async def test_jk_move_through_a_wrapped_explanation_one_screen_line_at_a_time(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        field = await _open_explanation(pilot)
        field.value = "word " * 40
        await pilot.press("escape", "g", "g")
        assert field.wrapped_document.height > 2
        rows = []
        for key in ("j", "j", "k", "k", "k"):
            await pilot.press(key)
            rows.append(field.wrapped_document.location_to_offset(field.cursor_location).y)
        assert rows == [1, 2, 1, 0, 0]
        assert field.cursor_location == (0, 0)


# -- grammar structures -------------------------------------------------------


async def test_the_structure_toggle_is_only_on_a_grammar_category_and_starts_off(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        toggle = pilot.app.screen.query_one("#structure", ClickToggle)
        _select(tree, _find_one(tree.root, "uncategorized", file_name="G.md"))
        await pilot.pause()
        assert toggle.display is False

        await _select_conjunctions(pilot)
        assert toggle.display is True
        assert toggle.value is False


async def test_neither_tab_nor_shift_tab_reaches_the_structure_toggle(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test(size=(120, 50)) as pilot:
        await _open_explanation(pilot)
        for key in ("tab", "shift+tab"):
            seen = set()
            for _ in range(8):
                await pilot.press(key)
                seen.add(pilot.app.focused.id)
            assert "word" in seen
            assert "structure" not in seen


async def test_a_structure_is_saved_with_its_pinyin_and_no_translation(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test(size=(120, 50)) as pilot:
        await _open_explanation(pilot)
        screen = pilot.app.screen.entry
        screen.query_one("#word").value = "從+A+到+..."
        screen.query_one("#translation").value = "left over"
        await pilot.pause()
        assert screen.query_one("#reading").value == "cong2+A+dao4+..."

        await pilot.click("#structure")
        await pilot.pause()
        assert screen.query_one("#reading").value == "cong2+A+dao4+..."
        assert screen.query_one("#translation").display is False
        assert pilot.app.focused.id == "word"

        # The pinyin is the next stop, to be checked.
        await pilot.press("tab")
        assert pilot.app.focused.id == "reading"
        await pilot.press("tab")
        assert pilot.app.focused.id == "create-button"
        await pilot.press("enter")
        await pilot.pause()

        assert _g_items(grammar_tree)[-1] == Entry("從+A+到+...", "cong2+A+dao4+...", "")
        # Off again, for the examples.
        assert screen.query_one("#structure", ClickToggle).value is False
        assert screen.query_one("#translation").display is True


async def test_toggling_structure_keeps_a_hand_edited_reading(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test(size=(120, 50)) as pilot:
        await _open_explanation(pilot)
        screen = pilot.app.screen.entry
        screen.query_one("#word").value = "還是 + A"
        await pilot.pause()
        screen.query_one("#reading").value = "hái shì"
        await pilot.click("#structure")
        await pilot.pause()
        assert screen.query_one("#reading").value == "hái shì"
        screen._create_entry()
        await pilot.pause()
        assert _g_items(grammar_tree)[-1] == Entry("還是 + A", "hai2 shi4", "")


async def test_a_grammar_reading_keeps_the_plain_text_as_typed(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test(size=(120, 50)) as pilot:
        await _open_explanation(pilot)
        await _fill(pilot, word="從 + A + 到 + B + ……")
        assert _value(pilot, "reading") == "cong2 + A + dao4 + B + ……"

        await _fill(pilot, reading="cóng + A + dao4 + B + ...")
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _errors(pilot) == []
        assert _g_items(grammar_tree)[-1].reading == "cong2 + A + dao4 + B + ..."


async def test_a_grammar_reading_still_needs_a_syllable_per_hanzi(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test(size=(120, 50)) as pilot:
        await _open_explanation(pilot)
        before = _g_items(grammar_tree)
        await _fill(pilot, word="從 + A + 到", reading="cong2 + A")
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _errors(pilot) == ['"cong2 + A" has 1 syllable for 2 hanzi.']
        assert _g_items(grammar_tree) == before
        assert pilot.app.focused.id == "reading"


@pytest.mark.parametrize(
    "text, paragraphs",
    [
        ("", []),
        ("   \n\n", []),
        ("one", ["one"]),
        ("  one  ", ["one"]),
        ("one\ntwo", ["one two"]),
        ("one\n\ntwo", ["one", "two"]),
        ("one\n  \n\n\ntwo\nthree\n", ["one", "two three"]),
        ("a\tb", ["a b"]),
        ("one\n* sub\ntwo\nthree\n*other", ["one", "* sub", "two three", "*other"]),
        ("* sub\n*\ntwo", ["* sub", "* two"]),
    ],
)
def test_explanation_paragraphs(text, paragraphs):
    assert explanation_paragraphs(text) == paragraphs


# -- An entry with an empty translation round-trips -------


async def test_entry_with_an_empty_translation_saves_and_reloads(source_tree):
    """The report's P1 reproduction through the form: hanzi is the only
    required field, so this row was writable — and then unparseable, which
    locked the user out of the whole tree."""
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()

        pilot.app.screen.query_one("#word").value = "羊肉"
        pilot.app.screen.query_one("#translation").value = ""
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        path = source_tree / "Vocabulary" / "Food.md"
        deck, warnings = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
        assert warnings == []
        meat_category = next(c for c in deck.categories if c.name == "Meat")
        added = next(e for e in meat_category.entries if e.word == "羊肉")
        assert added.translation == ""


async def test_grammar_entry_with_an_empty_translation_saves_and_reloads(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        conjunctions = _find_one(
            tree.root, "category", file_name="G.md", category_name="Conjunctions"
        )
        _select(tree, conjunctions)
        await pilot.pause()

        pilot.app.screen.query_one("#word").value = "但是"
        pilot.app.screen.query_one("#translation").value = ""
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        path = grammar_tree / "Grammar" / "G.md"
        deck, warnings = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
        assert warnings == []
        category = next(c for c in deck.categories if c.name == "Conjunctions")
        added = category.entries[-1]
        assert added.word == "但是"
        assert added.translation == ""


# -- A pasted tab can't shift the columns ---------------


async def test_pasted_tab_in_hanzi_keeps_the_row_three_columns(source_tree):
    """The report's reproduction: `苹果<TAB>apple` pasted from a spreadsheet
    wrote a five-column row and glued the guessed pinyin onto the wrong cell."""
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()

        pilot.app.screen.query_one("#word").value = "苹果\tapple"
        await pilot.pause()
        assert pilot.app.screen.query_one("#word").value == "苹果 apple"
        assert "\t" not in pilot.app.screen.query_one("#reading").value

        pilot.app.screen.query_one("#translation").value = "apple"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        path = source_tree / "Vocabulary" / "Food.md"
        text = path.read_text(encoding="utf-8")
        row = next(line for line in text.splitlines() if line.startswith("苹果 apple"))
        assert row.count("\t") == 2

        deck, warnings = parse(text, path.stem, kind=CHARACTER_PHONETIC)
        assert warnings == []
        meat_category = next(c for c in deck.categories if c.name == "Meat")
        added = next(e for e in meat_category.entries if e.word == "苹果 apple")
        assert added.translation == "apple"


@pytest.mark.parametrize("field_id", ["word", "translation", "note"])
async def test_pasted_tab_in_any_word_field_becomes_a_space(source_tree, field_id):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()

        pilot.app.screen.query_one("#word").value = "鸡肉"
        pilot.app.screen.query_one("#translation").value = "chicken"
        pilot.app.screen.query_one(f"#{field_id}").value = "a\tb"
        await pilot.pause()
        assert pilot.app.screen.query_one(f"#{field_id}").value == "a b"

        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        path = source_tree / "Vocabulary" / "Food.md"
        deck, warnings = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
        assert warnings == []


async def test_pasted_tab_in_category_name_becomes_a_space(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        new_cat = _find_one(tree.root, "new_category", file_name="Food.md")
        _select(tree, new_cat)
        await pilot.pause()

        pilot.app.screen.query_one("#category-name").value = "Dairy\tstuff"
        await pilot.pause()
        assert pilot.app.screen.query_one("#category-name").value == "Dairy stuff"

        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        path = source_tree / "Vocabulary" / "Food.md"
        deck, warnings = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
        assert warnings == []
        assert "Dairy stuff" in [c.name for c in deck.categories]


# -- `Tags` is refused as a category name ----------------


@pytest.mark.parametrize("typed", ["Tags", "  Tags  "])
async def test_reserved_category_name_is_refused(source_tree, typed, monkeypatch):
    """`## Tags` is the heading `parser.py` reads as the file's tag block, so
    a category by that name produces a heading the parser never returns —
    and the report's follow-on `StopIteration` when an entry is added to it."""
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        new_cat = _find_one(tree.root, "new_category", file_name="Food.md")
        _select(tree, new_cat)
        await pilot.pause()

        path = source_tree / "Vocabulary" / "Food.md"
        before = path.read_text(encoding="utf-8")
        leaves_before = len(_find_all(tree.root, "category"))

        notifications = []
        monkeypatch.setattr(
            pilot.app.screen.entry, "notify", lambda *a, **k: notifications.append((a, k))
        )

        pilot.app.screen.query_one("#category-name").value = typed
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert path.read_text(encoding="utf-8") == before
        assert len(_find_all(tree.root, "category")) == leaves_before
        assert pilot.app.screen.entry._active_target.kind == "new_category"
        assert len(notifications) == 1
        args, kwargs = notifications[0]
        assert kwargs["severity"] == "error"
        assert "reserved" in args[0]


async def test_reserved_category_name_is_refused_in_a_grammar_file(
    grammar_tree, monkeypatch
):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        new_cat = _find_one(tree.root, "new_category", file_name="G.md")
        _select(tree, new_cat)
        await pilot.pause()

        path = grammar_tree / "Grammar" / "G.md"
        before = path.read_text(encoding="utf-8")

        notifications = []
        monkeypatch.setattr(
            pilot.app.screen.entry, "notify", lambda *a, **k: notifications.append((a, k))
        )

        pilot.app.screen.query_one("#category-name").value = "Tags"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert path.read_text(encoding="utf-8") == before
        assert [k.get("severity") for _, k in notifications] == ["error"]


async def test_lowercase_tags_is_an_ordinary_category_name(source_tree):
    """`parser.py` reserves the literal `## Tags` and nothing else, so `## tags`
    parses as an ordinary category and works. Refusing it would reject a name
    that isn't broken."""
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        new_cat = _find_one(tree.root, "new_category", file_name="Food.md")
        _select(tree, new_cat)
        await pilot.pause()

        pilot.app.screen.query_one("#category-name").value = "tags"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        path = source_tree / "Vocabulary" / "Food.md"
        deck, warnings = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
        assert warnings == []
        assert "tags" in [c.name for c in deck.categories]
        assert deck.tags == ["food"]

        # and an entry added to it straight away lands there, rather than
        # raising the report's StopIteration
        pilot.app.screen.query_one("#word").value = "标签"
        pilot.app.screen.query_one("#translation").value = "tag"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        deck, warnings = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
        assert warnings == []
        category = next(c for c in deck.categories if c.name == "tags")
        assert [e.word for e in category.entries] == ["标签"]


# -- A duplicate category name selects the existing one --


async def test_duplicate_category_name_selects_the_existing_category(
    source_tree, monkeypatch
):
    """A second `## Meat` would be a heading nothing can ever reach, so the
    one already there is selected instead."""
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        new_cat = _find_one(tree.root, "new_category", file_name="Food.md")
        _select(tree, new_cat)
        await pilot.pause()

        path = source_tree / "Vocabulary" / "Food.md"
        before = path.read_text(encoding="utf-8")

        notifications = []
        monkeypatch.setattr(
            pilot.app.screen.entry, "notify", lambda *a, **k: notifications.append((a, k))
        )

        pilot.app.screen.query_one("#category-name").value = "Meat"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        # nothing written, and no second heading
        assert path.read_text(encoding="utf-8") == before
        assert before.count("## Meat") == 1

        # the cursor landed on the existing leaf, which is the active target
        assert pilot.app.screen.entry._active_target.kind == "category"
        assert pilot.app.screen.entry._active_target.category_name == "Meat"
        assert str(tree.cursor_node.label) == "Meat"
        food_leaves = [
            n.data.category_name
            for n in _find_all(tree.root, "category")
            if n.data.file_path.name == "Food.md"
        ]
        assert food_leaves == ["Meat"]
        assert notifications[0][0][0] == "Meat already exists — selected."

        # an entry created straight away lands under the existing heading
        pilot.app.screen.query_one("#word").value = "猪肉"
        pilot.app.screen.query_one("#translation").value = "pork"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        text = path.read_text(encoding="utf-8")
        assert text.count("## Meat") == 1
        deck, warnings = parse(text, path.stem, kind=CHARACTER_PHONETIC)
        assert warnings == []
        meat = next(c for c in deck.categories if c.name == "Meat")
        assert [e.word for e in meat.entries] == ["牛肉", "猪肉"]


async def test_duplicate_category_name_selects_existing_in_a_grammar_file(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        new_cat = _find_one(tree.root, "new_category", file_name="G.md")
        _select(tree, new_cat)
        await pilot.pause()

        path = grammar_tree / "Grammar" / "G.md"
        before = path.read_text(encoding="utf-8")

        pilot.app.screen.query_one("#category-name").value = "Conjunctions"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert path.read_text(encoding="utf-8") == before
        assert pilot.app.screen.entry._active_target.category_name == "Conjunctions"
        assert pilot.app.screen.entry._active_target.grammar is True
        # the grammar form's explanation field came with it
        assert pilot.app.screen.query_one("#explanation", ExplanationField).display is True


async def test_category_names_differing_only_in_case_are_both_created(source_tree):
    """Two headings the parser treats as distinct: neither is unreachable, so
    there is nothing to refuse."""
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        new_cat = _find_one(tree.root, "new_category", file_name="Food.md")
        _select(tree, new_cat)
        await pilot.pause()

        pilot.app.screen.query_one("#category-name").value = "meat"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        path = source_tree / "Vocabulary" / "Food.md"
        deck, warnings = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
        assert warnings == []
        assert [c.name for c in deck.categories] == ["Meat", "meat"]


# -- Bracket text is text, not markup -------------------


@pytest.fixture
def bracket_tree(tmp_path):
    vocab = tmp_path / "Vocabulary"
    vocab.mkdir()
    (vocab / "[b]x.md").write_text(
        "# [b]x\n\n测试\tce4shi4\tto [/] test\n\n## Verbs [/x]\n\n走\tzou3\twalk\n",
        encoding="utf-8",
    )
    grammar = tmp_path / "Grammar"
    grammar.mkdir()
    (grammar / "G.md").write_text(
        "# G\n\n## Cat [grammar]\n\n和\the2\tand\n", encoding="utf-8"
    )
    return tmp_path


async def test_entry_opens_with_bracket_names_listed_literally(bracket_tree):
    app = _HostApp(bracket_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        files = [str(n.label) for n in _find_all(tree.root, "file")]
        categories = [str(n.label) for n in _find_all(tree.root, "category")]
        assert "[b]x" in files
        assert "Verbs [/x]" in categories


async def test_bracket_category_is_selectable_and_takes_an_entry(bracket_tree):
    app = _HostApp(bracket_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        verbs = _find_one(tree.root, "category", category_name="Verbs [/x]")
        _select(tree, verbs)
        await pilot.pause()

        pilot.app.screen.query_one("#word").value = "[跑]"
        pilot.app.screen.query_one("#translation").value = "run"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert pilot.app.is_running
        path = bracket_tree / "Vocabulary" / "[b]x.md"
        deck, _ = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
        verbs_category = next(c for c in deck.categories if c.name == "Verbs [/x]")
        assert [e.word for e in verbs_category.entries] == ["走", "[跑]"]
        assert "[跑] added successfully!" in [n.message for n in pilot.app._notifications]


async def test_creating_a_bracket_category_shows_it_literally(bracket_tree):
    app = _HostApp(bracket_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        new = _find_one(tree.root, "new_category", file_name="[b]x.md")
        _select(tree, new)
        await pilot.pause()
        pilot.app.screen.query_one("#category-name").value = "[i]New[/i]"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert pilot.app.is_running
        categories = [str(n.label) for n in _find_all(tree.root, "category")]
        assert "[i]New[/i]" in categories


async def test_a_bracket_explanation_is_saved_literally(bracket_tree):
    app = _HostApp(bracket_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        cat = _find_one(tree.root, "category", file_name="G.md", category_name="Cat")
        _select(tree, cat)
        await pilot.pause()

        pilot.app.screen.query_one("#explanation").value = "[b]bold[/b] [/]"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert pilot.app.is_running
        path = bracket_tree / "Grammar" / "G.md"
        deck, _ = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
        assert deck.categories[0].entries[-1] == Explanation("[b]bold[/b] [/]")


async def test_autocompiling_a_syllabic_consonant_raises_nothing_and_records(
    source_tree, monkeypatch
):
    """`嗯` guesses to `n2`, which the tone renderer
    used to reject with a ValueError nothing caught; and the autocompile
    that follows records its stamp, so a later Compile knows what is in the
    PDF. Only pandoc is faked — the real render and the real cache run."""
    import vimdiomas.compile as compile_module

    monkeypatch.setattr(compile_module, "_run_pandoc", lambda md, dst, kind: dst.write_bytes(b"%PDF"))

    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()

        pilot.app.screen.query_one("#word").value = "嗯"
        await pilot.pause()
        assert pilot.app.screen.query_one("#reading").value == "n2"
        pilot.app.screen.query_one("#translation").value = "uh-huh"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        tree.focus()
        await pilot.pause()
        await pilot.press("q")
        await pilot.pause()
        await pilot.app.workers.wait_for_complete()

        assert pilot.app.is_running
    source_path = source_tree / "Vocabulary" / "Food.md"
    assert str(source_path) in compile_module._load_cache()
    assert source_path.with_suffix(".pdf") not in compile_module.compile_all(
        source_tree, kind=CHARACTER_PHONETIC
    ).compiled


async def test_the_guess_keeps_the_words_slashes(source_tree):
    """小/中/大號 guesses to `xiao3/zhong1/da4hao4`."""
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()

        pilot.app.screen.query_one("#word").value = "小/中/大號"
        await pilot.pause()
        assert pilot.app.screen.query_one("#reading").value == "xiao3/zhong1/da4hao4"


# -- The form is built from the language's kind -------------------


async def test_chinese_placeholders_are_hanzi_and_pinyin(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        screen = pilot.app.screen.entry
        assert screen.query_one("#word", Input).placeholder == "Hanzi"
        assert screen.query_one("#reading", Input).placeholder == "Pinyin"


async def test_a_kind_without_a_reading_composes_no_reading_field(source_tree):
    """An alphabetical notebook's Entry: no reading field, nothing guessed, and
    the two-column row on disk."""
    app = _HostApp(source_tree, kind=ALPHABETICAL)
    async with app.run_test() as pilot:
        screen = pilot.app.screen.entry
        tree = screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()

        assert list(screen.query("#reading")) == []
        assert screen.query_one("#word", Input).placeholder == "Word"

        await pilot.press("enter")
        await pilot.pause()
        assert pilot.app.focused.id == "word"
        await pilot.press("tab")
        await pilot.pause()
        assert pilot.app.focused.id == "translation"

        screen.query_one("#word").value = "Fleisch"
        await pilot.pause()
        screen.query_one("#translation").value = "meat"
        screen._create_entry()
        await pilot.pause()

        text = (source_tree / "Vocabulary" / "Food.md").read_text(encoding="utf-8")
        assert "Fleisch\tmeat\n" in text
        assert screen.query_one("#word").value == ""


async def test_a_language_of_an_existing_kind_is_a_table_entry_not_a_code_change(
    tmp_path, monkeypatch
):
    """A character-and-phonetic language added only to
    the registry is functional on the landing menu, and its notebook behaves
    as Chinese's does — Entry guesses pinyin, writes the same row, and Compile
    hands pandoc the CJK font. Nothing outside the monkeypatched table
    changes."""
    from vimdiomas import compile as compile_module
    from vimdiomas import languages
    from vimdiomas.config import Config, LanguageConfig
    from vimdiomas.languages import Language
    from vimdiomas.tui.app import VimdiomasApp
    from vimdiomas.tui.screens.main_menu import MainMenuScreen

    monkeypatch.setattr(
        languages,
        "LANGUAGES",
        (*languages.LANGUAGES, Language("Testonese", CHARACTER_PHONETIC, input_hints=())),
    )
    monkeypatch.setattr(compile_module, "CACHE_PATH", tmp_path / "cache.json")
    pandoc_calls = []
    monkeypatch.setattr(
        compile_module.subprocess,
        "run",
        lambda args, **kwargs: pandoc_calls.append(args)
        or Path(args[args.index("-o") + 1]).write_bytes(b"%PDF"),
    )
    config = Config(
        user_name="Nico", root=tmp_path, languages=[LanguageConfig(name="Testonese")]
    )
    vocab = config.tree_root("Testonese") / "Vocabulary"
    vocab.mkdir(parents=True)
    (vocab / "Food.md").write_text("# Food\n\n## Meat\n\n牛肉\tniu2rou4\tbeef\n", encoding="utf-8")

    async def choose(pilot, index):
        pilot.app.screen.query_one("OptionList").highlighted = index
        await pilot.press("enter")
        await pilot.pause()

    app = VimdiomasApp(config)
    async with app.run_test() as pilot:
        legend = pilot.app.screen.query_one("OptionList")._options[0]
        assert str(legend.prompt) == "Testonese notebook"
        await choose(pilot, 0)
        assert isinstance(pilot.app.screen, MainMenuScreen)

        await choose(pilot, 0)  # Tree
        assert isinstance(pilot.app.screen, TreeScreen)
        screen = pilot.app.screen.entry
        assert screen.query_one("#word", Input).placeholder == "Hanzi"
        assert screen.query_one("#reading", Input).placeholder == "Pinyin"

        tree = screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        screen.query_one("#word").value = "猪肉"
        await pilot.pause()
        assert screen.query_one("#reading").value == "zhu1rou4"
        screen.query_one("#translation").value = "pork"
        screen._create_entry()
        await pilot.pause()
        assert "猪肉\tzhu1rou4\tpork\n" in (vocab / "Food.md").read_text(encoding="utf-8")

        await pilot.app.workers.wait_for_complete()
        await pilot.app.pop_screen()
        assert isinstance(pilot.app.screen, MainMenuScreen)
        assert pandoc_calls
        assert f"cjkfont={CHARACTER_PHONETIC.cjk_font}" in pandoc_calls[0]

        pandoc_calls.clear()
        (tmp_path / "cache.json").unlink()
        await choose(pilot, 3)  # Compile, from a clean cache
        assert pandoc_calls
        assert f"cjkfont={CHARACTER_PHONETIC.cjk_font}" in pandoc_calls[0]


# -- The German notebook ---------------------------------------


@pytest.fixture
def german_tree(tmp_path):
    """A German tree: a vocabulary file with an uncategorized row and a
    category, and a grammar file with one explanation. Rows are two-column."""
    vocab = tmp_path / "Vocabulary"
    vocab.mkdir()
    (vocab / "Essen.md").write_text(
        "# Essen\n\nHaus\thouse\n\n## Obst\n\nApfel\tapple\n", encoding="utf-8"
    )
    grammar = tmp_path / "Grammar"
    grammar.mkdir()
    (grammar / "Konjunktionen.md").write_text(
        "# Konjunktionen\n\n## Nebensätze [grammar]\n\nKausal.\n\nweil\tbecause\n", encoding="utf-8"
    )
    return tmp_path


def _german_app(tree_root):
    return _HostApp(tree_root, language="German", kind=ALPHABETICAL)


async def test_german_tree_shows_categories_uncategorized_and_new_category(german_tree):
    app = _german_app(german_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        # `has_uncategorized` is what puts Essen's two-column row in the tree.
        assert _find_one(tree.root, "uncategorized", file_name="Essen.md")
        assert _find_one(tree.root, "category", file_name="Essen.md", category_name="Obst")
        assert len(_find_all(tree.root, "new_category")) == 2


async def test_german_entry_is_written_as_a_two_column_row_and_the_form_clears(german_tree):
    app = _german_app(german_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        obst = _find_one(tree.root, "category", file_name="Essen.md", category_name="Obst")
        _select(tree, obst)
        await pilot.pause()

        screen = pilot.app.screen.entry
        assert list(screen.query("#reading")) == []
        screen.query_one("#word").value = "Birne"
        await pilot.pause()
        screen.query_one("#translation").value = "pear"
        screen.query_one("#note").value = "feminine"
        screen._create_entry()
        await pilot.pause()

        text = (german_tree / "Vocabulary" / "Essen.md").read_text(encoding="utf-8")
        assert text == (
            "# Essen\n\nHaus\thouse\n\n## Obst\n\nApfel\tapple\nBirne\tpear\n    *feminine*\n"
        )
        assert screen.query_one("#word").value == ""
        assert screen.query_one("#translation").value == ""
        assert screen.query_one("#note").value == ""


async def test_german_uncategorized_entry_lands_in_the_file_head(german_tree):
    app = _german_app(german_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        uncategorized = _find_one(tree.root, "uncategorized", file_name="Essen.md")
        _select(tree, uncategorized)
        await pilot.pause()
        pilot.app.screen.query_one("#word").value = "Auto"
        pilot.app.screen.query_one("#translation").value = "car"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        text = (german_tree / "Vocabulary" / "Essen.md").read_text(encoding="utf-8")
        assert text.startswith("# Essen\n\nHaus\thouse\nAuto\tcar\n\n## Obst")


async def test_german_tab_order_is_word_translation_note(german_tree):
    app = _german_app(german_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        obst = _find_one(tree.root, "category", file_name="Essen.md", category_name="Obst")
        _select(tree, obst)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        order = []
        for _ in range(3):
            order.append(pilot.app.focused.id)
            await pilot.press("tab")
            await pilot.pause()
        assert order == ["word", "translation", "note"]


async def test_german_grammar_category_takes_an_explanation_and_a_two_column_row(german_tree):
    app = _german_app(german_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        category = _find_one(
            tree.root, "category", file_name="Konjunktionen.md", category_name="Nebensätze"
        )
        _select(tree, category)
        await pilot.pause()

        assert pilot.app.screen.query_one("#explanation", ExplanationField).display is True
        pilot.app.screen.query_one("#explanation").value = "Konzessiv."
        pilot.app.screen.query_one("#word").value = "obwohl"
        pilot.app.screen.query_one("#translation").value = "although"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        path = german_tree / "Grammar" / "Konjunktionen.md"
        assert path.read_text(encoding="utf-8") == (
            "# Konjunktionen\n\n## Nebensätze [grammar]\n\nKausal.\n\nweil\tbecause\n\n"
            "Konzessiv.\n\nobwohl\talthough\n"
        )


async def test_german_word_field_switches_input_source_from_the_config(german_tree, monkeypatch):
    switched = []
    monkeypatch.setattr(
        "vimdiomas.tui.screens.entry.switch_to", lambda source_id: switched.append(source_id)
    )
    app = _HostApp(
        german_tree,
        language="German",
        kind=ALPHABETICAL,
        input_method="com.apple.keylayout.German",
        translation_input_method="com.apple.keylayout.USInternational-PC",
    )
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        obst = _find_one(tree.root, "category", file_name="Essen.md", category_name="Obst")
        _select(tree, obst)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert pilot.app.focused.id == "word"
        await pilot.press("tab")
        await pilot.pause()

        assert switched[-2:] == [
            "com.apple.keylayout.German",
            "com.apple.keylayout.USInternational-PC",
        ]


async def test_a_german_notebook_autocompiles_with_the_alphabetical_kind(
    german_tree, monkeypatch
):
    calls = []
    monkeypatch.setattr(
        "vimdiomas.tui.screens.base.compile_file",
        lambda src, dst, **kwargs: calls.append((src, kwargs)),
    )
    app = _german_app(german_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        obst = _find_one(tree.root, "category", file_name="Essen.md", category_name="Obst")
        _select(tree, obst)
        await pilot.pause()
        pilot.app.screen.query_one("#word").value = "Birne"
        pilot.app.screen.query_one("#translation").value = "pear"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        await pilot.app.workers.wait_for_complete()

    assert calls == [
        (german_tree / "Vocabulary" / "Essen.md", {"kind": ALPHABETICAL})
    ]


# -- Manual editing checks -------------------------------------
#
# Entry carries the same marker as Inspect Tree, and its tree is built from
# the file each time the screen is opened — which is what makes a non-trivial
# hand change (a category renamed, added or removed) reach the form without a
# relaunch.


async def test_a_warned_file_is_marked_in_entrys_tree(source_tree):
    (source_tree / "Vocabulary" / "NoUncat.md").write_text(
        "# NoUncat\n\n## OnlyCat\n\n字\tzi4\tcharacter\n\n| a | b |\n", encoding="utf-8"
    )
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        labels = sorted(str(n.label) for n in _find_all(tree.root, "file"))
        assert labels == ["Food", "NoUncat ⚠"]


async def test_a_category_renamed_by_hand_is_the_target_next_time(source_tree):
    """A non-trivial change: nothing in the app holds the old name, so the
    new one is simply what the file says when the screen is next built."""
    path = source_tree / "Vocabulary" / "Food.md"
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        names = [n.data.category_name for n in _find_all(tree.root, "category")]
        assert "Meat" in names and "Protein" not in names

    path.write_text(
        path.read_text(encoding="utf-8").replace("## Meat", "## Protein"), encoding="utf-8"
    )

    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        protein = _find_one(tree.root, "category", file_name="Food.md", category_name="Protein")
        _select(tree, protein)
        await pilot.pause()
        # And it is a usable target, not just a label.
        assert pilot.app.screen.entry._active_target.category_name == "Protein"


async def test_a_category_added_by_hand_appears_without_relaunching(source_tree):
    path = source_tree / "Vocabulary" / "Food.md"
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        # The screen is open; the file changes underneath it in another
        # terminal. The app does not notice, by design.
        path.write_text(
            path.read_text(encoding="utf-8") + "\n## Snacks\n\n薯片\tshu3pian4\tchips\n",
            encoding="utf-8",
        )
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        assert "Snacks" not in [n.data.category_name for n in _find_all(tree.root, "category")]

    # Opening the screen again is "entering through the app", and reads it.
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        assert "Snacks" in [n.data.category_name for n in _find_all(tree.root, "category")]


async def test_a_create_into_a_hand_edited_file_keeps_the_hand_edits(source_tree):
    """Entry re-reads the file before every write, so a hand edit made while
    the screen was open is not overwritten by it."""
    path = source_tree / "Vocabulary" / "Food.md"
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        path.write_text(
            path.read_text(encoding="utf-8").replace(
                "## Meat\n", "## Meat\n\n羊肉\tyang2rou4\tlamb\n"
            ),
            encoding="utf-8",
        )
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        pilot.app.screen.query_one("#word").value = "猪肉"
        pilot.app.screen.query_one("#reading").value = "zhu1rou4"
        pilot.app.screen.query_one("#translation").value = "pork"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

    deck, warnings = parse(path.read_text(encoding="utf-8"), "Food", kind=CHARACTER_PHONETIC)
    meat = next(c for c in deck.categories if c.name == "Meat")
    # The hand-added lamb is still there, with the app's pork after it.
    assert [e.word for e in meat.entries] == ["羊肉", "牛肉", "猪肉"]
    assert warnings == []


# -- A file that went bad after the tree was built ------------

BAD_BYTES = b"# Bad\n\xff\n"


def _errors(pilot):
    return [n.message for n in pilot.app._notifications if n.severity == "error"]


async def test_creating_an_entry_in_a_file_that_went_bad_notifies_and_writes_nothing(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        meat = _find_one(tree.root, "category", file_name="Food.md", category_name="Meat")
        _select(tree, meat)
        await pilot.pause()
        path = source_tree / "Vocabulary" / "Food.md"
        path.write_bytes(BAD_BYTES)

        pilot.app.screen.query_one("#word").value = "猪肉"
        pilot.app.screen.query_one("#reading").value = "zhu1rou4"
        pilot.app.screen.query_one("#translation").value = "pork"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert pilot.app.is_running
        assert path.read_bytes() == BAD_BYTES
        [message] = _errors(pilot)
        assert message.startswith("Food.md could not be read: ")
        assert pilot.app.screen.query_one("#word").value == "猪肉"
        assert pilot.app.screen.query_one("#translation").value == "pork"


async def test_creating_a_category_in_a_file_that_went_bad_notifies_and_writes_nothing(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        new_cat = _find_one(tree.root, "new_category", file_name="Food.md")
        _select(tree, new_cat)
        await pilot.pause()
        path = source_tree / "Vocabulary" / "Food.md"
        path.write_bytes(BAD_BYTES)

        pilot.app.screen.query_one("#category-name").value = "Vegetables"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert pilot.app.is_running
        assert path.read_bytes() == BAD_BYTES
        [message] = _errors(pilot)
        assert message.startswith("Food.md could not be read: ")
        assert pilot.app.screen.query_one("#category-name").value == "Vegetables"
        assert pilot.app.screen.entry._active_target.kind == "new_category"


async def test_an_explanation_in_a_file_that_went_bad_notifies_and_writes_nothing(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        conjunctions = _find_one(tree.root, "category", file_name="G.md", category_name="Conjunctions")
        _select(tree, conjunctions)
        await pilot.pause()
        path = grammar_tree / "Grammar" / "G.md"
        path.write_bytes(BAD_BYTES)

        pilot.app.screen.query_one("#explanation").value = "Contrast."
        pilot.app.screen.query_one("#word").value = "但是"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert pilot.app.is_running
        assert path.read_bytes() == BAD_BYTES
        [message] = _errors(pilot)
        assert message.startswith("G.md could not be read: ")
        assert pilot.app.screen.query_one("#explanation").value == "Contrast."
        assert pilot.app.screen.query_one("#word").value == "但是"


# -- Pinyin editable by hand --------------------------------------


async def _on_meat(pilot):
    tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
    _select(tree, _find_one(tree.root, "category", file_name="Food.md", category_name="Meat"))
    await pilot.pause()


def _value(pilot, field_id):
    return pilot.app.screen.query_one(f"#{field_id}", Input).value


async def _fill(pilot, **values):
    """Set fields in the order given, letting the word's guess land between
    them, as typing would."""
    for field_id, value in values.items():
        pilot.app.screen.query_one(f"#{field_id}", Input).value = value
        await pilot.pause()


async def test_pinyin_is_enabled_only_with_a_target_and_a_click_focuses_it(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        reading = pilot.app.screen.query_one("#reading", Input)
        assert reading.disabled is True

        await _on_meat(pilot)
        assert reading.disabled is False

        await pilot.click("#reading")
        await pilot.pause()
        assert pilot.app.focused is reading


async def test_tab_from_pinyin_goes_to_translation(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        await _on_meat(pilot)
        await pilot.click("#reading")
        await pilot.pause()

        await pilot.press("tab")
        await pilot.pause()

        assert pilot.app.focused.id == "translation"


async def test_a_clicked_pinyin_field_takes_typing(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        await _on_meat(pilot)
        await pilot.click("#reading")
        await pilot.pause()

        await pilot.press("q", "i", "n", "g", "1")
        await pilot.pause()

        assert _value(pilot, "reading") == "qing1"


async def test_a_hand_edit_survives_a_word_change(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        await _on_meat(pilot)
        await _fill(pilot, word="行")
        assert _value(pilot, "reading") == "xing2"

        await _fill(pilot, reading="hang2", word="行人")

        assert _value(pilot, "reading") == "hang2"


async def test_an_emptied_pinyin_field_follows_the_word_again(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        await _on_meat(pilot)
        await _fill(pilot, word="行", reading="hang2")

        await _fill(pilot, reading="")
        await _fill(pilot, word="你好")

        assert _value(pilot, "reading") == "ni3hao3"


async def test_a_pinyin_field_edited_back_to_the_guess_follows_the_word(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        await _on_meat(pilot)
        await _fill(pilot, word="行", reading="hang2")

        await _fill(pilot, reading="xing2")
        await _fill(pilot, word="你好")

        assert _value(pilot, "reading") == "ni3hao3"


async def test_create_ends_a_hand_edit(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        await _on_meat(pilot)
        await _fill(pilot, word="行", reading="hang2", translation="row")
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        await _fill(pilot, word="你好")

        assert _value(pilot, "reading") == "ni3hao3"


async def test_moving_to_another_target_ends_a_hand_edit(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        await _on_meat(pilot)
        await _fill(pilot, word="行", reading="hang2")

        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        _select(tree, _find_one(tree.root, "uncategorized", file_name="Food.md"))
        await pilot.pause()
        await _fill(pilot, word="你好")

        assert _value(pilot, "reading") == "ni3hao3"


def _meat_entries(source_tree):
    path = source_tree / "Vocabulary" / "Food.md"
    deck, _ = parse(path.read_text(encoding="utf-8"), path.stem, kind=CHARACTER_PHONETIC)
    return next(c for c in deck.categories if c.name == "Meat").entries


async def test_create_stores_a_hand_edit_as_numbered_pinyin(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        await _on_meat(pilot)
        await _fill(pilot, word="小/中/大號", reading="xiǎo/zhōng/dàhào", translation="sizes")

        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _meat_entries(source_tree)[-1].reading == "xiao3/zhong1/da4hao4"
        assert _value(pilot, "word") == ""


@pytest.mark.parametrize(
    "word, typed, message",
    [
        ("你好", "xyz3", '"xyz3" isn\'t pinyin.'),
        ("你好", "ni3", '"ni3" has 1 syllable for 2 hanzi.'),
        ("你", "ni3hao3", '"ni3hao3" has 2 syllables for 1 hanzi.'),
    ],
)
async def test_create_refuses_a_bad_hand_edit(source_tree, word, typed, message):
    app = _HostApp(source_tree)
    path = source_tree / "Vocabulary" / "Food.md"
    before = path.read_bytes()
    async with app.run_test() as pilot:
        await _on_meat(pilot)
        await _fill(pilot, word=word, reading=typed, translation="hello", note="a note")

        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _errors(pilot) == [message]
        assert path.read_bytes() == before
        assert _value(pilot, "word") == word
        assert _value(pilot, "reading") == typed
        assert _value(pilot, "translation") == "hello"
        assert _value(pilot, "note") == "a note"
        assert pilot.app.focused.id == "reading"


async def test_a_refusal_shows_the_reading_exactly_as_typed(source_tree):
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        await _on_meat(pilot)
        await _fill(pilot, word="你", reading="[bold]")

        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _errors(pilot) == ['"[bold]" isn\'t pinyin.']


async def test_an_untouched_guess_is_saved_without_checks(source_tree):
    """A word with no hanzi has an empty guess, and nothing is counted."""
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        await _on_meat(pilot)
        await _fill(pilot, word="T", translation="the letter")

        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _errors(pilot) == []
        assert _meat_entries(source_tree)[-1].word == "T"


def _grammar_category(grammar_tree):
    path = grammar_tree / "Grammar" / "G.md"
    deck, _ = parse(path.read_text(encoding="utf-8"), "G", kind=CHARACTER_PHONETIC)
    return deck.categories[0]


async def _on_conjunctions(pilot):
    tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
    _select(tree, _find_one(tree.root, "category", file_name="G.md", category_name="Conjunctions"))
    await pilot.pause()


async def test_grammar_entry_stores_a_normalised_hand_edit(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        await _on_conjunctions(pilot)
        await _fill(pilot, word="也", reading="yě", translation="also")

        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _grammar_category(grammar_tree).entries[-1].reading == "ye3"


async def test_a_bad_hand_edit_saves_neither_the_explanation_nor_the_entry(grammar_tree):
    app = _HostApp(grammar_tree)
    path = grammar_tree / "Grammar" / "G.md"
    before = path.read_bytes()
    async with app.run_test() as pilot:
        await _on_conjunctions(pilot)
        pilot.app.screen.query_one("#explanation").value = "Also."
        await _fill(pilot, word="也", reading="xyz3", translation="also")

        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _errors(pilot) == ['"xyz3" isn\'t pinyin.']
        assert path.read_bytes() == before
        assert _value(pilot, "reading") == "xyz3"
        assert pilot.app.screen.query_one("#explanation").value == "Also."


async def test_an_explanation_with_no_word_does_not_check_the_reading(grammar_tree):
    app = _HostApp(grammar_tree)
    async with app.run_test() as pilot:
        await _on_conjunctions(pilot)
        pilot.app.screen.query_one("#explanation").value = "Just prose."
        await _fill(pilot, reading="xyz3")

        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _errors(pilot) == []
        assert _grammar_category(grammar_tree).entries[-1] == Explanation("Just prose.")


# -- a file mixes vocabulary and grammar categories --------------------------


@pytest.fixture
def mixed_tree(tmp_path):
    (tmp_path / "U6.md").write_text(
        "# U6\n\n"
        "## Food\n\n牛肉\tniu2rou4\tbeef\n\n"
        "## Distance [grammar]\n\n远\tyuan3\tfar\n\nAs a question:\n\n远不远\tyuan3bu4yuan3\tfar?\n",
        encoding="utf-8",
    )
    return tmp_path


async def test_each_category_of_a_mixed_file_gets_its_own_form(mixed_tree):
    app = _HostApp(mixed_tree)
    async with app.run_test() as pilot:
        screen = pilot.app.screen.entry
        tree = screen.query_one("#entry-tree", EntryTree)

        food = _find_one(tree.root, "category", category_name="Food")
        distance = _find_one(tree.root, "category", category_name="Distance")
        assert str(food.label) == "Food"
        assert str(distance.label) == "Distance · grammar"

        _select(tree, food)
        await pilot.pause()
        assert screen.query_one("#explanation", ExplanationField).display is False

        _select(tree, distance)
        await pilot.pause()
        assert screen.query_one("#explanation", ExplanationField).display is True


async def test_the_new_category_type_defaults_to_vocabulary(mixed_tree):
    app = _HostApp(mixed_tree)
    async with app.run_test() as pilot:
        screen = pilot.app.screen.entry
        tree = screen.query_one("#entry-tree", EntryTree)
        _select(tree, _find_one(tree.root, "new_category"))
        await pilot.pause()

        assert screen.query_one("#category-type", SelectField).display is True
        screen.query_one("#category-name").value = "Drinks"
        screen._create_entry()
        await pilot.pause()

        assert screen._active_target.grammar is False
        assert screen.query_one("#explanation", ExplanationField).display is False
        # Listed with the other vocabulary categories, before the grammar ones.
        labels = [str(n.label) for n in _find_all(tree.root, "category")]
        assert labels == ["Food", "Drinks", "Distance · grammar"]

    text = (mixed_tree / "U6.md").read_text(encoding="utf-8")
    assert text.index("## Drinks\n") < text.index("## Distance [grammar]")


async def test_a_grammar_category_is_created_with_the_marker(mixed_tree):
    app = _HostApp(mixed_tree)
    async with app.run_test() as pilot:
        screen = pilot.app.screen.entry
        tree = screen.query_one("#entry-tree", EntryTree)
        _select(tree, _find_one(tree.root, "new_category"))
        await pilot.pause()

        screen.query_one("#category-name").value = "Comparisons"
        screen.query_one("#category-type", SelectField).value = "grammar"
        screen._create_entry()
        await pilot.pause()

        assert screen._active_target.category_name == "Comparisons"
        assert screen._active_target.grammar is True
        assert screen.query_one("#explanation", ExplanationField).display is True
        leaf = _find_one(tree.root, "category", category_name="Comparisons")
        assert str(leaf.label) == "Comparisons · grammar"
        # The form is cleared back to the default type for the next one.
        assert screen.query_one("#category-type", SelectField).value == "vocabulary"

    path = mixed_tree / "U6.md"
    deck, warnings = parse(path.read_text(encoding="utf-8"), "U6", kind=CHARACTER_PHONETIC)
    assert warnings == []
    assert [(c.name, c.grammar) for c in deck.categories] == [
        ("Food", False),
        ("Distance", True),
        ("Comparisons", True),
    ]


async def test_a_category_name_ending_in_the_marker_is_refused(mixed_tree, monkeypatch):
    app = _HostApp(mixed_tree)
    async with app.run_test() as pilot:
        screen = pilot.app.screen.entry
        tree = screen.query_one("#entry-tree", EntryTree)
        _select(tree, _find_one(tree.root, "new_category"))
        await pilot.pause()

        path = mixed_tree / "U6.md"
        before = path.read_text(encoding="utf-8")
        notifications = []
        monkeypatch.setattr(screen, "notify", lambda *a, **k: notifications.append(a))

        screen.query_one("#category-name").value = "Oops [grammar]"
        screen._create_entry()
        await pilot.pause()

        assert path.read_text(encoding="utf-8") == before
        assert notifications and "[grammar]" in notifications[0][0]


async def test_a_duplicate_name_selects_the_existing_category_with_its_own_type(mixed_tree):
    app = _HostApp(mixed_tree)
    async with app.run_test() as pilot:
        screen = pilot.app.screen.entry
        tree = screen.query_one("#entry-tree", EntryTree)
        _select(tree, _find_one(tree.root, "new_category"))
        await pilot.pause()

        path = mixed_tree / "U6.md"
        before = path.read_text(encoding="utf-8")
        screen.query_one("#category-name").value = "Food"
        screen.query_one("#category-type", SelectField).value = "grammar"
        screen._create_entry()
        await pilot.pause()

        assert path.read_text(encoding="utf-8") == before
        assert screen._active_target.category_name == "Food"
        assert screen._active_target.grammar is False


# -- moving a category (o) ----------------------------------------


@pytest.fixture
def ordered_tree(tmp_path):
    """One file with three vocabulary categories and a grammar one, as in
    the move examples: (uncategorized), A, B, C, D [grammar], (new category)."""
    vocab = tmp_path / "Vocabulary"
    vocab.mkdir()
    (vocab / "F.md").write_text(
        "# F\n\n"
        "## A\n\n一\tyi1\tone\n\n"
        "## B\n\n二\ter4\ttwo\n\n"
        "## C\n\n三\tsan1\tthree\n\n"
        "## D [grammar]\n\nA rule.\n\n"
        "## E [grammar]\n\n四\tsi4\tfour\n",
        encoding="utf-8",
    )
    (vocab / "Other.md").write_text("# Other\n\n## X\n\n五\twu3\tfive\n", encoding="utf-8")
    return tmp_path


def _file_children(tree, file_name):
    file_node = next(n for n in _find_all(tree.root, "file") if n.data.file_path.name == file_name)
    return [str(c.label).replace(" · grammar", "") for c in file_node.children]


def _headings(path):
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("## ")]


async def _grab(pilot, tree, category_name):
    _select(tree, _find_one(tree.root, "category", file_name="F.md", category_name=category_name))
    await pilot.pause()
    await pilot.press("o")
    await pilot.pause()


async def test_grab_move_down_and_drop_reorders_the_file(ordered_tree):
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        await _grab(pilot, tree, "A")
        assert tree.grabbing
        await pilot.press("j")
        await pilot.pause()
        # Not written until it's dropped.
        assert _headings(ordered_tree / "Vocabulary" / "F.md")[:3] == ["## A", "## B", "## C"]
        await pilot.press("o")
        await pilot.pause()

        assert not tree.grabbing
        assert _file_children(tree, "F.md") == [
            "(uncategorized)", "B", "A", "C", "D", "E", "(new category)",
        ]
        assert _headings(ordered_tree / "Vocabulary" / "F.md") == [
            "## B", "## A", "## C", "## D [grammar]", "## E [grammar]",
        ]
        # The category moved with everything in it.
        deck, _ = parse((ordered_tree / "Vocabulary" / "F.md").read_text(), "F", kind=CHARACTER_PHONETIC)
        assert [e.word for e in deck.categories[1].entries] == ["一"]
        assert tree.cursor_node.data.category_name == "A"


async def test_vocabulary_category_stays_between_uncategorized_and_grammar(ordered_tree):
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        await _grab(pilot, tree, "B")
        await pilot.press("k", "k", "k")
        await pilot.pause()
        assert _file_children(tree, "F.md")[:4] == ["(uncategorized)", "B", "A", "C"]
        await pilot.press("j", "j", "j", "j")
        await pilot.pause()
        assert _file_children(tree, "F.md")[:5] == ["(uncategorized)", "A", "C", "B", "D"]
        await pilot.press("o")
        await pilot.pause()
        assert _headings(ordered_tree / "Vocabulary" / "F.md")[:3] == ["## A", "## C", "## B"]


async def test_grammar_category_stays_between_vocabulary_and_new_category(ordered_tree):
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        await _grab(pilot, tree, "E")
        await pilot.press("j")
        await pilot.pause()
        assert _file_children(tree, "F.md")[-2:] == ["E", "(new category)"]
        await pilot.press("k", "k", "k")
        await pilot.pause()
        assert _file_children(tree, "F.md")[3:6] == ["C", "E", "D"]
        await pilot.press("o")
        await pilot.pause()
        assert _headings(ordered_tree / "Vocabulary" / "F.md")[3:] == ["## E [grammar]", "## D [grammar]"]


async def test_escape_cancels_the_move(ordered_tree):
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        before = (ordered_tree / "Vocabulary" / "F.md").read_text()
        await _grab(pilot, tree, "A")
        await pilot.press("j", "j")
        await pilot.press("escape")
        await pilot.pause()
        assert not tree.grabbing
        assert _file_children(tree, "F.md")[1:4] == ["A", "B", "C"]
        assert tree.cursor_node.data.category_name == "A"
        assert (ordered_tree / "Vocabulary" / "F.md").read_text() == before
        # Focus stayed on the tree: escape was the cancel, not a panel climb.
        assert pilot.app.focused is tree


async def test_dropping_in_place_writes_nothing(ordered_tree):
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        path = ordered_tree / "Vocabulary" / "F.md"
        mtime = path.stat().st_mtime_ns
        await _grab(pilot, tree, "B")
        await pilot.press("j", "k", "o")
        await pilot.pause()
        assert path.stat().st_mtime_ns == mtime


async def test_cursor_cannot_leave_the_grabbed_category(ordered_tree):
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        await _grab(pilot, tree, "A")
        await pilot.press("end")
        await pilot.press("home")
        await pilot.press("enter")
        await pilot.pause()
        assert tree.grabbing
        assert tree.cursor_node.data.category_name == "A"
        assert pilot.app.focused is tree


async def test_o_on_a_non_category_grabs_nothing(ordered_tree):
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        _select(tree, _find_one(tree.root, "uncategorized", file_name="F.md"))
        await pilot.pause()
        await pilot.press("o")
        await pilot.pause()
        assert not tree.grabbing


async def test_the_category_keys_typed_in_a_field_are_text(ordered_tree):
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        _select(tree, _find_one(tree.root, "category", file_name="F.md", category_name="A"))
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press(*"drou123")
        await pilot.pause()
        assert pilot.app.screen.query_one("#word", Input).value == "drou123"
        assert pilot.app.screen.mode == "vocabulary"


async def test_create_leaves_the_lines_it_cannot_read_in_the_file(source_tree):
    path = source_tree / "Vocabulary" / "Food.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("## Meat\n\n", "## Meat\n\n你好\tni3hao3\n"), encoding="utf-8")
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        await _on_meat(pilot)
        await _fill(pilot, word="你", translation="you")
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

    written = path.read_text(encoding="utf-8")
    assert "## Meat\n\n你好\tni3hao3\n" in written
    assert "你\tni3\tyou\n" in written


# -- deleting, renaming and undoing on a category (d / r / u) ----------------


async def _cursor_on(pilot, category_name, file_name="F.md"):
    tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
    _select(tree, _find_one(tree.root, "category", file_name, category_name))
    await pilot.pause()
    return tree


async def _press(pilot, *keys):
    await pilot.press(*keys)
    await pilot.pause()
    await pilot.pause()


async def _rename_to(pilot, name):
    await _press(pilot, "r")
    pilot.app.screen.query_one("#dialog-input").value = name
    await _press(pilot, "enter")


def _messages(pilot):
    return [n.message for n in pilot.app._notifications]


async def test_d_deletes_the_category_and_u_puts_it_back_as_it_was(ordered_tree):
    path = ordered_tree / "Vocabulary" / "F.md"
    before = path.read_text(encoding="utf-8")
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = await _cursor_on(pilot, "B")
        await _press(pilot, "d")
        assert pilot.app.screen.message == "Delete B and its 1 entry?"
        await _press(pilot, "y")

        assert "## B" not in path.read_text(encoding="utf-8")
        # On the next category, and the form is that one's.
        assert tree.cursor_node.data.category_name == "C"
        assert pilot.app.screen.entry._active_target.category_name == "C"

        await _press(pilot, "u")
        assert path.read_text(encoding="utf-8") == before
        assert tree.cursor_node.data.category_name == "B"
        await _press(pilot, "u")
        assert _messages(pilot)[-1] == "Nothing to undo."


async def test_declining_a_delete_writes_nothing(ordered_tree):
    path = ordered_tree / "Vocabulary" / "F.md"
    before = path.read_text(encoding="utf-8")
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        await _cursor_on(pilot, "B")
        await _press(pilot, "d", "n")
        assert path.read_text(encoding="utf-8") == before


async def test_deleting_twice_deletes_two_different_categories(ordered_tree):
    path = ordered_tree / "Vocabulary" / "F.md"
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        await _cursor_on(pilot, "A")
        for _ in range(2):
            await _press(pilot, "d")
            await _press(pilot, "y")
        assert _headings(path) == ["## C", "## D [grammar]", "## E [grammar]"]


async def test_deleting_the_last_category_lands_on_uncategorized(ordered_tree):
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = await _cursor_on(pilot, "X", "Other.md")
        await _press(pilot, "d")
        await _press(pilot, "y")
        assert tree.cursor_node.data.kind == "uncategorized"
        assert tree.cursor_node.data.file_path.name == "Other.md"


async def test_undoing_a_delete_keeps_what_was_added_since(ordered_tree):
    path = ordered_tree / "Vocabulary" / "F.md"
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = await _cursor_on(pilot, "A")
        await _press(pilot, "d")
        await _press(pilot, "y")
        await _fill(pilot, word="你", translation="you")
        pilot.app.screen.entry._create_entry()
        await pilot.pause()
        tree.focus()
        await _press(pilot, "u")

    assert _headings(path)[:2] == ["## A", "## B"]
    assert "你\tni3\tyou\n" in path.read_text(encoding="utf-8")


async def test_r_renames_a_category_and_u_takes_it_back(ordered_tree):
    path = ordered_tree / "Vocabulary" / "F.md"
    before = path.read_text(encoding="utf-8")
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = await _cursor_on(pilot, "D")
        await _rename_to(pilot, "Rules")
        assert path.read_text(encoding="utf-8") == before.replace("## D [", "## Rules [")
        assert pilot.app.screen.entry._active_target.category_name == "Rules"

        await _press(pilot, "u")
        assert path.read_text(encoding="utf-8") == before
        assert tree.cursor_node.data.category_name == "D"


@pytest.mark.parametrize("name", ["B", "Tags", "X [grammar]", "  ", "A"])
async def test_a_name_a_category_cannot_take_changes_nothing(ordered_tree, name):
    path = ordered_tree / "Vocabulary" / "F.md"
    before = path.read_text(encoding="utf-8")
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        await _cursor_on(pilot, "A")
        await _rename_to(pilot, name)
        assert path.read_text(encoding="utf-8") == before


async def test_changes_are_undone_last_first(ordered_tree):
    path = ordered_tree / "Vocabulary" / "F.md"
    before = path.read_text(encoding="utf-8")
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        await _cursor_on(pilot, "A")
        await _rename_to(pilot, "Z")
        await _press(pilot, "d")
        await _press(pilot, "y")
        await _press(pilot, "u")
        assert _headings(path)[0] == "## Z"
        await _press(pilot, "u")
        assert path.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("kind", ["dir", "file", "uncategorized", "new_category"])
async def test_only_a_category_can_be_deleted_or_renamed_in_mode_1(ordered_tree, kind):
    path = ordered_tree / "Vocabulary" / "F.md"
    before = path.read_text(encoding="utf-8")
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        _select(tree, _find_all(tree.root, kind)[-1])
        await pilot.pause()
        for key in ("d", "r", "n", "m"):
            await _press(pilot, key)
            assert isinstance(pilot.app.screen, TreeScreen), key
        assert _messages(pilot) == [
            "Only a category can be deleted.",
            "Only a category can be renamed.",
        ]
        assert path.read_text(encoding="utf-8") == before


async def test_the_category_keys_do_nothing_away_from_the_tree(ordered_tree):
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        await _cursor_on(pilot, "A")
        pilot.app.screen.query_one("#create-button").focus()
        await _press(pilot, "d", "r", "u")
        assert isinstance(pilot.app.screen, TreeScreen)
        assert _messages(pilot) == []


async def test_a_repeated_category_name_is_left_alone(ordered_tree):
    path = ordered_tree / "Vocabulary" / "F.md"
    path.write_text("# F\n\n## A\n\n一\tyi1\tone\n\n## A\n\n二\ter4\ttwo\n", encoding="utf-8")
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        await _cursor_on(pilot, "A")
        await _press(pilot, "d")
        assert isinstance(pilot.app.screen, TreeScreen)
        assert _messages(pilot) == ["A appears more than once in F.md."]


async def test_a_held_category_is_dropped_before_it_can_be_deleted(ordered_tree):
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        await _grab(pilot, tree, "A")
        await _press(pilot, "d")
        assert tree.grabbing
        assert _messages(pilot) == ["Drop the category first (o)."]


async def test_an_undo_that_is_refused_can_be_tried_again(ordered_tree):
    path = ordered_tree / "Vocabulary" / "F.md"
    before = path.read_text(encoding="utf-8")
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        tree = await _cursor_on(pilot, "B")
        await _press(pilot, "d")
        await _press(pilot, "y")
        without_b = path.read_text(encoding="utf-8")
        path.write_text(without_b + "\n## B\n", encoding="utf-8")
        tree.focus()
        for _ in range(2):
            await _press(pilot, "u")
            assert _messages(pilot)[-1] == (
                "There is a new B: the deleted one can't be restored."
            )

        path.write_text(without_b, encoding="utf-8")
        await _press(pilot, "u")
        assert path.read_text(encoding="utf-8") == before


async def test_a_refused_undo_does_not_block_the_ones_before_it(ordered_tree):
    path = ordered_tree / "Vocabulary" / "F.md"
    app = _HostApp(ordered_tree)
    async with app.run_test() as pilot:
        await _cursor_on(pilot, "C")
        await _rename_to(pilot, "C2")
        await _cursor_on(pilot, "B")
        await _press(pilot, "d")
        await _press(pilot, "y")
        with path.open("a", encoding="utf-8") as f:
            f.write("\n## B\n")
        await _press(pilot, "u")
        assert "## C2" in _headings(path)
        await _press(pilot, "u")
        assert "## C" in _headings(path) and "## C2" not in _headings(path)


# -- a file that changed, or can't be written, while the form was filled in --


_FOOD = "# Food\n\n"


@pytest.mark.parametrize(
    "text, message",
    [
        ("## Meat\n\n一\tyi1\tone\n\n## Meat\n", "Meat appears more than once in Food.md."),
        ("## Fish\n", "Meat is no longer in Food.md."),
        ("## Meat [grammar]\n", "Meat is now a grammar category in Food.md."),
    ],
)
async def test_create_writes_nothing_when_its_category_is_not_there(source_tree, text, message):
    path = source_tree / "Vocabulary" / "Food.md"
    async with _HostApp(source_tree).run_test() as pilot:
        await _on_meat(pilot)
        await _fill(pilot, word="你", translation="you", note="a note")
        path.write_text(_FOOD + text, encoding="utf-8")

        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _errors(pilot) == [message]
        assert path.read_text(encoding="utf-8") == _FOOD + text
        assert _value(pilot, "word") == "你"
        assert _value(pilot, "translation") == "you"
        assert _value(pilot, "note") == "a note"


@pytest.mark.parametrize(
    "text, message",
    [
        ("## Conjunctions [grammar]\n\n## Conjunctions [grammar]\n", "Conjunctions appears more than once in G.md."),
        ("## Other [grammar]\n", "Conjunctions is no longer in G.md."),
        ("## Conjunctions\n", "Conjunctions is now a vocabulary category in G.md."),
    ],
)
async def test_a_grammar_create_writes_nothing_when_its_category_is_not_there(
    grammar_tree, text, message
):
    path = grammar_tree / "Grammar" / "G.md"
    async with _HostApp(grammar_tree).run_test() as pilot:
        await _on_conjunctions(pilot)
        pilot.app.screen.query_one("#explanation").value = "Also."
        path.write_text("# G\n\n" + text, encoding="utf-8")

        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _errors(pilot) == [message]
        assert path.read_text(encoding="utf-8") == "# G\n\n" + text
        assert pilot.app.screen.query_one("#explanation").value == "Also."


def _full_disk(*args, **kwargs):
    raise OSError(28, "No space left on device")


_NOT_SAVED = "Could not save {}: No space left on device."


async def test_create_that_cannot_write_keeps_the_form_for_another_try(source_tree, monkeypatch):
    path = source_tree / "Vocabulary" / "Food.md"
    before = path.read_bytes()
    async with _HostApp(source_tree).run_test() as pilot:
        await _on_meat(pilot)
        await _fill(pilot, word="你", translation="you", note="a note")
        with monkeypatch.context() as patch:
            patch.setattr("vimdiomas.writer.tempfile.mkstemp", _full_disk)
            pilot.app.screen.entry._create_entry()
            await pilot.pause()

        assert _messages(pilot) == [_NOT_SAVED.format("Food.md")]
        assert path.read_bytes() == before
        assert _value(pilot, "word") == "你"
        assert _value(pilot, "translation") == "you"
        assert _value(pilot, "note") == "a note"

        pilot.app.screen.entry._create_entry()
        await pilot.pause()
        assert [entry.word for entry in _meat_entries(source_tree)] == ["牛肉", "你"]


async def test_category_changes_that_cannot_be_written_change_nothing(ordered_tree, monkeypatch):
    path = ordered_tree / "Vocabulary" / "F.md"
    async with _HostApp(ordered_tree).run_test() as pilot:
        tree = await _cursor_on(pilot, "C")
        await _press(pilot, "d")
        await _press(pilot, "y")
        before = path.read_text(encoding="utf-8")
        listed = [str(n.label) for n in _find_all(tree.root, "category")]

        await _cursor_on(pilot, "A")
        with monkeypatch.context() as patch:
            patch.setattr("vimdiomas.writer.tempfile.mkstemp", _full_disk)
            await _press(pilot, "d")
            await _press(pilot, "y")
            await _rename_to(pilot, "A2")
            await _press(pilot, "o", "j", "o")
            await _press(pilot, "u")

        assert _messages(pilot)[-4:] == [_NOT_SAVED.format("F.md")] * 4
        assert path.read_text(encoding="utf-8") == before
        assert [str(n.label) for n in _find_all(tree.root, "category")] == listed

        # The history kept the one change that was made.
        await _press(pilot, "u")
        assert "## C" in _headings(path)


async def test_a_category_that_cannot_be_written_is_not_listed(source_tree, monkeypatch):
    async with _HostApp(source_tree).run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        _select(tree, _find_one(tree.root, "new_category", file_name="Food.md"))
        await pilot.pause()
        pilot.app.screen.query_one("#category-name").value = "Fish"
        monkeypatch.setattr("vimdiomas.writer.tempfile.mkstemp", _full_disk)
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert _messages(pilot) == [_NOT_SAVED.format("Food.md")]
        assert pilot.app.screen.query_one("#category-name").value == "Fish"
        assert "Fish" not in [n.data.category_name for n in _find_all(tree.root, "category")]


# -- A word the file could not hold -----------------------------------------


@pytest.mark.parametrize("heading", ["Meat", "Meat [grammar]"])
@pytest.mark.parametrize("word", ["  ", "## Haus"])
async def test_a_blank_word_or_one_that_is_a_heading_is_not_saved(tmp_path, heading, word):
    path = tmp_path / "Food.md"
    path.write_text(f"# Food\n\n## {heading}\n\nRind\tbeef\n", encoding="utf-8")
    before = path.read_text(encoding="utf-8")
    app = _HostApp(tmp_path, language="German", kind=ALPHABETICAL)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        _select(tree, _find_one(tree.root, "category", category_name="Meat"))
        await pilot.pause()
        pilot.app.screen.query_one("#word").value = word
        pilot.app.screen.query_one("#translation").value = "casa"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert path.read_text(encoding="utf-8") == before
        # What was typed is still there to correct.
        assert pilot.app.screen.query_one("#word").value == word
        told = ["A word can't start with ## and a space."] if word.strip() else []
        assert [n.message for n in pilot.app._notifications] == told


async def test_a_category_added_outside_the_app_is_selected_not_repeated(source_tree):
    path = source_tree / "Vocabulary" / "NoUncat.md"
    app = _HostApp(source_tree)
    async with app.run_test() as pilot:
        tree = pilot.app.screen.query_one("#entry-tree", EntryTree)
        _select(tree, _find_one(tree.root, "new_category", file_name="NoUncat.md"))
        await pilot.pause()
        path.write_text(path.read_text(encoding="utf-8") + "\n## Fruit\n", encoding="utf-8")
        edited = path.read_text(encoding="utf-8")

        pilot.app.screen.query_one("#category-name").value = "Fruit"
        pilot.app.screen.entry._create_entry()
        await pilot.pause()

        assert path.read_text(encoding="utf-8") == edited
        assert str(tree.cursor_node.label) == "Fruit"
        assert pilot.app.screen.entry._active_target.category_name == "Fruit"
        assert pilot.app.focused.id == "word"
