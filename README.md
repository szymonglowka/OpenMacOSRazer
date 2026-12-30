<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="resources/logo/logo-dark.svg">
  <img src="resources/logo/logo-light.svg" width="420" alt="Open Razer">
</picture>

# Open Razer macOS

**Your Razer gear on a Mac, without Razer Synapse.**<br>
Battery level in the menu bar, plus buttons, macros, lighting, DPI and a profile for each game.

[![License: GPLv3](https://img.shields.io/badge/license-GPLv3-blue.svg)](LICENSE)
[![CI](https://github.com/szymonglowka/OpenMacOSRazer/actions/workflows/ci.yml/badge.svg)](https://github.com/szymonglowka/OpenMacOSRazer/actions/workflows/ci.yml)
![Platform: macOS](https://img.shields.io/badge/platform-macOS-lightgrey.svg)
![Python 3.10+](https://img.shields.io/badge/python-3.10+-3776AB.svg)
![Devices: 284](https://img.shields.io/badge/devices-284-44D62C.svg)

**[Download](https://github.com/szymonglowka/OpenMacOSRazer/releases/latest)** · [Guide](docs/GUIDE.md) · [Help](docs/HELP.md) · [Development](docs/DEVELOPMENT.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/mouse-buttons-dark.png">
  <img src="docs/mouse-buttons-light.png" width="860" alt="Settings window: a drawing of a Basilisk V3 X HyperSpeed with the function of each button, and a panel that changes the selected button">
</picture>

</div>

## Your keyboard talks to you

Claude asks for permission? The whole keyboard blinks. On a BlackWidow V4 Pro, press **M1** for yes or **M2** for no,
and keep working.

<div align="center">
<img src="docs/keyboard-claude.svg" width="860" alt="Moving picture of a keyboard: a blue wave while Claude works, blinking red with a green M1 and a red M2 when it asks for permission, green when it is done">
</div>

<table>
<tr>
<td width="50%"><img src="docs/keyboard-timer.svg" width="100%" alt="Moving picture: the keys 1 to 0 go out one by one, then blink red"></td>
<td width="50%"><img src="docs/keyboard-battery.svg" width="100%" alt="Moving picture: F1 to F12 show the battery of the mouse and turn from green to orange to red"></td>
</tr>
<tr>
<td align="center"><b>Tea, pomodoro or the next meeting</b><br>1 to 0 count down</td>
<td align="center"><b>Is my mouse about to die?</b><br>F1 to F12 know</td>
</tr>
</table>

The rest of the time, it glows the way you like: effects, brightness, or a color for every single key. And when you walk
away, the lights go out. Your own scripts can [light a key](docs/SIGNALS.md), too.

## Every button does what you want

Shortcuts, media keys and macros are stored in the device, so they work on other computers as well. Or let a button open an
app or paste a text on your Mac.

<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/keyboard-macro-dark.png">
  <img src="docs/keyboard-macro-light.png" width="860" alt="Settings window: a BlackWidow V4 Pro with the M1 key selected and a recorded macro">
</picture>

</div>

## Every app gets its own setup

<table>
<tr>
<td width="50%">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/app-profiles-dark.png">
  <img src="docs/app-profiles-light.png" width="100%" alt="List of apps, each with its own profile and its own function of the volume wheel">
</picture>

</td>
<td width="50%">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/gallery-dark.png">
  <img src="docs/gallery-light.png" width="100%" alt="Gallery with ready-made profiles and a preview of what the selected one changes">
</picture>

</td>
</tr>
<tr>
<td align="center"><b>Low DPI in the game, tabs on the wheel in the browser</b><br>Your devices switch when the app does</td>
<td align="center"><b>Take a ready-made profile</b><br>Or write "red, low DPI, WASD in gold" and let Claude make one</td>
</tr>
</table>

## Your battery, always in sight

<div align="center">

| <img src="resources/battery_icons/battery_full.png" height="26" alt="Green, three segments"> | <img src="resources/battery_icons/battery_medium.png" height="26" alt="Yellow-green, two segments"> | <img src="resources/battery_icons/battery_low.png" height="26" alt="Orange, one segment"> | <img src="resources/battery_icons/battery_critical.png" height="26" alt="Red, partial segment"> | <img src="resources/battery_icons/battery_charging.png" height="26" alt="White bolt"> |
|:---:|:---:|:---:|:---:|:---:|
| All good | Comfortable | Charge soon | Charge **now** | Charging |

</div>

<details>
<summary><b>Or let a teacher explain it</b></summary>

<br>

<img src="resources/comics/comic-1-rarely-charged.svg" width="100%" alt="Lesson 1: Critical battery. At 3% the icon turns red and the teacher explains why to charge now">

[More lessons](docs/GUIDE.md#the-battery-icon-explained-by-a-teacher)

</details>

## Get started

For Macs with Apple silicon:

1. **[Download the app](https://github.com/szymonglowka/OpenMacOSRazer/releases/latest)** and drag it to `/Applications`.
2. Open it. macOS blocks it the first time: click **Open Anyway** in **System Settings > Privacy & Security**.
3. Allow it under **Input Monitoring** in the same place, then quit the app and open it again.

It lives in the menu bar. Stuck? [Help](docs/HELP.md) has the answers.

### Run from source

On an Intel Mac, or to change the code: [a few commands and it runs](docs/DEVELOPMENT.md#run-from-source).

## Does it work with my Razer?

Probably. The app knows **284 devices**: mice, keyboards, keypads, laptops, headsets and even mouse mats.

> [!NOTE]
> Tested on real hardware so far: **Basilisk V3 X HyperSpeed** and **BlackWidow V4 Pro**. Changing buttons works on these
> two; what else your device can do is in the [guide](docs/GUIDE.md#supported-devices). Own another one? Click
> **Tell us how it works** in the app and help everybody with the same device.

## Join in

Test your device, send a pull request, or [share a profile](gallery/README.md). [Development](docs/DEVELOPMENT.md) explains
the code, the [roadmap](docs/AUDIT.md) what is missing, and [changes](changes.md) what is new.

## Credits

Built on the shoulders of the **[OpenRazer](https://github.com/openrazer/openrazer)** project. Huge thanks for their
extensive reverse engineering and the hardware definitions that power device support in this app.

The button and macro commands were worked out with the help of
**[razerqdhid](https://github.com/geezmolycos/razerqdhid)** and
**[Razer-BSK-V3-X-HS-on-Mac](https://github.com/AaronKhoolb/Razer-BSK-V3-X-HS-on-Mac)**, both under the MIT license.

## License

[GNU General Public License v3.0](LICENSE)

*This project is not affiliated with Razer Inc.*
