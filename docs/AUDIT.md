# Audit and roadmap

State of the project after version 1.5.0 (December 2026). Tested by hand on a Razer Basilisk V3 X HyperSpeed
and a Razer BlackWidow V4 Pro; every other device relies on OpenRazer definitions.

## Findings

### Correctness

| Finding | Effect | Status |
|---|---|---|
| hidapi opened devices exclusively | `open failed`, no control at all (reproduced on both test devices) | Fixed: shared mode |
| Reports were sent to every interface of a device | Commands could reach interfaces that do not expect them | Fixed: control interface only |
| Status `0x00` ("no answer yet") was accepted as success | A silent mouse could show 0% battery | Fixed: only success with a valid checksum counts |
| "Wave" sent the Spectrum command and "Reactive" sent Wave; Breathing had a wrong layout | Wrong effects | Fixed, checked against OpenRazer output |
| PyQt5 crashes at startup on macOS 27.2 | The settings window did not open | Fixed: PyQt6 |
| `requirements.txt` and `setup.py` were missing | Install and release build failed | Fixed |
| The end of a macro was lost for some lengths | Keys could stay pressed | Fixed in 1.4.0: padded, read back and compared |
| Restoring the lights could undo a brightness the user had just set | Wrong brightness | Fixed in 1.4.0 |
| A change made while the window was still reading discarded the rest of the reading | Battery and DPI stayed empty | Fixed in 1.4.0 |
| Settings changed right before a refresh or device switch were dropped | Change lost | Fixed in 1.4.0 |
| Key colors were not restored if the keyboard did not answer at once | Colors lost until reconnected | Fixed in 1.4.0: tried again |
| One failed attempt was reported as missing permission although the second worked | False warning | Fixed in 1.4.0 |
| Two processes could read each other's answers | Wrong or missing values | Fixed in 1.5.0: one lock for each device |
| A key could answer a question of Claude that was not the one shown, and shared profiles could use the reserved shortcuts (found in review before the release) | Permission given by mistake | Fixed in 1.5.0: a key answers only the single open question, and only while the keyboard shows it |
| Profiles with macros and interrupted profile changes (found in review before the release) | Lost macros, game settings that stayed | Fixed in 1.5.0, with a test for each case |

### Security

| Finding | Status |
|---|---|
| Login item file was built by pasting paths into XML | Fixed: `plistlib` |
| Dependencies had no version limits | Fixed: bounded in `requirements.txt` |
| Settings file values were only partly validated | Fixed: type and range checks, defaults on error |
| Logs grew without limit | Fixed: 1 MB, two backups |
| A damaged `devices.json` was overwritten, and wrong types in it could stop the window from opening | Fixed in 1.4.0: checked when read, the damaged file is kept as `.bad` |
| The USB name of an unknown device was shown as HTML | Fixed in 1.4.0: escaped |
| Actions on GitHub used movable tags | Fixed in 1.4.0: pinned to commits |
| Turning lights off and on writes the brightness to the device, twice for each break | Open: the temporary memory may do, but this needs a person who watches the lights |
| The app is signed ad hoc, not notarized | Open: the build script is ready, a paid Apple Developer account is needed |
| Dependencies were not pinned by hash | Fixed in 1.4.0: `requirements.lock` for release builds, no known vulnerabilities (`pip-audit`) |

Version 1.5.0 added the first data from outside, all of it checked before use: backups, gallery profiles and answers from
Claude (lights, DPI and simple shortcuts only), and signal files (`https://` addresses only). App profiles write DPI and
buttons only to the temporary memory of the device. Different lights or DPI steps in an app profile are still stored.

The apps make network requests only for the gallery and for the optional version check, and need no administrator rights. They never read what you type in other apps: the macro
recorder only sees keys pressed in its own window while it is recording. Input Monitoring is a macOS requirement for
opening HID devices.

### Performance

| Finding | Status |
|---|---|
| Each command was tried on every interface | Fixed: one interface, one exchange |
| The menu was changed from background threads | Fixed: device I/O on a worker, menu on the main thread |
| Moving a slider could send a report per pixel | Fixed: changes are merged for 150 ms |
| The device list is searched every 30 s | Open: could use connect notifications |
| Reading all 119 keys blocked the window for 6 seconds | Fixed in 1.4.0: read in small groups, extra keys first |
| A silent device held up the window for up to 13 seconds | Fixed in 1.4.0: given up after two questions |

### UX

| Finding | Status |
|---|---|
| Options were shown that the device does not support | Fixed: per-device controls |
| Every action opened a popup | Fixed: status line in the window |
| Colors were typed as three numbers | Fixed: system color picker |
| Users were told to uninstall Razer's drivers | Removed: shared mode worked with them installed |
| A sleeping mouse looked disconnected | Fixed: last level is kept for an hour, marked "asleep" |

## User stories, by priority

**Next**

1. As a user, I want a notarized app, so that it opens without a security warning.
   *Done when the app opens with a double-click on a clean Mac.* The build script supports it; a certificate is missing.
2. ~~As an owner of an untested device, I want to report what works, so that the device list becomes trustworthy.~~
   Done in 1.3.0. Maintainer: when a report confirms a device, add its id to `VERIFIED_PIDS` in `open_razer/hardware.py`.
3. ~~As a user, I want lighting settings in the same app as the battery, so that I install one thing.~~ Done in 1.2.0.

**Later**

4. ~~As a gamer, I want DPI stages, so that the mouse button switches between my own values.~~ Done in 1.3.0.
5. ~~As a laptop user, I want lighting to turn off when the Mac sleeps, so that the battery lasts longer.~~ Done in 1.3.0.
6. ~~As a user, I want profiles (work, game, night), so that I can switch everything at once.~~ Done in 1.3.0.
7. ~~As a user, I want a battery history and an estimate of time left, so that I know when to charge.~~ Done in 1.3.0.

**Big**

8. ~~As a keyboard owner, I want per-key colors.~~ Done in 1.3.0.
9. ~~As a power user, I want key remapping, mouse buttons and macros.~~ Done in 1.3.0 and 1.4.0, see [BUTTONS.md](BUTTONS.md).
10. As an owner of another model, I want button functions there too. *Done when a second mouse and keyboard family
    are confirmed.* Each model needs its button list read from a real device.
