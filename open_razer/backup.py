"""One file with everything: settings, profiles, colors, macros, and the buttons stored in the devices."""

import json

from open_razer import hardware as razer
from open_razer import state
from open_razer.settings import DEFAULTS, Settings

FORMAT = "open-razer-backup"
SECTIONS = ("effects", "keys", "remap", "profiles", "apps", "macros", "actions")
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


def restore(data, devices) -> list:
    """Replace everything with the backup. -> names of the connected devices that were in it"""
    settings = Settings()
    for key, value in data["settings"].items():
        if key in DEFAULTS:
            try:
                settings.set(key, value)
            except (TypeError, ValueError):
                continue  # from another version
    state.replace({section: data["state"].get(section) for section in SECTIONS})
    found, errors = [], []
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


