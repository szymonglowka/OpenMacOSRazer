"""Buttons that do something on the Mac: open an app, run a shortcut, paste a text.

The device sends a key combination that nobody types, ⌃⌥⇧F13 for example. The
menu bar app asks macOS for exactly these combinations, so it needs no
permission and never sees any other key.
"""

import ctypes
import ctypes.util
import logging
import os
import plistlib
import subprocess

from open_razer import onboard, state
from open_razer.hardware import RazerError
from open_razer.mac_keys import MAC_KEYS

logger = logging.getLogger(__name__)

KINDS = {"app": "Open", "shortcut": "Run shortcut", "text": "Paste"}
_COMBINATIONS = ("⌃⌥⇧", "⌃⌥⌘", "⌃⇧⌘", "⌥⇧⌘")
SLOTS = [(signs, f"F{number}") for signs in _COMBINATIONS for number in range(13, 21)]
_CARBON_MODIFIERS = {"⌘": 0x0100, "⇧": 0x0200, "⌥": 0x0800, "⌃": 0x1000}
PASTE_DELAY = 150  # milliseconds that the app gets to put the text on the clipboard


def _modifiers(signs):
    return sum(onboard.MODIFIERS[sign] for sign in signs)


def _function(slot) -> bytes:
    signs, name = SLOTS[slot]
    return onboard.key(onboard.USAGES[name], _modifiers(signs))


def _paste_steps(slot):
    """The keyboard announces the text first, then presses ⌘V itself."""
    signs, name = SLOTS[slot]
    held = [0xE0 + onboard.MODIFIERS[sign].bit_length() - 1 for sign in signs]
    command, v = onboard.USAGES["Left Command (Win)"], onboard.USAGES["V"]
    announce = [("down", onboard.USAGES[name]), ("wait", 20), ("up", onboard.USAGES[name])]
    return [*[("down", key) for key in held], *announce, *[("up", key) for key in held], ("wait", PASTE_DELAY),
            ("down", command), ("down", v), ("wait", 20), ("up", v), ("up", command)]


def load() -> dict:
    """{slot: action}, without damaged entries"""
    result = {}
    for slot, action in state.load()["actions"].items():
        if slot.isdecimal() and int(slot) < len(SLOTS) and action.get("kind") in KINDS \
                and isinstance(action.get("value"), str) and not action["value"].startswith("-"):
            result[int(slot)] = action
    return result


def find(device, button, function):
    """The action a button starts, or None."""
    for slot, action in load().items():
        if (action.get("pid"), action.get("button")) == (device["pid"], button) \
                and _starts(slot, function):
            return action
    return None


def describe(action) -> str:
    return f"{KINDS[action['kind']]} {action.get('name') or action['value']}"


def texts(device, functions) -> dict:
    """{button: what it does}, for the window"""
    result = {button: onboard.describe(function) for button, function in functions.items()}
    for slot, action in load().items():
        function = functions.get(action.get("button")) if action.get("pid") == device["pid"] else None
        if function and _starts(slot, function):
            result[action["button"]] = describe(action)
    return result


def _starts(slot, function):
    return function == _function(slot) or function[0] in onboard.MACROS


def assign(device, button, action):
    """Let a button start an action: {"kind", "value", "name"}."""
    if not action["value"].strip() or action["value"].startswith("-"):
        raise RazerError("Choose what the button should do first.")
    used = load()
    slot = next((s for s, a in used.items() if (a.get("pid"), a.get("button")) == (device["pid"], button)), None)
    if slot is None:
        slot = next((s for s in range(len(SLOTS)) if s not in used), None)
    if slot is None:
        raise RazerError(f"All {len(SLOTS)} Mac actions are in use.")
    if action["kind"] == "text" and onboard.layout(device)["macros"]:
        onboard.assign_macro(device, button, _paste_steps(slot))
    else:
        onboard.assign(device, button, _function(slot))
    with state._change() as data:
        data["actions"][str(slot)] = {**action, "pid": device["pid"], "button": button}


def forget(device, button=None):
    """Drop the action of a button (None: of all buttons) that got another function."""
    with state._change() as data:
        data["actions"] = {slot: a for slot, a in data["actions"].items()
                           if a.get("pid") != device["pid"] or button not in (None, a.get("button"))}


# --- Running -------------------------------------------------------------------------

def shortcuts() -> list:
    """Names of the user's shortcuts."""
    try:
        result = subprocess.run(["/usr/bin/shortcuts", "list"], capture_output=True, text=True, timeout=15, check=True)
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning("Cannot list shortcuts: %s", e)
        return []
    return sorted((line for line in result.stdout.splitlines() if line.strip()), key=str.lower)


def app_info(path):
    """(bundle id, name) of an app. Raises RazerError if it is none."""
    try:
        with open(os.path.join(path, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
        return info["CFBundleIdentifier"], os.path.basename(path.rstrip("/")).removesuffix(".app")
    except (OSError, KeyError, ValueError, plistlib.InvalidFileException) as e:
        raise RazerError("This is not an app.") from e


def _clipboard(text=None):
    """Read the text on the clipboard, or replace it."""
    from AppKit import NSPasteboard, NSPasteboardTypeString
    board = NSPasteboard.generalPasteboard()
    if text is None:
        return board.stringForType_(NSPasteboardTypeString)
    board.clearContents()
    board.setString_forType_(text, NSPasteboardTypeString)
    return None


def run(action, later):
    """Do it. Main thread only; `later(seconds, func, *args)` calls a function there again."""
    kind, value = action["kind"], action["value"]
    if kind == "text":
        old = _clipboard()
        _clipboard(value)
        pasted = onboard.ONBOARD.get(action.get("pid"), {}).get("macros")
        if pasted and old is not None:  # a mouse cannot press ⌘V afterwards, so the text stays
            later(1.5, lambda: _clipboard() == value and _clipboard(old))
        return
    command = ["/usr/bin/open", "-b", value] if kind == "app" else ["/usr/bin/shortcuts", "run", value]
    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class _HotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class _EventType(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_uint32), ("event", ctypes.c_uint32)]


def _code(text):
    return int.from_bytes(text.encode(), "big")


class HotKeys:
    """Calls `pressed(slot)` on the main thread for the registered combinations."""

    def __init__(self, pressed):
        self._pressed, self._registered = pressed, {}
        lib = self._lib = ctypes.CDLL(ctypes.util.find_library("Carbon"))
        pointer = ctypes.c_void_p
        lib.GetApplicationEventTarget.restype = pointer
        lib.RegisterEventHotKey.argtypes = [ctypes.c_uint32, ctypes.c_uint32, _HotKeyID, pointer, ctypes.c_uint32,
                                            ctypes.POINTER(pointer)]
        lib.UnregisterEventHotKey.argtypes = [pointer]
        lib.GetEventParameter.argtypes = [pointer, ctypes.c_uint32, ctypes.c_uint32, pointer, ctypes.c_ulong, pointer,
                                          pointer]
        handler_type = ctypes.CFUNCTYPE(ctypes.c_int32, pointer, pointer, pointer)
        self._handler = handler_type(self._handle)  # must outlive the registration
        lib.InstallEventHandler.argtypes = [pointer, handler_type, ctypes.c_ulong, ctypes.POINTER(_EventType), pointer,
                                            pointer]
        lib.InstallEventHandler(lib.GetApplicationEventTarget(), self._handler, 1,
                                ctypes.byref(_EventType(_code("keyb"), 5)), None, None)

    def _handle(self, _call, event, _data):
        found = _HotKeyID()
        self._lib.GetEventParameter(event, _code("----"), _code("hkid"), None, ctypes.sizeof(found), None,
                                    ctypes.byref(found))
        try:
            self._pressed(found.id)
        except Exception:
            logger.exception("Action failed")
        return 0

    def register(self, slots):
        """Listen for exactly these slots."""
        for slot in set(self._registered) - set(slots):
            self._lib.UnregisterEventHotKey(self._registered.pop(slot))
        codes = {name: code for code, name in MAC_KEYS.items()}
        for slot in set(slots) - set(self._registered):
            signs, name = SLOTS[slot]
            reference = ctypes.c_void_p()
            status = self._lib.RegisterEventHotKey(
                codes[name], sum(_CARBON_MODIFIERS[sign] for sign in signs), _HotKeyID(_code("OpRz"), slot),
                self._lib.GetApplicationEventTarget(), 0, ctypes.byref(reference))
            if status:
                logger.warning("macOS does not allow %s%s (error %d)", signs, name, status)
            else:
                self._registered[slot] = reference
