"""The entry point: the support gate, then the real `main` in
`cli.py`.

The gate runs before `cli` is imported because `cli`'s imports are what reach
`vimdiomas.platform`, and before anything writes (`migrate_legacy_paths`).
The console script stays `vimdiomas.__main__:main`."""

import gc

from vimdiomas import supported_os


def main() -> None:
    supported_os.refuse_unless_supported()
    from vimdiomas import cli

    cli.main()
    # Everything is saved and the terminal is restored by now. Python would
    # still go through every object in memory, the pinyin dictionaries above
    # all, to free what the system takes back anyway: a wait at every quit.
    gc.freeze()


if __name__ == "__main__":
    main()
