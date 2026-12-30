"""Button assignments and macros in the memory of the device."""

import pytest

from open_razer import onboard
from open_razer.hardware import RazerError
from open_razer.onboard_layouts import ONBOARD

M1, M5, DPI_BUTTON = 0xA0, 0xA4, 0x60
A, B = onboard.USAGES["A"], onboard.USAGES["B"]


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(onboard.time, "sleep", lambda _: None)


def writes(bus):
    return [r for _, r in bus.sent if r[7] < 0x80]


def test_reading_changes_nothing(bus, mouse, keyboard):
    assert onboard.read(mouse, DPI_BUTTON) == onboard.dpi(6)
    assert onboard.describe(onboard.read(keyboard, 0x1F)) == "A"
    assert writes(bus) == []


def test_assign_and_reset(bus, mouse):
    onboard.assign(mouse, 0x04, onboard.key(onboard.USAGES["C"], onboard.MODIFIERS["⌘"]))
    report = writes(bus)[0]
    assert (report[1], report[5], report[6], report[7]) == (0x1F, 10, 0x02, 0x0C)
    assert report[8:18] == bytes([1, 4, 0, 2, 2, 8, 6, 0, 0, 0])
    assert onboard.describe(onboard.read(mouse, 0x04)) == "⌘C"
    onboard.reset(mouse, 0x04)
    assert onboard.read(mouse, 0x04) == onboard.mouse(4)


def test_same_function_is_not_written_again(bus, mouse):
    onboard.assign(mouse, DPI_BUTTON, onboard.dpi(6))
    assert writes(bus) == []


@pytest.mark.parametrize("button", [0x01, 0xFF])
def test_left_click_and_unknown_buttons_are_refused(bus, mouse, button):
    with pytest.raises(RazerError):
        onboard.assign(mouse, button, onboard.off())
    assert bus.sent == []


def test_fn_is_refused(bus, keyboard):
    with pytest.raises(RazerError):
        onboard.assign(keyboard, 0x3B, onboard.off())
    assert bus.sent == []


def test_macro_round_trip_and_cleanup(bus, keyboard):
    steps = [("down", A), ("wait", 300), ("up", A), ("wait", 20), ("down", B), ("up", B)]
    onboard.assign_macro(keyboard, M1, steps, times=3)
    function = onboard.read(keyboard, M1)
    assert function[0] == onboard.MACRO_TIMES and function[4] == 3
    assert onboard.read_macro(keyboard, function) == steps
    onboard.assign_macro(keyboard, M1, steps[:1], onboard.MACRO_HOLD)
    assert onboard.read_macro(keyboard, onboard.read(keyboard, M1)) == [("down", A), ("up", A)]
    assert len(bus.macros) == 1
    onboard.reset(keyboard, M1)
    assert bus.macros == {} and onboard.read(keyboard, M1) == onboard.factory(keyboard, M1)


def test_long_macro(keyboard):
    steps = [step for _ in range(60) for step in (("down", A), ("wait", 500), ("up", A))]
    onboard.assign_macro(keyboard, M1, steps)
    assert onboard.read_macro(keyboard, onboard.read(keyboard, M1)) == steps


def test_badly_stored_macro_changes_nothing(bus, keyboard):
    bus.broken_macros = True
    with pytest.raises(RazerError):
        onboard.assign_macro(keyboard, M1, [("down", A)])
    assert onboard.read(keyboard, M1) == onboard.factory(keyboard, M1) and bus.macros == {}


def test_macros_need_a_device_that_stores_them(bus, mouse):
    with pytest.raises(RazerError):
        onboard.assign_macro(mouse, DPI_BUTTON, [("down", A)])
    assert bus.sent == []


@pytest.mark.parametrize("count", range(1, 30))
def test_encoded_length_and_no_stuck_keys(count):
    steps = ([("down", A), ("wait", 256), ("down", B), ("wait", 5), ("up", A)] * 6)[:count]
    data = onboard.encode_steps(steps)
    assert len(data) % 8 == 4
    decoded, held = onboard.decode_steps(data), set()
    for action, value in decoded:
        if action == "down":
            held.add(value)
        elif action == "up":
            held.remove(value)
    assert not held


def test_empty_and_huge_macros_are_refused():
    for steps in ([], [("up", A)], [("down", A), ("up", A)] * 600):
        with pytest.raises(RazerError):
            onboard.encode_steps(steps)


def test_foreign_macro_is_reported(bus, keyboard):
    bus.macros[b"\x12\x34"] = bytearray([0x0A, 1, 0x0A, 1])
    with pytest.raises(RazerError):
        onboard.read_macro(keyboard, bytes([3, 3, 0x12, 0x34, 1, 0, 0]))


def test_reset_all(keyboard):
    onboard.assign(keyboard, M5, onboard.media(onboard.MEDIA_USAGES["Mute"]))
    onboard.reset_all(keyboard)
    assert onboard.read(keyboard, M5) == onboard.factory(keyboard, M5)


def test_layouts_are_complete():
    for known in ONBOARD.values():
        assert set(known["names"]) >= set(known["factory"]) - set(known.get("locked", ()))
        assert all(len(bytes.fromhex(f)) == 7 for f in known["factory"].values())
        assert {k[0] for k in known.get("keys", [])} <= set(known["factory"])


@pytest.mark.parametrize("function,text", [
    (onboard.off(), "Off"), (onboard.key(0, 0x20), "⇧"), (onboard.media(0xCD), "Play / Pause"),
    (onboard.mouse(3), "Middle click"), (onboard.dpi(7), "Previous DPI step"), (onboard.double_click(), "Double click"),
    (bytes([0x99, 0, 0, 0, 0, 0, 0]), "Other function"), (bytes([0x11, 1, 0x20, 0, 0, 0, 0]), "Default")])
def test_descriptions(function, text):
    assert onboard.describe(function) == text
