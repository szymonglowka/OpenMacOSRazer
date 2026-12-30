#!/usr/bin/env python3
"""Entry point of the settings window."""

import argparse
import logging
import os
import platform
import sys
from logging.handlers import RotatingFileHandler

APP_NAME = "Open Razer"
SHOW_SETTINGS = "com.forest.razer-battery-tray.show-settings"  # sent by the battery app
LOG_PATH = os.path.expanduser("~/Library/Logs/open_razer_macos_control_app.log")


def setup_logging(debug: bool):
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    handlers = [RotatingFileHandler(LOG_PATH, maxBytes=1024 * 1024, backupCount=2)]
    if debug:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO, handlers=handlers, force=True,
                        format="%(asctime)s - %(levelname)s - [%(filename)s:%(lineno)d] - %(message)s")


def list_devices() -> int:
    """Print what is connected, in a form that is useful in a bug report."""
    from open_razer.hardware import (VERIFIED_PIDS, control_interface, get_firmware_version,
                              scan_razer_devices, scan_unknown_devices)
    devices, unknown = scan_razer_devices(), scan_unknown_devices()
    for device in devices:
        iface = control_interface(device)
        print(f"{device['name']} [1532:{device['pid']:04X}] type={device['type']} "
              f"interface={iface['interface_number'] if iface else 'none'} "
              f"firmware={get_firmware_version(device) or 'no answer'} "
              f"{'verified' if device['pid'] in VERIFIED_PIDS else 'untested'}")
    for pid, name in unknown:
        print(f"{name} [1532:{pid:04X}] NOT SUPPORTED YET")
    if not devices and not unknown:
        print("No Razer devices found.")
    return 0


def bring_to_front():
    from AppKit import NSApplication
    app = NSApplication.sharedApplication()
    for window in app.windows():
        if window.isMiniaturized():
            window.deminiaturize_(None)
        if window.isVisible():
            window.orderFrontRegardless()
    app.activateIgnoringOtherApps_(True)


def show_in_dock():
    """The battery app has no Dock icon; its settings window needs one to get focus."""
    from AppKit import NSApplication, NSApplicationActivationPolicyRegular
    from Foundation import NSDistributedNotificationCenter
    NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyRegular)
    NSDistributedNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
        SHOW_SETTINGS, None, None, lambda _: bring_to_front())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Lighting and settings for Razer devices on macOS.")
    parser.add_argument("--debug", action="store_true", help="log every device message to the terminal")
    parser.add_argument("--list", action="store_true", help="list connected Razer devices and exit")
    args = parser.parse_args(argv)
    setup_logging(args.debug)
    logging.info("%s started (Python %s, macOS %s)", APP_NAME, platform.python_version(), platform.mac_ver()[0])
    try:
        if args.list:
            return list_devices()
        from PyQt6.QtGui import QIcon
        from PyQt6.QtWidgets import QApplication
        from open_razer.ui.window import MainWindow
    except ImportError as e:
        logging.critical("Missing dependency", exc_info=True)
        sys.exit(f"Missing dependency: {e}\nInstall it with: pip install -r requirements.txt")
    # PyQt aborts the process on an uncaught exception unless there is a hook
    sys.excepthook = lambda *exc: logging.critical("Unhandled error", exc_info=exc)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    if not getattr(sys, "frozen", False):  # the built app has its own icon
        app.setWindowIcon(QIcon(os.path.join(os.path.dirname(__file__), "..", "resources", "logo", "icon.png")))
    window = MainWindow()
    show_in_dock()
    window.show()
    bring_to_front()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
