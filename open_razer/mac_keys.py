"""Key codes that macOS reports for a pressed key, by the names in remap.KEYS."""

_ROWS = {
    0: "A S D F H G Z X C V", 11: "B Q W E R Y T 1 2 3 4 6 5", 25: "9 7", 28: "8 0 ]", 31: "O U [ I P",
    37: "L J", 40: "K", 45: "N M", 82: "", 103: "F11", 105: "F13 F16 F14",
}
MAC_KEYS = {start + i: name for start, names in _ROWS.items() for i, name in enumerate(names.split())}
MAC_KEYS.update({
    10: "ISO key next to left Shift", 24: "= (equals)", 27: "- (minus)", 36: "Return", 39: "' (quote)",
    41: "; (semicolon)", 42: "\\", 43: ", (comma)", 44: "/", 47: ". (period)", 48: "Tab", 49: "Space",
    50: "` (backtick)", 51: "Backspace", 53: "Escape", 54: "Right Command (Win)", 55: "Left Command (Win)",
    56: "Left Shift", 57: "Caps Lock", 58: "Left Option (Alt)", 59: "Left Control", 60: "Right Shift",
    61: "Right Option (Alt)", 62: "Right Control", 64: "F17", 65: "Keypad .", 67: "Keypad *", 69: "Keypad +",
    71: "Num Lock", 75: "Keypad /", 76: "Keypad Enter", 78: "Keypad -", 79: "F18", 80: "F19", 90: "F20",
    91: "Keypad 8", 92: "Keypad 9", 96: "F5", 97: "F6", 98: "F7", 99: "F3", 100: "F8", 101: "F9", 109: "F10",
    110: "Menu", 111: "F12", 113: "F15", 114: "Insert", 115: "Home", 116: "Page Up", 117: "Delete", 118: "F4",
    119: "End", 120: "F2", 121: "Page Down", 122: "F1", 123: "Left Arrow", 124: "Right Arrow", 125: "Down Arrow",
    126: "Up Arrow", **{82 + i: f"Keypad {i}" for i in range(8)},
})
