# PyInstaller recipe for "Razer Battery.app". Use scripts/build-release.sh.

VERSION = "1.2.0"

analysis = Analysis(
    ["razer_battery_tray.py"],
    datas=[("resources/battery_icons/*.png", "resources/battery_icons"), ("LICENSE", ".")],
    hiddenimports=["hid"],  # loaded through importlib, so PyInstaller cannot see it
    excludes=["tkinter", "pytest", "setuptools"],
)
exe = EXE(PYZ(analysis.pure), analysis.scripts, exclude_binaries=True, name="Razer Battery", console=False)
app = BUNDLE(
    COLLECT(exe, analysis.binaries, analysis.datas, name="Razer Battery"),
    name="Razer Battery.app",
    icon="resources/AppIcon.icns",
    bundle_identifier="com.forest.razer-battery-tray",
    version=VERSION,
    info_plist={
        "CFBundleVersion": VERSION,
        "LSUIElement": True,  # menu bar only; the settings window adds its own Dock icon
        "NSHumanReadableCopyright": "GPL-3.0. Not affiliated with Razer Inc.",
    },
)
