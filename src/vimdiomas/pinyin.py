"""Pure conversion between numbered and tone-marked pinyin, plus hanzi -> pinyin guessing.

Numbered pinyin looks like "ni3hao3" (tone digits 1-4, with 5 or 0 for neutral).
Tone-marked pinyin looks like "nǐhǎo". `v` and `u:` are both accepted as `ü` on
input; `u:` is the canonical spelling produced on output.

`pypinyin` is imported by the functions that use it, never at the top: reading
its dictionaries takes longer than everything else the app loads to open.
"""

import re
import unicodedata
from functools import lru_cache

# Tone-marked vowel forms, indexed [tone1, tone2, tone3, tone4] for each bare vowel.
_TONE_MARKS = {
    "a": "āáǎà",
    "e": "ēéěè",
    "i": "īíǐì",
    "o": "ōóǒò",
    "u": "ūúǔù",
    "ü": "ǖǘǚǜ",
}

# toned character -> (bare vowel, tone digit 1-4)
_CHAR_TO_TONE = {
    mark: (base, str(i + 1))
    for base, marks in _TONE_MARKS.items()
    for i, mark in enumerate(marks)
}

# Lowercase only: a stored value like "Txu4" — written by
# `guess()` before it dropped non-hanzi segments — renders as "xù", exactly as
# a freshly guessed one, rather than as "Txù".
_SYLLABLE_RE = re.compile(r"([a-zü:]+)([0-5])")

# What pypinyin produces with no vowel (嗯 n2, 呣 m2, 噷 hm5, 哼 hng4), and
# the letter that carries the tone: the `n` of ng/hng, the `m` of hm.
_SYLLABIC_CONSONANTS = {"n": 0, "m": 0, "ng": 0, "hm": 1, "hng": 1}

# Combining marks for tones 1-4. Unicode has precomposed ń ň ǹ and ḿ but no
# m̄, m̌, m̀, so a syllabic consonant is marked with these and NFC-normalised:
# the precomposed glyph wherever one exists, the combining form otherwise.
_COMBINING = {"1": "\u0304", "2": "\u0301", "3": "\u030c", "4": "\u0300"}

# CJK Unified Ideographs (common), Extension A and 〇, the zero of 二〇二四,
# which Unicode files under punctuation: what counts as hanzi both
# for `guess()` (which syllables it emits) and for the grammar renderer's
# pairing (which characters get one) — one definition for both.
_HANZI_RANGES = ((0x4E00, 0x9FFF), (0x3400, 0x4DBF), (0x3007, 0x3007))


_HANZI_RUN_RE = re.compile(
    "[" + "".join(f"{chr(low)}-{chr(high)}" for low, high in _HANZI_RANGES) + "]+"
)


def is_hanzi(ch: str) -> bool:
    codepoint = ord(ch)
    return any(low <= codepoint <= high for low, high in _HANZI_RANGES)


def _mark_vowel_index(letters: str) -> int | None:
    if "a" in letters:
        return letters.index("a")
    if "e" in letters:
        return letters.index("e")
    if "ou" in letters:
        return letters.index("ou")
    for i in range(len(letters) - 1, -1, -1):
        if letters[i] in "iouü":
            return i
    return _SYLLABIC_CONSONANTS.get(letters)


def to_tone_mark_syllables(numbered: str, *, unsupported: list[str] | None = None) -> list[str]:
    """Numbered pinyin ("ni3hao3") to a list of tone-marked syllables
    (["nǐ", "hǎo"]) — the per-syllable half of `to_tone_marks`.

    Never raises: a syllable with nothing to carry its tone
    comes out as its bare letters, and — when `unsupported` is given — its
    numbered form is appended there so a caller can report it."""
    out = []
    for letters, digit in _SYLLABLE_RE.findall(numbered):
        letters = letters.replace("u:", "ü").replace("v", "ü")
        if digit in ("0", "5"):
            out.append(letters)
            continue
        i = _mark_vowel_index(letters)
        if i is None:
            out.append(letters)
            if unsupported is not None:
                unsupported.append(letters + digit)
        elif letters[i] in _TONE_MARKS:
            toned_char = _TONE_MARKS[letters[i]][int(digit) - 1]
            out.append(letters[:i] + toned_char + letters[i + 1 :])
        else:
            marked = letters[: i + 1] + _COMBINING[digit] + letters[i + 1 :]
            out.append(unicodedata.normalize("NFC", marked))
    return out


def _is_punctuation(ch: str) -> bool:
    """What a word lends its pinyin: punctuation and symbols,
    Unicode categories P* and S* — `/`, `…`, `（`, `~`."""
    return unicodedata.category(ch)[0] in "PS"


def _kept_between_syllables(text: str) -> str:
    """What a reading prints between its syllables: anything
    but a letter or a digit. A stray letter (`Txu4`, from older versions) is
    still dropped."""
    return "".join(ch for ch in text if not ch.isalnum())


def to_tone_marks(numbered: str, *, unsupported: list[str] | None = None) -> str:
    """Numbered pinyin ("ni3hao3") to tone-marked pinyin ("nǐhǎo"). The
    punctuation, symbols and spaces between syllables are kept in place:
    "xiao3/zhong1" is "xiǎo/zhōng"."""
    out = []
    position = 0
    for match in _SYLLABLE_RE.finditer(numbered):
        out.append(_kept_between_syllables(numbered[position : match.start()]))
        out.extend(to_tone_mark_syllables(match.group(), unsupported=unsupported))
        position = match.end()
    out.append(_kept_between_syllables(numbered[position:]))
    return "".join(out)


def display_reading(word: str, reading: str, *, unsupported: list[str] | None = None) -> str:
    """The tone-marked reading a vocabulary entry prints.

    A reading with punctuation of its own is printed as it is. One without
    takes the word's: walking the word, a hanzi takes the next syllable and
    a punctuation mark or symbol is itself, so an entry stored before M5
    (小/中/大號, `xiao3zhong1da4hao4`) prints `xiǎo/zhōng/dàhào`. Syllables
    left over once the word ends are appended."""
    if not reading:
        return ""
    if _kept_between_syllables(_SYLLABLE_RE.sub("", reading)):
        return to_tone_marks(reading, unsupported=unsupported)
    syllables = iter(to_tone_mark_syllables(reading, unsupported=unsupported))
    out = []
    for ch in word:
        if is_hanzi(ch):
            out.append(next(syllables, ""))
        elif _is_punctuation(ch):
            out.append(ch)
    out.extend(syllables)
    return "".join(out)


@lru_cache(maxsize=1)
def _valid_syllables() -> frozenset[str]:
    from pypinyin import pinyin_dict

    syllables = set()
    for readings in pinyin_dict.pinyin_dict.values():
        for reading in readings.split(","):
            syllables.add(_strip_tones(reading)[0])
    return frozenset(syllables)


def _strip_tones(marked: str) -> tuple[str, list[str | None]]:
    """Bare letters (ü kept as ü) plus a parallel per-character tone list."""
    bare_chars = []
    tones: list[str | None] = []
    for ch in marked:
        if ch in _CHAR_TO_TONE:
            base, tone = _CHAR_TO_TONE[ch]
            bare_chars.append(base)
            tones.append(tone)
        else:
            bare_chars.append(ch)
            tones.append(None)
    return "".join(bare_chars), tones


@lru_cache(maxsize=None)
def _readings(hanzi: str) -> frozenset[str]:
    """Every syllable `hanzi` can be read as, without its tone."""
    from pypinyin import pinyin_dict

    readings = pinyin_dict.pinyin_dict.get(ord(hanzi), "")
    return frozenset(_strip_tones(reading)[0] for reading in readings.split(",") if reading)


def _segment(bare: str, tones: list[str | None], hanzi: str) -> list[str]:
    """Split toneless pinyin into syllables, none with more than one tone.

    Where several splits are left, the one `hanzi` reads as in the most
    places: the app writes no apostrophes, so "fangan" is fang-an for 方案 but
    fan-gan for 反感. After that, as pinyin is spelt: a syllable that starts
    with a vowel inside a word would have had an apostrophe. And after that,
    the longest syllables first."""
    valid = _valid_syllables()
    n = len(bare)

    # The best split from `i` on, where syllable number `count` starts: how
    # many of its syllables the hanzi have, how many start with a vowel
    # (negated: fewer is better), and the syllables.
    @lru_cache(maxsize=None)
    def rec(i: int, count: int) -> tuple[int, int, list[str]] | None:
        if i == n:
            return 0, 0, []
        best = None
        for j in range(min(n, i + 6), i, -1):
            piece = bare[i:j]
            if piece not in valid or sum(tone is not None for tone in tones[i:j]) > 1:
                continue
            rest = rec(j, count + 1)
            if rest is None:
                continue
            read = count < len(hanzi) and piece in _readings(hanzi[count])
            split = (rest[0] + read, rest[1] - (i > 0 and piece[0] in "aeo"), [piece] + rest[2])
            if best is None or split[:2] > best[:2]:
                best = split
        return best

    result = rec(0, 0)
    if result is None:
        raise ValueError(f"cannot segment pinyin: {bare!r}")
    return result[2]


def from_tone_marks(marked: str, hanzi: str = "") -> str:
    """Tone-marked pinyin ("nǐhǎo") to numbered pinyin ("ni3hao3"). `hanzi`,
    when known, is what it is the reading of, one hanzi per syllable."""
    bare, tones = _strip_tones(marked)
    syllables = _segment(bare, tones, hanzi)

    out = []
    pos = 0
    for syllable in syllables:
        syllable_tones = tones[pos : pos + len(syllable)]
        pos += len(syllable)
        tone = next((t for t in syllable_tones if t is not None), "5")
        out.append(syllable.replace("ü", "u:") + tone)
    return "".join(out)


_TONED_VOWELS = "".join(_CHAR_TO_TONE)

# A run of pinyin characters in a hand-typed reading: ASCII
# only for the letters and digits, so `ß`, `３` or a Kelvin sign is not one.
_PINYIN_RUN_RE = re.compile(
    f"(?:[a-zA-Z0-9üÜ{_TONED_VOWELS}{_TONED_VOWELS.upper()}]|(?<=[uU]):)+"
)

# One step through a lowercased run: the letters up to a digit, and the digit.
_RUN_STEP_RE = re.compile(r"([^0-9]*)([0-9]?)")


def _is_known(bare: str) -> bool:
    # `m` is what `guess` gives 呣, but pypinyin's set only holds it
    # tone-marked, as `ḿ`.
    return bare in _valid_syllables() or bare in _SYLLABIC_CONSONANTS


def is_syllable(numbered: str) -> bool:
    """Whether a numbered syllable exists in Mandarin: `dao4`, not `xyz3`."""
    return _is_known(numbered[:-1].replace("u:", "ü").replace("v", "ü"))


def _normalise_run(run: str, hanzi: str = "") -> str:
    """One lowercased run; `hanzi` is the word's from the run's first on."""
    out = []
    position = 0
    while position < len(run):
        step = _RUN_STEP_RE.match(run, position)
        letters, digit = step.groups()
        position = step.end()
        if not digit:
            out.append(from_tone_marks(letters, hanzi[len(out) :]))
            continue
        bare = letters.replace("u:", "ü").replace("v", "ü")
        if digit not in "012345" or not _is_known(bare):
            raise ValueError(f"not a numbered syllable: {letters + digit!r}")
        out.append(bare.replace("ü", "u:") + digit)
    return "".join(out)


def normalise(text: str, word: str = "") -> str:
    """A hand-typed reading to the stored numbered form:
    "xiǎo/zhōng/dàhào" is "xiao3/zhong1/da4hao4", and "ma" is "ma5". The
    `word` it reads, when given, says where an ambiguous syllable ends.

    Punctuation, symbols and spaces between the syllables are kept as typed.
    Raises `ValueError` for anything that cannot be read as pinyin."""
    out = []
    position = 0
    hanzi = "".join(filter(is_hanzi, word))
    for run in _PINYIN_RUN_RE.finditer(text):
        out.append(_checked_between_runs(text[position : run.start()]))
        out.append(_normalise_run(run.group().lower(), hanzi[syllable_count("".join(out)) :]))
        position = run.end()
    out.append(_checked_between_runs(text[position:]))
    return "".join(out)


def _checked_between_runs(text: str) -> str:
    for ch in text:
        if unicodedata.category(ch)[0] not in "PSZ":
            raise ValueError(f"not pinyin: {ch!r}")
    return text


def syllable_count(numbered: str) -> int:
    """How many numbered syllables a stored reading holds."""
    return len(_SYLLABLE_RE.findall(numbered))


def load_dictionaries() -> None:
    """Import `pypinyin` ahead of the first guess. Safe in a thread: a guess
    made meanwhile waits for the same import."""
    import pypinyin  # noqa: F401


def _guess_run(run: str) -> str:
    """The numbered pinyin of a run of consecutive hanzi, read as a whole."""
    from pypinyin import Style, pinyin

    groups = pinyin(run, style=Style.TONE3, neutral_tone_with_five=True)
    return "".join(group[0] for group in groups)


def guess(hanzi: str) -> str:
    """Hanzi to numbered pinyin via pypinyin, e.g. guess("牛肉") -> "niu2rou4".

    Only hanzi contribute syllables: guess("T恤") is
    "xu4", not "Txu4". Each run of consecutive hanzi goes to pypinyin whole,
    so a word's reading still comes from its context (银行 is yin2hang2).
    Punctuation and symbols are kept in place:
    guess("小/中/大號") is "xiao3/zhong1/da4hao4"."""
    out = []
    position = 0
    for run in _HANZI_RUN_RE.finditer(hanzi):
        out.extend(filter(_is_punctuation, hanzi[position : run.start()]))
        out.append(_guess_run(run.group()))
        position = run.end()
    out.extend(filter(_is_punctuation, hanzi[position:]))
    return "".join(out)


# -- grammar ---------------------------------------------------------------
#
# A grammar word mixes hanzi with placeholders and plain text (從 + A + 到), and
# its reading mirrors it: the hanzi as numbered syllables, the rest verbatim.


def guess_grammar(word: str) -> str:
    """A grammar word with its hanzi turned into numbered pinyin and every
    other character, spaces included, as it is:
    guess_grammar("從 + A + 到") is "cong2 + A + dao4"."""
    return _HANZI_RUN_RE.sub(lambda run: _guess_run(run.group()), word)


# A run of letters and digits in a hand-typed grammar reading. The `:` is the
# one of `u:`, so only before the rest of its syllable.
_GRAMMAR_RUN_RE = re.compile(r"(?:[^\W_]|[\u0300-\u036f]|(?<=[uU]):(?=[^\W_]))+")


def _word_units(word: str) -> list[str]:
    """A grammar word's hanzi, one by one, and its runs of other letters and
    digits. Spaces, punctuation and symbols are left out."""
    units = []
    for run in _GRAMMAR_RUN_RE.findall(word):
        position = 0
        for hanzi in _HANZI_RUN_RE.finditer(run):
            units += [run[position : hanzi.start()], *hanzi.group()]
            position = hanzi.end()
        units.append(run[position:])
    return [unit for unit in units if unit]


def _aligned_syllables(word: str, reading: str) -> list[re.Match] | None:
    """The syllable of each hanzi of `word`, found by walking both together,
    so `lugar1` or the `a` of `adao4` (a到) isn't taken for pinyin. The word's
    plain text may be missing from the reading. `None` if they don't match."""
    syllables = []
    position = 0

    def skip() -> int:
        run = _GRAMMAR_RUN_RE.search(reading, position)
        return run.start() if run else len(reading)

    for unit in _word_units(word):
        position = skip()
        if not is_hanzi(unit[0]):
            if reading.startswith(unit, position):
                position += len(unit)
            continue
        syllable = _SYLLABLE_RE.match(reading, position)
        if syllable is None:
            return None
        syllables.append(syllable)
        position = syllable.end()
    return syllables if skip() == len(reading) else None


def _grammar_matches(word: str, reading: str) -> list[re.Match]:
    aligned = _aligned_syllables(word, reading)
    return list(_SYLLABLE_RE.finditer(reading)) if aligned is None else aligned


def grammar_syllables(word: str, reading: str) -> list[str]:
    """The numbered syllables of a stored grammar reading, one per hanzi of
    `word`, without the plain text around them. A reading that doesn't follow
    its word gives whatever looks like a numbered syllable."""
    return [match.group() for match in _grammar_matches(word, reading)]


def display_grammar_reading(word: str, reading: str) -> str:
    """A grammar entry's reading on one line, tone-marked, with its plain text
    in place: "cong2 + A + dao4" is "cóng + A + dào". One with no plain text
    of its own is shown as a vocabulary reading is."""
    out = []
    kept = []
    position = 0
    for match in _grammar_matches(word, reading):
        kept.append(reading[position : match.start()])
        out += [kept[-1], *to_tone_mark_syllables(match.group())]
        position = match.end()
    kept.append(reading[position:])
    if not any(ch.isalnum() for ch in "".join(kept)):
        return display_reading(word, reading)
    return "".join(out) + kept[-1]


def _is_toned(run: str) -> bool:
    return any(ch in _CHAR_TO_TONE or ch in "012345" for ch in run)


def normalise_grammar(word: str, reading: str) -> str:
    """A hand-typed grammar reading to the stored form. Pinyin becomes
    numbered; anything else stays as typed, and nothing is refused.

    The word's own plain text is never pinyin. Of the rest, a run with a tone
    is; one with none (`ma`, but also `lugar`) only counts as neutral-tone
    pinyin when the word has hanzi still missing a syllable."""
    if _aligned_syllables(word, reading) is not None:
        return reading
    hanzi = "".join(filter(is_hanzi, word))

    def convert(with_neutral: bool) -> str:
        syllables = 0
        plain = [unit for unit in _word_units(word) if not is_hanzi(unit[0])]

        def convert_run(match: re.Match) -> str:
            nonlocal syllables
            run = match.group()
            if run in plain:
                plain.remove(run)
                return run
            lowered = unicodedata.normalize("NFC", run.lower())
            if not with_neutral and not _is_toned(lowered):
                return run
            try:
                converted = _normalise_run(lowered, hanzi[syllables:])
            except ValueError:
                return run
            syllables += syllable_count(converted)
            return converted

        return _GRAMMAR_RUN_RE.sub(convert_run, reading)

    converted = convert(with_neutral=False)
    if len(grammar_syllables(word, converted)) < len(hanzi):
        converted = convert(with_neutral=True)
    return converted


# A run of hanzi in prose, and the parenthesis right after it, if any.
_HANZI_IN_PROSE_RE = re.compile(_HANZI_RUN_RE.pattern + r"(?:(\s*[(（])([^()（）]*)([)）]))?")


def annotate_hanzi(text: str, *, unsupported: list[str] | None = None) -> str:
    """Prose with the pinyin of each run of hanzi after it, in parentheses:
    "Se usa 要 para" is "Se usa 要 (yào) para".

    A run that already has its pinyin there keeps it, tone-marked: that is how
    to correct a guess, "行 (hang2)". Any other parenthesis is left alone."""

    def annotate(match: re.Match) -> str:
        opening, inside, closing = match.groups()
        run = _HANZI_RUN_RE.match(match.group()).group()
        rest = match.group()[len(run) :]
        if inside is not None:
            try:
                typed = normalise(inside, run)
            except ValueError:
                typed = ""
            if syllable_count(typed) == len(run):
                return run + opening + to_tone_marks(typed, unsupported=unsupported) + closing
        pinyin = f" ({to_tone_marks(_guess_run(run), unsupported=unsupported)})"
        # A letter typed right against the hanzi would touch the parenthesis.
        following = rest or text[match.end() : match.end() + 1]
        return run + pinyin + (" " if following[:1].isalnum() else "") + rest

    return _HANZI_IN_PROSE_RE.sub(annotate, text)
