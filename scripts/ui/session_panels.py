from __future__ import annotations

from collections import deque
from itertools import pairwise

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from grande_alpha.ui.details_parts import Facts, PaperChart, Team
from grande_alpha.ui.picture_window import quiet, scrolled, stop_seal


class SessionPanelBuilder:
    def _build_details(self) -> QDialog:
        """What the picture leaves out: every trouble, the facts and the exact chart. The engine's own words are in the log."""
        dialog = QDialog(self)
        dialog.setWindowTitle("GRANDE Details")
        dialog.setMinimumSize(340, 430)
        self.details_mark = quiet(name="mark")
        self.trouble_list, self.banner, self.monitor_summary = quiet(name=""), quiet(name=""), quiet()
        self.trouble_list.setTextFormat(Qt.TextFormat.RichText)
        self.banner.hide()
        self.facts, self.chart, self.team = Facts(), PaperChart(), Team()
        self.monitor_cycle = quiet(name="")
        self.monitor_note = quiet("Only Robinhood knows for sure. Check orders and holdings there.")
        self.details_empty = quiet("Nothing has run yet", "")
        first = self._column(self.details_mark, self.details_empty, self.trouble_list, self.banner, self.monitor_summary, self.facts, self.chart, self.team,
                             self.monitor_cycle, self.monitor_note)

        self._activity_log = deque(maxlen=200)
        self.activity = QTextEdit()
        self.activity.setReadOnly(True)
        self.activity.setTabChangesFocus(True)
        self.activity.document().setDocumentMargin(0)
        self.activity.setMinimumHeight(260)
        self.activity.setAccessibleName("Session activity")
        self.monitor_records, self.coverage, self.monitor_idle, self.team_events = quiet(), Facts(), quiet(), quiet()
        self.research_status = quiet()
        self.research_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.research_button = QPushButton("Enable research MCP")
        self.research_button.clicked.connect(lambda: self._spawn(self._toggle_research()))
        log = self._column(self.activity, self.monitor_records, self.coverage, self.monitor_idle, self.team_events,
                           self.research_status, self.research_button)
        log.hide()

        area, column = scrolled("Details")
        column.setContentsMargins(24, 20, 24, 24)
        for part in (first, log):
            column.addWidget(part)
        column.addStretch()
        self.log_button, close = QPushButton("Log"), QPushButton("Close")

        def turn() -> None:
            first.setVisible(log.isVisible())
            log.setVisible(first.isHidden())
            self.log_button.setText("Back" if first.isHidden() else "Log")

        self.log_button.clicked.connect(turn)
        close.clicked.connect(dialog.reject)
        foot = QHBoxLayout()
        foot.setContentsMargins(18, 14, 24, 17)
        foot.setSpacing(12)
        for button in (self.log_button, close):
            foot.addWidget(button)
        foot.addStretch()
        seal = stop_seal(dialog, self)
        foot.addWidget(seal)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(area, 1)
        layout.addLayout(foot)
        for button in dialog.findChildren(QPushButton):
            button.setAutoDefault(False)  # Enter must not press a button.
        for before, after in pairwise((area, self.log_button, close, seal)):
            QWidget.setTabOrder(before, after)
        return dialog

    @staticmethod
    def _column(*parts: QWidget) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(18)
        for part in parts:
            column.addWidget(part, 0, Qt.AlignmentFlag.AlignLeft if isinstance(part, QPushButton) else Qt.AlignmentFlag(0))
        return page
