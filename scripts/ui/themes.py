"""The one application stylesheet, written in light colors, and its dark counterpart."""

from __future__ import annotations

import re

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QFormLayout, QTableWidget

# Every light color used by the stylesheet or by painted widgets, and its dark equivalent.
DARK_COLORS = {
    "#f1f3f5": "#0b1118", "#ffffff": "#14212c", "#27343e": "#e3ebf1",
    "#19252e": "#eef3f7", "#5c6c77": "#9fb2c0", "#17242c": "#eef3f7",
    "#825a12": "#ffd27a", "#fff5de": "#2b2315", "#d8b87b": "#6f5727",
    "#e1e6e9": "#2b3c49", "#627580": "#a3b5c2", "#5f6f7a": "#a7b8c6",
    "#1ca97a": "#40ce9b", "#425460": "#dbe5ed", "#dce3e7": "#314858",
    "#e9f5f0": "#193c32", "#87c9ae": "#3c8065", "#f0f2f4": "#17232c",
    "#929da4": "#899aa6", "#e2e7eb": "#293a47", "#deebe5": "#1b332c",
    "#78938a": "#8cab9d", "#526771": "#b1c4d1", "#f8fafb": "#101b24",
    "#d4dfe4": "#344957", "#43535f": "#c4d3de", "#edf0f2": "#263946",
    "#e0f2eb": "#204d3e", "#f0f3f5": "#243642", "#5a6a75": "#a0b5c4",
    "#edf1f3": "#15232d", "#bcc9cf": "#4c6779", "#e6ecef": "#344957",
    "#e7ebee": "#344957", "#25323a": "#dce8f0", "#127350": "#40ce9b",
    "#a83f57": "#ff91a9", "#8a6118": "#e9bd69", "#7652b4": "#b39ae0", "#566e7c": "#a8c3d4",
    "#246b9b": "#65b9ff",
}

STYLESHEET = """
QWidget { color: #27343e; font-family: 'Segoe UI', 'Arial'; font-size: 10pt; }
QMainWindow, QDialog, QMessageBox, QScrollArea, QWidget#agentCanvas { background: #f1f3f5; }
QScrollArea { border: none; }
QLabel { background: transparent; border: none; }
QLabel:disabled { color: #929da4; }
QToolTip { background: #ffffff; color: #27343e; border: 1px solid #d4dfe4; }

QMenuBar { background: #ffffff; border-bottom: 1px solid #dce3e7; padding: 2px 5px; }
QMenuBar::item { background: transparent; padding: 6px 10px; border-radius: 4px; }
QMenuBar::item:selected { background: #e9f5f0; }
QMenu { background: #ffffff; border: 1px solid #d4dfe4; padding: 5px; }
QMenu::item { padding: 7px 34px 7px 24px; border-radius: 4px; }
QMenu::item:selected { background: #e0f2eb; }
QMenu::item:disabled { color: #929da4; }
QMenu::separator { height: 1px; background: #dce3e7; margin: 5px 8px; }

QLabel#dashboardTitle { font-family: 'Menlo', 'Consolas', monospace; font-size: 20pt; font-weight: 800; color: #19252e; }
QLabel#eyebrow { color: #5c6c77; font-family: 'Menlo', 'Consolas', monospace; font-size: 9pt; letter-spacing: 2px; }
QLabel#sectionTitle { color: #5f6f7a; font-family: 'Menlo', 'Consolas', monospace; font-size: 10pt; font-weight: 600; letter-spacing: 2px; }
QLabel#metricValue { font-family: 'Menlo', 'Consolas', monospace; font-size: 25pt; font-weight: 700; color: #17242c; }
QLabel#metricCaption { color: #627580; font-size: 9pt; }
QLabel#dialogTitle { font-size: 12pt; font-weight: 650; }
QLabel#cardTitle { color: #627580; font-size: 9pt; }
QLabel#cardValue { font-weight: 650; }
QLabel#settingsDescription { color: #526771; }
QLabel#deskHeartbeat { color: #127350; font-weight: 600; }
QLabel#deskHeartbeat[attention="true"] { color: #825a12; }
QLabel#validationWarning { color: #825a12; background: #fff5de; border: 1px solid #d8b87b; border-radius: 6px; padding: 8px; }

QFrame#dashboardPanel, QFrame#card { background: #ffffff; border: 1px solid #e1e6e9; border-radius: 8px; }
QGroupBox { background: #ffffff; border: 1px solid #dce3e7; border-radius: 7px; margin-top: 16px; padding: 16px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; color: #526771; }
QTabWidget::pane { border: 1px solid #d4dfe4; }
QTabBar::tab { background: #ffffff; padding: 7px 14px; border: 2px solid transparent; }
QTabBar::tab:selected { background: #e0f2eb; color: #127350; }
QTabBar::tab:focus { border-color: #246b9b; }

QPushButton { background: #ffffff; color: #425460; border: 1px solid #dce3e7; border-radius: 6px; padding: 9px 14px; font-size: 9pt; font-weight: 600; min-height: 18px; }
QPushButton:hover, QPushButton:checked { background: #e9f5f0; border-color: #87c9ae; }
QPushButton:focus { border: 2px solid #246b9b; padding: 8px 13px; }
QPushButton:disabled { background: #f0f2f4; color: #929da4; border-color: #e2e7eb; }
QPushButton#primary { background: #107a57; border-color: #107a57; color: white; }
QPushButton#primary:focus { border-color: #17242c; }
QPushButton#primary:disabled { background: #deebe5; color: #78938a; border-color: #deebe5; }
QPushButton#stopAgent { border-color: #a83f57; color: #a83f57; }
QPushButton#stopAgent:disabled { border-color: #e2e7eb; color: #929da4; }
QPushButton#rangeButton { padding: 3px 8px; min-height: 15px; font-size: 8pt; }

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit { background: #f8fafb; border: 1px solid #d4dfe4; border-radius: 4px; padding: 7px; min-height: 20px; }
QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled { background: #f0f2f4; color: #929da4; }
QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus { border-color: #246b9b; }
QComboBox::drop-down, QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { border: none; background: transparent; width: 24px; }
/* Triangles: a wedge that opens from the arrow's tip. */
QComboBox::down-arrow, QAbstractSpinBox::down-arrow { width: 9px; height: 5px; background: qconicalgradient(cx: 0.5, cy: 1, angle: 0, stop: 0 transparent, stop: 0.175 transparent, stop: 0.18 #5a6a75, stop: 0.32 #5a6a75, stop: 0.325 transparent, stop: 1 transparent); }
QAbstractSpinBox::up-arrow { width: 9px; height: 5px; background: qconicalgradient(cx: 0.5, cy: 0, angle: 180, stop: 0 transparent, stop: 0.175 transparent, stop: 0.18 #5a6a75, stop: 0.32 #5a6a75, stop: 0.325 transparent, stop: 1 transparent); }
QComboBox QAbstractItemView { background: #ffffff; border: 1px solid #d4dfe4; outline: 0; selection-background-color: #e0f2eb; selection-color: #17242c; }
QCheckBox { spacing: 8px; border: 1px solid transparent; }
QCheckBox:focus { border-color: #246b9b; }
QCheckBox::indicator:unchecked { background: #f8fafb; border: 1px solid #5f6f7a; border-radius: 3px; }
QCheckBox::indicator:unchecked:disabled { background: #f0f2f4; border-color: #d4dfe4; }

QTableWidget { background: #ffffff; alternate-background-color: #f8fafb; color: #43535f; border: none; gridline-color: #edf0f2; selection-background-color: #e0f2eb; selection-color: #17242c; font-family: 'Menlo', 'Consolas', monospace; font-size: 9pt; }
QTableWidget::item { padding: 8px 5px; border-bottom: 1px solid #f0f3f5; }
QHeaderView::section { background: #f8fafb; color: #5a6a75; border: none; padding: 9px 5px; font-size: 8pt; }
QScrollBar:vertical { background: #edf1f3; width: 8px; margin: 0; }
QScrollBar::handle:vertical { background: #bcc9cf; min-height: 30px; border-radius: 4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: #edf1f3; height: 8px; margin: 0; }
QScrollBar::handle:horizontal { background: #bcc9cf; min-width: 30px; border-radius: 4px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QWidget#chatMessages, QWidget#chatMessageRow, QScrollArea#chatTranscript { background: transparent; border: none; }
QLabel#chatTitle { font-size: 16pt; font-weight: 750; letter-spacing: 1px; }
QLabel#chatSpeaker { font-size: 8pt; font-weight: 650; color: #5a6a75; }
QLabel#chatEmpty { color: #5a6a75; padding: 12px; }
QFrame#chatBubble { background: #f8fafb; border: 1px solid #e1e6e9; border-radius: 12px; }
QFrame#chatBubble[speaker="user"] { background: #e0f2eb; border-color: #87c9ae; }
"""


def appearance_settings():
    return QSettings("GRANDEAlpha", "Appearance")


def saved_theme():
    value = appearance_settings().value("theme", "light")
    return value if value in ("light", "dark") else "light"


def current_theme():
    app = QApplication.instance()
    return (app.property("grandeTheme") if app else None) or "light"


def color(value):
    """The current theme's version of a light color."""
    return DARK_COLORS.get(value, value) if current_theme() == "dark" else value


def apply_application_theme(theme):
    if theme not in ("light", "dark"):
        raise ValueError("Unknown appearance theme")
    app = QApplication.instance()
    app.setProperty("grandeTheme", theme)
    palette = QPalette(app.palette())
    for role, value in {
        "Window": "#f1f3f5", "WindowText": "#27343e", "Base": "#f8fafb",
        "AlternateBase": "#ffffff", "Text": "#27343e", "Button": "#ffffff",
        "ButtonText": "#425460", "Highlight": "#e0f2eb", "HighlightedText": "#17242c",
        "ToolTipBase": "#ffffff", "ToolTipText": "#27343e", "Link": "#246b9b",
    }.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(color(value)))
    app.setPalette(palette)
    app.setStyleSheet(re.sub(r"#[0-9a-f]{6}\b", lambda match: color(match.group()), STYLESHEET))


def fit_screen(window, width, height):
    """Open at this size, or smaller where the screen has no room for it and its title bar."""
    room = window.screen().availableGeometry()
    window.resize(min(width, room.width() - 20), min(height, room.height() - 50))


def level_labels(form: QFormLayout, *, beside: bool) -> None:
    """Centre each label on its field; Qt sets a label that stands beside a taller field too high."""
    for row in range(form.rowCount()):
        label, field = (form.itemAt(row, role) for role in (QFormLayout.ItemRole.LabelRole, QFormLayout.ItemRole.FieldRole))
        if label is not None and field is not None and field.widget() is not None:
            field.widget().ensurePolished()
            level = beside and not field.hasHeightForWidth()  # A text that wraps has no height of its own.
            label.widget().setMinimumHeight(field.sizeHint().height() if level else 0)


def fill_width(table: QTableWidget, minimum: int) -> None:
    """Give the first column whatever the others leave, so that the table ends where its frame does."""
    rest = sum(table.columnWidth(column) for column in range(1, table.columnCount()))
    table.setColumnWidth(0, max(minimum, table.viewport().width() - rest))
