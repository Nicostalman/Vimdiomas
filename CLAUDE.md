# Vimdiomas

## Names for the parts of the interface

Use these words, with the user and in the code:

- **Panel** (*panel*): whatever can be framed in green. The Tree screen has
  three: the one at the back (`Backpanel`), the left one with the tree and the
  right one with the form or the preview (`Panel`).
- **Menu** (*menú*): a list of options to choose from, such as Tree / Browse /
  Compile (`MenuScreen`).
- **Legend** (*leyenda*): text set apart by its style that is only there to
  inform, such as the description under a menu (`MenuLegend`) or the keys
  under a tree (`KeyLegend`).
- **Modes 1, 2, 3 and 4** of the Tree screen (`TreeScreen`), by the key that
  enters each: 1 is vocabulary (`EntryView`), 2 is PDF, 3 is MD and 4 is
  flashcards (`InspectView`).

Two rules follow from them:

- What changes a category belongs to mode 1 only; what changes a file or a
  directory belongs to modes 2 and 3 only. Mode 4 changes nothing.
- A legend lists only the keys of its own window, one per line (a flashcard's
  two answers are the exception: side by side, like buttons). Keys that work
  everywhere go in Settings › Navigation (`NAVIGATION_KEYS`).

## Colours

Every colour is set in `src/vimdiomas/tui/palette.py`. `app.tcss` and the
screens only name them; an app that loads `app.tcss` extends `ThemedApp`.

## Tests

Set up once: `uv sync --extra dev`.

- While working, run the fast loop (about 30 s, no pandoc or xelatex):
  `uv run pytest -n auto -m "not integration"`
- Before you finish, run the whole suite (about 60 s; it compiles real PDFs):
  `uv run pytest -n auto`

`integration` marks a test that runs pandoc, xelatex or Poppler for real.
Those tests skip on a machine without the tools. Every other test gets a
placeholder PDF from `tests/conftest.py`, so a new test that needs a real
PDF must be marked `integration`.

Where a test goes:

- Navigation that every screen shares (escape climbs the panels, q goes
  back, j/k, shift on a tree): `tests/test_tui_navigation.py`, as one more
  entry in its lists. Put a new screen there too.
- A pure function (a parser, a formatter, a report's text): call it directly,
  not through the TUI. A TUI test is for wiring, and costs about 0.5 s.
- `test_install.py` covers the link and shell-config states; the wizard's
  tests cover only what the wizard does with them.
