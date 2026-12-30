#!/usr/bin/env python3
"""Menu bar battery monitor for wireless Razer devices.

Threading: device I/O runs on a worker thread (`_collect`), everything that
touches the menu or the icon runs on the main thread (`_apply`).
"""

import ctypes
import ctypes.util
import logging
import os
import plistlib
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler

import rumps

from open_razer import actions, claude_code, meetings, updates
from open_razer import hardware as razer
from open_razer import history as razer_history
from open_razer import state as razer_state
from open_razer.cli import SHOW_SETTINGS
from open_razer.dpi_popup import Popup, Watcher
from open_razer.keyboard_show import MACRO_KEYS, Show, signal_slot
from open_razer.settings import IDLE_CHOICES, KEY_BATTERY_CHOICES, Settings

TICK = 30                    # seconds between checks whether an update is due
SLEEP_TIMEOUT = 5            # seconds to switch lights off before the Mac sleeps
WAKE_DELAY = 2.0             # seconds for USB to come back after sleep
MAX_BACKOFF = 300            # seconds between attempts while reads keep failing
FAILURES_BEFORE_WARNING = 3
SWITCH_DELAY = 0.6           # seconds an app must stay in front before its profile is used
UPDATE_EVERY = 86400         # seconds between looks for a new version
REMEMBER_LEVEL = 3600        # seconds to keep showing the level of a sleeping device

INPUT_MONITORING_URL = "x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent"
LOG_PATH = os.path.expanduser("~/Library/Logs/razer-battery-tray.log")
LAUNCH_AGENT_LABEL = "com.forest.razer-battery-tray"
LAUNCH_AGENT_PATH = os.path.expanduser(f"~/Library/LaunchAgents/{LAUNCH_AGENT_LABEL}.plist")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

POLL_CHOICES = {60: "1 minute", 300: "5 minutes", 600: "10 minutes", 900: "15 minutes"}
THRESHOLD_CHOICES = {0: "Off", 10: "10%", 15: "15%", 20: "20%"}
DISPLAY_CHOICES = {
    "icon_percent": "Icon + percentage",
    "percent_only": "Percentage only",
    "icon_only": "Icon only",
}

logger = logging.getLogger(__name__)


def setup_logging():
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    handler = RotatingFileHandler(LOG_PATH, maxBytes=1024 * 1024, backupCount=2)
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    target = logging.getLogger("open_razer")
    target.setLevel(logging.INFO)
    target.addHandler(handler)


@dataclass
class Reading:
    """Battery state of one device; level is None if it did not answer."""
    key: tuple
    name: str
    level: int = None
    charging: bool = False
    problem: str = ""
    open_failed: bool = False
    read_at: float = 0.0
    time_left: str = ""


def collect_readings(devices=None) -> list:
    """Read every connected battery device. Slow; call it off the main thread."""
    readings = []
    for device in razer.scan_razer_devices() if devices is None else devices:
        if not razer.has_battery(device):
            continue
        path = device["interfaces"][0]["path"] if device["interfaces"] else None
        reading = Reading((device["pid"], path), device["name"])
        level = razer.get_battery_level(device)
        if level < 0:
            reading.problem = razer.failure_reason(device)
            reading.open_failed = bool(device.get("_diag_last_open_failed_count"))
        else:
            reading.level, reading.read_at = level, time.time()
            reading.charging = razer.get_charging_status(device)
            razer_history.record(device["pid"], level, reading.charging)
            reading.time_left = razer_history.describe(razer_history.seconds_left(razer_history.load(device["pid"])))
        readings.append(reading)
    return readings


def icon_state(level, charging):
    if level is None:
        return "disconnected"
    if charging:
        return "charging" if level > 30 else "charging_low"
    if level <= 10:
        return "critical"
    if level <= 30:
        return "low"
    return "medium" if level <= 60 else "full"


def _idle_reader():
    """A function that returns the seconds since the last mouse or keyboard input.

    macOS only gives away the time, not the input, and asks for no permission."""
    library = ctypes.CDLL(ctypes.util.find_library("ApplicationServices"))
    read = library.CGEventSourceSecondsSinceLastEventType
    read.restype, read.argtypes = ctypes.c_double, [ctypes.c_int32, ctypes.c_uint32]
    return lambda: read(1, 0xFFFFFFFF)  # hardware input, any kind of event


def call_on_main(func, *args):
    from PyObjCTools import AppHelper
    AppHelper.callAfter(func, *args)


def call_later(seconds, func, *args):
    from PyObjCTools import AppHelper
    AppHelper.callLater(seconds, func, *args)


def notify(title, subtitle, message):
    """Show a notification. rumps needs an app bundle, so fall back to osascript."""
    try:
        rumps.notification(title=title, subtitle=subtitle, message=message)
    except Exception:
        script = ("on run argv\ndisplay notification (item 3 of argv) with title (item 1 of argv) "
                  "subtitle (item 2 of argv)\nend run")
        try:  # texts are passed as arguments, never spliced into the script
            subprocess.run(["osascript", "-e", script, title, subtitle, message],
                           check=False, capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as e:
            logger.warning("Could not show notification: %s", e)


def _icon_dir():
    path = os.path.join(ROOT, "resources", "battery_icons")
    return path if os.path.isdir(path) else None


def _is_bundled() -> bool:
    return getattr(sys, "frozen", False)  # set by PyInstaller


def _app_path() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(sys.executable)))  # x.app/Contents/MacOS/x


def _launch_command() -> list:
    """What to run at login: the app bundle, or this script when run from source."""
    if _is_bundled():
        return ["/usr/bin/open", _app_path()]
    return [sys.executable, os.path.join(ROOT, "razer_battery_tray.py")]


def _settings_command() -> list:
    """What to run for the settings window. It is a separate process, because
    Qt and rumps both want to own the application's main loop."""
    if _is_bundled():
        # Started directly, the window would open behind the active app.
        # -n: second instance; -W: `open` runs as long as the window does
        return ["/usr/bin/open", "-n", "-W", "-a", _app_path(), "--args", "--settings"]
    return [sys.executable, os.path.join(ROOT, "main.py")]


def _bring_to_front():
    """Ask the open settings window to show itself; macOS often ignores
    requests to activate another app."""
    from Foundation import NSDistributedNotificationCenter
    NSDistributedNotificationCenter.defaultCenter().postNotificationName_object_userInfo_deliverImmediately_(
        SHOW_SETTINGS, None, None, True)


def set_launch_at_login(enabled: bool):
    """Takes effect at the next login. The agent is deliberately not (un)loaded
    now: loading would start a second copy, unloading would quit this one."""
    if not enabled:
        if os.path.exists(LAUNCH_AGENT_PATH):
            os.remove(LAUNCH_AGENT_PATH)
        return
    os.makedirs(os.path.dirname(LAUNCH_AGENT_PATH), exist_ok=True)
    with open(LAUNCH_AGENT_PATH, "wb") as f:
        plistlib.dump({"Label": LAUNCH_AGENT_LABEL, "ProgramArguments": _launch_command(),
                       "RunAtLoad": True}, f)


def _observe_power(on_sleep, on_wake) -> list:
    """Watch the Mac and its screens go to sleep and wake up."""
    from AppKit import NSWorkspace
    center = NSWorkspace.sharedWorkspace().notificationCenter()
    events = {"NSWorkspaceWillSleepNotification": on_sleep, "NSWorkspaceScreensDidSleepNotification": on_sleep,
              "NSWorkspaceDidWakeNotification": on_wake, "NSWorkspaceScreensDidWakeNotification": on_wake}
    return [center.addObserverForName_object_queue_usingBlock_(name, None, None, lambda _, f=func: f())
            for name, func in events.items()]


def _observe_apps(activated) -> list:
    """Call `activated(bundle id)` when another app comes to the front."""
    from AppKit import NSWorkspace
    workspace = NSWorkspace.sharedWorkspace()

    def changed(notification):
        app = notification.userInfo().get("NSWorkspaceApplicationKey")
        activated(app.bundleIdentifier() if app else None)
    return [workspace.notificationCenter().addObserverForName_object_queue_usingBlock_(
        "NSWorkspaceDidActivateApplicationNotification", None, None, changed)]


def _front_app():
    from AppKit import NSWorkspace
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return app.bundleIdentifier() if app else None


class RazerBatteryApp(rumps.App):
    def __init__(self):
        super().__init__("Razer Battery", quit_button=None)
        self.settings = Settings()
        self.readings = []
        self.failures = 0
        self.last_attempt = 0.0
        self._notified = set()       # devices already reported as low
        self._permission_hint_shown = False
        self._busy = threading.Lock()
        self._icons = _icon_dir()
        self._settings_process = None
        self._known = set()       # connected devices
        self._unrestored = set()  # those that still need their key colors or mapping back
        self._asleep = False         # the Mac or its screens sleep
        self._idle = False           # nobody has touched the Mac for a while
        self._lights = threading.Lock()
        self._read_idle = _idle_reader()
        self._profiles = []
        self._front = None           # app in front
        self._used_profile = None    # profile of that app, if it has one
        self._profile_failed = False  # a device did not answer, try again
        self._new_version = None
        self._last_update_check = 0.0
        self._show = Show(self.settings, self._lights, lambda: self._asleep or self._idle)
        self._timer_ends = None      # of the timer in the menu
        self._popup = Popup()
        self._watcher = Watcher(lambda dpi: call_on_main(self._show_dpi, dpi))
        self._hotkeys = actions.HotKeys(self._run_action)
        self._build_menu()
        self._render()
        self._listen_for_actions()
        self._observers = _observe_power(self._on_sleep, self._on_wake) + _observe_apps(self._app_changed)
        self._app_changed(_front_app())
        self._start_show()
        rumps.events.before_quit.register(self._show.stop)
        self.update()

    # --- Menu ---
    def _build_menu(self):
        """Rebuild the whole menu; cheap, and it never gets out of sync."""
        items = []
        for reading in self.readings:
            items.append(rumps.MenuItem(self._describe(reading)))
        if not self.readings:
            items.append(rumps.MenuItem("No wireless Razer device found"))
        if any(r.open_failed for r in self.readings):
            items.append(rumps.MenuItem("Allow Input Monitoring…", callback=self._open_permissions))
        items += [None, rumps.MenuItem("Refresh Now", callback=self.update)]
        items.append(rumps.MenuItem("Lighting and Device Settings…", callback=self._open_settings))
        self._profiles = razer_state.profile_names()
        if self._profiles:
            profiles = rumps.MenuItem("Profiles")
            for name in self._profiles:
                profiles.add(rumps.MenuItem(name, callback=lambda _, n=name: self._apply_profile(n)))
            items.append(profiles)
        items += [None, self._timer_menu(), self._settings_menu(), self._update_item(),
                  rumps.MenuItem("Show Log in Finder", callback=self._open_log), None,
                  rumps.MenuItem("Quit", callback=rumps.quit_application)]
        self.menu.clear()
        self.menu = items

    @staticmethod
    def _describe(reading):
        if reading.level is None:
            return f"{reading.name}: not responding"
        text = f"{reading.name}: {reading.level}%"
        if reading.problem:
            return text + " (asleep)"
        if reading.charging:
            return text + " (charging)"
        return text + (f", {reading.time_left}" if reading.time_left else "")

    def _settings_menu(self):
        menu = rumps.MenuItem("Settings")
        threshold = self.settings.get("low_battery_threshold") if self.settings.get("low_battery_notify") else 0
        for title, choices, current, setter in (
                ("Check Every", POLL_CHOICES, self.settings.get("poll_interval"), self._set_poll),
                ("Low Battery Alert", THRESHOLD_CHOICES, threshold, self._set_threshold),
                ("Menu Bar Display", DISPLAY_CHOICES, self.settings.get("display_mode"), self._set_display)):
            submenu = rumps.MenuItem(title)
            for value, label in choices.items():
                item = rumps.MenuItem(label, callback=lambda _, s=setter, v=value: self._change(s, v))
                item.state = int(value == current)
                submenu.add(item)
            menu.add(submenu)
        idle = rumps.MenuItem("Turn Lights Off When Idle")
        for value, label in IDLE_CHOICES.items():
            item = rumps.MenuItem(label, callback=lambda _, v=value: self._change(self._set_idle, v))
            item.state = int(value == self.settings.get("lights_off_idle"))
            idle.add(item)
        menu.add(idle)
        lights = rumps.MenuItem("Turn Lights Off During Sleep", callback=self._toggle_lights)
        lights.state = int(self.settings.get("lights_off_on_sleep"))
        menu.add(lights)
        battery = rumps.MenuItem("Mouse Battery on the Keyboard")
        for value, label in KEY_BATTERY_CHOICES.items():
            item = rumps.MenuItem(label, callback=lambda _, v=value: self._change(self._set_key_battery, v))
            item.state = int(value == self.settings.get("key_battery"))
            battery.add(item)
        menu.add(battery)
        claude = rumps.MenuItem("Claude Code on the Keyboard")
        for value, label in claude_code.CHOICES.items():
            item = rumps.MenuItem(label, callback=lambda _, v=value: self._change(self._set_claude, v))
            item.state = int(value == self.settings.get("claude_keys"))
            claude.add(item)
        menu.add(claude)
        item = rumps.MenuItem("Count Down to Meetings on the Keyboard", callback=self._toggle_meetings)
        item.state = int(self.settings.get("meetings"))
        menu.add(item)
        for title, key in (("Show DPI on the Screen", "dpi_popup"),
                           ("Look for New Versions Every Day", "check_updates")):
            item = rumps.MenuItem(title, callback=lambda _, k=key: self._change(self._toggle, k))
            item.state = int(self.settings.get(key))
            menu.add(item)
        launch = rumps.MenuItem("Launch at Login", callback=self._toggle_launch)
        launch.state = int(os.path.exists(LAUNCH_AGENT_PATH))
        menu.add(launch)
        return menu

    def _change(self, setter, value):
        setter(value)
        self._build_menu()
        self._render()

    def _set_poll(self, seconds):
        self.settings.set("poll_interval", seconds)

    def _set_threshold(self, threshold):
        self.settings.set("low_battery_notify", threshold > 0)
        if threshold:
            self.settings.set("low_battery_threshold", threshold)
        self._notified.clear()

    def _set_idle(self, minutes):
        self.settings.set("lights_off_idle", minutes)

    def _toggle(self, key):
        self.settings.set(key, not self.settings.get(key))

    def _set_key_battery(self, value):
        self.settings.set("key_battery", value)
        self._show.soon()

    def _set_claude(self, value):
        try:
            if value == "off":
                claude_code.disconnect()
            else:
                claude_code.connect()
        except razer.RazerError as e:
            notify("Open Razer", "Claude Code is not connected", str(e))
            return
        self.settings.set("claude_keys", value)
        self._show.soon()

    def _toggle_meetings(self, _=None):
        if self.settings.get("meetings"):
            self._change(self._toggle, "meetings")
        else:
            meetings.ask(lambda granted: call_on_main(self._meetings_allowed, granted))

    def _meetings_allowed(self, granted):
        if granted:
            self._change(self._toggle, "meetings")
        else:
            notify("Open Razer", "No access to your calendars", "Allow it in System Settings > Privacy & Security.")

    # --- Timer ---
    def _timer_menu(self):
        menu = rumps.MenuItem("Timer on the Keyboard")
        for minutes in (5, 15, 25, 50):
            menu.add(rumps.MenuItem(f"{minutes} Minutes", callback=lambda _, m=minutes: self._start_timer(m)))
        if self._timer_ends:
            until = time.strftime("%H:%M", time.localtime(self._timer_ends))
            menu.add(rumps.MenuItem(f"Stop (runs until {until})", callback=lambda _: self._start_timer(0)))
        return menu

    def _start_timer(self, minutes):
        now = time.time()
        self._timer_ends = now + 60 * minutes if minutes else None
        self._show.countdown = (now, self._timer_ends) if minutes else None
        self._show.soon()
        if minutes:
            call_later(60 * minutes, self._timer_done, self._timer_ends)
        self._build_menu()

    def _timer_done(self, ends):
        if ends == self._timer_ends:  # not stopped or started again
            self._timer_ends = None
            notify("Open Razer", "Time is up", "")
            self._build_menu()

    def _look_for_meetings(self):
        if self._timer_ends:  # the timer in the menu comes first
            return
        start = meetings.next_start(time.time()) if self.settings.get("meetings") else None
        self._show.countdown = (start - meetings.AHEAD, start) if start else None

    def _set_display(self, mode):
        self.settings.set("display_mode", mode)

    def _toggle_launch(self, sender):
        try:
            set_launch_at_login(not sender.state)
        except OSError as e:
            logger.error("Could not change launch at login: %s", e)
        self._build_menu()

    def _toggle_lights(self, sender):
        self.settings.set("lights_off_on_sleep", not sender.state)
        self._build_menu()

    def _apply_profile(self, name):
        def work():
            try:
                with self._lights:
                    self._show.release()
                    razer_state.apply_profile(name, razer.scan_razer_devices())
            except razer.RazerError as e:
                logger.warning("Profile %s: %s", name, e)
                call_on_main(notify, "Profile not fully applied", name, str(e))
            self._show.redraw()
        threading.Thread(target=work, daemon=True).start()

    def _in_background(self, func, *args):
        """Run device work off the main thread, one job at a time."""
        def work():
            try:
                with self._lights:
                    func(*args)
            except razer.RazerError as e:
                logger.warning("%s", e)
            except Exception:
                logger.exception("Background work failed")
        threading.Thread(target=work, daemon=True).start()

    # --- Profiles for apps ---
    def _app_changed(self, bundle):
        self._front = self._show.front = bundle
        self._show.soon()
        call_later(SWITCH_DELAY, self._use_app_profile, bundle)

    def _use_app_profile(self, bundle):
        """Follow the app in front, unless the user has already moved on."""
        if bundle != self._front:
            return
        rule = razer_state.app_rules().get(bundle)
        name = rule["profile"] if rule and rule.get("profile") in razer_state.profile_names() else None
        if name == self._used_profile and not self._profile_failed and (name or not razer_state.is_switched()):
            return
        if name != self._used_profile:
            logger.info("App profile: %s", name or "none")
        self._used_profile = name
        self._in_background(self._follow_app)

    def _follow_app(self, devices=None):
        name = self._used_profile  # the last app wins if several jobs wait
        devices = razer.scan_razer_devices() if devices is None else devices
        self._show.release()
        if name:
            self._profile_failed = not razer_state.use_app_profile(name, devices)
        else:
            self._profile_failed = False
            razer_state.end_app_profile(devices)
        if self._asleep or self._idle:  # the profile has a brightness of its own
            razer_state.lights_off(devices)
        call_on_main(self._listen_for_actions)
        self._show.redraw()

    # --- Actions, DPI, battery on the keyboard ---
    def _listen_for_actions(self):
        self._actions = actions.load()
        self._hotkeys.register([*self._actions, *map(signal_slot, MACRO_KEYS)])

    def _run_action(self, slot):
        action = self._actions.get(slot)
        if action:
            actions.run(action, call_later)
        elif slot >= actions.ACTION_SLOTS:
            address = self._show.pressed(slot, time.time())
            if address:
                subprocess.run(["/usr/bin/open", address], check=False, timeout=5)
            self._show.soon()

    def _show_dpi(self, dpi):
        if self.settings.get("dpi_popup"):
            self._popup.show(dpi, call_later)

    def _start_show(self):
        threading.Thread(target=self._show.run, daemon=True).start()

    # --- New versions ---
    def _update_item(self):
        if self._new_version:
            return rumps.MenuItem(f"Download Version {self._new_version}…", callback=self._open_release)
        return rumps.MenuItem("Check for a New Version…", callback=lambda _: self._look_for_update(True))

    def _open_release(self, _=None):
        subprocess.run(["open", updates.PAGE], check=False, timeout=5)

    def _look_for_update(self, asked=False):
        self._last_update_check = time.time()

        def work():
            try:
                version, error = updates.newer_version(), ""
            except razer.RazerError as e:
                version, error = None, str(e)
            call_on_main(self._update_found, version, error, asked)
        threading.Thread(target=work, daemon=True).start()

    def _update_found(self, version, error, asked):
        if version and (asked or version != self._new_version):
            notify("Open Razer", f"Version {version} is available", "Choose Download in the menu.")
        elif asked:
            notify("Open Razer", "", error or "You have the newest version.")
        if not error:
            self._new_version = version
        self._build_menu()

    def _open_permissions(self, _=None):
        subprocess.run(["open", INPUT_MONITORING_URL], check=False, timeout=5)

    def _open_log(self, _=None):
        subprocess.run(["open", "-R", LOG_PATH], check=False, timeout=5)

    def _open_settings(self, _=None):
        if self._settings_process and self._settings_process.poll() is None:
            _bring_to_front()
            return
        self._settings_process = subprocess.Popen(_settings_command())

    # --- Updating ---
    def update(self, _=None):
        """Start a background update unless one is already running. -> True if started"""
        if not self._busy.acquire(blocking=False):
            return False
        self.last_attempt = time.time()
        threading.Thread(target=self._collect, daemon=True).start()
        return True

    def _restore(self, devices) -> bool:
        """Give newly connected devices their settings back. -> True if there were any"""
        present = {(d["pid"], d["interfaces"][0]["path"]): d for d in devices if d["interfaces"]}
        new = present.keys() - self._known
        self._known = set(present)
        self._unrestored = {key for key in new | (self._unrestored & present.keys())
                            if not razer_state.restore_volatile(present[key])}
        if new or not (self._asleep or self._idle):  # asking a dark mouse again and again would keep it awake
            self._sync_lights(devices)
        self._show.connected(devices, [pid for pid, _ in new])
        self._watcher.watch(devices)
        if new and (self._used_profile or razer_state.is_switched()):
            self._in_background(self._follow_app, devices)
        return bool(new)

    def _sync_lights(self, devices=None):
        """Make the lights match `_asleep` and `_idle`. Runs off the main thread."""
        with self._lights:  # one at a time, and the last state wins
            devices = razer.scan_razer_devices() if devices is None else devices
            if self._asleep or self._idle:
                razer_state.lights_off(devices)
            else:
                razer_state.lights_on(devices)

    @rumps.timer(1)
    def check_idle(self, _):
        limit = 60 * self.settings.get("lights_off_idle")
        idle = bool(limit) and self._read_idle() >= limit
        if idle != self._idle:
            self._idle = idle
            if not self._asleep:
                threading.Thread(target=self._sync_lights, daemon=True).start()

    def _check_connections(self):
        """Between battery checks, only look for devices that were just connected."""
        try:
            changed = self._restore(razer.scan_razer_devices())
        except Exception:
            logger.exception("Device check failed")
            changed = False
        finally:
            self._busy.release()
        if changed:
            call_on_main(self.update)

    def _collect(self):
        try:
            devices = razer.scan_razer_devices()
            self._restore(devices)
            readings = collect_readings(devices)
        except Exception:
            logger.exception("Battery update failed")
            readings = []
        finally:
            self._busy.release()
        call_on_main(self._apply, readings)

    def _apply(self, readings):
        """Show new readings. Main thread only."""
        previous = {r.key: r for r in self.readings}
        for reading in readings:
            old = previous.get(reading.key)
            if reading.level is None and old and old.level is not None \
                    and time.time() - old.read_at < REMEMBER_LEVEL and not reading.open_failed:
                reading.level, reading.charging, reading.read_at = old.level, False, old.read_at
        self.readings = readings
        self.failures = 0 if any(not r.problem for r in readings) else self.failures + 1
        for r in readings:
            logger.info("%s: %s%s", r.name, "no answer" if r.problem else f"{r.level}%",
                        f" ({r.problem})" if r.problem else ", charging" if r.charging else "")
        self._build_menu()
        self._render()
        self._alert()
        reading = self._shown()
        self._show.level = reading.level if reading else None

    def _shown(self):
        """The device in the menu bar: the one that needs charging first."""
        known = [r for r in self.readings if r.level is not None]
        return min(known, key=lambda r: (r.charging, r.level), default=None)

    def _render(self):
        reading, mode = self._shown(), self.settings.get("display_mode")
        level = reading.level if reading else None
        blocked = self.readings and self.failures >= FAILURES_BEFORE_WARNING and level is None
        text = "⚠️" if blocked else "--" if level is None else f"{level}%"
        icon = None
        if self._icons and mode != "percent_only":
            state = icon_state(level, bool(reading and reading.charging))
            icon = os.path.join(self._icons, f"battery_{state}.png")
        self.icon = icon
        # without an icon there must be text, or the app would be invisible
        self.title = None if icon and mode == "icon_only" and not blocked else f" {text}" if icon else text

    def _alert(self):
        if any(r.open_failed for r in self.readings) and not self._permission_hint_shown:
            self._permission_hint_shown = True
            notify("Razer Battery needs permission", "Input Monitoring",
                   "Choose Allow Input Monitoring in the menu, then restart the app.")
        if not self.settings.get("low_battery_notify"):
            return
        threshold = self.settings.get("low_battery_threshold")
        for r in self.readings:
            if r.problem or r.level is None:
                continue
            if r.level > threshold or r.charging:
                self._notified.discard(r.key)
            elif r.key not in self._notified:
                self._notified.add(r.key)
                notify("Razer battery low", r.name, f"{r.level}% left. Charge it soon.")
                if self.settings.get("key_battery") == "low":
                    threading.Thread(target=self._show.flash, daemon=True).start()

    def _delay(self):
        """Seconds to wait between updates."""
        if not self.failures:
            return self.settings.get("poll_interval")
        if not self.readings:
            return TICK  # nothing connected: looking for devices is cheap
        return min(TICK * 2 ** (self.failures - 1), MAX_BACKOFF)

    @rumps.timer(TICK)
    def tick(self, _):
        # one second of slack, or timer jitter would skip every other tick
        if time.time() - self.last_attempt >= self._delay() - 1:
            self.update()
        elif self._busy.acquire(blocking=False):
            threading.Thread(target=self._check_connections, daemon=True).start()
        changed = self.settings.reload_if_changed()
        if changed or razer_state.profile_names() != self._profiles:  # changed in the settings window
            self._build_menu()
        if changed:
            self._show.soon()
        self._look_for_meetings()
        self._listen_for_actions()
        self._use_app_profile(self._front)  # the rules may have changed
        if self.settings.get("check_updates") and time.time() - self._last_update_check >= UPDATE_EVERY:
            self._look_for_update()

    def _on_sleep(self):
        """macOS waits for this to return before it sleeps, so it must not hang."""
        if not self.settings.get("lights_off_on_sleep") or self._asleep:
            return
        self._asleep = True
        thread = threading.Thread(target=self._sync_lights, daemon=True)
        thread.start()
        thread.join(SLEEP_TIMEOUT)

    def _on_wake(self):
        self._asleep = self._idle = False  # check_idle() decides again
        self._known.clear()
        self._update_soon()

    def _update_soon(self):
        """Update after a moment, and again if another update is still running then."""
        timer = threading.Timer(WAKE_DELAY, lambda: self.update() or self._update_soon())
        timer.daemon = True
        timer.start()


def main():
    if "--settings" in sys.argv[1:]:
        from open_razer.cli import main as settings_window
        sys.exit(settings_window([a for a in sys.argv[1:] if a != "--settings"]))
    setup_logging()
    logger.info("Razer Battery started")
    RazerBatteryApp().run()


if __name__ == "__main__":
    main()
