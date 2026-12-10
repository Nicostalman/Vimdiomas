"""Every alphabetical language works on arrival (Sprint 6 M7): nothing is
written for Italian, French, English or Spanish beyond their registry entry.

Their Entry screen and PDFs run exactly German's code, which German's own
tests cover, so this file checks only what differs per language: the
registry entry, and that each language's accented letters print.
"""

import pytest

from vimdiomas.compile import compile_file
from vimdiomas.languages import ALPHABETICAL, LANGUAGES, get_language

# A word with an accent the language is known for, and its translation.
WORDS = {
    "Italian": ("perché", "because"),
    "French": ("garçon", "boy"),
    "English": ("naïve", "innocent"),
    "Spanish": ("niño", "child"),
}

NEW_LANGUAGES = list(WORDS)


@pytest.mark.parametrize("language", NEW_LANGUAGES)
def test_the_new_languages_are_alphabetical_registry_entries(language):
    assert get_language(language).kind is ALPHABETICAL
    assert language in [entry.name for entry in LANGUAGES]


@pytest.mark.integration
def test_every_new_languages_accents_print_in_vocabulary_and_grammar(tmp_path):
    rows = "".join(f"{word}\t{translation}\n" for word, translation in WORDS.values())
    source = tmp_path / "Words.md"
    source.write_text(
        f"# Words\n\n## Vocabulary\n\n{rows}\n## Grammar [grammar]\n\nUno: è così.\n\n{rows}",
        encoding="utf-8",
    )
    pdf = tmp_path / "Words.pdf"

    compile_file(source, pdf, kind=ALPHABETICAL)

    pypdf = pytest.importorskip("pypdf")
    text = "\n".join(page.extract_text() for page in pypdf.PdfReader(str(pdf)).pages)
    for word, translation in WORDS.values():
        # Once in the table, once in the grammar unit.
        assert text.count(word) == 2, word
        assert translation in text
