"""Shows the new DPI on the screen when the DPI button of a mouse is pressed.

The mouse reports the change itself: 05 02, then the horizontal and the vertical
DPI. Every other report is dropped unread.
"""

import logging
import threading

from open_razer import hardware

logger = logging.getLogger(__name__)

REPORT = b"\x05\x02"
SHOWN_FOR = 1.2  # seconds


def parse(report, highest):
    """DPI in an input report, or None."""
    data = bytes(report)
    if len(data) < 6 or data[:2] != REPORT:
        return None
    dpi = int.from_bytes(data[2:4], "big")
    return dpi if 100 <= dpi <= highest else None


class Watcher:
    """Listens to the mice and calls `changed(dpi)` on a thread of its own."""

    def __init__(self, changed):
        self._changed, self._paths, self._lock = changed, set(), threading.Lock()
        self.enabled = True

    def watch(self, devices):
        """Listen to these mice; those already watched are left alone."""
        for device in devices:
            spec = device["spec"]
            if device["type"] != "mouse" or "dpi" not in spec:
                continue
            control = hardware.control_interface(device)
            for interface in device["interfaces"]:
                path = interface["path"]
                if control and path == control["path"]:  # movement and clicks
                    continue
                with self._lock:
                    if path in self._paths:
                        continue
                    self._paths.add(path)
                threading.Thread(target=self._listen, args=(path, spec["dpi"]["max"]), daemon=True).start()

    def _listen(self, path, highest):
        try:
            handle = hardware.open_listener(path)
            try:
                while self.enabled:
                    dpi = parse(handle.read(64, 1000), highest)
                    if dpi:
                        self._changed(dpi)
            finally:
                hardware.close_listener(handle)
        except Exception as e:  # unplugged, or no permission: watch() tries again
            logger.info("Not listening for DPI changes: %s", e)
        finally:
            with self._lock:
                self._paths.discard(path)


class Popup:
    """A small dark panel in the middle of the screen. Main thread only."""

    def __init__(self):
        self._panel = self._label = None
        self._shown = 0

    def _build(self):
        from AppKit import (NSBackingStoreBuffered, NSBorderlessWindowMask, NSColor, NSFont, NSNonactivatingPanelMask,
                            NSPanel, NSStatusWindowLevel, NSTextAlignmentCenter, NSTextField)
        size = (190, 74)
        panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            ((0, 0), size), NSBorderlessWindowMask | NSNonactivatingPanelMask, NSBackingStoreBuffered, False)
        panel.setLevel_(NSStatusWindowLevel)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(NSColor.clearColor())
        panel.setIgnoresMouseEvents_(True)
        panel.setHidesOnDeactivate_(False)
        panel.setReleasedWhenClosed_(False)
        panel.setCollectionBehavior_(1 << 0 | 1 << 8)  # on every desktop, also over full-screen apps
        view = panel.contentView()
        view.setWantsLayer_(True)
        view.layer().setCornerRadius_(16)
        view.layer().setBackgroundColor_(NSColor.colorWithSRGBRed_green_blue_alpha_(0.03, 0.03, 0.03, 0.92).CGColor())
        label = NSTextField.labelWithString_("")
        label.setFrame_(((0, 20), (size[0], 34)))
        label.setAlignment_(NSTextAlignmentCenter)
        label.setFont_(NSFont.monospacedDigitSystemFontOfSize_weight_(26, 0.4))
        label.setTextColor_(NSColor.colorWithSRGBRed_green_blue_alpha_(0.72, 1.0, 0.24, 1.0))
        view.addSubview_(label)
        self._panel, self._label = panel, label

    def show(self, dpi, later):
        from AppKit import NSScreen
        if self._panel is None:
            self._build()
        self._label.setStringValue_(f"{dpi} DPI")
        screen = NSScreen.mainScreen()
        if screen is None:
            return
        frame, size = screen.visibleFrame(), self._panel.frame().size
        self._panel.setFrameOrigin_((frame.origin.x + (frame.size.width - size.width) / 2,
                                     frame.origin.y + frame.size.height * 0.16))
        self._panel.orderFrontRegardless()
        self._shown += 1
        number = self._shown
        later(SHOWN_FOR, lambda: number == self._shown and self._panel.orderOut_(None))
