"""What the apps remember about devices: effects, key colors, key mappings,
profiles, and lights switched off for sleep.

The menu bar app and the settings window are separate processes that share one
JSON file, so every change re-reads the file under a lock.
"""

import contextlib
import json
import logging
import os
import tempfile

from open_razer import hardware as razer
from open_razer import remap as razer_remap
from open_razer import settings

logger = logging.getLogger(__name__)

SECTIONS = ("effects", "keys", "remap", "profiles", "dimmed")


def _path():
    return os.path.join(settings.CONFIG_DIR, "devices.json")


def _id(pid):
    return f"{pid:04X}"


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _read() -> dict:
    """The stored data with every level that the code relies on checked."""
    try:
        with open(_path()) as f:
            data = _dict(json.load(f))
    except FileNotFoundError:
        data = {}
    except RecursionError:
        raise ValueError("nested too deeply") from None
    return {s: {key: _dict(entry) for key, entry in _dict(data.get(s)).items()} for s in SECTIONS}


def load() -> dict:
    try:
        return _read()
    except (OSError, ValueError) as e:
        logger.warning("Cannot read %s: %s", _path(), e)
        return {s: {} for s in SECTIONS}


@contextlib.contextmanager
def _change():
    """Yield the stored data for modification, then save it atomically."""
    with settings.locked(_path()):
        try:
            data = _read()
        except ValueError:  # keep the damaged file: it may hold profiles worth repairing
            logger.warning("%s is damaged, starting a new one", _path())
            os.replace(_path(), _path() + ".bad")
            data = load()
        except OSError as e:
            raise razer.RazerError(f"Cannot read {_path()}: {e}") from e
        yield data
        fd, temp = tempfile.mkstemp(dir=settings.CONFIG_DIR, suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(temp, _path())


# --- Effects and key colors ---------------------------------------------------

def _is_color(value):
    return isinstance(value, (list, tuple)) and len(value) == 3 and all(
        type(part) is int and 0 <= part <= 255 for part in value)


def saved_effect(pid, zone) -> dict:
    state = _dict(load()["effects"].get(_id(pid), {}).get(zone))
    return {key: value for key, value in state.items() if key not in ("color", "color2") or _is_color(value)}


def remember_effect(pid, zone, state):
    with _change() as data:
        data["effects"].setdefault(_id(pid), {})[zone] = state


def _pack_colors(colors):
    return {f"{row},{col}": "#%02x%02x%02x" % tuple(rgb) for (row, col), rgb in colors.items()}


def _unpack_colors(saved):
    colors = {}
    for key, value in saved.items() if isinstance(saved, dict) else ():
        with contextlib.suppress(ValueError, TypeError, AttributeError):
            row, col = map(int, key.split(","))
            rgb = bytes.fromhex(value.lstrip("#"))
            if len(rgb) == 3:
                colors[row, col] = tuple(rgb)
    return colors


def key_colors(pid) -> dict:
    return _unpack_colors(load()["keys"].get(_id(pid)))


def remember_key_colors(pid, colors):
    with _change() as data:
        data["keys"][_id(pid)] = _pack_colors(colors)


# --- Key mapping ---------------------------------------------------------------

def key_mapping(pid) -> dict:
    return razer_remap.valid(load()["remap"].get(_id(pid)))


def set_key_mapping(pid, mapping):
    """Apply a mapping and keep it, so that it can be applied again after a restart."""
    razer_remap.apply(pid, mapping)
    with _change() as data:
        if mapping:
            data["remap"][_id(pid)] = mapping
        else:
            data["remap"].pop(_id(pid), None)


# --- Profiles ------------------------------------------------------------------

def capture(device) -> dict:
    """Current settings of a device, as far as it reports them."""
    pid, spec = device["pid"], device["spec"]
    state = {"zones": {}}
    for zone in spec.get("zones", {}):
        effect = razer.get_effect(device, zone) or saved_effect(pid, zone)
        saved = {"effect": effect} if effect else {}
        brightness = load()["dimmed"].get(_id(pid), {}).get(zone) or razer.get_brightness(device, zone)
        if brightness is not None:
            saved["brightness"] = brightness
        if effect.get("effect") == "custom":
            state["keys"] = _pack_colors(key_colors(pid))
        if saved:
            state["zones"][zone] = saved
    for key, value in (("dpi", razer.get_dpi(device)), ("stages", razer.get_dpi_stages(device)),
                       ("poll_rate", razer.get_poll_rate(device))):
        if value is not None:
            state[key] = value
    return state


def apply(device, state):
    """Set a device to a captured state. Raises RazerError after trying everything."""
    pid, errors = device["pid"], []

    def attempt(func, *args, **kwargs):
        try:
            func(*args, **kwargs)
        except razer.RazerError as e:
            errors.append(str(e))
        except (TypeError, ValueError, KeyError, IndexError, AttributeError) as e:
            logger.warning("Damaged profile entry: %s", e)
            errors.append("The saved profile is damaged.")

    if "keys" in state:
        attempt(remember_key_colors, pid, _unpack_colors(state["keys"]))
    for zone, saved in _dict(state.get("zones")).items():
        saved = _dict(saved)
        if "brightness" in saved:
            attempt(set_brightness, device, zone, saved["brightness"])
        effect = dict(_dict(saved.get("effect")))
        if effect.get("effect") == "custom":
            attempt(razer.set_key_colors, device, key_colors(pid))
        elif effect:
            attempt(razer.set_effect, device, zone, **effect)
        if effect:
            attempt(remember_effect, pid, zone, effect)
    if "stages" in state:
        attempt(lambda: razer.set_dpi_stages(device, state["stages"][0], state["stages"][1]))
    if "dpi" in state:
        attempt(lambda: razer.set_dpi(device, *state["dpi"]))
    if "poll_rate" in state:
        attempt(razer.set_poll_rate, device, state["poll_rate"])
    if errors:
        raise razer.RazerError(f"{device['name']}: {errors[0]}")


def profile_names() -> list:
    return sorted(load()["profiles"], key=str.lower)


def save_profile(name, devices):
    """Save the settings of all connected devices. Devices that are not
    connected keep what the profile already had for them."""
    states = {_id(d["pid"]): capture(d) for d in devices}
    with _change() as data:
        data["profiles"][name] = {**data["profiles"].get(name, {}), **states}


def delete_profile(name):
    with _change() as data:
        data["profiles"].pop(name, None)


def apply_profile(name, devices):
    profile, errors = load()["profiles"].get(name, {}), []
    for device in devices:
        state = profile.get(_id(device["pid"]))
        if isinstance(state, dict):
            try:
                apply(device, state)
            except razer.RazerError as e:
                errors.append(str(e))
    if errors:
        raise razer.RazerError("\n".join(errors))


# --- Sleep and reconnecting ------------------------------------------------------

def _forget_dimmed(pid, zone):
    with _change() as data:
        data["dimmed"].get(_id(pid), {}).pop(zone, None)
        if not data["dimmed"].get(_id(pid)):
            data["dimmed"].pop(_id(pid), None)


def set_brightness(device, zone, percent):
    """Set the brightness the user wants; lights_on() must not undo it later."""
    razer.set_brightness(device, zone, percent)
    if load()["dimmed"].get(_id(device["pid"]), {}).get(zone) is not None:
        _forget_dimmed(device["pid"], zone)


def lights_off(devices):
    """Turn lighting off and remember the brightness. Safe to call again and again."""
    for device in devices:
        for zone, zone_spec in device["spec"].get("zones", {}).items():
            level = razer.get_brightness(device, zone) if "brightness" in zone_spec else None
            if not level:
                continue
            with _change() as data:  # saved first, so that a crash cannot lose it
                data["dimmed"].setdefault(_id(device["pid"]), {})[zone] = level
            try:
                razer.set_brightness(device, zone, 0)
            except razer.RazerError as e:
                logger.warning("Lights of %s stay on: %s", device["name"], e)


def lights_on(devices):
    """Undo lights_off(). A device that does not answer is tried again next time."""
    for device in devices:
        pid = _id(device["pid"])
        for zone, level in list(load()["dimmed"].get(pid, {}).items()):
            if type(level) is not int:
                level = 100  # damaged entry
            try:
                razer.set_brightness(device, zone, level)
            except razer.RazerError as e:
                logger.info("Lights of %s are still off: %s", device["name"], e)
                continue
            _forget_dimmed(device["pid"], zone)


def restore_volatile(device) -> bool:
    """Apply again what is lost when a device is reconnected or the Mac restarts. -> False to try again"""
    pid = device["pid"]
    try:
        if saved_effect(pid, "all").get("effect") == "custom" and "frame" in device["spec"]:
            razer.set_key_colors(device, key_colors(pid))
        mapping = key_mapping(pid)
        if mapping:
            razer_remap.apply(pid, mapping)
        return True
    except razer.RazerError as e:
        logger.warning("Could not restore %s: %s", device["name"], e)
        return False
