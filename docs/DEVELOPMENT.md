# Development

## Run from source

Use this on Intel Macs, or to work on the code. You need Python 3.10 or newer.

```bash
git clone https://github.com/szymonglowka/OpenMacOSRazer.git
cd OpenMacOSRazer
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Then start what you need:

| Command | What it does |
|---|---|
| `python3 razer_battery_tray.py` | Battery level in the menu bar |
| `python3 main.py` | Buttons, lighting, DPI and polling rate |
| `python3 main.py --list` | Lists connected Razer devices |

If macOS asks, allow **Input Monitoring** for your terminal in **System Settings > Privacy & Security**.
You do not need to remove Razer's drivers.

## Build the app

```bash
./scripts/build-release.sh
```

The app is in the `dist` folder. With a paid Apple Developer account you can also sign and notarize it; the script
explains the two settings it needs.

## How it works

```mermaid
flowchart LR
    A["Battery app<br>(rumps)"] --> C["hardware.py<br>device access"]
    B["Settings window<br>(PyQt6)"] --> C
    C --> D["protocol.py<br>90-byte reports"]
    C --> E["devices.py<br>284 definitions"]
    B --> H["onboard.py<br>buttons and macros"] --> C
    C --> F["hidapi"] --> G["Razer device"]
```

The apps talk to the device over USB with 90-byte HID feature reports. Every answer must carry a success status and a
correct checksum, or it is ignored. Devices are opened in shared mode, so other software can use them at the same time.

More details: [how buttons and macros are stored](BUTTONS.md), [signals](SIGNALS.md), [audit and roadmap](AUDIT.md).

## Tests

```bash
pip install -r requirements-dev.txt
pytest          # no Razer device needed
ruff check .
```

## Add devices

Device definitions are generated from OpenRazer, so new devices can be added by running one script:

```bash
python3 scripts/sync_openrazer.py path/to/openrazer
```

## Pictures

The moving keyboards in the README are drawn with the code that lights the real ones. After a change to
`keyboard_show.py`, draw them again:

```bash
python3 scripts/draw_docs.py
```
