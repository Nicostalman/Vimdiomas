from dataclasses import dataclass, field


@dataclass
class Entry:
    word: str
    reading: str
    translation: str
    note: str | None = None
    extra_fields: list[str] = field(default_factory=list)


@dataclass
class Explanation:
    """A paragraph of prose in a grammar category, written on its own line
    between the category's entries. Only a grammar category holds any.

    One that starts with `*` is a subtitle: it prints behind a bullet, larger
    and in bold, without the `*`."""

    text: str


@dataclass
class KeptLine:
    """A line the parser doesn't recognize. It is never rendered: it is here
    so the writer can put it back as it was, next to the same entries.

    `index` is how many items of its list come before it, so items added at
    the end go after it. `blank_before` and `blank_after` are the blank lines
    around it."""

    index: int
    text: str
    blank_before: bool = False
    blank_after: bool = False


# What marks a category heading as grammar: `## Name [grammar]`. A heading
# without it is a vocabulary category.
GRAMMAR_MARKER = "[grammar]"


@dataclass
class Category:
    """A `## ` section of a file. A vocabulary category holds entries only
    and renders as a table. A grammar category (`grammar=True`, written
    `## Name [grammar]`) holds entries and explanations, in the order they
    were added, and renders each entry as a stacked word/reading/translation
    unit with the explanations as paragraphs between them. An entry with no
    translation there is a structure, a pattern such as `從 + A + 到`.
    `kept` is the section's unrecognized lines."""

    name: str
    entries: list[Entry | Explanation] = field(default_factory=list)
    grammar: bool = False
    kept: list[KeptLine] = field(default_factory=list)


def split_category_heading(heading: str) -> tuple[str, bool]:
    """A `## ` heading's text as `(name, grammar)`: the marker, if it ends
    the heading, is taken off and makes the category a grammar one."""
    if heading.endswith(GRAMMAR_MARKER):
        return heading[: -len(GRAMMAR_MARKER)].rstrip(), True
    return heading, False


def category_heading(category: Category) -> str:
    """The text after `## ` that `split_category_heading` reads back."""
    return f"{category.name} {GRAMMAR_MARKER}" if category.grammar else category.name


def ordered_categories(categories: list[Category]) -> list[Category]:
    """`categories` in the order a file lays them out: every vocabulary
    category first, then every grammar one, each group in its own order. The
    writer saves them this way, the PDF prints them this way (with a rule
    between the two groups), and the trees list them this way."""
    return [c for c in categories if not c.grammar] + [c for c in categories if c.grammar]


def subtitle_text(explanation: str) -> str | None:
    """What a subtitle says, `explanation` without its `*`, or `None` if it
    isn't one. The space after the `*` is optional, except that with another
    `*` further on (`*Very* common`, `**`) the line is ordinary text without
    it. So is a `*` with nothing after it."""
    text = explanation.strip()
    if not text.startswith("*"):
        return None
    rest = text[1:]
    if "*" in rest and not rest.startswith(" "):
        return None
    return rest.strip() or None


def explanation_problem(text: str) -> str | None:
    """Why `text` can't be written as one explanation line, or `None` if it
    can. It is read back by the parser as a line of prose inside a grammar
    category, so it can't be empty, can't hold a tab (it would read as an
    entry row) or a line break (two lines), and can't start with `#` (a
    heading)."""
    if not text.strip():
        return "An explanation can't be empty."
    if any(ch in text for ch in "\t\n\r"):
        return "An explanation can't contain a tab or a line break."
    if text.strip().startswith("#"):
        return "An explanation can't start with #."
    return None


def word_problem(word: str) -> str | None:
    """Why `word` can't start an entry row, or `None` if it can: the parser
    would read the whole row as a category heading."""
    if word.lstrip().startswith("## "):
        return "A word can't start with ## and a space."
    return None


@dataclass
class Deck:
    """A file. Its unrecognized lines are kept by where they are: above the
    `# ` header (`kept_above`), among the uncategorized entries (`kept`) or in
    the tag block (`kept_tags`). A category has its own."""

    title: str
    uncategorized: list[Entry] = field(default_factory=list)
    categories: list[Category] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    kept_above: list[KeptLine] = field(default_factory=list)
    kept: list[KeptLine] = field(default_factory=list)
    kept_tags: list[KeptLine] = field(default_factory=list)


@dataclass
class Warning:
    line_number: int
    message: str
    raw_line: str
