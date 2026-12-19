"""The cards a file makes and the pile they are studied from. The screens are in
`test_tui_flashcards.py`."""

from vimdiomas.flashcards import Card, Pile, cards_in, cards_of
from vimdiomas.languages import ALPHABETICAL, CHARACTER_PHONETIC
from vimdiomas.parser import parse

CARDS = [Card(str(n), "", str(n)) for n in range(20)]


def _cards(text, kind=CHARACTER_PHONETIC):
    return cards_of(parse(text, "Food", kind=kind)[0], kind=kind)


def test_the_cards_are_the_vocabulary_without_the_grammar():
    assert _cards(
        "# Food\n\n一\tyi1\tone\n\n## Meat\n\n牛肉\tniu2rou4\tbeef\n\n"
        "## Distance [grammar]\n\nHow far.\n\n你好\tni3hao3\thello\n\n"
        "## Fruit\n\n苹果\tping2guo3\tapple\n\n## Tags\n\n#food\n"
    ) == [
        Card("一", "yī", "one"),
        Card("牛肉", "niúròu", "beef"),
        Card("苹果", "píngguǒ", "apple"),
    ]


def test_an_entry_with_a_blank_side_makes_no_card():
    assert _cards("# Food\n\n茶\tcha2\t\n\tcha2\ttea\n肉\t\tmeat\n") == [Card("肉", "", "meat")]


def test_a_card_has_the_note_of_its_entry():
    assert _cards("# Food\n\n番茄\tfan1qie2\ttomato\n    *西红柿 in the north*\n") == [
        Card("番茄", "fānqié", "tomato", "西红柿 in the north")
    ]


def test_a_language_without_readings_makes_cards_without_them():
    assert _cards("# Food\n\ndas Brot\tbread\n", ALPHABETICAL) == [Card("das Brot", "", "bread")]


def test_the_cards_of_a_file(tmp_path):
    path = tmp_path / "Food.md"
    path.write_text("# Food\n\n茶\tcha2\ttea\n", encoding="utf-8")
    assert cards_in(path, kind=CHARACTER_PHONETIC) == [Card("茶", "chá", "tea")]


def test_a_pile_is_shuffled_and_holds_every_card():
    # 20 cards: the odds of four shuffles in a row keeping the order are nil.
    orders = []
    for _ in range(4):
        pile, order = Pile(CARDS), []
        while pile.top is not None:
            order.append(pile.top)
            pile.known()
        assert sorted(order, key=CARDS.index) == CARDS
        orders.append(order)
    assert any(order != CARDS for order in orders)


def test_a_card_not_known_comes_back_after_the_others():
    pile = Pile(CARDS[:3])
    first = pile.top
    pile.not_known()
    assert len(pile) == 3
    assert pile.top != first
    pile.known()
    pile.known()
    assert pile.top == first
    pile.not_known()
    assert pile.top == first
    pile.known()
    assert pile.top is None
