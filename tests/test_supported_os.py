"""The support gate: macOS, nothing else."""

import platform

import pytest

from vimdiomas import __main__ as entry
from vimdiomas import supported_os


def _fake_system(monkeypatch, system):
    monkeypatch.setattr(platform, "system", lambda: system)


@pytest.mark.parametrize(
    "system, name",
    [
        ("Linux", "Linux"),
        ("Windows", "Windows"),
        ("FreeBSD", "FreeBSD"),
        ("", "an unknown system"),
    ],
)
def test_refusal_names_the_system(monkeypatch, capsys, system, name):
    _fake_system(monkeypatch, system)

    with pytest.raises(SystemExit) as exit_info:
        supported_os.refuse_unless_supported()

    assert exit_info.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"Vimdiomas runs only on macOS. This is {name}.\n"


def test_macos_passes_silently(monkeypatch, capsys):
    _fake_system(monkeypatch, "Darwin")

    supported_os.refuse_unless_supported()

    captured = capsys.readouterr()
    assert captured.out == captured.err == ""


# --- The gate, through main() ---------------------------------------------


@pytest.mark.parametrize("argv", [[], ["compile"], ["doctor"], ["wizard"]])
def test_unsupported_system_refuses_every_command_and_writes_nothing(
    monkeypatch, capsys, tmp_path, argv
):
    _fake_system(monkeypatch, "Linux")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["vimdiomas", *argv])
    from vimdiomas import cli

    def reached(*_args, **_kwargs):
        raise AssertionError("the gate let the command through")

    for name in ("main", "_tui", "_compile", "_doctor", "_run_wizard", "migrate_legacy_paths"):
        monkeypatch.setattr(cli, name, reached)

    with pytest.raises(SystemExit) as exit_info:
        entry.main()

    assert exit_info.value.code == 1
    assert "Vimdiomas runs only on macOS. This is Linux." in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_supported_system_reaches_the_real_main(monkeypatch):
    from vimdiomas import cli

    _fake_system(monkeypatch, "Darwin")
    calls = []
    monkeypatch.setattr(cli, "main", lambda: calls.append("main"))
    # Last of all, and not for real: it would freeze the test run's memory.
    monkeypatch.setattr(entry.gc, "freeze", lambda: calls.append("freeze"))

    entry.main()

    assert calls == ["main", "freeze"]
