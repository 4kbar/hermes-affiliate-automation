import json

import pytest

from src.affiliate_automation.services.ads_control.kill_switch import KillSwitch, KillSwitchError


def test_missing_file_counts_as_engaged(tmp_path):
    status = KillSwitch(tmp_path / "kill.json").status()
    assert status["engaged"] is True
    assert "missing" in status["reason"]


@pytest.mark.parametrize("content", ["not json", "[]", '{"engaged": "false"}', "{}", '{"engaged": null}'])
def test_unreadable_or_ambiguous_file_counts_as_engaged(tmp_path, content):
    path = tmp_path / "kill.json"
    path.write_text(content, encoding="utf-8")
    assert KillSwitch(path).is_engaged() is True


def test_release_and_engage_round_trip(tmp_path):
    switch = KillSwitch(tmp_path / "nested" / "kill.json")
    switch.set(engaged=False, actor="akbar", reason="pilot siap")
    assert switch.is_engaged() is False
    assert switch.status()["changed_by"] == "akbar"
    switch.set(engaged=True, actor="akbar", reason="darurat")
    status = switch.status()
    assert status["engaged"] is True and status["reason"] == "darurat"
    assert json.loads((tmp_path / "nested" / "kill.json").read_text(encoding="utf-8"))["engaged"] is True


@pytest.mark.parametrize("actor,reason", [("", "x"), ("akbar", " "), (None, "x")])
def test_change_requires_actor_and_reason(tmp_path, actor, reason):
    switch = KillSwitch(tmp_path / "kill.json")
    with pytest.raises(KillSwitchError):
        switch.set(engaged=False, actor=actor, reason=reason)
    assert switch.is_engaged() is True
