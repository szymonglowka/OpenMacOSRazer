# Help

## macOS blocks the app when I open it

The app is not notarized by Apple. Go to **System Settings > Privacy & Security**, scroll down and click **Open Anyway**.

## The menu bar shows ⚠️, or a device cannot be opened

macOS needs your permission before an app may talk to mice and keyboards.

1. Open **System Settings > Privacy & Security > Input Monitoring**.
2. Allow **Razer Battery**, or your terminal if you run from source.
3. Quit the app and open it again.

**After an update** macOS asks again. If the app is already on the list but still cannot open your device, remove it with
**−** and add it again with **+**.

When you run from source, also update the dependencies: `pip install --upgrade -r requirements.txt`

## My device is not on the list

Run `python3 main.py --list`. If it says `NOT SUPPORTED YET`, open an issue with that output.

## Key colors or remapped keys are gone after unplugging

The keyboard forgets them. Keep the menu bar app running, it brings them back within about 30 seconds.

## Something else

Run `python3 main.py --debug` and [open an issue](https://github.com/szymonglowka/OpenMacOSRazer/issues) with the output.
Logs are in `~/Library/Logs`: `razer-battery-tray.log` and `open_razer_macos_control_app.log`.
