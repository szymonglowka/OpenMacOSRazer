#!/usr/bin/env python3
"""Generate open_razer/devices.py from an OpenRazer checkout.

    git clone --depth 1 https://github.com/openrazer/openrazer.git /tmp/openrazer
    python3 scripts/sync_openrazer.py /tmp/openrazer

The upstream sources are parsed as text and never executed. For every product
ID we resolve the `switch` statements of the kernel drivers to learn which
report family, transaction ID and LED each feature uses, and read the daemon
classes to learn which features the device exposes. Features whose upstream
implementation needs device-specific sequences are left out on purpose:
an unsupported effect is better than a wrong report.
"""

import ast
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from razer_protocol import POLL_CODES  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "open_razer" / "devices.py"

LEDS = {
    "ZERO_LED": 0x00, "SCROLL_WHEEL_LED": 0x01, "LOGO_LED": 0x04,
    "BACKLIGHT_LED": 0x05, "RIGHT_SIDE_LED": 0x10, "LEFT_SIDE_LED": 0x11,
}
MOUSE_ZONES = {
    "scroll": "SCROLL_WHEEL_LED", "logo": "LOGO_LED", "left": "LEFT_SIDE_LED",
    "right": "RIGHT_SIDE_LED", "backlight": "BACKLIGHT_LED",
}
# our effect name -> (daemon method suffix, driver function suffix, builder suffix)
EFFECTS = {
    "none": ("none", "none", "none"),
    "static": ("static", "static", "static"),
    "spectrum": ("spectrum", "spectrum", "spectrum"),
    "wave": ("wave", "wave", "wave"),
    "reactive": ("reactive", "reactive", "reactive"),
    "breathing": ("breath_single", "breath", "breathing_single"),
    "breathing_dual": ("breath_dual", "breath", "breathing_dual"),
    "breathing_random": ("breath_random", "breath", "breathing_random"),
}
FAMILIES = (
    ("razer_chroma_extended_matrix_effect_", "ext"),
    ("razer_chroma_mouse_extended_matrix_effect_", "mext"),
    ("razer_chroma_standard_matrix_effect_", "std"),
)
UNSAFE = re.compile(r"razer_set_device_mode|get_razer_report\(|naga_trinity|basilisk_mobile|"
                    r"argb|old_device|deathadder3_5g|orochi")
PID_SWITCH = re.compile(r"switch\s*\(\s*(?:device->usb_pid|(?:device->)?usb_dev->descriptor\.idProduct)\s*\)\s*\{")

# Names the daemon lacks (device known to the driver only) or spells awkwardly.
ACRONYMS = {"Hdk": "HDK", "Tkl": "TKL", "Se": "SE", "Te": "TE", "Jp": "JP", "Alt": "(Alt)",
            "Wired": "(Wired)", "Wireless": "(Wireless)", "Receiver": "(Receiver)",
            "75Pct": "75%", "65Pct": "65%", "Atx": "ATX", "Deathadder": "DeathAdder",
            "Blackwidow": "BlackWidow", "Hyperspeed": "HyperSpeed", "He": "HE",
            "8Khz": "8KHz", "165Hz": "165Hz"}


def block(text, start):
    """Return the text between the brace opening at/after `start` and its match."""
    i = text.index("{", start)
    depth = 0
    for j in range(i, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return text[i + 1:j], j + 1
    raise ValueError("unbalanced braces")


class Driver:
    def __init__(self, path, usb_ids):
        self.usb_ids = usb_ids
        text = path.read_text()
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        self.text = re.sub(r"//[^\n]*", "", text)
        self.functions = {}
        for m in re.finditer(r"^static [^\n;=]*?\b(\w+)\([^;{]*\)\s*\{", self.text, flags=re.M):
            self.functions[m.group(1)] = block(self.text, m.end() - 1)[0]

    def resolve(self, func, pid, led=None):
        """Statements of `func` that run for `pid`, or None if it is rejected."""
        body = self.functions.get(func)
        if body is None:
            return None
        out, pos, matched, switches = [], 0, False, 0
        for m in PID_SWITCH.finditer(body):
            if m.start() < pos:
                continue
            out.append(body[pos:m.start()])
            inner, pos = block(body, m.end() - 1)
            case, is_default = self._case(inner, pid)
            switches += 1
            if case is not None:
                out.append(case)
                matched = matched or not is_default
        out.append(body[pos:])
        if switches and not matched:
            return None
        text = "\n".join(out)
        text = self._pick_if(text, r"led_id == SCROLL_WHEEL_LED", led == "SCROLL_WHEEL_LED")
        return self._pick_if(text, r"is_blade_laptop\(device\)", self.is_blade(pid))

    @staticmethod
    def _pick_if(text, cond, truth):
        while True:
            m = re.search(r"if \(" + cond + r"\)\s*\{", text)
            if not m:
                return text
            yes, end = block(text, m.end() - 1)
            no = ""
            e = re.match(r"\s*else\s*\{", text[end:])
            if e:
                no, end = block(text, end + e.end() - 1)
            text = text[:m.start()] + (yes if truth else no) + text[end:]

    def is_blade(self, pid):
        body = self.functions.get("is_blade_laptop")
        return bool(body) and not self._case(block(body, body.index("switch"))[0], pid)[1]

    def _case(self, inner, pid):
        """Resolve one switch body, following fallthrough. -> (text, is_default)"""
        depth, segments = 0, []
        current = None
        for line in inner.splitlines():
            label = re.match(r"\s*(?:case\s+(\w+)|(default))\s*:\s*(.*)", line) if depth == 0 else None
            if label:
                if current is not None and current["body"]:
                    segments.append(current)
                    current = None
                if current is None:
                    current = {"labels": [], "body": []}
                current["labels"].append(label.group(1) or "default")
                line = label.group(3)
            if line.strip() and current is not None:
                current["body"].append(line)
            depth += line.count("{") - line.count("}")
        if current is not None:
            segments.append(current)

        def label_pid(name):
            return self.usb_ids.get(name.replace("USB_DEVICE_ID_RAZER_", ""))

        start, is_default = None, False
        for i, seg in enumerate(segments):
            if any(name != "default" and label_pid(name) == pid for name in seg["labels"]):
                start = i
                break
        if start is None:
            is_default = True
            for i, seg in enumerate(segments):
                if "default" in seg["labels"]:
                    start = i
        if start is None:
            return None, True
        out = []
        for seg in segments[start:]:
            out += seg["body"]
            if re.match(r"\s*(break;|return\b)", seg["body"][-1] if seg["body"] else ""):
                break
        return "\n".join(out), is_default


def tid_after(text, pos=0):
    m = re.compile(r"transaction_id\.id\s*=\s*(0x[0-9A-Fa-f]+)").search(text, pos)
    return int(m.group(1), 16) if m else None


def led_in(args, default):
    for name, value in LEDS.items():
        if re.search(r"\b" + name + r"\b", args):
            return value
    return LEDS[default] if default and "led_id" in args else None


def frame_op(driver, pid, dims):
    """How to send per-key colors, or None."""
    text = driver.resolve("razer_attr_write_matrix_custom_frame", pid)
    show = driver.resolve("razer_attr_write_matrix_effect_custom", pid)
    m = re.search(r"razer_chroma_(extended|standard)_matrix_set_custom_frame\(", text or "")
    if not (m and show and dims and dims[1] <= 25 and dims[0] * dims[1] > 1 and tid_after(show) is not None):
        return None
    return {"family": m.group(1)[:3].replace("sta", "std"), "tid": tid_after(text, m.start()),
            "show_tid": tid_after(show), "rows": dims[0], "cols": dims[1],
            "silent": "want_response = false" in text}


def effect_op(text, builder_suffix, default_led):
    """-> [family, transaction id, led id] or None"""
    if text is None or UNSAFE.search(text):
        return None
    for prefix, family in FAMILIES:
        m = re.search(prefix + builder_suffix + r"\(([^;]*);", text)
        if not m:
            continue
        tid = tid_after(text, m.start())
        led = 0 if family == "std" else led_in(m.group(1), default_led)
        if tid is None or led is None:
            return None
        if family == "ext" and "razer_get_active_varstore" in m.group(1):
            family = "ext_profile"
        return [family, tid, led]
    m = re.search(r"razer_chroma_standard_set_led_(?:effect|state)\(([^;]*);", text)
    if m:
        tid, led = tid_after(text, m.start()), led_in(m.group(1), default_led)
        if tid is None or led is None:
            return None
        if builder_suffix == "none":
            return ["led", tid, led] if "set_led_state" in text else None
        if "set_led_effect" not in text:
            return None
        if builder_suffix in ("static", "breathing_single"):
            return ["led" if "set_led_rgb" in text else "led_mono", tid, led]
        if builder_suffix == "spectrum":
            return ["led", tid, led]
    return None


def brightness_op(text, default_led):
    if text is None or UNSAFE.search(text):
        return None
    for name, family in (("razer_chroma_extended_matrix_brightness", "ext"),
                         ("razer_chroma_standard_set_led_brightness", "std"),
                         ("razer_chroma_misc_set_blade_brightness", "blade")):
        m = re.search(name + r"\(([^;]*);", text)
        if m:
            tid = tid_after(text, m.start())
            led = 0 if family == "blade" else led_in(m.group(1), default_led)
            if tid is None or led is None:
                return None
            if "razer_get_active_varstore" in m.group(1):
                family = "ext_profile"
            return [family, tid, led]
    return None


def load_daemon(root):
    """Read class attributes with the ast module (nothing is imported)."""
    classes = {}

    def value(node, scope):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return value(node.left, scope) + value(node.right, scope)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            return classes[node.value.id][node.attr]
        if isinstance(node, ast.Name):
            return scope[node.id]
        return ast.literal_eval(node)

    for path in sorted((root / "daemon/openrazer_daemon/hardware").glob("*.py")):
        for node in ast.parse(path.read_text()).body:
            if not isinstance(node, ast.ClassDef):
                continue
            attrs = {}
            for base in node.bases:
                if isinstance(base, ast.Name):
                    attrs.update(classes.get(base.id, {}))
            attrs["_doc"] = ast.get_docstring(node) or ""
            for stmt in node.body:
                if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name):
                    try:
                        attrs[stmt.targets[0].id] = value(stmt.value, attrs)
                    except (ValueError, KeyError, TypeError):
                        pass
            classes[node.name] = attrs
    return {c["USB_PID"]: c for c in classes.values() if "USB_PID" in c}


def pretty(macro):
    words = [w[:1].upper() + w[1:].lower() if not w[0].isdigit() else w for w in macro.split("_")]
    return "Razer " + " ".join(ACRONYMS.get(w.title() if w[0].isdigit() else w, w) for w in words)


def known_names():
    """Keep the names users already see; upstream only has identifiers."""
    if not OUT.exists():
        return {}
    tree = ast.parse(OUT.read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and node.targets[0].id == "DEVICES":
            return {pid: d["name"] for pid, d in ast.literal_eval(node.value).items()}
    return {}


def device_name(driver, pid, macro, existing):
    if pid in existing:
        return existing[pid]
    text = driver.resolve("razer_attr_read_device_type", pid) or ""
    m = re.search(r'"(Razer [^"\\]+)', text)
    return m.group(1) if m else pretty(macro)


def interface_for(kind, driver, pid):
    if kind == "keyboard":
        text = driver.resolve("razer_get_report_params", pid)
        if text is None:
            text = driver._case(block(driver.functions["razer_get_report_params"], 0)[0], pid)[0]
        m = re.search(r"\*report_index\s*=\s*(0x\w+)", text or "")
        return int(m.group(1), 16) if m else None
    text = driver.resolve("razer_get_report", pid) or ""
    m = re.search(r"\bindex\s*=\s*(0x0[1-9])", text) or re.search(r"usb_response\(\w+,\s*(0x\w+)", text)
    return int(m.group(1), 16) if m else 0


def build(root):
    kinds = {"mouse": "razermouse_driver", "keyboard": "razerkbd_driver",
             "accessory": "razeraccessory_driver", "headset": "razerkraken_driver"}
    daemon, existing, devices = load_daemon(root), known_names(), {}
    for kind, stem in kinds.items():
        header = (root / f"driver/{stem}.h").read_text()
        macros = {n: int(v, 16) for n, v in
                  re.findall(r"#define\s+USB_DEVICE_ID_RAZER_(\w+)\s+(0x[0-9A-Fa-f]+)", header)}
        driver = Driver(root / f"driver/{stem}.c", macros)
        for macro, pid in macros.items():
            cls = daemon.get(pid, {})
            methods = set(cls.get("METHODS", []))
            dev_type = kind
            for hint, name in (("mousemat", "mousepad"), ("keypad", "keypad"), ("headset", "headset")):
                if f"get_device_type_{hint}" in methods:
                    dev_type = name
            if "DONGLE" in macro:
                dev_type = "dongle"
            dev = {"name": device_name(driver, pid, macro, existing), "type": dev_type}
            if kind == "headset":  # Kraken headsets use a different report format
                devices[pid] = dev
                continue
            dev["interface"] = interface_for(kind, driver, pid)
            firmware = driver.resolve("razer_attr_read_firmware_version", pid)
            dev["tid"] = (tid_after(firmware) if firmware else None) or 0xFF

            zones = {}
            targets = [("all", None, "razer_attr_write_matrix_effect_{}", "set_{}_effect",
                        "razer_attr_write_matrix_brightness")]
            if kind == "mouse":
                targets += [(z, led, "razer_attr_write_matrix_effect_{}_common", "set_" + z + "_{}",
                             "razer_attr_write_led_brightness") for z, led in MOUSE_ZONES.items()]
            for zone, led, func, method, bright_func in targets:
                ops = {}
                for effect, (m_sfx, f_sfx, b_sfx) in EFFECTS.items():
                    if method.format(m_sfx) not in methods:
                        continue
                    text = driver.resolve(func.format(f_sfx), pid, led)
                    op = effect_op(text, b_sfx, led)
                    if op:
                        if effect == "wave" and "direction ^=" in text:
                            op.append("flip")
                        ops[effect] = op
                has_brightness = (f"set_{zone}_brightness" in methods if led
                                  else kind != "mouse" or "set_brightness" in methods)
                bright = brightness_op(driver.resolve(bright_func, pid, led), led) if has_brightness else None
                if ops or bright:
                    zones[zone] = {"effects": ops}
                    if bright:
                        zones[zone]["brightness"] = bright
            if zones:
                dev["zones"] = zones
                dev["wave_dirs"] = list(cls.get("WAVE_DIRS", (0, 1)))

            if "get_battery" in methods:
                text = driver.resolve("razer_attr_read_charge_level", pid)
                if text and tid_after(text) is not None:
                    dev["battery"] = tid_after(text)
                    status = driver.resolve("razer_attr_read_charge_status", pid)
                    dev["charging"] = bool("is_charging" in methods and status
                                           and tid_after(status) is not None
                                           and 'sysfs_emit(buf, "0\\n")' not in status)
            if "set_poll_rate" in methods:
                text = driver.resolve("razer_attr_write_poll_rate", pid)
                m = re.search(r"razer_chroma_misc_set_polling_rate(2?)\(", text or "")
                if m and not UNSAFE.search(text):
                    version = 2 if m.group(1) else 1
                    # upstream lists rates for some devices that its report cannot encode
                    rates = [r for r in cls.get("POLL_RATES", (125, 500, 1000)) if r in POLL_CODES[version]]
                    dev["poll"] = {"version": version, "tid": tid_after(text, m.start()), "rates": rates}
                    second = re.search(r"set_polling_rate2\(polling_rate, 0x01\)", text)
                    if second:
                        dev["poll"]["tid2"] = tid_after(text, second.start())
            if "set_dpi_xy" in methods and "DPI_MAX" in cls:
                text = driver.resolve("razer_attr_read_dpi", pid)
                m = re.search(r"razer_chroma_misc_get_dpi_xy\((\w+)\)", text or "")
                if m and not UNSAFE.search(text):
                    dev["dpi"] = {"max": cls["DPI_MAX"], "tid": tid_after(text, m.start()),
                                  "store": 1 if m.group(1) == "VARSTORE" else 0}
                    if "AVAILABLE_DPI" in cls:
                        dev["dpi"]["values"] = list(cls["AVAILABLE_DPI"])
            if "set_dpi_stages" in methods and "dpi" in dev:
                text = driver.resolve("razer_attr_write_dpi_stages", pid)
                if text and tid_after(text) is not None and not UNSAFE.search(text):
                    dev["stages"] = tid_after(text)
            if kind == "keyboard" and "set_key_row" in methods:
                frame = frame_op(driver, pid, cls.get("MATRIX_DIMS"))
                if frame:
                    dev["frame"] = frame
            devices[pid] = dev
    return dict(sorted(devices.items()))


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    root = Path(sys.argv[1])
    devices = build(root)
    commit = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True).stdout.strip() or "unknown"
    lines = ['"""Razer device table. GENERATED by scripts/sync_openrazer.py - do not edit.',
             "", f"Derived from OpenRazer (GPL-2.0-or-later), commit {commit}.",
             "Operations are [family, transaction id, led id]; see razer_protocol.py.", '"""', "",
             "DEVICES = {"]
    for pid, dev in devices.items():
        lines.append(f"    0x{pid:04X}: {{")
        for key, val in dev.items():
            if key == "zones":
                lines.append("        'zones': {")
                for zone, spec in val.items():
                    lines.append(f"            {zone!r}: {{'effects': {{")
                    lines += [f"                {e!r}: {op!r}," for e, op in spec["effects"].items()]
                    tail = f", 'brightness': {spec['brightness']!r}" if "brightness" in spec else ""
                    lines.append(f"            }}{tail}}},")
                lines.append("        },")
            else:
                lines.append(f"        {key!r}: {val!r},")
        lines.append("    },")
    lines += ["}", ""]
    OUT.write_text("\n".join(lines))
    print(f"{OUT.name}: {len(devices)} devices, "
          f"{sum('zones' in d for d in devices.values())} with lighting, "
          f"{sum('battery' in d for d in devices.values())} with battery, "
          f"{sum('dpi' in d for d in devices.values())} with DPI, "
          f"{sum('poll' in d for d in devices.values())} with polling rate, "
          f"{sum('stages' in d for d in devices.values())} with DPI stages, "
          f"{sum('frame' in d for d in devices.values())} with per-key colors")


if __name__ == "__main__":
    main()
