"""Drawings of the devices. Buttons on them can be clicked, or reached with Tab and Space."""

from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QToolTip, QWidget

from open_razer import onboard
from open_razer.ui import theme


class Drawing(QWidget):
    """Base class: keeps the selected button and turns clicks into `selected`."""

    selected = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.functions, self.current, self.hover, self.interactive = {}, None, None, True
        self._glow, self._rainbow = None, False
        self._areas = {}  # button -> list of QRectF

    def set_functions(self, device, functions, texts, shift=0):
        """`functions` and `texts` belong to the buttons plus `shift`, the layer that is shown."""
        self.device, self.shift, self._texts = device, shift, texts
        self.functions = {b & 0xFF: f for b, f in functions.items() if b & onboard.SHIFT == shift}
        self._names = onboard.layout(device)["names"]
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._announce()
        self.update()

    def set_glow(self, rgb, rainbow=False):
        """Show one color, all colors, or (with None) no lights."""
        self._glow, self._rainbow = QColor(*rgb) if rgb else None, rainbow
        self.update()

    def glow(self, part=0.3):
        """Color of the lights at a place between 0 (left) and 1 (right), or None."""
        return QColor.fromHsvF(part % 1, 0.75, 0.95) if self._rainbow else self._glow

    def select(self, button):
        self.current = button
        self._announce()
        self.update()
        self.selected.emit(button)

    def _announce(self):
        if self.current in self.functions:
            self.setAccessibleName(f"{self._names[self.current]}: {self._text(self.current)}. "
                                   "Use the arrow keys for other buttons.")
        else:
            self.setAccessibleName("Buttons of the device")

    def _text(self, button):
        return self._texts[button | self.shift]

    def _changed(self, button):
        return self.functions[button] != onboard.factory(self.device, button | self.shift)

    def _at(self, position):
        if not self.interactive:
            return None
        return next((b for b, areas in self._areas.items() if any(a.contains(position) for a in areas)), None)

    def mousePressEvent(self, event):
        button = self._at(event.position())
        if button is not None:
            self.select(button)

    def mouseMoveEvent(self, event):
        button = self._at(event.position())
        if button != self.hover:
            self.hover = button
            self.setCursor(Qt.CursorShape.PointingHandCursor if button is not None else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            button = self._at(QPointF(event.pos()))
            if button is None:
                QToolTip.hideText()
            else:
                QToolTip.showText(event.globalPos(), f"{self._names[button]}: {self._text(button)}", self)
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        steps = {Qt.Key.Key_Right: 1, Qt.Key.Key_Down: 1, Qt.Key.Key_Left: -1, Qt.Key.Key_Up: -1}
        order = list(self._areas)
        if self.interactive and order and event.key() in steps:
            at = order.index(self.current) if self.current in order else min(0, -steps[event.key()])
            self.select(order[(at + steps[event.key()]) % len(order)])
        else:
            super().keyPressEvent(event)


class MouseDrawing(Drawing):
    # button: (side of its caption, height of the caption, anchor on the 200 x 340 body)
    CAPTIONS = {0x05: (-1, 128, (6, 128)), 0x04: (-1, 182, (6, 170)), 0x39: (-1, 236, (18, 205)),
                0x02: (1, 40, (160, 60)), 0x09: (1, 94, (100, 60)), 0x03: (1, 148, (100, 78)),
                0x0A: (1, 202, (100, 96)), 0x60: (1, 256, (100, 138))}

    def __init__(self):
        super().__init__()
        self.setMinimumSize(300, 340)

    def paintEvent(self, _):
        t, painter = theme.current(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        captions = bool(self.functions)
        scale = min(self.height() / 372, self.width() / (588 if captions else 260), 1.35)
        painter.translate(self.width() / 2, self.height() / 2)
        painter.scale(scale, scale)
        painter.translate(-100, -170)
        place = painter.transform()

        body = QPainterPath()
        body.moveTo(100, 4)
        body.cubicTo(160, 4, 186, 40, 188, 110)
        body.cubicTo(189, 160, 198, 200, 196, 246)
        body.cubicTo(193, 306, 152, 336, 100, 336)
        body.cubicTo(48, 336, 7, 306, 4, 246)
        body.cubicTo(2, 200, 11, 160, 12, 110)
        body.cubicTo(14, 40, 40, 4, 100, 4)
        edge = QPen(QColor(t.device_edge), 1.6)
        painter.setPen(edge)
        painter.setBrush(QColor(t.device))
        painter.drawPath(body)
        painter.drawPolyline(QPointF(100, 4), QPointF(100, 36))
        seam = QPainterPath(QPointF(13, 150))
        seam.cubicTo(60, 172, 140, 172, 187, 150)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(seam)
        painter.setBrush(QColor(t.raised))
        painter.drawRoundedRect(QRectF(88, 36, 24, 82), 12, 12)
        parts = {0x03: QRectF(93, 50, 14, 52), 0x60: QRectF(90, 126, 20, 24), 0x05: QRectF(3, 108, 12, 38),
                 0x04: QRectF(1, 150, 12, 38), 0x39: QRectF(14, 196, 13, 22)}
        for button, rect in parts.items():
            lit = button in (self.current, self.hover) and captions
            painter.setBrush(QColor(theme.LIME) if lit else self.glow() if button == 0x03 and self.glow()
                             else QColor(t.device_edge if button == 0x03 else t.raised))
            painter.drawRoundedRect(rect, 5, 5)
        if not captions:
            return

        self._areas = {b: [place.mapRect(rect.adjusted(-5, -3, 5, 3))] for b, rect in parts.items()}
        font = painter.font()
        for button, (side, y, anchor) in self.CAPTIONS.items():
            active, width = button in (self.current, self.hover), 172
            box = QRectF(-190 if side < 0 else 218, y - 22, width, 44)
            painter.setPen(QPen(QColor(t.mark if active else t.device_edge), 2 if active else 1))
            inner = box.right() if side < 0 else box.left()
            painter.drawPolyline(QPointF(inner, y), QPointF(inner - side * 12, y), QPointF(*anchor))
            painter.setBrush(QColor(t.card))
            painter.drawRoundedRect(box, 9, 9)
            painter.setPen(QColor(t.muted))
            font.setPixelSize(11)
            painter.setFont(font)
            text = box.adjusted(12, 5, -8, -4)
            painter.drawText(text, Qt.AlignmentFlag.AlignTop, self._names[button])
            painter.setPen(QColor(t.mark if self._changed(button) else t.text))
            font.setPixelSize(13)
            painter.setFont(font)
            value = painter.fontMetrics().elidedText(self._text(button), Qt.TextElideMode.ElideRight, int(text.width()))
            painter.drawText(text, Qt.AlignmentFlag.AlignBottom, value)
            self._areas.setdefault(button, []).append(place.mapRect(box))


class KeyboardDrawing(Drawing):
    """The keys of an onboard layout, or a plain keyboard for other models."""

    PLAIN = [(i, "", col, row, 1, 1) for i, (row, col) in enumerate((r, c) for r in range(5) for c in range(15))]

    def __init__(self, keys=None):
        super().__init__()
        self.keys = keys or self.PLAIN
        self.setMinimumSize(320, 150)

    def paintEvent(self, _):
        t, painter = theme.current(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        left, top = min(k[2] for k in self.keys) - 0.5, min(k[3] for k in self.keys) - 0.5
        right, bottom = max(k[2] + k[4] for k in self.keys) + 0.5, max(k[3] + k[5] for k in self.keys) + 0.5
        unit = min(self.width() / (right - left), self.height() / (bottom - top), 46)
        painter.translate((self.width() - unit * (right - left)) / 2, (self.height() - unit * (bottom - top)) / 2)
        origin = painter.transform()
        painter.setPen(QPen(QColor(t.device_edge), 1.5))
        painter.setBrush(QColor(t.device))
        painter.drawRoundedRect(QRectF(1, 1, unit * (right - left) - 2, unit * (bottom - top) - 2), 10, 10)
        self._areas = {}
        font = painter.font()
        for button, name, x, y, w, h in self.keys:
            rect = QRectF((x - left) * unit + 1.2, (y - top) * unit + 1.2, w * unit - 2.4, h * unit - 2.4)
            locked = button not in self.functions
            active = button in (self.current, self.hover) and not locked
            changed = not locked and self._changed(button)
            painter.setPen(QPen(QColor(t.mark if changed else t.line), 1.6 if changed else 1))
            painter.setBrush(QColor(theme.LIME) if active else QColor(t.raised))
            painter.drawRoundedRect(rect, 4, 4)
            glow = self.glow((x - left) / (right - left))
            if glow and not active:
                painter.setPen(QPen(glow, 1.6))
                painter.drawLine(rect.bottomLeft() + QPointF(5, -2.5), rect.bottomRight() + QPointF(-5, -2.5))
            painter.setPen(QColor(theme.INK if active else t.muted if locked and self.functions else t.text))
            font.setPixelSize(max(7, int(unit * (0.36 if len(name) < 3 else 0.27))))
            painter.setFont(font)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, name)
            if not locked:
                self._areas[button] = [origin.mapRect(rect)]


class PlainDrawing(Drawing):
    """Mats, headsets and docks: just a shape with the lights."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(240, 200)

    def paintEvent(self, _):
        t, painter = theme.current(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = min(self.width(), self.height()) * 0.55
        painter.setPen(QPen(self.glow() or QColor(t.device_edge), 5))
        painter.setBrush(QColor(t.device))
        painter.drawRoundedRect(QRectF((self.width() - size) / 2, (self.height() - size) / 2, size, size), 26, 26)


def drawing_for(device) -> Drawing:
    if device["type"] == "mouse":
        return MouseDrawing()
    if device["type"] in ("keyboard", "keypad", "laptop"):
        return KeyboardDrawing((onboard.layout(device) or {}).get("keys"))
    return PlainDrawing()
