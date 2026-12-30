"""Button assignments and macros in the memory of the device, as Synapse stores them.

They work without this app and on any computer. The format was documented by
geezmolycos/razerqdhid and AaronKhoolb/Razer-BSK-V3-X-HS-on-Mac, and checked
on the devices in onboard_layouts.py.

A function is 7 bytes: category, length of the data, 5 bytes of data.
"""

import logging
import struct
import time

from open_razer import hardware, protocol
from open_razer.hardware import RazerError
from open_razer.onboard_layouts import ONBOARD
from open_razer.remap import KEYS, TARGETS

logger = logging.getLogger(__name__)

TID = 0x1F
PROFILE = 1  # the stored profile; devices copy it to the active one at once

OFF, MOUSE, KEY, MACRO_TIMES, MACRO_HOLD, MACRO_TOGGLE, DPI, MEDIA, DOUBLE_CLICK, SHIFT_LAYER = (
    0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x0A, 0x0B, 0x0C)
MACROS = (MACRO_TIMES, MACRO_HOLD, MACRO_TOGGLE)

USAGES = {name: usage & 0xFF for name, usage in KEYS.items()}
USAGE_NAMES = {usage: name for name, usage in USAGES.items()}
MEDIA_USAGES = {name: usage & 0xFFFF for name, usage in TARGETS.items() if usage >> 32 == 0xC}
MEDIA_NAMES = {usage: name for name, usage in MEDIA_USAGES.items()}
MOUSE_ACTIONS = {"Left click": 1, "Right click": 2, "Middle click": 3, "Back": 4, "Forward": 5, "Scroll up": 9,
                 "Scroll down": 10, "Scroll left": 0x68, "Scroll right": 0x69}
MOUSE_NAMES = {code: name for name, code in MOUSE_ACTIONS.items()}
DPI_ACTIONS = {"Next DPI step": 6, "Previous DPI step": 7}
DPI_NAMES = {code: name for name, code in DPI_ACTIONS.items()}
MODIFIERS = {"⌃": 0x01, "⌥": 0x04, "⇧": 0x02, "⌘": 0x08}  # left-hand keys, in the order macOS shows them

MACRO_BASES = (0x4F00, 0x5000)  # ids of our macros: base + key
MAX_MACRO_BYTES = 1020
CHUNK = 64


def layout(device):
    """What is known about the buttons of a device, or None."""
    return ONBOARD.get(device["pid"])


def _function(category, *data) -> bytes:
    return bytes([category, len(data), *data, *[0] * (5 - len(data))])


def off() -> bytes:
    return _function(OFF)


def key(usage, modifiers=0) -> bytes:
    return _function(KEY, modifiers, usage)


def media(usage) -> bytes:
    return _function(MEDIA, usage >> 8, usage & 0xFF)


def mouse(code) -> bytes:
    return _function(MOUSE, code)


def double_click() -> bytes:
    return _function(DOUBLE_CLICK, 1)


def dpi(action) -> bytes:
    return _function(DPI, action)


def factory(device, button) -> bytes:
    return bytes.fromhex(layout(device)["factory"][button])


def describe(function: bytes) -> str:
    """A short name for a function, also for ones this app cannot create."""
    category, data = function[0], function[2:]
    if category == OFF:
        return "Off"
    if category == KEY:
        held = "".join(sign for sign, bit in MODIFIERS.items() if data[0] & (bit | bit << 4))
        if not data[1]:
            return held or "Off"
        return held + USAGE_NAMES.get(data[1], f"Key {data[1]:#04x}")
    if category == MEDIA:
        return MEDIA_NAMES.get(data[0] << 8 | data[1], "Media key")
    if category == MOUSE:
        return MOUSE_NAMES.get(data[0], "Mouse button")
    if category == DPI:
        return DPI_NAMES.get(data[0], "DPI function")
    return {DOUBLE_CLICK: "Double click", SHIFT_LAYER: "Hypershift", MACRO_TIMES: "Macro", MACRO_HOLD: "Macro",
            MACRO_TOGGLE: "Macro", 0x11: "Default"}.get(category, "Other function")


# --- Reading and writing -------------------------------------------------------

def _check_button(device, button):
    known = layout(device)
    if known is None or button not in known["factory"] or button in known.get("locked", ()):
        raise RazerError("This button cannot be changed.")
    return known


def read(device, button) -> bytes:
    command = layout(device)["command"]
    args = hardware.query(device, protocol.construct_razer_report(TID, 0x02, 0x80 | command, 10, [PROFILE, button, 0]),
                          "read_button")
    if args is None:
        raise RazerError(hardware.failure_reason(device))
    if args[1] != button:
        raise RazerError("The device did not report its buttons. Try again.")
    return bytes(args[3:10])


def _write(device, button, function):
    command = layout(device)["command"]
    report = protocol.construct_razer_report(TID, 0x02, command, 10, [PROFILE, button, 0, *function])
    hardware.send(device, [report], "write_button")
    if read(device, button) != function:
        raise RazerError("The device did not keep the new function.")


def assign(device, button, function: bytes):
    """Store a function for a button. Writes nothing if it is there already."""
    _check_button(device, button)
    old = read(device, button)
    if old != function:
        _write(device, button, function)
        _discard_macro(device, button, old)


def reset(device, button):
    assign(device, button, factory(device, button))


def reset_all(device):
    known = layout(device)
    for button in known["factory"]:
        if button not in known.get("locked", ()):
            reset(device, button)


# --- Macros ----------------------------------------------------------------------
# Steps are ("down", usage), ("up", usage) and ("wait", milliseconds).

def finish_steps(steps) -> list:
    """Release every key that is still held, so that no key can get stuck."""
    held, result = [], []
    for action, value in steps:
        if action == "down":
            if value in held:
                continue
            held.append(value)
        elif action == "up":
            if value not in held:
                continue
            held.remove(value)
        result.append((action, value))
    return result + [("up", usage) for usage in reversed(held)]


def encode_steps(steps) -> bytes:
    data = b""
    for action, value in finish_steps(steps):
        if action == "wait":
            value = max(1, min(0xFFFF, int(value)))
            data += bytes([0x11, value]) if value < 256 else bytes([0x12, value >> 8, value & 0xFF])
        else:
            data += bytes([0x01 if action == "down" else 0x02, value])
    if not data:
        raise RazerError("The macro is empty.")
    # The device drops the end of a macro unless its length is 4 more than a
    # multiple of 8. Fill up with pauses, so that only a pause could get lost.
    if len(data) % 2:
        data += bytes([0x12, 0, 1])
    while len(data) % 8 != 4:
        data += bytes([0x11, 1])
    if len(data) > MAX_MACRO_BYTES:
        raise RazerError("The macro is too long.")
    return data


def decode_steps(data: bytes) -> list:
    """Steps of a stored macro. Raises ValueError for actions this app does not know."""
    steps, i = [], 0
    while i < len(data):
        code = data[i]
        if code in (0x01, 0x02) and i + 1 < len(data):
            steps.append(("down" if code == 1 else "up", data[i + 1]))
            i += 2
        elif code == 0x11 and i + 1 < len(data):
            steps.append(("wait", data[i + 1]))
            i += 2
        elif code == 0x12 and i + 2 < len(data):
            steps.append(("wait", data[i + 1] << 8 | data[i + 2]))
            i += 3
        else:
            raise ValueError(f"Unknown macro action {code:#04x}")
    while steps and steps[-1] == ("wait", 1):  # filling
        steps.pop()
    return steps


def _macro_report(command, args, size=None):
    return protocol.construct_razer_report(TID, 0x06, command, len(args) if size is None else size, list(args))


def _macro_size(device, macro_id) -> int:
    args = hardware.query(device, _macro_report(0x88, struct.pack(">HI", macro_id, 0)), "macro_size")
    if args is None:
        raise RazerError(hardware.failure_reason(device))
    return struct.unpack(">I", bytes(args[2:6]))[0]


def _read_macro(device, macro_id) -> bytes:
    size, data = _macro_size(device, macro_id), b""
    if size > MAX_MACRO_BYTES:
        raise RazerError("This macro is too long to show here.")
    while len(data) < size:
        args = hardware.query(device, _macro_report(0x89, struct.pack(">HIB", macro_id, len(data), CHUNK), 7 + CHUNK),
                              "read_macro")
        count = 0 if args is None else min(CHUNK, args[6])
        if not count:
            break
        data += bytes(args[7:7 + count])
    return data[:size]


def _delete_macro(device, macro_id):
    hardware.send(device, [_macro_report(0x03, struct.pack(">H", macro_id))], "delete_macro")


def _discard_macro(device, button, function):
    """Delete the macro a button used, if this app created it for that button."""
    macro_id = function[2] << 8 | function[3]
    if function[0] in MACROS and macro_id in [base + button for base in MACRO_BASES]:
        try:
            _delete_macro(device, macro_id)
        except RazerError as e:  # only wastes a little memory
            logger.warning("Old macro %#06x was not deleted: %s", macro_id, e)


def read_macro(device, function) -> list:
    """Steps of the macro that a function starts."""
    try:
        return decode_steps(_read_macro(device, function[2] << 8 | function[3]))
    except ValueError as e:
        raise RazerError("This macro was made in another app and cannot be shown.") from e


def assign_macro(device, button, steps, mode=MACRO_TIMES, times=1):
    """Store a macro and let a button start it.

    The new macro is written next to the old one and checked before the button
    is switched over, so a failure leaves the button as it was."""
    if not _check_button(device, button)["macros"]:
        raise RazerError(f"{device['name']} cannot store macros.")
    data, old = encode_steps(steps), read(device, button)
    used = old[2] << 8 | old[3] if old[0] in MACROS else None
    macro_id = next(base + button for base in MACRO_BASES if base + button != used)
    if _macro_size(device, macro_id):
        _delete_macro(device, macro_id)
    try:
        hardware.send(device, [_macro_report(0x08, struct.pack(">HI", macro_id, len(data)))], "macro_size")
        for start in range(0, len(data), CHUNK):
            part = data[start:start + CHUNK]
            hardware.send(device, [_macro_report(0x09, struct.pack(">HIB", macro_id, start, len(part)) + part)],
                          "write_macro")
        time.sleep(0.05)
        if _read_macro(device, macro_id) != data:
            raise RazerError("The device did not store the macro correctly. Nothing was changed.")
        ident = (macro_id >> 8, macro_id & 0xFF)
        function = _function(mode, *ident, max(1, min(255, times))) if mode == MACRO_TIMES else _function(mode, *ident)
        _write(device, button, function)
    except RazerError:
        if read(device, button)[2:4] != macro_id.to_bytes(2, "big"):
            _delete_macro(device, macro_id)
        raise
    _discard_macro(device, button, old)
