"""One file with everything: settings, profiles, colors, macros, and the buttons stored in the devices."""

import json
import os

from open_razer import hardware as razer
from open_razer import onboard, remap, state
from open_razer.settings import DEFAULTS, Settings

FORMAT, MACRO_FORMAT = "open-razer-backup", "open-razer-macros"
SECTIONS = ("effects", "keys", "remap", "profiles", "apps", "macros")  # actions are saved with the buttons
MAX_BYTES = 20_000_000


def create(devices) -> str:
    data, settings = state.load(), Settings()
    return json.dumps({
        "format": FORMAT, "version": 1,
        "settings": {key: settings.get(key) for key in DEFAULTS},
        "state": {section: data[section] for section in SECTIONS},
        "devices": {f"{d['pid']:04X}": state.capture(d) for d in devices},
    }, indent=1)


def parse(text) -> dict:
    """Raises RazerError if this is no backup."""
    try:
        data = json.loads(text)
        if data["format"] != FORMAT or data["version"] != 1:
            raise ValueError
        if not all(isinstance(data[key], dict) for key in ("settings", "state", "devices")):
            raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError) as e:
        raise razer.RazerError("This file is not a backup of this app.") from e
    return data


def macros_to_text(macros) -> str:
    return json.dumps({"format": MACRO_FORMAT, "version": 1, "macros": macros}, indent=1)


def macros_from_text(text) -> dict:
    """{name: steps}. Raises RazerError if there are none."""
    try:
        data = json.loads(text)
        if data["format"] != MACRO_FORMAT or not data["macros"]:
            raise ValueError
        return {str(name): onboard.valid_steps(steps) for name, steps in data["macros"].items()}
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
        raise razer.RazerError("This file has no macros of this app.") from e


def write_file(path, text):
    try:
        with open(path, "w") as f:
            f.write(text)
    except OSError as e:
        raise razer.RazerError(f"Cannot save the file: {e.strerror}") from e


def read_file(path) -> str:
    try:
        if os.path.getsize(path) > MAX_BYTES:
            raise razer.RazerError("This file is too big.")
        with open(path) as f:
            return f.read()
    except (OSError, ValueError) as e:
        raise razer.RazerError("Cannot read the file.") from e


def restore(data, devices) -> list:
    """Replace everything with the backup. -> names of the connected devices that were in it"""
    settings = Settings()
    for key, value in data["settings"].items():
        if key in DEFAULTS and key != "claude_keys":  # that needs a change in Claude Code, see claude_code.py
            try:
                settings.set(key, value)
            except (TypeError, ValueError):
                continue  # from another version
    state.replace({section: data["state"][section] for section in SECTIONS
                   if isinstance(data["state"].get(section), dict)})
    found, errors = [], []
    for device in devices:
        try:
            remap.apply(device["pid"], state.key_mapping(device["pid"]))
        except razer.RazerError as e:
            errors.append(str(e))
    for device in devices:
        saved = data["devices"].get(f"{device['pid']:04X}")
        if isinstance(saved, dict):
            found.append(device["name"])
            try:
                state.apply(device, saved)
            except razer.RazerError as e:
                errors.append(str(e))
    if errors:
        raise razer.RazerError("\n".join(errors))
    return found


