# Guide

Everything the app can do, in detail. For a quick look, see the [README](../README.md).

[Battery](#battery-in-the-menu-bar) · [Buttons and macros](#buttons-and-macros) · [Lighting](#lighting) · [Profiles](#performance-and-profiles) · [Claude Code](#claude-code) · [Backup](#backup) · [Supported devices](#supported-devices) · [Privacy](#privacy)

## Battery in the menu bar

The icon shows how much charge is left. With several wireless devices, it shows the one that needs charging first,
and the menu lists them all.

| Icon | State | Battery | What it means |
|:---:|---|---|---|
| <img src="../resources/battery_icons/battery_full.png" height="22" alt="Green, three segments"> | **Full** | 61–100% | All good |
| <img src="../resources/battery_icons/battery_medium.png" height="22" alt="Yellow-green, two segments"> | **Medium** | 31–60% | Comfortable range |
| <img src="../resources/battery_icons/battery_low.png" height="22" alt="Orange, one segment"> | **Low** | 11–30% | Charge soon |
| <img src="../resources/battery_icons/battery_critical.png" height="22" alt="Red, partial segment"> | **Critical** | 0–10% | Charge now |
| <img src="../resources/battery_icons/battery_charging_low.png" height="22" alt="Orange bolt"> | **Charging** | up to 30% | Plugged in, still low |
| <img src="../resources/battery_icons/battery_charging.png" height="22" alt="White bolt"> | **Charging** | above 30% | Plugged in, charging well |
| <img src="../resources/battery_icons/battery_disconnected.png" height="22" alt="Gray outline"> | **Disconnected** | – | No device found |

**When it checks.** Every 5 minutes, every 30 seconds while no device is connected, and right after your Mac wakes up.
A sleeping mouse keeps its last known level for an hour.

**Time left.** After the battery has dropped by at least 3% over 2 hours or more, the menu also shows roughly how long it
will last. The settings window shows a chart of the last two weeks. The history stays on your Mac.

**What you can change.** Everything is in the app's menu, under **Settings**, and in the settings window, in the **App**
tab. The two settings for turning lights off are in the **Lighting** tab there:

| Setting | Default | Options |
|---|---|---|
| Check every | 5 minutes | 1, 5, 10 or 15 minutes |
| Low battery alert | 20% | Off, 10%, 15% or 20% |
| Menu bar display | Icon + percentage | Icon + percentage, percentage only, icon only |
| Turn lights off when idle | 10 minutes | Never, 1, 5, 10 or 30 minutes |
| Turn lights off during sleep | Off | On, off |
| Mouse battery on the keyboard | Off | Off, blink red when low, always on the F keys |
| Claude Code on the keyboard | Off | Off, when it needs you or is done, also while it works |
| Count down to meetings | Off | On, off |
| Show DPI on the screen | On | On, off |
| Look for new versions every day | Off | On, off |
| Launch at login | Off | On, off |

## Settings window

Choose **Lighting and Device Settings…** in the menu bar app, or run `python3 main.py`. The window shows only what your
device supports.

## Buttons and macros

Click a button in the picture, choose what it does, and click **Save**:

- a key or shortcut, such as ⌘C
- a media key, a mouse action, a DPI step, or nothing at all
- a macro: click **Record**, press the keys, and choose whether it runs once, several times, while held, or on and off

The functions are stored in the device, as Razer Synapse does it. They work without this app and on other computers.
**Default** gives one button its factory function back, **Reset all buttons…** does it for all of them.

**Two functions for every button.** Above the picture, choose **With Hypershift held** (mouse) or **With Fn held**
(keyboard) and give the buttons a second function. On the mouse, one button must have the mouse action *Hypershift while
held*; the thumb trigger has it from the factory.

**Actions on your Mac.** Choose **On this Mac** to let a button open an app, run a shortcut from the Shortcuts app, or
paste a text. These work only while the menu bar app is running. A mouse only copies the text, press ⌘V to paste it.

**Macro library.** In the macro editor, click **Library** to save a macro under a name, use it on another key, or keep your
macros in a file. Drag steps to move them, double-click a pause to change it.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="keyboard-macro-dark.png">
  <img src="keyboard-macro-light.png" width="860" alt="Settings window: a BlackWidow V4 Pro with the M1 key selected and a recorded macro">
</picture>

| | Buttons in the device | Macros |
|---|:---:|:---:|
| Basilisk V3 X HyperSpeed | Yes | No, the mouse has no memory for them |
| BlackWidow V4 Pro | Yes, including M1–M5, side buttons and dial | Yes |
| Other keyboards | Remapping by macOS, for example Caps Lock to Escape | No |
| Other mice | Not yet | No |

The left mouse button and the Fn key cannot be changed, so the device always stays usable. Want your model here? See
[how button functions work](BUTTONS.md).

## Lighting

- **Effects:** static, breathing (one color, two colors or random), spectrum, wave, reactive, or off
- **Brightness** for each lighting zone
- **Per-key colors** on 98 keyboards and laptops: pick a color and paint over the keys
- **Lights off when you are away**, after 10 minutes by default. They come back when you move the mouse or press a key

## Performance and profiles

- **DPI**, the steps that the DPI button switches between, and **polling rate**
- **Profiles:** save the lighting, DPI, polling rate and buttons of all connected devices under a name, then switch from
  the window or the menu bar
- **Profiles for apps:** choose **Profiles > Use in apps…** and pick an app and a profile. While that app is in
  front, your devices use its profile. In every other app they go back to your normal settings
- **Volume wheel for each app:** in the same place, let the wheel of a BlackWidow V4 Pro switch tabs, zoom, undo and redo,
  or press arrow keys while an app is in front
- **From a description:** choose **Profiles > Create from a description…** and write what you want, for example "red, low
  DPI, WASD in gold". The Claude app opens with everything filled in; you copy its answer back and see all changes before
  saving
- **Gallery:** choose **Profiles > Gallery…** for ready-made profiles, or share yours. Gallery profiles can only set
  lights, DPI and simple shortcuts, never macros or actions on your Mac

In an app profile, DPI and button functions are only borrowed and never written to the memory of the device, so switching does
not wear it out. For the same reason a macro works there only if the same macro is already stored in that key.

## Battery on the keyboard

On keyboards with per-key colors, F1 to F12 can show the battery of your mouse, or the whole keyboard blinks red when the
battery is low. While the keyboard shows something, animated effects become a slow change of color.

## Timer and meetings

Choose **Timer on the Keyboard** in the menu bar app, and the keys 1 to 0 go out one by one until the time is up. With
**Settings > Count Down to Meetings on the Keyboard**, they do the same in the 15 minutes before a meeting in your
calendar. macOS asks for access to your calendars; the app uses only the start times, and they stay on your Mac.

## Claude Code

Choose **Settings > Claude Code on the Keyboard** in the menu bar app, or **Claude Code** in the **App** tab of the
settings window. It works with the Claude desktop app and in a terminal:

<img src="keyboard-claude.svg" width="860" alt="Moving picture of a keyboard: a blue wave while Claude works, blinking red with a green M1 and a red M2 when it asks for permission, green when it is done">

| Keyboard | Meaning |
|---|---|
| Blue wave | Claude is working (optional) |
| Green flash | Claude is done |
| Blinking red, M1 green, M2 red | Claude asks for permission: **M1** says yes, **M2** says no (BlackWidow V4 Pro) |
| Blinking red, M1 white | The question needs the screen: **M1** shows it in the desktop app (BlackWidow V4 Pro) |

M1 and M2 answer only while Claude or a terminal is in front, the question is lit on the keyboard and no other question
is open. You can always answer on the screen as well.

To know what Claude is doing, the app adds a small script to the hooks in `~/.claude/settings.json`, keeps a backup next
to it, and removes the script from there when you choose **Off**. Sessions that are already open may notice this only
after a restart.

## Signals from your own scripts

Any script can light a key and let it open a web page by writing a small file. See [SIGNALS.md](SIGNALS.md).

## Backup

In the **App** tab, **Save backup…** puts your settings, profiles, colors, macros and the buttons of the connected
devices in one file. **Restore…** brings them back, also on another Mac.

Per-key colors and macOS key remapping are lost when a keyboard is unplugged or the Mac restarts. The menu bar app applies
them again within about 30 seconds and also turns the lights off, so keep it running.

## Supported devices

The app knows **284 Razer devices** from [OpenRazer](https://github.com/openrazer/openrazer) hardware definitions:
243 with lighting, 86 with battery, 109 with DPI, 125 with polling rate and 98 with
per-key colors.

| Category | Examples |
|---|---|
| **Mice** | DeathAdder, Basilisk, Viper, Naga, Cobra, Mamba, Orochi |
| **Keyboards** | BlackWidow, Huntsman, Ornata, Cynosa, DeathStalker |
| **Keypads** | Tartarus, Orbweaver, Nostromo |
| **Laptops** | Blade and Blade Stealth |
| **Headsets** | Kraken |
| **Accessories** | Firefly, Goliathus, mouse docks, headset stands |

Tested on real hardware so far: **Basilisk V3 X HyperSpeed** and **BlackWidow V4 Pro**. The other devices use OpenRazer's
definitions and should work, but nobody has confirmed them here yet. If you own one, click **Tell us how it works** in the
settings window. It opens a filled-in GitHub form that you can check before sending.

## Privacy

The apps use the network only when you open the gallery, check for a new version, or switch on **Look for new versions
every day**. They then read a file from GitHub and send nothing about you or your devices.
**Create from a description…** gives your text and the names of your devices and buttons to Claude, through the Claude
app or, without it, through Claude Code.

The apps never read what you type in other apps. The macro recorder only sees keys pressed in its own window while it is
recording, and buttons with Mac actions send key combinations that the app has registered with macOS.

## The battery icon, explained by a teacher

<img src="../resources/comics/comic-1-rarely-charged.svg" width="100%" alt="Lesson 1: Critical battery. At 3% the icon turns red and the teacher explains why to charge now">
<img src="../resources/comics/comic-2-medium-to-well-done.svg" width="100%" alt="Lesson 2: Battery levels. Low is orange, medium is yellow-green, full is green">
<img src="../resources/comics/comic-3-missing-moustery.svg" width="100%" alt="Lesson 3: Mouse disconnected. The icon turns gray and the app checks every 30 seconds until it is back">
<img src="../resources/comics/comic-4-lightning-bolts.svg" width="100%" alt="Lesson 4: Charging. Orange bolt up to 30%, white bolt above">
