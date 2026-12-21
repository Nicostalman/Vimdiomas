import os
import shlex
import shutil
import tempfile
from pathlib import Path

from vimdiomas.languages import LanguageKind
from vimdiomas.models import (
    Category,
    Deck,
    Entry,
    Explanation,
    KeptLine,
    category_heading,
    explanation_problem,
    ordered_categories,
    word_problem,
)

# A tab shifts the columns of a triad row and a newline splits it in two, so
# neither can appear in a field. Fields reaching the writer
# from the app are already sanitised by `panels.TextField`; this is the
# backstop for any other caller.
_FORBIDDEN_IN_FIELD = ("\t", "\n", "\r")
_FORBIDDEN_IN_NOTE = ("\n", "\r")


def _check_field(entry: Entry, name: str, value: str, forbidden: tuple[str, ...]) -> None:
    for char in forbidden:
        if char in value:
            raise ValueError(
                f"{entry.word!r}: {name} contains {char!r}, "
                "which would corrupt the row it is written on"
            )


def _render_entries(lines: list[str], entries: list[Entry], kind: LanguageKind) -> None:
    for entry in entries:
        if kind.has_reading:
            fields = [entry.word, entry.reading, entry.translation, *entry.extra_fields]
            names = ["word", "reading", "translation"]
        else:
            # Dropping a reading silently would lose it, and nothing in the
            # app can produce one: such a kind's Entry form has no field.
            if entry.reading != "":
                raise ValueError(
                    f"{entry.word!r}: a {kind.name} entry has no reading, "
                    f"but this one has {entry.reading!r}"
                )
            fields = [entry.word, entry.translation, *entry.extra_fields]
            names = ["word", "translation"]
        names += [f"extra_fields[{index}]" for index in range(len(entry.extra_fields))]
        for name, value in zip(names, fields):
            _check_field(entry, name, value, _FORBIDDEN_IN_FIELD)
        problem = word_problem(entry.word)
        if problem is not None:
            raise ValueError(f"{entry.word!r}: {problem}")
        lines.append("\t".join(fields))
        if entry.note:
            # A note is written on its own line, so a tab in it shifts
            # nothing — but a newline would still break the file.
            _check_field(entry, "note", entry.note, _FORBIDDEN_IN_NOTE)
            lines.append(f"    *{entry.note}*")


def _render_kept(lines: list[str], kept: list[KeptLine]) -> None:
    """The lines the parser didn't recognize, exactly as they were."""
    for line in kept:
        if line.blank_before and lines and lines[-1] != "":
            lines.append("")
        lines.append(line.text)
        if line.blank_after:
            lines.append("")


def _render_items(
    lines: list[str],
    items: list[Entry | Explanation],
    kept: list[KeptLine],
    kind: LanguageKind,
) -> None:
    """A section's entries and explanations, in order, with the kept lines in
    their places between them. A run of entries is written together, one row
    after another; an explanation is one line of its own with a blank line
    either side, so the file reads as paragraphs."""
    for index, item in enumerate(items):
        _render_kept(lines, [line for line in kept if line.index == index])
        if isinstance(item, Explanation):
            if lines[-1] != "":
                lines.append("")
            lines.append(item.text.strip())
            lines.append("")
        else:
            _render_entries(lines, [item], kind)
    _render_kept(lines, [line for line in kept if line.index >= len(items)])
    # The section's own blank line follows.
    if (items or kept) and lines[-1] == "":
        lines.pop()


def _check_explanations(category: Category) -> None:
    """Refuse an explanation that wouldn't read back as one. Under a
    vocabulary heading none would: its line is an unrecognized one there."""
    for item in category.entries:
        if not isinstance(item, Explanation):
            continue
        if not category.grammar:
            raise ValueError(f"{category.name!r}: a vocabulary category has no explanations")
        problem = explanation_problem(item.text)
        if problem is not None:
            raise ValueError(f"{category.name!r}: {problem}")


def _render_tag(tag: str) -> str:
    """`tag` in the narrowest form `parser._split_tags_line` reads back.

    That reader is `shlex.split`, so writing has to be shlex-compatible or a
    tag round-trips into something unparseable and the file's whole tag block
    is lost. The first two branches are what this function
    already emitted, kept byte-for-byte so a correctness fix doesn't reformat
    the tag block of every existing file; only the cases that are broken
    today take the third.
    """
    if not any(ch.isspace() for ch in tag) and not any(ch in tag for ch in "\"'\\"):
        return f"#{tag}"
    if not any(ch in tag for ch in '"\\'):
        return f'#"{tag}"'
    return shlex.quote("#" + tag)


def write(deck: Deck, *, kind: LanguageKind) -> str:
    lines: list[str] = []
    _render_kept(lines, deck.kept_above)
    lines += [f"# {deck.title}", ""]

    if deck.uncategorized or deck.kept:
        _render_items(lines, deck.uncategorized, deck.kept, kind)
        lines.append("")

    for category in ordered_categories(deck.categories):
        lines.append(f"## {category_heading(category)}")
        lines.append("")
        _check_explanations(category)
        _render_items(lines, category.entries, category.kept, kind)
        lines.append("")

    if deck.tags or deck.kept_tags:
        lines.append("## Tags")
        lines.append("")
        if deck.tags:
            lines.append(" ".join(_render_tag(tag) for tag in deck.tags))
        _render_kept(lines, deck.kept_tags)

    while lines and lines[-1] == "":
        lines.pop()

    return "\n".join(lines) + "\n"


def write_beside(text: str, path: Path) -> Path:
    """Write `text` to a temporary file in `path`'s directory, whole and
    closed, for `os.replace` to put at `path`. Leaves nothing if it fails."""
    fd, tmp_path = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
    except BaseException:
        os.unlink(tmp_path)
        raise
    return Path(tmp_path)


def save(deck: Deck, path: Path, *, kind: LanguageKind) -> None:
    """Write `deck` to `path`, whole or not at all. The file keeps its
    permissions, and one that is a symbolic link stays one: what it points to
    is what is written."""
    path = path.resolve()
    tmp_path = write_beside(write(deck, kind=kind), path)
    try:
        if path.exists():
            shutil.copymode(path, tmp_path)
        os.replace(tmp_path, path)
    except BaseException:
        os.unlink(tmp_path)
        raise
