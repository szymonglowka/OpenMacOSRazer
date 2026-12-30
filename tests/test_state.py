"""Shared state, profiles, key mapping and battery history."""

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest

from open_razer import hardware as razer
from open_razer import history
from open_razer import remap
from open_razer import state
from open_razer import settings

HOUR = 3600


def write(name, content):
    with open(os.path.join(settings.CONFIG_DIR, name), "w") as f:
        f.write(content)


@pytest.mark.parametrize("content", ["{broken", "[]", "null", '{"profiles": 3, "effects": {"00B9": 1}}'])
def test_damaged_file_is_harmless(content, mouse):
    write("devices.json", content)
    assert state.profile_names() == []
    assert state.saved_effect(0x00B9, "scroll") == {}
    state.restore_volatile(mouse)
    state.lights_on([mouse])


def test_parallel_changes_are_not_lost():
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: state.remember_effect(i, "all", {"effect": "none"}), range(40)))
    assert len(state.load()["effects"]) == 40


def test_profile_covers_all_devices(mouse, keyboard):
    razer.set_effect(keyboard, "all", "static", (1, 2, 3))
    state.save_profile("Work", [mouse, keyboard])
    razer.set_dpi_stages(mouse, 1, [(400, 400)])
    razer.set_poll_rate(mouse, 125)
    state.apply_profile("Work", [mouse, keyboard])
    assert razer.get_dpi_stages(mouse) == (2, [(800, 800), (3200, 3200)])


def test_saving_again_keeps_disconnected_devices(mouse, keyboard):
    state.save_profile("Work", [mouse, keyboard])
    state.save_profile("Work", [mouse])
    assert set(state.load()["profiles"]["Work"]) == {"00B9", "028D"}


def test_key_colors_belong_to_the_profile(keyboard):
    state.remember_key_colors(keyboard["pid"], {(0, 1): (1, 2, 3)})
    state.remember_effect(keyboard["pid"], "all", {"effect": "custom"})
    razer.set_key_colors(keyboard, {(0, 1): (1, 2, 3)})
    state.save_profile("Keys", [keyboard])
    state.remember_key_colors(keyboard["pid"], {})
    state.apply_profile("Keys", [keyboard])
    assert state.key_colors(keyboard["pid"]) == {(0, 1): (1, 2, 3)}


def test_damaged_profile_reports_an_error(mouse):
    write("devices.json", json.dumps({"profiles": {"X": {"00B9": {
        "dpi": "a", "stages": [], "zones": {"scroll": {"effect": {"effect": "static", "bogus": 1}}}}}}}))
    with pytest.raises(razer.RazerError):
        state.apply_profile("X", [mouse])


def test_lights_stay_remembered_until_the_device_answers(bus, mouse):
    state.lights_off([mouse])
    bus.statuses = [0x05]
    state.lights_on([mouse])
    assert state.load()["dimmed"] == {"00B9": {"scroll": 33}}
    state.lights_on([mouse])
    assert state.load()["dimmed"] == {}
    assert razer.get_brightness(mouse, "scroll") == 33


def test_volatile_settings_are_restored(bus, keyboard, hidutil):
    state.remember_effect(keyboard["pid"], "all", {"effect": "custom"})
    state.set_key_mapping(keyboard["pid"], {"Caps Lock": "Escape"})
    hidutil.clear()
    state.restore_volatile(keyboard)
    assert razer.get_effect(keyboard, "all") == {"effect": "custom"}
    assert len(hidutil) == 1


def test_mapping_only_targets_the_chosen_keyboard(hidutil):
    remap.apply(0x028D, {"Caps Lock": "Escape", "F13": "Mute"})
    command = hidutil[0]
    assert json.loads(command[3]) == {"VendorID": 0x1532, "ProductID": 0x028D}
    assert json.loads(command[5])["UserKeyMapping"] == [
        {"HIDKeyboardModifierMappingSrc": 0x700000039, "HIDKeyboardModifierMappingDst": 0x700000029},
        {"HIDKeyboardModifierMappingSrc": 0x700000068, "HIDKeyboardModifierMappingDst": 0xC000000E2}]


def test_rejected_mapping_is_not_saved(monkeypatch):
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "hidutil")

    monkeypatch.setattr(remap.subprocess, "run", fail)
    with pytest.raises(razer.RazerError):
        state.set_key_mapping(1, {"F1": "Mute"})
    assert state.key_mapping(1) == {}


def test_removing_a_mapping_resets_the_keyboard(hidutil):
    state.set_key_mapping(1, {"F1": "Mute"})
    state.set_key_mapping(1, {})
    assert json.loads(hidutil[-1][5]) == {"UserKeyMapping": []}
    assert state.load()["remap"] == {}


def test_unknown_mapping_entries_are_ignored():
    assert remap.valid({"F1": "Mute", "Zzz": "Mute", "F2": 3}) == {"F1": "Mute"}
    assert remap.valid([1]) == {}


def test_known_key_codes():
    assert [remap.KEYS[k] & 0xFFFF for k in ("A", "Z", "1", "0", "F12", "F13", "Keypad 0", "Left Control")] == [
        0x04, 0x1D, 0x1E, 0x27, 0x45, 0x68, 0x62, 0xE0]


def test_history_skips_repeats_and_drops_old_entries():
    now = 200 * 86400
    history.record(1, 90, False, 0)
    for minute in (0, 5, 10):
        history.record(1, 50, False, now + minute * 60)
    history.record(2, 70, True, now)
    write_ok = history.load(1)
    assert write_ok == [(now, 50, False)]
    history.record(1, 50, False, now + HOUR)
    assert len(history.load(1)) == 2


@pytest.mark.parametrize("points,hours", [
    ([], None),
    ([(0, 50, False)], None),
    ([(0, 50, False), (HOUR, 40, False)], None),                              # too short
    ([(0, 50, False), (10 * HOUR, 49, False)], None),                         # too little change
    ([(0, 50, False), (10 * HOUR, 40, False)], 40),
    ([(0, 90, False), (HOUR, 20, False), (2 * HOUR, 50, False), (12 * HOUR, 40, False)], 40),  # new batteries
    ([(0, 90, False), (HOUR, 60, True), (2 * HOUR, 50, False), (12 * HOUR, 40, False)], 40),   # charged
    ([(0, 50, False), (10 * HOUR, 40, True)], None),                          # charging now
])
def test_time_left(points, hours):
    left = history.seconds_left(points)
    assert left == (None if hours is None else pytest.approx(hours * HOUR))


def test_time_left_in_words():
    assert [history.describe(s) for s in (None, 60, 5 * HOUR, 72 * HOUR)] == [
        "", "about 1 hour left", "about 5 hours left", "about 3 days left"]


def _write(text):
    os.makedirs(settings.CONFIG_DIR, exist_ok=True)
    with open(state._path(), "w") as f:
        f.write(text)


@pytest.mark.parametrize("text", ['{"profiles": {"Game": {}},}', "[" * 100000])
def test_damaged_file_is_kept(text):
    _write(text)
    assert state.profile_names() == []
    state.remember_effect(1, "all", {"effect": "none"})
    assert state.saved_effect(1, "all") == {"effect": "none"}
    with open(state._path() + ".bad") as f:
        assert f.read() == text


def test_unreadable_file_is_not_overwritten(monkeypatch):
    _write("{}")
    monkeypatch.setattr(state, "_read", lambda: (_ for _ in ()).throw(PermissionError("no")))
    with pytest.raises(razer.RazerError):
        state.remember_effect(1, "all", {})


def test_wrong_types_in_the_file(mouse):
    pid = f"{mouse['pid']:04X}"
    _write(json.dumps({"dimmed": {pid: [1]}, "effects": {pid: {"scroll": {"effect": "static", "color": "red"}}},
                       "profiles": {"A": {pid: {"zones": [1]}}, "B": 3}}))
    assert state.saved_effect(mouse["pid"], "scroll") == {"effect": "static"}
    state.lights_on([mouse])
    state.apply_profile("A", [mouse])
    state.apply_profile("B", [mouse])
    _write(json.dumps({"dimmed": {pid: {"scroll": "x"}}}))
    state.lights_on([mouse])
    assert razer.get_brightness(mouse, "scroll") == 100
