"""Key colors, key mapping and battery history: the larger parts of the settings window."""

import time

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView,
                             QLabel, QPushButton, QTableWidget, QVBoxLayout, QWidget)

import razer_remap

# Key positions of a full-size keyboard in OpenRazer's matrix, column by column ("" = no known key).
KEY_LABELS = [
    "M6,Esc,,F1,F2,F3,F4,F5,F6,F7,F8,F9,F10,F11,F12,PrS,ScL,Pau,,,Logo,",
    "M1,`,1,2,3,4,5,6,7,8,9,0,-,=,Bksp,Ins,Home,PgU,Num,/,*,-",
    "M2,Tab,Q,W,E,R,T,Y,U,I,O,P,[,],,Del,End,PgD,7,8,9,+",
    "M3,Caps,A,S,D,F,G,H,J,K,L,;,',#,Ret,,,,4,5,6,",
    "M4,Shift,\\,Z,X,C,V,B,N,M,COMMA,.,/,,Shift,,Up,,1,2,3,Ent",
    "M5,Ctrl,Cmd,Opt,,,,Space,,,,Opt,Fn,Menu,Ctrl,Left,Down,Right,,0,.,",
]


def key_label(row, col, frame):
    """Names are only known for the layout of full-size keyboards."""
    if frame["rows"] < 6 or frame["cols"] < 22 or row >= len(KEY_LABELS):
        return ""
    labels = KEY_LABELS[row].split(",")
    return labels[col].replace("COMMA", ",") if col < len(labels) else ""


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
        font = painter.font()
        font.setPointSize(9)
        painter.setFont(font)
        for row in range(self.rows):
            for col in range(self.cols):
                rgb = self.colors.get((row, col), (0, 0, 0))
                rect, focused = self._cell_rect(row, col), self.hasFocus() and (row, col) == self.cursor_cell
                border = self.palette().highlight() if focused else self.palette().mid()
                painter.setPen(QPen(border, 2 if focused else 1))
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
        self.error = QLabel()
        self.error.setStyleSheet("color: #d93025;")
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
            combo = QComboBox()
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


class BatteryChart(QWidget):
    """Battery level over the last two weeks."""

    SPAN = 14 * 86400

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(90)
        self.points = []

    def set_points(self, points):
        since = time.time() - self.SPAN
        self.points = [p for p in points if p[0] >= since]
        self.setVisible(len(self.points) > 1)
        if len(self.points) > 1:
            self.setAccessibleName(f"Battery history, from {self.points[0][1]}% to {self.points[-1][1]}%")
        self.update()

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = painter.font()
        font.setPointSize(10)
        painter.setFont(font)
        area = QRectF(38, 6, self.width() - 44, self.height() - 26)
        start, end = self.points[0][0], self.points[-1][0]
        for level in (0, 50, 100):
            y = area.bottom() - area.height() * level / 100
            painter.setPen(QPen(self.palette().mid(), 1))
            painter.drawLine(int(area.left()), int(y), int(area.right()), int(y))
            painter.setPen(self.palette().text().color())
            painter.drawText(QRectF(0, y - 8, 33, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             f"{level}%")
        path = QPainterPath()
        for i, (when, level, _) in enumerate(self.points):
            x = area.left() + area.width() * (when - start) / max(1, end - start)
            y = area.bottom() - area.height() * level / 100
            path.lineTo(x, y) if i else path.moveTo(x, y)
        painter.setPen(QPen(QColor("#2e9e1c"), 2))
        painter.drawPath(path)
        painter.setPen(self.palette().text().color())
        labels = QRectF(area.left(), area.bottom() + 3, area.width(), 16)
        painter.drawText(labels, Qt.AlignmentFlag.AlignLeft, time.strftime("%b %d, %H:%M", time.localtime(start)))
        painter.drawText(labels, Qt.AlignmentFlag.AlignRight, time.strftime("%b %d, %H:%M", time.localtime(end)))
