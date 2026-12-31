"""The look of all windows: a few named colours, one typeface and one stylesheet."""

from __future__ import annotations

import contextlib
import math
import re
import sys
from importlib.resources import files
from string import Template

from PySide6.QtCore import QSettings, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QPalette
from PySide6.QtWidgets import QApplication, QFormLayout

# Paper by day, dyed paper in the dark, and the night over which the windows of real money stand in both.
# Red belongs to STOP alone, and nothing is green: a gain and a loss look the same.
COLORS = {
    "light": {"paper": "#f0f1ee", "wash": "#e2e6e8", "ink": "#15264a", "quiet": "#4b5877", "faint": "#7f8799", "line": "#c5cbd3",
              "gold": "#7d5310", "slip": "#15264a", "word": "#f0f1ee", "stop": "#b01e28"},
    "dark": {"paper": "#1c2437", "wash": "#29344e", "ink": "#eff1f3", "quiet": "#b3bed3", "faint": "#7f8ba3", "line": "#3c4865",
             "gold": "#ffdf9f", "slip": "#f0f1ee", "word": "#15264a", "stop": "#b01e28"},
}
COLORS["night"] = COLORS["dark"] | {"paper": "#0d1d38", "wash": "#1a2d4f", "line": "#33456a"}
# The pages of the window itself, as on the phone. A gain and a loss also have a sign and an arrow. Red still belongs to STOP alone.
PAGES = {
    "light": {"ground": "#f0f1ee", "nav": "#e8ebe8", "card": "#e2e6e5", "over": "#d8dfe3", "ink": "#15264a", "soft": "#46546f", "line": "#c5ccd3",
              "edge": "#6f7c94", "fill": "#15264a", "on": "#f0f1ee", "up": "#11705c", "down": "#9a4a2b", "stop": "#d93a43", "pressed": "#b52a33"},
    "night": {"ground": "#070f21", "nav": "#0d1830", "card": "#111f3a", "over": "#1a2b4b", "ink": "#eef2f8", "soft": "#b6c3d8", "line": "#263a5e",
              "edge": "#7689a9", "fill": "#ffdf9e", "on": "#15264a", "up": "#8fe0cb", "down": "#f0b49a", "stop": "#d93a43", "pressed": "#b52a33"},
}
PAGES["dark"] = PAGES["night"] | {"ground": "#1c2437", "nav": "#1c2437", "card": "#29344e", "over": "#33405e", "line": "#3c4865"}  # Play money, also in the dark no night.

# Colours stand as $names; `stylesheet` fills them in.
STYLESHEET = """
QWidget { color: $ink; font-family: $medium; font-size: 16px; }
QMainWindow, QDialog, QMessageBox, QScrollArea { background: $paper; }
QScrollArea { border: none; }
QLabel { background: transparent; border: none; }
QLabel:disabled { color: $faint; }
QToolTip { background: $paper; color: $ink; border: 1px solid $line; padding: 6px 8px; font-size: 14px; }

QMenu { background: $paper; border: 1px solid $line; padding: 8px 0; }
QMenu::item { padding: 8px 36px 8px 24px; }
QMenu::item:selected { background: $wash; }
QMenu::item:disabled { color: $faint; }
QMenu::separator { height: 1px; background: $line; margin: 8px 24px; }

QLabel#large { font-family: $light; font-size: 124px; }
QLabel#line { font-size: 26px; }
QLabel#mark { font-family: $bold; font-size: 18px; }
QLabel#mark[attention="true"] { color: $gold; }
QLabel#eyebrow, QLabel#factName, QLabel#settingsDescription, QLabel#chatSpeaker { color: $quiet; font-size: 14px; }
QLabel#chatSpeaker { font-family: $bold; }

QTabBar { background: transparent; }
QTabBar::tab { background: transparent; color: $quiet; padding: 8px 2px; margin-right: 28px; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: $ink; border-bottom-color: $ink; }
QTabBar::tab:focus { background: $wash; }

/* A button is an underlined word. One in a window may be the slip, and STOP is the seal. */
QPushButton { background: transparent; border: none; border-bottom: 1px solid $ink; padding: 8px 0 5px; margin: 0 6px; }
QPushButton:hover, QPushButton:checked { border-bottom-width: 2px; padding-bottom: 4px; }
QPushButton:focus { background: $wash; border-bottom-width: 2px; padding-bottom: 4px; }
QPushButton:disabled { color: $faint; border-bottom-color: $line; }
QPushButton[first="true"] { margin-left: 0; }
QPushButton#word { border-bottom-color: transparent; }
QPushButton#word:hover, QPushButton#word:checked { border-bottom-color: $ink; }
QPushButton#symbol { border: none; padding: 0; margin: 0; border-radius: 24px; }
QPushButton#symbol:hover { background: $wash; }
QPushButton#symbol:focus { background: $wash; border: 2px solid $ink; }
QPushButton#choice { border: 1px solid $faint; border-radius: 8px; padding: 7px 12px; margin: 0; }
QPushButton#choice:hover { background: $wash; }
QPushButton#choice:focus { border-color: $ink; }
QPushButton#choice:checked { background: $slip; color: $word; border-color: $slip; }
QPushButton#primary { background: $slip; color: $word; border: 2px solid $slip; border-radius: 2px; padding: 12px 28px 13px; margin: 0; font-family: $bold; }
QPushButton#primary:hover { background: $quiet; border-color: $quiet; }
QPushButton#primary:focus { border-color: $gold; }
QPushButton#primary:disabled { background: transparent; color: $faint; border-color: $line; }
QPushButton#stopAgent { background: $stop; color: #ffffff; border: none; border-radius: 9px; padding: 0; margin: 0; min-width: 78px; min-height: 78px; font-family: $bold; font-size: ${seal}px; }
QDialog#popup QPushButton#stopAgent { min-width: ${grown_seal}px; min-height: ${grown_seal}px; font-size: 20px; }
QPushButton#stopAgent:hover, QPushButton#stopAgent:pressed { background: #8f1720; }
QPushButton#stopAgent:disabled { background: $line; color: $quiet; }

QLineEdit, QComboBox, QAbstractSpinBox, QPlainTextEdit, QTextEdit { background: transparent; border: none; border-bottom: 1px solid $faint; padding: 7px 0; min-height: 22px; placeholder-text-color: $quiet; selection-background-color: $ink; selection-color: $paper; }
QLineEdit:hover, QComboBox:hover, QAbstractSpinBox:hover { border-bottom-color: $ink; }
QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus { border-bottom: 2px solid $ink; padding-bottom: 6px; }
QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled { color: $faint; border-bottom-color: $line; }
QPlainTextEdit[readOnly="true"], QTextEdit[readOnly="true"] { border: none; padding: 7px 0; }
QComboBox::drop-down, QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { border: none; background: transparent; width: 24px; }
/* Triangles: a wedge that opens from the arrow's tip. */
QComboBox::down-arrow, QAbstractSpinBox::down-arrow { width: 9px; height: 5px; background: qconicalgradient(cx: 0.5, cy: 1, angle: 0, stop: 0 transparent, stop: 0.175 transparent, stop: 0.18 $quiet, stop: 0.32 $quiet, stop: 0.325 transparent, stop: 1 transparent); }
QAbstractSpinBox::up-arrow { width: 9px; height: 5px; background: qconicalgradient(cx: 0.5, cy: 0, angle: 180, stop: 0 transparent, stop: 0.175 transparent, stop: 0.18 $quiet, stop: 0.32 $quiet, stop: 0.325 transparent, stop: 1 transparent); }
QComboBox QAbstractItemView { background: $paper; border: 1px solid $line; outline: 0; selection-background-color: $wash; selection-color: $ink; }
QCheckBox, QRadioButton { spacing: 10px; padding: 4px 0; }
QCheckBox:focus, QRadioButton:focus { background: $wash; }
QCheckBox:disabled { color: $faint; }
QRadioButton::indicator { width: 10px; height: 10px; padding: 3px; border: 1px solid $ink; border-radius: 9px; background-clip: content; background-origin: content; }
QRadioButton::indicator:checked { background-color: qradialgradient(cx: 0.5, cy: 0.5, radius: 0.5, stop: 0 $ink, stop: 0.85 $ink, stop: 1 transparent); }
QCheckBox::indicator { width: 10px; height: 10px; padding: 3px; border: 1px solid $ink; background-clip: content; background-origin: content; }
QCheckBox::indicator:checked { background-color: $ink; }
QCheckBox::indicator:disabled { border-color: $line; }
QCheckBox#switch::indicator { width: 14px; height: 14px; padding: 3px 19px 3px 3px; border: 1px solid $quiet; border-radius: 11px; }
QCheckBox#switch::indicator:checked { padding: 3px 3px 3px 19px; border-color: $gold; }
QCheckBox#switch::indicator, QCheckBox#switch::indicator:checked:disabled { background-color: qradialgradient(cx: 0.5, cy: 0.5, radius: 0.5, stop: 0 $quiet, stop: 0.9 $quiet, stop: 1 transparent); }
QCheckBox#switch::indicator:checked:enabled { background-color: qradialgradient(cx: 0.5, cy: 0.5, radius: 0.5, stop: 0 $gold, stop: 0.9 $gold, stop: 1 transparent); }
QCheckBox#switch::indicator:disabled { border-color: $line; }
QCheckBox::indicator:checked:disabled { background-color: $faint; }

QTableWidget { background: transparent; border: none; gridline-color: transparent; selection-background-color: $wash; selection-color: $ink; font-size: 15px; }
QTableWidget::item { padding: 8px 6px; border-bottom: 1px solid $line; }
QHeaderView { background: transparent; }
QHeaderView::section { background: $paper; color: $quiet; border: none; border-bottom: 1px solid $faint; padding: 8px 9px; font-size: 14px; }
QListView, QTreeView, QFrame#frame { background: transparent; border: none; outline: 0; selection-background-color: $wash; selection-color: $ink; }
QTreeView::item { padding: 6px 2px; }
QToolButton { background: transparent; border: none; border-bottom: 1px solid $ink; padding: 8px 0 5px; margin-left: 12px; }
QToolButton:focus { background: $wash; }
QToolButton:disabled { color: $faint; border-bottom-color: $line; }
QProgressBar { background: $line; border: none; max-height: 2px; }
QProgressBar::chunk { background: $ink; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 8px; margin: 0; }
QScrollBar::handle { background: $line; border: 2px solid $paper; }
QScrollBar::handle:hover { background: $faint; }
QScrollBar::handle:vertical { min-height: 32px; }
QScrollBar::handle:horizontal { min-width: 32px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QAbstractScrollArea::corner { background: transparent; border: none; }
"""
# The same for the pages of the window. Buttons are real buttons there: one is filled, others have an edge, and quiet ones are words.
PAGE_SHEET = """
QWidget { color: $ink; font-family: $medium; font-size: 16px; }
QWidget#page, QScrollArea { background: $ground; border: none; }
QLabel { background: transparent; }
QLabel#title { font-size: 28px; }
QLabel#group { font-family: $bold; font-size: 18px; }
QLabel#value { font-family: $light; font-size: 56px; }
QLabel#result, QLabel#hero { font-size: 18px; }
QLabel#small, QLabel#settingsDescription { color: $soft; }
QLabel#strong, QLabel#mark { font-family: $bold; }
QLabel:disabled, QLabel#small:disabled, QLabel#strong:disabled { color: $edge; }
QLabel#note { background: $ink; color: $ground; border-radius: 8px; padding: 10px 16px; }
QFrame#card { background: $card; border-radius: 16px; }
QFrame#trouble { background: $card; border: 1px solid $fill; border-radius: 16px; }
QFrame#rule { background: $line; border: none; max-height: 1px; min-height: 1px; }
QPushButton { background: transparent; color: $ink; border: 2px solid transparent; border-radius: 8px; margin: 0; padding: 0 14px; min-height: ${tall}px; min-width: ${wide}px; }
QPushButton:hover { background: $over; }
QPushButton:focus { border-color: $fill; }
QPushButton:disabled { color: $edge; }
QPushButton#outlined { border: 1px solid $edge; padding: 1px 15px; }
QPushButton#outlined:focus { border: 2px solid $fill; padding: 0 14px; }
QPushButton#filled { background: $fill; color: $on; font-family: $bold; }
QPushButton#filled:hover { background: $ink; }
QPushButton#filled:focus { border-color: $ink; }
QPushButton#filled:disabled { background: $over; color: $soft; }
QPushButton#symbol { min-width: ${tall}px; max-width: ${tall}px; padding: 0; }
QPushButton#chip { border: 1px solid $edge; border-radius: 8px; padding: 0 11px; min-width: 0; min-height: ${chip}px; }
QPushButton#chip:checked { background: $over; border-color: $fill; }
QPushButton#chip:focus { border: 2px solid $ink; padding: 0 10px; }
QPushButton#plain, QPushButton#plain:disabled { color: $fill; font-family: $bold; padding: 0 4px; min-width: 0; min-height: ${chip}px; }
QPushButton#row { border-radius: 8px; padding: 0; min-width: 0; text-align: left; }
QPushButton#stop { background: $stop; color: #ffffff; font-family: $bold; font-size: 18px; padding: 0; min-width: ${stop_wide}px; min-height: ${stop_tall}px; }
QPushButton#stop:hover, QPushButton#stop:pressed { background: $pressed; }
QPushButton#stop:focus { border-color: #ffffff; }
QLineEdit { background: transparent; border: 1px solid $edge; border-radius: 8px; padding: 0 12px; min-height: ${tall}px; selection-background-color: $ink; selection-color: $ground; }
QLineEdit:focus { border: 2px solid $fill; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 0; }
QScrollBar::handle { background: $edge; border: none; border-radius: 4px; }
QScrollBar::handle:vertical { min-height: 32px; }
"""
# The packed typeface in three weights; the system's own faces stand in for letters that it lacks, or for all of it.
FACES = {"light": "'Grande Light', 'Segoe UI Light', 'Segoe UI'", "medium": "'Grande Medium', 'Segoe UI'",
         "bold": "'Grande Bold', 'Segoe UI Semibold', 'Segoe UI'"}


def text_scale():
    """How much larger Windows is asked to show text (Settings, Accessibility, Text size): 1 to 2.25."""
    settings = QSettings(r"HKEY_CURRENT_USER\Software\Microsoft\Accessibility", QSettings.Format.NativeFormat)
    return min(2.25, max(1, int(settings.value("TextScaleFactor", 100)) / 100)) if sys.platform == "win32" else 1


def _sheet(template, names):
    larger = text_scale()
    text = re.sub(r"(?<=font-size: )\d+", lambda size: str(round(int(size[0]) * larger)), template)
    return Template(text).substitute(FACES | names)


def stylesheet(theme):
    """The one stylesheet in the colours of a theme."""
    return _sheet(STYLESHEET, COLORS[theme] | {"seal": min(25, round(20 * text_scale())), "grown_seal": grown(78)})  # STOP must fit its seal.


def page_sheet(theme):
    """The stylesheet of a page of the window; Qt counts the edge of a button beside its height."""
    return _sheet(PAGE_SHEET, PAGES[theme] | {"tall": grown(40) - 4, "wide": grown(96) - 32, "chip": grown(34) - 2, "stop_wide": grown(112) - 4, "stop_tall": grown(48) - 4})


def grown(pixels):
    """A length that holds text and so grows with it."""
    return round(pixels * text_scale())


def appearance_settings():
    return QSettings("GRANDEAlpha", "Appearance")


def saved_theme():
    value = appearance_settings().value("theme", "light")
    return value if value in ("light", "dark") else "light"


def current_theme():
    app = QApplication.instance()
    return (app.property("grandeTheme") if app else None) or "light"


def color(name):
    """A named colour of the current theme."""
    return COLORS[current_theme()][name]


def load_fonts():
    """Make the packed typeface known, once. Without it everything still works in the system's own."""
    app = QApplication.instance()
    if app.property("grandeFonts"):
        return
    app.setProperty("grandeFonts", True)
    for weight in ("light", "medium", "bold"):
        with contextlib.suppress(OSError):
            QFontDatabase.addApplicationFontFromData(files("grande_alpha.assets").joinpath("fonts", f"{weight}.ttf").read_bytes())


def large_font(text, width, height=None):
    """The light face for the one large thing, as large as it fits into this room. Windows rounds the letters, so it measures twice."""
    font, size = QFont(["Grande Light", "Segoe UI Light", "Segoe UI"]), 100
    font.setPixelSize(size)
    room = QFontMetricsF(font).size(0, text)  # With what the last letter reaches beyond its own width.
    font.setPixelSize(max(14, int(min(math.inf if height is None else size * height / room.height(), size * width / max(1, room.width())))))
    while font.pixelSize() > 14 and QFontMetricsF(font).size(0, text).width() > width:
        font.setPixelSize(font.pixelSize() - 1)
    return font


def ink_below(font, text):
    """From the top of a label to the lowest ink of its one line: below the line where a letter such as "g" hangs."""
    metrics = QFontMetricsF(font)
    return round(metrics.ascent() + max(0, metrics.tightBoundingRect(text).bottom()))


def apply_application_theme(theme):
    if theme not in ("light", "dark"):
        raise ValueError("Unknown appearance theme")
    app = QApplication.instance()
    load_fonts()
    app.setProperty("grandeTheme", theme)
    palette = QPalette(app.palette())
    for role, name in {
        "Window": "paper", "WindowText": "ink", "Base": "paper", "AlternateBase": "paper", "Text": "ink", "Button": "paper",
        "ButtonText": "ink", "Highlight": "wash", "HighlightedText": "ink", "ToolTipBase": "paper", "ToolTipText": "ink",
        "PlaceholderText": "quiet", "Link": "ink",
    }.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(color(name)))
    app.styleHints().setColorScheme(getattr(Qt.ColorScheme, theme.title()))  # The title bars of Windows follow.
    app.setPalette(palette)
    app.setStyleSheet(stylesheet(theme))


def fit_screen(window, width, height):
    """Open at this size, roomier for larger text, but never larger than the screen leaves beside a title bar. So is its least size."""
    room, larger = window.screen().availableGeometry().size() - QSize(20, 50), (1 + text_scale()) / 2
    least = window.property("least") or window.minimumSize()
    window.setProperty("least", least)
    window.setMinimumSize((least * larger).boundedTo(room))
    window.resize((QSize(width, height) * larger).boundedTo(room))


def level_labels(form: QFormLayout, *, beside: bool) -> None:
    """Centre each label on its field; Qt sets a label that stands beside a taller field too high."""
    for row in range(form.rowCount()):
        label, field = (form.itemAt(row, role) for role in (QFormLayout.ItemRole.LabelRole, QFormLayout.ItemRole.FieldRole))
        if label is not None and field is not None and field.widget() is not None:
            field.widget().ensurePolished()
            level = beside and not field.hasHeightForWidth()  # A text that wraps has no height of its own.
            label.widget().setMinimumHeight(field.sizeHint().height() if level else 0)
