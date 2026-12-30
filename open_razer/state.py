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
from open_razer import actions, onboard, settings
from open_razer import remap as razer_remap
from open_razer.protocol import STATUS_FAILURE, STATUS_NOT_SUPPORTED

logger = logging.getLogger(__name__)

SECTIONS = ("effects", "keys", "remap", "profiles", "dimmed", "apps", "before", "macros", "actions")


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


_seen = (None, None)  # (what the file looked like, its data)


def _peek() -> dict:
    """load() for what is asked every second: reads the file only after a change. Do not modify the result."""
    global _seen
    try:
        found = os.stat(_path())
        stamp = (_path(), found.st_ino, found.st_mtime_ns, found.st_size)
    except OSError:
        return load()
    if _seen[0] != stamp:
        _seen = (stamp, load())
    return _seen[1]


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


def replace(sections):
    """Overwrite sections, for example from a backup."""
    with _change() as data:
        for section, entries in sections.items():
            data[section] = {str(key): _dict(entry) for key, entry in _dict(entries).items()}


# --- Effects and key colors ---------------------------------------------------

def _is_color(value):
    return isinstance(value, (list, tuple)) and len(value) == 3 and all(
        type(part) is int and 0 <= part <= 255 for part in value)


def saved_effect(pid, zone) -> dict:
    state = _dict(_peek()["effects"].get(_id(pid), {}).get(zone))
    return {key: value for key, value in state.items() if key not in ("color", "color2") or _is_color(value)}


def remember_effect(pid, zone, state):
    with _change() as data:
        data["effects"].setdefault(_id(pid), {})[zone] = state


def current_effect(device, zone):
    """What the user chose. While the keys show the battery of the mouse, the device reports key colors instead."""
    effect, saved = razer.get_effect(device, zone), saved_effect(device["pid"], zone)
    return saved if saved and (not effect or effect.get("effect") == "custom") else effect


def pack_colors(colors):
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
    return _unpack_colors(_peek()["keys"].get(_id(pid)))


def remember_key_colors(pid, colors):
    with _change() as data:
        data["keys"][_id(pid)] = pack_colors(colors)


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

def _ask(func, device, *args):
    """Like func(), but silence is an error: "unknown" must not be saved as "does not matter"."""
    device.pop("_diag_last_ok", None)
    value = func(device, *args)
    if value is None and device.get("_diag_last_ok") is False \
            and device.get("_diag_last_status") not in (STATUS_NOT_SUPPORTED, STATUS_FAILURE):
        raise razer.RazerError(razer.failure_reason(device))
    return value


def capture(device, with_buttons=True) -> dict:
    """Current settings of a device, as far as it reports them. Raises RazerError if it does not answer."""
    pid, spec = device["pid"], device["spec"]
    state = {"zones": {}}
    for zone in spec.get("zones", {}):
        effect = _ask(current_effect, device, zone)
        saved = {"effect": effect} if effect else {}
        brightness = load()["dimmed"].get(_id(pid), {}).get(zone) or _ask(razer.get_brightness, device, zone)
        if brightness is not None:
            saved["brightness"] = brightness
        if effect and effect.get("effect") == "custom":
            state["keys"] = pack_colors(key_colors(pid))
        if saved:
            state["zones"][zone] = saved
    for key, func in (("dpi", razer.get_dpi), ("stages", razer.get_dpi_stages), ("poll_rate", razer.get_poll_rate)):
        value = _ask(func, device)
        if value is not None:
            state[key] = value
    if with_buttons and onboard.layout(device):
        state["buttons"] = actions.with_actions(device, onboard.capture(device))
    return state


def _changes(device, state) -> dict:
    """The part of a captured state that the device does not have already."""
    now = json.loads(json.dumps(capture(device, with_buttons=False)))
    state = json.loads(json.dumps(state))
    zones = {zone: {key: value for key, value in _dict(saved).items() if value != now["zones"].get(zone, {}).get(key)}
             for zone, saved in _dict(state.get("zones")).items()}
    if any(_dict(saved.get("effect")).get("effect") == "custom" for saved in _dict(state.get("zones")).values()):
        if state.get("keys") != pack_colors(key_colors(device["pid"])):  # new colors need the effect again
            zones.setdefault("all", {})["effect"] = {"effect": "custom"}
    result = {key: value for key, value in state.items() if key != "zones" and value != now.get(key)}
    if "stages" in result and now.get("stages") and result["stages"][1:] == now["stages"][1:]:
        del result["stages"]  # only another step is active, and the DPI says which
    return {**result, "zones": {zone: saved for zone, saved in zones.items() if saved}}


def apply(device, state, live=False):
    """Set a device to a captured state. Raises RazerError after trying everything.

    `live` keeps the DPI out of the memory of the device."""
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
        attempt(lambda: razer.set_dpi(device, *state["dpi"], live=live))
    if "poll_rate" in state:
        attempt(razer.set_poll_rate, device, state["poll_rate"])
    if state.get("buttons") is not None and onboard.layout(device):
        attempt(actions.restore, device, state["buttons"])
    if errors:
        raise razer.RazerError(f"{device['name']}: {errors[0]}")


def profile_names() -> list:
    return sorted(_peek()["profiles"], key=str.lower)


def save_profile(name, devices):
    """Save the settings of all connected devices. Devices that are not
    connected keep what the profile already had for them."""
    states = {_id(d["pid"]): capture(d) for d in devices}
    with _change() as data:
        data["profiles"][name] = {**data["profiles"].get(name, {}), **states}


def add_profile(name, states):
    with _change() as data:
        data["profiles"][name] = states


def delete_profile(name):
    with _change() as data:
        data["profiles"].pop(name, None)


def apply_profile(name, devices):
    profile, errors = load()["profiles"].get(name, {}), []
    for device in devices:
        state = profile.get(_id(device["pid"]))
        if isinstance(state, dict):
            try:
                if _id(device["pid"]) in load()["before"]:  # chosen by hand while an app profile is in use
                    if onboard.layout(device):
                        onboard.end_use(device)
                    _forget_before(device)
                apply(device, state)
            except razer.RazerError as e:
                errors.append(str(e))
    if errors:
        raise razer.RazerError("\n".join(errors))


# --- Profiles for apps ------------------------------------------------------------

def app_rules() -> dict:
    """{bundle id: {"name": app, "profile": profile or "", "wheel": one of keyboard_show.WHEELS}}"""
    return {app: dict(rule) for app, rule in _peek()["apps"].items()
            if all(isinstance(rule.get(key, ""), str) for key in ("name", "profile", "wheel"))}


def set_app_rules(rules):
    with _change() as data:
        data["apps"] = rules


def is_switched() -> bool:
    """True while an app profile is in use."""
    return bool(_peek()["before"])


def _forget_before(device):
    actions.end_borrowed(device["pid"])
    with _change() as data:
        data["before"].pop(_id(device["pid"]), None)


def use_app_profile(name, devices) -> bool:
    """Apply a profile until end_app_profile(). Remembers what the devices had before the first one.
    -> False to try again"""
    profile, done = load()["profiles"].get(name, {}), True
    end_app_profile([d for d in devices if not isinstance(profile.get(_id(d["pid"])), dict)])  # of the last app
    for device in devices:
        pid = _id(device["pid"])
        state = profile.get(pid)
        if not isinstance(state, dict):
            continue
        errors = []
        if pid not in load()["before"]:
            try:
                before = {**capture(device, with_buttons=False), "keys": pack_colors(key_colors(device["pid"])),
                          "used": []}
            except razer.RazerError as e:  # without a way back, the device stays as it is
                logger.warning("Profile %s: %s", name, e)
                done = False
                continue
            with _change() as data:  # saved first, so that a crash cannot lose it
                data["before"][pid] = before
        _attempt(errors, _apply_live, device, {**state, "buttons": None})
        _attempt(errors, _use_buttons, device, state.get("buttons"))
        if errors:
            logger.warning("Profile %s: %s", name, errors[0])
            done = False
    return done


def _apply_live(device, state):
    apply(device, _changes(device, state), live=True)


def _attempt(errors, func, *args):
    try:
        func(*args)
    except (razer.RazerError, ValueError, KeyError, TypeError, AttributeError) as e:
        errors.append(e)


def _use_buttons(device, buttons):
    """Use functions without storing them. `buttons` is None in profiles from older versions."""
    if not onboard.layout(device):
        return
    pid = _id(device["pid"])
    with _change() as data:  # no list while working: after a crash or an error, all buttons are checked
        used = data["before"][pid].pop("used", None)
    actions.end_borrowed(device["pid"])
    if used is None or buttons is None:
        onboard.end_use(device, used)
        used = []
    if buttons is not None:
        used = sorted({*used, *actions.restore(device, buttons, temporary=True)})
    with _change() as data:
        data["before"][pid]["used"] = used


def end_app_profile(devices):
    """Give the devices back what they had before use_app_profile()."""
    for device in devices:
        before, errors = load()["before"].get(_id(device["pid"])), []
        if before is None:
            continue
        if onboard.layout(device):  # without a list, the change was interrupted: check all
            _attempt(errors, onboard.end_use, device, before.get("used"))
        answered = not errors
        _attempt(errors, _apply_live, device, before)
        if errors:
            logger.warning("Settings of %s are not back: %s", device["name"], errors[0])
        # Tried again next time, unless the device answers but refuses a value: that would never end.
        if not errors or answered and _responds(device):
            _forget_before(device)


def _responds(device):
    try:
        capture(device, with_buttons=False)
        return True
    except razer.RazerError:
        return False


# --- Macro library -----------------------------------------------------------------

def macros() -> dict:
    """{name: steps}"""
    result = {}
    for name, entry in load()["macros"].items():
        try:
            result[name] = onboard.valid_steps(entry.get("steps"))
        except ValueError:
            logger.warning("Macro %r is damaged", name)
    return result


def save_macro(name, steps):
    with _change() as data:
        data["macros"][name] = {"steps": [list(step) for step in onboard.finish_steps(steps)]}


def delete_macro(name):
    with _change() as data:
        data["macros"].pop(name, None)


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
