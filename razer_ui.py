#!/usr/bin/env python3
"""Settings window: lighting, brightness, DPI and polling rate."""

import html
import logging
import platform
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode

from PyQt6.QtCore import QObject, QSettings, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QButtonGroup, QColorDialog, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPushButton, QRadioButton, QSlider, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

import razer_common as razer
import razer_history
import razer_state
from razer_dialogs import BatteryChart, KeyColorsDialog, RemapDialog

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
        "version": f"App {razer.VERSION}, macOS {platform.mac_ver()[0]}"})


class DeviceWorker(QObject):
    """Runs device calls one by one off the main thread, in the order given.

    Results come back through one signal that lives as long as the window;
    per-call signal objects would be destroyed while Qt still delivers them.
    """

    _done = pyqtSignal(object, object, object)  # callback, result, error

    def __init__(self, parent):
        super().__init__(parent)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="device-worker")
        self._done.connect(self._deliver)

    def submit(self, func, callback):
        self._executor.submit(self._run, func, callback)

    def _run(self, func, callback):
        try:
            result, error = func(), None
        except razer.RazerError as e:
            result, error = None, str(e)
        except Exception as e:
            logger.exception("Device call failed")
            result, error = None, f"Unexpected error: {e}"
        self._done.emit(callback, result, error)

    def _deliver(self, callback, result, error):
        callback(result, error)

    def wait(self):
        self._executor.submit(lambda: None).result()

    def stop(self):
        """Finish what the user already asked for, then stop."""
        self._executor.shutdown(wait=True)


class ColorButton(QPushButton):
    """Shows the chosen color; clicking opens the system color picker."""

    changed = pyqtSignal()

    def __init__(self, name, color):
        super().__init__()
        self._name = name
        self.setMinimumWidth(110)
        self.set_color(color)
        self.clicked.connect(self._pick)

    def color(self):
        return self._color.red(), self._color.green(), self._color.blue()

    def set_color(self, rgb):
        self._color = QColor(*rgb)
        r, g, b = rgb
        text = "#000" if 0.299 * r + 0.587 * g + 0.114 * b > 128 else "#fff"
        self.setText(self._color.name().upper())
        self.setAccessibleName(f"{self._name}: {self._color.name()}")
        self.setStyleSheet(f"QPushButton {{ background: {self._color.name()}; color: {text};"
                           " border: 1px solid palette(mid); border-radius: 5px; padding: 5px 12px; }"
                           "QPushButton:focus { border: 2px solid palette(highlight); }")

    def _pick(self):
        color = QColorDialog.getColor(self._color, self, self._name)
        if color.isValid():
            self.set_color((color.red(), color.green(), color.blue()))
            self.changed.emit()


class MainWindow(QMainWindow):
    def __init__(self, store=None):
        super().__init__()
        self.setWindowTitle("Open Razer")
        self.setMinimumWidth(460)
        self.resize(460, 440)
        self.store = store if store is not None else QSettings("OpenMacOSRazer", "Settings")
        self.worker = DeviceWorker(self)
        self._loading = False
        self._generation = 0
        self._build()
        self.brightness_timer = self._debounce(self._apply_brightness)
        self.dpi_timer = self._debounce(self._apply_dpi, 500)
        self.refresh_devices()

    def _debounce(self, slot, delay=150):
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(delay)
        timer.timeout.connect(slot)
        return timer

    # --- Layout ---
    def _build(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)

        top = QHBoxLayout()
        self.device_combo = QComboBox()
        self.device_combo.setAccessibleName("Device")
        self.device_combo.activated.connect(lambda _: self._show_device())
        self.btn_refresh = QPushButton("Refresh")
        self.btn_refresh.setShortcut("Ctrl+R")
        self.btn_refresh.clicked.connect(self.refresh_devices)
        top.addWidget(self.device_combo, 1)
        top.addWidget(self.btn_refresh)
        layout.addLayout(top)
        layout.addLayout(self._build_profiles())

        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setOpenExternalLinks(True)
        layout.addWidget(self.info)
        self.chart = BatteryChart()
        self.chart.hide()
        layout.addWidget(self.chart)

        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setOpenExternalLinks(True)
        self.pages.addWidget(self.empty)

        controls = QWidget()
        column = QVBoxLayout(controls)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self._build_lighting())
        column.addWidget(self._build_performance())
        column.addStretch()
        self.pages.addWidget(controls)

        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

    def _build_profiles(self):
        row = QHBoxLayout()
        self.profile_combo = QComboBox()
        self.profile_combo.setAccessibleName("Profile")
        self.profile_combo.setPlaceholderText("None yet")
        self.btn_profile_apply = QPushButton("Apply")
        self.btn_profile_save = QPushButton("Save As…")
        self.btn_profile_delete = QPushButton("Delete")
        self.btn_profile_apply.clicked.connect(self._apply_profile)
        self.btn_profile_save.clicked.connect(self._save_profile)
        self.btn_profile_delete.clicked.connect(self._delete_profile)
        row.addWidget(QLabel("Profile"))
        row.addWidget(self.profile_combo, 1)
        for button in (self.btn_profile_apply, self.btn_profile_save, self.btn_profile_delete):
            row.addWidget(button)
        self._show_profiles()
        return row

    def _build_lighting(self):
        self.lighting = QGroupBox("Lighting")
        self.lighting_form = form = QFormLayout(self.lighting)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.zone_combo = QComboBox()
        self.zone_combo.activated.connect(lambda _: self._load_state())
        form.addRow("Zone", self.zone_combo)

        self.effect_combo = QComboBox()
        self.effect_combo.activated.connect(lambda _: self._effect_changed())
        form.addRow("Effect", self.effect_combo)

        self.color_button = ColorButton("Color", (0, 255, 0))
        self.color2_button = ColorButton("Second color", (0, 0, 255))
        self.color_button.changed.connect(self._apply_effect)
        self.color2_button.changed.connect(self._apply_effect)
        form.addRow("Color", self.color_button)
        form.addRow("Second color", self.color2_button)

        self.btn_keys = QPushButton("Edit Key Colors…")
        self.btn_keys.clicked.connect(self._edit_key_colors)
        form.addRow("Keys", self.btn_keys)

        self.speed_combo = QComboBox()
        for value, label in SPEED_LABELS.items():
            self.speed_combo.addItem(label, value)
        self.speed_combo.activated.connect(lambda _: self._apply_effect())
        form.addRow("Fade time", self.speed_combo)

        self.direction_row = QWidget()
        row = QHBoxLayout(self.direction_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.forward, self.reverse = QRadioButton("Forward"), QRadioButton("Reverse")
        self.forward.setChecked(True)
        self.directions = QButtonGroup(self)
        for button in (self.forward, self.reverse):
            self.directions.addButton(button)
            row.addWidget(button)
            button.clicked.connect(lambda _: self._apply_effect())
        row.addStretch()
        form.addRow("Direction", self.direction_row)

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
        form.addRow("Brightness", self.brightness_row)
        return self.lighting

    def _build_performance(self):
        self.performance = QGroupBox("Performance")
        self.performance_form = form = QFormLayout(self.performance)
        self.dpi_spin = QSpinBox()
        self.dpi_spin.setSingleStep(100)
        self.dpi_spin.setKeyboardTracking(False)
        self.dpi_spin.valueChanged.connect(lambda _: self._loading or self.dpi_timer.start())
        form.addRow("Sensitivity (DPI)", self.dpi_spin)
        self.stages_edit = QLineEdit()
        self.stages_edit.setMinimumWidth(220)
        self.stages_edit.setToolTip("The values the DPI buttons of the mouse switch between: up to 5, "
                                    "separated by commas")
        self.stages_edit.editingFinished.connect(self._apply_stages)
        form.addRow("DPI button steps", self.stages_edit)
        self.poll_combo = QComboBox()
        self.poll_combo.activated.connect(lambda _: self._apply_poll_rate())
        form.addRow("Polling rate", self.poll_combo)
        self.btn_remap = QPushButton("Remap Keys…")
        self.btn_remap.clicked.connect(self._edit_key_mapping)
        form.addRow("Keys", self.btn_remap)
        return self.performance

    @staticmethod
    def _set_row_visible(form, field, visible):
        field.setVisible(visible)
        form.labelForField(field).setVisible(visible)

    # --- Devices ---
    def refresh_devices(self):
        previous = self.get_selected_device()
        self.device_combo.clear()
        devices = razer.scan_razer_devices()
        for device in devices:
            self.device_combo.addItem(device["name"], device)
        self.device_combo.setEnabled(bool(devices))
        self.btn_profile_save.setEnabled(bool(devices))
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
            found = "<br>".join(f"{name} (1532:{pid:04X})" for pid, name in unknown)
            text = (f"<b>This Razer device is not supported yet</b><br>{found}<br><br>"
                    f'<a href="{ISSUES_URL}">Open an issue</a> with the line above.')
        else:
            text = "<b>No Razer device found</b><br>Connect one and press Refresh."
        self.empty.setText(text)
        self.info.clear()
        self.chart.hide()
        self.status.clear()
        self.pages.setCurrentIndex(0)

    def get_selected_device(self):
        index = self.device_combo.currentIndex()
        return self.device_combo.itemData(index) if index >= 0 else None

    def _show_device(self):
        device = self.get_selected_device()
        spec = device["spec"]
        self.store.setValue("last_pid", device["pid"])
        self.brightness_timer.stop()
        self.dpi_timer.stop()
        zones = spec.get("zones", {})
        self.zone_combo.clear()
        for zone in zones:
            self.zone_combo.addItem(ZONE_LABELS[zone], zone)
        self._set_row_visible(self.lighting_form, self.zone_combo, len(zones) > 1)
        self.lighting.setVisible(bool(zones))

        self._loading = True
        dpi, poll = spec.get("dpi"), spec.get("poll")
        if dpi:
            self.dpi_spin.setRange(100, dpi["max"])
        self.poll_combo.clear()
        for rate in (poll or {}).get("rates", []):
            self.poll_combo.addItem(f"{rate} Hz", rate)
        self._loading = False
        self._set_row_visible(self.performance_form, self.dpi_spin, bool(dpi))
        self._set_row_visible(self.performance_form, self.poll_combo, bool(poll))
        self._set_row_visible(self.performance_form, self.stages_edit, "stages" in spec)
        remap = spec["type"] in ("keyboard", "keypad")
        self._set_row_visible(self.performance_form, self.btn_remap, remap)
        self.performance.setVisible(bool(dpi or poll or remap))
        self.stages_edit.clear()
        self.active_stage, self.stages = 1, []
        self.chart.set_points(razer_history.load(device["pid"]))

        if zones or dpi or poll or remap or razer.has_battery(device):
            self.pages.setCurrentIndex(1)
        else:
            self.empty.setText("<b>Nothing to configure</b><br>This device is recognized, "
                               "but it uses a protocol this app does not speak yet.")
            self.pages.setCurrentIndex(0)
        self._load_state()

    def _load_state(self, message=""):
        """Fill the controls with what the device reports, then show `message`."""
        device, zone = self.get_selected_device(), self.zone_combo.currentData()
        effects = device["spec"].get("zones", {}).get(zone, {})
        self.effect_combo.clear()
        for effect, label in EFFECT_LABELS.items():
            if effect in effects.get("effects", {}) or effect == "custom" and "frame" in device["spec"]:
                self.effect_combo.addItem(label, effect)
        self._set_row_visible(self.lighting_form, self.effect_combo, self.effect_combo.count() > 0)
        self._set_row_visible(self.lighting_form, self.brightness_row, "brightness" in effects)
        self._restore_effect(razer_state.saved_effect(device["pid"], zone))
        self._show_info(device, {})
        self._set_status("Reading settings…")
        self._generation += 1
        generation = self._generation

        def loaded(state, error):
            if generation == self._generation:  # the user may have moved on
                self._state_loaded(device, state, error)
                if message and not error:
                    self._set_status(message)

        self.worker.submit(lambda: razer.read_state(device, zone), loaded)

    def _state_loaded(self, device, state, error):
        if error:
            self._set_status(error, error=True)
            return
        self._loading = True
        if state["dpi"]:
            self.dpi_spin.setValue(state["dpi"][0])
        if state["stages"]:
            self._show_stages(*state["stages"])
        if state["poll_rate"]:
            self.poll_combo.setCurrentIndex(self.poll_combo.findData(state["poll_rate"]))
        if state["brightness"] is not None:
            self.brightness.setValue(state["brightness"])
        self._loading = False
        if state["effect"]:
            self._restore_effect(state["effect"])
        self._show_info(device, state)
        self._set_status("")

    def _show_info(self, device, state):
        parts = []
        if state.get("battery") is not None:
            left = razer_history.describe(razer_history.seconds_left(razer_history.load(device["pid"])))
            parts.append(f"Battery {state['battery']}%" + (", charging" if state["charging"]
                                                           else f", {left}" if left else ""))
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
                               (self.direction_row, effect == "wave")):
            self._set_row_visible(self.lighting_form, field, visible)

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
            (self.reverse if state["reverse"] else self.forward).setChecked(True)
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
    def _show_profiles(self, select=None):
        names = razer_state.profile_names()
        self.profile_combo.clear()
        self.profile_combo.addItems(names)
        if select in names:
            self.profile_combo.setCurrentText(select)
        for widget in (self.profile_combo, self.btn_profile_apply, self.btn_profile_delete):
            widget.setEnabled(bool(names))

    def _devices(self):
        return [self.device_combo.itemData(i) for i in range(self.device_combo.count())]

    def _apply_profile(self):
        name, devices = self.profile_combo.currentText(), self._devices()

        def done(_, error):
            if error or not devices:
                self._set_status(error or "Connect a device first.", True)
            else:
                self._load_state(f"Profile “{name}” applied")

        self.worker.submit(lambda: razer_state.apply_profile(name, devices), done)

    def _save_profile(self):
        name, ok = QInputDialog.getText(self, "Save profile", "Saves the current settings of all connected devices.\n"
                                        "Use an existing name to replace that profile.",
                                        text=self.profile_combo.currentText())
        name = name.strip()
        if not ok or not name:
            return
        devices = self._devices()

        def done(_, error):
            self._show_profiles(name)
            self._set_status(error or f"Profile “{name}” saved", bool(error))

        self._set_status("Saving profile…")
        self.worker.submit(lambda: razer_state.save_profile(name, devices), done)

    def _delete_profile(self):
        name = self.profile_combo.currentText()
        answer = QMessageBox.question(self, "Delete profile", f"Delete the profile “{name}”?")
        if answer == QMessageBox.StandardButton.Yes:
            razer_state.delete_profile(name)
            self._show_profiles()
            self._set_status(f"Profile “{name}” deleted")

    # --- Brightness, DPI, polling rate ---
    def _brightness_changed(self, value):
        self.brightness_label.setText(f"{value}%")
        if not self._loading:
            self.brightness_timer.start()

    def _apply_brightness(self):
        device, zone, value = self.get_selected_device(), self.zone_combo.currentData(), self.brightness.value()
        if device:
            self._apply(lambda: razer.set_brightness(device, zone, value), f"Brightness set to {value}%")

    def _apply_dpi(self):
        device, value = self.get_selected_device(), self.dpi_spin.value()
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
                    self.dpi_spin.setValue(dpi[0])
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

    def _set_status(self, text, error=False):
        self.status.setText(text)
        self.status.setStyleSheet("color: #d93025;" if error else "")

    def closeEvent(self, event):
        for timer, apply in ((self.brightness_timer, self._apply_brightness), (self.dpi_timer, self._apply_dpi)):
            if timer.isActive():  # closed right after a change: still apply it
                timer.stop()
                apply()
        self.worker.stop()
        super().closeEvent(event)
