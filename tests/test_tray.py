"""Menu bar app logic. rumps menus are real objects; no menu bar is needed."""

import plistlib
import time
from types import SimpleNamespace

import pytest

rumps = pytest.importorskip("rumps")
from open_razer import login, settings, tray  # noqa: E402
from open_razer import hardware as razer  # noqa: E402
from open_razer import state as razer_state  # noqa: E402
from open_razer.tray import Reading  # noqa: E402

NAME = "Razer Basilisk V3 X HyperSpeed"


@pytest.fixture
def app(monkeypatch, tmp_path):
    notes = []
    monkeypatch.setattr(tray, "notify", lambda *a: notes.append(a))
    monkeypatch.setattr(tray, "_observe_power", lambda *a: [])
    monkeypatch.setattr(tray, "_observe_apps", lambda *a: [])
    monkeypatch.setattr(tray, "_front_app", lambda: None)
    monkeypatch.setattr(tray, "call_later", lambda seconds, func, *args: func(*args))
    monkeypatch.setattr(tray, "Watcher", lambda changed: SimpleNamespace(watch=lambda devices: None))
    monkeypatch.setattr(tray.actions, "HotKeys", lambda pressed: SimpleNamespace(register=lambda slots: None))
    monkeypatch.setattr(tray.RazerBatteryApp, "_start_show", lambda self: None)
    monkeypatch.setattr(login, "PATH", str(tmp_path / "agents" / "agent.plist"))
    monkeypatch.setattr(tray.RazerBatteryApp, "update", lambda self, _=None: True)
    app = tray.RazerBatteryApp()
    app.notes = notes
    return app


def ok(level, charging=False, key=1, name=NAME):
    return Reading(key, name, level, charging, read_at=time.time())


def silent(key=1, open_failed=False):
    return Reading(key, NAME, problem="no answer", open_failed=open_failed)


def labels(app):
    return [k for k in app.menu.keys() if not k.startswith("separator")]


def test_collect_reads_battery_devices_only(mouse, keyboard):
    readings = tray.collect_readings()
    assert [(r.name, r.level, r.charging) for r in readings] == [(NAME, 35, False)]


def test_collect_reports_permission_problem(bus, mouse):
    bus.open_errors = [OSError("open failed")] * 2
    assert tray.collect_readings()[0].open_failed


@pytest.mark.parametrize("level,charging,expected", [
    (None, False, "disconnected"), (0, False, "critical"), (10, False, "critical"), (11, False, "low"),
    (30, False, "low"), (31, False, "medium"), (60, False, "medium"), (61, False, "full"),
    (30, True, "charging_low"), (31, True, "charging"),
])
def test_icon_state(level, charging, expected):
    assert tray.icon_state(level, charging) == expected


def test_shows_level_and_menu_entry(app):
    app._apply([ok(35)])
    assert app.title == " 35%"
    assert app.icon.endswith("battery_medium.png")
    assert f"{NAME}: 35%" in labels(app)


def test_menu_bar_shows_the_device_that_needs_charging(app):
    app._apply([ok(80), ok(5, charging=True, key=2, name="B"), ok(40, key=3, name="C")])
    assert app.title == " 40%"
    assert {f"{NAME}: 80%", "B: 5% (charging)", "C: 40%"} <= set(labels(app))


def test_no_device(app):
    app._apply([])
    assert app.title == " --"
    assert "No wireless Razer device found" in labels(app)


def test_sleeping_mouse_keeps_its_level(app):
    app._apply([ok(35)])
    app._apply([silent()])
    assert app.title == " 35%"
    assert f"{NAME}: 35% (asleep)" in labels(app)


def test_remembered_level_expires(app):
    app._apply([ok(35)])
    app.readings[0].read_at -= tray.REMEMBER_LEVEL + 1
    app._apply([silent()])
    assert app.title == " --"


def test_warning_after_repeated_failures(app):
    for _ in range(tray.FAILURES_BEFORE_WARNING):
        app._apply([silent()])
    assert app.title == " ⚠️"


def test_permission_hint_is_shown_once(app):
    app._apply([silent(open_failed=True)])
    app._apply([silent(open_failed=True)])
    assert len(app.notes) == 1
    assert "Allow Input Monitoring…" in labels(app)


def test_low_battery_alert_fires_once_per_discharge(app):
    for level in (20, 19, 18):
        app._apply([ok(level)])
    assert len(app.notes) == 1
    app._apply([ok(90)])
    app._apply([ok(20)])
    assert len(app.notes) == 2


def test_low_battery_alert_can_be_turned_off(app):
    app._change(app._set_threshold, 0)
    app._apply([ok(5)])
    assert app.notes == []
    app._change(app._set_threshold, 10)
    app._apply([ok(5)])
    assert len(app.notes) == 1


def test_display_modes(app):
    app._apply([ok(35)])
    app._change(app._set_display, "percent_only")
    assert (app.icon, app.title) == (None, "35%")
    app._change(app._set_display, "icon_only")
    assert app.icon and app.title is None


def test_icon_only_without_icons_still_shows_text(app):
    app._icons = None
    app._apply([ok(35)])
    app._change(app._set_display, "icon_only")
    assert app.title == "35%"


def test_polling_delays(app):
    app._apply([ok(35)])
    assert app._delay() == 300
    app._apply([])
    assert app._delay() == tray.TICK
    delays = []
    for _ in range(6):
        app._apply([silent()])
        delays.append(app._delay())
    assert delays == sorted(delays) and delays[-1] == tray.MAX_BACKOFF


def test_time_left_is_shown(app):
    reading = ok(35)
    reading.time_left = "about 5 days left"
    app._apply([reading])
    assert f"{NAME}: 35%, about 5 days left" in labels(app)


def test_lights_go_off_for_sleep_and_back_on(app, bus, mouse):
    app._on_sleep()
    assert razer.get_brightness(mouse, "scroll") == 33  # the option is off by default
    app.settings.set("lights_off_on_sleep", True)
    app._on_sleep()
    app._on_sleep()  # screens first, then the Mac itself
    assert razer.get_brightness(mouse, "scroll") == 0
    app._restore([mouse])
    assert razer.get_brightness(mouse, "scroll") == 0  # a check during sleep changes nothing
    app._on_wake()
    app._restore([mouse])
    assert razer.get_brightness(mouse, "scroll") == 33


def test_lights_go_off_when_idle(app, bus, mouse, monkeypatch):
    monkeypatch.setattr(tray.threading, "Thread", lambda target, daemon: type("T", (), {"start": lambda _: target()})())
    idle = [599]
    app._read_idle = lambda: idle[0]
    app.check_idle(None)
    assert razer.get_brightness(mouse, "scroll") == 33
    idle[0] = 600
    app.check_idle(None)
    assert razer.get_brightness(mouse, "scroll") == 0
    sent = len(bus.sent)
    app._restore([mouse])  # newly seen: checked once, then left alone
    seen = len(bus.sent)
    app._restore([mouse])
    assert len(bus.sent) == seen > sent
    idle[0] = 0
    app.check_idle(None)
    assert razer.get_brightness(mouse, "scroll") == 33


def test_idle_can_be_switched_off(app, mouse):
    app.settings.set("lights_off_idle", 0)
    app._read_idle = lambda: 99999
    app.check_idle(None)
    assert not app._idle


def test_idle_time_comes_from_macos():
    assert 0 <= tray._idle_reader()() < 10 ** 8


def test_reconnected_device_gets_its_settings_back_once(app, monkeypatch, keyboard):
    restored = []
    monkeypatch.setattr(razer_state, "restore_volatile", lambda d: not restored.append(d["name"]))
    assert app._restore([keyboard]) and not app._restore([keyboard])
    app._restore([])
    app._restore([keyboard])
    assert len(restored) == 2


def test_profiles_are_in_the_menu(app, mouse):
    razer_state.save_profile("Game", [mouse])
    app._build_menu()
    assert "Game" in app.menu["Profiles"].keys()


def test_worker_hands_results_to_the_main_thread(app, monkeypatch):
    calls = []
    monkeypatch.setattr(tray, "call_on_main", lambda f, *a: calls.append((f, a)))
    monkeypatch.setattr(tray, "collect_readings", lambda: 1 / 0)
    app._busy.acquire()
    app._collect()
    assert calls == [(app._apply, ([],))]
    assert not app._busy.locked()


def test_launch_at_login_round_trip(app, monkeypatch, tmp_path):
    monkeypatch.setattr(tray.sys, "executable", "/a & b/<python>")
    login.set_enabled(True)
    with open(login.PATH, "rb") as f:
        agent = plistlib.load(f)
    assert agent["ProgramArguments"][0] == "/a & b/<python>"
    login.set_enabled(False)
    login.set_enabled(False)
    assert list((tmp_path / "agents").iterdir()) == []


def test_launch_command_in_app_bundle(monkeypatch):
    executable = "/Applications/Razer Battery.app/Contents/MacOS/Razer Battery"
    monkeypatch.setattr(tray.sys, "frozen", True, raising=False)
    monkeypatch.setattr(tray.sys, "executable", executable)
    assert login.command() == ["/usr/bin/open", "/Applications/Razer Battery.app"]
    assert tray._settings_command()[-4:] == ["-a", "/Applications/Razer Battery.app", "--args", "--settings"]


def test_settings_window_opens_once(app, monkeypatch):
    started, focused = [], []

    class Process:
        returncode = None

        def __init__(self, command):
            started.append(command)

        def poll(self):
            return self.returncode

    monkeypatch.setattr(tray.subprocess, "Popen", Process)
    monkeypatch.setattr(tray, "_bring_to_front", lambda: focused.append(True))
    app._open_settings()
    app._open_settings()
    assert (len(started), focused) == (1, [True])
    app._settings_process.returncode = 0  # window closed
    app._open_settings()
    assert len(started) == 2


def test_settings_argument_starts_the_settings_window(monkeypatch):
    from open_razer import cli as main
    monkeypatch.setattr(tray.sys, "argv", ["app", "--settings", "--list"])
    monkeypatch.setattr(main, "main", lambda argv: argv)
    with pytest.raises(SystemExit) as result:
        tray.main()
    assert result.value.code == ["--list"]


def test_restore_is_tried_again_after_a_failure(app, keyboard, monkeypatch):
    answers = [False, False, True]
    monkeypatch.setattr(razer_state, "restore_volatile", lambda d: answers.pop(0))
    assert [app._restore([keyboard]) for _ in range(4)] == [True, False, False, False]
    assert answers == []


# --- 1.5.0 ---

def now(app, monkeypatch):
    """Do background work at once."""
    monkeypatch.setattr(app, "_in_background", lambda func, *args: func(*args))


def test_profile_follows_the_app_in_front(app, monkeypatch, mouse):
    now(app, monkeypatch)
    razer.set_dpi(mouse, 800)
    razer_state.save_profile("Game", [mouse])
    razer.set_dpi(mouse, 3200)
    razer_state.set_app_rules({"x.game": {"name": "Game", "profile": "Game"}})
    app._app_changed("x.game")
    assert razer.get_dpi(mouse) == (800, 800)
    app._app_changed("com.apple.finder")
    assert razer.get_dpi(mouse) == (3200, 3200) and not razer_state.is_switched()


def test_quick_look_at_another_app_changes_nothing(app, monkeypatch, mouse):
    now(app, monkeypatch)
    used = []
    monkeypatch.setattr(razer_state, "use_app_profile", lambda *a: used.append(a))
    razer_state.save_profile("Game", [mouse])
    razer_state.set_app_rules({"x.game": {"name": "Game", "profile": "Game"}})
    app._front = "com.apple.finder"
    app._use_app_profile("x.game")  # the delayed call arrives after the user left
    assert not used


def test_crash_during_a_game_is_repaired(app, monkeypatch, mouse):
    now(app, monkeypatch)
    razer.set_dpi(mouse, 800)
    razer_state.save_profile("Game", [mouse])
    razer.set_dpi(mouse, 3200)
    razer_state.use_app_profile("Game", [mouse])
    app._app_changed("com.apple.finder")  # a new start of the app
    assert razer.get_dpi(mouse) == (3200, 3200)


def test_deleted_profile_is_ignored(app, monkeypatch, mouse):
    now(app, monkeypatch)
    razer_state.set_app_rules({"x.game": {"name": "Game", "profile": "Gone"}})
    app._app_changed("x.game")
    assert app._used_profile is None


def test_battery_on_the_keyboard(app, keyboard):
    razer.set_effect(keyboard, "all", "spectrum")
    app._show.connected([keyboard], [keyboard["pid"]])
    app._set_key_battery("always")
    app._apply([ok(35)])
    app._show.step(0)
    assert app._show._last[keyboard["pid"]][0, 3] == (184, 255, 61)


def test_keyboard_flashes_once_when_low(app, monkeypatch):
    flashes = []
    monkeypatch.setattr(app._show, "flash", lambda: flashes.append(1))
    app._apply([ok(15)])
    app._apply([ok(50)])
    app.settings.set("key_battery", "low")
    app._apply([ok(15)])
    app._apply([ok(14)])
    time.sleep(0.05)
    assert flashes == [1]


def test_timer(app, monkeypatch):
    later = []
    monkeypatch.setattr(tray, "call_later", lambda seconds, func, *args: later.append((seconds, func, args)))
    app._start_timer(25)
    app._start_timer(5)
    assert [seconds for seconds, *_ in later] == [1500, 300]
    first, second = later
    first[1](*first[2])  # replaced by the second one
    assert not app.notes and app._show.countdown
    second[1](*second[2])
    assert len(app.notes) == 1 and app._timer_ends is None


def test_meetings_only_if_allowed(app, monkeypatch):
    monkeypatch.setattr(tray.meetings, "ask", lambda answered: answered(False))
    monkeypatch.setattr(tray, "call_on_main", lambda func, *args: func(*args))
    app._toggle_meetings()
    assert not app.settings.get("meetings") and "calendars" in app.notes[0][1]
    monkeypatch.setattr(tray.meetings, "ask", lambda answered: answered(True))
    monkeypatch.setattr(tray.meetings, "next_start", lambda now: now + 100)
    app._toggle_meetings()
    app._look_for_meetings()
    assert app.settings.get("meetings") and app._show.countdown


def test_no_network_unless_asked(app, monkeypatch):
    asked = []
    monkeypatch.setattr(app, "_look_for_update", lambda *a: asked.append(1))
    app.tick(None)
    assert not asked
    app.settings.set("check_updates", True)
    app.tick(None)
    assert asked


def test_new_version_in_the_menu(app):
    app._update_found("9.9.9", "", False)
    app._update_found("9.9.9", "", False)
    assert len(app.notes) == 1 and "Download Version 9.9.9…" in labels(app)
    app._update_found(None, "GitHub did not answer.", True)
    assert app.notes[-1][-1] == "GitHub did not answer." and "Download Version 9.9.9…" in labels(app)


def test_dpi_popup_can_be_switched_off(app, monkeypatch):
    shown = []
    monkeypatch.setattr(app._popup, "show", lambda dpi, later: shown.append(dpi))
    app._show_dpi(800)
    app.settings.set("dpi_popup", False)
    app._show_dpi(1600)
    assert shown == [800]


def test_quit_gives_the_keyboard_back(app, keyboard):
    razer.set_effect(keyboard, "all", "spectrum")
    app._show.connected([keyboard], [keyboard["pid"]])
    app._show.countdown = (0, 100)
    app._show.step(1)
    assert razer.get_effect(keyboard, "all")["effect"] == "custom"
    assert app._show.stop in rumps.events.before_quit.callbacks
    app._show.stop()
    app._show.step(2)
    assert razer.get_effect(keyboard, "all")["effect"] == "spectrum"


def test_changes_in_the_window_are_used_at_once(app):
    app._notified.add(1)
    settings.Settings().set("dpi_popup", False)
    app._follow_settings()
    assert not app.settings.get("dpi_popup") and app._notified  # no second alert because of another setting
    settings.Settings().set_alert_at(10)
    login.set_enabled(True)
    app._follow_settings()
    assert not app._notified and app._at_login
