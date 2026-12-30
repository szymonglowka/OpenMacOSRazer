"""Razer report builders. Pure functions: no I/O, no device access.

A report is 90 bytes: status, transaction id, remaining packets (2), protocol
type, data size, command class, command id, 80 argument bytes, CRC, reserved.
The layouts follow OpenRazer's razerchromacommon.c (GPL-2.0-or-later) and are
checked against it byte for byte in tests/test_protocol.py.
"""

REPORT_LEN = 90
VARSTORE = 0x01
MAX_DPI_STAGES = 5

STATUS_NEW = 0x00
STATUS_BUSY = 0x01
STATUS_SUCCESS = 0x02
STATUS_FAILURE = 0x03
STATUS_TIMEOUT = 0x04
STATUS_NOT_SUPPORTED = 0x05

EFFECTS = ("static", "breathing", "breathing_dual", "breathing_random",
           "spectrum", "wave", "reactive", "none")

POLL_CODES = {
    1: {1000: 0x01, 500: 0x02, 125: 0x08},
    2: {8000: 0x01, 4000: 0x02, 2000: 0x04, 1000: 0x08, 500: 0x10, 250: 0x20, 125: 0x40},
}


def _clamp(value, low, high):
    return max(low, min(high, int(value)))


def calculate_crc(report) -> int:
    crc = 0
    for byte in report[2:88]:
        crc ^= byte
    return crc


def construct_razer_report(transaction_id: int, command_class: int, command_id: int,
                           data_size: int, arguments: list) -> bytes:
    if len(arguments) > 80:
        raise ValueError("Arguments list too long (max 80 bytes)")
    try:
        args = bytes(arguments)
    except (TypeError, ValueError) as e:
        raise ValueError(f"Arguments must be byte-like integers (0-255): {e}") from e
    report = bytearray(REPORT_LEN)
    report[1] = transaction_id & 0xFF
    report[5] = data_size & 0xFF
    report[6] = command_class & 0xFF
    report[7] = command_id & 0xFF
    report[8:8 + len(args)] = args
    report[88] = calculate_crc(report)
    return bytes(report)


# --- Lighting ---------------------------------------------------------------

def _extended(effect, led, store, c1, c2, speed, direction):
    head = [store, led]
    size, args = {
        "none": (0x06, [0x00]),
        "static": (0x09, [0x01, 0, 0, 0x01, *c1]),
        "breathing": (0x09, [0x02, 0x01, 0, 0x01, *c1]),
        "breathing_dual": (0x0C, [0x02, 0x02, 0, 0x02, *c1, *c2]),
        "breathing_random": (0x06, [0x02]),
        "spectrum": (0x06, [0x03]),
        "wave": (0x06, [0x04, direction, 0x28]),
        "reactive": (0x09, [0x05, 0, speed, 0x01, *c1]),
    }[effect]
    return 0x0F, 0x02, size, head + args


def _mouse_extended(effect, led, c1, c2, speed):
    head = [VARSTORE, led]
    size, args = {
        "none": (0x03, [0x00]),
        "static": (0x06, [0x06, *c1]),
        "breathing": (0x0A, [0x03, 0x01, *c1]),
        "breathing_dual": (0x0A, [0x03, 0x02, *c1, *c2]),
        "breathing_random": (0x0A, [0x03, 0x03]),
        "spectrum": (0x03, [0x04]),
        "reactive": (0x07, [0x02, speed, *c1]),
    }[effect]
    return 0x03, 0x0D, size, head + args


def _standard(effect, c1, c2, speed, direction):
    size, args = {
        "none": (0x01, [0x00]),
        "static": (0x04, [0x06, *c1]),
        "breathing": (0x08, [0x03, 0x01, *c1]),
        "breathing_dual": (0x08, [0x03, 0x02, *c1, *c2]),
        "breathing_random": (0x08, [0x03, 0x03]),
        "spectrum": (0x01, [0x04]),
        "wave": (0x02, [0x01, _clamp(direction, 1, 2)]),
        "reactive": (0x05, [0x02, speed, *c1]),
    }[effect]
    return 0x03, 0x0A, size, args


def effect_reports(op, effect, color=(0, 0, 0), color2=(0, 0, 0), speed=2,
                   direction=1, profile=VARSTORE) -> list:
    """Build the report sequence for one lighting effect.

    `op` is the [family, transaction id, led] entry from the device table,
    `speed` is 1-4 (reactive only) and `direction` the raw device value.
    """
    family, tid, led = op[:3]
    c1, c2 = tuple(color), tuple(color2)
    speed = _clamp(speed, 1, 4)
    if "flip" in op[3:]:
        direction ^= 0x03
    if family in ("ext", "ext_profile"):
        store = profile if family == "ext_profile" else VARSTORE
        parts = [_extended(effect, led, store, c1, c2, speed, _clamp(direction, 0, 2))]
    elif family == "mext":
        parts = [_mouse_extended(effect, led, c1, c2, speed)]
    elif family == "std":
        parts = [_standard(effect, c1, c2, speed, direction)]
    elif family in ("led", "led_mono"):
        code = {"static": 0x00, "breathing": 0x02, "spectrum": 0x04}
        if effect == "none":
            parts = [(0x03, 0x00, 0x03, [VARSTORE, led, 0])]
        else:
            parts = [(0x03, 0x00, 0x03, [VARSTORE, led, 1])]
            if family == "led" and effect != "spectrum":
                parts.append((0x03, 0x01, 0x05, [VARSTORE, led, *c1]))
            parts.append((0x03, 0x02, 0x03, [VARSTORE, led, code[effect]]))
    else:
        raise ValueError(f"Unknown report family: {family}")
    return [construct_razer_report(tid, cls, cmd, size, args) for cls, cmd, size, args in parts]


def brightness_report(op, value=None, profile=VARSTORE) -> bytes:
    """Read the brightness (value=None) or set it (0-255)."""
    family, tid, led = op[:3]
    get = 0x80 if value is None else 0x00
    level = [] if value is None else [_clamp(value, 0, 255)]
    if family == "blade":
        return construct_razer_report(tid, 0x0E, 0x04 | get, 0x02, [0x01] + level)
    if family == "std":
        return construct_razer_report(tid, 0x03, 0x03 | get, 0x03, [VARSTORE, led] + level)
    store = profile if family == "ext_profile" else VARSTORE
    return construct_razer_report(tid, 0x0F, 0x04 | get, 0x03, [store, led] + level)


def brightness_offset(op) -> int:
    """Index of the brightness value within the response arguments."""
    return 1 if op[0] == "blade" else 2


def get_effect_report(op, profile=VARSTORE) -> bytes:
    """Only the extended families can report their current effect."""
    return construct_razer_report(op[1], 0x0F, 0x82, 0x0C, [profile, op[2]])


def parse_effect(arguments) -> dict:
    code, mode = arguments[2], arguments[3]
    if code == 8:
        return {"effect": "custom"}
    effect = {0: "none", 1: "static", 3: "spectrum", 4: "wave", 5: "reactive",
              2: {0: "breathing_random", 1: "breathing", 2: "breathing_dual"}.get(mode)}.get(code)
    if effect is None:
        return None
    state = {"effect": effect}
    if effect in ("static", "reactive", "breathing", "breathing_dual"):
        state["color"] = tuple(arguments[6:9])
    if effect == "breathing_dual":
        state["color2"] = tuple(arguments[9:12])
    if effect == "reactive":
        state["speed"] = _clamp(arguments[4], 1, 4)
    if effect == "wave":
        state["direction"] = mode
    return state


def frame_reports(frame, colors) -> list:
    """Per-key colors. `colors` maps (row, column) to (r, g, b); the rest is dark."""
    reports = []
    last = frame["cols"] - 1
    for row in range(frame["rows"]):
        rgb = [c for col in range(frame["cols"]) for c in colors.get((row, col), (0, 0, 0))]
        if frame["family"] == "ext":
            reports.append(construct_razer_report(frame["tid"], 0x0F, 0x03, 0x47, [0, 0, row, 0, last, *rgb]))
        else:
            reports.append(construct_razer_report(frame["tid"], 0x03, 0x0B, 0x46, [0xFF, row, 0, last, *rgb]))
    if frame["family"] == "ext":
        show = (0x0F, 0x02, 0x0C, [0, 0, 0x08])
    else:
        show = (0x03, 0x0A, 0x02, [0x05, 0])
    return reports + [construct_razer_report(frame["show_tid"], *show)]


def active_profile_report(tid) -> bytes:
    return construct_razer_report(tid, 0x05, 0x84, 0x01, [])


# --- Device settings ---------------------------------------------------------

def firmware_report(tid) -> bytes:
    return construct_razer_report(tid, 0x00, 0x81, 0x02, [])


def battery_report(tid) -> bytes:
    return construct_razer_report(tid, 0x07, 0x80, 0x02, [])


def charging_report(tid) -> bytes:
    return construct_razer_report(tid, 0x07, 0x84, 0x02, [])


def get_dpi_report(tid, store=0) -> bytes:
    return construct_razer_report(tid, 0x04, 0x85, 0x07, [store])


def set_dpi_report(tid, x, y, store=VARSTORE) -> bytes:
    x, y = _clamp(x, 100, 50000), _clamp(y, 100, 50000)
    return construct_razer_report(tid, 0x04, 0x05, 0x07,
                                  [store, x >> 8, x & 0xFF, y >> 8, y & 0xFF, 0, 0])


def get_dpi_stages_report(tid) -> bytes:
    return construct_razer_report(tid, 0x04, 0x86, 0x26, [VARSTORE])


def set_dpi_stages_report(tid, active, stages) -> bytes:
    """`stages` is a list of up to 5 (x, y) pairs, `active` counts from 1."""
    if not (1 <= active <= len(stages) <= MAX_DPI_STAGES):
        raise ValueError("Invalid DPI stages")
    args = [VARSTORE, active, len(stages)]
    for i, (x, y) in enumerate(stages):
        args += [i, x >> 8, x & 0xFF, y >> 8, y & 0xFF, 0, 0]
    return construct_razer_report(tid, 0x04, 0x06, 0x26, args)


def parse_dpi_stages(arguments):
    """(active stage counted from 1, [(x, y), ...]), or None if it makes no sense."""
    active, count = arguments[1], arguments[2]
    if not 1 <= count <= MAX_DPI_STAGES:
        return None
    stages = []
    for i in range(count):
        a = arguments[4 + 7 * i:8 + 7 * i]
        stages.append((a[0] << 8 | a[1], a[2] << 8 | a[3]))
    return max(1, min(active, count)), stages


def get_poll_rate_report(tid, version) -> bytes:
    return construct_razer_report(tid, 0x00, 0x85 if version == 1 else 0xC0, 0x01, [])


def set_poll_rate_reports(poll, rate) -> list:
    version, code = poll["version"], POLL_CODES[poll["version"]].get(rate)
    if code is None:
        raise ValueError(f"Unsupported polling rate: {rate}")
    if version == 1:
        return [construct_razer_report(poll["tid"], 0x00, 0x05, 0x01, [code])]
    reports = [construct_razer_report(poll["tid"], 0x00, 0x40, 0x02, [0, code])]
    if "tid2" in poll:
        reports.append(construct_razer_report(poll["tid2"], 0x00, 0x40, 0x02, [1, code]))
    return reports


def parse_poll_rate(arguments, version):
    """Polling rate in Hz, or None for an unknown code."""
    code = arguments[0 if version == 1 else 1]
    return {v: k for k, v in POLL_CODES[version].items()}.get(code)
