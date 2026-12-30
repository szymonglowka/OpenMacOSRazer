"""The settings window: buttons, lighting, performance and battery of a device."""

import html
import logging
import os
import platform
import threading
from urllib.parse import urlencode

from PyQt6.QtCore import QEvent, QSettings, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QGuiApplication
from PyQt6.QtWidgets import (
    QButtonGroup, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPushButton, QSlider, QSpinBox, QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from open_razer import VERSION, actions, backup, claude_code, login, meetings, onboard, recipes
from open_razer import hardware as razer
from open_razer import history as razer_history
from open_razer import state as razer_state
from open_razer.settings import (
    DISPLAY_CHOICES, IDLE_CHOICES, KEY_BATTERY_CHOICES, POLL_CHOICES, THRESHOLD_CHOICES, Settings,
)
from open_razer.ui import theme
from open_razer.ui.assign import AssignPanel
from open_razer.ui.dialogs import AppProfilesDialog, KeyColorsDialog, RecipesDialog, RemapDialog
from open_razer.ui.drawings import drawing_for
from open_razer.ui.widgets import BatteryChart, Choice, ColorButton, DeviceBar, DeviceWorker, Rows, Switch, card, label

logger = logging.getLogger(__name__)

EFFECT_LABELS = {
    "static": "Static",
    "breathing": "Breathing",
    "breathing_dual": "Breathing (two colors)",
    "breathing_random": "Breathing (random colors)",
    "spectrum": "Spectrum cycling",
    "wave": "Wave",
    "reactive": "Reactive",
    "custom": "Per-key colors",
    "none": "Off",
}
ZONE_LABELS = {"all": "Whole device", "scroll": "Scroll wheel", "logo": "Logo",
               "left": "Left side", "right": "Right side", "backlight": "Backlight"}
COLOR_EFFECTS = {"static", "breathing", "breathing_dual", "reactive"}
SPEED_LABELS = {1: "Short", 2: "Medium", 3: "Long", 4: "Very long"}
ISSUES_URL = "https://github.com/szymonglowka/OpenMacOSRazer/issues"


def report_url(device, firmware) -> str:
    """A pre-filled GitHub form. Nothing is sent until the user submits it there."""
    line = f"{device['name']} [1532:{device['pid']:04X}] firmware={firmware or 'unknown'}"
    return f"{ISSUES_URL}/new?" + urlencode({
        "template": "device_report.yml", "title": f"Device report: {device['name']}", "device": line,
        "version": f"App {VERSION}, macOS {platform.mac_ver()[0]}"})


class MainWindow(QMainWindow):
    recipes_loaded = pyqtSignal(str, list, str)  # title, recipes, error
    calendar_answered = pyqtSignal(bool)
    TABS = {"buttons": "Buttons", "lighting": "Lighting", "performance": "Performance", "device": "Device",
            "app": "App"}

    def __init__(self, store=None):
        super().__init__()
        self.setWindowTitle("Open Razer")
        self.setMinimumSize(940, 660)
        self.resize(1120, 720)
        self.store = store if store is not None else QSettings("OpenMacOSRazer", "Settings")
        self.settings = Settings()
        self.worker = DeviceWorker(self)
        self.recipes_loaded.connect(self._choose_recipe)
        self.calendar_answered.connect(self._meetings_allowed)
        self._loading = False
        self._generation = 0  # changes sent to the device
        self._reads = 0       # state reads started
        self.functions = {}  # button -> function, for devices that store them
        self._build()
        self._show_settings()
        self._restyle()
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._restyle)
        self.brightness_timer = self._debounce(self._apply_brightness)
        self.dpi_timer = self._debounce(self._apply_dpi, 500)
        self.refresh_devices()

    def changeEvent(self, event):
        if event.type() == QEvent.Type.ActivationChange and hasattr(self, "login_switch"):
            self.settings.reload_if_changed()  # in the menu bar app
            self._show_settings()
        super().changeEvent(event)

    def _show_settings(self):
        self.idle_combo.setCurrentIndex(max(0, self.idle_combo.findData(self.settings.get("lights_off_idle"))))
        self.sleep_switch.setChecked(self.settings.get("lights_off_on_sleep"))
        for combo, value in ((self.key_battery_combo, self.settings.get("key_battery")),
                             (self.claude_combo, self.settings.get("claude_keys")),
                             (self.poll_every_combo, self.settings.get("poll_interval")),
                             (self.alert_combo, self.settings.alert_at()),
                             (self.display_combo, self.settings.get("display_mode"))):
            combo.setCurrentIndex(combo.findData(value))
        self.meetings_switch.setChecked(self.settings.get("meetings"))
        self.login_switch.setChecked(login.enabled())
        self.dpi_switch.setChecked(self.settings.get("dpi_popup"))
        self.update_switch.setChecked(self.settings.get("check_updates"))

    def _restyle(self):
        self.setStyleSheet(theme.style_sheet(theme.current()))

    def _debounce(self, slot, delay=150):
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(delay)
        timer.timeout.connect(slot)
        return timer

    # --- Layout ---
    def _build(self):
        central = QWidget()
        central.setObjectName("page")
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 18, 24, 12)
        layout.setSpacing(12)
        layout.addLayout(self._build_header())

        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setOpenExternalLinks(True)
        self.pages.addWidget(self.empty)

        main = QWidget()
        column = QVBoxLayout(main)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(16)
        column.addLayout(self._build_tabs())
        self.stack = QStackedWidget()
        column.addWidget(self.stack, 1)
        for page in (self._build_buttons(), self._build_lighting(), self._build_performance(), self._build_device(),
                     self._build_app()):
            self.stack.addWidget(page)
        self.pages.addWidget(main)

        self.status = label("", "ok", wrap=True)
        self.status.setMinimumHeight(20)
        layout.addWidget(self.status)

    def _build_header(self):
        row = QHBoxLayout()
        self.device_combo = DeviceBar()
        self.device_combo.activated.connect(lambda _: self._show_device())
        self.battery = label("", "heading")
        self.profile_button = QToolButton()
        self.profile_button.setText("Profiles")
        self.profile_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.profile_menu = QMenu(self.profile_button)
        self.profile_button.setMenu(self.profile_menu)
        self.btn_refresh = QPushButton("Refresh")
        self.btn_refresh.setShortcut("Ctrl+R")
        self.btn_refresh.clicked.connect(self.refresh_devices)
        row.addWidget(self.device_combo)
        row.addStretch()
        row.addWidget(self.battery)
        row.addSpacing(12)
        row.addWidget(self.profile_button)
        row.addWidget(self.btn_refresh)
        return row

    def _build_tabs(self):
        row = QHBoxLayout()
        row.addStretch()
        self.tabs = {}
        group = QButtonGroup(self)
        for index, (name, text) in enumerate(self.TABS.items()):
            button = QPushButton(text)
            button.setObjectName("tab")
            button.setCheckable(True)
            group.addButton(button, index)
            button.clicked.connect(lambda _, n=name: self.show_tab(n))
            row.addWidget(button)
            self.tabs[name] = button
        row.addStretch()
        return row

    def show_tab(self, name):
        self.tabs[name].setChecked(True)
        self.stack.setCurrentIndex(list(self.TABS).index(name))
        self.store.setValue("last_tab", name)

    @staticmethod
    def _page(side_width):
        """A page with a picture on the left and a card on the right. -> (page, picture layout, card layout)"""
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(20)
        picture = QVBoxLayout()
        row.addLayout(picture, 1)
        frame, side = card()
        frame.setFixedWidth(side_width)
        row.addWidget(frame)
        return page, picture, side

    def _build_buttons(self):
        page, picture, side = self._page(290)
        self.layer_bar = QWidget()
        bar = QHBoxLayout(self.layer_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addStretch()
        layers = QButtonGroup(self)
        self.layer_buttons = {}
        for shift in (0, onboard.SHIFT):
            button = QPushButton("Pressed alone")
            button.setObjectName("chip")
            button.setCheckable(True)
            button.setChecked(not shift)
            button.clicked.connect(lambda _, s=shift: self._show_layer(s))
            layers.addButton(button)
            bar.addWidget(button)
            self.layer_buttons[shift] = button
        bar.addStretch()
        picture.addWidget(self.layer_bar)
        self.layer_hint = label("No button turns Hypershift on. Give one the mouse action “Hypershift while held”.",
                                "muted")
        self.layer_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        picture.addWidget(self.layer_hint)
        self.buttons_picture = QVBoxLayout()
        picture.addLayout(self.buttons_picture, 1)
        self.assign = AssignPanel()
        self.assign.save.connect(self._change_buttons)
        self.assign.want_macro.connect(self._load_macro)
        side.addWidget(self.assign, 1)
        self.remap_box = QWidget()
        box = QVBoxLayout(self.remap_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(12)
        box.addWidget(label("Remap keys", "heading"))
        box.addWidget(label("macOS changes the keys of this keyboard. Storing functions in the keyboard itself was "
                            "not tested on this model yet.", "muted", wrap=True))
        self.btn_remap = QPushButton("Remap keys…")
        self.btn_remap.setObjectName("primary")
        self.btn_remap.clicked.connect(self._edit_key_mapping)
        box.addWidget(self.btn_remap)
        box.addStretch()
        side.addWidget(self.remap_box)
        return page

    def _build_lighting(self):
        page, self.lighting_picture, side = self._page(350)
        side.addWidget(label("Lighting", "heading"))
        self.lighting_rows = rows = Rows()
        side.addWidget(rows)

        self.zone_combo = Choice()
        self.zone_combo.activated.connect(lambda _: self._load_state())
        rows.add("Zone", self.zone_combo)
        self.effect_combo = Choice()
        self.effect_combo.activated.connect(lambda _: self._effect_changed())
        rows.add("Effect", self.effect_combo)
        self.color_button = ColorButton("Color", (0, 255, 0))
        self.color2_button = ColorButton("Second color", (0, 0, 255))
        self.color_button.changed.connect(self._apply_effect)
        self.color2_button.changed.connect(self._apply_effect)
        rows.add("Color", self.color_button)
        rows.add("Second color", self.color2_button)
        self.btn_keys = QPushButton("Edit key colors…")
        self.btn_keys.clicked.connect(self._edit_key_colors)
        rows.add("Keys", self.btn_keys)
        self.speed_combo = Choice()
        for value, text in SPEED_LABELS.items():
            self.speed_combo.addItem(text, value)
        self.speed_combo.activated.connect(lambda _: self._apply_effect())
        rows.add("Fade time", self.speed_combo)
        self.reverse = Switch("Reverse direction")
        self.reverse.clicked.connect(lambda _: self._apply_effect())
        rows.add("Reverse direction", self.reverse)

        self.brightness_row = QWidget()
        row = QHBoxLayout(self.brightness_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.brightness = QSlider(Qt.Orientation.Horizontal)
        self.brightness.setRange(0, 100)
        self.brightness.setAccessibleName("Brightness")
        self.brightness_label = QLabel("100%")
        self.brightness_label.setMinimumWidth(40)
        self.brightness.valueChanged.connect(self._brightness_changed)
        row.addWidget(self.brightness, 1)
        row.addWidget(self.brightness_label)
        rows.add("Brightness", self.brightness_row, stretch=True)

        line = QWidget()
        line.setObjectName("divider")
        line.setFixedHeight(1)
        side.addWidget(line)
        side.addWidget(label("Turn lights off", "heading"))
        automatic = Rows()
        self.idle_combo = Choice()
        for minutes, text in IDLE_CHOICES.items():
            self.idle_combo.addItem(text, minutes)
        self.idle_combo.activated.connect(lambda _: self._change_setting(
            "lights_off_idle", self.idle_combo.currentData()))
        automatic.add("When you are away for", self.idle_combo)
        self.sleep_switch = Switch("While the Mac sleeps")
        self.sleep_switch.clicked.connect(lambda on: self._change_setting("lights_off_on_sleep", on))
        automatic.add("While the Mac sleeps", self.sleep_switch)
        side.addWidget(automatic)
        side.addWidget(label("For all devices. The menu bar app does this, so keep it running.", "muted", wrap=True))
        side.addStretch()
        return page

    def _build_performance(self):
        page = QWidget()
        outer = QHBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        frame, column = card(margins=24, spacing=16)
        frame.setMaximumWidth(620)
        outer.addStretch()
        box = QVBoxLayout()
        box.addWidget(frame)
        box.addStretch()
        outer.addLayout(box, 10)
        outer.addStretch()
        self.dpi_box = QWidget()
        dpi = QVBoxLayout(self.dpi_box)
        dpi.setContentsMargins(0, 0, 0, 0)
        dpi.setSpacing(16)
        dpi.addWidget(label("Sensitivity", "heading"))
        self.dpi_slider = QSlider(Qt.Orientation.Horizontal)
        self.dpi_slider.setAccessibleName("Sensitivity (DPI)")
        self.dpi_slider.setSingleStep(1)
        self.dpi_slider.setPageStep(4)
        self.dpi_slider.valueChanged.connect(lambda v: self._loading or self.dpi_spin.setValue(v * 100))
        dpi.addWidget(self.dpi_slider)
        self.performance_rows = rows = Rows()
        self.dpi_spin = QSpinBox()
        self.dpi_spin.setSingleStep(100)
        self.dpi_spin.setKeyboardTracking(False)
        self.dpi_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.dpi_spin.setMinimumWidth(90)
        self.dpi_spin.valueChanged.connect(self._dpi_changed)
        rows.add("DPI", self.dpi_spin)
        self.stages_edit = QLineEdit()
        self.stages_edit.setMinimumWidth(260)
        self.stages_edit.setToolTip("The values the DPI buttons of the mouse switch between: up to 5, "
                                    "separated by commas")
        self.stages_edit.editingFinished.connect(self._apply_stages)
        rows.add("Steps of the DPI button", self.stages_edit)
        dpi.addWidget(rows)
        column.addWidget(self.dpi_box)
        self.poll_box = QWidget()
        poll = QVBoxLayout(self.poll_box)
        poll.setContentsMargins(0, 0, 0, 0)
        poll.setSpacing(16)
        poll.addWidget(label("Response", "heading"))
        poll_rows = Rows()
        self.poll_combo = Choice()
        self.poll_combo.activated.connect(lambda _: self._apply_poll_rate())
        poll_rows.add("Polling rate", self.poll_combo)
        poll.addWidget(poll_rows)
        poll.addWidget(label("How often the device reports to the Mac. Higher feels faster and uses more battery.",
                             "muted", wrap=True))
        column.addWidget(self.poll_box)
        return page

    def _build_device(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        frame, column = card(margins=24)
        self.big_battery = label("", "big")
        self.info = label("", wrap=True)
        self.info.setOpenExternalLinks(True)
        self.chart = BatteryChart()
        column.addWidget(self.big_battery)
        column.addWidget(self.info)
        column.addWidget(self.chart, 1)
        column.addStretch()  # keeps the text at the top while there is no chart
        outer.addWidget(frame)
        return page

    @staticmethod
    def _choice(choices, chosen):
        combo = Choice()
        for value, text in choices.items():
            combo.addItem(text, value)
        combo.activated.connect(lambda _: chosen(combo.currentData()))
        return combo

    def _switch(self, text, key):
        switch = Switch(text)
        switch.clicked.connect(lambda on: self._change_setting(key, on))
        return switch

    def _build_app(self):
        """Settings that belong to no device, the same as in the menu bar app."""
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(20)
        row = QHBoxLayout()
        row.setSpacing(20)
        frame, column = card(margins=24)
        column.addWidget(label("On the keyboard", "heading"))
        rows = Rows()
        self.claude_combo = self._choice(claude_code.CHOICES, self._change_claude)
        rows.add("Claude Code", self.claude_combo)
        self.key_battery_combo = self._choice(KEY_BATTERY_CHOICES, lambda v: self._change_setting("key_battery", v))
        rows.add("Mouse battery", self.key_battery_combo)
        self.meetings_switch = Switch("Count down to meetings")
        self.meetings_switch.clicked.connect(self._change_meetings)
        rows.add("Count down to meetings", self.meetings_switch)
        column.addWidget(rows)
        column.addWidget(label("For keyboards with a light for each key. When Claude asks for permission, the keyboard "
                               "blinks red. On a BlackWidow V4 Pro, M1 says yes and M2 says no.", "muted", wrap=True))
        column.addStretch()
        row.addWidget(frame, 1)

        frame, column = card(margins=24)
        column.addWidget(label("Menu bar and alerts", "heading"))
        rows = Rows()
        self.display_combo = self._choice(DISPLAY_CHOICES, lambda v: self._change_setting("display_mode", v))
        rows.add("Menu bar shows", self.display_combo)
        self.poll_every_combo = self._choice(POLL_CHOICES, lambda v: self._change_setting("poll_interval", v))
        rows.add("Check the battery every", self.poll_every_combo)
        self.alert_combo = self._choice(THRESHOLD_CHOICES, self._change_alert)
        rows.add("Low battery alert", self.alert_combo)
        self.dpi_switch = self._switch("Show a new DPI on the screen", "dpi_popup")
        rows.add("Show a new DPI on the screen", self.dpi_switch)
        self.login_switch = Switch("Start when you log in")
        self.login_switch.clicked.connect(self._change_login)
        rows.add("Start when you log in", self.login_switch)
        self.update_switch = self._switch("Look for new versions every day", "check_updates")
        self.update_switch.setToolTip("Asks GitHub once a day.")
        rows.add("Look for new versions every day", self.update_switch)
        column.addWidget(rows)
        column.addStretch()
        row.addWidget(frame, 1)
        outer.addLayout(row)

        frame, column = card(margins=24)
        column.addWidget(label("Backup", "heading"))
        column.addWidget(label("One file with your settings, profiles, colors and macros, and with the buttons of the "
                               "connected devices.", "muted", wrap=True))
        buttons = QHBoxLayout()
        self.btn_backup, self.btn_restore = QPushButton("Save backup…"), QPushButton("Restore…")
        self.btn_backup.clicked.connect(self._save_backup)
        self.btn_restore.clicked.connect(self._restore_backup)
        buttons.addWidget(self.btn_backup)
        buttons.addWidget(self.btn_restore)
        buttons.addStretch()
        column.addLayout(buttons)
        outer.addWidget(frame)
        outer.addStretch()
        return page

    # --- Devices ---
    def refresh_devices(self):
        previous = self.get_selected_device()
        self.device_combo.clear()
        devices = razer.scan_razer_devices()
        for device in devices:
            self.device_combo.addItem(device["name"], device)
        self._show_profiles()
        if not devices:
            self._show_empty()
            return
        wanted = previous["pid"] if previous else self.store.value("last_pid", 0, type=int)
        for i, device in enumerate(devices):
            if device["pid"] == wanted:
                self.device_combo.setCurrentIndex(i)
        self._show_device()

    def _show_empty(self):
        unknown = razer.scan_unknown_devices()
        if unknown:
            found = "<br>".join(f"{html.escape(name)} (1532:{pid:04X})" for pid, name in unknown)
            text = (f"<b>This Razer device is not supported yet</b><br>{found}<br><br>"
                    f'<a href="{ISSUES_URL}">Open an issue</a> with the line above.')
        else:
            text = "<b>No Razer device found</b><br>Connect one and press Refresh."
        self.empty.setText(text)
        self.battery.clear()
        self.status.clear()
        self._reads += 1  # an answer still on its way belongs to a device that is gone
        self._flush()
        self.pages.setCurrentIndex(0)

    def get_selected_device(self):
        index = self.device_combo.currentIndex()
        return self.device_combo.itemData(index) if index >= 0 else None

    def _show_device(self):
        self._flush()
        device = self.get_selected_device()
        spec = device["spec"]
        self.store.setValue("last_pid", device["pid"])
        zones = spec.get("zones", {})
        self.zone_combo.clear()
        for zone in zones:
            self.zone_combo.addItem(ZONE_LABELS[zone], zone)
        self.lighting_rows.show_row(self.zone_combo, len(zones) > 1)

        self._loading = True
        dpi, poll = spec.get("dpi"), spec.get("poll")
        if dpi:
            self.dpi_spin.setRange(100, dpi["max"])
            self.dpi_slider.setRange(1, dpi["max"] // 100)
        self.poll_combo.clear()
        for rate in (poll or {}).get("rates", []):
            self.poll_combo.addItem(f"{rate} Hz", rate)
        self._loading = False
        self.dpi_box.setVisible(bool(dpi))
        self.poll_box.setVisible(bool(poll))
        self.performance_rows.show_row(self.stages_edit, "stages" in spec)
        self.stages_edit.clear()
        self.active_stage, self.stages = 1, []
        self.chart.set_points(razer_history.load(device["pid"]))

        stored = onboard.layout(device) is not None
        remap = spec["type"] in ("keyboard", "keypad") and not stored
        available = {"buttons": stored or remap, "lighting": bool(zones), "performance": bool(dpi or poll),
                     "device": True, "app": True}
        for name, visible in available.items():
            self.tabs[name].setVisible(visible)
        if any([stored, remap, zones, dpi, poll, razer.has_battery(device)]):
            self.pages.setCurrentIndex(1)
        else:
            self.empty.setText("<b>Nothing to configure</b><br>This device is recognized, "
                               "but it uses a protocol this app does not speak yet.")
            self.pages.setCurrentIndex(0)
        wanted = self.store.value("last_tab", "buttons")
        self.show_tab(wanted if available.get(wanted) else next(n for n, visible in available.items() if visible))
        self.buttons_drawing = self._put_drawing(self.buttons_picture, device)
        self.lighting_drawing = self._put_drawing(self.lighting_picture, device)
        self.lighting_drawing.interactive = False
        self.assign.setVisible(stored)
        self.remap_box.setVisible(remap)
        self.functions, self.shift = {}, 0
        self.layer_bar.setVisible(stored)
        self.layer_hint.hide()
        self.layer_buttons[0].setChecked(True)
        if stored:
            self.layer_buttons[onboard.SHIFT].setText(onboard.layout(device)["shift_name"])
            self.assign.set_device(device)
            self.buttons_drawing.selected.connect(self._select_button)
        self._load_state()
        if stored:
            self._load_buttons()

    @staticmethod
    def _put_drawing(layout, device):
        while layout.count():
            old = layout.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        drawing = drawing_for(device)
        layout.addWidget(drawing)
        return drawing

    # --- Buttons ---
    def _load_buttons(self, buttons=None, message=""):
        """Read what the buttons do now, a few at a time: a whole keyboard takes seconds,
        and other changes must not wait for it."""
        device = self.get_selected_device()
        if buttons is None:
            known = onboard.buttons(device)
            buttons = known + [button | onboard.SHIFT for button in known]
        now, later = buttons[:16], buttons[16:]

        def loaded(functions, error):
            if device is not self.get_selected_device():
                return
            if error:
                self._set_status(error, True)
                return
            self.functions.update(functions)
            self._show_functions()
            if functions.get(self.assign.button, self.assign.current) != self.assign.current \
                    or message and self.assign.button in functions:
                self.assign.show_button(self.assign.button, functions[self.assign.button])
            if later:
                self._load_buttons(later, message)
            elif message:
                self._set_status(message)

        self.worker.submit(lambda: onboard.read_many(device, now), loaded, read=True)

    def _show_functions(self):
        device = self.get_selected_device()
        self.buttons_drawing.set_functions(device, self.functions, actions.texts(device, self.functions), self.shift)
        self.layer_hint.setVisible(bool(self.shift) and device["type"] == "mouse" and onboard.hypershift() not in
                                   [f for b, f in self.functions.items() if not b & onboard.SHIFT])

    def _show_layer(self, shift):
        self.shift = shift
        self._show_functions()
        if self.buttons_drawing.current is not None:
            self._select_button(self.buttons_drawing.current)

    def _select_button(self, button):
        button |= self.shift
        if button in self.functions:
            self.assign.show_button(button, self.functions[button])

    def _change_buttons(self, job, message, buttons):
        device = self.get_selected_device()

        def done(_, error):
            if error:
                self._set_status(error, True)
            elif device is self.get_selected_device():
                self._load_buttons(buttons, message)

        self._set_status("Saving in the device…")
        self.worker.submit(lambda: job(device), done)

    def _load_macro(self, button, function):
        device = self.get_selected_device()

        def loaded(steps, error):
            if device is self.get_selected_device() and self.assign.button == button:
                self.assign.macro.show_stored(steps or [])
                if error:
                    self._set_status(error, True)

        self.worker.submit(lambda: onboard.read_macro(device, function), loaded, read=True)

    def _change_setting(self, key, value):
        self.settings.set(key, value)
        self._set_status("Saved. The menu bar app uses it right away.")

    def _change_alert(self, level):
        self.settings.set_alert_at(level)
        self._set_status("Saved. The menu bar app uses it right away.")

    def _change_claude(self, value):
        try:
            claude_code.choose(self.settings, value)
        except razer.RazerError as e:
            self._show_settings()
            self._set_status(str(e), True)
            return
        self._set_status("Claude Code is disconnected." if value == "off" else
                         "Claude Code is connected. Sessions that are already open may need a restart.")

    def _change_meetings(self, on):
        if on:
            meetings.ask(self.calendar_answered.emit)  # macOS may ask the user first
        else:
            self._change_setting("meetings", False)

    def _meetings_allowed(self, granted):
        if granted:
            self._change_setting("meetings", True)
        else:
            self._set_status("No access to your calendars. Allow it in System Settings > Privacy & Security.", True)
        self._show_settings()

    def _change_login(self, on):
        try:
            login.set_enabled(on)
        except OSError as e:
            self._show_settings()
            self._set_status(f"This cannot be changed: {e.strerror}", True)
            return
        self._set_status("Saved.")

    def _load_state(self, message=""):
        """Fill the controls with what the device reports, then show `message`."""
        device = self.get_selected_device()
        if device is None:  # unplugged in the meantime
            return
        self._flush()
        zone = self.zone_combo.currentData()
        effects = device["spec"].get("zones", {}).get(zone, {})
        self.effect_combo.clear()
        for effect, text in EFFECT_LABELS.items():
            if effect in effects.get("effects", {}) or effect == "custom" and "frame" in device["spec"]:
                self.effect_combo.addItem(text, effect)
        self.lighting_rows.show_row(self.effect_combo, self.effect_combo.count() > 0)
        self.lighting_rows.show_row(self.brightness_row, "brightness" in effects)
        self._restore_effect(razer_state.saved_effect(device["pid"], zone))
        self._show_info(device, {})
        self._set_status("Reading settings…")
        self._reads += 1
        number = self._reads

        def read():
            generation = self._generation

            def loaded(state, error):
                if number != self._reads:  # the user moved on
                    return
                if not error and (generation != self._generation or self._pending()):
                    read()  # changed in the meantime, the answer is already old
                    return
                self._state_loaded(device, state, error)
                if message and not error:
                    self._set_status(message)

            self.worker.submit(lambda: razer.read_state(device, zone), loaded, read=True)

        read()

    def _state_loaded(self, device, state, error):
        if error:
            self._set_status(error, error=True)
            return
        self._loading = True
        if state["dpi"]:
            self._show_dpi(state["dpi"][0])
        if state["stages"]:
            self._show_stages(*state["stages"])
        if state["poll_rate"]:
            self.poll_combo.setCurrentIndex(self.poll_combo.findData(state["poll_rate"]))
        if state["brightness"] is not None:
            self.brightness.setValue(state["brightness"])
        self._loading = False
        saved = razer_state.saved_effect(device["pid"], self.zone_combo.currentData())
        if state["effect"] and not (saved and state["effect"].get("effect") == "custom"):  # see current_effect()
            self._restore_effect(state["effect"])
        self._show_info(device, state)
        self._set_status("")
        self._wait_for_app_profile()

    def _wait_for_app_profile(self, tries=8):
        """This window has just replaced a game with its own profile: show the normal settings once they are back."""
        if not razer_state.is_switched():
            return
        if not tries:  # the menu bar app is not running
            devices = self._devices()
            self.worker.submit(lambda: razer_state.end_app_profile(devices), lambda *_: self._load_state())
            return

        def look():
            if razer_state.is_switched():
                self._wait_for_app_profile(tries - 1)
            elif self.isVisible():
                self._load_state()
        QTimer.singleShot(500, look)

    def _show_info(self, device, state):
        parts = []
        level = state.get("battery")
        self.battery.setText("" if level is None else f"Battery {level}%")
        self.big_battery.setText("" if level is None else f"{level}%")
        self.big_battery.setVisible(level is not None)
        if level is not None:
            left = razer_history.describe(razer_history.seconds_left(razer_history.load(device["pid"])))
            if state["charging"] or left:
                parts.append("Charging" if state["charging"] else left[0].upper() + left[1:])
        if state.get("firmware"):
            parts.append(f"Firmware {state['firmware']}")
        if device["pid"] not in razer.VERIFIED_PIDS:
            url = html.escape(report_url(device, state.get("firmware")))
            parts.append(f'Not yet tested on real hardware. <a href="{url}">Tell us how it works</a>')
        self.info.setText("  ·  ".join(parts))

    # --- Effects ---
    def _effect_changed(self):
        self._update_effect_rows()
        self._apply_effect()

    def _update_effect_rows(self):
        effect = self.effect_combo.currentData()
        for field, visible in ((self.color_button, effect in COLOR_EFFECTS),
                               (self.btn_keys, effect == "custom"),
                               (self.color2_button, effect == "breathing_dual"),
                               (self.speed_combo, effect == "reactive"),
                               (self.reverse, effect == "wave")):
            self.lighting_rows.show_row(field, visible)
        self.lighting_drawing.set_glow(self.color_button.color() if effect in COLOR_EFFECTS else None,
                                       rainbow=effect not in COLOR_EFFECTS | {None, "none"})

    def _restore_effect(self, state):
        index = self.effect_combo.findData(state.get("effect"))
        if index >= 0:
            self.effect_combo.setCurrentIndex(index)
        if "color" in state:
            self.color_button.set_color(state["color"])
        if "color2" in state:
            self.color2_button.set_color(state["color2"])
        if "speed" in state:
            self.speed_combo.setCurrentIndex(self.speed_combo.findData(state["speed"]))
        if "reverse" in state:
            self.reverse.setChecked(bool(state["reverse"]))
        self._update_effect_rows()

    def _apply_effect(self):
        device, zone = self.get_selected_device(), self.zone_combo.currentData()
        effect = self.effect_combo.currentData()
        if not device or not effect:
            return
        if effect == "custom":
            self._apply_key_colors(device, razer_state.key_colors(device["pid"]) or self._plain_colors(device))
            return
        args = {"color": self.color_button.color(), "color2": self.color2_button.color(),
                "speed": self.speed_combo.currentData(), "reverse": self.reverse.isChecked()}
        razer_state.remember_effect(device["pid"], zone, {"effect": effect, **args})
        self._apply(lambda: razer.set_effect(device, zone, effect, **args),
                    f"{EFFECT_LABELS[effect]} applied")

    def _plain_colors(self, device):
        frame = device["spec"]["frame"]
        return {(r, c): self.color_button.color() for r in range(frame["rows"]) for c in range(frame["cols"])}

    def _apply_key_colors(self, device, colors):
        pid = device["pid"]
        razer_state.remember_key_colors(pid, colors)
        razer_state.remember_effect(pid, "all", {"effect": "custom"})
        self._apply(lambda: razer.set_key_colors(device, colors), "Key colors applied")

    def _edit_key_colors(self):
        device = self.get_selected_device()
        colors = razer_state.key_colors(device["pid"]) or self._plain_colors(device)
        dialog = KeyColorsDialog(self, device, colors, ColorButton("Color", self.color_button.color()))
        timer = self._debounce(lambda: self._apply_key_colors(device, dict(dialog.grid.colors)))
        dialog.grid.painted.connect(timer.start)
        dialog.exec()
        if timer.isActive():
            timer.stop()
            self._apply_key_colors(device, dict(dialog.grid.colors))
        timer.deleteLater()

    def _edit_key_mapping(self):
        device = self.get_selected_device()
        dialog = RemapDialog(self, device, razer_state.key_mapping(device["pid"]))
        if dialog.exec():
            mapping = dialog.mapping()
            self._apply(lambda: razer_state.set_key_mapping(device["pid"], mapping),
                        "Key mapping applied" if mapping else "Key mapping removed")

    # --- Profiles ---
    def _show_profiles(self):
        """Rebuild the menu; it is short, and it never gets out of sync."""
        names, connected = razer_state.profile_names(), self.device_combo.count() > 0
        self.profile_menu.clear()
        for name in names:
            self.profile_menu.addAction(name.replace("&", "&&"), lambda n=name: self._apply_profile(n))
        if names:
            self.profile_menu.addSeparator()
        self.profile_menu.addAction("Save current settings…", self._save_profile).setEnabled(connected)
        self.profile_menu.addAction("Create from a description…", self._describe_profile).setEnabled(connected)
        self.profile_menu.addAction("Gallery…", self._open_gallery).setEnabled(connected)
        self.profile_menu.addAction("Share current settings…", self._share_profile).setEnabled(connected)
        self.profile_menu.addSeparator()
        self.profile_menu.addAction("Use in apps…", self._edit_app_profiles)
        if names:
            delete = self.profile_menu.addMenu("Delete")
            for name in names:
                delete.addAction(name.replace("&", "&&"), lambda n=name: self._delete_profile(n))

    def _devices(self):
        return [self.device_combo.itemData(i) for i in range(self.device_combo.count())]

    def _apply_profile(self, name):
        devices = self._devices()

        def done(_, error):
            if error or not devices:
                self._set_status(error or "Connect a device first.", True)
            else:
                self._load_state(f"Profile “{name}” applied")

        self.worker.submit(lambda: razer_state.apply_profile(name, devices), done)

    def _save_profile(self):
        name, ok = QInputDialog.getText(self, "Save profile", "Saves the current settings of all connected devices.\n"
                                        "Use an existing name to replace that profile.")
        name = name.strip()
        if not ok or not name:
            return
        devices = self._devices()

        def done(_, error):
            self._show_profiles()
            self._set_status(error or f"Profile “{name}” saved", bool(error))

        self._set_status("Saving profile…")
        self.worker.submit(lambda: razer_state.save_profile(name, devices), done)

    def _edit_app_profiles(self):
        dialog = AppProfilesDialog(self, razer_state.app_rules(), razer_state.profile_names())
        if dialog.exec():
            razer_state.set_app_rules(dialog.rules())
            self._set_status("Saved. Keep the menu bar app running: it switches the profiles.")

    # --- Recipes ---
    def _describe_profile(self):
        wish, ok = QInputDialog.getMultiLineText(
            self, "Create a profile", "What should it be like? For example: a calm profile for writing, warm light, "
            "copy and paste on the side buttons.\nYour text goes to Claude, with your own account.")
        if ok and wish.strip():
            devices = self._devices()
            if recipes.claude_app():
                self._ask_claude_app(wish.strip(), devices)
                return
            self._set_status("Claude is working on it…")
            self._in_thread(lambda: [recipes.ask_claude(wish.strip(), devices)], "Your profile")

    def _ask_claude_app(self, wish, devices):
        try:
            QDesktopServices.openUrl(QUrl(recipes.claude_url(wish, devices)))
        except razer.RazerError as e:
            self._set_status(str(e), True)
            return
        box = QMessageBox(self)
        box.setWindowTitle("Create a profile")
        box.setText("The Claude app opens with everything filled in.")
        box.setInformativeText("1. Send the message there.\n2. Copy the answer.\n"
                               "3. Come back and click Use copied answer.")
        use = box.addButton("Use copied answer", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is use:
            self._use_answer(QGuiApplication.clipboard().text())

    def _use_answer(self, text):
        try:
            found, error = [recipes.from_answer(text)], ""
        except razer.RazerError as e:
            found, error = [], str(e)
        self._choose_recipe("Your profile", found, error)

    def _open_gallery(self):
        self._set_status("Loading the gallery from GitHub…")
        self._in_thread(recipes.load_gallery, "Gallery")

    def _in_thread(self, load, title):
        """Wait for the network without holding up the devices."""
        def work():
            try:
                found, error = load(), ""
            except razer.RazerError as e:
                found, error = [], str(e)
            self.recipes_loaded.emit(title, found, error)
        threading.Thread(target=work, daemon=True).start()

    def _choose_recipe(self, title, found, error):
        if not self.isVisible():  # closed in the meantime
            return
        self._set_status(error or ("" if found else "Nothing found."), bool(error))
        if not found:
            return
        dialog = RecipesDialog(self, title, found)
        if not dialog.exec():
            return
        recipe, devices, names = dialog.recipe(), self._devices(), razer_state.profile_names()
        name = next(n for n in [recipe["name"], *(f"{recipe['name']} {i}" for i in range(2, 1000))] if n not in names)

        def done(_, error):
            self._show_profiles()
            self._set_status(error or f"Saved. Choose “{name}” in Profiles to use it.", bool(error))
        self.worker.submit(lambda: razer_state.add_profile(name, recipes.to_profile(recipe, devices)), done)

    def _share_profile(self):
        name, ok = QInputDialog.getText(
            self, "Share current settings", "Name of the profile. Next, GitHub opens with a filled-in form that you "
            "can check before sending.\nMacros and actions on this Mac are not included.")
        if not ok or not name.strip():
            return
        devices = self._devices()

        def done(url, error):
            if error:
                self._set_status(error, True)
            else:
                QDesktopServices.openUrl(QUrl(url))
                self._set_status("Check the form in your browser and send it there.")
        self.worker.submit(lambda: recipes.share_url(recipes.from_devices(name.strip()[:60], "", devices)), done)

    # --- Backup ---
    def _save_backup(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save backup", os.path.expanduser("~/Documents/Open Razer.json"),
                                              "Backup (*.json)")
        if not path:
            return
        devices = self._devices()

        def work():
            backup.write_file(path, backup.create(devices))

        self._set_status("Reading the devices…")
        self.worker.submit(work, lambda _, error: self._set_status(error or "Backup saved", bool(error)))

    def _restore_backup(self):
        path, _ = QFileDialog.getOpenFileName(self, "Restore a backup", os.path.expanduser("~/Documents"),
                                              "Backup (*.json)")
        if not path:
            return
        try:
            data = backup.parse(backup.read_file(path))
        except razer.RazerError as e:
            self._set_status(str(e), True)
            return
        answer = QMessageBox.question(self, "Restore a backup", "Replace your settings, profiles, colors and macros, "
                                      "and the buttons of the connected devices, with the ones in this file?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        devices = self._devices()

        def done(names, error):
            self.settings.load()
            self._show_settings()
            self.refresh_devices()
            self._set_status(error or f"Restored: settings{''.join(', ' + name for name in names)}", bool(error))

        self._set_status("Restoring…")
        self.worker.submit(lambda: backup.restore(data, devices), done)

    def _delete_profile(self, name):
        answer = QMessageBox.question(self, "Delete profile", f"Delete the profile “{name}”?")
        if answer == QMessageBox.StandardButton.Yes:
            razer_state.delete_profile(name)
            self._show_profiles()
            self._set_status(f"Profile “{name}” deleted")

    # --- Brightness, DPI, polling rate ---
    def _brightness_changed(self, value):
        self.brightness_label.setText(f"{value}%")
        if not self._loading:
            self._brightness_target = self.get_selected_device(), self.zone_combo.currentData(), value
            self.brightness_timer.start()

    def _apply_brightness(self):
        device, zone, value = self._brightness_target
        if device:
            self._apply(lambda: razer_state.set_brightness(device, zone, value), f"Brightness set to {value}%")

    def _show_dpi(self, value):
        self.dpi_spin.setValue(value)
        self.dpi_slider.setValue(value // 100)

    def _dpi_changed(self, value):
        if not self._loading:
            self._loading = True  # the slider must not send the rounded value back
            self.dpi_slider.setValue(value // 100)
            self._loading = False
            self._dpi_target = self.get_selected_device(), value
            self.dpi_timer.start()

    def _apply_dpi(self):
        device, value = self._dpi_target
        if device:
            self._apply(lambda: razer.set_dpi(device, value), f"DPI set to {value}")

    def _show_stages(self, active, stages):
        self.active_stage, self.stages = active, [tuple(s) for s in stages]
        self.stages_edit.setText(", ".join(str(x) if x == y else f"{x}x{y}" for x, y in self.stages))

    def _apply_stages(self):
        device = self.get_selected_device()
        try:
            values = [[int(v) for v in part.lower().split("x")] for part in self.stages_edit.text().split(",")]
            stages = [(v[0], v[-1]) for v in values if len(v) <= 2]
            if len(stages) != len(values):
                raise ValueError
        except ValueError:
            self._set_status("Enter DPI steps as numbers separated by commas, for example 800, 1600, 3200.", True)
            return
        if stages == self.stages:
            return
        active = min(self.active_stage, len(stages))

        def work():
            razer.set_dpi_stages(device, active, stages)
            return razer.get_dpi(device)

        def done(dpi, error):
            if not error:
                self.stages = stages
                self._loading = True
                if dpi:
                    self._show_dpi(dpi[0])
                self._loading = False
            self._set_status(error or "DPI steps saved in the mouse", bool(error))

        self._generation += 1
        self.worker.submit(work, done)

    def _apply_poll_rate(self):
        device, rate = self.get_selected_device(), self.poll_combo.currentData()
        if device and rate:
            self._apply(lambda: razer.set_poll_rate(device, rate), f"Polling rate set to {rate} Hz")

    # --- Background work ---
    def _apply(self, func, message):
        self._generation += 1  # a state read still in flight would undo the change on screen
        self.worker.submit(func, lambda _, error: self._set_status(error or message, bool(error)))

    def _pending(self):
        waiting = (self.brightness_timer, self._apply_brightness), (self.dpi_timer, self._apply_dpi)
        return [(timer, apply) for timer, apply in waiting if timer.isActive()]

    def _flush(self):
        """Send changes that still wait for the user to stop moving a control."""
        for timer, apply in self._pending():
            timer.stop()
            apply()

    def _set_status(self, text, error=False):
        self.status.setText(text)
        self.status.setObjectName("error" if error else "ok")
        self.status.style().polish(self.status)

    def closeEvent(self, event):
        self._flush()
        self.worker.stop()
        super().closeEvent(event)
