# Vimdiomas

## Tests

Set up once: `uv sync --extra dev`.

- While working, run the fast loop (about 30 s, no pandoc or xelatex):
  `uv run pytest -n auto -m "not integration"`
- Before you finish, run the whole suite (about 40 s; it compiles real PDFs):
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
