from vimdiomas import input_method
from vimdiomas.input_method import LatestSwitch, switch_to


def test_switch_to_passes_the_source_id_through(monkeypatch):
    calls = []
    monkeypatch.setattr(input_method, "switch_input_source", calls.append)

    switch_to("com.apple.inputmethod.SCIM.ITABC")

    assert calls == ["com.apple.inputmethod.SCIM.ITABC"]


def test_switch_to_does_nothing_without_a_configured_source(monkeypatch):
    """An unconfigured language must not reach the platform layer at all —
    that only happens with no enabled input sources, where there is nothing
    to switch to."""
    calls = []
    monkeypatch.setattr(input_method, "switch_input_source", calls.append)

    switch_to("")

    assert calls == []


def test_latest_switch_skips_the_one_that_was_overtaken():
    done = []
    latest = LatestSwitch()
    latest.ask("a")
    latest.ask("b")
    latest.run(done.append)
    latest.run(done.append)

    assert done == ["b"]
