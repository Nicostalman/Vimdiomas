from dataclasses import dataclass, field


@dataclass
class Entry:
    word: str
    reading: str
    translation: str
    note: str | None = None
    extra_fields: list[str] = field(default_factory=list)


# What marks a category heading as grammar: `## Name [grammar]`. A heading
# without it is a vocabulary category.
GRAMMAR_MARKER = "[grammar]"


@dataclass
class Subtitle:
    """A third level below a grammar category and above its entries. A
    vocabulary `Category` never has any."""

    name: str
    entries: list[Entry] = field(default_factory=list)


@dataclass
class Category:
    """A `## ` section of a file. A grammar category (`grammar=True`, written
    `## Name [grammar]`) renders its entries as stacked word/reading/
    translation units and may hold subtitles; a vocabulary one renders a
    table and holds none."""

    name: str
    entries: list[Entry] = field(default_factory=list)
    subtitles: list[Subtitle] = field(default_factory=list)
    grammar: bool = False


def split_category_heading(heading: str) -> tuple[str, bool]:
    """A `## ` heading's text as `(name, grammar)`: the marker, if it ends
    the heading, is taken off and makes the category a grammar one."""
    if heading.endswith(GRAMMAR_MARKER):
        return heading[: -len(GRAMMAR_MARKER)].rstrip(), True
    return heading, False


def category_heading(category: Category) -> str:
    """The text after `## ` that `split_category_heading` reads back."""
    return f"{category.name} {GRAMMAR_MARKER}" if category.grammar else category.name


@dataclass
class Deck:
    title: str
    uncategorized: list[Entry] = field(default_factory=list)
    categories: list[Category] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)


@dataclass
class Warning:
    line_number: int
    message: str
    raw_line: str
