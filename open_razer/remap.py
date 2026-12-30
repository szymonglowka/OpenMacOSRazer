"""Key remapping with hidutil, a tool built into macOS.

macOS does the remapping for the chosen device only. This app never sees which
keys are pressed. A mapping lasts until the device is unplugged or the Mac
restarts, so the menu bar app applies it again.
"""

import json
import subprocess

from open_razer.hardware import RAZER_VID, RazerError

_KEYBOARD, _CONSUMER = 0x7_0000_0000, 0xC_0000_0000

KEYS = {chr(ord("A") + i): 0x04 + i for i in range(26)}
KEYS.update({str((i + 1) % 10): 0x1E + i for i in range(10)})
KEYS.update({f"F{i + 1}": 0x3A + i for i in range(12)})
KEYS.update({f"F{i + 13}": 0x68 + i for i in range(8)})
KEYS.update({
    "Return": 0x28, "Escape": 0x29, "Backspace": 0x2A, "Tab": 0x2B, "Space": 0x2C, "- (minus)": 0x2D,
    "= (equals)": 0x2E, "[": 0x2F, "]": 0x30, "\\": 0x31, "; (semicolon)": 0x33, "' (quote)": 0x34,
    "` (backtick)": 0x35, ", (comma)": 0x36, ". (period)": 0x37, "/": 0x38, "Caps Lock": 0x39,
    "Print Screen": 0x46, "Scroll Lock": 0x47, "Pause": 0x48, "Insert": 0x49, "Home": 0x4A, "Page Up": 0x4B,
    "Delete": 0x4C, "End": 0x4D, "Page Down": 0x4E, "Right Arrow": 0x4F, "Left Arrow": 0x50, "Down Arrow": 0x51,
    "Up Arrow": 0x52, "Num Lock": 0x53, "Keypad /": 0x54, "Keypad *": 0x55, "Keypad -": 0x56, "Keypad +": 0x57,
    "Keypad Enter": 0x58, **{f"Keypad {(i + 1) % 10}": 0x59 + i for i in range(10)}, "Keypad .": 0x63,
    "ISO key next to left Shift": 0x64, "Menu": 0x65, "Left Control": 0xE0, "Left Shift": 0xE1,
    "Left Option (Alt)": 0xE2, "Left Command (Win)": 0xE3, "Right Control": 0xE4, "Right Shift": 0xE5,
    "Right Option (Alt)": 0xE6, "Right Command (Win)": 0xE7,
})
KEYS = {name: _KEYBOARD | usage for name, usage in KEYS.items()}
TARGETS = {
    "Do nothing": _KEYBOARD,
    "Play / Pause": _CONSUMER | 0xCD, "Next track": _CONSUMER | 0xB5, "Previous track": _CONSUMER | 0xB6,
    "Mute": _CONSUMER | 0xE2, "Volume up": _CONSUMER | 0xE9, "Volume down": _CONSUMER | 0xEA,
    **KEYS,
}


def valid(mapping) -> dict:
    """Only the entries of a saved mapping that this version understands."""
    if not isinstance(mapping, dict):
        return {}
    return {k: v for k, v in mapping.items() if k in KEYS and isinstance(v, str) and v in TARGETS}


def apply(pid: int, mapping: dict):
    """Replace the key mapping of one device; an empty mapping resets it."""
    entries = [{"HIDKeyboardModifierMappingSrc": KEYS[source], "HIDKeyboardModifierMappingDst": TARGETS[target]}
               for source, target in mapping.items()]
    command = ["/usr/bin/hidutil", "property", "--matching", json.dumps({"VendorID": RAZER_VID, "ProductID": pid}),
               "--set", json.dumps({"UserKeyMapping": entries})]
    try:
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        raise RazerError("macOS did not accept the key mapping.") from e
