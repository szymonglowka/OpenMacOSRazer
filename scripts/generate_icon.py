#!/usr/bin/env python3
"""Draw the logo files in resources/logo and the app icon from one set of shapes.

Usage: python scripts/generate_icon.py   (needs PyQt6, and iconutil from macOS)
"""

import subprocess
import tempfile
from pathlib import Path

from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen
from PyQt6.QtSvg import QSvgRenderer

RESOURCES = Path(__file__).resolve().parent.parent / "resources"
WIDTH, HEIGHT = 44, 62.3  # size of the mark

# Left halves in a 44 x 62.3 box, with the color of the left and of the mirrored right half (None: the wheel)
SHAPES = [
    ("#B8FF3D", "#8FD11F", [(21, 0), (11, 3), (3, 10.5), (0.4, 18.5), (17.4, 28.3), (17.4, 8.6), (21, 5.8)]),
    ("#B8FF3D", "#8FD11F", [(0, 21.8), (0, 31), (22, 43.7), (22, 34.5)]),
    (None, None, [(22, 9.2), (19.6, 11), (19.6, 21.8), (22, 23.2)]),
    ("#A3A39F", "#6E6E6B", [(0, 34.3), (22, 47), (22, 53), (0, 40.3)]),
    ("#6A6A67", "#454543", [(0, 43.6), (22, 56.3), (22, 62.3), (0, 49.6)]),
]
LETTERS = {  # strokes on a 10 x 14 grid
    "O": "M0 2.5L2.5 0H7.5L10 2.5V11.5L7.5 14H2.5L0 11.5Z", "P": "M0 15.7V0H7.5L10 2.5V6L7.5 8.5H0",
    "E": "M11.7 0H0V14H11.7M0 7H9", "N": "M0 15.7V0H7.5L10 2.5V15.7",
    "R": "M0 15.7V0H7.5L10 2.5V5.5L7.5 8H0M5 8L10 12.4V15.7",
    "A": "M0 15.7V2.5L2.5 0H7.5L10 2.5V15.7M0 9H10", "Z": "M-1.7 0H10V3L0 11V14H11.7",
}


def mark(wheel=("#F2F2F0", "#C9C9C6")):
    def path(color, points):
        return f'<path fill="{color}" d="M{"L".join(f"{x:g} {y:g}" for x, y in points)}Z"/>'
    return "".join(path(left or wheel[0], points) + path(right or wheel[1], [(WIDTH - x, y) for x, y in points])
                   for left, right, points in SHAPES)


def svg(width, height, content):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:g} {height:g}" role="img">'
            f'<title>Open Razer</title>{content}</svg>\n')


def wordmark(color, wheel):
    strokes, x = [], 0
    for letter in "OPEN RAZER":
        if letter != " ":
            strokes.append(f'<path transform="translate({x + 1.7:g} 1.7)" d="{LETTERS[letter]}"/>')
        x = round(x + (15.8 if letter != " " else 8), 1)
    text = f'<g fill="none" stroke="{color}" stroke-width="3.4">{"".join(strokes)}</g>'
    return svg(58 + (x - 2.4) * 1.6, HEIGHT, mark(wheel) + f'<g transform="translate(58 17.2) scale(1.6)">{text}</g>')


def icon(size):
    """The mark on a black tile, with the margins that macOS uses."""
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    margin = size * (0.1 if size > 32 else 0.03)
    tile = QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
    painter.setPen(QPen(QColor("#333331"), max(1, size * 0.006)))
    painter.setBrush(QColor("#080808"))
    painter.drawRoundedRect(tile, tile.width() * 0.225, tile.width() * 0.225)
    height = tile.height() * (0.7 if size > 32 else 0.8)
    width = height * WIDTH / HEIGHT
    renderer = QSvgRenderer(QByteArray(svg(WIDTH, HEIGHT, mark()).encode()))
    renderer.render(painter, QRectF((size - width) / 2, (size - height) / 2, width, height))
    painter.end()
    return image


def main():
    app = QGuiApplication([])  # noqa: F841 - Qt needs it for drawing
    logo = RESOURCES / "logo"
    logo.mkdir(exist_ok=True)
    (logo / "mark.svg").write_text(svg(WIDTH, HEIGHT, mark()))
    (logo / "logo-dark.svg").write_text(wordmark("#F2F2F0", ("#F2F2F0", "#C9C9C6")))
    (logo / "logo-light.svg").write_text(wordmark("#080808", ("#454543", "#080808")))
    icon(512).save(str(logo / "icon.png"))
    with tempfile.TemporaryDirectory() as folder:
        iconset = Path(folder) / "AppIcon.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            icon(size).save(str(iconset / f"icon_{size}x{size}.png"))
            icon(size * 2).save(str(iconset / f"icon_{size}x{size}@2x.png"))
        subprocess.run(["iconutil", "--convert", "icns", str(iconset), "--output", str(RESOURCES / "AppIcon.icns")],
                       check=True)


if __name__ == "__main__":
    main()
