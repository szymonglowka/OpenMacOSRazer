"""Persistent settings for Razer Battery Tray."""

import contextlib
import fcntl
import json
import logging
import os
import tempfile

logger = logging.getLogger(__name__)

CONFIG_DIR = os.path.expanduser("~/.config/razer-battery")
CONFIG_FILE = os.path.join(CONFIG_DIR, "settings.json")

DEFAULTS = {
    "poll_interval": 300,
    "low_battery_threshold": 20,
    "low_battery_notify": True,
    "lights_off_on_sleep": False,
    "lights_off_idle": 10,           # minutes without mouse or keyboard input, 0 = never
    "display_mode": "icon_percent",  # icon_percent | percent_only | icon_only
    "key_battery": "off",            # battery of the mouse on the keyboard: off | low | always
    "claude_keys": "off",            # Claude Code on the keyboard: off | asks | all
    "meetings": False,               # count down to meetings on the keys 1 to 0
    "dpi_popup": True,
    "check_updates": False,          # the only setting that makes the app use the network
}

POLL_CHOICES = {60: "1 minute", 300: "5 minutes", 600: "10 minutes", 900: "15 minutes"}
THRESHOLD_CHOICES = {0: "Off", 10: "10%", 15: "15%", 20: "20%"}
DISPLAY_CHOICES = {
    "icon_percent": "Icon + percentage",
    "percent_only": "Percentage only",
    "icon_only": "Icon only",
}
IDLE_CHOICES = {0: "Never", 1: "1 minute", 5: "5 minutes", 10: "10 minutes", 30: "30 minutes"}

KEY_BATTERY_CHOICES = {"off": "Off", "low": "Blink red when low", "always": "Always on the F keys"}

SETTING_TYPES = {
    "poll_interval": int,
    "low_battery_threshold": int,
    "low_battery_notify": bool,
    "lights_off_on_sleep": bool,
    "lights_off_idle": int,
    "display_mode": str,
    "key_battery": str,
    "claude_keys": str,
    "meetings": bool,
    "dpi_popup": bool,
    "check_updates": bool,
}

VALID = {"display_mode": {"icon_percent", "percent_only", "icon_only"}, "key_battery": set(KEY_BATTERY_CHOICES),
         "claude_keys": {"off", "asks", "all"}}
RANGES = {"lights_off_idle": (0, 240), "poll_interval": (60, 3600), "low_battery_threshold": (1, 100)}


def _check(key, value):
    """Raise TypeError or ValueError unless `value` is valid for `key`."""
    expected = SETTING_TYPES[key]
    if type(value) is not expected:  # bool is an int, so isinstance() is too lax
        raise TypeError(f"Setting '{key}' requires {expected.__name__}, got {type(value).__name__}")
    if key in VALID and value not in VALID[key]:
        raise ValueError(f"Invalid value for '{key}': {value!r}")
    low, high = RANGES.get(key, (None, None))
    if low is not None and not low <= value <= high:
        raise ValueError(f"Setting '{key}' must be between {low} and {high}")


@contextlib.contextmanager
def locked(path):
    """Keep the other app from changing `path` at the same time."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(path + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


class Settings:
    def __init__(self):
        self._data = dict(DEFAULTS)
        self._stamp = None
        self.load()

    def load(self):
        """Load settings from disk, merging with defaults for missing keys."""
        if not os.path.exists(CONFIG_FILE):
            return
        try:
            self._stamp = os.stat(CONFIG_FILE).st_mtime_ns
            with open(CONFIG_FILE, "r") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                for key in DEFAULTS:
                    if key in saved:
                        try:
                            _check(key, saved[key])
                        except (TypeError, ValueError) as e:
                            logger.warning("%s; using default", e)
                            continue
                        self._data[key] = saved[key]
                logger.debug("Settings loaded from %s", CONFIG_FILE)
            else:
                logger.warning("Settings file has invalid structure, using defaults")
        except (ValueError, RecursionError) as e:
            logger.warning("Corrupt settings file (%s), using defaults", e)
        except Exception as e:
            logger.error("Error loading settings: %s", e)

    def save(self):
        """Write current settings to disk atomically via temp file + os.replace()."""
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(dir=CONFIG_DIR, suffix=".tmp")
            try:
                with os.fdopen(fd, "w") as f:
                    json.dump(self._data, f, indent=2)
                os.replace(tmp_path, CONFIG_FILE)
            except Exception:
                # Clean up temp file on failure
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                raise
            logger.debug("Settings saved to %s", CONFIG_FILE)
        except Exception as e:
            logger.error("Error saving settings: %s", e)

    def get(self, key):
        return self._data.get(key, DEFAULTS.get(key))

    def set(self, key, value):
        if key not in SETTING_TYPES:
            raise ValueError(f"Unknown setting key: {key!r}")
        _check(key, value)
        with locked(CONFIG_FILE):
            self.load()  # the menu bar app and the settings window share this file
            self._data[key] = value
            self.save()

    def alert_at(self) -> int:
        """Battery level that needs an alert, 0 = never."""
        return self.get("low_battery_threshold") if self.get("low_battery_notify") else 0

    def set_alert_at(self, level):
        self.set("low_battery_notify", level > 0)
        if level:
            self.set("low_battery_threshold", level)

    def reload_if_changed(self) -> bool:
        """Pick up changes made by the other app. -> True if there were any"""
        try:
            stamp = os.stat(CONFIG_FILE).st_mtime_ns
        except OSError:
            return False
        if stamp == self._stamp:
            return False
        before = dict(self._data)
        self.load()
        return self._data != before
