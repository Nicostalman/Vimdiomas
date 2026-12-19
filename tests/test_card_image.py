"""The text of a flashcard drawn as an image."""

import io

import pytest
from PIL import Image

from vimdiomas.card_image import Piece, draw_card
from vimdiomas.platform import card_fonts

WIDTH, HEIGHT, ROW = 464, 153, 17


@pytest.fixture(autouse=True)
def _needs_the_fonts():
    try:
        fonts = card_fonts()
        for file in (fonts.cjk, fonts.latin, fonts.note):
            open(file.path, "rb").close()
    except OSError:
        pytest.skip("needs the fonts the cards are drawn with")


def _draw(*pieces, shown=None):
    """The box the text takes up."""
    png = draw_card(
        list(pieces),
        shown=len(pieces) if shown is None else shown,
        width=WIDTH,
        height=HEIGHT,
        row=ROW,
        colour="white",
        note_colour="grey",
    )
    image = Image.open(io.BytesIO(png))
    assert image.size == (WIDTH, HEIGHT)
    return image.getbbox()


def _height(box):
    return box[3] - box[1]


def test_the_text_is_larger_than_the_terminals_and_the_hanzi_more_so():
    assert _height(_draw(Piece("口", "word"))) > 2 * ROW
    assert _height(_draw(Piece("口", "word"))) > 1.7 * _height(_draw(Piece("口")))
    # A capital letter takes up about half a row in the terminal.
    assert _height(_draw(Piece("H"))) > 0.8 * ROW


def test_a_note_is_the_smallest_text():
    assert _height(_draw(Piece("H", "note"))) < 0.7 * _height(_draw(Piece("H")))


def test_the_question_stays_put_when_the_card_is_turned_over():
    pieces = [Piece("牛肉", "word"), Piece("niúròu"), Piece("beef")]
    front, back = _draw(*pieces, shown=1), _draw(*pieces)
    assert front[1] == back[1]
    assert back[3] > front[3]


@pytest.mark.parametrize("word", ["牛肉", "你家離公園遠不遠你家離公園遠不遠你家離公園遠不遠"])
def test_a_long_card_is_made_to_fit(word):
    long = "a translation that goes on for rather longer than a card has room for, twice over"
    left, top, right, bottom = _draw(
        Piece(word, "word"), Piece(long), Piece(long), Piece(long, "note")
    )
    assert 0 < left and 0 < top and right < WIDTH and bottom < HEIGHT
