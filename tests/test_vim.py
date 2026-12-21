"""Normal mode, key by key, with no widget: `|` marks the cursor."""

import pytest

from vimdiomas.tui.vim import NormalMode


def _type(marked: str, keys) -> tuple[str, bool, list[tuple[str, int]]]:
    """Press `keys` on `marked`, a text with a `|` before the character the
    cursor is on. Gives the text marked the same way, whether insert mode
    started, and the commands left to the widget."""
    cursor, text = marked.index("|"), marked.replace("|", "")
    mode, commands, insert = NormalMode(), [], False
    for key in keys:
        assert not insert, "keys after insert mode started"
        step = mode.press(key, text, cursor)
        if step.edit is not None:
            start, end, replacement = step.edit
            assert 0 <= start <= end <= len(text)
            text = text[:start] + replacement + text[end:]
        cursor, insert = step.cursor, step.insert
        if step.command is not None:
            commands.append((step.command, step.count))
    assert mode.pending == ""
    return text[:cursor] + "|" + text[cursor:], insert, commands


@pytest.mark.parametrize(
    "before, keys, after",
    [
        # characters, never past the line's ends
        ("a|bc", "h", "|abc"),
        ("|abc\nd", "5l", "ab|c\nd"),
        ("ab\n|cd", "h", "ab\n|cd"),
        # words: punctuation and a run of hanzi are words of their own
        ("|one two", "w", "one |two"),
        ("|one, two", "w", "one|, two"),
        ("|usa 從到 aquí", "ww", "usa 從到 |aquí"),
        ("|usa從到", "w", "usa|從到"),
        ("|one\n\ntwo", "w", "one\n|\ntwo"),
        ("|one\ntwo", "2w", "one\ntw|o"),
        ("|a.b c", "W", "a.b |c"),
        ("|one two", "e", "on|e two"),
        ("on|e two", "e", "one tw|o"),
        ("one tw|o", "e", "one tw|o"),
        ("one two|x", "b", "one |twox"),
        ("one |two", "b", "|one two"),
        ("a\n\n|b", "b", "a\n|\nb"),
        # lines
        ("  on|e", "0", "|  one"),
        ("  on|e", "^", "  |one"),
        ("|one\ntwo", "$", "on|e\ntwo"),
        ("a\nb\n|c", "gg", "|a\nb\nc"),
        ("|a\nb\n  c", "G", "a\nb\n  |c"),
        ("|a\nb\nc", "2G", "a\n|b\nc"),
        ("|a\nb", "9G", "a\n|b"),
        # an empty text takes every motion
        ("|", "wbe$0^ggGhl", "|"),
    ],
)
def test_motions(before, keys, after):
    assert _type(before, keys) == (after, False, [])


@pytest.mark.parametrize(
    "before, keys, after",
    [
        ("a|bc", "x", "a|c"),
        ("ab|c", "x", "a|b"),
        ("|abcd", "3x", "|d"),
        ("ab|c", "X", "a|c"),
        ("|", "x", "|"),
        ("|one two", "dw", "|two"),
        ("one |two\nthree", "dw", "one| \nthree"),
        ("|a b c d", "2dw", "|c d"),
        ("|a b c d", "d3w", "|d"),
        ("|one two", "de", "| two"),
        ("one |two", "db", "|two"),
        ("one t|wo", "d0", "|wo"),
        ("one| two\nx", "D", "on|e\nx"),
        ("one| two", "d$", "on|e"),
        ("a\n|b\nc", "dd", "a\n|c"),
        ("a\n|b", "dd", "|a"),
        ("|a", "dd", "|"),
        ("|a\nb\nc", "2dd", "|c"),
        ("|a\nb\nc", "dj", "|c"),
        ("a\nb\n|c", "dk", "|a"),
        ("|a\nb", "d5j", "|a\nb"),
        ("a\n|b\nc", "dG", "|a"),
        ("a\nb|\nc", "dgg", "|c"),
        ("one t|wo three", "diw", "one | three"),
        ("one t|wo three", "daw", "one |three"),
        ("one t|wo", "daw", "on|e"),
        ("a|b", "rx", "a|x"),
        ("|abc", "2rx", "x|xc"),
        ("a|b", "5rx", "a|b"),
        ("|one\n  two", "J", "one| two"),
        ("|a\nb\nc", "3J", "a b| c"),
        ("|a", "J", "|a"),
        ("one\n|\ntwo", "J", "one\n|two"),
        ("one\n|", "J", "one\n|"),
    ],
)
def test_edits(before, keys, after):
    assert _type(before, keys) == (after, False, [])


@pytest.mark.parametrize(
    "before, keys, after",
    [
        ("a|b", "i", "a|b"),
        ("a|b", "a", "ab|"),
        ("|", "a", "|"),
        ("  a|b", "I", "  |ab"),
        ("|ab\nc", "A", "ab|\nc"),
        ("|ab\nc", "o", "ab\n|\nc"),
        ("ab\n|c", "O", "ab\n|\nc"),
        ("|ab", "s", "|b"),
        ("|one two", "cw", "| two"),
        ("on|e two", "cw", "on| two"),
        ("|one two three", "2cw", "| three"),
        ("one |two\nx", "C", "one |\nx"),
        ("a\nb|b\nc", "cc", "a\n|\nc"),
        ("a\nb|b", "S", "a\n|"),
        ("one t|wo", "ciw", "one |"),
    ],
)
def test_what_starts_insert_mode(before, keys, after):
    assert _type(before, keys) == (after, True, [])


@pytest.mark.parametrize(
    "before, keys, after",
    [
        ("|a\nb", "yyp", "a\n|a\nb"),
        ("a\n|b", "yyP", "a\n|b\nb"),
        ("|a\nb", "ddp", "b\n|a"),
        ("|a\nb", "yj2p", "a\n|a\nb\na\nb\nb"),
        ("|ab", "xp", "b|a"),
        ("|one two", "ywP", "one| one two"),
        ("|one two", "yiw$p", "one twoon|e"),
        ("|a", "p", "|a"),
    ],
)
def test_the_register(before, keys, after):
    assert _type(before, keys) == (after, False, [])


def test_what_is_left_to_the_widget():
    assert _type("|a\nb", ["j", "3", "k", "down", "2", "u", "ctrl+r"]) == (
        "|a\nb",
        False,
        [("down", 1), ("up", 3), ("down", 1), ("undo", 2), ("redo", 1)],
    )


@pytest.mark.parametrize("keys", ["q", ":", "dz", "2dq", "gz", "diz", "v", "é"])
def test_a_key_with_no_meaning_does_nothing_and_drops_the_command(keys):
    assert _type("a|b c", keys) == ("a|b c", False, [])


def test_the_named_keys_stand_for_their_letters():
    assert _type("ab|c", ["left"])[0] == "a|bc"
    assert _type("ab|c", ["backspace"])[0] == "a|bc"
    assert _type("|abc", [" "])[0] == "a|bc"
    assert _type("|abc", ["end"])[0] == "ab|c"
    assert _type("a|bc", ["home"])[0] == "|abc"
    assert _type("|abc", ["delete"])[0] == "|bc"
    assert _type("|a\n  b", ["enter"])[0] == "a\n  |b"


def test_pending_shows_the_half_typed_command():
    mode = NormalMode()
    for key in "2d3i":
        mode.press(key, "a b", 0)
    assert mode.pending == "2d3i"
    mode.reset()
    assert mode.pending == ""
