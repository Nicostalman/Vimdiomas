"""Draws a flashcard's text as an image, in letters larger than the terminal's.

A terminal sets every character in one size, so this is the only way to a
bigger one. Sizes are multiples of the terminal's own letters, and shrink
together when a card has too much text for its space."""

import io
import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from itertools import groupby
from typing import Literal

from PIL import Image, ImageDraw, ImageFont

from vimdiomas.platform import FontFile, card_fonts

# `word` is the entry's own word, the one whose hanzi are drawn largest.
Style = Literal["word", "text", "note"]

HANZI = 3.6
TEXT = 1.8
NOTE = 1.1

# The height of the terminal's letters, in rows, and of a line of text, in
# letters.
LETTER = 0.8
LINE = 1.2
# In rows: between the question and the answer, and around the text.
GAP = 0.4
MARGIN = 0.4

SHRINK = 0.93
SMALLEST = 0.4

_CJK = "\u2e80-\ufaff\ufe30-\uffef\U00020000-\U0003ffff"
_IS_CJK = re.compile(f"[{_CJK}]")
# What a line can be broken between: a hanzi, a word, a space.
_TOKENS = re.compile(rf"[{_CJK}]|[^\s{_CJK}]+|\s+")


@dataclass(frozen=True)
class Piece:
    """One part of a card: the question, the reading, the translation..."""

    text: str
    style: Style = "text"


@dataclass(frozen=True)
class _Fonts:
    """The two faces of a piece, each at its size in pixels."""

    latin: ImageFont.FreeTypeFont
    cjk: ImageFont.FreeTypeFont

    def runs(self, text: str) -> Iterator[tuple[ImageFont.FreeTypeFont, str]]:
        for is_cjk, chars in groupby(text, key=lambda ch: bool(_IS_CJK.match(ch))):
            yield (self.cjk if is_cjk else self.latin), "".join(chars)

    def width(self, text: str) -> float:
        return sum(font.getlength(run) for font, run in self.runs(text))

    def size(self, text: str) -> float:
        return max((font.size for font, _ in self.runs(text)), default=self.latin.size)


@lru_cache(maxsize=64)
def _font(file: FontFile, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(file.path, size, index=file.index)


def _fonts(piece: Piece, letter: float, width: float) -> _Fonts:
    """The faces of `piece`, where the terminal's letters are `letter` pixels
    tall. A word too wide for one line is made smaller, down to the size of
    the rest, before it is broken into two."""
    files = card_fonts()
    latin = NOTE if piece.style == "note" else TEXT
    latin_file = files.note if piece.style == "note" else files.latin
    cjk = HANZI if piece.style == "word" else latin
    while True:
        fonts = _Fonts(
            _font(latin_file, max(round(latin * letter), 1)),
            _font(files.cjk, max(round(cjk * letter), 1)),
        )
        if cjk <= latin or fonts.width(piece.text) <= width:
            return fonts
        cjk = max(cjk * SHRINK, latin)


def _wrap(text: str, fonts: _Fonts, width: float) -> list[str]:
    lines = [""]
    for token in _TOKENS.findall(text):
        if lines[-1] and fonts.width((lines[-1] + token).rstrip()) > width:
            lines.append("")
        if lines[-1] or not token.isspace():
            lines[-1] += token
    return [line.rstrip() for line in lines]


def _layout(
    pieces: list[Piece], scale: float, width: int, height: int, row: int
) -> tuple[list[tuple[int, _Fonts, str, float]], bool]:
    """Every line as `(its piece, its faces, its text, its baseline)`, and
    whether all of them fit."""
    room = width - 2 * MARGIN * row * 2
    placed, y, fits = [], 0.0, True
    for index, piece in enumerate(pieces):
        fonts = _fonts(piece, LETTER * row * scale, room)
        for line in _wrap(piece.text, fonts, room):
            size = fonts.size(line)
            placed.append((index, fonts, line, y + size))
            y += size * LINE
            fits = fits and fonts.width(line) <= room
        if index == 0:
            y += GAP * row * scale
    top = max((height - y) / 2, 0)
    fits = fits and y <= height - 2 * MARGIN * row
    return [(index, fonts, line, top + base) for index, fonts, line, base in placed], fits


def draw_card(
    pieces: list[Piece],
    *,
    shown: int,
    width: int,
    height: int,
    row: int,
    colour: str,
    note_colour: str,
) -> bytes:
    """A PNG of `width` by `height` pixels, transparent but for the text of
    the first `shown` pieces. All of them are laid out, so the question is in
    the same place on both sides of the card. `row` is the height of a row of
    the terminal. Raises `OSError` if a font can't be read."""
    scale = 1.0
    lines, fits = _layout(pieces, scale, width, height, row)
    while not fits and scale > SMALLEST:
        scale *= SHRINK
        lines, fits = _layout(pieces, scale, width, height, row)

    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for index, fonts, line, baseline in lines:
        if index >= shown:
            break
        x = (width - fonts.width(line)) / 2
        fill = note_colour if pieces[index].style == "note" else colour
        for font, run in fonts.runs(line):
            draw.text((x, baseline), run, font=font, fill=fill, anchor="ls")
            x += font.getlength(run)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
