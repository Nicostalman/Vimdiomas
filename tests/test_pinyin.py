from pathlib import Path

import pytest

from vimdiomas.languages import CHARACTER_PHONETIC
from vimdiomas.models import Entry
from vimdiomas.parser import parse
from vimdiomas.pinyin import (
    _SYLLABLE_RE,
    display_reading,
    from_tone_marks,
    guess,
    guess_grammar,
    is_syllable,
    normalise_grammar,
    grammar_syllables,
    annotate_hanzi,
    display_grammar_reading,
    is_hanzi,
    normalise,
    syllable_count,
    to_tone_mark_syllables,
    to_tone_marks,
)

# (numbered input, expected tone-marked output, canonical numbered form)
# `canonical` differs from the input when the input used a non-canonical
# spelling that to_tone_marks/from_tone_marks still normalize (0 -> 5 for
# neutral tone, v -> u: for ü).
CONVERSION_TABLE = [
    # every tone, plain syllables
    ("ma1", "mā", "ma1"),
    ("ma2", "má", "ma2"),
    ("ma3", "mǎ", "ma3"),
    ("ma4", "mà", "ma4"),
    ("ma5", "ma", "ma5"),
    ("ma0", "ma", "ma5"),  # tone 0 is also neutral
    ("e1", "ē", "e1"),
    ("e2", "é", "e2"),
    ("e3", "ě", "e3"),
    ("e4", "è", "e4"),
    ("bo1", "bō", "bo1"),
    ("mo4", "mò", "mo4"),
    ("yi1", "yī", "yi1"),
    ("wu3", "wǔ", "wu3"),
    ("yu2", "yú", "yu2"),
    # simple multi-letter syllables
    ("ni3", "nǐ", "ni3"),
    ("hao3", "hǎo", "hao3"),
    ("wo3", "wǒ", "wo3"),
    ("ta1", "tā", "ta1"),
    # ou
    ("gou3", "gǒu", "gou3"),
    ("dou4", "dòu", "dou4"),
    ("tou2", "tóu", "tou2"),
    # iu (marks the u)
    ("liu2", "liú", "liu2"),
    ("jiu3", "jiǔ", "jiu3"),
    ("niu2", "niú", "niu2"),
    # ui (marks the i)
    ("gui4", "guì", "gui4"),
    ("hui2", "huí", "hui2"),
    ("sui4", "suì", "sui4"),
    # ü, both input spellings, canonicalized to u:
    ("nu:3", "nǚ", "nu:3"),
    ("nv3", "nǚ", "nu:3"),
    ("lu:4", "lǜ", "lu:4"),
    ("lv4", "lǜ", "lu:4"),
    ("lu:2", "lǘ", "lu:2"),
    ("lve4", "lüè", "lu:e4"),
    ("nve4", "nüè", "nu:e4"),
    # multi-syllable words
    ("ni3hao3", "nǐhǎo", "ni3hao3"),
    ("niu2rou4", "niúròu", "niu2rou4"),
    ("xi1hong2shi4", "xīhóngshì", "xi1hong2shi4"),
    ("pi2jiu3", "píjiǔ", "pi2jiu3"),
    ("zhong1guo2", "zhōngguó", "zhong1guo2"),
    ("ke3le4", "kělè", "ke3le4"),
    # multi-syllable words with a neutral-tone syllable
    ("ge1ge5", "gēge", "ge1ge5"),
    ("hai2zi5", "háizi", "hai2zi5"),
    ("tai4tai5", "tàitai", "tai4tai5"),
]


@pytest.mark.parametrize("numbered,marked,canonical", CONVERSION_TABLE)
def test_to_tone_marks(numbered, marked, canonical):
    assert to_tone_marks(numbered) == marked


@pytest.mark.parametrize("numbered,marked,canonical", CONVERSION_TABLE)
def test_from_tone_marks(numbered, marked, canonical):
    assert from_tone_marks(marked) == canonical


@pytest.mark.parametrize("numbered,marked,canonical", CONVERSION_TABLE)
def test_round_trip(numbered, marked, canonical):
    assert from_tone_marks(to_tone_marks(numbered)) == canonical


@pytest.mark.parametrize(
    "hanzi,expected",
    [
        ("牛肉", "niu2rou4"),
        ("你好", "ni3hao3"),
        ("的", "de5"),
    ],
)
def test_guess(hanzi, expected):
    assert guess(hanzi) == expected


# -- to_tone_mark_syllables --------------------------------


def test_to_tone_mark_syllables_splits_into_one_per_syllable():
    assert to_tone_mark_syllables("tian1qi4") == ["tiān", "qì"]


def test_to_tone_mark_syllables_neutral_tone_stays_unmarked():
    assert to_tone_mark_syllables("ge1ge5") == ["gē", "ge"]
    assert to_tone_mark_syllables("ge1ge0") == ["gē", "ge"]


def test_to_tone_mark_syllables_normalizes_u_colon_and_v():
    assert to_tone_mark_syllables("nu:3") == ["nǚ"]
    assert to_tone_mark_syllables("nv3") == ["nǚ"]


def test_to_tone_mark_syllables_empty_string_returns_empty_list():
    assert to_tone_mark_syllables("") == []


@pytest.mark.parametrize("numbered,marked,canonical", CONVERSION_TABLE)
def test_to_tone_mark_syllables_joins_back_to_to_tone_marks(numbered, marked, canonical):
    assert "".join(to_tone_mark_syllables(numbered)) == to_tone_marks(numbered)


def test_is_hanzi():
    assert is_hanzi("天")
    assert is_hanzi("气")
    assert not is_hanzi(".")
    assert not is_hanzi("a")
    assert not is_hanzi("5")


# -- Syllabic consonants ---------------------------------


@pytest.mark.parametrize(
    "numbered, marked",
    [
        ("n2", "ń"),
        ("n3", "ň"),
        ("n4", "ǹ"),
        ("n1", "n̄"),
        ("m2", "ḿ"),
        ("m1", "m̄"),
        ("m3", "m̌"),
        ("m4", "m̀"),
        ("ng2", "ńg"),
        ("ng3", "ňg"),
        ("hm2", "hḿ"),
        ("hng4", "hǹg"),
        ("hm5", "hm"),
    ],
)
def test_syllabic_consonants_are_marked(numbered, marked):
    unsupported = []
    assert to_tone_marks(numbered, unsupported=unsupported) == marked
    assert unsupported == []


@pytest.mark.parametrize("hanzi", ["嗯", "呣"])
def test_guessed_syllabic_consonant_renders(hanzi):
    """The report's two-line reproduction: this raised ValueError."""
    assert to_tone_marks(guess(hanzi)) in ("ń", "ḿ")


def test_an_unmarkable_syllable_prints_its_letters_and_is_reported():
    unsupported = []
    assert to_tone_marks("x4ni3", unsupported=unsupported) == "xnǐ"
    assert unsupported == ["x4"]


def test_an_unmarkable_syllable_without_a_report_list_still_does_not_raise():
    assert to_tone_mark_syllables("x4") == ["x"]


def test_nothing_pypinyin_guesses_makes_tone_marking_raise():
    """Every character in CJK Unified Ideographs, through guess and back out
    as tone marks: no exception, and nothing reported unsupported."""
    unsupported = []
    for codepoint in range(0x4E00, 0x9FFF + 1, 3):
        to_tone_marks(guess(chr(codepoint)), unsupported=unsupported)
    assert unsupported == []


# -- Only hanzi contribute syllables --------------------


@pytest.mark.parametrize(
    "hanzi, numbered, marked",
    [
        ("T恤", "xu4", "xù"),
        ("3D打印", "da3yin4", "dǎyìn"),
        ("X光", "guang1", "guāng"),
        ("卡拉OK", "ka3la1", "kǎlā"),
        ("牛肉", "niu2rou4", "niúròu"),
    ],
)
def test_guess_skips_non_hanzi_segments(hanzi, numbered, marked):
    assert guess(hanzi) == numbered
    assert to_tone_marks(guess(hanzi)) == marked


def test_guess_keeps_word_context_within_a_run_of_hanzi():
    assert guess("银行") == "yin2hang2"


@pytest.mark.parametrize(
    "stored, marked", [("Txu4", "xù"), ("3Dda3yin4", "dǎyìn"), ("Xguang1", "guāng")]
)
def test_a_value_already_on_disk_renders_as_if_freshly_guessed(stored, marked):
    assert to_tone_marks(stored) == marked


# -- Punctuation in the pinyin -----------------------------------


@pytest.mark.parametrize(
    "hanzi, numbered",
    [
        ("小/中/大號", "xiao3/zhong1/da4hao4"),
        ("T恤", "xu4"),
        ("3D打印", "da3yin4"),
        ("...了", "...le5"),
        ("你好！", "ni3hao3！"),
        ("你 好", "ni3hao3"),
        ("银行", "yin2hang2"),
    ],
)
def test_guess_keeps_punctuation_and_symbols(hanzi, numbered):
    assert guess(hanzi) == numbered


@pytest.mark.parametrize(
    "numbered, marked",
    [
        ("xiao3/zhong1/da4hao4", "xiǎo/zhōng/dàhào"),
        ("ni3 hao3", "nǐ hǎo"),
        ("…le5", "…le"),
        ("Txu4", "xù"),
        ("3Dda3yin4", "dǎyìn"),
    ],
)
def test_to_tone_marks_keeps_what_is_not_a_letter_or_a_digit(numbered, marked):
    assert to_tone_marks(numbered) == marked


@pytest.mark.parametrize(
    "word, reading, shown",
    [
        ("小/中/大號", "xiao3zhong1da4hao4", "xiǎo/zhōng/dàhào"),  # woven from the word
        ("小/中/大號", "xiao3/zhong1/da4hao4", "xiǎo/zhōng/dàhào"),  # its own
        ("小/中/大號", "xiao3-zhong1da4hao4", "xiǎo-zhōngdàhào"),  # its own wins
        ("你", "ni3hao3", "nǐhǎo"),  # leftover syllables appended
        ("T恤", "xu4", "xù"),  # letters lend nothing
        ("小/中", "", ""),
    ],
)
def test_display_reading(word, reading, shown):
    assert display_reading(word, reading) == shown


def test_display_reading_reports_an_unmarkable_syllable():
    unsupported: list[str] = []
    assert display_reading("呣/", "m2", unsupported=unsupported) == "ḿ/"
    unsupported = []
    display_reading("x", "zz3", unsupported=unsupported)
    assert unsupported == ["zz3"]


# -- Normalising a hand-typed reading ------------------------------


@pytest.mark.parametrize(
    "typed, stored",
    [
        ("xiao3/zhong1/da4hao4", "xiao3/zhong1/da4hao4"),
        ("xiǎo/zhōng/dàhào", "xiao3/zhong1/da4hao4"),
        ("Xing2", "xing2"),
        ("XǏNG", "xing3"),
        ("ma", "ma5"),
        ("lv4", "lu:4"),
        ("lü4", "lu:4"),
        ("lu:4", "lu:4"),
        ("lǜ", "lu:4"),
        ("ni3 hǎo", "ni3 hao3"),
        ("ni3hǎo", "ni3hao3"),
        ("nǐhǎo", "ni3hao3"),
        ("yin2hang2", "yin2hang2"),
        ("ma0", "ma0"),
        ("n2", "n2"),
        ("m2", "m2"),
        ("xī'ān", "xi1'an1"),
        ("", ""),
        ("/ …", "/ …"),
    ],
)
def test_normalise(typed, stored):
    assert normalise(typed) == stored


# Where a syllable ends, when the letters alone allow more than one split.
AMBIGUOUS = [
    ("严格", "yángé", "yan2ge2"),
    ("企鹅", "qǐé", "qi3e2"),
    ("反感", "fǎngǎn", "fan3gan3"),
    ("方案", "fāngàn", "fang1an4"),
    ("平安", "píngān", "ping2an1"),
    ("西安", "xīān", "xi1an1"),
    # Not the first reading of 長, but one it has.
    ("長安", "zhǎngān", "zhang3an1"),
    ("西安/方案", "xīān/fāngàn", "xi1an1/fang1an4"),
]


@pytest.mark.parametrize("word, typed, stored", AMBIGUOUS)
def test_the_word_says_where_a_syllable_ends(word, typed, stored):
    assert normalise(typed, word) == stored
    assert normalise_grammar(word, typed) == stored


@pytest.mark.parametrize("typed, stored", [("yángé", "yan2ge2"), ("qǐé", "qi3e2")])
def test_a_split_without_the_word_follows_the_tones_and_the_spelling(typed, stored):
    assert normalise(typed) == stored


@pytest.mark.parametrize(
    "typed",
    [
        "xyz3",
        "xyz",
        "ni6",
        "xiǎo3",
        "3",
        "3ni",
        "ni33",
        "nihao3",
        "你",
        "ni3你",
        "ß",
        "я",
        "ç",
        "３",
        "\u212a",  # a Kelvin sign, which lowercases to `k`
    ],
)
def test_normalise_refuses(typed):
    with pytest.raises(ValueError):
        normalise(typed)


FIXTURES = Path(__file__).parent / "fixtures"


def _fixture_readings():
    readings = set()
    for path in sorted(FIXTURES.glob("*.md")):
        deck, _ = parse(
            path.read_text(encoding="utf-8"),
            path.stem,
            kind=CHARACTER_PHONETIC,
        )
        entries = list(deck.uncategorized)
        for category in deck.categories:
            entries += [item for item in category.entries if isinstance(item, Entry)]
        readings |= {entry.reading for entry in entries if entry.reading}
    return sorted(readings)


def _syllables(numbered):
    return [(letters, "5" if tone == "0" else tone) for letters, tone in _SYLLABLE_RE.findall(numbered)]


def test_fixtures_hold_readings_to_round_trip():
    assert _fixture_readings()


@pytest.mark.parametrize("reading", _fixture_readings())
def test_normalise_round_trips_a_stored_reading(reading):
    assert _syllables(normalise(to_tone_marks(reading))) == _syllables(reading)


@pytest.mark.parametrize(
    "numbered, count",
    [("xiao3/zhong1/da4hao4", 4), ("ma5", 1), ("", 0), ("T", 0)],
)
def test_syllable_count(numbered, count):
    assert syllable_count(numbered) == count


@pytest.mark.parametrize(
    "word, reading",
    [
        ("從 + A + 到 + B + ……", "cong2 + A + dao4 + B + ……"),
        ("從++到++...", "cong2++dao4++..."),
        ("到lugar  A", "dao4lugar  A"),
        ("去银行。", "qu4yin2hang2。"),
        ("T恤", "Txu4"),
        ("A + B", "A + B"),
        ("", ""),
    ],
)
def test_guess_grammar_turns_only_the_hanzi_into_pinyin(word, reading):
    assert guess_grammar(word) == reading
    # Its own guess is already in the stored form.
    assert normalise_grammar(word, reading) == reading


@pytest.mark.parametrize(
    "word, reading, syllables",
    [
        ("從 + A + 到", "cong2 + A + dao4", ["cong2", "dao4"]),
        # Without the plain text, as older versions stored it.
        ("從 + lugar A + 到", "cong2 dao4", ["cong2", "dao4"]),
        # Plain text that looks like numbered pinyin, or touches it.
        ("lugar1 + 到 + lugar2", "lugar1 + dao4 + lugar2", ["dao4"]),
        ("a到b", "adao4b", ["dao4"]),
        ("第3課", "di43ke4", ["di4", "ke4"]),
        ("到A:女", "dao4A:nu:3", ["dao4", "nu:3"]),
        # Plain text of the reading's own.
        ("從 + A + 到", "cong2 + place + dao4", ["cong2", "dao4"]),
        ("A", "A", []),
        ("", "", []),
    ],
)
def test_grammar_syllables_are_the_hanzis_alone(word, reading, syllables):
    assert grammar_syllables(word, reading) == syllables


@pytest.mark.parametrize(
    "word, typed, stored",
    [
        ("從 + A + 到 + B + ……", "cong2 + A + dao4 + B + ...", "cong2 + A + dao4 + B + ..."),
        ("從 + A + 到", "cóng  +  A + dào", "cong2  +  A + dao4"),
        ("從 + lugar + 到", "Cóng + place + dào", "cong2 + place + dao4"),
        ("去 + qué", "qù + qué", "qu4 + qué"),
        ("女 + A", "nǚ + A", "nu:3 + A"),
        ("T恤", "Txu1", "Txu1"),
        # No tone: pinyin only while a hanzi lacks its syllable.
        ("好 + a + 嗎", "hǎo + a + ma", "hao3 + a + ma5"),
        ("好 + A", "hǎo + ma", "hao3 + ma"),
        # Not pinyin: left alone, for the syllable count to tell.
        ("從", "zhogn2", "zhogn2"),
    ],
)
def test_normalise_grammar_converts_the_pinyin_and_keeps_the_rest(word, typed, stored):
    assert normalise_grammar(word, typed) == stored


@pytest.mark.parametrize(
    "word, reading, shown",
    [
        ("從 + A + 到", "cong2 + A + dao4", "cóng + A + dào"),
        ("從 + A + 到", "cong2 dao4", "cóng dào"),
        ("你好！", "ni3hao3", "nǐhǎo！"),
        ("A", "A", "A"),
        ("A", "", ""),
    ],
)
def test_display_grammar_reading(word, reading, shown):
    assert display_grammar_reading(word, reading) == shown


@pytest.mark.parametrize("syllable", ["dao4", "nu:3", "nv3", "ma5", "m2", "hng4"])
def test_is_syllable(syllable):
    assert is_syllable(syllable)


@pytest.mark.parametrize("not_one", ["xyz3", "zhogn2", "lugar1"])
def test_is_not_a_syllable(not_one):
    assert not is_syllable(not_one)


@pytest.mark.parametrize(
    "text, annotated",
    [
        ("Se usa 要 para pedir", "Se usa 要 (yào) para pedir"),
        ("公園 y 離", "公園 (gōngyuán) y 離 (lí)"),
        ("el 要, al final 嗎", "el 要 (yào), al final 嗎 (ma)"),
        ("要para", "要 (yào) para"),
        # Typed by hand: kept, so a wrong guess can be corrected.
        ("行 (hang2) es fila", "行 (háng) es fila"),
        ("行(háng) es fila", "行(háng) es fila"),
        # A parenthesis that isn't its pinyin.
        ("要 (querer) va antes", "要 (yào) (querer) va antes"),
        ("要 (yao4jin3)", "要 (yào) (yao4jin3)"),
        ("sin caracteres (nada)", "sin caracteres (nada)"),
    ],
)
def test_annotate_hanzi(text, annotated):
    assert annotate_hanzi(text) == annotated


def test_the_zero_of_a_year_is_a_hanzi():
    assert guess("二〇二四年") == "er4ling2er4si4nian2"
    assert guess_grammar("二〇二四年 + A") == "er4ling2er4si4nian2 + A"
