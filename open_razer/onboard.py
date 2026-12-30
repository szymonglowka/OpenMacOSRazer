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
STORED, LIVE = 1, 0  # writing the stored profile changes the live one too; the live one alone is temporary
READ_AT_ONCE = 48  # buttons in one conversation, about 0.3 seconds
SHIFT = 0x200  # added to a button: its function while Hypershift (mouse) or Fn (keyboard) is held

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


class UnknownMacro(RazerError):
    """A macro that works in the device but that this app cannot show."""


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


def hypershift() -> bytes:
    return _function(SHIFT_LAYER, 1)


def dpi(action) -> bytes:
    return _function(DPI, action)


def factory(device, button) -> bytes:
    known, key = layout(device), button & 0xFF
    changed = known["shift_factory"] if button & SHIFT else {}
    return bytes.fromhex(changed.get(key) or known["factory"][key])


def buttons(device) -> list:
    """All buttons that can be changed, without their Hypershift functions; the extra ones come first."""
    known = layout(device)
    return sorted(set(known["factory"]) - set(known.get("locked", ())), key=lambda b: b not in known.get("extra", ()))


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
    if known is None or button & 0xFF not in known["factory"] or button & 0xFF in known.get("locked", ()):
        raise RazerError("This button cannot be changed.")
    return known


def _address(button, profile):
    return [profile, button & 0xFF, int(bool(button & SHIFT))]


def read_many(device, wanted, profile=STORED) -> dict:
    """{button: function}"""
    command, result = 0x80 | layout(device)["command"], {}
    for start in range(0, len(wanted), READ_AT_ONCE):  # in between, others get a turn
        part = wanted[start:start + READ_AT_ONCE]
        reports = [protocol.construct_razer_report(TID, 0x02, command, 10, _address(b, profile)) for b in part]
        for _ in range(3):  # other software may have taken an answer
            pairs = list(zip(part, hardware.query_all(device, reports, "read_buttons"), strict=True))
            if all(args[1] == button & 0xFF for button, args in pairs):
                break
        else:
            raise RazerError("The device did not report its buttons. Try again.")
        result.update((button, bytes(args[3:10])) for button, args in pairs)
    return result


def read(device, button, profile=STORED) -> bytes:
    return read_many(device, [button], profile)[button]


def all_buttons(device) -> list:
    """The buttons that can be changed, each also with Hypershift."""
    return [button | shift for button in buttons(device) for shift in (0, SHIFT)]


def _write(device, button, function, profile=STORED):
    command = layout(device)["command"]
    report = protocol.construct_razer_report(TID, 0x02, command, 10, [*_address(button, profile), *function])
    hardware.send(device, [report], "write_button")
    if read(device, button, profile) != function:
        raise RazerError("The device did not keep the new function.")


def assign(device, button, function: bytes):
    """Store a function for a button. Writes nothing if it is there already."""
    _check_button(device, button)
    old = read(device, button)
    if old != function:
        _write(device, button, function)
        if not (function[0] in MACROS and function[2:4] == old[2:4]):  # else it is still in use
            _discard_macro(device, button, old)


def use(device, button, function: bytes):
    """Use a function without storing it, until end_use() or until the device is reconnected."""
    _check_button(device, button)
    if read(device, button, LIVE) != function:
        _write(device, button, function, LIVE)


def end_use(device, wanted=None):
    """Undo restore(temporary=True): the stored functions count again, for all or for the given buttons."""
    wanted = all_buttons(device) if wanted is None else wanted
    stored, live = read_many(device, wanted), read_many(device, wanted, LIVE)
    for button in wanted:
        if live[button] != stored[button]:
            _write(device, button, stored[button], LIVE)


def capture(device) -> dict:
    """Everything that is not a factory function, ready for JSON."""
    result = {}
    for button, function in read_many(device, all_buttons(device)).items():
        if function == factory(device, button):
            continue
        entry = {"function": function.hex()}
        if function[0] in MACROS:
            try:
                entry["steps"] = [list(step) for step in read_macro(device, function)]
            except UnknownMacro:  # restore() leaves this button alone
                entry["keep"] = True
        result[f"{button:03X}"] = entry
    return result


def _saved(entry):
    """(function, macro steps or None) of a captured entry, None to leave the button alone.
    Raises ValueError if it is damaged."""
    if entry.get("keep"):
        return None
    function = bytes.fromhex(entry["function"])
    if len(function) != 7:
        raise ValueError("wrong length")
    return function, valid_steps(entry["steps"]) if function[0] in MACROS else None


def restore(device, saved: dict, temporary=False) -> list:
    """Make the buttons what capture() returned: stored, or only until end_use(). -> changed buttons

    A macro cannot be used temporarily unless the button has the same one stored,
    because every macro has to be written to the memory of the device."""
    wanted, known = {}, all_buttons(device)
    for name, entry in saved.items():
        button = int(name, 16)
        if button in known:
            wanted[button] = _saved(entry)
    now, changed = read_many(device, known, LIVE if temporary else STORED), []
    for button in known:
        saved_function = wanted.get(button, (factory(device, button), None))
        if saved_function is None:
            if not temporary:
                continue
            saved_function = read(device, button), None
        function, steps = saved_function
        if steps is not None:
            stored = read(device, button) if temporary else now[button]
            if stored[0] in MACROS and finish_steps(read_macro(device, stored)) == finish_steps(steps):
                function = function[:2] + stored[2:4] + function[4:]
            elif temporary:
                logger.info("Button %#x: its macro is not in the device, keeping the stored function", button)
                function = stored
            else:
                assign_macro(device, button, steps, function[0], function[4] or 1)
                changed.append(button)
                continue
        if now[button] == function:
            continue
        changed.append(button)
        if temporary:
            _write(device, button, function, LIVE)
        else:
            assign(device, button, function)
    return changed


def reset(device, button):
    assign(device, button, factory(device, button))


def reset_all(device):
    for button, function in read_many(device, all_buttons(device)).items():
        if function != factory(device, button):
            reset(device, button)


# --- Macros ----------------------------------------------------------------------
# Steps are ("down", usage), ("up", usage) and ("wait", milliseconds).

def valid_steps(steps) -> list:
    """Steps read from a file. Raises ValueError if they are damaged."""
    result = []
    for step in steps if isinstance(steps, list) else [None]:
        if not isinstance(step, (list, tuple)) or len(step) != 2 or step[0] not in ("down", "up", "wait") \
                or type(step[1]) is not int or not 0 <= step[1] <= (0xFFFF if step[0] == "wait" else 0xFF):
            raise ValueError("Damaged macro step")
        result.append(tuple(step))
    return result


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
        raise UnknownMacro("This macro is too long to show here.")
    while len(data) < size:
        args = hardware.query(device, _macro_report(0x89, struct.pack(">HIB", macro_id, len(data), CHUNK), 7 + CHUNK),
                              "read_macro")
        count = 0 if args is None else min(CHUNK, args[6])
        if not count:  # half a macro must never be taken for a whole one
            raise RazerError("The device did not send the whole macro. Try again.")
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
        raise UnknownMacro("This macro was made in another app and cannot be shown.") from e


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
        if _macro_size(device, macro_id) != len(data) or _read_macro(device, macro_id) != data:
            raise RazerError("The device did not store the macro correctly. Nothing was changed.")
        ident = (macro_id >> 8, macro_id & 0xFF)
        function = _function(mode, *ident, max(1, min(255, times))) if mode == MACRO_TIMES else _function(mode, *ident)
        _write(device, button, function)
    except RazerError:
        if read(device, button)[2:4] != macro_id.to_bytes(2, "big"):
            _delete_macro(device, macro_id)
        raise
    _discard_macro(device, button, old)
