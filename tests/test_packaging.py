"""The README's `pip install .` ships the whole package and nothing else (once
`tui/app.tcss` was missing, and an installed app crashed on launch — an
editable install reads the checkout and hides that)."""

from pathlib import Path

from hatchling.builders.wheel import WheelBuilder

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "src" / "vimdiomas"


def test_the_wheel_ships_every_file_of_the_package():
    shipped = {
        Path(file.path)
        for file in WheelBuilder(str(ROOT)).recurse_included_files()
    }

    files = {
        path
        for path in PACKAGE.rglob("*")
        if path.is_file()
        and path.suffix != ".pyc"
        and path.name != ".DS_Store"
    }

    assert PACKAGE / "tui" / "app.tcss" in shipped
    assert shipped == files
