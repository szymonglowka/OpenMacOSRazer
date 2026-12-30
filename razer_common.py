#!/usr/bin/env python3
"""HID transport and high-level operations for Razer devices.

Three rules keep this safe on macOS:

* Devices are opened in shared mode. hidapi seizes them by default, which fails
  with "open failed" while macOS or Razer's own driver uses the interface.
* Reports only ever go to the control interface. Sending them to the others is
  at best ignored and at worst makes the device drop off the USB bus.
* All hidapi calls run on one dedicated thread. hidapi is not thread-safe, and
  replies can only be matched to a request when conversations do not overlap.
"""

import atexit
import contextlib
import ctypes
import functools
import importlib
import logging
import queue
import threading
import time
from concurrent.futures import Future

import razer_protocol as protocol
from razer_devices import DEVICES
from razer_protocol import REPORT_LEN, calculate_crc, construct_razer_report  # noqa: F401 (re-export)

logger = logging.getLogger("razer_common")

VERSION = "1.3.0"
RAZER_VID = 0x1532

# Devices whose lighting and settings were checked on real hardware under macOS.
# Add a device here, with a link, when a device report says that everything works.
VERIFIED_PIDS = {
    0x00B9,  # Basilisk V3 X HyperSpeed: maintainer
    0x028D,  # BlackWidow V4 Pro: maintainer
}

RAZER_STATUS_NEW = protocol.STATUS_NEW
RAZER_STATUS_BUSY = protocol.STATUS_BUSY
RAZER_STATUS_SUCCESS = protocol.STATUS_SUCCESS
RAZER_STATUS_FAILURE = protocol.STATUS_FAILURE
RAZER_STATUS_TIMEOUT = protocol.STATUS_TIMEOUT
RAZER_STATUS_NOT_SUPPORTED = protocol.STATUS_NOT_SUPPORTED

STATUS_NAMES = {
    RAZER_STATUS_NEW: "no answer",
    RAZER_STATUS_BUSY: "busy",
    RAZER_STATUS_SUCCESS: "success",
    RAZER_STATUS_FAILURE: "failure",
    RAZER_STATUS_TIMEOUT: "timeout",
    RAZER_STATUS_NOT_SUPPORTED: "not supported",
}

SEND_ATTEMPTS = 3
RESPONSE_POLLS = 10       # some receivers need up to 400 ms to answer
POLL_DELAY = 0.05         # seconds
RETRY_DELAY = 0.2         # seconds
SILENT_DELAY = 0.01       # seconds between reports that get no answer

# Response layout: hidapi prepends the report ID, so every report byte moves by one.
_STATUS, _CLASS, _COMMAND, _ARGS, _CRC = 1, 7, 8, 9, 89

class _HidThread:
    """Runs functions one at a time on a thread that lives as long as the process.

    hidapi ties itself to the run loop of the thread that loads it, and uses that
    run loop again in its own exit handler. A ThreadPoolExecutor ends its threads
    before exit handlers run, which crashes the process on quit.
    """

    def __init__(self):
        self._jobs = queue.SimpleQueue()
        self._stopped = threading.Event()
        thread = threading.Thread(target=self._work, name="razer-hid", daemon=True)
        thread.start()
        self.ident = thread.ident

    def _work(self):
        while (job := self._jobs.get()) is not None:
            future, func, args, kwargs = job
            try:
                future.set_result(func(*args, **kwargs))
            except BaseException as e:
                future.set_exception(e)
        self._stopped.set()
        threading.Event().wait()  # stay alive for hidapi's exit handler

    def submit(self, func, *args, **kwargs):
        future = Future()
        self._jobs.put((future, func, args, kwargs))
        return future

    def stop(self):
        """Let the current exchange finish, then take no more work."""
        self._jobs.put(None)
        self._stopped.wait(5)


_hid_executor = _HidThread()
_hid_thread = _hid_executor.ident
hid = _hid_executor.submit(importlib.import_module, "hid").result()
atexit.register(_hid_executor.stop)  # runs before hidapi's handler, registered earlier


def _on_hid_thread(func):
    """Run `func` on the HID thread and wait for the result."""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        if threading.get_ident() == _hid_thread:
            return func(*args, **kwargs)
        return _hid_executor.submit(func, *args, **kwargs).result()
    return wrapper


class RazerError(Exception):
    """An operation failed; the message is fit to show to the user."""


# --- Shared-mode access ------------------------------------------------------

_hid_library = None


def _enable_shared_mode():
    """Tell hidapi not to seize devices. Must run after hid_init(), which resets it."""
    global _hid_library
    if _hid_library is None:
        try:
            library = ctypes.CDLL(hid.__file__)
            library.hid_darwin_set_open_exclusive.argtypes = [ctypes.c_int]
            library.hid_darwin_set_open_exclusive.restype = None
            _hid_library = library
        except (AttributeError, OSError, TypeError) as e:
            _hid_library = False
            logger.warning("hidapi has no shared mode (%s); devices may fail to open. "
                           "Upgrade with: pip install --upgrade hidapi", e)
    if _hid_library:
        _hid_library.hid_darwin_set_open_exclusive(0)


def _open(path):
    _enable_shared_mode()
    dev = hid.device()
    dev.open_path(path)
    return dev


# --- Discovery ---------------------------------------------------------------

def get_device_type(pid: int) -> str:
    return DEVICES.get(pid, {}).get("type", "unknown")


def get_transaction_id(pid: int) -> int:
    return DEVICES.get(pid, {}).get("tid", 0xFF)


@_on_hid_thread
def _enumerate():
    try:
        return hid.enumerate(RAZER_VID, 0x0) or []
    except Exception as e:
        logger.error("Error enumerating HID devices: %s", e)
        return []


def scan_razer_devices() -> list:
    """Return the connected devices we have a definition for."""
    grouped = {}
    for entry in _enumerate():
        try:
            pid, path = entry["product_id"], entry["path"]
        except (KeyError, TypeError) as e:
            logger.warning("Skipping malformed HID entry: %s", e)
            continue
        if pid not in DEVICES:
            continue
        spec = DEVICES[pid]
        key = (entry.get("serial_number"), entry.get("product_string"), pid)
        device = grouped.setdefault(key, {
            "name": spec["name"],
            "pid": pid,
            "type": spec["type"],
            "transaction_id": get_transaction_id(pid),
            "spec": spec,
            "interfaces": [],
        })
        # hidapi lists one entry per usage page, several share a path
        if all(i["path"] != path for i in device["interfaces"]):
            device["interfaces"].append({"path": path,
                                         "interface_number": entry.get("interface_number", -1)})
    return sorted(grouped.values(), key=lambda d: (d["name"], d["pid"]))


def scan_unknown_devices() -> list:
    """Razer hardware without a definition, as {pid: product string} pairs."""
    unknown = {}
    for entry in _enumerate():
        pid = entry.get("product_id")
        if pid is not None and pid not in DEVICES:
            unknown[pid] = entry.get("product_string") or "Unknown"
    return sorted(unknown.items())


def _has_control_report(descriptor) -> bool:
    """True if a HID report descriptor declares a 90-byte feature report."""
    size = count = i = 0
    while i < len(descriptor):
        prefix = descriptor[i]
        if prefix == 0xFE:  # long item
            i += 3 + (descriptor[i + 1] if i + 1 < len(descriptor) else 0)
            continue
        length = (0, 1, 2, 4)[prefix & 0x03]
        value = int.from_bytes(bytes(descriptor[i + 1:i + 1 + length]), "little")
        tag = prefix & 0xFC
        if tag == 0x74:
            size = value
        elif tag == 0x94:
            count = value
        elif tag == 0xB0 and size * count == REPORT_LEN * 8:
            return True
        i += 1 + length
    return False


@_on_hid_thread
def control_interface(device: dict):
    """The one interface that accepts Razer reports, or None."""
    interfaces = device.get("interfaces", [])
    preferred = device.get("preferred_interface_path")
    for iface in interfaces:
        if preferred is not None and iface["path"] == preferred:
            return iface
    number = DEVICES.get(device.get("pid"), {}).get("interface")
    for iface in interfaces:
        if number is not None and iface.get("interface_number") == number:
            return iface
    for iface in interfaces:  # e.g. Bluetooth, where interfaces are not numbered
        dev = None
        try:
            dev = _open(iface["path"])
            if _has_control_report(dev.get_report_descriptor()):
                return iface
        except Exception as e:
            logger.debug("Cannot inspect interface %s: %s", iface["path"], e)
        finally:
            if dev is not None:
                _close(dev)
    return None


# --- Talking to a device -----------------------------------------------------

def _close(dev):
    with contextlib.suppress(Exception):
        dev.close()


def validate_response(response, command_desc: str = "", request: bytes = None) -> bool:
    """True only for a complete, successful answer to `request`."""
    if not response or len(response) <= _CRC:
        logger.warning("[%s] Response too short: %d bytes", command_desc,
                       len(response) if response else 0)
        return False
    if request is not None and (response[_CLASS], response[_COMMAND]) != (request[6], request[7]):
        logger.debug("[%s] Response belongs to another command", command_desc)
        return False
    status = response[_STATUS]
    if status != RAZER_STATUS_SUCCESS:
        logger.debug("[%s] Device returned status 0x%02X (%s)", command_desc, status,
                     STATUS_NAMES.get(status, "unknown"))
        return False
    if calculate_crc(response[1:]) != response[_CRC]:
        logger.warning("[%s] CRC mismatch, ignoring response", command_desc)
        return False
    return True


def _exchange(dev, report, command_desc):
    """Send one report and wait for its answer. -> (response or None, last status)"""
    is_write = report[7] < 0x80
    status = None
    for attempt in range(SEND_ATTEMPTS):
        if attempt:
            time.sleep(RETRY_DELAY)
        dev.send_feature_report(b"\x00" + report)
        for _ in range(RESPONSE_POLLS):
            time.sleep(POLL_DELAY)
            response = dev.get_feature_report(0x00, REPORT_LEN + 1)
            if validate_response(response, command_desc, report):
                return response, RAZER_STATUS_SUCCESS
            if not response or len(response) <= _CRC:
                continue
            if (response[_CLASS], response[_COMMAND]) != (report[6], report[7]):
                continue
            status = response[_STATUS]
            if status not in (RAZER_STATUS_NEW, RAZER_STATUS_BUSY):
                break
        if status == RAZER_STATUS_BUSY and is_write:
            return response, status  # accepted; the device is still applying it
        if status == RAZER_STATUS_NOT_SUPPORTED:
            break
    return None, status


@_on_hid_thread
def send_reports(device: dict, reports: list, command_desc: str = "", silent: bool = False):
    """Send reports over one connection. Returns the last response or None.

    `silent` is for commands that some devices never answer; the result is then b"".

    The outcome is also kept in the device's `_diag_*` keys so callers can tell
    a permission problem from a device that does not answer.
    """
    iface = control_interface(device)
    errors, open_failed, response, status = [], 0, None, None
    if iface is None:
        errors.append("no control interface")
        logger.warning("[%s] No control interface on %s", command_desc, device.get("name"))
    for attempt in range(2 if iface else 0):  # reopen once after an I/O error
        if attempt:
            time.sleep(RETRY_DELAY)
        dev, opened = None, False
        try:
            dev = _open(iface["path"])
            opened = True
            for report in reports:
                if silent:
                    dev.send_feature_report(b"\x00" + report)
                    time.sleep(SILENT_DELAY)
                    response = b""
                    continue
                response, status = _exchange(dev, report, command_desc)
                if response is None:
                    break
            break
        except Exception as e:
            response = None
            errors.append(str(e))
            open_failed += not opened
            logger.warning("[%s] I/O error on interface %s: %s", command_desc,
                           iface.get("interface_number"), e)
        finally:
            if dev is not None:
                _close(dev)
    if response is None and not errors:
        logger.warning("[%s] Failed: %s", command_desc, STATUS_NAMES.get(status, "no valid answer"))
    if response is not None:
        device["preferred_interface_path"] = iface["path"]
    device.update({
        "_diag_last_ok": response is not None,
        "_diag_last_command": command_desc,
        "_diag_last_status": status,
        "_diag_last_attempted_interfaces": [iface.get("interface_number", -1)] if iface else [],
        "_diag_last_io_errors": errors[-5:],
        "_diag_last_open_failed_count": open_failed,
    })
    return response


def send_and_receive_report(selected_device: dict, report: bytes, command_desc: str = ""):
    return send_reports(selected_device, [report], command_desc)


def failure_reason(device: dict) -> str:
    """Explain the last failed operation in words a user can act on."""
    if device.get("_diag_last_open_failed_count"):
        return ("macOS refused access. Allow this app in System Settings > Privacy & Security > "
                "Input Monitoring, then restart it.")
    if device.get("_diag_last_io_errors"):
        return "The connection was interrupted. Reconnect the device and refresh the list."
    if device.get("_diag_last_status") == RAZER_STATUS_NOT_SUPPORTED:
        return "The device does not support this setting."
    return "The device did not answer. If it is wireless, move it to wake it up and try again."


def _arguments(device, report, desc):
    response = send_and_receive_report(device, report, desc)
    return None if response is None else response[_ARGS:_CRC]


def _require(device, reports, desc, silent=False):
    if send_reports(device, reports, desc, silent) is None:
        raise RazerError(failure_reason(device))


# --- Battery -----------------------------------------------------------------

def _spec(device):
    return device.get("spec") or DEVICES.get(device.get("pid"), {})


def has_battery(device: dict) -> bool:
    return "battery" in _spec(device)


def _battery_tid(device):
    return _spec(device).get("battery", device.get("transaction_id", 0x1F))


def get_battery_level(device: dict) -> int:
    """Battery level in percent, or -1 if it cannot be read."""
    args = _arguments(device, protocol.battery_report(_battery_tid(device)), "get_battery_level")
    return -1 if args is None else round(args[1] / 255 * 100)


def get_charging_status(device: dict) -> bool:
    """True while charging. False if not, if unknown, or if it runs on AA cells."""
    if not _spec(device).get("charging", True):
        return False
    args = _arguments(device, protocol.charging_report(_battery_tid(device)), "get_charging_status")
    return args is not None and args[1] > 0


# --- Lighting ----------------------------------------------------------------

def _profile(device, op):
    """Some keyboards store lighting per on-board profile; use the active one."""
    if op[0] != "ext_profile":
        return protocol.VARSTORE
    args = _arguments(device, protocol.active_profile_report(op[1]), "get_active_profile")
    return args[0] if args and args[0] else protocol.VARSTORE


def set_effect(device: dict, zone: str, effect: str, color=(0, 0, 0), color2=(0, 0, 0),
               speed: int = 2, reverse: bool = False):
    spec = _spec(device)
    op = spec.get("zones", {}).get(zone, {}).get("effects", {}).get(effect)
    if op is None:
        raise RazerError(f"{device['name']} does not support this effect.")
    reports = protocol.effect_reports(op, effect, color, color2, speed,
                                      spec["wave_dirs"][int(reverse)], _profile(device, op))
    _require(device, reports, f"set_effect:{zone}:{effect}")


def set_key_colors(device: dict, colors: dict):
    """Light every key on its own. `colors` maps (row, column) to (r, g, b).

    The device forgets this when it loses power; see razer_state.restore_volatile().
    """
    frame = _spec(device).get("frame")
    if frame is None:
        raise RazerError(f"{device['name']} does not support per-key colors.")
    _require(device, protocol.frame_reports(frame, colors), "set_key_colors", frame["silent"])


def get_effect(device: dict, zone: str):
    """Current effect as a dict of set_effect() arguments, or None if unknown."""
    spec = _spec(device)
    op = next(iter(spec.get("zones", {}).get(zone, {}).get("effects", {}).values()), None)
    if op is None or op[0] not in ("ext", "ext_profile"):
        return None
    if "frame" in spec:  # per-key mode is only visible in the temporary store
        args = _arguments(device, protocol.get_effect_report(op, 0), "get_effect")
        if args and protocol.parse_effect(args) == {"effect": "custom"}:
            return {"effect": "custom"}
    args = _arguments(device, protocol.get_effect_report(op, _profile(device, op)), "get_effect")
    state = protocol.parse_effect(args) if args else None
    if state and "direction" in state:
        direction = state.pop("direction")
        if "flip" in op[3:]:
            direction ^= 0x03
        state["reverse"] = direction == spec["wave_dirs"][1]
    return state


def _brightness_op(device, zone):
    return _spec(device).get("zones", {}).get(zone, {}).get("brightness")


def get_brightness(device: dict, zone: str):
    """Brightness in percent, or None."""
    op = _brightness_op(device, zone)
    if op is None:
        return None
    args = _arguments(device, protocol.brightness_report(op, profile=_profile(device, op)), "get_brightness")
    return None if args is None else round(args[protocol.brightness_offset(op)] / 255 * 100)


def set_brightness(device: dict, zone: str, percent: int):
    op = _brightness_op(device, zone)
    if op is None:
        raise RazerError(f"{device['name']} has no brightness control.")
    value = round(max(0, min(100, percent)) / 100 * 255)
    _require(device, [protocol.brightness_report(op, value, _profile(device, op))], "set_brightness")


def read_state(device: dict, zone: str) -> dict:
    """Everything the settings window shows for one device.

    Values the device does not have, or does not answer for, are None.
    Raises RazerError if the device cannot be reached at all.
    """
    firmware = get_firmware_version(device)
    if device.get("_diag_last_io_errors"):  # every further read would fail the same way
        raise RazerError(failure_reason(device))
    battery = get_battery_level(device) if has_battery(device) else -1
    state = {
        "firmware": firmware,
        "battery": battery if battery >= 0 else None,
        "charging": battery >= 0 and get_charging_status(device),
        "dpi": get_dpi(device),
        "stages": get_dpi_stages(device),
        "poll_rate": get_poll_rate(device),
        "brightness": get_brightness(device, zone),
        "effect": get_effect(device, zone),
    }
    if "_diag_last_ok" in device and all(v in (None, False) for v in state.values()):
        raise RazerError(failure_reason(device))
    return state


# --- DPI and polling rate ----------------------------------------------------

def get_dpi(device: dict):
    """(x, y), or None."""
    dpi = _spec(device).get("dpi")
    if dpi is None:
        return None
    args = _arguments(device, protocol.get_dpi_report(dpi["tid"], dpi["store"]), "get_dpi")
    return None if args is None else (args[1] << 8 | args[2], args[3] << 8 | args[4])


def set_dpi(device: dict, x: int, y: int = None):
    dpi = _spec(device).get("dpi")
    if dpi is None:
        raise RazerError(f"{device['name']} has no DPI setting.")
    y = x if y is None else y
    if not (100 <= x <= dpi["max"] and 100 <= y <= dpi["max"]):
        raise RazerError(f"DPI must be between 100 and {dpi['max']}.")
    _require(device, [protocol.set_dpi_report(dpi["tid"], x, y)], "set_dpi")


def get_dpi_stages(device: dict):
    """(active stage counted from 1, [(x, y), ...]), or None."""
    tid = _spec(device).get("stages")
    if tid is None:
        return None
    args = _arguments(device, protocol.get_dpi_stages_report(tid), "get_dpi_stages")
    return None if args is None else protocol.parse_dpi_stages(args)


def set_dpi_stages(device: dict, active: int, stages: list):
    """Values the DPI buttons of the mouse switch between: 1 to 5 (x, y) pairs."""
    tid = _spec(device).get("stages")
    if tid is None:
        raise RazerError(f"{device['name']} has no DPI stages.")
    highest = _spec(device)["dpi"]["max"]
    if not 1 <= active <= len(stages) <= protocol.MAX_DPI_STAGES \
            or not all(100 <= v <= highest for stage in stages for v in stage):
        raise RazerError(f"Enter 1 to {protocol.MAX_DPI_STAGES} DPI stages between 100 and {highest}.")
    _require(device, [protocol.set_dpi_stages_report(tid, active, stages)], "set_dpi_stages")


def get_poll_rate(device: dict):
    """Polling rate in Hz, or None."""
    poll = _spec(device).get("poll")
    if poll is None:
        return None
    args = _arguments(device, protocol.get_poll_rate_report(poll["tid"], poll["version"]), "get_poll_rate")
    return None if args is None else protocol.parse_poll_rate(args, poll["version"])


def set_poll_rate(device: dict, rate: int):
    poll = _spec(device).get("poll")
    if poll is None or rate not in poll["rates"]:
        raise RazerError(f"{device['name']} does not support {rate} Hz.")
    _require(device, protocol.set_poll_rate_reports(poll, rate), "set_poll_rate")


def get_firmware_version(device: dict):
    if get_device_type(device.get("pid")) == "headset":
        return None
    args = _arguments(device, protocol.firmware_report(device["transaction_id"]), "get_firmware_version")
    return None if args is None else f"{args[0]}.{args[1]}"
