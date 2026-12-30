# Audit and roadmap

State of the project after version 1.1.0 (December 2026). Tested by hand on a Razer Basilisk V3 X HyperSpeed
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

### Security

| Finding | Status |
|---|---|
| Login item file was built by pasting paths into XML | Fixed: `plistlib` |
| Dependencies had no version limits | Fixed: bounded in `requirements.txt` |
| Settings file values were only partly validated | Fixed: type and range checks, defaults on error |
| Logs grew without limit | Fixed: 1 MB, two backups |
| The app is signed ad hoc, not notarized | Open: needs a paid Apple Developer account |
| Dependencies are not pinned by hash | Open: worth adding for release builds |

The apps make no network requests, need no administrator rights, and never read keystrokes. Input Monitoring is a
macOS requirement for opening HID devices.

### Performance

| Finding | Status |
|---|---|
| Each command was tried on every interface | Fixed: one interface, one exchange |
| The menu was changed from background threads | Fixed: device I/O on a worker, menu on the main thread |
| Moving a slider could send a report per pixel | Fixed: changes are merged for 150 ms |
| The device list is searched every 30 s when no wireless device is connected | Open: could use connect notifications |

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

1. As a user, I want a notarized app that includes the settings window, so that I do not need Python or a terminal.
   *Done when the app opens with a double-click on a clean Mac.*
2. As an owner of an untested device, I want to report what works, so that the device list becomes trustworthy.
   *Done when reports from the issue form turn into a "verified" mark.*
3. As a user, I want lighting settings in the same app as the battery, so that I install one thing.

**Later**

4. As a gamer, I want DPI stages, so that the mouse button switches between my own values.
5. As a laptop user, I want lighting to turn off when the Mac sleeps, so that the battery lasts longer.
6. As a user, I want profiles (work, game, night), so that I can switch everything at once.
7. As a user, I want a battery history and an estimate of time left, so that I know when to charge.

**Big**

8. As a keyboard owner, I want per-key colors.
9. As a power user, I want key remapping and macros. *This needs a separate design: it means intercepting input.*
