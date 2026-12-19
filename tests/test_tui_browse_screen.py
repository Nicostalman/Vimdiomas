from pathlib import Path
from unittest.mock import patch

import pytest
from rich.cells import cell_len

from vimdiomas.languages import ALPHABETICAL, CHARACTER_PHONETIC
from vimdiomas.store import ContentHit
from vimdiomas.tui.palette import ThemedApp
from vimdiomas.tui.screens.base import ModeBar
from vimdiomas.tui.screens.browse import (
    BrowseScreen,
    format_row,
    hit_fields,
    hit_location,
    hit_style,
    list_pdfs,
)
from vimdiomas.tui.screens.panels import Panel
from textual.app import App
from textual.widgets import Input, OptionList, Static


class _HostApp(App):
    """Browse on its own, in the mode it opens in unless told another."""

    def __init__(
        self, tree_root: Path, *, kind=CHARACTER_PHONETIC, mode: str | None = None
    ) -> None:
        super().__init__()
        self._mode = mode
        self._tree_root = tree_root
        self._kind = kind

    def on_mount(self) -> None:
        screen = BrowseScreen(self._tree_root, kind=self._kind)
        if self._mode is not None:
            screen.mode = self._mode
        self.push_screen(screen)


class _StyledHostApp(_HostApp, ThemedApp):
    """The same with the app's own stylesheet, for what depends on the layout."""


@pytest.fixture
def tree(tmp_path):
    tree_root = tmp_path / "tree-Chinese"
    (tree_root / "Vocabulary").mkdir(parents=True)
    (tree_root / "Grammar").mkdir(parents=True)

    (tree_root / "Vocabulary" / "Food.md").write_text(
        "# Food\n\n苹果\tping2guo3\tapple\n\n## Tags\n\n#food #travel\n",
        encoding="utf-8",
    )
    (tree_root / "Grammar" / "Asking for directions.md").write_text(
        "# Asking for directions\n\n请问\tqing3wen4\texcuse me\n\n"
        '## Tags\n\n#travel #"C1 exam"\n',
        encoding="utf-8",
    )
    (tree_root / "Vocabulary" / "Numbers.md").write_text(
        "# Numbers\n\n一\tyi1\tone\n", encoding="utf-8"
    )

    (tree_root / "Vocabulary" / "Food.pdf").write_bytes(b"%PDF fake")
    (tree_root / "Grammar" / "Asking for directions.pdf").write_bytes(b"%PDF fake")
    # Numbers.md deliberately not compiled yet.

    return tree_root


def _labels(screen):
    results = screen.query_one("#results", OptionList)
    return [str(option.prompt) for option in results._options]


async def test_list_pdfs_returns_relative_paths(tree):
    paths = {str(p) for p in list_pdfs(tree)}
    assert paths == {"Vocabulary/Food.pdf", "Grammar/Asking for directions.pdf"}


async def test_unfiltered_lists_all_notebook_pdfs(tree):
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        labels = _labels(pilot.app.screen)
        assert set(labels) == {"Vocabulary/Food.pdf", "Grammar/Asking for directions.pdf"}


async def test_filename_filter_ranks_via_fuzzy(tree):
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        pilot.app.screen.query_one("#query").value = "Food"
        await pilot.pause()
        labels = _labels(pilot.app.screen)
        assert labels[0] == "Vocabulary/Food.pdf"


async def test_no_matches_shows_empty_state(tree):
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        pilot.app.screen.query_one("#query").value = "zzz"
        await pilot.pause()
        assert _labels(pilot.app.screen) == []
        assert pilot.app.screen.query_one("#empty-state", Static).display is True
        assert pilot.app.screen.query_one("#results", OptionList).display is False


async def test_capital_l_from_results_panel_does_nothing(tree):
    # L is a printable character, so it only switches panels when focus
    # starts outside any Input (a focused Input intercepts it as a keystroke
    # instead - see test_shift_left_from_input_does_not_switch_panel for
    # that case). One panel, so there's nowhere to switch to.
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        results = pilot.app.screen.query_one("#results", OptionList)
        results.focus()
        await pilot.pause()

        await pilot.press("L")
        await pilot.pause()
        assert pilot.app.focused is results


async def test_shift_left_from_input_does_not_switch_panel(tree):
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        await pilot.pause()
        query = pilot.app.screen.query_one("#query")

        await pilot.press("shift+left")
        await pilot.pause()
        assert pilot.app.focused is query


async def test_the_search_is_above_the_results(tree):
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        await pilot.pause()
        panels = list(pilot.app.screen.query(Panel))
        assert [panel.id for panel in panels] == ["query-panel", "results-panel"]
        assert panels[0].region.y < panels[1].region.y


async def test_escape_from_the_field_focuses_its_panel(tree):
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert pilot.app.focused is pilot.app.screen.query_one("#query-panel", Panel)


# -- M3 · Search by content: two panels make the backpanel reachable ----


async def test_j_k_move_between_the_two_panels(tree):
    # From a panel itself, which a field has to climb to with escape.
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("escape", "J")
        await pilot.pause()
        assert pilot.app.focused is pilot.app.screen.query_one("#results", OptionList)

        await pilot.press("escape", "K")
        await pilot.pause()
        assert pilot.app.focused is pilot.app.screen.query_one("#query", Input)


@pytest.mark.parametrize(
    ("key", "target"),
    [("K", "query"), ("shift+up", "query"), ("J", "results"), ("shift+down", "results")],
)
async def test_shift_k_leaves_the_results_without_escape(tree, key, target):
    # Nothing is below them, so shift with j stays.
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        pilot.app.screen.query_one("#results", OptionList).focus()
        await pilot.pause()

        await pilot.press(key)
        await pilot.pause()
        assert pilot.app.focused is pilot.app.screen.query_one(f"#{target}")


async def test_capital_j_in_a_field_is_a_letter(tree):
    app = _HostApp(tree)
    async with app.run_test() as pilot:
        await pilot.pause()
        query = pilot.app.screen.query_one("#query", Input)
        await pilot.press("J")
        await pilot.pause()
        assert pilot.app.focused is query
        assert query.value == "J"


async def test_q_from_results_pops_the_screen(tree):
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        results = pilot.app.screen.query_one("#results", OptionList)
        results.focus()
        await pilot.pause()
        screens_before = len(pilot.app.screen_stack)
        await pilot.press("q")
        await pilot.pause()
        assert len(pilot.app.screen_stack) == screens_before - 1


async def test_opening_highlights_the_first_result(tree):
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        await pilot.pause()
        results = pilot.app.screen.query_one("#results", OptionList)
        assert results.highlighted == 0


async def test_filtering_highlights_the_first_result(tree):
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        pilot.app.screen.query_one("#query").value = "Food"
        await pilot.pause()
        results = pilot.app.screen.query_one("#results", OptionList)
        assert results.highlighted == 0


# -- 1 and 2 change the mode, tab the panel --------------------------------


def _assert_mode(screen, mode):
    assert screen.mode == mode
    bar = screen.query_one(ModeBar)
    assert bar.mode == mode
    assert str(bar.render()) == "1 Content  2 Filename"
    assert screen.query_one("#query", Input).placeholder == {
        "content": "Search entries and categories",
        "filename": "Filter by filename",
    }[mode]


async def test_opening_starts_in_content_mode(tree):
    async with _HostApp(tree).run_test() as pilot:
        await pilot.pause()
        _assert_mode(pilot.app.screen, "content")


async def test_1_and_2_change_the_mode_from_the_results(tree):
    async with _HostApp(tree).run_test() as pilot:
        screen = pilot.app.screen
        await pilot.pause()
        # Nothing searched yet, so no list: the panel itself takes the focus.
        await pilot.press("tab")
        await pilot.pause()
        panel = screen.query_one("#results-panel", Panel)
        assert pilot.app.focused is panel

        for key, mode, focused in [
            ("2", "filename", screen.query_one("#results", OptionList)),
            ("2", "filename", screen.query_one("#results", OptionList)),
            ("1", "content", panel),
            ("2", "filename", screen.query_one("#results", OptionList)),
        ]:
            await pilot.press(key)
            await pilot.pause()
            _assert_mode(screen, mode)
            assert pilot.app.focused is focused


async def test_1_and_2_change_the_mode_from_the_panel_of_the_field(tree):
    async with _HostApp(tree).run_test() as pilot:
        await pilot.pause()
        await pilot.press("escape", "2")
        await pilot.pause()
        _assert_mode(pilot.app.screen, "filename")
        assert pilot.app.focused is pilot.app.screen.query_one("#query-panel", Panel)


async def test_1_and_2_in_the_field_are_text(tree):
    async with _HostApp(tree).run_test() as pilot:
        await pilot.pause()
        await pilot.press(*"he2")
        await pilot.pause()
        assert pilot.app.screen.query_one("#query", Input).value == "he2"
        _assert_mode(pilot.app.screen, "content")


@pytest.mark.parametrize("key", ["tab", "shift+tab"])
async def test_tab_goes_from_one_panel_to_the_other(tree, key):
    async with _HostApp(tree, mode="filename").run_test() as pilot:
        await pilot.pause()
        for target in ("results", "query", "results"):
            await pilot.press(key)
            await pilot.pause()
            assert pilot.app.focused is pilot.app.screen.query_one(f"#{target}")
        _assert_mode(pilot.app.screen, "filename")


async def test_tab_on_a_focused_panel_goes_to_the_other_one(tree):
    async with _HostApp(tree).run_test() as pilot:
        await pilot.pause()
        await pilot.press("escape", "tab")
        await pilot.pause()
        # Empty: the panel itself, from where tab still comes back.
        assert pilot.app.focused is pilot.app.screen.query_one("#results-panel", Panel)

        await pilot.press("tab")
        await pilot.pause()
        assert pilot.app.focused is pilot.app.screen.query_one("#query", Input)


async def test_tab_on_the_backpanel_goes_into_the_search(tree):
    async with _HostApp(tree).run_test() as pilot:
        await pilot.pause()
        await pilot.press("escape", "escape", "tab")
        await pilot.pause()
        assert pilot.app.focused is pilot.app.screen.query_one("#query", Input)


async def test_query_text_is_kept_across_a_mode_toggle(tree):
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        query = pilot.app.screen.query_one("#query", Input)
        query.value = "你好"
        await pilot.pause()

        await pilot.press("tab", "1")
        await pilot.pause()

        assert pilot.app.screen.mode == "content"
        assert pilot.app.screen.query_one("#query", Input).value == "你好"


async def test_reopening_browse_starts_in_content_mode_again(tree):
    app = _HostApp(tree)
    async with app.run_test() as pilot:
        await pilot.press("tab", "2")
        await pilot.pause()
        assert pilot.app.screen.mode == "filename"

        pilot.app.pop_screen()
        await pilot.pause()
        pilot.app.push_screen(BrowseScreen(tree, kind=CHARACTER_PHONETIC))
        await pilot.pause()
        assert pilot.app.screen.mode == "content"


# -- M3 · Search by content: enter moves between fields ---------------------


async def test_enter_in_query_focuses_results_when_present(tree):
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        results = pilot.app.screen.query_one("#results", OptionList)
        assert pilot.app.focused is results


async def test_enter_in_query_stays_there_without_results(tree):
    app = _HostApp(tree, mode="filename")
    async with app.run_test() as pilot:
        query = pilot.app.screen.query_one("#query", Input)
        query.value = "nothing matches this"
        await pilot.pause()

        await pilot.press("enter")
        await pilot.pause()
        assert pilot.app.focused is query


async def test_selecting_a_result_opens_it(tree):
    app = _HostApp(tree, mode="filename")
    with patch("vimdiomas.tui.screens.browse.open_file") as mock_open_file:
        async with app.run_test() as pilot:
            results = pilot.app.screen.query_one("#results", OptionList)
            results.focus()
            results.highlighted = results.options.index(results.get_option("Vocabulary/Food.pdf"))
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()

            mock_open_file.assert_called_once_with(tree / "Vocabulary" / "Food.pdf")


# -- Bracket text is text, not markup -------------------


async def test_bracket_filenames_are_listed_literally(tmp_path):
    tree_root = tmp_path / "tree"
    tree_root.mkdir()
    (tree_root / "[b]x.md").write_text("# [b]x\n", encoding="utf-8")
    (tree_root / "[b]x.pdf").write_bytes(b"%PDF fake")
    app = _HostApp(tree_root, mode="filename")
    async with app.run_test() as pilot:
        results = pilot.app.screen.query_one("#results", OptionList)
        # What is drawn, not just what is stored: an OptionList parses a `str`
        # prompt as markup at render time.
        visual = results._get_visual(results.get_option_at_index(0))
        assert str(visual) == "[b]x.pdf"


# -- M3 · Search by content: format_row() / hit_fields() / hit_location() --


def _hit(**kwargs) -> ContentHit:
    defaults = dict(kind="entry", source=Path("Vocabulary/x.md"), file_label="Vocabulary/x")
    defaults.update(kwargs)
    return ContentHit(**defaults)


def test_format_row_fits_whole():
    row = format_row(["你好", "nǐhǎo", "hola"], "Vocabulary/Saludos › Saludos", 60)
    assert str(row) == "你好  nǐhǎo  hola               Vocabulary/Saludos › Saludos"


def test_format_row_cuts_the_longest_field_first():
    row = format_row(["aaaaaaaaaa", "b"], "X", 10)
    assert str(row) == "aaa…  b  X"


def test_format_row_cuts_location_from_the_left_once_fields_are_at_minimum():
    row = format_row(["aaaaaaaaaa", "bbbbbbbbbb"], "deeplocationname", 10)
    text = str(row)
    assert cell_len(text) <= 10
    assert text.startswith("a…  b…")
    assert "…" in text[text.index("  ", 6) :]  # the location itself was cut too


def test_format_row_hanzi_counts_as_two_cells_not_one_character():
    row = format_row(["番茄番茄番茄番茄番茄", "一些翻译文字"], "Vocabulary/Food › Fruits", 40)
    assert cell_len(str(row)) == 40


def test_format_row_brackets_are_literal():
    row = format_row(["[b]x"], "Vocabulary/x", 40)
    assert "[b]x" in str(row)


@pytest.mark.parametrize("width", range(8, 121))
def test_format_row_never_exceeds_width(width):
    fields = [
        "你好你好你好你好你好你好你好你好你好你好",
        "nǐhǎonǐhǎonǐhǎonǐhǎonǐhǎonǐhǎo",
        "a rather long translation that keeps going and going",
    ]
    location = "Grammar/Some long file name here › Some rather long category name"
    assert cell_len(str(format_row(fields, location, width))) <= width


def test_hit_fields_chinese_entry_tone_marks_and_drops_empty_translation():
    hit = _hit(word="你好", reading="ni3hao3", translation="")
    assert hit_fields(hit, CHARACTER_PHONETIC) == ["你好", "nǐhǎo"]


@pytest.mark.parametrize("reading", ["xiao3zhong1da4hao4", "xiao3/zhong1/da4hao4"])
def test_hit_fields_chinese_reading_shows_the_words_slashes(reading):
    """An entry stored before M5 takes them from its word."""
    hit = _hit(word="小/中/大號", reading=reading, translation="talle")
    assert hit_fields(hit, CHARACTER_PHONETIC) == ["小/中/大號", "xiǎo/zhōng/dàhào", "talle"]


def test_hit_fields_grammar_reading_keeps_its_plain_text():
    hit = _hit(word="從 + A + 到", reading="cong2 + A + dao4", translation="", grammar=True)
    assert hit_fields(hit, CHARACTER_PHONETIC) == ["從 + A + 到", "cóng + A + dào"]


def test_hit_fields_alphabetical_entry_has_no_reading():
    hit = _hit(word="Haus", translation="house")
    assert hit_fields(hit, ALPHABETICAL) == ["Haus", "house"]


def test_hit_fields_category_is_its_bare_name():
    category = _hit(kind="category", name="Saludos")
    assert hit_fields(category, CHARACTER_PHONETIC) == ["Saludos"]


def test_hit_style_is_bold_for_categories_only():
    category = _hit(kind="category", name="Saludos")
    entry = _hit(kind="entry", word="你好", translation="hola")
    assert hit_style(category) == "bold"
    assert hit_style(entry) == ""


def test_format_row_style_covers_fields_not_location():
    row = format_row(["Saludos"], "Vocabulary/Food", 40, style="bold")
    spans = {(span.start, span.end, span.style) for span in row.spans}
    assert (0, len("Saludos"), "bold") in spans
    assert all(span.style != "bold" or span.end <= len("Saludos") for span in row.spans)
    assert any(span.style == "dim" for span in row.spans)


def test_hit_location_variants():
    uncategorized = _hit(file_label="Vocabulary/Repaso clase 2")
    assert hit_location(uncategorized) == "Vocabulary/Repaso clase 2"

    under_category = _hit(file_label="Vocabulary/Saludos", category="Saludos")
    assert hit_location(under_category) == "Vocabulary/Saludos › Saludos"

    category_row = _hit(kind="category", file_label="Vocabulary/Saludos", name="Saludos")
    assert hit_location(category_row) == "Vocabulary/Saludos"


# -- M3 · Search by content: content mode in Browse -------------------------


@pytest.fixture
def content_tree(tmp_path):
    root = tmp_path / "tree-Chinese"
    vocab = root / "Vocabulary"
    vocab.mkdir(parents=True)
    (vocab / "Saludos.md").write_text(
        "# Saludos\n\n"
        "你\tni3\tyou\n\n"
        "## Saludos\n\n"
        "你好\tni3hao3\thola\n"
        "番茄\tfan1qie2\ttomate\n\n"
        "## Tags\n\n#greeting\n",
        encoding="utf-8",
    )
    grammar = root / "Grammar"
    grammar.mkdir(parents=True)
    (grammar / "Conjunctions.md").write_text(
        "# Conjunctions\n\n"
        "## Linking words [grammar]\n\n"
        "A copulative conjunction.\n\n"
        "和\the2\tand\n",
        encoding="utf-8",
    )
    (vocab / "Saludos.pdf").write_bytes(b"%PDF fake")
    # Conjunctions.md deliberately left uncompiled.
    return root


async def test_empty_query_shows_the_content_hint(content_tree):
    app = _HostApp(content_tree)
    async with app.run_test() as pilot:
        await pilot.pause()
        empty = pilot.app.screen.query_one("#empty-state", Static)
        assert empty.display is True
        assert "Type to search" in str(empty.render())
        assert pilot.app.screen.query_one("#results", OptionList).display is False


async def test_content_mode_hanzi_pinyin_and_translation_find_the_same_entry(content_tree):
    app = _HostApp(content_tree)
    async with app.run_test() as pilot:
        await pilot.pause()
        query = pilot.app.screen.query_one("#query", Input)

        for text in ("你好", "nihao", "hola"):
            query.value = text
            await pilot.pause()
            labels = _labels(pilot.app.screen)
            assert any("你好" in label and "nǐhǎo" in label and "hola" in label for label in labels), (
                text,
                labels,
            )


async def test_content_mode_category_rows_and_grammar_entries(content_tree):
    app = _HostApp(content_tree)
    async with app.run_test() as pilot:
        await pilot.pause()
        query = pilot.app.screen.query_one("#query", Input)

        query.value = "salu"
        await pilot.pause()
        assert any("Saludos" in label for label in _labels(pilot.app.screen))

        query.value = "linking"
        await pilot.pause()
        assert any("Linking words" in label for label in _labels(pilot.app.screen))

        query.value = "he2"
        await pilot.pause()
        assert any("和" in label for label in _labels(pilot.app.screen))


@pytest.mark.parametrize("count", [1, 60])
@pytest.mark.parametrize("width", [60, 80, 120])
async def test_a_content_row_fills_one_line_with_or_without_a_scrollbar(tmp_path, count, width):
    (tmp_path / "Food.md").write_text(
        "# Food\n\n## Meat\n\n" + "牛肉\tniu2rou4\tbeef\n" * count, encoding="utf-8"
    )

    async with _StyledHostApp(tmp_path).run_test(size=(width, 30)) as pilot:
        await pilot.pause()
        pilot.app.screen.query_one("#query", Input).value = "beef"
        await pilot.pause()

        results = pilot.app.screen.query_one("#results", OptionList)
        assert results.option_count == count
        assert results.show_vertical_scrollbar is (count > 1)
        assert results.virtual_size.height == count
        # Nothing to spare either: the location ends where the row does.
        assert results.render_line(0).text.endswith("Food › Meat")


async def test_content_mode_no_matches(content_tree):
    app = _HostApp(content_tree)
    async with app.run_test() as pilot:
        await pilot.pause()
        query = pilot.app.screen.query_one("#query", Input)
        query.value = "xyznonexistent"
        await pilot.pause()

        assert _labels(pilot.app.screen) == []
        empty = pilot.app.screen.query_one("#empty-state", Static)
        assert empty.display is True
        assert str(empty.render()) == "No matches."


async def test_enter_on_an_entry_result_opens_its_compiled_pdf(content_tree):
    app = _HostApp(content_tree)
    with patch("vimdiomas.tui.screens.base.open_file") as mock_open_file:
        async with app.run_test() as pilot:
            await pilot.pause()
            query = pilot.app.screen.query_one("#query", Input)
            query.value = "你好"
            await pilot.pause()

            results = pilot.app.screen.query_one("#results", OptionList)
            results.focus()
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()

            mock_open_file.assert_called_once_with(content_tree / "Vocabulary" / "Saludos.pdf")


async def test_enter_on_an_uncompiled_result_compiles_then_opens(content_tree, monkeypatch):
    compile_calls = []

    def _fake_compile(src, dst, **kwargs):
        compile_calls.append((src, dst))
        dst.write_bytes(b"%PDF-fake")

    monkeypatch.setattr("vimdiomas.tui.screens.base.compile_file", _fake_compile)

    app = _HostApp(content_tree)
    with patch("vimdiomas.tui.screens.base.open_file") as mock_open_file:
        async with app.run_test() as pilot:
            await pilot.pause()
            query = pilot.app.screen.query_one("#query", Input)
            query.value = "linking"
            await pilot.pause()

            results = pilot.app.screen.query_one("#results", OptionList)
            results.focus()
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()

            md_path = content_tree / "Grammar" / "Conjunctions.md"
            pdf_path = content_tree / "Grammar" / "Conjunctions.pdf"
            assert compile_calls == [(md_path, pdf_path)]
            mock_open_file.assert_called_once_with(pdf_path)


async def test_enter_on_a_result_from_a_file_that_fails_to_compile_notifies(content_tree, monkeypatch):
    import subprocess

    monkeypatch.setattr(
        "vimdiomas.tui.screens.base.compile_file",
        lambda *a, **kw: (_ for _ in ()).throw(
            subprocess.CalledProcessError(43, ["pandoc"], stderr=b"! boom\n")
        ),
    )

    app = _HostApp(content_tree)
    with patch("vimdiomas.tui.screens.base.open_file") as mock_open_file:
        async with app.run_test() as pilot:
            await pilot.pause()
            query = pilot.app.screen.query_one("#query", Input)
            query.value = "linking"
            await pilot.pause()

            results = pilot.app.screen.query_one("#results", OptionList)
            results.focus()
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()

            mock_open_file.assert_not_called()
            [note] = [n for n in pilot.app._notifications if n.severity == "error"]
            assert "Conjunctions.md" in note.message


# -- An unreadable source is left out, silently ----------------


def _notes(pilot):
    return [n.message for n in pilot.app._notifications]


async def test_content_mode_skips_an_unreadable_file(content_tree):
    (content_tree / "Vocabulary" / "0-Bad.md").write_bytes(b"# Bad\n\xff\n")

    app = _HostApp(content_tree)
    async with app.run_test() as pilot:
        await pilot.pause()
        pilot.app.screen.query_one("#query", Input).value = "ni"
        await pilot.pause()

        assert any("你好" in label for label in _labels(pilot.app.screen))
        assert _notes(pilot) == []
        assert pilot.app.is_running


async def test_enter_on_a_result_whose_source_went_bad_notifies(content_tree):
    app = _HostApp(content_tree)
    with patch("vimdiomas.tui.screens.base.open_file") as mock_open_file:
        async with app.run_test() as pilot:
            await pilot.pause()
            pilot.app.screen.query_one("#query", Input).value = "linking"
            await pilot.pause()
            (content_tree / "Grammar" / "Conjunctions.md").write_bytes(b"# Bad\n\xff\n")

            pilot.app.screen.query_one("#results", OptionList).focus()
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()

            mock_open_file.assert_not_called()
            [note] = [n for n in pilot.app._notifications if n.severity == "error"]
            assert "Conjunctions.md" in note.message
            assert "could not be read: " in note.message
            assert pilot.app.is_running


async def test_content_mode_bracket_row_shows_literal_brackets(tmp_path):
    root = tmp_path / "tree"
    vocab = root / "Vocabulary"
    vocab.mkdir(parents=True)
    (vocab / "Brackets.md").write_text("# Brackets\n\n[b]x\tzi4\ttranslation\n", encoding="utf-8")

    app = _HostApp(root)
    async with app.run_test() as pilot:
        await pilot.pause()
        query = pilot.app.screen.query_one("#query", Input)
        query.value = "[b]x"
        await pilot.pause()

        results = pilot.app.screen.query_one("#results", OptionList)
        visual = results._get_visual(results.get_option_at_index(0))
        assert "[b]x" in str(visual)


async def test_german_tree_content_mode_word_and_translation(tmp_path):
    root = tmp_path / "tree-German"
    vocab = root / "Vocabulary"
    vocab.mkdir(parents=True)
    (vocab / "Essen.md").write_text(
        "# Essen\n\nÜber\tabout\n\n## Essen\n\nHaus\thouse\n", encoding="utf-8"
    )

    app = _HostApp(root, kind=ALPHABETICAL)
    async with app.run_test() as pilot:
        await pilot.pause()
        query = pilot.app.screen.query_one("#query", Input)

        for text in ("Über", "about", "uber"):
            query.value = text
            await pilot.pause()
            labels = _labels(pilot.app.screen)
            assert any("Über" in label and "about" in label for label in labels), (text, labels)

        query.value = "essen"
        await pilot.pause()
        assert any("Essen" in label for label in _labels(pilot.app.screen))
