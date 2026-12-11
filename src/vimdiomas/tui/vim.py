"""Vim's normal mode over a plain string, with no widget in sight.

`NormalMode.press` takes a key, the text and the cursor (an index into the
text) and gives back a `Step`: where the cursor goes, what to replace, whether
insert mode starts. `panels.ExplanationField` applies it to the real text box.

The basics only: motions, counts, the `d`/`c`/`y` operators, `iw`/`aw`, one
register, undo. No `:` commands, macros, marks, search or visual mode.
"""

from dataclasses import dataclass
from typing import Literal

from vimdiomas.pinyin import is_hanzi

Command = Literal["up", "down", "undo", "redo"]

# Keys that are an operator and a motion in one.
_SHORTHANDS = {
    "x": ("d", "l"),
    "X": ("d", "h"),
    "D": ("d", "$"),
    "s": ("c", "l"),
    "S": ("c", "c"),
    "C": ("c", "$"),
    "Y": ("y", "y"),
}

# The non-printing keys that stand for a normal mode one.
_ALIASES = {
    "left": "h",
    "backspace": "h",
    "right": "l",
    " ": "l",
    "up": "k",
    "down": "j",
    "home": "0",
    "end": "$",
    "delete": "x",
}

# Every non-printing key `press` has a meaning for.
SPECIAL_KEYS = {key for key in _ALIASES if len(key) > 1} | {"enter", "ctrl+r"}


@dataclass(frozen=True)
class Step:
    """What one key does. `cursor` is an index into the text as it is after
    `edit`, a `(start, end, replacement)`. A `command` is the widget's to carry
    out, `count` times: undo and redo need its history, and up and down its
    wrapped lines, since a long paragraph is one line of text."""

    cursor: int
    edit: tuple[int, int, str] | None = None
    insert: bool = False
    command: Command | None = None
    count: int = 1


def line_start(text: str, index: int) -> int:
    return text.rfind("\n", 0, index) + 1


def line_end(text: str, index: int) -> int:
    """The index of the line break that ends `index`'s line."""
    end = text.find("\n", index)
    return len(text) if end == -1 else end


def first_nonblank(text: str, index: int) -> int:
    start, end = line_start(text, index), line_end(text, index)
    line = text[start:end]
    return resting(text, start + len(line) - len(line.lstrip()))


def resting(text: str, index: int) -> int:
    """`index` moved to where a normal mode cursor can be: on a character,
    never past a line's last one, except on an empty line."""
    index = max(0, min(index, len(text)))
    return min(index, max(line_start(text, index), line_end(text, index) - 1))


def _char_class(ch: str, big: bool) -> int:
    """Characters of one class, in a row, are a word. A run of hanzi is a
    word of its own, as in vim; for `W`, `B` and `E` (`big`) anything between
    two spaces is."""
    if ch.isspace():
        return 0
    if big:
        return 1
    if is_hanzi(ch):
        return 2
    return 3 if ch.isalnum() or ch == "_" else 4


def _is_empty_line(text: str, index: int) -> bool:
    return line_start(text, index) == line_end(text, index)


def _run_end(text: str, index: int, big: bool) -> int:
    """The last index of the word `index` is on."""
    kind = _char_class(text[index], big)
    while index + 1 < len(text) and _char_class(text[index + 1], big) == kind:
        index += 1
    return index


def next_word(text: str, index: int, big: bool = False) -> int:
    """`w`. An empty line counts as a word."""
    if index >= len(text):
        return len(text)
    if _char_class(text[index], big):
        index = _run_end(text, index, big) + 1
    elif _is_empty_line(text, index):
        index += 1
    while index < len(text) and text[index].isspace() and not _is_empty_line(text, index):
        index += 1
    return index


def word_end(text: str, index: int, big: bool = False) -> int:
    """`e`."""
    target = index + 1
    while target < len(text) and text[target].isspace():
        target += 1
    return _run_end(text, target, big) if target < len(text) else index


def previous_word(text: str, index: int, big: bool = False) -> int:
    """`b`. An empty line counts as a word."""
    index -= 1
    while index > 0 and text[index].isspace() and not _is_empty_line(text, index):
        index -= 1
    if index <= 0:
        return 0
    kind = _char_class(text[index], big)
    while kind and index > 0 and _char_class(text[index - 1], big) == kind:
        index -= 1
    return index


_WORD_MOTIONS = {"w": next_word, "e": word_end, "b": previous_word}


class NormalMode:
    """The keys typed so far of a command (`2d` of `2dw`), and the register."""

    def __init__(self) -> None:
        self._register = ""
        self._register_is_lines = False
        self.reset()

    def reset(self) -> None:
        """Drop a half-typed command. The register stays."""
        self._count = ""
        self._operator = ""
        self._operator_count = ""
        self._prefix = ""  # the `g`, `r`, `i` or `a` waiting for its second key

    @property
    def pending(self) -> str:
        """The half-typed command, to show it."""
        return self._operator_count + self._operator + self._count + self._prefix

    def press(self, key: str, text: str, cursor: int) -> Step:
        """`key` is the character typed, or the name of one of
        `SPECIAL_KEYS`. A key with no meaning cancels what was pending."""
        cursor = resting(text, cursor)
        prefix, self._prefix = self._prefix, ""
        if prefix == "r":
            step = self._replace(key, text, cursor)
            self.reset()
            return step

        key = _ALIASES.get(key, key)
        if prefix in ("i", "a"):
            step = self._text_object(prefix, key, text, cursor)
        elif prefix == "g":
            step = self._run(prefix + key, text, cursor)
        elif key in tuple("123456789") or (key == "0" and self._count):
            self._count += key
            return Step(cursor)
        elif (
            key == "g"
            or (key == "r" and not self._operator)
            or (key in ("i", "a") and self._operator)
        ):
            self._prefix = key
            return Step(cursor)
        elif key in ("d", "c", "y") and not self._operator:
            self._operator = key
            self._operator_count, self._count = self._count, ""
            return Step(cursor)
        else:
            step = self._run(key, text, cursor)
        self.reset()
        return step

    # -- one whole command --------------------------------------------------

    def _run(self, key: str, text: str, cursor: int) -> Step:
        count = int(self._operator_count or 1) * int(self._count or 1)
        operator = self._operator
        if not operator and key in _SHORTHANDS:
            operator, key = _SHORTHANDS[key]
        if operator:
            return self._operate(operator, key, count, text, cursor)

        if key in ("j", "k"):
            return Step(cursor, command="down" if key == "j" else "up", count=count)
        if key in ("u", "ctrl+r"):
            return Step(cursor, command="undo" if key == "u" else "redo", count=count)
        if key in ("p", "P"):
            return self._put(key, count, text, cursor)
        if key == "J":
            return self._join(count, text, cursor)

        start, end = line_start(text, cursor), line_end(text, cursor)
        if key == "i":
            return Step(cursor, insert=True)
        if key == "a":
            return Step(min(cursor + 1, end), insert=True)
        if key == "I":
            line = text[start:end]
            return Step(start + len(line) - len(line.lstrip()), insert=True)
        if key == "A":
            return Step(end, insert=True)
        if key == "o":
            return Step(end + 1, edit=(end, end, "\n"), insert=True)
        if key == "O":
            return Step(start, edit=(start, start, "\n"), insert=True)

        target = self._charwise_target(key, count, text, cursor)
        if target is None:
            target = self._line_target(key, count, text, cursor)
            if target is None:
                return Step(cursor)
            target = first_nonblank(text, target)
        return Step(resting(text, target))

    def _charwise_target(self, key: str, count: int, text: str, cursor: int) -> int | None:
        start, end = line_start(text, cursor), line_end(text, cursor)
        if key == "h":
            return max(start, cursor - count)
        if key == "l":
            return min(end, cursor + count)
        if key == "0":
            return start
        if key == "^":
            return first_nonblank(text, cursor)
        if key == "$":
            return end
        motion = _WORD_MOTIONS.get(key.lower())
        if motion is None:
            return None
        for _ in range(count):
            cursor = motion(text, cursor, key.isupper())
        return cursor

    def _line_target(self, key: str, count: int, text: str, cursor: int) -> int | None:
        """Where a motion over whole lines lands, as any index in the line it
        reaches: `None` for a key that isn't one, or a line that isn't there."""
        if key in ("gg", "G"):
            if not self._count and not self._operator_count:
                return 0 if key == "gg" else len(text)
            cursor, count, key = 0, min(count - 1, text.count("\n")), "j"
        if key not in ("j", "k", "enter"):
            return None
        for _ in range(count):
            if key == "k":
                cursor = line_start(text, cursor) - 1
            else:
                cursor = line_end(text, cursor) + 1
            if not 0 <= cursor <= len(text):
                return None
        return cursor

    # -- operators ----------------------------------------------------------

    def _operate(self, operator: str, key: str, count: int, text: str, cursor: int) -> Step:
        if key == operator:
            last = cursor
            for _ in range(count - 1):
                last = min(line_end(text, last) + 1, len(text))
            return self._operate_on_lines(operator, text, cursor, cursor, last)

        line = self._line_target(key, count, text, cursor)
        if line is not None:
            return self._operate_on_lines(
                operator, text, cursor, min(cursor, line), max(cursor, line)
            )

        on_a_word = cursor < len(text) and not text[cursor].isspace()
        if operator == "c" and key in ("w", "W") and on_a_word:
            # `cw` stops at the end of the word, not at the start of the next.
            big = key == "W"
            target = _run_end(text, cursor, big)
            for _ in range(count - 1):
                target = word_end(text, target, big)
            return self._operate_on_range(operator, text, cursor, target + 1)

        target = self._charwise_target(key, count, text, cursor)
        if target is None:
            return Step(cursor)
        if key in ("e", "E") and target > cursor:
            target += 1
        elif key in ("w", "W"):
            # A last word doesn't take the line break after it.
            kept = cursor + len(text[cursor:target].rstrip())
            line_break = text.find("\n", kept, target)
            if line_break != -1:
                target = line_break
        return self._operate_on_range(
            operator, text, min(cursor, target), max(cursor, target)
        )

    def _operate_on_range(self, operator: str, text: str, start: int, end: int) -> Step:
        if end > start:
            self._register, self._register_is_lines = text[start:end], False
        if operator == "y" or (operator == "d" and start == end):
            return Step(start)
        edit = (start, end, "") if end > start else None
        if operator == "c":
            return Step(start, edit=edit, insert=True)
        return Step(resting(text[:start] + text[end:], start), edit=edit)

    def _operate_on_lines(
        self, operator: str, text: str, cursor: int, first: int, last: int
    ) -> Step:
        start, end = line_start(text, first), line_end(text, last)
        self._register, self._register_is_lines = text[start:end], True
        if operator == "y":
            return Step(min(cursor, first))
        if operator == "c":
            return Step(start, edit=(start, end, ""), insert=True)
        # The lines go with one line break: the one after them, or, for the
        # last line of the text, the one before.
        if end < len(text):
            end += 1
        elif start > 0:
            start -= 1
        left = text[:start] + text[end:]
        return Step(first_nonblank(left, min(line_start(text, first), len(left))),
                    edit=(start, end, ""))

    def _text_object(self, prefix: str, key: str, text: str, cursor: int) -> Step:
        if key not in ("w", "W"):
            return Step(cursor)
        line_from, line_to = line_start(text, cursor), line_end(text, cursor)
        if line_from == line_to:
            return self._operate_on_range(self._operator, text, cursor, cursor)
        kinds = [_char_class(ch, key == "W") for ch in text[line_from:line_to]]
        start = end = cursor - line_from
        while start > 0 and kinds[start - 1] == kinds[cursor - line_from]:
            start -= 1
        while end < len(kinds) and kinds[end] == kinds[cursor - line_from]:
            end += 1
        if prefix == "a":
            # The space after the word goes with it, or else the one before.
            word_to = end
            while end < len(kinds) and kinds[end] == 0:
                end += 1
            if end == word_to:
                while start > 0 and kinds[start - 1] == 0:
                    start -= 1
        return self._operate_on_range(self._operator, text, line_from + start, line_from + end)

    # -- the rest -----------------------------------------------------------

    def _replace(self, key: str, text: str, cursor: int) -> Step:
        count = int(self._count or 1)
        if key in SPECIAL_KEYS or cursor + count > line_end(text, cursor):
            return Step(cursor)
        return Step(cursor + count - 1, edit=(cursor, cursor + count, key * count))

    def _put(self, key: str, count: int, text: str, cursor: int) -> Step:
        if self._register_is_lines:
            lines = "\n".join([self._register] * count)
            if key == "p":
                at = line_end(text, cursor)
                inserted, landed = "\n" + lines, at + 1
            else:
                at = landed = line_start(text, cursor)
                inserted = lines + "\n"
            after = text[:at] + inserted + text[at:]
            return Step(first_nonblank(after, landed), edit=(at, at, inserted))
        if not self._register:
            return Step(cursor)
        inserted = self._register * count
        at = min(cursor + 1, line_end(text, cursor)) if key == "p" else cursor
        landed = at if "\n" in inserted else at + len(inserted) - 1
        return Step(landed, edit=(at, at, inserted))

    def _join(self, count: int, text: str, cursor: int) -> Step:
        start, end = line_start(text, cursor), line_end(text, cursor)
        joined, landed = text[start:end], cursor
        for _ in range(max(count, 2) - 1):
            if end == len(text):
                break
            line_from, end = end + 1, line_end(text, end + 1)
            line = text[line_from:end].lstrip()
            landed = start + len(joined)
            needs_space = joined and line and not joined[-1].isspace()
            joined += (" " if needs_space else "") + line
        if landed == cursor:
            return Step(cursor)
        after = text[:start] + joined + text[end:]
        return Step(resting(after, landed), edit=(start, end, joined))
