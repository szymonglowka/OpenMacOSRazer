"""Start the menu bar app when the user logs in."""

import os
import plistlib
import sys

LABEL = "com.forest.razer-battery-tray"
PATH = os.path.expanduser(f"~/Library/LaunchAgents/{LABEL}.plist")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def is_bundled() -> bool:
    return getattr(sys, "frozen", False)  # set by PyInstaller


def app_path() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(sys.executable)))  # x.app/Contents/MacOS/x


def command() -> list:
    """What to run at login: the app bundle, or the script when run from source."""
    if is_bundled():
        return ["/usr/bin/open", app_path()]
    return [sys.executable, os.path.join(ROOT, "razer_battery_tray.py")]


def enabled() -> bool:
    return os.path.exists(PATH)


def set_enabled(on: bool):
    """Takes effect at the next login. The agent is deliberately not (un)loaded
    now: loading would start a second copy, unloading would quit this one."""
    if not on:
        if enabled():
            os.remove(PATH)
        return
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with open(PATH, "wb") as f:
        plistlib.dump({"Label": LABEL, "ProgramArguments": command(), "RunAtLoad": True}, f)
