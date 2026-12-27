"""Presentation components for the Agent desk; no trading or network actions."""

from __future__ import annotations

import math
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QTextLayout, QTextOption
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QScrollArea,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from grande_alpha.ui.themes import color

PACIFIC = ZoneInfo("America/Los_Angeles")


class ActivityDelegate(QStyledItemDelegate):
    """Compact event badges; the model and tooltip retain the full event text."""

    def paint(self, painter, option, index):
        opts = QStyleOptionViewItem(option)
        self.initStyleOption(opts, index)
        text = opts.text
        match = re.match(r"^\[([A-Z]+)\]\s*(.*)", text, re.DOTALL)
        if not match:
            return super().paint(painter, option, index)
        tag, summary = match.groups()
        first, separator, rest = summary.partition(" · ")
        opts.text = ""
        style = opts.widget.style() if opts.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opts, painter, opts.widget)
        shade = color({"RISK": "#8a6118", "WARN": "#a83f57", "FILL": "#127350", "IDEA": "#127350",
                       "BOOK": "#7652b4"}.get(tag, "#566e7c"))
        painter.save()
        badge_y = option.rect.top() + (5 if separator else (option.rect.height() - 17) / 2)
        badge = QRectF(option.rect.left() + 5, badge_y, 46, 17)
        tint = QColor(shade)
        tint.setAlpha(28)
        painter.setPen(QColor(shade))
        painter.setBrush(tint)
        painter.drawRoundedRect(badge, 4, 4)
        font = painter.font()
        font.setPointSize(8)
        painter.setFont(font)
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, tag)
        first_rect = option.rect.adjusted(59, 1, -5, -19 if separator else -1)
        painter.setPen(QColor(color("#27343e")))
        lines = first if separator else self._two_lines(first, font, first_rect.width())
        painter.drawText(first_rect, Qt.AlignmentFlag.AlignVCenter, "\n".join(
            painter.fontMetrics().elidedText(line, Qt.TextElideMode.ElideRight, first_rect.width())
            for line in lines.split("\n")))
        if separator:
            second_rect = option.rect.adjusted(5, 23, -5, -1)
            painter.setPen(QColor(color("#627580")))
            painter.drawText(second_rect, Qt.AlignmentFlag.AlignVCenter,
                             painter.fontMetrics().elidedText(rest, Qt.TextElideMode.ElideRight, second_rect.width()))
        painter.restore()

    @staticmethod
    def _two_lines(text, font, width):
        """Break after the words that fit the first line; the caller shortens the second."""
        wrap = QTextOption()
        wrap.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout = QTextLayout(text.replace("\n", " "), font)
        layout.setTextOption(wrap)
        layout.beginLayout()
        line = layout.createLine()
        line.setLineWidth(width)
        end = line.textLength()
        layout.endLayout()
        return "\n".join(part for part in (layout.text()[:end].rstrip(), layout.text()[end:]) if part)


class PacificAxis(pg.AxisItem):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Tick strings already show wall-clock time, not scaled epoch numbers.
        self.enableAutoSIPrefix(False)

    def tickSpacing(self, minVal, maxVal, size):
        """Steps that clock labels show exactly; the usual ones fall between whole minutes."""
        steps = (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 21600, 43200, 86400, 172800, 345600, 604800,
                 1209600, 2419200)
        wanted = (maxVal - minVal) * 70 / max(size, 1)
        return [(next((step for step in steps if step >= wanted), steps[-1]), 0)]

    def tickStrings(self, values, scale, spacing):
        result = []
        several_days = self.range[1] - self.range[0] > 100_000  # The 1D view with its margins stays below this.
        for value in values:
            try:
                at = datetime.fromtimestamp(value, PACIFIC)
                result.append(at.strftime("%m/%d\n%I:%M %p" if several_days else
                                          "%I:%M:%S" if spacing < 60 else "%I:%M %p"))
            except (ValueError, OverflowError, OSError):
                result.append("")
        return result


class DollarAxis(pg.AxisItem):
    def tickSpacing(self, minVal, maxVal, size):
        """One kind of step only; labels of two kinds would mix $1,000 with $1,000.50."""
        wanted = max((maxVal - minVal) * 26 / max(size, 1), 1e-9)
        power = 10.0 ** math.floor(math.log10(wanted))
        return [(next((step * power for step in (1, 2, 5) if step * power >= wanted), 10 * power), 0)]

    def tickStrings(self, values, scale, spacing):
        digits = 0 if spacing >= 1 else max(2, math.ceil(-math.log10(spacing)))
        return [f"${value:,.{digits}f}" for value in values]


class ChatTranscript(QScrollArea):
    """Bounded, selectable plain-text bubbles with independent scrolling."""

    def __init__(self):
        super().__init__()
        self.setObjectName("chatTranscript")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumSize(0, 100)
        self.content = QWidget()
        self.content.setObjectName("chatMessages")
        self.rows = QVBoxLayout(self.content)
        self.rows.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        self.rows.setContentsMargins(0, 8, 0, 8)
        self.rows.setSpacing(14)
        self.rows.addStretch()
        self.setWidget(self.content)
        self._entries = []
        self.empty = QLabel("Ask about the latest paper run.")
        self.empty.setWordWrap(True)
        self.empty.setTextFormat(Qt.TextFormat.PlainText)
        self.empty.setObjectName("chatEmpty")
        self.rows.insertWidget(0, self.empty)

    def appendPlainText(self, text):
        sender, _, message = text.partition(": ")
        row = QWidget()
        row.setObjectName("chatMessageRow")
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        bubble = QFrame()
        bubble.setObjectName("chatBubble")
        bubble.setProperty("speaker", "user" if sender == "You" else "assistant")
        box = QVBoxLayout(bubble)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(6)
        heading = QLabel(sender.upper())
        heading.setObjectName("chatSpeaker")
        heading.setTextFormat(Qt.TextFormat.PlainText)
        body = QLabel(message or text)
        body.setTextFormat(Qt.TextFormat.PlainText)
        body.setWordWrap(True)
        body.setMinimumWidth(0)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(heading)
        box.addWidget(body)
        if sender == "You":
            line.addSpacing(22)
        line.addWidget(bubble, 1)
        if sender != "You":
            line.addSpacing(10)
        bar = self.verticalScrollBar()
        follow = bar.value() >= bar.maximum() - 30
        self.empty.hide()
        self.rows.insertWidget(self.rows.count() - 1, row)
        self._entries.append(row)
        if len(self._entries) > 60:
            old = self._entries.pop(0)
            self.rows.removeWidget(old)
            old.deleteLater()
        if follow or sender == "You":
            QTimer.singleShot(0, self._scroll_to_latest)

    def _scroll_to_latest(self):
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())

    def clear(self):
        for row in self._entries:
            self.rows.removeWidget(row)
            row.deleteLater()
        self._entries.clear()
        self.empty.show()
