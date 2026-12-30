"""Colors and the style sheet. Black, off-white, and lime as a small accent."""

from dataclasses import dataclass

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication

LIME, INK = "#B8FF3D", "#0B0B0B"  # text on lime is always ink


@dataclass(frozen=True)
class Theme:
    page: str
    card: str
    raised: str
    line: str
    text: str
    muted: str
    mark: str      # lines and small text in the accent color
    danger: str
    device: str    # body of the drawn device
    device_edge: str


DARK = Theme(page="#121212", card="#1B1B1B", raised="#272727", line="#353535", text="#F2F2F0", muted="#A3A39F",
             mark=LIME, danger="#FF8A8A", device="#202020", device_edge="#4A4A48")
LIGHT = Theme(page="#F2F2F0", card="#FFFFFF", raised="#E7E6E1", line="#D5D4CD", text=INK, muted="#5F5F5B",
              mark="#4C7A00", danger="#B3261E", device="#E3E2DC", device_edge="#A9A8A0")


def current() -> Theme:
    """The theme that fits the system appearance."""
    return DARK if QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark else LIGHT


def style_sheet(t: Theme) -> str:
    return f"""
    QWidget {{ color: {t.text}; font-size: 13px; }}
    QMainWindow, QDialog, #page {{ background: {t.page}; }}
    QLabel {{ background: transparent; }}
    #card {{ background: {t.card}; border: 1px solid {t.line}; border-radius: 12px; }}
    #heading {{ font-size: 17px; font-weight: 600; }}
    #big {{ font-size: 40px; font-weight: 600; }}
    #muted {{ color: {t.muted}; }}
    #error {{ color: {t.danger}; }}
    #ok {{ color: {t.muted}; }}
    #divider {{ background: {t.line}; border: none; max-height: 1px; }}

    QPushButton, QToolButton {{ background: {t.raised}; border: 1px solid transparent; border-radius: 8px;
        padding: 7px 14px; }}
    QPushButton:hover, QToolButton:hover {{ border-color: {t.muted}; }}
    QPushButton:pressed, QToolButton:pressed {{ background: {t.line}; }}
    QPushButton:focus, QToolButton:focus {{ border: 2px solid {t.mark}; padding: 6px 13px; }}
    QPushButton:disabled, QToolButton:disabled {{ color: {t.muted}; }}
    QPushButton#primary, QPushButton#device:checked, QPushButton#chip:checked {{ background: {LIME}; color: {INK}; }}
    QPushButton#primary:hover {{ background: #C8FF69; }}
    QPushButton#device {{ font-size: 14px; padding: 9px 16px; }}
    QPushButton#chip {{ padding: 5px 11px; }}
    QPushButton#tab {{ background: transparent; border: none; border-bottom: 2px solid transparent; border-radius: 0;
        padding: 9px 4px; margin: 0 14px; color: {t.muted}; font-size: 14px; }}
    QPushButton#tab:hover, QPushButton#tab:checked {{ color: {t.text}; }}
    QPushButton#tab:checked {{ border-bottom-color: {t.mark}; }}
    QPushButton#tab:focus {{ color: {t.mark}; }}
    QToolButton#small {{ padding: 5px 12px; }}
    QToolButton::menu-indicator {{ image: none; }}

    QComboBox, QSpinBox, QLineEdit, QListWidget, QPlainTextEdit {{
        background: {t.raised}; border: 1px solid transparent;
        border-radius: 8px; padding: 6px 10px; min-height: 18px;
        selection-background-color: {LIME}; selection-color: {INK}; }}
    QComboBox:hover, QSpinBox:hover, QLineEdit:hover {{ border-color: {t.muted}; }}
    QComboBox:focus, QSpinBox:focus, QLineEdit:focus, QListWidget:focus, QPlainTextEdit:focus {{
        border: 2px solid {t.mark};
        padding: 5px 9px; }}
    QComboBox::drop-down {{ border: none; width: 26px; }}
    QComboBox::down-arrow {{ image: none; }}
    QComboBox QAbstractItemView {{ background: {t.card}; border: 1px solid {t.line}; padding: 4px;
        selection-background-color: {LIME}; selection-color: {INK}; outline: none; }}
    QMenu {{ background: {t.card}; border: 1px solid {t.line}; padding: 5px; }}
    QMenu::item {{ padding: 6px 18px; border-radius: 5px; }}
    QMenu::item:selected {{ background: {LIME}; color: {INK}; }}
    QMenu::separator {{ height: 1px; background: {t.line}; margin: 5px 8px; }}

    QSlider::groove:horizontal {{ height: 4px; background: {t.line}; border-radius: 2px; }}
    QSlider::sub-page:horizontal {{ background: {t.mark}; border-radius: 2px; }}
    QSlider::handle:horizontal {{ background: {t.text}; width: 16px; margin: -6px 0; border-radius: 8px; }}
    QSlider::handle:horizontal:focus {{ background: {t.mark}; }}
    QScrollArea {{ background: transparent; border: none; }}
    QTableWidget {{ background: {t.card}; border: 1px solid {t.line}; border-radius: 8px; gridline-color: {t.line}; }}
    QHeaderView::section {{ background: {t.card}; border: none; padding: 6px; color: {t.muted}; }}
    QToolTip {{ background: {t.card}; color: {t.text}; border: 1px solid {t.line}; }}
    """
