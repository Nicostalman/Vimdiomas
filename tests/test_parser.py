from pathlib import Path

import pytest

from vimdiomas.languages import ALPHABETICAL, CHARACTER_PHONETIC
from vimdiomas.models import Entry, Explanation
from vimdiomas.parser import parse
from vimdiomas.writer import write

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_note_attaches_to_preceding_entry():
    deck, warnings = parse(_load("Food.md"), "Food", kind=CHARACTER_PHONETIC)
    tomato = deck.categories[0].entries[0]
    assert tomato.word == "番茄"
    assert tomato.note == "sometimes called 西红柿 in the north"
    carrot = deck.categories[0].entries[1]
    assert carrot.note is None
    assert warnings == []


def test_tags_parsed_including_multiword():
    deck, _ = parse(_load("Food.md"), "Food", kind=CHARACTER_PHONETIC)
    assert deck.tags == ["food", "travel", "C1 exam"]


def test_no_tags_section_leaves_tags_empty():
    deck, warnings = parse(_load("Drinks.md"), "Drinks", kind=CHARACTER_PHONETIC)
    assert deck.tags == []
    assert warnings == []
    assert [c.name for c in deck.categories] == ["Hot", "Cold"]


def test_no_categories_all_entries_uncategorized():
    deck, warnings = parse(_load("Numbers.md"), "Numbers", kind=CHARACTER_PHONETIC)
    assert deck.categories == []
    assert [e.word for e in deck.uncategorized] == ["一", "二"]
    assert warnings == []


def test_uncategorized_entries_before_first_category():
    deck, warnings = parse(_load("Mixed.md"), "Mixed", kind=CHARACTER_PHONETIC)
    assert [e.word for e in deck.uncategorized] == ["你好"]
    assert deck.categories[0].name == "Colors"
    assert warnings == []


def test_mismatched_header_filename_wins():
    deck, warnings = parse(_load("Mismatched.md"), "Mismatched", kind=CHARACTER_PHONETIC)
    assert deck.title == "Mismatched"
    assert len(warnings) == 1
    assert "Wrong Title" in warnings[0].message


def test_stray_line_produces_warning_and_is_preserved():
    deck, warnings = parse(_load("Stray.md"), "Stray", kind=CHARACTER_PHONETIC)
    assert [e.word for e in deck.uncategorized] == ["狗", "鸟"]
    assert len(warnings) == 1
    assert warnings[0].raw_line == "this line is not valid and should not be dropped"


def test_category_with_no_entries_parses_empty():
    deck, warnings = parse("# Empty\n\n## New Category\n", "Empty", kind=CHARACTER_PHONETIC)
    assert warnings == []
    assert len(deck.categories) == 1
    assert deck.categories[0].name == "New Category"
    assert deck.categories[0].entries == []


# -- grammar categories ---------------------------------------------------


def test_grammar_fixture_parses_explanations_between_entries():
    deck, warnings = parse(_load("Grammar.md"), "Grammar", kind=CHARACTER_PHONETIC)
    assert warnings == []

    plain, conjunctions = deck.categories
    assert plain.name == "Plain category"
    assert plain.grammar is False
    assert [e.word for e in plain.entries] == ["是"]

    assert conjunctions.name == "Conjunctions"
    assert conjunctions.grammar is True
    items = conjunctions.entries
    assert [type(item).__name__ for item in items] == [
        "Entry",
        "Explanation",
        "Entry",
        "Entry",
        "Explanation",
    ]
    assert items[1].text == "A copulative conjunction joins two words or clauses."
    assert [items[2].word, items[3].word] == ["和", "也"]
    assert items[2].note == "also 跟 in speech"
    assert items[4].text == "A disjunctive conjunction offers a choice."


def test_consecutive_prose_lines_are_one_explanation():
    text = "# X\n\n## Use [grammar]\n\nFirst line\n  wrapped by hand.\n\nSecond.\n"
    deck, warnings = parse(text, "X", kind=CHARACTER_PHONETIC)
    assert warnings == []
    assert deck.categories[0].entries == [
        Explanation("First line wrapped by hand."),
        Explanation("Second."),
    ]


def test_prose_right_after_a_row_starts_a_new_explanation():
    text = "# X\n\n## Use [grammar]\n\nBefore.\n你好\tni3hao3\thello\nAfter.\n"
    deck, warnings = parse(text, "X", kind=CHARACTER_PHONETIC)
    assert warnings == []
    items = deck.categories[0].entries
    assert items[0] == Explanation("Before.")
    assert items[1].word == "你好"
    assert items[2] == Explanation("After.")


def test_a_note_after_a_row_in_a_grammar_category_is_still_a_note():
    text = "# X\n\n## Use [grammar]\n\n你好\tni3hao3\thello\n    *a note*\n"
    deck, warnings = parse(text, "X", kind=CHARACTER_PHONETIC)
    assert warnings == []
    (entry,) = deck.categories[0].entries
    assert entry.note == "a note"


def test_the_marker_makes_a_category_grammar_and_is_not_part_of_its_name():
    deck, warnings = parse(
        "# X\n\n## Food\n\n## Distance [grammar]\n\n## Odd[grammar]\n", "X", kind=CHARACTER_PHONETIC
    )
    assert warnings == []
    assert [(c.name, c.grammar) for c in deck.categories] == [
        ("Food", False),
        ("Distance", True),
        ("Odd", True),
    ]


def test_the_marker_only_counts_at_the_end_of_the_heading():
    deck, _ = parse("# X\n\n## [grammar] notes\n", "X", kind=CHARACTER_PHONETIC)
    assert [(c.name, c.grammar) for c in deck.categories] == [("[grammar] notes", False)]


def test_prose_in_a_vocabulary_category_is_an_unrecognized_line():
    text = _load("Grammar.md").replace("## Conjunctions [grammar]", "## Conjunctions")
    deck, warnings = parse(text, "Grammar", kind=CHARACTER_PHONETIC)
    conjunctions = deck.categories[1]
    assert [e.word for e in conjunctions.entries] == ["...", "和", "也"]
    stray_messages = [w.message for w in warnings]
    assert stray_messages.count("unrecognized line") == 2  # the two explanations


def test_a_heading_like_line_in_a_grammar_category_is_not_an_explanation():
    for line in ("### Old subtitle", "#hashtag", "# Another title"):
        deck, warnings = parse(f"# X\n\n## Use [grammar]\n\n{line}\n", "X", kind=CHARACTER_PHONETIC)
        assert deck.categories[0].entries == []
        assert [w.message for w in warnings] == ["unrecognized line"]


def test_a_line_with_too_few_tabs_in_a_grammar_category_is_not_an_explanation():
    deck, warnings = parse("# X\n\n## Use [grammar]\n\n你好\thello\n", "X", kind=CHARACTER_PHONETIC)
    assert deck.categories[0].entries == []
    assert [w.message for w in warnings] == ["unrecognized line"]


def test_entry_with_empty_translation_parses():
    """The bug report's own P1 reproduction: `strip()` treated the trailing
    tab as whitespace, so the empty third field vanished before `split` ran
    and unpacking raised `ValueError: not enough values to unpack`."""
    deck, warnings = parse("# X\n\n你\tni3\t\n", "X", kind=CHARACTER_PHONETIC)
    assert warnings == []
    assert [(e.word, e.reading, e.translation) for e in deck.uncategorized] == [("你", "ni3", "")]


def test_entry_with_empty_leading_field_parses():
    deck, warnings = parse("# X\n\n\tni3\tyou\n", "X", kind=CHARACTER_PHONETIC)
    assert [(e.word, e.reading, e.translation) for e in deck.uncategorized] == [("", "ni3", "you")]
    # It parses, which is M1's point. M9 reports it: Entry cannot write a row
    # with no word, and it renders a blank first column.
    assert [w.message for w in warnings] == ["an entry with no word"]


def test_entry_with_both_trailing_fields_empty_parses():
    deck, warnings = parse("# X\n\n你\t\t\n", "X", kind=CHARACTER_PHONETIC)
    assert warnings == []
    assert [(e.word, e.reading, e.translation) for e in deck.uncategorized] == [("你", "", "")]


def test_whitespace_only_translation_parses_as_empty():
    deck, warnings = parse("# X\n\n你\tni3\t   \n", "X", kind=CHARACTER_PHONETIC)
    assert warnings == []
    assert deck.uncategorized[0].translation == ""


def test_space_indented_entry_row_parses_unchanged():
    deck, warnings = parse("# X\n\n    你\tni3\tyou\n", "X", kind=CHARACTER_PHONETIC)
    assert warnings == []
    assert [(e.word, e.reading, e.translation) for e in deck.uncategorized] == [("你", "ni3", "you")]


def test_space_padded_fields_are_stripped_individually():
    """`strip()` used to clean only the two outer edges of the row; each field
    is stripped of spaces on its own now that the row itself is not."""
    deck, warnings = parse("# X\n\n  你 \t ni3 \t you  \n", "X", kind=CHARACTER_PHONETIC)
    assert warnings == []
    assert [(e.word, e.reading, e.translation) for e in deck.uncategorized] == [("你", "ni3", "you")]


def test_tab_indented_entry_row_reads_as_an_empty_first_field():
    """The one case where a leading tab is ambiguous: it is either indentation
    or an empty `hanzi`, and it cannot be both. Read as the empty field, which
    is what `writer.write` emits for one — a tab-indented triad is not
    something the writer produces, and it raised outright before this fix."""
    deck, warnings = parse("# X\n\n\t你\tni3\tyou\n", "X", kind=CHARACTER_PHONETIC)
    entry = deck.uncategorized[0]
    assert (entry.word, entry.reading, entry.translation) == ("", "你", "ni3")
    assert entry.extra_fields == ["you"]
    # The deck is M1's, unchanged. M9 reports it: the row has no word, and
    # `you` is on disk but never rendered.
    assert [w.message for w in warnings] == [
        "extra column(s) never rendered: you",
        "an entry with no word",
    ]


def test_extra_fields_beyond_three_still_collected():
    """Still collected — M9 warns about them without changing the deck."""
    deck, warnings = parse("# X\n\n你\tni3\tyou\tfourth\tfifth\n", "X", kind=CHARACTER_PHONETIC)
    assert deck.uncategorized[0].extra_fields == ["fourth", "fifth"]
    assert [w.message for w in warnings] == ["extra column(s) never rendered: fourth, fifth"]


def test_extra_fields_may_be_empty():
    deck, warnings = parse("# X\n\n你\tni3\tyou\t\n", "X", kind=CHARACTER_PHONETIC)
    assert warnings == []
    assert deck.uncategorized[0].extra_fields == [""]


# -- Unparseable tag syntax is a warning, not a crash ----


def test_unclosed_quote_in_tags_line_warns_instead_of_raising():
    deck, warnings = parse('# X\n\n## Tags\n\n#don\'t #other\n', "X", kind=CHARACTER_PHONETIC)
    assert deck.tags == []
    assert [w.message for w in warnings] == ["unparseable tag syntax"]


def test_quoted_apostrophe_tag_parses():
    """The report's #3 reproduction, as it sits in the file."""
    deck, warnings = parse('# X\n\n## Tags\n\n#"don\'t"\n', "X", kind=CHARACTER_PHONETIC)
    assert warnings == []
    assert deck.tags == ["don't"]


# -- An alphabetical row is `word<TAB>translation` -------------


def test_alphabetical_vocabulary_parses_with_no_reading():
    deck, warnings = parse(_load("german/Essen.md"), "Essen", kind=ALPHABETICAL)
    assert warnings == []
    assert [(e.word, e.translation) for e in deck.uncategorized] == [("Haus", "house")]
    obst = deck.categories[0]
    assert obst.name == "Obst"
    assert [(e.word, e.translation, e.note) for e in obst.entries] == [
        ("der Apfel", "the apple", "masculine, nominative"),
        ("Birne", "pear", None),
    ]
    assert deck.tags == ["food", "german"]
    every_entry = deck.uncategorized + [e for c in deck.categories for e in c.entries]
    assert all(e.reading == "" for e in every_entry)


def test_alphabetical_row_with_an_empty_translation_is_a_row():
    deck, warnings = parse("# X\n\nHaus\t\n", "X", kind=ALPHABETICAL)
    assert warnings == []
    assert [(e.word, e.translation) for e in deck.uncategorized] == [("Haus", "")]


def test_alphabetical_line_with_no_tab_is_unrecognized():
    deck, warnings = parse("# X\n\nHaus house\n", "X", kind=ALPHABETICAL)
    assert deck.uncategorized == []
    assert [w.message for w in warnings] == ["unrecognized line"]


def test_alphabetical_extra_fields_follow_the_translation():
    deck, _ = parse("# X\n\nHaus\thouse\tn.\tdas\n", "X", kind=ALPHABETICAL)
    entry = deck.uncategorized[0]
    assert (entry.word, entry.translation, entry.extra_fields) == ("Haus", "house", ["n.", "das"])


def test_alphabetical_chinese_style_three_column_row_is_read_by_the_general_rule():
    """Not special-cased: read by the general rule, and M9 warns that the
    third column is on disk and absent from the PDF."""
    deck, warnings = parse("# X\n\nHaus\t\thouse\n", "X", kind=ALPHABETICAL)
    entry = deck.uncategorized[0]
    assert (entry.word, entry.translation, entry.extra_fields) == ("Haus", "", ["house"])
    assert [w.message for w in warnings] == ["extra column(s) never rendered: house"]


def test_alphabetical_tab_indented_note_is_a_note_not_a_one_tab_row():
    deck, warnings = parse("# X\n\nHaus\thouse\n\t*a note*\n", "X", kind=ALPHABETICAL)
    assert warnings == []
    assert len(deck.uncategorized) == 1
    assert deck.uncategorized[0].note == "a note"


def test_alphabetical_grammar_fixture_parses_explanations():
    deck, warnings = parse(
        _load("german/Grammar/Konjunktionen.md"), "Konjunktionen", kind=ALPHABETICAL
    )
    assert warnings == []
    items = deck.categories[0].entries
    explanations = [item.text for item in items if isinstance(item, Explanation)]
    assert explanations == [
        "Kausal: the clause gives a reason.",
        "Konzessiv: the clause concedes a point.",
    ]
    weil = items[2]
    assert weil.word == "weil"
    assert weil.note == "verb goes to the end of the clause"


def test_the_kind_decides_what_a_row_is():
    text = _load("german/Essen.md")
    chinese_deck, chinese_warnings = parse(text, "Essen", kind=CHARACTER_PHONETIC)
    assert chinese_deck.uncategorized == []
    assert all(c.entries == [] for c in chinese_deck.categories)
    assert chinese_warnings  # the two-column rows are unrecognized lines
    german_deck, _ = parse(text, "Essen", kind=ALPHABETICAL)
    assert len(german_deck.uncategorized) == 1
    assert len(german_deck.categories[0].entries) == 2


# -- Every deviation from the autogenerated format -------------
#
# The format is `writer.write`'s. A deviation is *reported* when it is lossy
# — the text does not reach the PDF as itself, or is read back as something
# other than what it says — and silent when the next in-app write simply
# tidies it away.
# The two parametrized tests below are those two tables.


REPORTED = [
    # (label, text, kind, expected messages)
    (
        "markdown table",
        "# Food\n\n## Fruits\n\n| word | gloss |\n| --- | --- |\n",
        CHARACTER_PHONETIC,
        ["unrecognized line", "unrecognized line"],
    ),
    (
        "a line of prose",
        "# Food\n\n## Fruits\n\nI should learn these.\n",
        CHARACTER_PHONETIC,
        ["unrecognized line"],
    ),
    (
        "yaml front matter",
        "---\ntitle: Food\n---\n\n# Food\n",
        CHARACTER_PHONETIC,
        ["unrecognized line"] * 3,
    ),
    (
        "a #### heading",
        "# Food\n\n#### Deep\n",
        CHARACTER_PHONETIC,
        ["unrecognized line"],
    ),
    (
        "a ## heading with no name",
        "# Food\n\n## \n",
        CHARACTER_PHONETIC,
        ["unrecognized line"],
    ),
    (
        "a ### line in a vocabulary category",
        "# Food\n\n## Fruits\n\n### Oops\n",
        CHARACTER_PHONETIC,
        ["unrecognized line"],
    ),
    (
        "a stray note line",
        "# Food\n\n## Fruits\n\n    *orphan*\n",
        CHARACTER_PHONETIC,
        ["unrecognized line"],
    ),
    (
        "a row with too few fields",
        "# Food\n\n## Fruits\n\n你好\n",
        CHARACTER_PHONETIC,
        ["unrecognized line"],
    ),
    (
        "a row with a non-empty extra field",
        "# Food\n\n## Fruits\n\n你\tni3\tyou\tjunk\n",
        CHARACTER_PHONETIC,
        ["extra column(s) never rendered: junk"],
    ),
    (
        "a German row with a third column",
        "# Essen\n\n## Obst\n\nApfel\tapple\tjunk\n",
        ALPHABETICAL,
        ["extra column(s) never rendered: junk"],
    ),
    (
        "a row with no word",
        "# Food\n\n## Fruits\n\n\tni3\tyou\n",
        CHARACTER_PHONETIC,
        ["an entry with no word"],
    ),
    (
        "prose in the tag block",
        "# Food\n\n## Tags\n\nthese are my notes\n",
        CHARACTER_PHONETIC,
        ["not a tag: these, are, my, notes"],
    ),
    (
        "an unquoted multi-word tag",
        '# Food\n\n## Tags\n\n#C1 exam\n',
        CHARACTER_PHONETIC,
        ["not a tag: exam"],
    ),
    (
        "a second tag block",
        "# Food\n\n## Tags\n\n#fruit\n\n## Tags\n\n你\tni3\tyou\n",
        CHARACTER_PHONETIC,
        ["the tag block appears more than once", "not a tag: 你, ni3, you"],
    ),
    (
        "unparseable tag quoting",
        "# Food\n\n## Tags\n\n#\"don't\n",
        CHARACTER_PHONETIC,
        ["unparseable tag syntax"],
    ),
    (
        "a header that is not the filename",
        "# Fruit\n\n## Fruits\n",
        CHARACTER_PHONETIC,
        ["header 'Fruit' does not match filename 'Food'"],
    ),
    (
        "no header at all",
        "## Fruits\n\n你\tni3\tyou\n",
        CHARACTER_PHONETIC,
        ["no '# Food' header line"],
    ),
    (
        "a duplicate category name",
        "# Food\n\n## Fruits\n\n## Fruits\n",
        CHARACTER_PHONETIC,
        ["category 'Fruits' appears more than once"],
    ),
    (
        "a ### line in a grammar category",
        "# Food\n\n## Fruits [grammar]\n\n### Use\n",
        CHARACTER_PHONETIC,
        ["unrecognized line"],
    ),
    (
        "a ### line outside any category",
        "# Food\n\n### Use\n",
        CHARACTER_PHONETIC,
        ["unrecognized line"],
    ),
]


@pytest.mark.parametrize(
    "text,kind,expected",
    [case[1:] for case in REPORTED],
    ids=[case[0] for case in REPORTED],
)
def test_a_lossy_deviation_is_reported(text, kind, expected):
    _, warnings = parse(text, "Food" if kind is CHARACTER_PHONETIC else "Essen", kind=kind)
    assert [w.message for w in warnings] == expected


@pytest.mark.parametrize(
    "text,kind",
    [case[1:3] for case in REPORTED],
    ids=[case[0] for case in REPORTED],
)
def test_a_reported_warning_carries_its_line_and_raw_text(text, kind):
    """Every warning can be shown as `line N: message` over the raw line. A
    file-level one (a missing header) has no line to blame: line 0, no raw
    line, and it is listed first."""
    lines = text.splitlines()
    _, warnings = parse(text, "Food" if kind is CHARACTER_PHONETIC else "Essen", kind=kind)
    for warning in warnings:
        if warning.line_number == 0:
            assert warning.raw_line == ""
            assert warnings[0] is warning
        else:
            assert warning.raw_line == lines[warning.line_number - 1]


LOSSLESS = [
    ("blank-line runs", "# Food\n\n\n## Fruits\n\n\n你\tni3\tyou\n"),
    ("no trailing newline", "# Food\n\n## Fruits\n\n你\tni3\tyou"),
    ("a note indented two spaces", "# Food\n\n你\tni3\tyou\n  *a note*\n"),
    ("a note indented with a tab", "# Food\n\n你\tni3\tyou\n\t*a note*\n"),
    ("the tag block before the categories",
     "# Food\n\n## Tags\n\n#fruit\n\n## Fruits\n\n你\tni3\tyou\n"),
    ("an empty tag block", "# Food\n\n你\tni3\tyou\n\n## Tags\n"),
    ("a tag quoted where the writer would not", '# Food\n\n## Tags\n\n#"fruit"\n'),
    ("a header that matches but is not first", "## Fruits\n\n# Food\n\n你\tni3\tyou\n"),
    ("a trailing tab, so one empty extra field", "# Food\n\n你\tni3\tyou\t\n"),
    ("an empty translation", "# Food\n\n你\tni3\t\n"),
    ("an empty reading", "# Food\n\n你\t\tyou\n"),
    ("the same word twice", "# Food\n\n你\tni3\tyou\n你\tni3\tyou\n"),
]


@pytest.mark.parametrize("text", [case[1] for case in LOSSLESS], ids=[case[0] for case in LOSSLESS])
def test_a_lossless_deviation_is_silent(text):
    _, warnings = parse(text, "Food", kind=CHARACTER_PHONETIC)
    assert warnings == []


def test_the_checks_do_not_change_what_is_parsed():
    """Every format warning is additive: the deck, its tags and its extra
    fields are what they were before the checks existed. This is what keeps
    every existing PDF byte-identical."""
    text = (
        "## Fruits\n\n你\tni3\tyou\tjunk\n\tni3\tyou\n\n## Fruits\n\n"
        "## Tags\n\n#fruit prose\n\n## Tags\n\n#more\n"
    )
    deck, warnings = parse(text, "Food", kind=CHARACTER_PHONETIC)

    assert warnings  # all of the above is reported
    assert [c.name for c in deck.categories] == ["Fruits", "Fruits"]
    first, second = deck.categories[0].entries
    assert (first.word, first.reading, first.translation) == ("你", "ni3", "you")
    assert first.extra_fields == ["junk"]
    assert (second.word, second.reading, second.translation) == ("", "ni3", "you")
    assert deck.tags == ["fruit", "prose", "more"]


@pytest.mark.parametrize(
    "word, reading",
    [
        ("從+A+到+B+⋯⋯", "cong2+A+dao4+B+⋯⋯"),
        ("從 + A + 到", "cong2 dao4"),
        ("A + B", "A + B"),
    ],
)
def test_a_structure_is_read_without_its_final_tab(word, reading):
    """Editors that trim trailing whitespace take the tab away. The entry must
    survive the app's next write, which puts the tab back."""
    text = f"# G\n\n## Use [grammar]\n\n{word}\t{reading}\n"
    deck, warnings = parse(text, "G", kind=CHARACTER_PHONETIC)
    assert warnings == []
    assert deck.categories[0].entries == [Entry(word, reading, "")]
    assert f"{word}\t{reading}\t\n" in write(deck, kind=CHARACTER_PHONETIC)


@pytest.mark.parametrize(
    "heading, row",
    [
        ("## Use [grammar]", "從+A+到\tfrom A to"),  # the reading is what's missing
        ("## Use [grammar]", "從+A+到\tcong2"),
        ("## Use [grammar]", "從\txyz3"),
        ("## Use [grammar]", "A + B\tsomething else"),
        ("## Use", "從\tcong2"),
    ],
)
def test_any_other_two_field_row_is_still_reported(heading, row):
    deck, warnings = parse(f"# G\n\n{heading}\n\n{row}\n", "G", kind=CHARACTER_PHONETIC)
    assert [w.message for w in warnings] == ["unrecognized line"]
    assert deck.categories[0].entries == []


def test_a_subtitle_is_a_paragraph_of_its_own_and_survives_a_rewrite():
    text = "# G\n\n## Use [grammar]\n\nOne\ntwo\n* Sub\nthree\nfour\n*Other\n*Third\n"
    deck, warnings = parse(text, "G", kind=CHARACTER_PHONETIC)
    expected = ["One two", "* Sub", "three four", "*Other", "*Third"]
    assert warnings == []
    assert [item.text for item in deck.categories[0].entries] == expected

    again, _ = parse(write(deck, kind=CHARACTER_PHONETIC), "G", kind=CHARACTER_PHONETIC)
    assert [item.text for item in again.categories[0].entries] == expected
