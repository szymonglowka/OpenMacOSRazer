"""Dialogs for key colors, and for remapping keyboards that cannot store functions."""

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QListWidget,
    QMessageBox, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from open_razer import actions
from open_razer import remap as razer_remap
from open_razer.hardware import RazerError
from open_razer.keyboard_show import WHEELS, key_label
from open_razer.recipes import lines
from open_razer.ui import theme
from open_razer.ui.widgets import Choice, label


class KeyGrid(QWidget):
    """One cell per light. Click or drag to paint; arrow keys and Space work too."""

    painted = pyqtSignal()

    def __init__(self, frame, colors):
        super().__init__()
        self.rows, self.cols, self.frame = frame["rows"], frame["cols"], frame
        self.colors = dict(colors)
        self.brush = (0, 255, 0)
        self.cursor_cell = (0, 0)
        self.setMinimumSize(self.cols * 36, self.rows * 32)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Key colors. Move with the arrow keys and paint with Space.")

    def _cell_rect(self, row, col):
        w, h = self.width() / self.cols, self.height() / self.rows
        return QRectF(col * w + 1.5, row * h + 1.5, w - 3, h - 3)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors, font = theme.current(), painter.font()
        font.setPointSize(9)
        painter.setFont(font)
        for row in range(self.rows):
            for col in range(self.cols):
                rgb = self.colors.get((row, col), (0, 0, 0))
                rect, focused = self._cell_rect(row, col), self.hasFocus() and (row, col) == self.cursor_cell
                painter.setPen(QPen(QColor(colors.mark if focused else colors.line), 2 if focused else 1))
                painter.setBrush(QColor(*rgb))
                painter.drawRoundedRect(rect, 4, 4)
                light = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2] > 128
                painter.setPen(QColor("#000" if light else "#fff"))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, key_label(row, col, self.frame))

    def _paint_cell(self, row, col):
        if 0 <= row < self.rows and 0 <= col < self.cols:
            self.cursor_cell = (row, col)
            if self.colors.get((row, col)) != self.brush:
                self.colors[row, col] = self.brush
                self.painted.emit()
            self.update()

    def fill(self, rgb):
        self.colors = {(r, c): rgb for r in range(self.rows) for c in range(self.cols)}
        self.update()
        self.painted.emit()

    def mousePressEvent(self, event):
        position = event.position()
        self._paint_cell(int(position.y() * self.rows // self.height()), int(position.x() * self.cols // self.width()))

    mouseMoveEvent = mousePressEvent

    def keyPressEvent(self, event):
        moves = {Qt.Key.Key_Left: (0, -1), Qt.Key.Key_Right: (0, 1), Qt.Key.Key_Up: (-1, 0), Qt.Key.Key_Down: (1, 0)}
        row, col = self.cursor_cell
        if event.key() in moves:
            dy, dx = moves[event.key()]
            self.cursor_cell = (max(0, min(self.rows - 1, row + dy)), max(0, min(self.cols - 1, col + dx)))
            self.update()
        elif event.key() == Qt.Key.Key_Space:
            self._paint_cell(row, col)
        else:
            super().keyPressEvent(event)


class KeyColorsDialog(QDialog):
    def __init__(self, parent, device, colors, color_button):
        super().__init__(parent)
        self.setWindowTitle(f"Key colors: {device['name']}")
        self.grid = KeyGrid(device["spec"]["frame"], colors)
        self.grid.brush = color_button.color()
        color_button.changed.connect(lambda: setattr(self.grid, "brush", color_button.color()))
        hint = QLabel("Choose a color, then click or drag over the keys. The keyboard shows it at once. "
                      "Unnamed cells are lights this app has no name for, such as edge lighting.")
        hint.setWordWrap(True)
        fill, off = QPushButton("Fill All"), QPushButton("Turn All Off")
        fill.clicked.connect(lambda: self.grid.fill(self.grid.brush))
        off.clicked.connect(lambda: self.grid.fill((0, 0, 0)))
        done = QPushButton("Done")
        done.clicked.connect(self.accept)
        for button in (fill, off):
            button.setAutoDefault(False)
        done.setDefault(True)
        tools = QHBoxLayout()
        for widget in (QLabel("Color"), color_button, fill, off):
            tools.addWidget(widget)
        tools.addStretch()
        tools.addWidget(done)
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.grid, 1)
        layout.addLayout(tools)


class RemapDialog(QDialog):
    """A list of "this key" -> "does this"."""

    def __init__(self, parent, device, mapping):
        super().__init__(parent)
        self.setWindowTitle(f"Remap keys: {device['name']}")
        self.resize(480, 360)
        hint = QLabel("Changes only this keyboard. macOS does the remapping; this app does not see what you type. "
                      "Keep the battery app running, so that it can apply the mapping after a restart.")
        hint.setWordWrap(True)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Key", "Does"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        for source, target in mapping.items():
            self.add_row(source, target)
        add, remove, reset = QPushButton("Add"), QPushButton("Remove"), QPushButton("Remove All")
        add.clicked.connect(lambda: self.add_row("Caps Lock", "Escape"))
        remove.clicked.connect(self._remove)
        reset.clicked.connect(lambda: self.table.setRowCount(0))
        tools = QHBoxLayout()
        for button in (add, remove, reset):
            button.setAutoDefault(False)
            tools.addWidget(button)
        tools.addStretch()
        self.error = label("", "error")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.table, 1)
        layout.addLayout(tools)
        layout.addWidget(self.error)
        layout.addWidget(buttons)

    def add_row(self, source, target):
        row = self.table.rowCount()
        self.table.insertRow(row)
        for column, (names, current) in enumerate(((razer_remap.KEYS, source), (razer_remap.TARGETS, target))):
            combo = Choice(self.table.horizontalHeaderItem(column).text())
            combo.addItems(names)
            combo.setCurrentText(current)
            self.table.setCellWidget(row, column, combo)

    def _remove(self):
        rows = {index.row() for index in self.table.selectedIndexes()} or {self.table.rowCount() - 1}
        for row in sorted(rows, reverse=True):
            self.table.removeRow(row)

    def pairs(self):
        return [(self.table.cellWidget(r, 0).currentText(), self.table.cellWidget(r, 1).currentText())
                for r in range(self.table.rowCount())]

    def mapping(self):
        return dict(self.pairs())

    def _save(self):
        if len(self.mapping()) != len(self.pairs()):
            self.error.setText("The same key is on the list twice.")
            return
        self.accept()


class AppProfilesDialog(QDialog):
    """What the devices do while an app is in front."""

    def __init__(self, parent, rules, profiles):
        super().__init__(parent)
        self.setWindowTitle("Profiles in apps")
        self.setMinimumSize(640, 400)
        self._profiles = profiles
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addWidget(label("While one of these apps is in front, your devices use its profile. In every other app "
                               "they go back to your normal settings.", "muted", wrap=True))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["App", "Profile", "Volume wheel"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table, 1)
        for bundle, rule in rules.items():
            self.add_app(bundle, rule["name"], rule.get("profile"), rule.get("wheel", ""))
        layout.addWidget(label("Macros are used only if the same macro is already stored in the key.", "muted",
                               wrap=True))
        row = QHBoxLayout()
        for text, slot in (("Add app…", self._choose), ("Remove", self._remove)):
            button = QPushButton(text)
            button.setAutoDefault(False)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch()
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        row.addWidget(box)
        layout.addLayout(row)

    def _choose(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose an app", "/Applications", "Apps (*.app)")
        if path:
            try:
                self.add_app(*actions.app_info(path))
            except RazerError as e:
                QMessageBox.warning(self, "Choose an app", str(e))

    def add_app(self, bundle, name, profile="", wheel=""):
        if bundle in self.rules():
            return
        row = self.table.rowCount()
        self.table.insertRow(row)
        item = QTableWidgetItem(name)
        item.setData(Qt.ItemDataRole.UserRole, bundle)
        self.table.setItem(row, 0, item)
        choice = Choice(f"Profile for {name}")
        choice.addItem("My normal settings", "")
        for known in self._profiles:
            choice.addItem(known, known)
        choice.setCurrentIndex(max(0, choice.findData(profile)))  # the profile may have been deleted
        self.table.setCellWidget(row, 1, choice)
        choice = Choice(f"Volume wheel in {name}")
        for key, (text, _) in WHEELS.items():
            choice.addItem(text, key)
        choice.setCurrentIndex(max(0, choice.findData(wheel)))
        self.table.setCellWidget(row, 2, choice)

    def _remove(self):
        if self.table.currentRow() >= 0:
            self.table.removeRow(self.table.currentRow())

    def rules(self) -> dict:
        return {self.table.item(row, 0).data(Qt.ItemDataRole.UserRole): {
                    "name": self.table.item(row, 0).text(),
                    "profile": self.table.cellWidget(row, 1).currentData(),
                    "wheel": self.table.cellWidget(row, 2).currentData()}
                for row in range(self.table.rowCount())}


class RecipesDialog(QDialog):
    """Shows what profiles from the gallery or from Claude would change, before one is saved."""

    def __init__(self, parent, title, recipes):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(640, 420)
        self._recipes = recipes
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        row = QHBoxLayout()
        self.list = QListWidget()
        self.list.addItems([recipe["name"] for recipe in recipes])
        self.list.setVisible(len(recipes) > 1)
        self.list.setMaximumWidth(200)
        row.addWidget(self.list)
        details = QVBoxLayout()
        self.about, self.changes = label("", "heading", wrap=True), QPlainTextEdit()
        self.about.setTextFormat(Qt.TextFormat.PlainText)  # written by strangers
        self.changes.setReadOnly(True)
        self.changes.setAccessibleName("What this profile changes")
        details.addWidget(self.about)
        details.addWidget(self.changes, 1)
        row.addLayout(details, 1)
        layout.addLayout(row, 1)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        box.button(QDialogButtonBox.StandardButton.Save).setText("Save as profile")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addWidget(box)
        self.list.currentRowChanged.connect(self._show)
        self.list.setCurrentRow(0)

    def _show(self, row):
        recipe = self._recipes[row]
        self.about.setText(recipe["description"] or recipe["name"])
        author = [f"By {recipe['author']}", ""] if recipe["author"] else []
        self.changes.setPlainText("\n".join([recipe["name"], *author, *lines(recipe)]))

    def recipe(self):
        return self._recipes[self.list.currentRow()]
