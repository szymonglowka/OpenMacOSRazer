"""What the menu bar app shows on keyboards with lights for each key.

From back to front: the user's own lights, Claude Code at work, the battery of the
mouse on F1-F12, a countdown on 1-0, and signals from other programs on single keys.
While something needs an answer, a few keys also get a function, never stored.
"""

import colorsys
import functools
import json
import logging
import math
import os
import threading
import time

from open_razer import actions, claude_code, onboard, settings, state
from open_razer import hardware as razer
from open_razer.hardware import RazerError

logger = logging.getLogger(__name__)

# Key positions of a full-size keyboard in OpenRazer's matrix, column by column ("" = no known key).
KEY_LABELS = [
    "M6,Esc,,F1,F2,F3,F4,F5,F6,F7,F8,F9,F10,F11,F12,PrS,ScL,Pau,,,Logo,",
    "M1,`,1,2,3,4,5,6,7,8,9,0,-,=,Bksp,Ins,Home,PgU,Num,/,*,-",
    "M2,Tab,Q,W,E,R,T,Y,U,I,O,P,[,],,Del,End,PgD,7,8,9,+",
    "M3,Caps,A,S,D,F,G,H,J,K,L,;,',#,Ret,,,,4,5,6,",
    "M4,Shift,\\,Z,X,C,V,B,N,M,COMMA,.,/,,Shift,,Up,,1,2,3,Ent",
    "M5,Ctrl,Cmd,Opt,,,,Space,,,,Opt,Fn,Menu,Ctrl,Left,Down,Right,,0,.,",
]


def key_label(row, col, frame):
    """Names are only known for the layout of full-size keyboards."""
    if frame["rows"] < 6 or frame["cols"] < 22 or row >= len(KEY_LABELS):
        return ""
    labels = KEY_LABELS[row].split(",")
    return labels[col].replace("COMMA", ",") if col < len(labels) else ""


RED, OFF = (255, 0, 0), (0, 0, 0)
GREEN, BLUE, LIME = (0, 255, 60), (0, 90, 255), (184, 255, 61)


def color_of(level):
    return RED if level <= 10 else (255, 110, 0) if level <= 30 else LIME

FUNCTION_KEYS = [f"F{number}" for number in range(1, 13)]
NUMBER_KEYS = list("1234567890")
MACRO_KEYS = {"M1": 0xA0, "M2": 0xA1, "M3": 0xA2, "M4": 0xA3, "M5": 0xA4}
WHEEL_UP, WHEEL_DOWN = 0xCC, 0xCE
DONE_FOR = 2.5            # seconds
SIGNAL_LIFE = 3600        # seconds after which a signal that nobody renews goes out
WARN_AT = 60              # seconds before the end of a countdown when it starts to blink
CYCLE = 90                # seconds for a slow walk through all colors
PAUSE_AFTER_ERROR = 10    # seconds
FRAME_TIME = 0.05         # seconds between two pictures of a moving wave
CHECK_EVERY = 5           # seconds between looks whether borrowed functions are still there
MOVE_FOR = 0.5            # seconds that a wave moves before the next look at everything else
WAVE_LENGTH, WAVE_SPEED = 3.5, 2.0  # columns per radian, radians per second
SEEN_AFTER = 0.7          # seconds that a question must be shown before a key can answer it

# Functions of the volume wheel: (turned up, turned down)
WHEELS = {
    "": ("Volume", None),
    "tabs": ("Switch tabs", (("Tab", "⌃"), ("Tab", "⌃⇧"))),
    "zoom": ("Zoom", (("= (equals)", "⌘"), ("- (minus)", "⌘"))),
    "undo": ("Undo and redo", (("Z", "⇧⌘"), ("Z", "⌘"))),
    "arrows": ("Arrow keys, right and left", (("Right Arrow", ""), ("Left Arrow", ""))),
    "pages": ("Page up and down", (("Page Up", ""), ("Page Down", ""))),
}


def cells(frame) -> dict:
    """{key name: (row, column)}"""
    return dict(_cells(frame["rows"], frame["cols"]))


@functools.cache
def _cells(rows, cols):
    found = {}
    for row in range(rows):
        for col in range(cols):
            name = key_label(row, col, {"rows": rows, "cols": cols})
            if name:
                found.setdefault(name, (row, col))
    return found


def keyboards(devices):
    return [d for d in devices if "frame" in d["spec"] and "F1" in cells(d["spec"]["frame"])]


def everywhere(frame, color) -> dict:
    return {(row, col): color for row in range(frame["rows"]) for col in range(frame["cols"])}


def shortcut(name, signs="") -> bytes:
    return onboard.key(onboard.USAGES[name], sum(onboard.MODIFIERS[sign] for sign in signs))


# --- Pictures: {(row, column): (r, g, b)} ----------------------------------------------

def base_picture(effect, colors, frame, now) -> dict:
    """The user's own lights. An animation of the keyboard cannot go on below, so it becomes a slow change of color."""
    kind = effect.get("effect")
    if kind == "custom":
        return dict(colors)
    if kind == "none":
        color = OFF
    elif kind in ("static", "breathing", "breathing_dual", "reactive"):
        color = tuple(effect.get("color", OFF))
    else:
        color = tuple(round(255 * part) for part in colorsys.hsv_to_rgb(now / CYCLE % 1, 1, 1))
    return everywhere(frame, color)


def claude_picture(status, frame, now) -> dict:
    if status == "done":
        return everywhere(frame, GREEN)
    if status == "waiting":
        return everywhere(frame, RED if int(now * 2) % 2 else (70, 0, 0))
    wave = [0.575 + 0.425 * math.sin(col / WAVE_LENGTH - now * WAVE_SPEED) for col in range(frame["cols"])]
    return {(row, col): tuple(round(part * wave[col]) for part in BLUE) for row, col in everywhere(frame, OFF)}


def battery_picture(level, places) -> dict:
    lit = max(1, round(level / 100 * len(FUNCTION_KEYS)))
    return {places[key]: color_of(level) if i < lit else OFF for i, key in enumerate(FUNCTION_KEYS)}


def countdown_picture(start, end, places, now) -> dict:
    left = end - now
    if left <= WARN_AT:
        return dict.fromkeys((places[key] for key in NUMBER_KEYS), RED if int(now * 2) % 2 else OFF)
    lit = math.ceil(len(NUMBER_KEYS) * min(1, left / max(1, end - start)))
    color = LIME if left > 300 else (255, 110, 0)
    return {places[key]: color if i < lit else OFF for i, key in enumerate(NUMBER_KEYS)}


# --- Signals: other programs light a key by writing a small file --------------------------

def signals_dir():
    return os.path.join(settings.CONFIG_DIR, "signals")


def read_signals(now) -> list:
    """[{"key", "color", "blink", "open"}] from ~/.config/razer-battery/signals/*.json"""
    result = []
    try:
        names = sorted(name for name in os.listdir(signals_dir()) if name.endswith(".json"))[:20]
    except OSError:
        return []
    for name in names:
        path = os.path.join(signals_dir(), name)
        try:
            found = os.stat(path)
            if now - found.st_mtime > SIGNAL_LIFE or found.st_size > 10_000:
                continue
            with open(path) as f:
                data = json.load(f)
            color, target = tuple(bytes.fromhex(data["color"].removeprefix("#"))), data.get("open", "")
            if len(color) != 3 or not isinstance(data["key"], str) or not isinstance(target, str):
                raise ValueError("wrong value")
            result.append({"key": data["key"], "color": color, "blink": data.get("blink") is True,
                           "open": target if target.startswith("https://") else ""})
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            logger.info("Signal %s is ignored: %s", name, e)
    return result


def signal_slot(key) -> int:
    """The key combination that a lit macro key sends."""
    return actions.ACTION_SLOTS + list(MACRO_KEYS).index(key)


# --- The show ----------------------------------------------------------------------------

class Show:
    """Draws on all keyboards. `lock` keeps it from working while profiles change."""

    def __init__(self, app_settings, lock, dark=lambda: False):
        self.settings, self.lock = app_settings, lock
        self.dark = dark           # -> True while the lights are off
        self.level = None          # battery of the mouse
        self.front = None          # app in front
        self.countdown = None      # (start, end)
        self.signals = []
        self.devices = {}          # {pid: keyboard}
        self._effects = {}         # {pid: effect below the picture}, only while a picture is shown
        self._last = {}            # {pid: picture}
        self._borrowed = {}        # {pid: {button: function before}}
        self._checked = {}         # {pid: (functions borrowed, when the keyboard was asked for them)}
        self._not_before = {}      # {pid: time}, after an error
        self._no_effect = {}       # {pid: time}, a keyboard that did not tell what it shows
        self._request = None       # question of Claude that M1 and M2 can answer
        self._seen = None          # (that question, since when the keyboard shows it)
        self._stopped = False
        self._moving = []          # keyboards that show a wave right now
        self._told = 0.0           # when Claude's script was told that this app runs
        self._wake = threading.Event()

    # What there is to show
    def claude(self, now):
        mode = self.settings.get("claude_keys")
        status = claude_code.status(now, DONE_FOR) if mode != "off" else None
        return None if status == "working" and mode != "all" else status

    def picture(self, device, now, status, moving=False):
        """None if the keyboard should show the user's own lights. `moving`: only the time has changed."""
        frame, layers = device["spec"]["frame"], []
        places = cells(frame)
        if status:
            layers.append(claude_picture(status, frame, now))
            if status == "waiting" and self._can_borrow(device):
                layers.append({places["M1"]: GREEN, places["M2"]: RED} if self._request else
                              {places["M1"]: (255, 255, 255)})
        if self.level is not None and self.settings.get("key_battery") == "always":
            layers.append(battery_picture(self.level, places))
        countdown = self.countdown
        if countdown and countdown[0] <= now < countdown[1]:
            layers.append(countdown_picture(*countdown, places, now))
        lit = {places[s["key"]]: OFF if s["blink"] and int(now) % 2 else s["color"]
               for s in self.signals if s["key"] in places}
        if lit:
            layers.append(lit)
        if not layers:
            return None
        if not moving:
            effect = self._effect(device, now)
            if not effect:  # there would be no way back
                return None
            if not status:  # Claude covers the whole keyboard
                layers.insert(0, base_picture(effect, state.key_colors(device["pid"]), frame, now))
        result = {}
        for layer in layers:
            result.update(layer)
        return result

    def pressed(self, slot, now):
        """A lit macro key was pressed. -> address to open, or None"""
        key = list(MACRO_KEYS)[slot - actions.ACTION_SLOTS]
        if self.dark():
            return None
        if self.claude(now) == "waiting" and key in ("M1", "M2"):
            question, since = self._seen or (None, now)
            if question and now - since >= SEEN_AFTER and self.front in claude_code.APPS \
                    and claude_code.request(now) == question:
                claude_code.answer(question, key == "M1")
                return None
            return claude_code.NEEDS_INPUT if key == "M1" and not self._request else None
        return next((s["open"] for s in self.signals if s["key"] == key and s["open"]), None)

    @staticmethod
    def _can_borrow(device) -> bool:
        layout = onboard.layout(device)
        return layout is not None and WHEEL_UP in layout["factory"]

    def functions(self, device, status) -> dict:
        """{button: function} to borrow right now"""
        if not self._can_borrow(device):
            return {}
        result = {MACRO_KEYS[signal["key"]]: actions.slot_function(signal_slot(signal["key"]))
                  for signal in self.signals if signal["open"] and signal["key"] in MACRO_KEYS}
        if status == "waiting":
            for key in ("M1", "M2") if self._request else ("M1",):
                result[MACRO_KEYS[key]] = actions.slot_function(signal_slot(key))
        wheel = WHEELS.get(state.app_rules().get(self.front, {}).get("wheel", ""), WHEELS[""])[1]
        if wheel:
            result.update({WHEEL_UP: shortcut(*wheel[0]), WHEEL_DOWN: shortcut(*wheel[1])})
        return result

    # Lights
    def _effect(self, device, now):
        """What the user chose; remembered, because from now on the keyboard only reports our picture."""
        pid = device["pid"]
        saved = state.saved_effect(pid, "all")
        if pid not in self._effects:
            if now < self._no_effect.get(pid, 0):
                return {}
            effect = state.current_effect(device, "all")
            if not effect or effect.get("effect") == "custom" and not state.key_colors(pid):  # of another app
                self._no_effect[pid] = now + PAUSE_AFTER_ERROR
                return {}
            if effect != saved and effect.get("effect") != "custom":
                state.remember_effect(pid, "all", effect)
            self._effects[pid] = effect
        elif saved:
            self._effects[pid] = saved  # changed in the settings window
        return self._effects[pid]

    def _draw(self, device, now, status):
        pid = device["pid"]
        picture = self.picture(device, now, status)
        if picture is None:
            if pid in self._effects:
                self._own_lights(device, self._effect(device, now))
                del self._effects[pid]
                self._last.pop(pid, None)
        elif picture != self._last.get(pid):
            (razer.stream_key_colors if status in ("working", "waiting") else razer.set_key_colors)(device, picture)
            self._last[pid] = picture

    @staticmethod
    def _own_lights(device, effect):
        if effect.get("effect") == "custom":
            razer.set_key_colors(device, state.key_colors(device["pid"]))
        elif effect:
            razer.set_effect(device, "all", **effect)

    # Functions
    def _borrow(self, device, status, now):
        wanted, before = self.functions(device, status), self._borrowed.setdefault(device["pid"], {})
        for button in [b for b in before if b not in wanted]:
            self._give_back(device, button, before[button])
            del before[button]
        same = self._checked.get(device["pid"], (None, 0))
        if same[0] == wanted and 0 <= now - same[1] < CHECK_EVERY:
            return
        for button, function in wanted.items():
            if button not in before:
                before[button] = onboard.read(device, button, onboard.LIVE)
            onboard.use(device, button, function)
        self._checked[device["pid"]] = (wanted, now)

    @staticmethod
    def _give_back(device, button, function):
        if state.is_switched():
            onboard.use(device, button, function)
        else:  # the stored function may be newer than the one from before
            onboard.end_use(device, [button])

    def release(self):
        """Give all functions back, before a profile changes them. The caller holds the lock."""
        self._checked.clear()
        for pid, before in self._borrowed.items():
            for button, function in list(before.items()):
                try:
                    self._give_back(self.devices[pid], button, function)
                    del before[button]
                except (KeyError, RazerError) as e:
                    logger.warning("Button %#x is not back yet: %s", button, e)

    # Life
    def connected(self, devices, new=()):
        """All connected devices, and the ids of those that were just connected."""
        with self.lock:
            self.devices = {d["pid"]: d for d in keyboards(devices)}
            self._moving = []
            for pid in new:
                for known in (self._effects, self._last, self._borrowed, self._checked, self._not_before,
                              self._no_effect):
                    known.pop(pid, None)
                if pid in self.devices:
                    self._recover(self.devices[pid])

    def _recover(self, device):
        """Undo what is left if the app was stopped in the middle."""
        try:
            effect, saved = razer.get_effect(device, "all") or {}, state.saved_effect(device["pid"], "all")
            if effect.get("effect") == "custom" and saved and saved.get("effect") != "custom":
                self._own_lights(device, saved)
            if self._can_borrow(device):  # the menu bar app uses the profile of an app again after this
                onboard.end_use(device, [WHEEL_UP, WHEEL_DOWN, *MACRO_KEYS.values()])
        except RazerError as e:
            logger.info("%s: %s", device["name"], e)

    def redraw(self):
        """Something else changed the lights."""
        self._last.clear()
        self._wake.set()

    def soon(self):
        self._wake.set()

    def step(self, now) -> float:
        """Show what there is to show. -> seconds until the next look"""
        self.signals = read_signals(now)
        if self.countdown and now >= self.countdown[1]:
            self.countdown = None
        status, dark = self.claude(now), self.dark()
        if self.settings.get("claude_keys") != "off" and self.devices and not 0 <= now - self._told < 20:
            claude_code.still_running()
            self._told = now
        self._request = claude_code.request(now) \
            if status == "waiting" and not dark and self.front in claude_code.APPS else None
        shown, started = False, time.monotonic()
        self._moving = []
        if dark or status not in ("working", "waiting"):
            razer.end_streams()
        with self.lock:
            if self._stopped:
                return 1
            for pid, device in list(self.devices.items()):
                if now < self._not_before.get(pid, 0):
                    continue
                try:
                    self._borrow(device, None if dark else status, now)
                    if not dark:
                        self._draw(device, now, status)
                        shown = shown or self._can_borrow(device) and device["pid"] in self._last
                        if status == "working" and pid in self._last:
                            self._moving.append(device)
                except RazerError as e:
                    logger.info("%s: %s", device["name"], e)
                    self._not_before[pid] = now + PAUSE_AFTER_ERROR
        if not self._request or not shown:
            self._seen = None
        elif not self._seen or self._seen[0] != self._request:
            self._seen = (self._request, now + time.monotonic() - started)
        if dark or not self._effects:
            return 1
        if self._moving:
            return MOVE_FOR
        blinking = status == "waiting" or any(s["blink"] for s in self.signals) \
            or self.countdown and self.countdown[1] - now <= WARN_AT
        return 0.5 - now % 0.5 if blinking else 0.5 if status else 1  # right after the next blink

    def move(self, seconds):
        """Let the wave run until the next step. Costs a picture every FRAME_TIME, but nothing else."""
        end = time.monotonic() + seconds
        while (started := time.monotonic()) < end and not self._stopped:
            with self.lock:
                for device in list(self._moving) if not self._stopped else ():
                    picture = self.picture(device, time.time(), "working", moving=True)
                    try:
                        razer.stream_key_colors(device, picture)
                        self._last[device["pid"]] = picture
                    except RazerError as e:
                        logger.info("%s: %s", device["name"], e)
                        self._moving.remove(device)
                        self._not_before[device["pid"]] = time.time() + PAUSE_AFTER_ERROR
                if not self._moving:
                    return
            took = time.monotonic() - started
            if self._wake.wait(max(FRAME_TIME - took, took)):  # a slow keyboard gets half of the time for itself
                return

    def run(self):
        while not self._stopped:
            try:
                delay = self.step(time.time())
                if self._moving:
                    self.move(delay)
                    delay = 0
            except Exception:
                logger.exception("Nothing can be shown on the keyboard")
                delay = PAUSE_AFTER_ERROR
            self._wake.wait(delay)
            self._wake.clear()

    def stop(self, timeout=3):
        """The app quits: give back the lights and the functions."""
        self._stopped = True
        if not self.lock.acquire(timeout=timeout):
            logger.warning("The keyboard is busy, its lights come back with the next start")
            return
        try:
            self.release()
            for pid in self._effects.keys() & self.devices.keys():
                self._own_lights(self.devices[pid], self._effects[pid])
        except RazerError as e:
            logger.info("The lights are not back: %s", e)
        finally:
            self.lock.release()

    def flash(self, times=3, pause=0.35):
        """Blink red: the mouse needs charging."""
        with self.lock:
            for device in list(self.devices.values()):
                try:
                    if self.dark() or not self._effect(device, time.time()):
                        continue  # there would be no way back
                    for color in (RED, OFF) * times:
                        razer.set_key_colors(device, everywhere(device["spec"]["frame"], color))
                        time.sleep(pause)
                except RazerError as e:
                    logger.info("%s: %s", device["name"], e)
        self.redraw()
