"""Hypershift, app profiles, Mac actions, the battery on the keyboard, backups and updates."""

import json
import subprocess
from types import SimpleNamespace

import pytest

from open_razer import actions, backup, dpi_popup, key_battery, onboard, settings, state, updates
from open_razer import hardware as razer

BACK, FORWARD, M1 = 0x04, 0x05, 0xA0
A, B = onboard.USAGES["A"], onboard.USAGES["B"]
STEPS = [("down", A), ("wait", 300), ("up", A)]


# --- Layers and temporary functions ---

def test_layers_are_separate(mouse):
    onboard.assign(mouse, BACK | onboard.SHIFT, onboard.key(A))
    assert onboard.read(mouse, BACK) == onboard.factory(mouse, BACK)
    assert onboard.describe(onboard.read(mouse, BACK | onboard.SHIFT)) == "A"
    onboard.reset(mouse, BACK | onboard.SHIFT)
    assert onboard.read(mouse, BACK | onboard.SHIFT) == onboard.off()


def test_macros_of_both_layers_do_not_collide(bus, keyboard):
    onboard.assign_macro(keyboard, M1, STEPS)
    onboard.assign_macro(keyboard, M1 | onboard.SHIFT, [("down", B), ("up", B)])
    onboard.assign_macro(keyboard, M1, [("down", B)])
    assert onboard.read_macro(keyboard, onboard.read(keyboard, M1 | onboard.SHIFT)) == [("down", B), ("up", B)]
    onboard.reset_all(keyboard)
    assert not bus.macros


def test_locked_key_stays_locked_with_shift(keyboard):
    with pytest.raises(razer.RazerError):
        onboard.assign(keyboard, 0x3B | onboard.SHIFT, onboard.off())


def test_captured_buttons_can_be_restored(bus, keyboard):
    onboard.assign(keyboard, 0xA1, onboard.media(0xCD))
    onboard.assign_macro(keyboard, M1, STEPS, onboard.MACRO_TIMES, 3)
    saved = json.loads(json.dumps(onboard.capture(keyboard)))
    onboard.reset_all(keyboard)
    onboard.assign(keyboard, 0xA2, onboard.off())
    onboard.restore(keyboard, saved)
    assert onboard.capture(keyboard).keys() == saved.keys()
    function = onboard.read(keyboard, M1)
    assert onboard.read_macro(keyboard, function) == STEPS and function[4] == 3


@pytest.mark.parametrize("entry", [{}, {"function": "zz"}, {"function": "01"}, {"function": "03034fa0010000"},
                                   {"function": "03034fa0010000", "steps": [["down", 999]]}])
def test_damaged_buttons_change_nothing(keyboard, entry):
    onboard.assign(keyboard, 0xA1, onboard.media(0xCD))
    with pytest.raises(razer.RazerError, match="damaged"):
        state.apply(keyboard, {"buttons": {"0A0": entry}})
    assert onboard.describe(onboard.read(keyboard, 0xA1)) == "Play / Pause"


# --- Profiles for apps ---

def test_app_profile_is_temporary(mouse):
    onboard.assign(mouse, BACK, onboard.media(0xCD))
    before = state.capture(mouse)
    razer.set_dpi(mouse, 800)
    onboard.assign(mouse, FORWARD, onboard.key(A))
    state.save_profile("Game", [mouse])
    onboard.reset(mouse, FORWARD)
    state.apply(mouse, before)

    state.use_app_profile("Game", [mouse])
    state.use_app_profile("Game", [mouse])  # e.g. after the mouse was reconnected
    assert state.is_switched() and razer.get_dpi(mouse) == (800, 800)
    assert onboard.read(mouse, FORWARD, onboard.LIVE) == onboard.key(A)
    assert onboard.read(mouse, FORWARD) == onboard.factory(mouse, FORWARD)  # the memory is untouched

    state.end_app_profile([mouse])
    assert not state.is_switched() and state.capture(mouse) == before
    assert onboard.read(mouse, FORWARD, onboard.LIVE) == onboard.factory(mouse, FORWARD)
    assert onboard.read(mouse, BACK, onboard.LIVE) == onboard.media(0xCD)


def test_app_profile_writes_only_differences(bus, mouse):
    state.save_profile("Same", [mouse])
    bus.sent.clear()
    state.use_app_profile("Same", [mouse])
    state.end_app_profile([mouse])
    assert all(report[7] >= 0x80 for _, report in bus.sent)


def test_app_profile_gives_the_key_colors_back(keyboard):
    state.remember_key_colors(keyboard["pid"], {(1, 1): (1, 2, 3)})
    state.remember_effect(keyboard["pid"], "all", {"effect": "custom"})
    state.save_profile("Red", [keyboard])
    state.remember_key_colors(keyboard["pid"], {(2, 2): (9, 9, 9)})
    state.use_app_profile("Red", [keyboard])
    assert state.key_colors(keyboard["pid"]) == {(1, 1): (1, 2, 3)}
    state.end_app_profile([keyboard])
    assert state.key_colors(keyboard["pid"]) == {(2, 2): (9, 9, 9)}


def test_end_waits_for_a_device_that_does_not_answer(bus, mouse):
    state.save_profile("Game", [mouse])
    razer.set_dpi(mouse, 800)
    state.use_app_profile("Game", [mouse])
    bus.statuses = [0x04] * 3000
    state.end_app_profile([mouse])
    assert state.is_switched()
    bus.statuses = []
    state.end_app_profile([mouse])
    assert not state.is_switched() and razer.get_dpi(mouse) == (800, 800)


# --- Mac actions ---

def test_action_of_a_mouse_button(mouse):
    action = {"kind": "app", "value": "com.apple.Notes", "name": "Notes"}
    actions.assign(mouse, BACK, action)
    function = onboard.read(mouse, BACK)
    assert onboard.describe(function) == "⌃⌥⇧F13"
    assert actions.describe(actions.find(mouse, BACK, function)) == "Open Notes"
    assert actions.texts(mouse, {BACK: function, FORWARD: onboard.mouse(5)}) == {BACK: "Open Notes", FORWARD: "Forward"}
    actions.assign(mouse, BACK, {**action, "value": "com.apple.TextEdit"})
    assert list(actions.load()) == [0]  # the same combination is used again
    actions.forget(mouse, BACK)
    assert actions.load() == {}


def test_text_on_a_keyboard_is_pasted_by_the_keyboard(keyboard):
    actions.assign(keyboard, M1, {"kind": "text", "value": "Hello", "name": "Hello"})
    steps = onboard.read_macro(keyboard, onboard.read(keyboard, M1))
    assert steps[-3:] == [("wait", 20), ("up", onboard.USAGES["V"]), ("up", onboard.USAGES["Left Command (Win)"])]
    assert ("down", onboard.USAGES["F13"]) in steps


@pytest.mark.parametrize("value", ["", "  ", "--help"])
def test_action_needs_a_value(mouse, value):
    with pytest.raises(razer.RazerError):
        actions.assign(mouse, BACK, {"kind": "shortcut", "value": value, "name": ""})
    assert onboard.read(mouse, BACK) == onboard.factory(mouse, BACK)


def test_damaged_actions_are_ignored():
    state.replace({"actions": {"0": {"kind": "shell", "value": "rm"}, "x": {"kind": "app", "value": "a"},
                               "99": {"kind": "app", "value": "a"}, "1": {"kind": "app", "value": "-a"},
                               "2": {"kind": "app", "value": 5}}})
    assert actions.load() == {}


def test_actions_never_use_a_shell(monkeypatch):
    calls = []
    monkeypatch.setattr(actions.subprocess, "Popen", lambda command, **options: calls.append((command, options)))
    actions.run({"kind": "shortcut", "value": "a; rm"}, None)
    actions.run({"kind": "app", "value": "com.x"}, None)
    assert [c for c, _ in calls] == [["/usr/bin/shortcuts", "run", "a; rm"], ["/usr/bin/open", "-b", "com.x"]]
    assert not any("shell" in options for _, options in calls)


@pytest.fixture
def board(monkeypatch):
    """A real clipboard, but not the one of the user."""
    from AppKit import NSPasteboard
    board = NSPasteboard.pasteboardWithUniqueName()
    monkeypatch.setattr(actions, "_clipboard", lambda: board)
    yield board
    board.releaseGlobally()


@pytest.mark.parametrize("pid,left", [(0x028D, "old"), (0x00B9, "second")])
def test_clipboard_comes_back_when_the_keyboard_pastes(board, pid, left):
    text = "public.utf8-plain-text"
    actions._copy("old")
    board.addTypes_owner_(["public.png"], None)
    board.setData_forType_(b"picture", "public.png")
    waiting = []

    def later(seconds, func, *args):
        waiting.append((func, args))
    actions.run({"kind": "text", "value": "first", "pid": pid}, later)
    actions.run({"kind": "text", "value": "second", "pid": pid}, later)
    assert board.stringForType_(text) == "second"
    for func, args in waiting:
        func(*args)
    assert board.stringForType_(text) == left
    assert (board.dataForType_("public.png") is not None) == (left == "old")


# --- DPI popup ---

@pytest.mark.parametrize("report,dpi", [
    (bytes.fromhex("0502190019000000"), 6400), (bytes.fromhex("0531520000000000"), None),
    (bytes.fromhex("0502"), None), (b"", None), (bytes.fromhex("0502ffffffff"), None),
    (bytes.fromhex("01020190"), None)])
def test_dpi_report(report, dpi):
    assert dpi_popup.parse(report, 18000) == dpi


# --- Battery on the keyboard ---

def test_battery_keys(keyboard):
    colors = key_battery.with_battery({(0, 0): (1, 1, 1)}, keyboard["spec"]["frame"], 50)
    lit = [cell for cell, color in colors.items() if color == key_battery.color_of(50)]
    assert len(lit) == 6 and colors[0, 0] == (1, 1, 1) and lit[0] == (0, 3)


def test_battery_does_not_replace_an_animation(bus, keyboard):
    state.remember_effect(keyboard["pid"], "all", {"effect": "spectrum"})
    bus.sent.clear()
    assert not key_battery.show(keyboard, 50) and all(report[7] >= 0x80 for _, report in bus.sent)
    state.remember_effect(keyboard["pid"], "all", {"effect": "static", "color": [0, 0, 9]})
    assert key_battery.show(keyboard, 50)
    key_battery.hide(keyboard)
    assert razer.get_effect(keyboard, "all")["effect"] == "static"


def test_flash_brings_the_effect_back(monkeypatch, keyboard):
    monkeypatch.setattr(key_battery, "time", SimpleNamespace(sleep=lambda _: None))
    razer.set_effect(keyboard, "all", "spectrum")
    key_battery.flash(keyboard)
    assert razer.get_effect(keyboard, "all")["effect"] == "spectrum"


# --- Library, backup, updates ---

def test_macro_library():
    state.save_macro("Hi", [("down", A)])
    assert state.macros() == {"Hi": [("down", A), ("up", A)]}
    state.replace({"macros": {"Bad": {"steps": [["jump", 1]]}}})
    assert state.macros() == {}


def test_backup_round_trip(mouse, keyboard):
    onboard.assign(mouse, BACK, onboard.key(A))
    onboard.assign_macro(keyboard, M1, STEPS)
    state.save_macro("Hi", STEPS)
    settings.Settings().set("lights_off_idle", 5)
    text = backup.create([mouse, keyboard])
    onboard.reset_all(mouse)
    onboard.reset_all(keyboard)
    state.delete_macro("Hi")
    settings.Settings().set("lights_off_idle", 30)
    assert len(backup.restore(backup.parse(text), [mouse, keyboard])) == 2
    assert onboard.read(mouse, BACK) == onboard.key(A)
    assert onboard.read_macro(keyboard, onboard.read(keyboard, M1)) == STEPS
    assert list(state.macros()) == ["Hi"] and settings.Settings().get("lights_off_idle") == 5


@pytest.mark.parametrize("text", ["", "[]", "{}", "[" * 100000, '{"format": "open-razer-backup", "version": 1}'])
def test_other_files_are_no_backup(text):
    with pytest.raises(razer.RazerError, match="not a backup"):
        backup.parse(text)


@pytest.mark.parametrize("tag,expected", [("v99.0.0", "99.0.0"), ("v1.0.0", None), ("nightly", None)])
def test_newer_version(monkeypatch, tag, expected):
    monkeypatch.setattr(updates.subprocess, "run", lambda *a, **k: SimpleNamespace(
        stdout=json.dumps({"tag_name": tag}).encode()))
    assert updates.newer_version() == expected


def test_update_check_without_network(monkeypatch):
    def fail(*args, **options):
        raise subprocess.CalledProcessError(6, "curl")
    monkeypatch.setattr(updates.subprocess, "run", fail)
    with pytest.raises(razer.RazerError):
        updates.newer_version()


# --- More about app profiles ---

def test_profile_without_buttons_leaves_them_alone(mouse):
    onboard.assign(mouse, BACK, onboard.media(0xCD))
    state.replace({"profiles": {"Old": {"00B9": {"dpi": [800, 800]}}}})
    state.use_app_profile("Old", [mouse])
    assert onboard.read(mouse, BACK, onboard.LIVE) == onboard.media(0xCD)


def test_from_one_app_to_another(mouse, keyboard):
    """The second profile knows only the keyboard, so the mouse goes back to normal."""
    state.save_profile("Keyboard only", [keyboard])
    razer.set_dpi(mouse, 800)
    onboard.assign(mouse, BACK, onboard.key(A))
    state.save_profile("Both", [mouse, keyboard])
    onboard.reset(mouse, BACK)
    razer.set_dpi(mouse, 3200)
    state.use_app_profile("Both", [mouse, keyboard])
    assert razer.get_dpi(mouse) == (800, 800)
    state.use_app_profile("Keyboard only", [mouse, keyboard])
    assert razer.get_dpi(mouse) == (3200, 3200)
    assert onboard.read(mouse, BACK, onboard.LIVE) == onboard.factory(mouse, BACK)
    state.end_app_profile([mouse, keyboard])
    assert not state.is_switched()


def test_profile_saved_while_the_keys_show_the_battery(keyboard):
    state.remember_effect(keyboard["pid"], "all", {"effect": "static", "color": [0, 0, 9]})
    key_battery.show(keyboard, 50)
    assert state.capture(keyboard)["zones"]["all"]["effect"]["effect"] == "static"


def test_answer_for_another_program_is_read_again(monkeypatch, mouse):
    real, calls = razer.query_all, []

    def mixed(*args):
        calls.append(1)
        answers = real(*args)
        return answers[::-1] if len(calls) == 1 else answers
    monkeypatch.setattr(razer, "query_all", mixed)
    assert onboard.read_many(mouse, [BACK, FORWARD])[BACK] == onboard.factory(mouse, BACK)
    assert len(calls) == 2


# --- Found in the review of 1.5.0 ---

def test_same_macro_with_another_mode_survives(bus, keyboard):
    onboard.assign_macro(keyboard, M1, STEPS, onboard.MACRO_TIMES, 3)
    saved = onboard.capture(keyboard)
    onboard.assign_macro(keyboard, M1, STEPS, onboard.MACRO_TIMES, 1)
    onboard.restore(keyboard, saved)
    function = onboard.read(keyboard, M1)
    assert function[4] == 3 and onboard.read_macro(keyboard, function) == STEPS


def test_macro_of_another_app_is_left_alone(bus, keyboard):
    onboard.assign_macro(keyboard, M1, STEPS)
    function = onboard.read(keyboard, M1)
    bus.macros[function[2:4]][0] = 0x77  # an action this app does not know
    state.save_profile("P", [keyboard])
    state.apply_profile("P", [keyboard])
    assert onboard.read(keyboard, M1) == function and bus.macros


def test_half_a_macro_is_never_saved(monkeypatch, keyboard):
    onboard.assign_macro(keyboard, M1, [("down", A), ("up", A)] * 60)
    real = razer.query

    def query(device, report, desc):
        return None if desc == "read_macro" and report[10:14] != bytes(4) else real(device, report, desc)
    monkeypatch.setattr(razer, "query", query)
    with pytest.raises(razer.RazerError):
        state.save_profile("P", [keyboard])
    assert state.profile_names() == []


def test_silent_device_is_not_switched(bus, monkeypatch, mouse):
    razer.set_dpi(mouse, 800)
    state.save_profile("Game", [mouse])
    razer.set_dpi(mouse, 3200)
    real = razer.query
    monkeypatch.setattr(razer, "query", lambda d, r, desc: (d.update(_diag_last_ok=False, _diag_last_status=4), None)[1]
                        if desc == "get_dpi" else real(d, r, desc))
    assert state.use_app_profile("Game", [mouse]) is False and not state.is_switched()
    monkeypatch.setattr(razer, "query", real)
    assert razer.get_dpi(mouse) == (3200, 3200)
    assert state.use_app_profile("Game", [mouse]) and razer.get_dpi(mouse) == (800, 800)


def test_interrupted_switch_is_undone(monkeypatch, mouse):
    onboard.assign(mouse, BACK, onboard.key(A))
    onboard.assign(mouse, FORWARD, onboard.key(B))
    state.save_profile("Game", [mouse])
    onboard.reset_all(mouse)
    real, calls = onboard._write, []

    def write(*args):
        calls.append(1)
        if len(calls) == 2:
            raise razer.RazerError("gone")
        real(*args)
    monkeypatch.setattr(onboard, "_write", write)
    assert not state.use_app_profile("Game", [mouse])
    assert state.use_app_profile("Game", [mouse])
    state.end_app_profile([mouse])
    assert not state.is_switched()
    for button in (BACK, FORWARD):
        assert onboard.read(mouse, button, onboard.LIVE) == onboard.factory(mouse, button)


def test_actions_travel_with_profiles(mouse):
    notes, safari = ({"kind": "app", "value": v, "name": v} for v in ("notes", "safari"))
    actions.assign(mouse, BACK, notes)
    state.save_profile("G", [mouse])
    onboard.reset(mouse, BACK)
    actions.forget(mouse, BACK)
    actions.assign(mouse, FORWARD, safari)  # takes the combination that Back had

    def started(button, profile):
        function = onboard.read(mouse, button, profile)
        return next((a["value"] for a in actions.load().values() if a["function"] == function.hex()), None)
    state.use_app_profile("G", [mouse])
    assert started(BACK, onboard.LIVE) == "notes" and started(FORWARD, onboard.LIVE) is None
    assert started(FORWARD, onboard.STORED) == "safari"
    state.end_app_profile([mouse])
    assert [a["value"] for a in actions.load().values()] == ["safari"]
    assert started(FORWARD, onboard.LIVE) == "safari"
    state.apply_profile("G", [mouse])
    assert started(BACK, onboard.STORED) == "notes" and len(actions.load()) == 1


def test_profile_chosen_by_hand_during_a_game_stays(mouse):
    razer.set_dpi(mouse, 800)
    onboard.assign(mouse, BACK, onboard.key(A))
    state.save_profile("Game", [mouse])
    razer.set_dpi(mouse, 1600)
    onboard.reset(mouse, BACK)
    state.save_profile("Mine", [mouse])
    razer.set_dpi(mouse, 3200)
    state.use_app_profile("Game", [mouse])
    state.apply_profile("Mine", [mouse])
    state.end_app_profile([mouse])
    assert razer.get_dpi(mouse) == (1600, 1600)
    assert onboard.read(mouse, BACK, onboard.LIVE) == onboard.factory(mouse, BACK)


def test_partial_backup_erases_nothing(mouse):
    state.save_macro("Hi", STEPS)
    backup.restore(backup.parse(json.dumps({"format": backup.FORMAT, "version": 1, "settings": {}, "devices": {},
                                            "state": {"profiles": None}})), [mouse])
    assert list(state.macros()) == ["Hi"]


@pytest.mark.parametrize("name,action", [
    ("0", {"kind": [], "value": "x", "pid": 1, "button": 1}), ("9" * 5000, {"kind": "app", "value": "x"}),
    ("0", {"kind": "app", "value": "x", "pid": 1, "button": []}), ("0", {"kind": "app", "value": "x", "name": 5})])
def test_damaged_action_cannot_stop_the_app(mouse, name, action):
    state.replace({"actions": {name: action}})
    assert actions.load() == {} and actions.texts(mouse, {BACK: onboard.key(A)}) == {BACK: "A"}


def test_refused_setting_does_not_keep_the_game_buttons(mouse):
    onboard.assign(mouse, BACK, onboard.key(A))
    state.save_profile("Game", [mouse])
    onboard.reset(mouse, BACK)
    state.use_app_profile("Game", [mouse])
    with state._change() as data:
        data["before"]["00B9"]["poll_rate"] = 7
    state.end_app_profile([mouse])
    assert onboard.read(mouse, BACK, onboard.LIVE) == onboard.factory(mouse, BACK) and not state.is_switched()


def test_app_profiles_do_not_store_the_dpi(bus, mouse):
    razer.set_dpi(mouse, 800)
    state.save_profile("Game", [mouse])
    razer.set_dpi(mouse, 3200)
    bus.sent.clear()
    state.use_app_profile("Game", [mouse])
    state.end_app_profile([mouse])
    assert [r[8] for _, r in bus.sent if r[6] == 0x04 and r[7] == 0x05] == [0, 0]
