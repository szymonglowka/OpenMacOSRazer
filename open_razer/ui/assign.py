"""The panel that changes what a button does, and the macro recorder."""

import time

import os

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView, QFileDialog, QHBoxLayout, QInputDialog, QListWidget, QListWidgetItem, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QSpinBox, QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from open_razer import actions, backup, onboard, state
from open_razer.hardware import RazerError
from open_razer.mac_keys import MAC_KEYS
from open_razer.ui.widgets import Choice, Rows, Switch, label

# Qt swaps Command and Control on macOS
MODIFIER_KEYS = {Qt.Key.Key_Control: "Left Command (Win)", Qt.Key.Key_Meta: "Left Control",
                 Qt.Key.Key_Shift: "Left Shift", Qt.Key.Key_Alt: "Left Option (Alt)"}
MODIFIER_FLAGS = {Qt.KeyboardModifier.ControlModifier: "⌘", Qt.KeyboardModifier.MetaModifier: "⌃",
                  Qt.KeyboardModifier.ShiftModifier: "⇧", Qt.KeyboardModifier.AltModifier: "⌥"}
COMMAND = {onboard.USAGES["Left Command (Win)"], onboard.USAGES["Right Command (Win)"]}
DEFAULT_PAUSE = 20  # milliseconds between steps when real pauses are not kept
RUN_MODES = {"Once per press": onboard.MACRO_TIMES, "While held down": onboard.MACRO_HOLD,
             "On and off with each press": onboard.MACRO_TOGGLE}


def usage_of(event):
    """USB code of the key in a Qt key event, or None."""
    name = MODIFIER_KEYS.get(event.key()) or MAC_KEYS.get(event.nativeVirtualKey())
    return onboard.USAGES.get(name)


class KeyListener(QPushButton):
    """A button that receives every key press while it is switched on.

    It only sees keys typed into this window, never into other apps."""

    pressed_key = pyqtSignal(object)
    released_key = pyqtSignal(object)

    def __init__(self, text, active_text):
        super().__init__(text)
        self._texts = text, active_text
        self.setCheckable(True)
        self.setObjectName("chip")
        self.setAutoDefault(False)
        self.toggled.connect(lambda on: self.setText(self._texts[on]))

    def event(self, event):
        if self.isChecked():
            kind = event.type()
            if kind == QEvent.Type.ShortcutOverride:
                event.accept()
                return True
            if kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                if not event.isAutoRepeat():
                    (self.pressed_key if kind == QEvent.Type.KeyPress else self.released_key).emit(event)
                return True
        return super().event(event)

    def focusOutEvent(self, event):
        self.setChecked(False)
        super().focusOutEvent(event)


class ShortcutEditor(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.listen = KeyListener("Press a shortcut…", "Now press the keys")
        self.listen.pressed_key.connect(self._captured)
        layout.addWidget(self.listen)
        row = QHBoxLayout()
        self.modifiers = {}
        for sign, name in (("⌃", "Control"), ("⌥", "Option"), ("⇧", "Shift"), ("⌘", "Command")):
            button = QPushButton(sign)
            button.setObjectName("chip")
            button.setCheckable(True)
            button.setAccessibleName(name)
            button.setToolTip(name)
            self.modifiers[sign] = button
            row.addWidget(button)
        layout.addLayout(row)
        self.key = Choice("Key")
        self.key.addItem("No key, or only ⌃⌥⇧⌘", 0)
        for name, usage in onboard.USAGES.items():
            self.key.addItem(name, usage)
        layout.addWidget(self.key)
        layout.addStretch()

    def _captured(self, event):
        if event.key() in MODIFIER_KEYS:
            return  # wait for the main key
        usage = usage_of(event)
        if usage is not None:
            signs = [sign for flag, sign in MODIFIER_FLAGS.items() if event.modifiers() & flag]
            self.show_function(onboard.key(usage, sum(onboard.MODIFIERS[s] for s in signs)))
        self.listen.setChecked(False)

    def show_function(self, function):
        """Show a shortcut, or nothing if `function` is not one that can be edited here."""
        bits, index = function[2], self.key.findData(function[3])
        if function[0] != onboard.KEY or index < 0:
            bits, index = 0, 0
        for sign, bit in onboard.MODIFIERS.items():
            self.modifiers[sign].setChecked(bool(bits & (bit | bit << 4)))
        self.key.setCurrentIndex(index)

    def function(self):
        """The chosen shortcut, or None if nothing is chosen."""
        bits = sum(onboard.MODIFIERS[sign] for sign, button in self.modifiers.items() if button.isChecked())
        usage = self.key.currentData()
        return onboard.key(usage, bits) if usage or bits else None


class ActionEditor(QWidget):
    """One list to choose from."""

    def __init__(self, name, actions):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.choice = Choice(name)
        for text, function in actions.items():
            self.choice.addItem(text, function)
        layout.addWidget(self.choice)
        layout.addStretch()

    def show_function(self, function):
        functions = [self.choice.itemData(i) for i in range(self.choice.count())]  # findData cannot compare bytes
        self.choice.setCurrentIndex(functions.index(function) if function in functions else 0)

    def function(self):
        return self.choice.currentData()


class MacEditor(QWidget):
    """Open an app, run a shortcut or paste a text."""

    KINDS = {"Open an app": "app", "Run a shortcut": "shortcut", "Paste a text": "text"}

    def __init__(self):
        super().__init__()
        self.app = None  # (bundle id, name)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.kind = Choice("Mac action")
        for text, kind in self.KINDS.items():
            self.kind.addItem(text, kind)
        self.kind.activated.connect(lambda _: self._kind_changed())
        layout.addWidget(self.kind)
        self.choose = QPushButton("Choose app…")
        self.choose.clicked.connect(self._choose_app)
        self.shortcut = Choice("Shortcut")
        self.text = QPlainTextEdit()
        self.text.setAccessibleName("Text to paste")
        self.text.setPlaceholderText("Text to paste")
        for widget in (self.choose, self.shortcut, self.text):
            layout.addWidget(widget)
        layout.addWidget(label("Works while the menu bar app runs. A mouse only copies a text, press ⌘V to paste it.",
                               "muted", wrap=True))
        layout.addStretch()
        self._kind_changed()

    def _kind_changed(self):
        kind = self.kind.currentData()
        self.choose.setVisible(kind == "app")
        self.shortcut.setVisible(kind == "shortcut")
        self.text.setVisible(kind == "text")
        if kind == "shortcut" and not self.shortcut.count():
            self.shortcut.addItems(actions.shortcuts() or ["No shortcuts found"])

    def _choose_app(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose an app", "/Applications", "Apps (*.app)")
        if path:
            try:
                self.set_app(*actions.app_info(path))
            except RazerError as e:
                QMessageBox.warning(self, "Choose an app", str(e))

    def set_app(self, bundle, name):
        self.app = bundle, name
        self.choose.setText(name)

    def show_action(self, action):
        self.kind.setCurrentIndex(self.kind.findData(action["kind"]))
        self._kind_changed()
        if action["kind"] == "app":
            self.set_app(action["value"], action.get("name") or action["value"])
        elif action["kind"] == "shortcut":
            if self.shortcut.findText(action["value"]) < 0:
                self.shortcut.addItem(action["value"])
            self.shortcut.setCurrentText(action["value"])
        else:
            self.text.setPlainText(action["value"])

    def action(self):
        kind = self.kind.currentData()
        if kind == "app":
            value, name = self.app or ("", "")
        elif kind == "shortcut":
            value = self.shortcut.currentText()
            name = value
        else:
            value = self.text.toPlainText()
            name = "“" + " ".join(value.split())[:24] + "”"
        return {"kind": kind, "value": value, "name": name}


class MacroEditor(QWidget):
    def __init__(self):
        super().__init__()
        self.steps, self._last = [], None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.record = KeyListener("Record", "Stop recording")
        self.record.toggled.connect(self._toggled)
        self.record.pressed_key.connect(lambda event: self._key("down", usage_of(event)))
        self.record.released_key.connect(lambda event: self._key("up", usage_of(event)))
        layout.addWidget(self.record)
        self.list = QListWidget()
        self.list.setAccessibleName("Macro steps")
        self.list.setMinimumHeight(110)
        self.list.setToolTip("Drag a step to move it. Double-click a pause to change it.")
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.model().rowsMoved.connect(lambda *_: self._moved())
        self.list.itemActivated.connect(lambda _: self._edit())
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.library = QToolButton()
        self.library.setText("Library")
        self.library.setObjectName("small")
        self.library.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.library_menu = QMenu(self.library)
        self.library_menu.aboutToShow.connect(self._fill_library)
        self.library.setMenu(self.library_menu)
        row.addWidget(self.library)
        self.remove, self.clear = QPushButton("Remove"), QPushButton("Clear")
        self.remove.clicked.connect(self._remove)
        self.clear.clicked.connect(lambda: self.set_steps([]))
        for button in (self.remove, self.clear):
            button.setObjectName("chip")
            button.setAutoDefault(False)
            row.addWidget(button)
        layout.addLayout(row)
        self.rows = Rows()
        self.pauses = Switch("Keep my pauses")
        self.rows.add("Keep my pauses", self.pauses)
        self.mode = Choice("Runs")
        for text, mode in RUN_MODES.items():
            self.mode.addItem(text, mode)
        self.mode.activated.connect(lambda _: self._mode_changed())
        self.rows.add("Runs", self.mode)
        self.times = QSpinBox()
        self.times.setRange(1, 255)
        self.times.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.rows.add("Repeats", self.times)
        layout.addWidget(self.rows)

    def _mode_changed(self):
        self.rows.show_row(self.times, self.mode.currentData() == onboard.MACRO_TIMES)

    def _toggled(self, on):
        if on:
            self._last = None
            self.set_steps([])
            self.record.setFocus()
        else:
            self.set_steps(onboard.finish_steps(self.steps))

    def _key(self, action, usage):
        if usage is None:
            return
        now, held = time.monotonic(), set()
        for kind, value in self.steps:
            (held.add if kind == "down" else held.discard)(value) if kind != "wait" else None
        if action == "up" and usage not in held:
            return
        if self._last is not None:
            pause = round((now - self._last) * 1000) if self.pauses.isChecked() else DEFAULT_PAUSE
            self.steps.append(("wait", max(1, min(pause, 0xFFFF))))
        if action == "down" and usage in held:  # macOS did not report the release
            self.steps += [("up", usage), ("wait", DEFAULT_PAUSE)]
        self.steps.append((action, usage))
        if action == "down" and held & COMMAND and usage < 0xE0:  # 0xE0 and up are modifiers
            # macOS never reports the release of a key pressed together with Command
            self.steps += [("wait", DEFAULT_PAUSE), ("up", usage)]
        self._last = now
        self._show()

    def _moved(self):
        self.steps = [self.list.item(row).data(Qt.ItemDataRole.UserRole) for row in range(self.list.count())]

    def _edit(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.steps) and self.steps[row][0] == "wait":
            value, ok = QInputDialog.getInt(self, "Pause", "Milliseconds:", self.steps[row][1], 1, 0xFFFF)
            if ok:
                self.steps[row] = ("wait", value)
                self._show()
                self.list.setCurrentRow(row)

    def _fill_library(self):
        """Saved macros, to use on any key."""
        self.library_menu.clear()
        saved = sorted(state.macros().items(), key=lambda item: item[0].lower())
        for name, steps in saved:
            self.library_menu.addAction(name.replace("&", "&&"), lambda s=steps: self.set_steps(s))
        if saved:
            self.library_menu.addSeparator()
        self.library_menu.addAction("Save this macro…", self._save_to_library).setEnabled(bool(self.steps))
        if saved:
            delete = self.library_menu.addMenu("Delete")
            for name, _ in saved:
                delete.addAction(name.replace("&", "&&"), lambda n=name: state.delete_macro(n))
        self.library_menu.addSeparator()
        self.library_menu.addAction("Add from a file…", self._import)
        if saved:
            self.library_menu.addAction("Save all to a file…", self._export)

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save macros", os.path.expanduser("~/Documents/Macros.json"),
                                              "Macros (*.json)")
        if path:
            self._try(lambda: backup.write_file(path, backup.macros_to_text(state.macros())))

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, "Add macros", os.path.expanduser("~/Documents"), "Macros (*.json)")
        if path:
            self._try(lambda: self._add(backup.macros_from_text(backup.read_file(path))))

    def _add(self, macros):
        """Add to the library without replacing anything."""
        for name, steps in macros.items():
            known, free, number = state.macros(), name, 2
            while free in known and known[free] != onboard.finish_steps(steps):
                free, number = f"{name} {number}", number + 1
            state.save_macro(free, steps)

    def _try(self, work):
        try:
            work()
        except RazerError as e:
            QMessageBox.warning(self, "Macros", str(e))

    def _save_to_library(self):
        name, ok = QInputDialog.getText(self, "Save macro", "Name. An existing macro with this name is replaced.")
        if ok and name.strip():
            state.save_macro(name.strip(), self.steps)

    def _remove(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.steps):
            del self.steps[row]
            self._show()
            self.list.setCurrentRow(min(row, len(self.steps) - 1))

    def show_stored(self, steps):
        """Show steps read from the device, unless the user has already started a new macro."""
        if not self.steps and not self.record.isChecked():
            self.set_steps(steps)

    def set_steps(self, steps):
        self.steps = list(steps)
        self._show()

    def _show(self):
        self.list.clear()
        for action, value in self.steps:
            text = f"Wait {value} ms" if action == "wait" else \
                f"{'Press' if action == 'down' else 'Release'} {onboard.USAGE_NAMES.get(value, hex(value))}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, (action, value))
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)  # drop between steps, not on one
            self.list.addItem(item)
        self.list.scrollToBottom()

    def show_function(self, function):
        self.mode.setCurrentIndex(max(0, self.mode.findData(function[0])))
        self.times.setValue(function[4] if function[0] == onboard.MACRO_TIMES else 1)
        self._mode_changed()


class AssignPanel(QWidget):
    """Shows one button and emits `save` with a job that changes the device."""

    save = pyqtSignal(object, str, object)  # function(device), message, changed buttons (None: all)
    want_macro = pyqtSignal(int, bytes)     # button, function: please load its steps

    def __init__(self):
        super().__init__()
        self.device = self.button = self.current = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.title = label("Choose a button", "heading", wrap=True)
        self.now = label("Click it in the picture.", "muted", wrap=True)
        layout.addWidget(self.title)
        layout.addWidget(self.now)
        self.form = QWidget()
        form = QVBoxLayout(self.form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(12)
        self.kind = Choice("What the button does")
        self.kind.activated.connect(lambda _: self._kind_changed())
        form.addWidget(self.kind)
        self.editors = QStackedWidget()
        form.addWidget(self.editors, 1)
        row = QHBoxLayout()
        self.btn_save, self.btn_reset = QPushButton("Save"), QPushButton("Default")
        self.btn_save.setObjectName("primary")
        self.btn_reset.setToolTip("Give this button its factory function back")
        self.btn_save.clicked.connect(self._save)
        self.btn_reset.clicked.connect(self._reset)
        row.addWidget(self.btn_save, 1)
        row.addWidget(self.btn_reset)
        form.addLayout(row)
        layout.addWidget(self.form, 1)
        layout.addStretch()
        self.stored_note = label("Stored in the device, so it works without this app and on other computers.", "muted",
                                 wrap=True)
        layout.addWidget(self.stored_note)
        self.btn_reset_all = QPushButton("Reset all buttons…")
        self.btn_reset_all.clicked.connect(self._reset_all)
        layout.addWidget(self.btn_reset_all)
        self.form.hide()

    def set_device(self, device):
        self.device, self.button = device, None
        self.title.setText("Choose a button")
        self.now.setText("Click it in the picture.")
        self.form.hide()
        self.btn_reset_all.setEnabled(False)
        while self.editors.count():
            widget = self.editors.widget(0)
            self.editors.removeWidget(widget)
            widget.deleteLater()
        self.kind.clear()
        known = onboard.layout(device)
        self.shortcut, self.macro = ShortcutEditor(), MacroEditor() if known["macros"] else None
        kinds = [("Keyboard shortcut", self.shortcut),
                 ("Media key", ActionEditor("Media key", {n: onboard.media(u)
                                                          for n, u in onboard.MEDIA_USAGES.items()}))]
        if device["type"] == "mouse":
            mouse = {name: onboard.mouse(code) for name, code in onboard.MOUSE_ACTIONS.items()}
            kinds += [("Mouse action", ActionEditor("Mouse action", {**mouse, "Double click": onboard.double_click(),
                                                                    "Hypershift while held": onboard.hypershift()})),
                      ("DPI", ActionEditor("DPI", {n: onboard.dpi(c) for n, c in onboard.DPI_ACTIONS.items()}))]
            self.mouse_actions = kinds[-2][1].choice
        if self.macro:
            kinds.append(("Macro", self.macro))
        self.mac = MacEditor()
        kinds.append(("On this Mac", self.mac))
        kinds.append(("Off", ActionEditor("Off", {"Does nothing": onboard.off()})))
        for text, editor in kinds:
            self.kind.addItem(text, editor)
            self.editors.addWidget(editor)

    def show_button(self, button, function):
        self.button, self.current = button, function
        known, action = onboard.layout(self.device), actions.find(self.device, button, function)
        held = f", {known['shift_name'][0].lower()}{known['shift_name'][1:]}" if button & onboard.SHIFT else ""
        self.title.setText(known["names"][button & 0xFF] + held)
        self.now.setText(f"Now: {actions.describe(action) if action else onboard.describe(function)}")
        self.form.show()
        self.btn_reset_all.setEnabled(True)
        self.btn_reset.setEnabled(function != onboard.factory(self.device, button))
        wanted = {onboard.KEY: "Keyboard shortcut", onboard.MEDIA: "Media key", onboard.MOUSE: "Mouse action",
                  onboard.DOUBLE_CLICK: "Mouse action", onboard.SHIFT_LAYER: "Mouse action", onboard.DPI: "DPI",
                  onboard.OFF: "Off",
                  **dict.fromkeys(onboard.MACROS, "Macro")}.get(function[0], "Keyboard shortcut")
        if action:
            wanted = "On this Mac"
            self.mac.show_action(action)
        self.kind.setCurrentIndex(max(0, self.kind.findText(wanted)))
        self._kind_changed()
        self.shortcut.show_function(function)
        if self.macro:
            self.macro.record.setChecked(False)
            self.macro.set_steps([])
        if function[0] in onboard.MACROS and self.macro and not action:
            self.want_macro.emit(button, function)
        if self.kind.currentText() == wanted and function[0] in (
                onboard.KEY, onboard.MEDIA, onboard.MOUSE, onboard.DOUBLE_CLICK, onboard.SHIFT_LAYER, onboard.DPI,
                *onboard.MACROS) and not action:
            self.editors.currentWidget().show_function(function)
        elif self.macro:
            self.macro._mode_changed()

    def _kind_changed(self):
        editor = self.kind.currentData()
        self.editors.setCurrentWidget(editor)
        self.stored_note.setVisible(editor not in (self.macro, self.mac))  # no space for it, or not true

    def _save(self):
        button, name, editor = self.button, self.title.text(), self.kind.currentData()
        if editor is self.macro:
            self.macro.record.setChecked(False)
            steps, mode, times = list(self.macro.steps), self.macro.mode.currentData(), self.macro.times.value()
            self._emit(lambda device: onboard.assign_macro(device, button, steps, mode, times), f"{name}: macro saved")
        elif editor is self.mac:
            action = self.mac.action()
            self.save.emit(lambda device: actions.assign(device, button, action), f"{name}: {actions.describe(action)}",
                           [button])
        else:
            function = editor.function()
            if function is None:
                self.now.setText("Choose a key or press a shortcut first.")
                return
            self._emit(lambda device: onboard.assign(device, button, function), f"{name}: {onboard.describe(function)}")

    def _reset(self):
        button = self.button
        self._emit(lambda device: onboard.reset(device, button), f"{self.title.text()}: default restored")

    def _emit(self, job, message):
        """Save a function that replaces the Mac action the button may have had."""
        button = self.button

        def work(device):
            job(device)
            actions.forget(device, button)
        self.save.emit(work, message, [button])

    def _reset_all(self):
        answer = QMessageBox.question(self, "Reset all buttons", "Give every button of this device its factory "
                                      "function back? Macros in the device are deleted, your library stays.")
        if answer == QMessageBox.StandardButton.Yes:
            def work(device):
                onboard.reset_all(device)
                actions.forget(device)
            self.save.emit(work, "All buttons have their default functions", None)
