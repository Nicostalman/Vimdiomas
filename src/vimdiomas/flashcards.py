"""Flashcards: a file's vocabulary as cards, and the pile they are studied
from. Nothing is saved: every pile starts whole."""

import random
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from vimdiomas.languages import LanguageKind
from vimdiomas.models import Deck
from vimdiomas.parser import parse
from vimdiomas.pinyin import display_reading
from vimdiomas.store import read_source


@dataclass(frozen=True)
class Card:
    """One vocabulary entry. `reading` is the one the PDF prints, and is empty
    in a language without readings; `note` is empty if it has none."""

    word: str
    reading: str
    translation: str
    note: str = ""


def cards_of(deck: Deck, *, kind: LanguageKind) -> list[Card]:
    """The vocabulary of `deck`, in its order: the uncategorized entries and
    the vocabulary categories, never the grammar ones. An entry missing its
    word or its translation is left out, as one of its sides would be blank."""
    entries = list(deck.uncategorized)
    for category in deck.categories:
        if not category.grammar:
            entries.extend(category.entries)
    return [
        Card(
            entry.word,
            display_reading(entry.word, entry.reading) if kind.has_reading else "",
            entry.translation,
            entry.note or "",
        )
        for entry in entries
        if entry.word and entry.translation
    ]


def cards_in(path: Path, *, kind: LanguageKind) -> list[Card]:
    """The cards of a file. Raises `SourceReadError` if it can't be read."""
    deck, _ = parse(read_source(path), path.stem, kind=kind)
    return cards_of(deck, kind=kind)


class Pile:
    """Cards being studied, shuffled. The one on top leaves when it is known
    and goes to the bottom when it isn't, so they come round until none is
    left."""

    def __init__(self, cards: list[Card]) -> None:
        self._cards = deque(random.sample(cards, len(cards)))

    def __len__(self) -> int:
        return len(self._cards)

    @property
    def top(self) -> Card | None:
        return self._cards[0] if self._cards else None

    def known(self) -> None:
        self._cards.popleft()

    def not_known(self) -> None:
        self._cards.rotate(-1)
