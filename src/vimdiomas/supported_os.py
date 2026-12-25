"""Which system Vimdiomas runs on: macOS.

Stdlib only, and importing nothing from the package: the gate in
`__main__.py` runs this before anything else is imported, so it has to work
on systems where `vimdiomas.platform` is not even meant to load."""

import platform
import sys

MESSAGE = "Vimdiomas runs only on macOS. This is {name}."


def refuse_unless_supported() -> None:
    """Does nothing on macOS. On any other system it prints one line to
    stderr and exits with status 1."""
    system = platform.system()
    if system != "Darwin":
        print(MESSAGE.format(name=system or "an unknown system"), file=sys.stderr)
        raise SystemExit(1)
