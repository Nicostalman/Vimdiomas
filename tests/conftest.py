import shutil
import subprocess
from pathlib import Path

import pytest

from vimdiomas import compile as compile_module


# What an `integration` test runs for real; Poppler only for the preview's.
_INTEGRATION_TOOLS = ("pandoc", "xelatex")
_PREVIEW_TOOLS = ("pdftoppm", "pdftotext")


def pytest_collection_modifyitems(config, items):
    """Skip an `integration` test, rather than fail it, on a machine without
    the tools it runs: a fresh machine or a cloud sandbox still gets a clean
    run of everything else."""
    for item in items:
        if item.get_closest_marker("integration") is None:
            continue
        tools = _INTEGRATION_TOOLS
        if item.path.name == "test_pdf_preview.py":
            tools += _PREVIEW_TOOLS
        missing = [tool for tool in tools if shutil.which(tool) is None]
        if missing:
            item.add_marker(pytest.mark.skip(reason=f"needs {', '.join(missing)}"))


@pytest.fixture(autouse=True)
def _isolated_compile_cache(tmp_path):
    """Every test gets its own compile cache, never the dev's real one: since
    Sprint 6 M3 (#11) every compile records its stamp, including the
    autocompiles the TUI tests trigger.

    Set and restored by hand rather than through `monkeypatch`: requesting
    `monkeypatch` here would set it up before every test's own fixtures and
    so undo their patches only after their teardown has run."""
    original = compile_module.CACHE_PATH
    compile_module.CACHE_PATH = tmp_path / "cache" / "compile_cache.json"
    yield
    compile_module.CACHE_PATH = original


_real_subprocess_run = subprocess.run


def _run_without_pandoc(args, *rest, **kwargs):
    """`subprocess.run`, except that pandoc writes a placeholder PDF instead
    of running."""
    if isinstance(args, (list, tuple)) and args and args[0] == "pandoc":
        Path(args[args.index("-o") + 1]).write_bytes(b"%PDF-1.4 fake\n")
        return subprocess.CompletedProcess(args, 0, stdout=b"", stderr=b"")
    return _real_subprocess_run(args, *rest, **kwargs)


@pytest.fixture(autouse=True)
def _no_real_pandoc(request):
    """Only `integration` tests run pandoc and xelatex. Every other test gets
    a placeholder PDF instead, so everything around the call (the markdown,
    the command line, stamps, the cache) still runs: without it, every Entry
    test that created an entry compiled a real PDF when its app shut down,
    about a second each, and broke on a machine without TeX.

    It patches `subprocess.run` itself, so a test that fakes `subprocess.run`
    to read pandoc's command line simply replaces it. Set and restored by
    hand, for the same reason as the cache path above."""
    if request.node.get_closest_marker("integration"):
        yield
        return
    subprocess.run = _run_without_pandoc
    yield
    subprocess.run = _real_subprocess_run


@pytest.fixture(autouse=True)
def _no_legacy_migration():
    """`main()` migrates the pre-rename paths under the real home folder
    (Sprint 7 M6); a test that calls it must never move the dev's config."""
    from vimdiomas import cli as main_module

    original = main_module.migrate_legacy_paths
    main_module.migrate_legacy_paths = lambda: None
    yield
    main_module.migrate_legacy_paths = original


@pytest.fixture(autouse=True)
def _no_path_extension():
    """`main()` extends the process's `PATH` with the package manager's
    directories (Sprint 8 M3); a test that calls it must not change the real
    environment for the tests after it."""
    from vimdiomas import cli as main_module

    original = main_module.extend_path
    main_module.extend_path = lambda: None
    yield
    main_module.extend_path = original
