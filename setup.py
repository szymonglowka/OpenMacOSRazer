"""Builds "Razer Battery.app". Use scripts/build-release.sh."""

from glob import glob

from setuptools import setup

VERSION = "1.1.0"

setup(
    name="Razer Battery",
    version=VERSION,
    app=["razer_battery_tray.py"],
    py_modules=[],
    data_files=[("battery_icons", glob("resources/battery_icons/*.png"))],
    options={"py2app": {
        "iconfile": "resources/AppIcon.icns",
        "includes": ["hid"],  # loaded through importlib, so py2app cannot see it
        "packages": ["rumps"],
        "excludes": ["PyQt6", "tkinter", "pytest", "setuptools"],
        "plist": {
            "CFBundleIdentifier": "com.forest.razer-battery-tray",
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "LSUIElement": True,  # menu bar only, no Dock icon
            "NSHumanReadableCopyright": "GPL-3.0. Not affiliated with Razer Inc.",
        },
    }},
)
