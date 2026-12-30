"""Hypershift, app profiles, Mac actions, the battery on the keyboard, backups and updates."""

import json
import os
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

from open_razer import actions, backup, claude_code, dpi_popup, keyboard_show, onboard, recipes, settings, state
from open_razer import hardware as razer
from open_razer import updates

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


# --- The keyboard show ---

BLUE_KEYS = {"effect": "static", "color": [0, 0, 9]}
F1, NUMBER_1, KEY_M1 = (0, 3), (1, 2), (1, 0)


@pytest.fixture
def show(keyboard):
    razer.set_effect(keyboard, "all", "spectrum")
    show = keyboard_show.Show(settings.Settings(), threading.Lock())
    show.connected([keyboard], [keyboard["pid"]])
    return show


def test_battery_on_the_function_keys(show, bus, keyboard):
    """Also if the user never chose an effect in this app."""
    razer.set_effect(keyboard, "all", "static", (0, 0, 9))
    show.settings.set("key_battery", "always")
    show.level = 50
    for now in (0, 1):
        show.step(now)
        picture = show._last[keyboard["pid"]]
        assert picture[F1] == keyboard_show.LIME and picture[0, 14] == (0, 0, 0) and picture[3, 5] == (0, 0, 9)
        show.redraw()
    assert razer.get_effect(keyboard, "all") == {"effect": "custom"}
    show.settings.set("key_battery", "off")
    show.step(2)
    assert razer.get_effect(keyboard, "all")["effect"] == "static"


def test_nothing_to_show_writes_nothing(show, bus):
    bus.sent.clear()
    show.step(0)
    assert not bus.sent


def test_lights_stay_off(show, bus):
    show.countdown, show.dark = (0, 100), lambda: True
    bus.sent.clear()
    show.step(1)
    assert not bus.sent


def test_countdown(show, keyboard):
    state.remember_effect(keyboard["pid"], "all", BLUE_KEYS)
    razer.set_effect(keyboard, "all", **BLUE_KEYS)
    show.countdown = (0, 1000)
    show.step(1)
    assert show._last[keyboard["pid"]][NUMBER_1] == keyboard_show.LIME
    show.step(500)
    picture = show._last[keyboard["pid"]]
    assert picture[1, 6] == keyboard_show.LIME and picture[1, 7] == keyboard_show.OFF
    show.step(990.6)
    assert show._last[keyboard["pid"]][NUMBER_1] == keyboard_show.RED
    show.step(1001)
    assert not show._last and razer.get_effect(keyboard, "all")["effect"] == "static"


def test_flash_brings_the_effect_back(monkeypatch, show, keyboard):
    monkeypatch.setattr(keyboard_show.time, "sleep", lambda _: None)
    razer.set_effect(keyboard, "all", "spectrum")
    show.flash()
    show.step(0)
    assert razer.get_effect(keyboard, "all")["effect"] == "spectrum"


def test_lights_after_a_crash(show, keyboard):
    state.remember_effect(keyboard["pid"], "all", BLUE_KEYS)
    razer.set_effect(keyboard, "all", **BLUE_KEYS)
    show.countdown = (0, 1000)
    show.step(1)
    new = keyboard_show.Show(settings.Settings(), threading.Lock())
    new.connected([keyboard], [keyboard["pid"]])
    assert razer.get_effect(keyboard, "all")["effect"] == "static"


def signal(name="a", **data):
    os.makedirs(keyboard_show.signals_dir(), exist_ok=True)
    with open(os.path.join(keyboard_show.signals_dir(), name + ".json"), "w") as f:
        json.dump(data, f)


def test_signal_lights_a_key_that_opens_a_page(show, keyboard):
    now = time.time()
    signal(key="M1", color="#ff0000", open="https://example.com/1")
    show.step(now)
    assert show._last[keyboard["pid"]][KEY_M1] == (255, 0, 0)
    assert onboard.read(keyboard, M1, onboard.LIVE) == actions.slot_function(27)
    assert onboard.read(keyboard, M1) == onboard.factory(keyboard, M1)
    show.step(now + keyboard_show.SIGNAL_LIFE + 5)  # nobody renews it
    assert onboard.read(keyboard, M1, onboard.LIVE) == onboard.factory(keyboard, M1) and not show._last


@pytest.mark.parametrize("data", [{}, {"key": 1, "color": "#fff000"}, {"key": "M1", "color": "red"},
                                  {"key": "M1", "color": "#ffff"}, {"key": "M1", "color": 5}])
def test_damaged_signals_are_ignored(data):
    signal(**data)
    assert keyboard_show.read_signals(time.time()) == []


def test_signal_opens_only_web_pages():
    signal(key="M1", color="#ff0000", open="file:///Applications/Calculator.app")
    assert keyboard_show.read_signals(time.time())[0]["open"] == ""


def test_every_wheel_function_exists(keyboard):
    for _, functions in keyboard_show.WHEELS.values():
        for name, signs in functions or ():
            assert keyboard_show.shortcut(name, signs)


def test_wheel_follows_the_app(show, keyboard):
    state.set_app_rules({"x.browser": {"name": "Browser", "profile": "", "wheel": "tabs"}})
    show.front = "x.browser"
    show.step(0)
    assert onboard.describe(onboard.read(keyboard, 0xCC, onboard.LIVE)) == "⌃Tab"
    assert onboard.read(keyboard, 0xCC) == onboard.factory(keyboard, 0xCC)
    show.front = "x.other"
    show.step(1)
    assert onboard.read(keyboard, 0xCC, onboard.LIVE) == onboard.factory(keyboard, 0xCC)


# --- Claude Code ---

@pytest.fixture
def claude(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude config"))
    os.makedirs(tmp_path / "claude config")
    return tmp_path / "claude config" / "settings.json"


def run_hook(event, session="abc-1", **data):
    config = json.load(open(claude_code.config_path()))
    command = config["hooks"][event][-1]["hooks"][0]["command"]
    subprocess.run(["/bin/sh", "-c", command], check=True,
                   input=json.dumps({"session_id": session, "prompt": 'a "session_id":"fake" b', **data}).encode())


def test_claude_hooks_keep_everything_else(claude):
    other = {"hooks": [{"type": "command", "command": "mine"}]}
    config = {"model": "x", "hooks": {"Stop": [other], "PreToolUse": [other]}, "ł": 1}
    claude.write_text(json.dumps(config))
    claude_code.connect()
    claude_code.connect()  # nothing twice
    connected = json.loads(claude.read_text())
    assert connected["hooks"]["Stop"][0] == other and len(connected["hooks"]["Stop"]) == 2
    claude_code.disconnect()
    assert json.loads(claude.read_text()) == config


@pytest.mark.parametrize("text", ["{broken", "[]", '{"hooks": []}', '{"hooks": {"Stop": 5}}'])
def test_damaged_claude_settings_are_not_touched(claude, text):
    claude.write_text(text)
    with pytest.raises(razer.RazerError):
        claude_code.connect()
    assert claude.read_text() == text


def test_claude_status_from_real_hooks(claude):
    claude_code.connect()
    run_hook("UserPromptSubmit")
    now = time.time()
    assert claude_code.status(now, 3) == "working"
    run_hook("PermissionRequest", session="other")
    assert claude_code.status(now, 3) == "waiting"
    run_hook("SessionEnd", session="other")
    run_hook("Stop")
    assert claude_code.status(time.time(), 3) == "done" and claude_code.status(time.time() + 5, 3) is None


LS = {"command": "ls"}


def ask(session="abc-1", tool="Bash", tool_input=None):
    """Claude Code asks for permission; the script runs until it is answered."""
    config = json.load(open(claude_code.config_path()))
    command = config["hooks"]["PermissionRequest"][-1]["hooks"][0]["command"]
    process = subprocess.Popen(["/bin/sh", "-c", command], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    process.stdin.write(json.dumps({"session_id": session, "tool_name": tool, "tool_input": tool_input or LS}))
    process.stdin.close()
    return process


def wait_for(condition):
    end = time.time() + 5
    while not condition() and time.time() < end:
        time.sleep(0.02)
    return condition()


@pytest.fixture
def asking(claude, show):
    claude_code.connect()
    show.settings.set("claude_keys", "asks")
    show.front = "com.anthropic.claudefordesktop"
    show.step(time.time())  # tells the script that somebody can answer
    processes = []

    def start(**options):
        processes.append(ask(**options))
        return processes[-1]
    yield start
    for process in processes:
        process.kill()
        process.wait()


@pytest.mark.parametrize("slot,behavior", [(27, "allow"), (28, "deny")])
def test_answer_claude_from_the_keyboard(asking, show, keyboard, slot, behavior):
    process = asking()
    assert wait_for(lambda: claude_code.request(time.time()))
    now = time.time()
    show.step(now)
    assert show._last[keyboard["pid"]][KEY_M1] == keyboard_show.GREEN
    assert onboard.read(keyboard, M1, onboard.LIVE) == actions.slot_function(27)
    assert show.pressed(slot, now + 0.1) is None  # too quick, nobody can have read the question
    assert process.poll() is None
    assert show.pressed(slot, now + 1) is None
    output = json.loads(process.stdout.read())["hookSpecificOutput"]
    assert output["hookEventName"] == "PermissionRequest" and output["decision"]["behavior"] == behavior
    show.step(time.time())
    assert onboard.read(keyboard, M1, onboard.LIVE) == onboard.factory(keyboard, M1) and not show._last


@pytest.mark.parametrize("event", ["PostToolUse", "PostToolUseFailure", "Stop"])
def test_answer_on_the_screen_ends_the_wait(asking, event):
    process = asking()
    assert wait_for(lambda: claude_code.request(time.time()))
    run_hook("PostToolUse", tool_name="Bash", tool_input={"command": "other"})  # at the same time
    time.sleep(0.6)
    assert process.poll() is None and claude_code.request(time.time())
    run_hook(event, tool_name="Bash", tool_input=LS)
    assert process.wait(5) == 0 and process.stdout.read() == "" and claude_code.request(time.time()) is None


def test_no_answer_if_it_is_not_clear_which(asking, show, keyboard):
    asking()
    asking(session="other")
    assert wait_for(lambda: len([n for n in os.listdir(claude_code._dir()) if n.endswith(".answer")]) == 2)
    time.sleep(0.1)
    show.step(time.time())
    assert show.pressed(27, time.time() + 1) == claude_code.NEEDS_INPUT and show.pressed(28, time.time() + 1) is None


def test_no_answer_while_another_app_is_in_front(asking, show):
    process = asking()
    assert wait_for(lambda: claude_code.request(time.time()))
    show.front = "x.game"
    show.step(time.time())
    assert show.pressed(27, time.time() + 1) == claude_code.NEEDS_INPUT  # shows the question instead
    assert process.poll() is None


def test_questions_with_choices_are_left_to_the_screen(asking):
    process = asking(tool="AskUserQuestion")
    assert process.wait(5) == 0 and process.stdout.read() == "" and claude_code.status(time.time(), 3) == "waiting"


def test_claude_does_not_wait_without_the_app(claude):
    claude_code.connect()
    process = ask()
    assert process.wait(5) == 0 and process.stdout.read() == ""


def test_claude_stops_the_script_after_an_answer_on_the_screen(asking):
    process = asking()
    assert wait_for(lambda: claude_code.request(time.time()))
    process.kill()
    later = time.time() + claude_code.REQUEST_LIFE + 1
    assert claude_code.request(later) is None and claude_code.status(later, 3) is None


@pytest.mark.parametrize("session", ["abc-1", "other"])
@pytest.mark.parametrize("tool", ["AskUserQuestion", "ExitPlanMode"])
def test_no_answer_while_another_question_is_on_the_screen(asking, show, session, tool):
    assert asking(session=session, tool=tool).wait(5) == 0
    process = asking()
    assert wait_for(lambda: len(claude_code._look(time.time())[1]) == 2)
    now = time.time()
    show.step(now)
    assert show.pressed(28, now + 1) is None and show.pressed(27, now + 1) == claude_code.NEEDS_INPUT
    assert process.poll() is None
    run_hook("PostToolUse", session=session, tool_name=tool, tool_input=LS)
    assert claude_code.request(time.time())


def test_names_inside_the_question_do_not_count(asking):
    asking(tool="mcp__x", tool_input={"session_id": "fake", "tool_name": "AskUserQuestion", "a": 'x "session_id":"b"'})
    assert wait_for(lambda: claude_code.request(time.time())).startswith("abc-1.")


def test_no_answer_while_the_lights_are_off(asking, show, keyboard):
    process, dark = asking(), [True]
    show.dark = lambda: dark[0]
    assert wait_for(lambda: claude_code.request(time.time()))
    now = time.time()
    show.step(now)
    assert onboard.read(keyboard, M1, onboard.LIVE) == onboard.factory(keyboard, M1)
    dark[0] = False
    show.pressed(27, now + 1)
    assert process.poll() is None
    show.step(now + 1)
    assert show.pressed(27, now + 1.2) is None and process.poll() is None  # shown only now
    show.pressed(27, now + 2)
    assert process.wait(5) == 0


def test_no_answer_if_the_question_could_not_be_drawn(asking, show, monkeypatch):
    def fail(*_):
        raise razer.RazerError("no answer")
    process = asking()
    assert wait_for(lambda: claude_code.request(time.time()))
    monkeypatch.setattr(razer, "set_key_colors", fail)
    now = time.time()
    show.step(now)
    assert show.pressed(27, now + 1) is None and process.poll() is None


def test_new_function_of_a_borrowed_key_stays(show, keyboard):
    signal(key="M1", color="#ff0000", open="https://example.com/1")
    now = time.time()
    show.step(now)
    onboard.assign(keyboard, M1, onboard.key(A))
    show.step(now + keyboard_show.SIGNAL_LIFE + 5)
    assert onboard.read(keyboard, M1, onboard.LIVE) == onboard.key(A)


def test_unknown_effect_is_not_replaced(show, bus, monkeypatch):
    monkeypatch.setattr(razer, "get_effect", lambda *_: None)
    show.countdown = (0, 100)
    bus.sent.clear()
    show.step(1)
    assert not show._last and not bus.sent


def test_own_command_next_to_the_claude_hook_stays(claude):
    before = {"model": "x"}
    claude.write_text(json.dumps(before))
    claude_code.connect()
    config = json.loads(claude.read_text())
    config["hooks"]["Stop"][0]["hooks"].append({"type": "command", "command": "mine"})
    claude.write_text(json.dumps(config))
    claude_code.disconnect()
    assert json.loads(claude.read_text())["hooks"] == {"Stop": [{"hooks": [{"type": "command", "command": "mine"}]}]}
    assert json.loads(open(str(claude) + ".open-razer-backup").read()) == before


@pytest.mark.parametrize("slot", range(len(actions.SLOTS)))
def test_profiles_from_others_cannot_start_actions(slot):
    signs, key = actions.SLOTS[slot]
    recipe = {"name": "x", "buttons": [{"button": "Back button", "shortcut": signs[::-1] + key}]}
    with pytest.raises(razer.RazerError, match="actions on the Mac"):
        recipes.check(recipe)


def test_every_button_has_its_own_name(keyboard):
    for layout in onboard.ONBOARD.values():
        assert len(set(layout["names"].values())) == len(layout["names"])
    onboard.assign(keyboard, 0x02, onboard.key(A))
    assert recipes.from_devices("x", "", [keyboard])["buttons"] == [{"button": "1 key", "shortcut": "A"}]


def test_backup_does_not_claim_a_connection(mouse):
    settings.Settings().set("claude_keys", "asks")
    text = backup.create([mouse])
    settings.Settings().set("claude_keys", "off")
    backup.restore(backup.parse(text), [mouse])
    assert settings.Settings().get("claude_keys") == "off"


# --- Smooth and cheap ---

@pytest.fixture
def wave(claude, show):
    claude_code.connect()
    show.settings.set("claude_keys", "all")
    run_hook("UserPromptSubmit")
    show.step(time.time())
    yield show
    razer.end_streams()


def test_wave_moves_over_one_connection(wave, bus, keyboard, monkeypatch):
    opened, real, pictures = [], razer._open, []
    monkeypatch.setattr(razer, "_open", lambda path: opened.append(path) or real(path))
    stream = razer.stream_key_colors
    monkeypatch.setattr(razer, "stream_key_colors", lambda d, c: pictures.append(c) or stream(d, c))
    monkeypatch.setattr(keyboard_show, "FRAME_TIME", 0.01)
    wave.move(0.4)
    assert len(pictures) >= 2 and pictures[0] != pictures[1] and not opened
    run_hook("SessionEnd")
    wave.step(time.time())
    assert not razer._streams and razer.get_effect(keyboard, "all")["effect"] == "spectrum"


def test_wave_does_not_come_back_after_quit(wave, bus):
    wave.stop()
    bus.sent.clear()
    wave.move(0.05)
    assert not bus.sent


def test_wave_stops_if_the_keyboard_is_gone(wave, monkeypatch):
    def fail(*_):
        raise razer.RazerError("gone")
    monkeypatch.setattr(razer, "stream_key_colors", fail)
    started = time.monotonic()
    wave.move(5)
    assert time.monotonic() - started < 1 and wave._not_before


def test_broken_connection_is_opened_again(wave, keyboard, monkeypatch):
    class Broken:
        def send_feature_report(self, _):
            raise OSError("unplugged")

        def close(self):
            pass
    path = next(iter(razer._streams))
    razer._streams[path] = Broken()
    razer.stream_key_colors(keyboard, {(0, 3): (1, 2, 3)})
    assert not razer._streams
    razer.stream_key_colors(keyboard, {(0, 3): (1, 2, 3)})
    assert path in razer._streams


def test_changes_of_the_other_app_are_seen(keyboard):
    state.remember_effect(keyboard["pid"], "all", BLUE_KEYS)
    assert state.saved_effect(keyboard["pid"], "all") == BLUE_KEYS
    with open(state._path()) as f:
        data = json.load(f)
    data["effects"]["028D"]["all"]["effect"] = "breathing"
    with open(state._path(), "w") as f:
        json.dump(data, f)
    assert state.saved_effect(keyboard["pid"], "all")["effect"] == "breathing"


def test_old_answers_are_cleaned_up(claude):
    os.makedirs(claude_code._dir())
    for name, word in (("a", "end"), ("a.q.1", "end"), ("a.q.1.answer", "allow"), ("a.q.2", "screen")):
        path = os.path.join(claude_code._dir(), name)
        with open(path, "w") as f:
            f.write(word)
        os.utime(path, (time.time() - 700,) * 2)
    assert claude_code.status(time.time(), 3) == "waiting"
    assert os.listdir(claude_code._dir()) == ["a.q.2"]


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


def test_profile_saved_while_the_keys_show_the_battery(show, keyboard):
    state.remember_effect(keyboard["pid"], "all", BLUE_KEYS)
    razer.set_effect(keyboard, "all", **BLUE_KEYS)
    show.countdown = (0, 100)
    show.step(1)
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


# --- Recipes ---

def test_gallery_file_is_valid():
    with open("gallery/recipes.json") as f:
        text = f.read()
    found = recipes.parse_gallery(text)
    assert len(found) == len(json.loads(text)["recipes"]) and all(r["author"] and recipes.lines(r) for r in found)
    keys = keyboard_show.cells({"rows": 8, "cols": 23})
    assert all(k["key"] in keys for r in found for k in r["keys"])


@pytest.mark.parametrize("change", [
    {"name": ""}, {"name": 5}, {"dpi": "800"}, {"dpi": 1}, {"brightness": True}, {"effect": "explode"},
    {"color": "red"}, {"keys": [{"key": "W"}]}, {"keys": 5}, {"buttons": [{"button": "Nose", "shortcut": "A"}]},
    {"buttons": [{"button": "Fn key", "shortcut": "A"}]}, {"buttons": [{"button": "M1 key", "shortcut": "⌘Fire"}]},
    {"macro": []}, {"description": "x" * 400}])
def test_wrong_recipes_are_refused(change):
    with pytest.raises(razer.RazerError):
        recipes.check({"name": "X", **change})


def test_recipe_keeps_what_it_does_not_mention(mouse, keyboard):
    onboard.assign(mouse, BACK, onboard.key(B))
    recipe = recipes.check({"name": "X", "buttons": [{"button": "forward button", "shortcut": "⇧⌘Z"}]})
    profile = recipes.to_profile(recipe, [mouse, keyboard])
    assert profile["00B9"]["dpi"] == razer.get_dpi(mouse)
    state.add_profile("X", profile)
    state.apply_profile("X", [mouse, keyboard])
    assert onboard.describe(onboard.read(mouse, FORWARD)) == "⇧⌘Z" and onboard.read(mouse, BACK) == onboard.key(B)


def test_shared_recipe_has_no_macros_or_actions(mouse, keyboard):
    onboard.assign(mouse, FORWARD, onboard.key(A, onboard.MODIFIERS["⌘"]))
    actions.assign(mouse, BACK, {"kind": "text", "value": "my address", "name": "secret"})
    onboard.assign_macro(keyboard, M1, STEPS)
    recipe = recipes.from_devices("Mine", "", [mouse, keyboard])
    assert recipe["buttons"] == [{"button": "Forward button", "shortcut": "⌘A"}]
    url = recipes.share_url(recipe)
    assert url.startswith("https://github.com/") and "secret" not in url and "address" not in url


@pytest.mark.parametrize("output,message", [
    ("", "did not answer"), ('{"is_error": true}', "other words"),
    ('{"is_error": true, "result": "Failed to authenticate"}', "signed out"),
    ('{"structured_output": {"name": 1}}', "cannot be used")])
def test_claude_problems_are_explained(monkeypatch, mouse, output, message):
    monkeypatch.setattr(recipes, "claude_path", lambda: "/x/claude")
    monkeypatch.setattr(recipes.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=output))
    with pytest.raises(razer.RazerError, match=message):
        recipes.ask_claude("x", [mouse])


def test_profile_through_the_desktop_app(mouse, keyboard):
    url = recipes.claude_url("czerwony & cichy", [mouse, keyboard])
    assert url.startswith("claude://claude.ai/new?q=You%20turn") and url.endswith("czerwony%20%26%20cichy")
    answer = 'Here it is:\n```json\n{"name": "Calm", "description": "", "dpi": 900}\n```'
    assert recipes.from_answer(answer)["dpi"] == 900
    with pytest.raises(razer.RazerError, match="too long"):
        recipes.claude_url("x" * 14000, [mouse])


@pytest.mark.parametrize("text", ["", "no profile", "} {", '{"name": "x", "run": 1}'])
def test_wrong_copied_text(text):
    with pytest.raises(razer.RazerError):
        recipes.from_answer(text)


def test_claude_gets_no_tools(monkeypatch, mouse):
    calls = []

    def run(command, **options):
        calls.append((command, options))
        return SimpleNamespace(stdout='{"structured_output": {"name": "Calm", "description": "", "dpi": 900}}')
    monkeypatch.setattr(recipes, "claude_path", lambda: "/x/claude")
    monkeypatch.setattr(recipes.subprocess, "run", run)
    assert recipes.ask_claude("--tools Bash", [mouse])["dpi"] == 900
    command, options = calls[0]
    assert command[command.index("--tools") + 1] == "" and options["input"] == "--tools Bash" and "shell" not in options
