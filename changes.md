# Changelog

## Unreleased

- The blue wave on the keyboard moves smoothly, with 20 pictures a second instead of 2 or 3.
- Less work for the Mac: blinking needs about a quarter of the processor time, and the app reads its files only after a
  change.

## 1.5.1

- The settings window has an **App** tab with everything from the menu bar app: Claude Code, meetings, alerts, start at
  login and more. The backup moved there too.
- The menu bar app uses changes from the settings window at once instead of after up to 30 seconds.

## 1.5.0

### Added
- Profiles for apps: while a game or another app is in front, your devices use its profile, then go back to normal.
- Profiles now include button functions and macros.
- A second function for every button: with Hypershift held on the mouse, with Fn held on the keyboard.
- Buttons that open an app, run a shortcut or paste a text on this Mac.
- Mouse battery on the keyboard: always on the F keys, or as red blinking when it is low.
- Claude Code on the keyboard: blue while it works, green when it is done, red when it asks for permission. M1 says yes,
  M2 says no. Works with the desktop app and in a terminal.
- A timer and a countdown to your next meeting on the keys 1 to 0.
- The volume wheel can switch tabs, zoom, undo and more, different in each app.
- Create a profile from a description, with the Claude app.
- Gallery of profiles on GitHub, and a form to share your own.
- Other programs can light a key and let it open a web page, see docs/SIGNALS.md.
- The new DPI appears on the screen when you press the DPI button.
- Macro library: save macros by name, use them on any key, keep them in a file. Steps can be moved and pauses changed.
- Backup of all settings, profiles, colors, macros and buttons in one file.
- Optional check for new versions, off by default. The app uses the network only for this and for the gallery.

### Changed
- Reading all keys of a keyboard takes 1.5 seconds instead of 13.

### Fixed
- The menu bar app and the settings window could read each other's answers when they used a device at the same time.

## 1.4.0

### Added
- Button functions stored in the device, for the Basilisk V3 X HyperSpeed and the BlackWidow V4 Pro: shortcuts, media keys,
  mouse actions, DPI steps, or off. They work without the app and on other computers.
- Macros on the BlackWidow V4 Pro, with a recorder: once, several times, while held, or on and off.
- Lights turn off when you do not use the Mac, after 10 minutes by default. Choose the time in the menu or the window.

### Changed
- New settings window: a picture of the device with clickable buttons, tabs, and light and dark appearance.
- New logo and app icon. The menu bar icons are now readable on dark menu bars.
- The code moved into the `open_razer` package. The start commands are the same.
- Release builds install only dependencies with known checksums.

## 1.3.0

### Added
- Per-key colors for 98 keyboards and laptops.
- DPI steps: choose the values that the DPI buttons of the mouse switch between.
- Profiles for all connected devices, in the settings window and the menu bar.
- Key remapping for a single keyboard, done by macOS.
- Battery history and an estimate of the time left.
- Optional: turn lights off while the Mac or its screen sleeps.
- A link to report how an untested device works, with the details filled in.
- The build script can sign and notarize the app, given an Apple Developer ID certificate.

### Changed
- Remembered effects moved to `~/.config/razer-battery/devices.json`.

## 1.2.0

- The downloadable app now includes the settings window: choose **Lighting and Device Settings…** in its menu.
- The app is built with PyInstaller instead of py2app.

## 1.1.0

### Fixed
- `open failed` and "Failed to send effect": devices are now opened in shared mode. Removing Razer's drivers is no longer needed.
- Wave, Reactive and Breathing sent wrong commands.
- A mouse that did not answer could be shown with 0% battery.
- The settings window crashed at startup on recent macOS (moved from PyQt5 to PyQt6).
- `requirements.txt` and `setup.py` were missing.

### Added
- 284 devices, generated from OpenRazer by `scripts/sync_openrazer.py`, each with the features it really has.
- Brightness, DPI, polling rate, Spectrum, two-color and random Breathing, and turning lighting off.
- Battery level of keyboards and of several devices at once.
- `python3 main.py --list` shows connected devices, for bug reports.
- Automatic tests on GitHub.

### Changed
- New settings window: color picker, only supported options, changes apply at once.
- Commands go only to the control interface of a device.
- Python 3.10 or newer is required.
- The four placeholder devices `0A00`-`0A03`, which OpenRazer does not know, were removed.

See [docs/AUDIT.md](docs/AUDIT.md) for details and the roadmap.

---

## 1.0.0

All changes made after szymonglowka's last commit (`e08753d` - Merge PR #15: Add Tartarus Pro support).

---

## New: Battery Menu Bar App

A standalone macOS menu bar app (`razer_battery_tray.py`) that monitors your Razer wireless mouse battery level in real time.

- **Smart polling** - checks battery every 5 minutes when connected, switches to 30-second polling when disconnected
- **Exponential backoff** - avoids hammering the HID bus when the device is unreachable
- **Background threading** - all HID I/O runs off the main thread so the menu bar never freezes
- **Color-coded battery icons** - 7 distinct PNG icons for every battery state:
  - Red (critical, 0-10%)
  - Orange (low, 11-30%)
  - Yellow-green (medium, 31-60%)
  - Green (full, 61-100%)
  - Orange bolt (charging under 30%)
  - Green + white bolt (charging above 30%)
  - Gray (disconnected)
- **Native macOS menu bar integration** via `rumps`
- **Battery percentage shown in menu bar title** alongside the icon

## New: Custom App Icon

- Custom `.icns` app icon for the battery tray app
- Full iconset at all required macOS resolutions (16x16 through 512x512 @2x)
- Icon generation script (`scripts/generate_icon.py`) using AppKit

## New: Battery Icon Generation

- `scripts/generate_battery_icons.py` - programmatically generates all 7 battery state PNG icons
- Icons are macOS menu bar optimized (22x22 base with @2x support)

## New: Settings Module

- `settings.py` - centralized configuration for polling intervals, battery thresholds, icon paths, and log settings

## New: Build Script

- `scripts/build-release.sh` - builds the `.app` bundle using py2app

## New: Comprehensive Test Suite

- `tests/test_battery.py` - battery level reading and threshold tests (244 lines)
- `tests/test_tray.py` - menu bar app behavior, polling, icon selection tests (258 lines)
- `tests/test_ui.py` - RGB control GUI tests (130 lines)
- `tests/test_main.py` - entry point tests (50 lines)
- `tests/test_deep.py` - deep integration and edge case tests (1,366 lines)
- `tests/conftest.py` - shared test fixtures
- `tests/helpers.py` - test utility functions

## Updated: HID Protocol (`razer_common.py`)

- Improved HID communication reliability
- Better error handling for device queries
- +296 lines of protocol improvements

## Updated: RGB Control GUI (`razer_ui.py`)

- Streamlined UI code
- Minor fixes and cleanup

## New: SVG Comic Documentation

4 illustrated comic strips explaining how the battery indicator works, featuring a school teacher character walking through each battery state:

1. **Lesson 1: Critical Battery** - what happens at 0-10% (red alert)
2. **Lesson 2: Battery Levels** - orange, yellow-green, and green states
3. **Lesson 3: Mouse Disconnected** - gray icon, fast polling, reconnection
4. **Lesson 4: Charging Indicators** - orange bolt, white bolt, fully charged

## Updated: README.md

- Complete rewrite with structured documentation
- Comics displayed full-width at the top
- Architecture overview, installation steps, and device compatibility
- Badge bar (license, platform, Python version, device count, test count)

## Replaced: requirements.txt → requirements.md

- Replaced plain `requirements.txt` with a detailed `requirements.md` documenting all dependencies with descriptions

---

### File Summary

| Category | Files |
|----------|-------|
| New files | 37 |
| Modified files | 4 |
| Deleted files | 1 (`requirements.txt`) |
| Lines added | ~4,933 |
| Lines removed | ~219 |
