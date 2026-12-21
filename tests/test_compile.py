import dataclasses
import random
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from vimdiomas import compile as compile_module
from vimdiomas.compile import (
    _pair_hanzi_pinyin,
    compile_all,
    compile_file,
    notebook_path_for,
    render_markdown,
)
from vimdiomas.languages import ALPHABETICAL, CHARACTER_PHONETIC
from vimdiomas.models import Category, Deck, Entry, Explanation
from vimdiomas.parser import parse


def _grammar_deck(deck: Deck) -> Deck:
    """`deck` with every entry in a grammar category: its categories marked
    grammar, and its uncategorized entries (always vocabulary) moved into a
    grammar category of their own."""
    categories = [dataclasses.replace(category, grammar=True) for category in deck.categories]
    if deck.uncategorized:
        categories.insert(0, Category(name="G", entries=deck.uncategorized, grammar=True))
    return dataclasses.replace(deck, uncategorized=[], categories=categories)

# The last column wraps at the width the others leave.
_GLOSS_COLUMN = r">{\raggedright\arraybackslash}p{\GlossColumn}"
_THREE_COLUMNS = r"\begin{longtable}{l@{\hspace{2em}}l@{\hspace{2em}}" + _GLOSS_COLUMN + "}"
_TWO_COLUMNS = r"\begin{longtable}{l@{\hspace{2em}}" + _GLOSS_COLUMN + "}"


def test_render_markdown_table_structure_and_tone_marks():
    deck = Deck(
        title="Food",
        uncategorized=[Entry(word="苹果", reading="ping2guo3", translation="apple")],
        categories=[
            Category(
                name="Meat",
                entries=[Entry(word="牛肉", reading="niu2rou4", translation="beef")],
            )
        ],
    )

    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)

    assert "title: Food" in markdown
    assert "{\\Large 苹果} & pínguǒ & apple \\\\" not in markdown  # sanity: not garbled (wrong tone)
    assert "{\\Large 苹果} & píngguǒ & apple \\\\" in markdown
    assert "## Meat" in markdown
    assert "{\\Large 牛肉} & niúròu & beef \\\\" in markdown
    assert "```{=latex}" in markdown
    assert _THREE_COLUMNS in markdown
    assert "Hanzi" not in markdown
    assert "Pinyin" not in markdown
    assert "\\toprule" not in markdown


def test_render_markdown_inlines_note():
    deck = Deck(
        title="Food",
        categories=[
            Category(
                name="Vegetables",
                entries=[
                    Entry(
                        word="番茄",
                        reading="fan1qie2",
                        translation="tomato",
                        note="sometimes called 西红柿 in the north",
                    )
                ],
            )
        ],
    )

    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)
    assert r"tomato \textit{(sometimes called 西红柿 in the north)}" in markdown


def test_render_markdown_omits_tags_section():
    deck = Deck(title="Food", tags=["food", "travel"])
    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)
    assert "Tags" not in markdown
    assert "food" not in markdown


def test_render_markdown_escapes_latex_special_characters():
    deck = Deck(
        title="Food",
        uncategorized=[
            Entry(word="百分之五十", reading="bai3fen1zhi5wushi2", translation="50% & up_front #1 {x} $5")
        ],
    )

    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)

    assert r"50\% \& up\_front \#1 \{x\} \$5" in markdown


def test_render_markdown_empty_category_is_bare_heading():
    deck = Deck(
        title="Food",
        categories=[Category(name="New Category", entries=[])],
    )

    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)

    assert "## New Category" in markdown
    assert "longtable" not in markdown


# -- hanzi/pinyin pairing ----------------------------------


def test_pair_hanzi_pinyin_pairs_each_character_in_order():
    assert _pair_hanzi_pinyin("天气", "tian1qi4") == [("天", "tiān"), ("气", "qì")]


def test_pair_hanzi_pinyin_non_hanzi_characters_get_no_syllable():
    assert _pair_hanzi_pinyin("...", "") == [(".", ""), (".", ""), (".", "")]


def test_pair_hanzi_pinyin_neutral_tone():
    assert _pair_hanzi_pinyin("好啦", "hao3la5") == [("好", "hǎo"), ("啦", "la")]


def test_pair_hanzi_pinyin_extra_hanzi_past_syllable_list_does_not_raise():
    assert _pair_hanzi_pinyin("你好吗", "ni3hao3") == [
        ("你", "nǐ"),
        ("好", "hǎo"),
        ("吗", ""),
    ]


# -- grammar categories ---------------------------------------------------


def test_render_markdown_interleaves_explanations_with_entries_in_order():
    deck = Deck(
        title="Grammar",
        categories=[
            Category(
                name="Conjunctions",
                grammar=True,
                entries=[
                    Explanation("Joins two words."),
                    Entry(word="和", reading="he2", translation="and"),
                    Entry(word="也", reading="ye3", translation="also"),
                    Explanation("Offers a choice."),
                    Entry(word="或者", reading="huo4zhe3", translation="or"),
                ],
            )
        ],
    )

    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)

    first = markdown.index("Joins two words.")
    he = markdown.index(r"\HanziPinyin{和}{hé}")
    ye = markdown.index(r"\HanziPinyin{也}{yě}")
    second = markdown.index("Offers a choice.")
    huo = markdown.index(r"\HanziPinyin{或}{huò}")
    assert first < he < ye < second < huo
    assert markdown.count("```{=latex}") == 1


def test_render_markdown_explanation_is_escaped_and_curled():
    deck = Deck(
        title="G",
        categories=[Category(name="Use", grammar=True, entries=[Explanation('Use "A & B" 50%')])],
    )
    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)
    assert r"\GrammarExplanation{Use “A \& B” 50\%}" in markdown


@pytest.mark.parametrize("text", ['* 象形字 - "A & B"', '*象形字 - "A & B"'])
def test_an_explanation_starting_with_an_asterisk_is_a_subtitle(text):
    deck = Deck(
        title="Grammar",
        categories=[Category(name="Use", grammar=True, entries=[Explanation(text)])],
    )
    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)
    assert r"\GrammarSubtitle{象形字 (xiàngxíngzì) - “A \& B”}" in markdown
    assert r"\GrammarExplanation" not in markdown


@pytest.mark.parametrize("text", ["*", "** two", "a * b", "*Very* common"])
def test_any_other_asterisk_in_an_explanation_is_text(text):
    deck = Deck(
        title="Grammar",
        categories=[Category(name="Use", grammar=True, entries=[Explanation(text)])],
    )
    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)
    assert rf"\GrammarExplanation{{{text}}}" in markdown


def test_an_explanations_hanzi_get_their_pinyin_only_in_a_language_with_a_reading():
    deck = Deck(
        title="G",
        categories=[Category(name="Use", grammar=True, entries=[Explanation('他说"要"')])],
    )
    chinese = render_markdown(deck, kind=CHARACTER_PHONETIC)
    assert r"\GrammarExplanation{他说 (tāshuō)“要 (yào)”}" in chinese
    assert r"\GrammarExplanation{他说“要”}" in render_markdown(deck, kind=ALPHABETICAL)


def test_render_markdown_has_no_level_three_headings():
    text = (Path(__file__).parent / "fixtures" / "Grammar.md").read_text(encoding="utf-8")
    deck, _ = parse(text, "Grammar", kind=CHARACTER_PHONETIC)
    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)
    assert "###" not in markdown


def test_render_markdown_puts_grammar_after_vocabulary_with_a_rule_between():
    deck = Deck(
        title="U6",
        categories=[
            Category(name="Use", grammar=True, entries=[Explanation("Say it.")]),
            Category(name="Meat", entries=[Entry(word="肉", reading="rou4", translation="meat")]),
        ],
    )
    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)
    meat = markdown.index("## Meat")
    rule = markdown.index(compile_module.SECTION_RULE)
    use = markdown.index("## Use")
    assert meat < rule < use
    assert markdown.count(compile_module.SECTION_RULE) == 1


@pytest.mark.parametrize(
    "deck",
    [
        Deck(title="V", categories=[Category(name="Meat")]),
        Deck(title="V", uncategorized=[Entry(word="肉", reading="rou4", translation="meat")]),
        Deck(title="G", categories=[Category(name="Use", grammar=True)]),
        Deck(title="E"),
    ],
    ids=["vocabulary-only", "uncategorized-only", "grammar-only", "empty"],
)
def test_render_markdown_draws_no_rule_unless_the_file_has_both(deck):
    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)
    assert compile_module.SECTION_RULE not in markdown


def test_render_markdown_uncategorized_entries_count_as_vocabulary_for_the_rule():
    deck = Deck(
        title="U6",
        uncategorized=[Entry(word="肉", reading="rou4", translation="meat")],
        categories=[Category(name="Use", grammar=True)],
    )
    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)
    assert markdown.index(r"\begin{longtable}") < markdown.index(compile_module.SECTION_RULE)


def test_render_markdown_drops_the_grammar_marker_from_the_heading():
    deck, _ = parse(
        "# G\n\n## Conjunctions [grammar]\n\n和\the2\tand\n", "G", kind=CHARACTER_PHONETIC
    )
    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)
    assert "## Conjunctions\n" in markdown
    assert "[grammar]" not in markdown


def _conjunctions_deck():
    """Shaped like a real Grammar/Conjunctions.md: a grammar
    category, an entry with no reading, an entry with a note, and an
    explanation between entries."""
    return Deck(
        title="Grammar",
        categories=[
            Category(
                name="Conjunctions",
                grammar=True,
                entries=[
                    Entry(word="...", reading="", translation="ellipsis"),
                    Entry(word="好啦", reading="hao3la5", translation="ok then", note="test none"),
                    Explanation("A copulative conjunction."),
                    Entry(word="和", reading="he2", translation="and"),
                ],
            )
        ],
    )


def test_render_markdown_grammar_category_emits_hanzipinyin_not_longtable():
    markdown = render_markdown(_conjunctions_deck(), kind=CHARACTER_PHONETIC)

    assert r"\HanziPinyin" in markdown
    assert "longtable" not in markdown


@pytest.mark.parametrize("kind", [CHARACTER_PHONETIC, ALPHABETICAL])
def test_a_note_in_a_grammar_category_is_not_printed(kind):
    reading = "a1" if kind.has_reading else ""
    entry = Entry("啊", reading, "ah", note="an old note")
    deck = Deck(title="G", categories=[Category(name="Use", entries=[entry], grammar=True)])
    markdown = render_markdown(deck, kind=kind)
    assert "{ah}" in markdown
    assert "an old note" not in markdown


@pytest.mark.parametrize(
    "kind, reading, head",
    [
        (
            CHARACTER_PHONETIC,
            "cong2 dao4",
            r"\HanziPinyin{從}{cóng}\HanziPinyin{ }{}\HanziPinyin{+}{}\HanziPinyin{ }{}"
            r"\HanziPinyin{lugar}{}\HanziPinyin{ }{}\HanziPinyin{A}{}\HanziPinyin{ }{}"
            r"\HanziPinyin{+}{}\HanziPinyin{ }{}\HanziPinyin{到}{dào}",
        ),
        (
            CHARACTER_PHONETIC,
            "cong2 + lugar A + dao4",
            r"\HanziPinyin{從}{cóng}\HanziPinyin{ }{}\HanziPinyin{+}{}\HanziPinyin{ }{}"
            r"\HanziPinyin{lugar}{}\HanziPinyin{ }{}\HanziPinyin{A}{}\HanziPinyin{ }{}"
            r"\HanziPinyin{+}{}\HanziPinyin{ }{}\HanziPinyin{到}{dào}",
        ),
        (ALPHABETICAL, "", "從 + lugar A + 到"),
    ],
)
def test_a_structure_is_its_head_line_alone(kind, reading, head):
    structure = Entry("從 + lugar A + 到", reading, "")
    deck = Deck(
        title="G", categories=[Category(name="Use", entries=[structure], grammar=True)]
    )
    lines = render_markdown(deck, kind=kind).splitlines()
    assert rf"\GrammarStructure{{{head}}}" in lines
    assert not any("GrammarExample" in line for line in lines)


def test_render_markdown_grammar_category_no_reading_entry_has_three_empty_pairs():
    markdown = render_markdown(_conjunctions_deck(), kind=CHARACTER_PHONETIC)

    assert markdown.count(r"\HanziPinyin{.}{}") == 3


def test_render_markdown_mixed_document_renders_each_category_in_its_own_layout():
    """A file holds both kinds: the uncategorized entries and a vocabulary
    category are tables, a grammar category is stacked units."""
    deck = Deck(
        title="U6",
        uncategorized=[Entry(word="苹果", reading="ping2guo3", translation="apple")],
        categories=[
            Category(name="Meat", entries=[Entry(word="牛肉", reading="niu2rou4", translation="beef")]),
            Category(
                name="Distance",
                grammar=True,
                entries=[Entry(word="远", reading="yuan3", translation="far")],
            ),
        ],
    )

    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)
    before_grammar, grammar_part = markdown.split("## Distance", 1)

    assert before_grammar.count(r"\begin{longtable}") == 2
    assert r"\HanziPinyin" not in before_grammar
    assert r"\HanziPinyin{远}{yuǎn}" in grammar_part
    assert "longtable" not in grammar_part


def test_compile_all_ignores_the_folder_a_file_is_in(tmp_path):
    """Grammar is a category's type, written in the file: a file in a folder
    named `Grammar/` with no marked category renders as vocabulary."""
    tree_root = tmp_path / "tree-Chinese"
    (tree_root / "Grammar").mkdir(parents=True)
    source = tree_root / "Grammar" / "G.md"
    source.write_text("# G\n\n## Cat\n\n你好\tni3hao3\thello\n", encoding="utf-8")

    markdown = compile_module.render_source(source, kind=CHARACTER_PHONETIC).markdown

    assert r"\begin{longtable}" in markdown
    assert r"\HanziPinyin" not in markdown


@pytest.mark.integration
def test_compile_all_grammar_conjunctions_shape_produces_pdf_with_content(tmp_path):
    pypdf = pytest.importorskip("pypdf")

    tree_root = tmp_path / "tree-Chinese"
    tree_root.mkdir(parents=True)
    grammar_source = tree_root / "Conjunctions.md"
    grammar_source.write_text(
        "# Conjunctions\n\n"
        "## Conjunctions [grammar]\n\n"
        "...\t\tellipsis\n"
        "好啦\thao3la5\tok then\n\n"
        "Joins two words.\n\n"
        "和\the2\tand\n",
        encoding="utf-8",
    )

    compiled = compile_all(tree_root, kind=CHARACTER_PHONETIC).compiled

    notebook_file = tree_root / "Conjunctions.pdf"
    assert compiled == [notebook_file]
    assert notebook_file.exists()

    reader = pypdf.PdfReader(str(notebook_file))
    text = "".join(page.extract_text() for page in reader.pages)
    # Each hanzi character sits in its own \HanziPinyin box, so extracted
    # text has them on separate lines rather than as a contiguous "好啦".
    assert "好" in text
    assert "啦" in text
    assert "hǎo" in text
    assert "ok then" in text
    assert "Joins two words." in text
    assert "[grammar]" not in text


@pytest.mark.integration
def test_a_grammar_entry_is_never_split_across_pages(tmp_path):
    """Entries of mixed length (some wrapping over several lines) and
    explanations of mixed length, over several pages: each page holds every
    pinyin syllable and the last word of the entries whose translation it
    starts, so no entry starts on one page and ends on the next."""
    pypdf = pytest.importorskip("pypdf")
    rows = []
    for index in range(60):
        if index % 5 == 0:
            rows.append("\n" + "Intro " * (3 + index * 11 % 40) + "\n")
        units = 1 + index * 7 % 30
        rows.append(
            "字" * units + "\t" + "zi4" * units
            + f"\tT{index:03d}k{units:02d} " + "palabra " * (index * 13 % 50) + f"N{index:03d}"
        )
    source = tmp_path / "G.md"
    source.write_text("# G\n\n## Many [grammar]\n\n" + "\n".join(rows) + "\n", encoding="utf-8")
    pdf = tmp_path / "G.pdf"

    compile_file(source, pdf, kind=CHARACTER_PHONETIC)

    pages = [page.extract_text() for page in pypdf.PdfReader(str(pdf)).pages]
    assert len(pages) > 1
    for text in pages:
        translations = re.findall(r"T(\d{3})k(\d{2})", text)
        assert text.count("zì") == sum(int(units) for _, units in translations)
        assert re.findall(r"N(\d{3})", text) == [index for index, _ in translations]


@pytest.mark.integration
def test_a_subtitle_prints_a_bullet_and_stays_with_what_follows(tmp_path):
    """Over several pages, each subtitle is on the page of the text under it,
    and the `*` is never printed."""
    pypdf = pytest.importorskip("pypdf")
    blocks = [
        f"* S{index:03d} 字\n" + f"T{index:03d} " + "palabra " * (index * 13 % 60) + "\n"
        for index in range(50)
    ]
    source = tmp_path / "G.md"
    source.write_text("# G\n\n## Many [grammar]\n\n" + "\n".join(blocks), encoding="utf-8")
    pdf = tmp_path / "G.pdf"

    compile_file(source, pdf, kind=CHARACTER_PHONETIC)

    pages = [page.extract_text() for page in pypdf.PdfReader(str(pdf)).pages]
    assert len(pages) > 1
    for text in pages:
        assert re.findall(r"S(\d{3})", text) == re.findall(r"T(\d{3})", text)
        assert "*" not in text
    assert "".join(pages).count("•") == 50


@pytest.mark.integration
@pytest.mark.parametrize(
    "kind, gloss, title",
    [
        (CHARACTER_PHONETIC, "x", ""),
        (CHARACTER_PHONETIC, "palabra " * 10, ""),
        (CHARACTER_PHONETIC, "x", " largo" * 20),
        (ALPHABETICAL, "x", " gyp"),
    ],
    ids=["one-line", "wrapped-rows", "wrapped-titles", "alphabetical"],
)
def test_a_split_vocabulary_category_keeps_three_rows_and_then_two(tmp_path, kind, gloss, title):
    """Categories of one to nine rows, in no regular order, over many pages, so
    that a page ends at any point of one: each is whole, or split with at
    least three rows under its title and two on the next page. Some are still
    split at each of those limits, and no page is blank."""
    pypdf = pytest.importorskip("pypdf")
    word = "字\tzi4" if kind.has_reading else "Wort"
    counts = [random.Random(index).randint(1, 9) for index in range(150)]
    blocks = [
        f"## C{index:03d}{title}\n\n"
        + "".join(f"{word}\tR{index:03d} {gloss}\n" for _ in range(count))
        for index, count in enumerate(counts)
    ]
    source = tmp_path / "F.md"
    source.write_text("# F\n\n" + "\n".join(blocks), encoding="utf-8")
    pdf = tmp_path / "F.pdf"

    compile_file(source, pdf, kind=kind)

    under_title = {}
    for page in pypdf.PdfReader(str(pdf)).pages:
        text = page.extract_text()
        rows = re.findall(r"R(\d{3})", text)
        assert rows
        for index in re.findall(r"C(\d{3})", text):
            under_title[int(index)] = rows.count(index)
    assert sorted(under_title) == list(range(150))
    splits = [
        (rows, counts[index] - rows)
        for index, rows in under_title.items()
        if rows < counts[index]
    ]
    assert min(first for first, _ in splits) == 3
    assert min(second for _, second in splits) == 2


@pytest.mark.integration
def test_compile_all_mixed_file_with_section_rule_produces_pdf(tmp_path):
    tree_root = tmp_path / "tree-Chinese"
    tree_root.mkdir(parents=True)
    grammar_source = tree_root / "G.md"
    grammar_source.write_text(
        "# G\n\n## Food\n\n牛肉\tniu2rou4\tbeef\n\n"
        "## Conjunctions [grammar]\n\nJoins two words.\n\n和\the2\tand\n",
        encoding="utf-8",
    )

    compiled = compile_all(tree_root, kind=CHARACTER_PHONETIC).compiled

    notebook_file = tree_root / "G.pdf"
    assert compiled == [notebook_file]
    assert notebook_file.exists()
    assert notebook_file.stat().st_size > 0


def test_notebook_path_for_maps_nested_md_to_pdf(tmp_path):
    source_path = tmp_path / "tree-Chinese" / "Vocabulary" / "Food.md"

    assert notebook_path_for(source_path) == (
        tmp_path / "tree-Chinese" / "Vocabulary" / "Food.pdf"
    )


def _make_source(tree_root, text="# Food\n\n牛肉\tniu2rou4\tbeef\n"):
    (tree_root / "Vocabulary").mkdir(parents=True, exist_ok=True)
    source_file = tree_root / "Vocabulary" / "Food.md"
    source_file.write_text(text, encoding="utf-8")
    notebook_file = tree_root / "Vocabulary" / "Food.pdf"
    return source_file, notebook_file


def test_compile_all_compiles_on_first_run_even_if_pdf_already_exists(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    source_file, notebook_file = _make_source(tree_root)
    notebook_file.write_bytes(b"%PDF fake")

    calls = []
    monkeypatch.setattr(
        "vimdiomas.compile.compile_file", lambda src, dst, **kwargs: calls.append((src, dst))
    )

    # No cache entry yet -> stale by construction, even though the PDF exists.
    compiled = compile_all(tree_root, kind=CHARACTER_PHONETIC).compiled
    assert compiled == [notebook_file]
    assert calls == [(source_file, notebook_file)]


def test_compile_all_skips_second_run_with_nothing_changed(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    source_file, notebook_file = _make_source(tree_root)

    calls = []

    def _fake_pandoc(markdown, dst, kind):
        calls.append(dst)
        dst.write_bytes(b"%PDF fake")

    monkeypatch.setattr("vimdiomas.compile._run_pandoc", _fake_pandoc)

    first = compile_all(tree_root, kind=CHARACTER_PHONETIC).compiled
    assert first == [notebook_file]
    assert len(calls) == 1

    second = compile_all(tree_root, kind=CHARACTER_PHONETIC).compiled
    assert second == []
    assert len(calls) == 1  # compile_file not called again


def test_compile_all_recompiles_when_renderer_output_changes(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    source_file, notebook_file = _make_source(tree_root)

    calls = []

    def _fake_pandoc(markdown, dst, kind):
        calls.append(dst)
        dst.write_bytes(b"%PDF fake")

    monkeypatch.setattr("vimdiomas.compile._run_pandoc", _fake_pandoc)

    compile_all(tree_root, kind=CHARACTER_PHONETIC)
    assert len(calls) == 1

    # Simulate a renderer change (e.g. _render_table) with the source untouched.
    monkeypatch.setattr(
        "vimdiomas.compile.render_markdown", lambda deck, **kwargs: "different output"
    )

    compiled = compile_all(tree_root, kind=CHARACTER_PHONETIC).compiled
    assert compiled == [notebook_file]
    assert len(calls) == 2


def test_compile_all_recompiles_when_template_changes(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    source_file, notebook_file = _make_source(tree_root)

    calls = []

    def _fake_pandoc(markdown, dst, kind):
        calls.append(dst)
        dst.write_bytes(b"%PDF fake")

    monkeypatch.setattr("vimdiomas.compile._run_pandoc", _fake_pandoc)
    monkeypatch.setattr("vimdiomas.compile._template_bytes", lambda: b"template v1")

    compile_all(tree_root, kind=CHARACTER_PHONETIC)
    assert len(calls) == 1

    # Simulate a templates/xecjk.tex edit with source and renderer untouched.
    monkeypatch.setattr("vimdiomas.compile._template_bytes", lambda: b"template v2")

    compiled = compile_all(tree_root, kind=CHARACTER_PHONETIC).compiled
    assert compiled == [notebook_file]
    assert len(calls) == 2


def test_compile_all_force_recompiles_even_when_nothing_changed(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    source_file, notebook_file = _make_source(tree_root)

    calls = []

    def _fake_pandoc(markdown, dst, kind):
        calls.append(dst)
        dst.write_bytes(b"%PDF fake")

    monkeypatch.setattr("vimdiomas.compile._run_pandoc", _fake_pandoc)

    compile_all(tree_root, kind=CHARACTER_PHONETIC)
    assert len(calls) == 1

    compiled = compile_all(tree_root, kind=CHARACTER_PHONETIC, force=True).compiled
    assert compiled == [notebook_file]
    assert len(calls) == 2


def test_compile_all_missing_cache_file_is_treated_as_empty(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    _make_source(tree_root)
    monkeypatch.setattr("vimdiomas.compile.compile_file", lambda src, dst, **kwargs: dst.write_bytes(b"x"))

    assert not compile_module.CACHE_PATH.exists()
    compiled = compile_all(tree_root, kind=CHARACTER_PHONETIC).compiled  # no exception
    assert len(compiled) == 1


@pytest.mark.parametrize(
    "content", [b"not json{{{", b"\xff", b"null", b"[]", b'{"a.md": 1}', b'{"a.md": null}']
)
def test_compile_all_corrupt_cache_file_is_treated_as_empty(tmp_path, monkeypatch, content):
    tree_root = tmp_path / "tree-Chinese"
    _make_source(tree_root)
    compile_module.CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    compile_module.CACHE_PATH.write_bytes(content)

    compiled = compile_all(tree_root, kind=CHARACTER_PHONETIC).compiled  # no exception
    assert len(compiled) == 1
    # And a good one takes its place.
    assert list(compile_module._load_cache()) == [str(path) for path in tree_root.rglob("*.md")]


@pytest.mark.integration
def test_compile_file_produces_real_pdf_with_hanzi_and_tone_marks(tmp_path):
    pypdf = pytest.importorskip("pypdf")

    source_file = tmp_path / "Food.md"
    source_file.write_text(
        "# Food\n\n## Meat\n\n牛肉\tniu2rou4\tbeef\n", encoding="utf-8"
    )
    notebook_file = tmp_path / "Food.pdf"

    compile_file(source_file, notebook_file, kind=CHARACTER_PHONETIC)

    assert notebook_file.exists()
    assert notebook_file.stat().st_size > 0

    reader = pypdf.PdfReader(str(notebook_file))
    text = reader.pages[0].extract_text()
    assert "牛肉" in text
    assert "niúròu" in text


def _record_pandoc(monkeypatch):
    """The command line of each pandoc run, which writes an empty PDF."""
    calls = []

    def _run(args, **kwargs):
        calls.append(args)
        Path(args[args.index("-o") + 1]).touch()

    monkeypatch.setattr(compile_module.subprocess, "run", _run)
    return calls


def test_compile_file_passes_cjk_font_to_pandoc(tmp_path, monkeypatch):
    calls = _record_pandoc(monkeypatch)

    source_file = tmp_path / "Food.md"
    source_file.write_text("# Food\n\n牛肉\tniu2rou4\tbeef\n", encoding="utf-8")
    notebook_file = tmp_path / "Food.pdf"

    compile_file(source_file, notebook_file, kind=CHARACTER_PHONETIC)

    assert len(calls) == 1
    args = calls[0]
    assert "-V" in args
    assert f"cjkfont={CHARACTER_PHONETIC.cjk_font}" in args


# -- A compile failure is per file ----------------------


def _good_and_bad(tree_root):
    """A good file and one xelatex rejects: a NUL byte in a hand-edited row,
    which the form cannot produce and xelatex refuses outright."""
    vocab = tree_root / "Vocabulary"
    vocab.mkdir(parents=True, exist_ok=True)
    good = vocab / "A-good.md"
    good.write_text("# A-good\n\n牛肉\tniu2rou4\tbeef\n", encoding="utf-8")
    bad = vocab / "B-bad.md"
    bad.write_text("# B-bad\n\n字\tzi4\tch\x00ar\n", encoding="utf-8")
    return good, bad


def _fake_compile_failing_on(bad_source):
    import subprocess

    calls = []

    bad_pdf = notebook_path_for(bad_source)

    def _fake(markdown, dst, kind):
        calls.append(dst)
        if dst == bad_pdf:
            raise subprocess.CalledProcessError(
                43, ["pandoc"], stderr=b"noise\n\n! Undefined control sequence.\nl.12 C:\\new\n"
            )
        dst.write_bytes(b"%PDF fake")

    return _fake, calls


def test_compile_all_keeps_going_past_a_failure(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    good, bad = _good_and_bad(tree_root)
    # The bad file sorts first, so a raise would stop the good one compiling.
    bad = bad.rename(bad.with_name("0-bad.md"))
    fake, _ = _fake_compile_failing_on(bad)
    monkeypatch.setattr("vimdiomas.compile._run_pandoc", fake)

    report = compile_all(tree_root, kind=CHARACTER_PHONETIC)

    assert report.compiled == [notebook_path_for(good)]
    assert [f.source for f in report.failed] == [bad]
    assert notebook_path_for(good).exists()


def test_failure_message_is_the_tail_of_stderr(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    _, bad = _good_and_bad(tree_root)
    fake, _ = _fake_compile_failing_on(bad)
    monkeypatch.setattr("vimdiomas.compile._run_pandoc", fake)

    [failure] = compile_all(tree_root, kind=CHARACTER_PHONETIC).failed

    assert failure.message == "noise\n! Undefined control sequence.\nl.12 C:\\new"


def test_failure_message_keeps_only_the_last_lines(tmp_path, monkeypatch):
    import subprocess

    exc = subprocess.CalledProcessError(
        1, ["pandoc"], stderr="\n".join(f"line {i}" for i in range(50)).encode()
    )
    message = compile_module.failure_message(exc)
    lines = message.splitlines()
    assert len(lines) == compile_module.STDERR_TAIL_LINES
    assert lines[-1] == "line 49"


def test_failure_message_without_stderr_falls_back_to_the_exception():
    assert compile_module.failure_message(FileNotFoundError("pandoc")) == "pandoc"


def test_the_good_stamp_is_saved_and_only_the_failure_retried(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    good, bad = _good_and_bad(tree_root)
    fake, calls = _fake_compile_failing_on(bad)
    monkeypatch.setattr("vimdiomas.compile._run_pandoc", fake)

    compile_all(tree_root, kind=CHARACTER_PHONETIC)
    assert compile_module.CACHE_PATH.exists()
    calls.clear()

    second = compile_all(tree_root, kind=CHARACTER_PHONETIC)

    assert calls == [notebook_path_for(bad)]
    assert second.compiled == []
    assert [f.source for f in second.failed] == [bad]


def test_a_run_where_everything_fails_records_no_stamps(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    _, bad = _good_and_bad(tree_root)
    (tree_root / "Vocabulary" / "A-good.md").unlink()
    fake, _ = _fake_compile_failing_on(bad)
    monkeypatch.setattr("vimdiomas.compile._run_pandoc", fake)

    report = compile_all(tree_root, kind=CHARACTER_PHONETIC)

    assert report.compiled == []
    assert compile_module._load_cache() == {}


def test_the_cache_is_saved_even_when_an_unexpected_error_escapes(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    good, bad = _good_and_bad(tree_root)

    def _fake(markdown, dst, kind):
        if dst == notebook_path_for(bad):
            raise RuntimeError("not anticipated")
        dst.write_bytes(b"%PDF fake")

    monkeypatch.setattr("vimdiomas.compile._run_pandoc", _fake)

    with pytest.raises(RuntimeError):
        compile_all(tree_root, kind=CHARACTER_PHONETIC)

    assert str(good) in compile_module._load_cache()


@pytest.mark.integration
def test_real_xelatex_failure_is_reported_next_to_a_real_success(tmp_path):
    tree_root = tmp_path / "tree-Chinese"
    good, bad = _good_and_bad(tree_root)

    report = compile_all(tree_root, kind=CHARACTER_PHONETIC)

    assert report.compiled == [notebook_path_for(good)]
    assert notebook_path_for(good).stat().st_size > 0
    [failure] = report.failed
    assert failure.source == bad
    assert "invalid character" in failure.message


# -- Single-pass LaTeX escaping -------------------------


def test_escape_a_backslash_once():
    assert compile_module._escape("a\\b") == r"a\textbackslash{}b"


def test_escape_a_backslash_next_to_braces_the_user_typed():
    assert compile_module._escape("a\\{b}") == r"a\textbackslash{}\{b\}"


def test_escape_every_special_character_at_once():
    assert compile_module._escape("\\&%$#_{}~^") == (
        r"\textbackslash{}\&\%\$\#\_\{\}\textasciitilde{}\textasciicircum{}"
    )


# -- Headings and the title ----------------------

_PUNCTUATED_NAMES = ["Food {#drinks}", "Level 2 #", "*Very* common", "C:\\new words", "a_b_c", "100$"]


@pytest.mark.parametrize(
    "name, escaped",
    [
        ("Food {#drinks}", r"Food \{\#drinks\}"),
        ("Level 2 #", r"Level 2 \#"),
        ("*Very* common", r"\*Very\* common"),
        ("C:\\new words", r"C\:\\new words"),
        ("a_b_c", r"a\_b\_c"),
        ("100$", r"100\$"),
        ("[x](y)", r"\[x\]\(y\)"),
    ],
)
def test_escape_markdown(name, escaped):
    assert compile_module._escape_markdown(name) == escaped


def test_escape_markdown_leaves_smart_typography_alone():
    """`'`, `"`, `-` and `.` are never markup in a heading, and escaping
    them would stop pandoc printing ’ “” – …"""
    assert compile_module._escape_markdown('Don\'t -- stop... "now"') == 'Don\'t -- stop... "now"'


def test_headings_are_markdown_escaped():
    deck = Deck(
        title="Food",
        categories=[
            Category(name="*Very* common"),
            Category(name="Level 2 #", grammar=True),
        ],
    )
    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)
    assert "## \\*Very\\* common\n" in markdown
    assert "## Level 2 \\#\n" in markdown


@pytest.mark.parametrize(
    "title, rendered",
    [
        ("Food", "Food"),
        ("Frutas y verduras", "Frutas y verduras"),
        ("Food: fruit", '"Food\\\\: fruit"'),
        ("Food # drink", '"Food \\\\# drink"'),
        ('say "hi" \\', '"say \\"hi\\" \\\\\\\\"'),
        ("HSK 1", '"HSK 1"'),
        ("True", '"True"'),
    ],
)
def test_yaml_title(title, rendered):
    assert compile_module._yaml_title(title) == rendered


def test_ordinary_output_is_unchanged():
    """No punctuation in the title or headings: the intermediate markdown is
    exactly this, so ordinary files keep their stamps."""
    deck = Deck(
        title="Food",
        categories=[Category(name="Meat", entries=[Entry("牛肉", "niu2rou4", "beef")])],
    )
    assert render_markdown(deck, kind=CHARACTER_PHONETIC) == (
        "---\ntitle: Food\n---\n\n```{=latex}\n"
        "\\setlength{\\WordColumn}{0pt}%\n"
        "\\setlength{\\ReadingColumn}{0pt}%\n"
        "\\FitColumn{\\WordColumn}{{\\Large 牛肉}}%\n"
        "\\FitColumn{\\ReadingColumn}{niúròu}%\n"
        "\\setlength{\\GlossColumn}"
        "{\\dimexpr\\linewidth-2\\tabcolsep-\\WordColumn-\\ReadingColumn-4em\\relax}%\n"
        + _THREE_COLUMNS.replace(r"\begin{longtable}", r"\KeepTitleWithRows{Meat}")
        + "{%\n{\\Large 牛肉} & niúròu & beef \\\\\n}{%\n}\n```\n\n## Meat\n\n```{=latex}\n"
        + _THREE_COLUMNS
        + "\n{\\Large 牛肉} & niúròu & beef \\\\\n\\end{longtable}\n```\n"
    )


@pytest.mark.parametrize(
    "count, measured, last_but_one_is_tied",
    [(1, 1, False), (2, 2, False), (3, 3, True), (4, 4, True), (5, 3, True), (8, 3, True)],
)
def test_the_rows_that_stay_together_in_a_category(count, measured, last_but_one_is_tied):
    """What is measured with the title is three rows, or the whole of a table
    too short to leave two for the next page; and the last two rows are tied
    (`\\\\*`). In a table of two they are not: longtable would then want both
    to fit before its start, by a stricter count than the title's, and could
    break right after the title."""
    entries = [Entry("字", "zi4", f"R{index}") for index in range(count)]
    deck = Deck(title="X", categories=[Category(name="C", entries=entries)])

    before, table = render_markdown(deck, kind=CHARACTER_PHONETIC).split("## C")

    assert re.findall(r"& (R\d) ", before) == [f"R{index}" for index in range(measured)]
    tied = re.findall(r"& (R\d) \\\\\*", table)
    assert tied == ([f"R{count - 2}"] if last_but_one_is_tied else [])


def _pdf_text(pdf_path):
    pypdf = pytest.importorskip("pypdf")
    return "\n".join(page.extract_text() for page in pypdf.PdfReader(str(pdf_path)).pages)


@pytest.mark.integration
def test_punctuated_category_names_print_verbatim(tmp_path):
    body = "".join(f"## {name}\n\n字\tzi4\tchar\n\n" for name in _PUNCTUATED_NAMES)
    source_file = tmp_path / "Food.md"
    source_file.write_text(f"# Food\n\n{body}", encoding="utf-8")
    notebook_file = tmp_path / "Food.pdf"

    compile_file(source_file, notebook_file, kind=CHARACTER_PHONETIC)

    text = _pdf_text(notebook_file)
    for name in _PUNCTUATED_NAMES:
        assert name in text


@pytest.mark.integration
def test_punctuated_explanations_print_verbatim(tmp_path):
    body = "".join(f"{name}\n\n字\tzi4\tchar\n\n" for name in _PUNCTUATED_NAMES)
    source_file = tmp_path / "G.md"
    source_file.write_text(f"# G\n\n## Cat [grammar]\n\n{body}", encoding="utf-8")
    notebook_file = tmp_path / "G.pdf"

    compile_file(source_file, notebook_file, kind=CHARACTER_PHONETIC)

    text = _pdf_text(notebook_file)
    for name in _PUNCTUATED_NAMES:
        assert name in text


@pytest.mark.integration
@pytest.mark.parametrize(
    "title, printed",
    [
        ("Food: fruit", "Food: fruit"),
        ("Food # drink", "Food # drink"),
        # Straight quotes print curled, as they do in every other title.
        ('a "b", c\\d [e] *f*: g', "a “b”, c\\d [e] *f*: g"),
    ],
)
def test_punctuated_titles_print_verbatim(tmp_path, title, printed):
    source_file = tmp_path / "Food.md"
    source_file.write_text(f"# {title}\n\n字\tzi4\tchar\n", encoding="utf-8")
    notebook_file = tmp_path / "Food.pdf"

    # The deck's title is the file's stem, not its header.
    source_file = source_file.rename(tmp_path / f"{title.replace('/', '')}.md")
    compile_file(source_file, notebook_file, kind=CHARACTER_PHONETIC)

    assert printed in _pdf_text(notebook_file)


@pytest.mark.integration
def test_a_literal_backslash_prints_as_a_backslash(tmp_path):
    source_file = tmp_path / "Food.md"
    source_file.write_text("# Food\n\n字\tzi4\ta\\b\n", encoding="utf-8")
    notebook_file = tmp_path / "Food.pdf"

    compile_file(source_file, notebook_file, kind=CHARACTER_PHONETIC)

    text = _pdf_text(notebook_file)
    assert "a\\b" in text
    assert "{}" not in text


# -- #4 and #19 through the renderer -------------------------


def test_pair_hanzi_pinyin_leaves_latin_unpaired():
    from vimdiomas.pinyin import guess

    assert _pair_hanzi_pinyin("T恤", guess("T恤")) == [("T", ""), ("恤", "xù")]
    assert _pair_hanzi_pinyin("T恤", "Txu4") == [("T", ""), ("恤", "xù")]
    assert _pair_hanzi_pinyin("3D打印", guess("3D打印")) == [
        ("3D", ""),
        ("打", "dǎ"),
        ("印", "yìn"),
    ]


def test_render_collects_unsupported_syllables_in_both_layouts():
    deck = Deck(title="Food", uncategorized=[Entry("字", "x4", "char")])
    for layout in (deck, _grammar_deck(deck)):
        unsupported = []
        render_markdown(layout, kind=CHARACTER_PHONETIC, unsupported=unsupported)
        assert unsupported == ["x4"]


def test_compile_all_reports_an_unsupported_syllable_as_a_warning(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    source_file, notebook_file = _make_source(tree_root, "# Food\n\n字\tx4\tchar\n")
    monkeypatch.setattr("vimdiomas.compile._run_pandoc", lambda md, dst, kind: dst.write_bytes(b"x"))

    first = compile_all(tree_root, kind=CHARACTER_PHONETIC)
    assert first.compiled == [notebook_file]
    [warning] = first.warnings
    assert warning.source == source_file
    assert "x4" in warning.message

    # Up to date, and still warned about: the warning is the source's.
    second = compile_all(tree_root, kind=CHARACTER_PHONETIC)
    assert second.compiled == []
    assert [w.source for w in second.warnings] == [source_file]


@pytest.mark.integration
@pytest.mark.parametrize("grammar", [False, True])
def test_syllabic_consonants_and_mixed_words_compile(tmp_path, grammar):
    from vimdiomas.pinyin import guess

    tree_root = tmp_path / "tree-Chinese"
    tree_root.mkdir(parents=True)
    source_file = tree_root / "Words.md"
    rows = "".join(f"{h}\t{guess(h)}\t{g}\n" for h, g in [("嗯", "uh-huh"), ("T恤", "t-shirt")])
    heading = "## Words [grammar]\n\n" if grammar else ""
    source_file.write_text(f"# Words\n\n{heading}{rows}", encoding="utf-8")

    report = compile_all(tree_root, kind=CHARACTER_PHONETIC)

    assert report.failed == [] and report.warnings == []
    text = _pdf_text(notebook_path_for(source_file))
    assert "ń" in text
    assert "xù" in text
    assert "Txù" not in text


# -- Every compile path records its stamp ---------------


def test_compile_file_alone_records_its_stamp(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    source_file, notebook_file = _make_source(tree_root)
    calls = []

    def _fake_pandoc(markdown, dst, kind):
        calls.append(dst)
        dst.write_bytes(b"%PDF fake")

    monkeypatch.setattr("vimdiomas.compile._run_pandoc", _fake_pandoc)

    compile_file(source_file, notebook_file, kind=CHARACTER_PHONETIC)
    assert str(source_file) in compile_module._load_cache()

    assert compile_all(tree_root, kind=CHARACTER_PHONETIC).compiled == []
    assert calls == [notebook_file]


def test_compile_file_that_fails_records_nothing(tmp_path, monkeypatch):
    import subprocess

    tree_root = tmp_path / "tree-Chinese"
    source_file, notebook_file = _make_source(tree_root)

    def _failing(markdown, dst, kind):
        raise subprocess.CalledProcessError(43, ["pandoc"])

    monkeypatch.setattr("vimdiomas.compile._run_pandoc", _failing)

    with pytest.raises(subprocess.CalledProcessError):
        compile_file(source_file, notebook_file, kind=CHARACTER_PHONETIC)
    assert compile_module._load_cache() == {}


def test_compile_autocompile_revert_compile_rebuilds(tmp_path, monkeypatch):
    """The report's reproduction: compile_all, then a changed source rebuilt
    on its own (the autocompile path), then the source reverted — the last
    compile_all used to find the old stamp and skip a stale PDF."""
    tree_root = tmp_path / "tree-Chinese"
    original = "# Food\n\n牛肉\tniu2rou4\tbeef\n"
    source_file, notebook_file = _make_source(tree_root, original)
    rendered = []

    def _fake_pandoc(markdown, dst, kind):
        rendered.append(markdown)
        dst.write_text(markdown, encoding="utf-8")

    monkeypatch.setattr("vimdiomas.compile._run_pandoc", _fake_pandoc)

    compile_all(tree_root, kind=CHARACTER_PHONETIC)
    source_file.write_text(original + "猪肉\tzhu1rou4\tpork\n", encoding="utf-8")
    compile_file(source_file, notebook_file, kind=CHARACTER_PHONETIC)
    source_file.write_text(original, encoding="utf-8")

    assert compile_all(tree_root, kind=CHARACTER_PHONETIC).compiled == [notebook_file]
    assert "pork" not in notebook_file.read_text(encoding="utf-8")


# -- The compiler takes the language's kind ---------------------


def test_the_stamp_of_a_chinese_render_is_what_it_was_before_kinds():
    """The digest was computed on `main`, before the kind existed: no existing
    stamp may change, or every file in every tree would rebuild. A kind with
    the font spelled out stands in for Chinese, so the literal doesn't depend
    on which platform's font `CHARACTER_PHONETIC` resolves to."""
    songti = dataclasses.replace(CHARACTER_PHONETIC, cjk_font="Songti SC")
    assert compile_module._stamp_for("md", b"tmpl", songti) == (
        "a62c1578874de66bf195064f6686b7d44b3192ec08c600ee2cbba581a59fe992"
    )


def test_the_stamp_changes_with_the_kinds_font():
    other = dataclasses.replace(CHARACTER_PHONETIC, cjk_font="Another Font")
    assert compile_module._stamp_for("md", b"t", other) != compile_module._stamp_for(
        "md", b"t", dataclasses.replace(CHARACTER_PHONETIC, cjk_font="Songti SC")
    )


# -- The alphabetical renderer ---------------------------------


def _german_deck():
    return Deck(
        title="Essen",
        uncategorized=[Entry(word="Haus", reading="", translation="house")],
        categories=[
            Category(
                name="Obst",
                entries=[
                    Entry(word="der Apfel", reading="", translation="the apple", note="masculine"),
                ],
            )
        ],
    )


def test_alphabetical_vocabulary_is_a_two_column_table_with_no_reading():
    markdown = render_markdown(_german_deck(), kind=ALPHABETICAL)

    assert _TWO_COLUMNS in markdown
    assert r"{\Large Haus} & house \\" in markdown
    assert r"{\Large der Apfel} & the apple \textit{(masculine)} \\" in markdown
    assert "HanziPinyin" not in markdown
    assert "& &" not in markdown


def test_chinese_vocabulary_keeps_its_three_column_table():
    deck = Deck(title="Food", uncategorized=[Entry("牛肉", "niu2rou4", "beef")])
    markdown = render_markdown(deck, kind=CHARACTER_PHONETIC)
    assert _THREE_COLUMNS in markdown
    assert r"{\Large 牛肉} & niúròu & beef \\" in markdown


def test_alphabetical_grammar_is_a_stacked_unit_with_no_pinyin_row():
    deck = Deck(
        title="Konjunktionen",
        categories=[
            Category(
                name="Nebensätze",
                grammar=True,
                entries=[
                    Entry("weil", "", "because"),
                    Entry("obwohl", "", "although"),
                ],
            )
        ],
    )

    markdown = render_markdown(deck, kind=ALPHABETICAL)

    assert (
        "```{=latex}\n"
        "\\GrammarExample{weil}{because}\n"
        "\\GrammarExample{obwohl}{although}\n"
        "```\n"
    ) in markdown
    assert "HanziPinyin" not in markdown


def test_alphabetical_word_is_latex_escaped_like_hanzi():
    deck = Deck(
        title="X",
        uncategorized=[Entry("R&D_50%", "", "a & b")],
        categories=[Category(name="C", entries=[Entry("R&D_50%", "", "x")])],
    )
    table = render_markdown(deck, kind=ALPHABETICAL)
    assert r"{\Large R\&D\_50\%} & a \& b \\" in table
    grammar = render_markdown(_grammar_deck(deck), kind=ALPHABETICAL)
    assert r"\GrammarExample{R\&D\_50\%}{x}" in grammar


def test_alphabetical_render_carries_no_unsupported_pinyin():
    unsupported = []
    render_markdown(_german_deck(), kind=ALPHABETICAL, unsupported=unsupported)
    assert unsupported == []


def _argv_of_a_compile(tmp_path, monkeypatch, kind):
    calls = _record_pandoc(monkeypatch)
    source_file = tmp_path / "Essen.md"
    source_file.write_text("# Essen\n\nHaus\thouse\n", encoding="utf-8")
    compile_file(source_file, tmp_path / "Essen.pdf", kind=kind)
    assert len(calls) == 1
    return calls[0]


def test_pandoc_gets_no_cjk_font_for_an_alphabetical_kind(tmp_path, monkeypatch):
    argv = _argv_of_a_compile(tmp_path, monkeypatch, ALPHABETICAL)
    assert "-V" not in argv
    assert not any("cjkfont" in arg for arg in argv)


def test_pandoc_still_gets_the_cjk_font_for_a_character_kind(tmp_path, monkeypatch):
    songti = dataclasses.replace(CHARACTER_PHONETIC, cjk_font="Songti SC")
    argv = _argv_of_a_compile(tmp_path, monkeypatch, songti)
    assert argv[argv.index("-V") + 1] == "cjkfont=Songti SC"


def test_the_stamp_of_an_alphabetical_render_does_not_raise_and_differs_from_chinese():
    german = compile_module._stamp_for("md", b"t", ALPHABETICAL)
    chinese = compile_module._stamp_for("md", b"t", CHARACTER_PHONETIC)
    assert german != chinese


def test_the_template_loads_xecjk_only_when_a_cjk_font_is_given():
    template = compile_module._template_bytes().decode("utf-8")
    start, end = template.index("$if(cjkfont)$"), template.index("$endif$")
    guarded = template[start:end]
    assert r"\usepackage{xeCJK}" in guarded
    assert r"\setCJKmainfont{$cjkfont$}" in guarded
    assert template.count("xeCJK}") == 1  # nowhere outside the conditional
    assert r"\newcommand{\GrammarExample}" in template[end:]


@pytest.mark.integration
def test_german_vocabulary_compiles_for_real_in_latin_modern(tmp_path):
    german = Path(__file__).parent / "fixtures" / "german" / "Essen.md"
    notebook_file = tmp_path / "Essen.pdf"

    compile_file(german, notebook_file, kind=ALPHABETICAL)

    text = _pdf_text(notebook_file)
    assert "Haus" in text and "house" in text
    assert "der Apfel" in text and "masculine, nominative" in text
    assert "Getränke" in text


@pytest.mark.integration
def test_german_grammar_compiles_for_real_and_a_long_phrase_wraps(tmp_path):
    german = Path(__file__).parent / "fixtures" / "german" / "Grammar" / "Konjunktionen.md"
    notebook_file = tmp_path / "Konjunktionen.pdf"

    compile_file(german, notebook_file, kind=ALPHABETICAL)

    text = _pdf_text(notebook_file)
    assert "Kausal" in text and "Konzessiv" in text
    assert "weil" in text and "because" in text
    # The long phrase is on the page, wrapped over more than one line.
    assert "Ich bleibe zu Hause" in text
    assert "aufstehen muss" in text


@pytest.mark.integration
def test_a_german_file_with_umlauts_and_sharp_s_prints_them(tmp_path):
    source_file = tmp_path / "Wörter.md"
    source_file.write_text("# Wörter\n\nStraße\tstreet\nÜbung\texercise\n", encoding="utf-8")
    notebook_file = tmp_path / "Wörter.pdf"

    compile_file(source_file, notebook_file, kind=ALPHABETICAL)

    text = _pdf_text(notebook_file)
    assert "Straße" in text and "Übung" in text


# -- A row too long for the columns is an exception, for every kind


_LONG_WORD = "Donaudampfschifffahrtsgesellschaftskapitänsmütze"
_SPAN_2 = r"\multicolumn{2}{p{\dimexpr\linewidth-2\tabcolsep\relax}}"
_SPAN_3 = r"\multicolumn{3}{p{\dimexpr\linewidth-2\tabcolsep\relax}}"


def _table(kind, *entries):
    return render_markdown(Deck(title="X", uncategorized=list(entries)), kind=kind)


def _german_table(*entries):
    return _table(ALPHABETICAL, *entries)


def test_exception_rows_of_a_table_that_fits_is_empty():
    assert compile_module._exception_rows([[3.0, 5.0], [10.0, 20.0]]) == set()
    assert compile_module._exception_rows([]) == set()


def test_exception_rows_takes_a_word_wider_than_the_cap_even_if_the_table_fits():
    widths = [[2.0, 5.0], [compile_module.WORD_CAP_EM + 0.1, 3.0], [4.0, 6.0]]
    assert compile_module._exception_rows(widths) == {1}


def test_exception_rows_never_takes_a_row_for_its_translation():
    # The translation wraps in its own column.
    assert compile_module._exception_rows([[3.0, 34.0], [4.0, 80.0]]) == set()
    assert compile_module._exception_rows([[3.0, 5.0, 80.0]]) == set()


def test_exception_rows_takes_the_row_whose_reading_crowds_the_translation_and_only_it():
    # Available for word + reading: 39 - 1 - 4 - 12 = 22em.
    widths = [[3.0, 5.0, 10.0], [4.0, 20.0, 5.0], [5.0, 6.0, 30.0]]  # 5 + 20 > 22
    assert compile_module._exception_rows(widths) == {1}


def test_exception_rows_takes_as_few_rows_as_leave_the_translation_its_width():
    widths = [[10.0, 5.0, 1.0], [3.0, 15.0, 1.0], [11.0, 6.0, 1.0]]  # 11 + 15 = 26 > 22
    assert compile_module._exception_rows(widths) == {1}


def test_exception_rows_uses_the_three_column_budget_for_a_reading():
    # 39 - 1 - 4 - 12 = 22em: 9 + 13 fits, 9 + 13.1 does not.
    assert compile_module._exception_rows([[9.0, 13.0, 50.0]]) == set()
    assert compile_module._exception_rows([[9.0, 13.1, 50.0]]) == {0}


def test_width_counts_wide_characters_as_a_full_em():
    assert compile_module._width_em("ab") == 1.0
    assert compile_module._width_em("你好") == 2.0
    assert compile_module._width_em("你a") == 1.5


def test_a_short_alphabetical_row_is_an_ordinary_row():
    markdown = _german_table(Entry("Haus", "", "house"))
    assert "multicolumn" not in markdown
    assert r"{\Large Haus} & house \\" in markdown


def test_a_long_word_is_an_exception_row_across_both_columns():
    markdown = _german_table(Entry(_LONG_WORD, "", "captain's cap"))
    assert _SPAN_2 in markdown
    assert rf"{{\Large {_LONG_WORD}}}\hspace{{2em}}captain's cap}} \\" in markdown
    assert r"\hangindent=1.5em\hangafter=1" in markdown
    assert r"\raggedright" in markdown
    exception_line = next(line for line in markdown.splitlines() if "multicolumn" in line)
    assert "&" not in exception_line  # one cell


def test_a_long_translation_stays_in_its_column():
    markdown = _german_table(Entry("Haus", "", "a" * 80), Entry("Tisch", "", "table"))
    assert "multicolumn" not in markdown
    assert r"{\Large Haus} & " + "a" * 80 + r" \\" in markdown
    assert r"{\Large Tisch} & table \\" in markdown


def test_a_long_note_stays_in_its_column():
    markdown = _german_table(Entry("Haus", "", "a" * 60, note="a" * 40))
    assert "multicolumn" not in markdown


def test_the_exception_row_keeps_its_note_and_escapes_its_text():
    markdown = _german_table(Entry(_LONG_WORD + "&", "", "x", note="n_1"))
    assert r"{\Large " + _LONG_WORD + r"\&}\hspace{2em}x \textit{(n\_1)}}" in markdown


def test_exception_rows_sit_among_ordinary_ones_in_order():
    markdown = _german_table(
        Entry("Haus", "", "house"), Entry(_LONG_WORD, "", "cap"), Entry("Tisch", "", "table")
    )
    table = markdown[markdown.index(r"\begin{longtable}") :]
    assert table.index("Haus") < table.index(_LONG_WORD) < table.index("Tisch")
    assert markdown.count("multicolumn") == 1


def test_only_ordinary_rows_are_measured():
    markdown = _german_table(Entry("Haus", "", "house"), Entry(_LONG_WORD, "", "cap"))
    assert r"\FitColumn{\WordColumn}{{\Large Haus}}%" in markdown
    assert "FitColumn{\\WordColumn}{{\\Large " + _LONG_WORD not in markdown
    assert r"\ReadingColumn" not in markdown
    assert (
        r"\setlength{\GlossColumn}{\dimexpr\linewidth-2\tabcolsep-\WordColumn-2em\relax}%"
        in markdown
    )


def test_a_long_chinese_gloss_stays_in_its_column():
    long_gloss = ("a very long gloss " * 6).strip()
    markdown = _table(
        CHARACTER_PHONETIC,
        Entry("你好", "ni3hao3", "hello"),
        Entry("天气", "tian1qi4", long_gloss),
    )
    assert "multicolumn" not in markdown
    assert r"{\Large 天气} & tiānqì & " + long_gloss + r" \\" in markdown


def test_a_chinese_row_whose_reading_crowds_the_gloss_is_an_exception_spanning_three_columns():
    markdown = _table(
        CHARACTER_PHONETIC,
        Entry("你好", "ni3hao3", "hello"),
        Entry("天气", "zhuang1" * 8, "weather"),
    )
    assert markdown.count("multicolumn") == 1
    assert _SPAN_3 in markdown
    assert r"{\Large 天气}\hspace{2em}" + "zhuāng" * 8 + r"\hspace{2em}weather}" in markdown
    assert r"{\Large 你好} & nǐhǎo & hello \\" in markdown


# Rows from a real notebook.
_PLASTICO = [
    Entry("塑膠", "su4jiao1", "plástico"),
    Entry("瓶裝", "ping2zhuang1", "embotellado", note="塑膠瓶裝的飲料: bebida embotellada en plástico"),
    Entry("垃圾", "la1ji1", "basura", note="垃圾 en china"),
    Entry("免洗餐具", "mian3xi3can1ju4", "cubiertos descartables", note="免洗: no debe ser lavado"),
    Entry("小/中/大號", "xiao3zhong1da4hao4", "talle s/m/l"),
    Entry("條", "tiao2", "cosas alargadas, prendas", note="clasificador"),
]


def test_the_screenshot_rows_all_sit_in_the_columns():
    markdown = _table(CHARACTER_PHONETIC, *_PLASTICO)
    assert "multicolumn" not in markdown
    assert markdown.count(r"\FitColumn{\WordColumn}") == len(_PLASTICO)
    assert markdown.count(r"\FitColumn{\ReadingColumn}") == len(_PLASTICO)


@pytest.mark.parametrize("reading", ["xiao3zhong1da4hao4", "xiao3/zhong1/da4hao4"])
def test_a_words_slashes_are_in_its_pinyin(reading):
    markdown = _table(CHARACTER_PHONETIC, Entry("小/中/大號", reading, "talle s/m/l"))
    assert r"{\Large 小/中/大號} & xiǎo/zhōng/dàhào & talle s/m/l \\" in markdown


def test_a_chinese_exception_row_with_no_reading_adds_no_empty_gap():
    markdown = _table(CHARACTER_PHONETIC, Entry("字" * 11, "", "gloss"))
    assert r"\hspace{2em}gloss}" in markdown
    assert r"\hspace{2em}\hspace{2em}" not in markdown


def test_chinese_rows_that_fit_are_never_exceptions():
    entries = [
        Entry("你好", "ni3hao3", "hello"),
        Entry("再见", "zai4jian4", "goodbye, see you later"),
        Entry("...", "", "ellipsis"),
    ]
    assert "multicolumn" not in _table(CHARACTER_PHONETIC, *entries)


def _compile_real(tmp_path, kind, text):
    source_file = tmp_path / "Lang.md"
    source_file.write_text(text, encoding="utf-8")
    notebook_file = tmp_path / "Lang.pdf"
    compile_file(source_file, notebook_file, kind=kind)
    return notebook_file


def _right_edge_pt(pdf_path):
    """The rightmost extent of any word on any page, from poppler."""
    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext (poppler) not installed")
    boxes = subprocess.run(
        ["pdftotext", "-bbox", str(pdf_path), "-"], check=True, capture_output=True, text=True
    ).stdout
    return max(float(m) for m in re.findall(r'xMax="([0-9.]+)"', boxes))


_INSIDE_THE_MARGIN = 540 + 1  # a 612pt page, 1in margins


@pytest.mark.integration
def test_a_long_german_word_compiles_for_real_and_wraps_inside_the_margins(tmp_path):
    notebook_file = _compile_real(
        tmp_path,
        ALPHABETICAL,
        "# Lang\n\nHaus\thouse\n"
        f"{_LONG_WORD}\tcaptain's cap of the Danube steamship company, "
        "a translation long enough that it has to wrap onto a second line\n"
        "Tisch\ttable\n",
    )
    assert _LONG_WORD in _pdf_text(notebook_file)
    assert "second line" in _pdf_text(notebook_file)
    # Without the exception row the translation ran to ~617pt.
    assert _right_edge_pt(notebook_file) <= _INSIDE_THE_MARGIN


@pytest.mark.integration
def test_a_long_chinese_gloss_compiles_for_real_inside_the_margins(tmp_path):
    notebook_file = _compile_real(
        tmp_path,
        CHARACTER_PHONETIC,
        "# Lang\n\n你好\tni3hao3\thello\n"
        "天气\ttian1qi4\t" + "a gloss long enough to run past the right margin, " * 3 + "end\n",
    )
    assert "tiānqì" in _pdf_text(notebook_file)
    assert _right_edge_pt(notebook_file) <= _INSIDE_THE_MARGIN


def _word_left_edges_pt(pdf_path):
    """Each word's left edge on the first page, by its text, from poppler."""
    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext (poppler) not installed")
    boxes = subprocess.run(
        ["pdftotext", "-bbox", "-f", "1", "-l", "1", str(pdf_path), "-"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {
        word: float(x_min)
        for x_min, word in re.findall(r'<word xMin="([0-9.]+)"[^>]*>([^<]+)</word>', boxes)
    }


@pytest.mark.integration
def test_the_screenshot_rows_compile_for_real_in_aligned_columns(tmp_path):
    """Every row's pinyin starts at one x and every gloss at
    another, long notes included, all inside the margins."""
    rows = "".join(
        f"{entry.word}\t{entry.reading}\t{entry.translation}\n"
        + (f"    *{entry.note}*\n" if entry.note else "")
        for entry in _PLASTICO
    )
    notebook_file = _compile_real(tmp_path, CHARACTER_PHONETIC, "# Lang\n\n" + rows)
    edges = _word_left_edges_pt(notebook_file)
    pinyin = ["sùjiāo", "píngzhuāng", "lājī", "miǎnxǐcānjù", "xiǎo/zhōng/dàhào", "tiáo"]
    glosses = ["plástico", "embotellado", "basura", "cubiertos", "talle", "cosas"]
    assert max(edges[w] for w in pinyin) - min(edges[w] for w in pinyin) < 0.5
    assert max(edges[w] for w in glosses) - min(edges[w] for w in glosses) < 0.5
    # The long notes wrap, and their second lines start in the gloss column
    # too: more words start there than there are glosses.
    gloss_x = edges["plástico"]
    starts = [word for word, x in edges.items() if abs(x - gloss_x) < 0.5]
    assert len(starts) > len(glosses)
    assert _right_edge_pt(notebook_file) <= _INSIDE_THE_MARGIN


@pytest.mark.integration
def test_a_long_chinese_grammar_phrase_wraps_inside_the_margins(tmp_path):
    phrase = "我今天早上八点钟起床然后去学校上课下午回家做作业晚上和朋友一起吃饭聊天看电视"
    pinyin = "wo3jin1tian1zao3shang4ba1dian3zhong1qi3chuang2ran2hou4qu4xue2xiao4shang4ke4"
    notebook_file = _compile_real(
        tmp_path,
        CHARACTER_PHONETIC,
        f"# Lang\n\n## Frases [grammar]\n\n{phrase}\t{pinyin}\ta long sentence\n",
    )
    assert "a long sentence" in _pdf_text(notebook_file)
    assert _right_edge_pt(notebook_file) <= _INSIDE_THE_MARGIN


def test_forget_tree_drops_only_entries_under_the_root(tmp_path):
    root = tmp_path / "tree-Chinese"
    cache = {
        str(root / "Vocabulary" / "Food.md"): "a",
        str(root / "Grammar" / "Particles.md"): "b",
        str(tmp_path / "tree-Chinese2" / "Food.md"): "c",
        str(tmp_path / "tree-German" / "Essen.md"): "d",
    }
    compile_module._save_cache(cache)

    compile_module.forget_tree(root)

    assert compile_module._load_cache() == {
        str(tmp_path / "tree-Chinese2" / "Food.md"): "c",
        str(tmp_path / "tree-German" / "Essen.md"): "d",
    }


def test_forget_tree_with_no_cache_file_is_a_no_op(tmp_path):
    assert not compile_module.CACHE_PATH.exists()

    compile_module.forget_tree(tmp_path / "tree-Chinese")

    assert not compile_module.CACHE_PATH.exists()


def test_forget_tree_does_not_rewrite_an_unaffected_cache(tmp_path):
    compile_module._save_cache({str(tmp_path / "tree-German" / "Essen.md"): "d"})
    before = compile_module.CACHE_PATH.stat().st_mtime_ns

    compile_module.forget_tree(tmp_path / "tree-Chinese")

    assert compile_module.CACHE_PATH.stat().st_mtime_ns == before


# -- A hand-edited file compiles, and says what it holds --------


WARNED_SOURCE = (
    "# Food\n\n## Meat\n\n牛肉\tniu2rou4\tbeef\tjunk\n\n| word | gloss |\n"
)


def test_a_file_outside_the_format_still_compiles_and_is_reported(tmp_path, monkeypatch):
    """Nothing is blocked: the PDF is written and the warnings come with it."""
    tree_root = tmp_path / "tree-Chinese"
    source_file, notebook_file = _make_source(tree_root, WARNED_SOURCE)

    monkeypatch.setattr(
        "vimdiomas.compile._run_pandoc",
        lambda markdown, dst, kind: dst.write_bytes(b"%PDF fake"),
    )

    report = compile_all(tree_root, kind=CHARACTER_PHONETIC)

    assert report.compiled == [notebook_file]
    assert report.failed == []
    assert [w.source for w in report.warnings] == [source_file, source_file]
    assert [w.message for w in report.warnings] == [
        "line 5: extra column(s) never rendered: junk\n    牛肉\tniu2rou4\tbeef\tjunk",
        "line 7: unrecognized line\n    | word | gloss |",
    ]


def test_warnings_are_reported_again_when_nothing_is_rebuilt(tmp_path, monkeypatch):
    """A warning describes the source, not the run (M3's rule): an up-to-date
    tree still reports what its files hold."""
    tree_root = tmp_path / "tree-Chinese"
    _make_source(tree_root, WARNED_SOURCE)
    monkeypatch.setattr(
        "vimdiomas.compile._run_pandoc",
        lambda markdown, dst, kind: dst.write_bytes(b"%PDF fake"),
    )

    first = compile_all(tree_root, kind=CHARACTER_PHONETIC)
    second = compile_all(tree_root, kind=CHARACTER_PHONETIC)

    assert second.compiled == []
    assert [w.message for w in second.warnings] == [w.message for w in first.warnings]


def test_a_file_level_warning_has_no_line_number(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    _make_source(tree_root, "## Meat\n\n牛肉\tniu2rou4\tbeef\n")
    monkeypatch.setattr(
        "vimdiomas.compile._run_pandoc",
        lambda markdown, dst, kind: dst.write_bytes(b"%PDF fake"),
    )

    report = compile_all(tree_root, kind=CHARACTER_PHONETIC)

    assert [w.message for w in report.warnings] == ["no '# Food' header line"]


def test_a_renamed_category_rebuilds_the_file(tmp_path, monkeypatch):
    """A non-trivial hand change reaches the PDF, because every Compile
    re-renders every file and the stamp is of the markdown."""
    tree_root = tmp_path / "tree-Chinese"
    source_file, notebook_file = _make_source(tree_root, "# Food\n\n## Meat\n\n牛肉\tniu2rou4\tbeef\n")
    calls = []
    monkeypatch.setattr(
        "vimdiomas.compile._run_pandoc",
        lambda markdown, dst, kind: (calls.append(markdown), dst.write_bytes(b"%PDF fake")),
    )

    compile_all(tree_root, kind=CHARACTER_PHONETIC)
    assert len(calls) == 1
    assert compile_all(tree_root, kind=CHARACTER_PHONETIC).compiled == []

    source_file.write_text(
        source_file.read_text(encoding="utf-8").replace("## Meat", "## Protein"),
        encoding="utf-8",
    )
    report = compile_all(tree_root, kind=CHARACTER_PHONETIC)

    assert report.compiled == [notebook_file]
    assert "## Protein" in calls[-1] and report.warnings == []


# -- Curly-quote spacing


@pytest.mark.parametrize(
    "field, curled",
    [
        ('a "b" c', "a “b” c"),
        ('"b" c', "“b” c"),
        ('("b")', "(“b”)"),
        ('say "hi."', "say “hi.”"),
        ('a-"b"-c', "a-“b”-c"),
        ('a "b"', "a “b”"),
        ("a “b” c", "a “b” c"),
        ("it's", "it's"),
        ('他说"你好"再见', "他说“你好”再见"),
        ('他说"你好', "他说“你好"),
        ('你好" a', "你好” a"),
        ('"', "“"),
        ("", ""),
    ],
)
def test_curl_quotes(field, curled):
    assert compile_module._curl_quotes(field) == curled


def _quoted_deck():
    return Deck(
        title="Food",
        uncategorized=[Entry(word='a "b" c', reading="", translation='a "b" c', note='"b" c')],
    )


@pytest.mark.parametrize("kind", [ALPHABETICAL, CHARACTER_PHONETIC])
@pytest.mark.parametrize("grammar", [False, True])
def test_an_entrys_straight_quotes_are_curled_in_every_field(kind, grammar):
    deck = _quoted_deck()
    if kind.has_reading:
        deck.uncategorized[0].reading = "a"
    markdown = render_markdown(_grammar_deck(deck) if grammar else deck, kind=kind)
    assert '"' not in markdown
    assert (r"\textit{(“b” c)}" in markdown) is not grammar  # grammar prints no notes
    # A vocabulary word is also measured: one more occurrence.
    assert markdown.count("a “b” c") == (1 if grammar and kind.has_reading else 2 if grammar else 3)


def test_a_grammar_word_is_curled_whole_before_it_is_split_into_units():
    deck = Deck(
        title="G",
        uncategorized=[Entry(word='他说"你好"', reading="ta1shuo1ni3hao3", translation="x")],
    )
    markdown = render_markdown(_grammar_deck(deck), kind=CHARACTER_PHONETIC)
    assert r"\HanziPinyin{“}{}\HanziPinyin{你}" in markdown
    assert r"\HanziPinyin{好}{hǎo}\HanziPinyin{”}{}" in markdown
    assert r"\HanziPinyin{”}{}\HanziPinyin{“}" not in markdown


def test_an_alphabetical_grammar_word_is_curled_whole():
    deck = Deck(title="G", uncategorized=[Entry(word='a "b" c', reading="", translation="x")])
    markdown = render_markdown(_grammar_deck(deck), kind=ALPHABETICAL)
    assert r"\GrammarExample{a “b” c}{x}" in markdown


def test_curling_leaves_latex_escaping_beside_it_alone():
    deck = Deck(
        title="Food",
        uncategorized=[Entry(word="x", reading="", translation='"50%" & _y_ {z}')],
    )
    markdown = render_markdown(deck, kind=ALPHABETICAL)
    assert r"“50\%” \& \_y\_ \{z\}" in markdown


def test_an_entry_with_no_double_quote_renders_as_it_did():
    deck = Deck(
        title="Food",
        categories=[Category(name="Meat", entries=[Entry("牛肉", "niu2rou4", "it's beef")])],
    )
    assert "{\\Large 牛肉} & niúròu & it's beef \\\\" in render_markdown(
        deck, kind=CHARACTER_PHONETIC
    )


def _pdf_tokens(pdf_path):
    """The words of a PDF, as poppler's `-bbox` splits them: two are separate
    when a space or a gap divides them."""
    import html

    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext (poppler) not installed")
    boxes = subprocess.run(
        ["pdftotext", "-bbox", str(pdf_path), "-"], check=True, capture_output=True, text=True
    ).stdout
    return [html.unescape(word) for word in re.findall(r">([^<>]+)</word>", boxes)]


def _compile_text(tmp_path, kind, text, *, name="Lang"):
    source_file = tmp_path / f"{name}.md"
    source_file.write_text(text, encoding="utf-8")
    notebook_file = tmp_path / f"{name}.pdf"
    compile_file(source_file, notebook_file, kind=kind)
    return notebook_file


@pytest.mark.integration
@pytest.mark.parametrize(
    "where",
    ["title", "heading", "explanation", "category-entry", "typed-entry", "straight-entry"],
)
def test_a_chinese_pdf_keeps_the_space_after_a_closing_quote(tmp_path, where):
    name, body = "Lang", "字\tzi4\tchar\n"
    if where == "title":
        name = 'a "b" c'
    elif where == "heading":
        body = '## a "b" c\n\n' + body
    elif where == "explanation":
        body = '## Cat [grammar]\n\na "b" c\n\n' + body
    elif where == "category-entry":
        body = '## Cat\n\n字\tzi4\ta “b” c\n'
    elif where == "typed-entry":
        body = "字\tzi4\ta “b” c\n"
    else:
        body = '字\tzi4\ta "b" c\n'
    pdf = _compile_text(
        tmp_path, CHARACTER_PHONETIC, f"# {name}\n\n{body}", name=name
    )
    tokens = _pdf_tokens(pdf)
    assert "“b”" in tokens
    assert not any(token.startswith("“b”") and token != "“b”" for token in tokens)
    assert tokens[tokens.index("“b”") + 1] == "c"


@pytest.mark.integration
@pytest.mark.parametrize("dash", ["--", "---"])
def test_a_chinese_heading_keeps_the_space_after_a_dash(tmp_path, dash):
    pdf = _compile_text(
        tmp_path, CHARACTER_PHONETIC, f"# Lang\n\n## a {dash} b\n\n字\tzi4\tchar\n"
    )
    tokens = _pdf_tokens(pdf)
    assert tokens[tokens.index("a") + 1] in {"–", "—"}
    assert tokens[tokens.index("a") + 2] == "b"


@pytest.mark.integration
def test_a_structures_ellipsis_is_printed(tmp_path):
    """Neither font has ⋯, which printed as nothing."""
    notebook_file = _compile_text(
        tmp_path, CHARACTER_PHONETIC, "# G\n\n## Use [grammar]\n\nA+離+⋯⋯\tA+li2+⋯⋯\t\n", name="G"
    )
    assert _pdf_text(notebook_file).count("·") == 6


@pytest.mark.integration
def test_a_chinese_heading_ellipsis_is_the_latin_one(tmp_path):
    # Poppler runs the Latin ellipsis into its neighbours (`a…b`, as it does
    # in a plain LaTeX document), so the glyph is what is checked: xeCJK set
    # it as the CJK font's mid-height `⋯` and, before it, swallowed the space.
    pdf = _compile_text(tmp_path, CHARACTER_PHONETIC, "# Lang\n\n## a ... b\n\n字\tzi4\tchar\n")
    text = " ".join(_pdf_tokens(pdf))
    assert "…" in text and "⋯" not in text


@pytest.mark.integration
def test_a_chinese_entry_keeps_a_typed_space_after_full_width_punctuation(tmp_path):
    pdf = _compile_text(tmp_path, CHARACTER_PHONETIC, "# Lang\n\n字\tzi4\t一，二。 b\n")
    tokens = _pdf_tokens(pdf)
    assert tokens[tokens.index("b") - 1].endswith("。")


@pytest.mark.integration
@pytest.mark.parametrize("where", ["heading", "translation"])
def test_genuine_chinese_quotes_get_no_gap_added(tmp_path, where):
    if where == "heading":
        body = "## 他说“你好”再见\n\n字\tzi4\tchar\n"
    else:
        body = "字\tzi4\t他说“你好”再见\n"
    tokens = _pdf_tokens(_compile_text(tmp_path, CHARACTER_PHONETIC, f"# Lang\n\n{body}"))
    assert "他说“你好”再见" in tokens


@pytest.mark.integration
def test_a_german_entry_curls_its_quotes_and_keeps_the_space(tmp_path):
    pdf = _compile_text(tmp_path, ALPHABETICAL, '# Lang\n\nHaus\ta "b" c\n')
    tokens = _pdf_tokens(pdf)
    assert tokens[tokens.index("“b”") + 1] == "c"
    assert "”b”" not in tokens


@pytest.mark.integration
def test_a_german_heading_with_quotes_prints_as_it_did(tmp_path):
    pdf = _compile_text(tmp_path, ALPHABETICAL, '# Lang\n\n## a "b" c\n\nHaus\thouse\n')
    tokens = _pdf_tokens(pdf)
    assert tokens[tokens.index("“b”") + 1] == "c"


def test_the_xecjk_patch_is_inside_the_cjk_conditional():
    template = compile_module._template_bytes().decode("utf-8")
    start, end = template.index("$if(cjkfont)$"), template.index("$endif$")
    guarded = template[start:end]
    assert "xeCJK_FullRight_and_Boundary:" in guarded
    assert "xeCJKDeclareCharClass" in guarded
    assert "xeCJK_FullRight_and_Boundary:" not in template[:start] + template[end:]
    assert "xeCJKDeclareCharClass" not in template[:start] + template[end:]


# -- An unreadable source is a failure of that file -------------

BAD_BYTES = b"# Bad\n\xff\n"


def _bad_before_good(tree_root):
    vocab = tree_root / "Vocabulary"
    vocab.mkdir(parents=True, exist_ok=True)
    bad = vocab / "A-Bad.md"
    bad.write_bytes(BAD_BYTES)
    good = vocab / "B-Good.md"
    good.write_text("# B-Good\n\n字\tzi4\tchar\n", encoding="utf-8")
    return bad, good


def _write_pdf(markdown, dst, kind):
    dst.write_bytes(b"%PDF fake")


def test_compile_all_reports_an_unreadable_source_and_compiles_the_rest(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    bad, good = _bad_before_good(tree_root)
    monkeypatch.setattr("vimdiomas.compile._run_pandoc", _write_pdf)

    report = compile_all(tree_root, kind=CHARACTER_PHONETIC)

    [failure] = report.failed
    assert failure.source == bad
    assert failure.message.startswith("could not be read: ")
    assert "0xff" in failure.message
    assert report.compiled == [notebook_path_for(good)]
    assert notebook_path_for(good).exists()
    assert not notebook_path_for(bad).exists()
    assert report.warnings == []
    cache = compile_module._load_cache()
    assert str(good) in cache
    assert str(bad) not in cache


def test_a_stamp_earned_before_the_source_went_bad_survives(tmp_path, monkeypatch):
    tree_root = tmp_path / "tree-Chinese"
    bad, good = _bad_before_good(tree_root)
    bad.write_text("# A-Bad\n\n字\tzi4\tchar\n", encoding="utf-8")
    monkeypatch.setattr("vimdiomas.compile._run_pandoc", _write_pdf)
    compile_all(tree_root, kind=CHARACTER_PHONETIC)
    stamp = compile_module._load_cache()[str(bad)]

    bad.write_bytes(BAD_BYTES)
    report = compile_all(tree_root, kind=CHARACTER_PHONETIC)

    assert [f.source for f in report.failed] == [bad]
    assert compile_module._load_cache()[str(bad)] == stamp
    assert notebook_path_for(bad).exists()


def test_compile_file_raises_source_read_error_on_an_unreadable_source(tmp_path, monkeypatch):
    from vimdiomas.store import SourceReadError

    source = tmp_path / "Bad.md"
    source.write_bytes(BAD_BYTES)
    monkeypatch.setattr("vimdiomas.compile._run_pandoc", _write_pdf)

    with pytest.raises(SourceReadError, match="could not be read"):
        compile_file(source, tmp_path / "Bad.pdf", kind=CHARACTER_PHONETIC)
