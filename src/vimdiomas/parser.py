import shlex

from vimdiomas.languages import LanguageKind
from vimdiomas.models import (
    Category,
    Deck,
    Entry,
    Explanation,
    KeptLine,
    Warning,
    split_category_heading,
    subtitle_text,
)
from vimdiomas.pinyin import grammar_syllables, is_hanzi, is_syllable


def _split_tags_line(line: str) -> list[str] | None:
    """The tokens on `line` as `shlex` reads them, or `None` if its quoting
    is unparseable. Each is a `#tag` as written; the caller strips the `#` and
    reports anything that never had one.

    `shlex.split` raises `ValueError` on an unclosed quote — a file whose
    Tags line was written by an older `writer._render_tag`
    can contain exactly that. Returning `None` lets the caller warn on the
    line instead of the exception escaping tree discovery.
    """
    try:
        return shlex.split(line)
    except ValueError:
        return None


def _is_trimmed_structure(line: str) -> bool:
    """Whether a grammar row with two fields is a structure (no translation)
    whose final tab is gone: many editors delete trailing whitespace on save.
    Its second field has to be the word's reading, so that a row that is
    missing its reading instead is still reported."""
    if line.count("\t") != 1:
        return False
    word, reading = (field.strip() for field in line.split("\t"))
    hanzi = sum(map(is_hanzi, word))
    if not hanzi:
        return word != "" and reading == word
    syllables = grammar_syllables(word, reading)
    return len(syllables) == hanzi and all(map(is_syllable, syllables))


def parse(text: str, filename_stem: str, *, kind: LanguageKind) -> tuple[Deck, list[Warning]]:
    """Parse `text` into a `Deck`. `kind` decides what an entry row is:
    `word<TAB>reading<TAB>translation` for a kind with a reading,
    `word<TAB>translation` for one without. It is required, with no default,
    for the reason the compiler's is: a silent Chinese default would hardcode
    one language.

    A `## Name [grammar]` heading opens a grammar category, any other `## `
    heading a vocabulary one. Inside a grammar category, a line that is not an
    entry row, a note or a heading (it doesn't start with `#`) is an
    `Explanation`: consecutive such lines are one paragraph, joined with a
    space, and a blank line or an entry row ends it; one that starts with `*`
    is a subtitle, a paragraph by itself. Anywhere else the same
    line is an unrecognized line. A grammar row with no translation is also
    read without its final tab (`_is_trimmed_structure`).

    An unrecognized line is in the deck too, as a `KeptLine`, so that writing
    the deck back doesn't delete it.

    The warnings are the file's deviations from the format `writer.write`
    produces, and they are *reported* only where the deviation is lossy — the
    text does not reach the PDF as itself, or is read back as something other
    than what it says. A deviation the
    next in-app write simply tidies away — a blank-line run, a note indented
    by two spaces, `## Tags` before the categories, a tag quoted where the
    writer would not have quoted it — is read back faithfully and says nothing. Warnings never change what this function
    returns: the `Deck` is what it has always been for every input."""
    deck = Deck(title=filename_stem)
    warnings: list[Warning] = []

    current_category: Category | None = None
    in_tags_section = False
    last_entry: Entry | None = None
    last_explanation: Explanation | None = None
    header_consumed = False
    header_line = 0
    tags_heading_seen = False

    raw_lines = text.splitlines()

    def keep(kept: list[KeptLine], index: int) -> None:
        """Keep the current line, with `index` items of its section before it.
        Right under the `# ` header counts as after a blank line: the writer
        puts one, and may move the header away from here."""
        blank_before = line_number > 1 and (
            raw_lines[line_number - 2].strip() == "" or line_number - 1 == header_line
        )
        blank_after = line_number < len(raw_lines) and raw_lines[line_number].strip() == ""
        kept.append(KeptLine(index, raw_line, blank_before, blank_after))

    def unrecognized() -> None:
        warnings.append(Warning(line_number, "unrecognized line", raw_line))
        if current_category is None:
            keep(deck.kept, len(deck.uncategorized))
        else:
            keep(current_category.kept, len(current_category.entries))

    for line_number, raw_line in enumerate(raw_lines, start=1):
        stripped = raw_line.strip()

        if stripped == "":
            last_entry = None
            last_explanation = None
            continue

        if not header_consumed and stripped.startswith("# ") and not stripped.startswith("## "):
            header_consumed = True
            header_line = line_number
            last_entry = None
            last_explanation = None
            if not deck.uncategorized and not deck.categories:
                deck.kept_above, deck.kept = deck.kept, []
            header_title = stripped[2:].strip()
            if header_title != filename_stem:
                warnings.append(
                    Warning(
                        line_number,
                        f"header '{header_title}' does not match filename '{filename_stem}'",
                        raw_line,
                    )
                )
            continue

        if stripped == "## Tags":
            if tags_heading_seen:
                # The writer emits one tag block, last. A second one means
                # either a category the user meant to call `Tags` — which the
                # app refuses to create and which this reads as
                # metadata, so it is not a category at all — or entries that
                # are about to be read as tags.
                warnings.append(
                    Warning(line_number, "the tag block appears more than once", raw_line)
                )
            tags_heading_seen = True
            in_tags_section = True
            current_category = None
            last_entry = None
            last_explanation = None
            continue

        if stripped.startswith("## "):
            name, grammar = split_category_heading(stripped[3:].strip())
            if any(category.name == name for category in deck.categories):
                # Both headings render, so nothing is lost in the PDF — but
                # the app lists the name twice in its tree and a create writes
                # into the first, leaving the second unreachable from the app.
                # Creating one through Entry selects the existing category
                # instead.
                warnings.append(
                    Warning(line_number, f"category '{name}' appears more than once", raw_line)
                )
            current_category = Category(name=name, grammar=grammar)
            deck.categories.append(current_category)
            in_tags_section = False
            last_entry = None
            last_explanation = None
            continue

        if in_tags_section:
            tokens = _split_tags_line(stripped)
            if tokens is None:
                warnings.append(Warning(line_number, "unparseable tag syntax", raw_line))
                keep(deck.kept_tags, 0)
            else:
                # A token with no `#` is not a tag and is not written by the
                # app: prose under `## Tags`, or an entry row after it, each
                # word of which otherwise becomes a tag of its own and shows
                # up in Browse's filter. Still collected, so it is written back
                # as tags — except a line with a tab, an entry row that tags
                # would mangle: that one is kept as it is.
                not_tags = [token for token in tokens if not token.startswith("#")]
                if not_tags:
                    warnings.append(
                        Warning(line_number, "not a tag: " + ", ".join(not_tags), raw_line)
                    )
                if not_tags and "\t" in stripped:
                    keep(deck.kept_tags, 0)
                else:
                    deck.tags.extend(token.lstrip("#") for token in tokens)
            last_entry = None
            continue

        is_indented = raw_line != raw_line.lstrip()
        if is_indented and stripped.startswith("*") and stripped.endswith("*") and last_entry is not None:
            if last_entry.note is None:
                last_entry.note = stripped[1:-1]
            else:
                # An entry has one note: a second would replace the first.
                unrecognized()
            continue

        # A row has one tab fewer than it has columns.
        min_tabs = 2 if kind.has_reading else 1
        row = raw_line.rstrip("\n\r")
        if (
            kind.has_reading
            and current_category is not None
            and current_category.grammar
            and _is_trimmed_structure(row)
        ):
            row += "\t"
        if row.count("\t") >= min_tabs:
            # Split the line with only its terminator removed, not `stripped`:
            # `str.strip()` treats a tab as whitespace, so a row with an empty
            # first or last field (`你<TAB>ni3<TAB>`) lost that field's boundary
            # before `split` ever ran, and the guard above — which counts tabs
            # on the whole row — disagreed with it. Each field
            # is then stripped of *spaces* only, which keeps a space-padded row
            # reading as it always has while leaving field boundaries alone.
            fields = [field.strip(" ") for field in row.split("\t")]
            if len(fields) < min_tabs + 1:
                # Unreachable given the tab-count guard, and deliberately not
                # an exception anyway: both tree screens parse every file to
                # build themselves, so one malformed row must never be able to
                # lock the user out of the whole tree.
                warnings.append(Warning(line_number, "malformed entry row", raw_line))
                last_entry = None
                continue
            if kind.has_reading:
                word, reading, translation, *extra = fields
            else:
                word, translation, *extra = fields
                reading = ""
            # A row has exactly as many fields as the kind has columns. A
            # further field with text in it survives a rewrite (the writer
            # keeps `extra_fields`) but is never rendered, so it sits on disk
            # and is missing from the PDF — `mission.md`'s "never silently
            # discard" case. An *empty* one is a stray tab with no text to
            # lose, and is tidied away by the next write.
            extra_with_text = [value for value in extra if value]
            if extra_with_text:
                warnings.append(
                    Warning(
                        line_number,
                        "extra column(s) never rendered: " + ", ".join(extra_with_text),
                        raw_line,
                    )
                )
            if word == "":
                # Entry's Create is a no-op without a word, so the app cannot
                # write this; it renders as a blank first column.
                warnings.append(Warning(line_number, "an entry with no word", raw_line))
            entry = Entry(word=word, reading=reading, translation=translation, extra_fields=extra)
            last_entry = entry
            last_explanation = None
            if current_category is not None:
                current_category.entries.append(entry)
            else:
                deck.uncategorized.append(entry)
            continue

        if (
            current_category is not None
            and current_category.grammar
            and not stripped.startswith("#")
            and "\t" not in stripped
        ):
            # Prose in a grammar category. A line right after another one is
            # the same paragraph, hard-wrapped by hand; one right after an
            # entry row starts a new paragraph. A subtitle is always one line.
            if (
                last_explanation is not None
                and subtitle_text(stripped) is None
                and subtitle_text(last_explanation.text) is None
            ):
                last_explanation.text += " " + stripped
            else:
                last_explanation = Explanation(stripped)
                current_category.entries.append(last_explanation)
            last_entry = None
            continue

        unrecognized()
        last_entry = None
        last_explanation = None

    if not header_consumed:
        # The one structural line the writer always emits. Nothing is lost —
        # pandoc titles the PDF from the filename either way — but a file with
        # no header is not a file the app produced, and the rule is that
        # a missing core element reports like any other deviation. There is no
        # line to blame, so this is a file-level warning: line 0, no raw line.
        warnings.insert(0, Warning(0, f"no '# {filename_stem}' header line", ""))

    return deck, warnings
