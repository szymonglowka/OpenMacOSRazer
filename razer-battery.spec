# PyInstaller recipe for "Razer Battery.app". Use scripts/build-release.sh.

import os
import re

with open("open_razer/__init__.py") as source:
    VERSION = re.search(r'^VERSION = "(.+)"', source.read(), re.M).group(1)
SIGN_IDENTITY = os.environ.get("SIGN_IDENTITY")  # e.g. "Developer ID Application: Name (TEAMID)"

analysis = Analysis(
    ["razer_battery_tray.py"],
    datas=[("resources/battery_icons/*.png", "resources/battery_icons"), ("LICENSE", ".")],
    hiddenimports=["hid"],  # loaded through importlib, so PyInstaller cannot see it
    excludes=["tkinter", "pytest", "setuptools"],
)
exe = EXE(PYZ(analysis.pure), analysis.scripts, exclude_binaries=True, name="Razer Battery", console=False,
          codesign_identity=SIGN_IDENTITY, entitlements_file="resources/entitlements.plist")
app = BUNDLE(
    COLLECT(exe, analysis.binaries, analysis.datas, name="Razer Battery"),
    name="Razer Battery.app",
    icon="resources/AppIcon.icns",
    bundle_identifier="com.forest.razer-battery-tray",
    version=VERSION,
    info_plist={
        "CFBundleVersion": VERSION,
        "LSUIElement": True,  # menu bar only; the settings window adds its own Dock icon
        "NSCalendarsFullAccessUsageDescription":
            "To count down to your next meeting on the keyboard. Only the start time is used.",
        "NSHumanReadableCopyright": "GPL-3.0. Not affiliated with Razer Inc.",
    },
)
