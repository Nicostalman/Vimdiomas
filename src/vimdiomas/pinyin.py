"""Pure conversion between numbered and tone-marked pinyin, plus hanzi -> pinyin guessing.

Numbered pinyin looks like "ni3hao3" (tone digits 1-4, with 5 or 0 for neutral).
Tone-marked pinyin looks like "nǐhǎo". `v` and `u:` are both accepted as `ü` on
input; `u:` is the canonical spelling produced on output.
"""

import re
import unicodedata
from functools import lru_cache

from pypinyin import Style, pinyin as _pypinyin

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

# CJK Unified Ideographs (common) and Extension A: what counts as hanzi both
# for `guess()` (which syllables it emits) and for the grammar renderer's
# pairing (which characters get one) — one definition for both.
_HANZI_RANGES = ((0x4E00, 0x9FFF), (0x3400, 0x4DBF))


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


def _segment(bare: str) -> list[str]:
    valid = _valid_syllables()
    n = len(bare)

    @lru_cache(maxsize=None)
    def rec(i: int) -> list[str] | None:
        if i == n:
            return []
        for j in range(min(n, i + 6), i, -1):
            piece = bare[i:j]
            if piece in valid:
                rest = rec(j)
                if rest is not None:
                    return [piece] + rest
        return None

    result = rec(0)
    if result is None:
        raise ValueError(f"cannot segment pinyin: {bare!r}")
    return result


def from_tone_marks(marked: str) -> str:
    """Tone-marked pinyin ("nǐhǎo") to numbered pinyin ("ni3hao3")."""
    bare, tones = _strip_tones(marked)
    syllables = _segment(bare)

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


def _normalise_run(run: str) -> str:
    out = []
    position = 0
    while position < len(run):
        step = _RUN_STEP_RE.match(run, position)
        letters, digit = step.groups()
        position = step.end()
        if not digit:
            out.append(from_tone_marks(letters))
            continue
        bare = letters.replace("u:", "ü").replace("v", "ü")
        # `m` is what `guess` gives 呣, but pypinyin's set only holds it
        # tone-marked, as `ḿ`.
        known = bare in _valid_syllables() or bare in _SYLLABIC_CONSONANTS
        if digit not in "012345" or not known:
            raise ValueError(f"not a numbered syllable: {letters + digit!r}")
        out.append(bare.replace("ü", "u:") + digit)
    return "".join(out)


def normalise(text: str) -> str:
    """A hand-typed reading to the stored numbered form:
    "xiǎo/zhōng/dàhào" is "xiao3/zhong1/da4hao4", and "ma" is "ma5".

    Punctuation, symbols and spaces between the syllables are kept as typed.
    Raises `ValueError` for anything that cannot be read as pinyin."""
    out = []
    position = 0
    for run in _PINYIN_RUN_RE.finditer(text):
        out.append(_checked_between_runs(text[position : run.start()]))
        out.append(_normalise_run(run.group().lower()))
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


def _guess_run(run: str) -> str:
    """The numbered pinyin of a run of consecutive hanzi, read as a whole."""
    groups = _pypinyin(run, style=Style.TONE3, neutral_tone_with_five=True)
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


def guess_structure(structure: str) -> str:
    """The reading of a grammar structure, a pattern with hanzi between
    placeholders: guess_structure("從 + lugar A + 到") is "cong2 dao4".

    As in `guess`, only hanzi contribute syllables, but nothing else is kept:
    the `+` and the placeholders would only get in the way of editing it. A
    space separates one run of hanzi from the next."""
    return " ".join(_guess_run(run.group()) for run in _HANZI_RUN_RE.finditer(structure))
