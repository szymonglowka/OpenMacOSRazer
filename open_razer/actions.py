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
ACTION_SLOTS = 27  # the last five belong to signals, see keyboard_show.py
_SLOT_NAMES = [str(slot) for slot in range(ACTION_SLOTS)]
_CARBON_MODIFIERS = {"⌘": 0x0100, "⇧": 0x0200, "⌥": 0x0800, "⌃": 0x1000}
PASTE_DELAY = 150  # milliseconds that the app gets to put the text on the clipboard


def _modifiers(signs):
    return sum(onboard.MODIFIERS[sign] for sign in signs)


def slot_function(slot) -> bytes:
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
    for name, action in state.load()["actions"].items():
        if name in _SLOT_NAMES and _valid(action) and type(action.get("pid")) is int \
                and type(action.get("button")) is int:
            result[int(name)] = action
    return result


def _valid(action) -> bool:
    return isinstance(action, dict) and action.get("kind") in list(KINDS) and isinstance(action.get("value"), str) \
        and bool(action["value"].strip()) and not action["value"].startswith("-") \
        and isinstance(action.get("name", ""), str)


def find(device, button, function):
    """The action a button starts, or None."""
    for action in load().values():
        if (action["pid"], action["button"], action.get("function")) == (device["pid"], button, function.hex()):
            return action
    return None


def describe(action) -> str:
    return f"{KINDS[action['kind']]} {action.get('name') or action['value']}"


def texts(device, functions) -> dict:
    """{button: what it does}, for the window"""
    result = {button: onboard.describe(function) for button, function in functions.items()}
    for action in load().values():
        button = action["button"]
        if action["pid"] == device["pid"] and button in functions and functions[button].hex() == action.get("function"):
            result[button] = describe(action)
    return result


def _public(action):
    return {key: action.get(key, "") for key in ("kind", "value", "name")}


def _slot(device, button, borrowed=False):
    used = load()
    mine = [s for s, a in used.items() if (a["pid"], a["button"], bool(a.get("borrowed"))) ==
            (device["pid"], button, borrowed)]
    free = [s for s in range(ACTION_SLOTS) if s not in used]
    if not mine and not free:
        raise RazerError(f"All {ACTION_SLOTS} Mac actions are in use.")
    return (mine or free)[0]


def _remember(slot, action, device, button, function, **extra):
    with state._change() as data:
        data["actions"][str(slot)] = {**_public(action), "pid": device["pid"], "button": button,
                                      "function": function.hex(), **extra}


def assign(device, button, action):
    """Let a button start an action: {"kind", "value", "name"}."""
    if not _valid(action):
        raise RazerError("Choose what the button should do first.")
    slot = _slot(device, button)
    if action["kind"] == "text" and onboard.layout(device)["macros"]:
        onboard.assign_macro(device, button, _paste_steps(slot))
    else:
        onboard.assign(device, button, slot_function(slot))
    _remember(slot, action, device, button, onboard.read(device, button))


def forget(device, button=None):
    """Drop the action of a button (None: of all buttons) that got another function."""
    with state._change() as data:
        data["actions"] = {slot: a for slot, a in data["actions"].items()
                           if a.get("pid") != device["pid"] or button not in (None, a.get("button"))}


def end_borrowed(pid):
    """Drop the actions that only the profile of an app needed."""
    if any(a.get("borrowed") for a in load().values()):
        with state._change() as data:
            data["actions"] = {slot: a for slot, a in data["actions"].items()
                               if a.get("pid") != pid or not a.get("borrowed")}


# Which combination a button sends depends on the free slots, so profiles save the action itself.

def with_actions(device, buttons) -> dict:
    """Add the actions to what onboard.capture() returned."""
    for name, entry in buttons.items():
        action = find(device, int(name, 16), bytes.fromhex(entry["function"]))
        if action:
            entry["action"] = _public(action)
    return buttons


def restore(device, buttons, temporary=False) -> list:
    """onboard.restore() for buttons that may have actions. -> changed buttons"""
    known = onboard.all_buttons(device)
    wanted = {int(name, 16): entry["action"] for name, entry in buttons.items() if _valid(entry.get("action"))}
    wanted = {button: action for button, action in wanted.items() if button in known}
    plain = {name: {"keep": True, **entry} if int(name, 16) in wanted else entry for name, entry in buttons.items()}
    changed = onboard.restore(device, plain, temporary)
    stored = onboard.read_many(device, list(wanted))
    for button, action in wanted.items():
        now = find(device, button, stored[button])
        if now and _public(now) == _public(action):
            continue
        if not temporary:
            assign(device, button, action)
        elif action["kind"] == "text" and onboard.layout(device)["macros"]:
            logger.info("Button %#x: pasting needs a macro that is not in the device", button)
            continue
        else:
            slot = _slot(device, button, borrowed=True)
            _remember(slot, action, device, button, slot_function(slot), borrowed=True)
            onboard.use(device, button, slot_function(slot))
        changed.append(button)
    if not temporary:
        with state._change() as data:  # the other buttons have no action any more
            data["actions"] = {slot: a for slot, a in data["actions"].items()
                               if a.get("pid") != device["pid"] or a.get("button") in wanted}
    return changed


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


def _clipboard():
    from AppKit import NSPasteboard
    return NSPasteboard.generalPasteboard()


def _copy(text):
    from AppKit import NSPasteboardTypeString
    board = _clipboard()
    board.clearContents()
    board.setString_forType_(text, NSPasteboardTypeString)
    return board.changeCount()


def _clipboard_items() -> list:
    """Everything on the clipboard, also pictures and formatted text."""
    from AppKit import NSPasteboardItem
    items = []
    for old in _clipboard().pasteboardItems() or []:
        item = NSPasteboardItem.alloc().init()
        for kind in old.types():
            data = old.dataForType_(kind)
            if data is not None:
                item.setData_forType_(data, kind)
        items.append(item)
    return items


class _Paste:
    """Puts a text on the clipboard for a moment."""
    before, change = None, None

    @classmethod
    def start(cls, text, later):
        if cls.before is None or cls.change != _clipboard().changeCount():  # else it still holds our last text
            cls.before = _clipboard_items()
        cls.change = change = _copy(text)
        later(1.5, cls.end, change)

    @classmethod
    def end(cls, change):
        if change != cls.change:
            return  # a newer text is being pasted
        if _clipboard().changeCount() == change:  # nobody copied anything since
            _clipboard().clearContents()
            if cls.before:
                _clipboard().writeObjects_(cls.before)
        cls.before = None


def run(action, later):
    """Do it. Main thread only; `later(seconds, func, *args)` calls a function there again."""
    kind, value = action["kind"], action["value"]
    if kind == "text":
        if onboard.ONBOARD.get(action.get("pid"), {}).get("macros"):
            _Paste.start(value, later)
        else:  # a mouse cannot press ⌘V afterwards, so the text stays
            _copy(value)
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
