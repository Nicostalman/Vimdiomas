"""The platform layer's value types for the fonts a flashcard is drawn with,
in a module of their own for the reason `sources.py` is."""

from dataclasses import dataclass


@dataclass(frozen=True)
class FontFile:
    """A font file, and which of its faces when it holds several."""

    path: str
    index: int = 0


@dataclass(frozen=True)
class CardFonts:
    """`cjk` draws the hanzi, `latin` the rest and `note` the rest in a note."""

    cjk: FontFile
    latin: FontFile
    note: FontFile
