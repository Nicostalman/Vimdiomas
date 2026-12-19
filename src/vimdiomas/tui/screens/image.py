"""A widget for an image drawn by the terminal itself: a page of a PDF in the
Tree screen, a flashcard's text."""

from textual.geometry import Region
from textual.widgets import Static

from vimdiomas.terminal import clear_kitty_images, render_kitty_image


class TerminalImage(Static):
    """Thin wrapper around the kitty graphics protocol: Textual doesn't
    composite raw terminal graphics itself, so this widget writes the escape
    sequence directly to the terminal and holds no visible text of its own,
    just reserving the layout space.

    Positioning is given explicitly by the caller (`region`) rather than
    read off `self.region`: kitty images sit in their own layer above the
    text grid, entirely outside Textual's own layout/paint cycle, so nothing
    here can rely on Textual having already reflowed this widget by the time
    `show_image` runs — right after this widget's `display` flips to `True`,
    its own `region` can still be the stale, pre-layout one. The screen
    passes the (always-live) content region of what holds it instead.
    """

    def _write(self, sequence: str) -> None:
        driver = getattr(self.app, "_driver", None)
        if driver is None:
            return
        driver.write(sequence)
        flush = getattr(driver, "flush", None)
        if flush is not None:
            flush()

    def clear_image(self) -> None:
        self._write(clear_kitty_images())

    def show_image(self, png_bytes: bytes, region: Region) -> None:
        self.update("")
        self.clear_image()
        if region.width <= 0 or region.height <= 0:
            return
        move_cursor = f"\x1b[{region.y + 1};{region.x + 1}H"
        self._write(move_cursor + render_kitty_image(png_bytes))
