"""Small building blocks of the settings window."""

import logging
import time
from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QObject, QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QAbstractButton, QButtonGroup, QColorDialog, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
    QWidget,
)

from open_razer import hardware as razer
from open_razer.ui import theme

logger = logging.getLogger(__name__)


class DeviceWorker(QObject):
    """Runs device calls one by one off the main thread, in the order given.

    Results come back through one signal that lives as long as the window;
    per-call signal objects would be destroyed while Qt still delivers them.
    """

    _done = pyqtSignal(object, object, object)  # callback, result, error

    def __init__(self, parent):
        super().__init__(parent)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="device-worker")
        self._stopping = False
        self._done.connect(self._deliver)

    def submit(self, func, callback, read=False):
        """`read` marks work that is pointless once the window closes."""
        self._executor.submit(self._run, func, callback, read)

    def _run(self, func, callback, read):
        if read and self._stopping:
            return
        try:
            result, error = func(), None
        except razer.RazerError as e:
            result, error = None, str(e)
        except Exception as e:
            logger.exception("Device call failed")
            result, error = None, f"Unexpected error: {e}"
        self._done.emit(callback, result, error)

    def _deliver(self, callback, result, error):
        if not self._stopping:  # the window is closed, nobody looks at the answer
            callback(result, error)

    def wait(self):
        self._executor.submit(lambda: None).result()

    def stop(self):
        """Finish what the user already asked for, then stop."""
        self._stopping = True
        self._executor.shutdown(wait=True)


def label(text="", name="", wrap=False):
    widget = QLabel(text)
    widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def card(*, margins=18, spacing=12):
    """A framed box. -> (frame, its layout)"""
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(margins, margins, margins, margins)
    layout.setSpacing(spacing)
    return frame, layout


class Choice(QComboBox):
    """A combo box with its own arrow, because a styled one loses the native arrow."""

    def __init__(self, name=""):
        super().__init__()
        self.setAccessibleName(name)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(theme.current().muted), 1.6))
        x, y = self.width() - 16, self.height() / 2
        painter.drawPolyline(QPointF(x - 4, y - 2), QPointF(x, y + 2), QPointF(x + 4, y - 2))

    def wheelEvent(self, event):
        event.ignore()  # scrolling the page must not change a setting


class Switch(QAbstractButton):
    """An on/off switch."""

    def __init__(self, name):
        super().__init__()
        self.setCheckable(True)
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def sizeHint(self):
        return QSize(40, 24)

    def paintEvent(self, _):
        t, painter = theme.current(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(t.mark if self.hasFocus() else t.muted), 1.5))
        painter.setBrush(QColor(theme.LIME if self.isChecked() else t.raised))
        painter.drawRoundedRect(QRectF(1, 2, 38, 20), 10, 10)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.INK if self.isChecked() else t.text))
        painter.drawEllipse(QPointF(29 if self.isChecked() else 11, 12), 6, 6)


class Rows(QWidget):
    """Settings one below the other: a name on the left, a control on the right."""

    def __init__(self):
        super().__init__()
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(12)
        self._rows = {}

    def add(self, text, field, stretch=False):
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        name = label(text)
        name.setBuddy(field)
        if not field.accessibleName():
            field.setAccessibleName(text)
        layout.addWidget(name)
        if stretch:
            name.setMinimumWidth(90)
            layout.addWidget(field, 1)
        else:
            layout.addStretch()
            layout.addWidget(field)
        self._layout.addWidget(row)
        self._rows[field] = row

    def show_row(self, field, visible):
        self._rows[field].setVisible(visible)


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
                           " border: 1px solid #888; border-radius: 8px; padding: 6px 12px; }"
                           f"QPushButton:focus {{ border: 2px solid {theme.LIME}; }}")

    def _pick(self):
        color = QColorDialog.getColor(self._color, self, self._name)
        if color.isValid():
            self.set_color((color.red(), color.green(), color.blue()))
            self.changed.emit()


class DeviceBar(QWidget):
    """One button per connected device."""

    activated = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Device")
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._group = QButtonGroup(self)
        self._group.idClicked.connect(self.activated)
        self._devices = []

    def clear(self):
        for button in self._group.buttons():
            self._group.removeButton(button)
            self._layout.removeWidget(button)
            button.hide()
            button.deleteLater()
        self._devices = []

    def addItem(self, text, device):
        button = QPushButton(text.removeprefix("Razer "))
        button.setObjectName("device")
        button.setCheckable(True)
        self._group.addButton(button, len(self._devices))
        self._layout.addWidget(button)
        self._devices.append(device)
        if len(self._devices) == 1:
            button.setChecked(True)

    def count(self):
        return len(self._devices)

    def itemText(self, index):
        return self._devices[index]["name"]

    def itemData(self, index):
        return self._devices[index]

    def currentIndex(self):
        return self._group.checkedId()

    def setCurrentIndex(self, index):
        self._group.button(index).setChecked(True)


class BatteryChart(QWidget):
    """Battery level over the last two weeks."""

    SPAN = 14 * 86400

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(150)
        self.points = []

    def set_points(self, points):
        since = time.time() - self.SPAN
        self.points = [p for p in points if p[0] >= since]
        self.setVisible(len(self.points) > 1)
        if len(self.points) > 1:
            self.setAccessibleName(f"Battery history, from {self.points[0][1]}% to {self.points[-1][1]}%")
        self.update()

    def paintEvent(self, _):
        if len(self.points) < 2:
            return
        t, painter = theme.current(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(42, 8, self.width() - 48, self.height() - 32)
        start, end = self.points[0][0], self.points[-1][0]
        for level in (0, 50, 100):
            y = area.bottom() - area.height() * level / 100
            painter.setPen(QPen(QColor(t.line), 1))
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
            painter.setPen(QColor(t.muted))
            painter.drawText(QRectF(0, y - 8, 36, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             f"{level}%")
        path = QPainterPath()
        for i, (when, level, _) in enumerate(self.points):
            x = area.left() + area.width() * (when - start) / max(1, end - start)
            y = area.bottom() - area.height() * level / 100
            path.lineTo(x, y) if i else path.moveTo(x, y)
        painter.setPen(QPen(QColor(t.mark), 2.5))
        painter.drawPath(path)
        painter.setPen(QColor(t.muted))
        labels = QRectF(area.left(), area.bottom() + 5, area.width(), 16)
        painter.drawText(labels, Qt.AlignmentFlag.AlignLeft, time.strftime("%b %d, %H:%M", time.localtime(start)))
        painter.drawText(labels, Qt.AlignmentFlag.AlignRight, time.strftime("%b %d, %H:%M", time.localtime(end)))
