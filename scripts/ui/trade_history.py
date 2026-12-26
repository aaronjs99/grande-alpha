"""Review past trades from the owner's Robinhood CSV exports; no broker, worker or saved copy."""

from __future__ import annotations

import asyncio
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from grande_alpha.data.robinhood_activity import read_activity
from grande_alpha.research.trade_history import (
    match_fifo,
    report_notes,
    report_table,
    save_closed_lots,
    trade_report,
)
from grande_alpha.ui.themes import fit_screen

INTRODUCTION = (
    "Choose the account-activity CSV files you exported from Robinhood (Account, Reports and statements, "
    "Reports). Select every export of one account together; overlapping dates are counted once.\n\n"
    "The files are read on this PC and stay unchanged. Nothing is uploaded, only Export saves a file, "
    "and no broker is contacted."
)


def _load(paths: list[Path]):
    activity = read_activity(paths)
    return activity, match_fifo(activity)


class TradeHistoryDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self._loaded = None
        self._task = None
        self._epoch = 0
        self.setWindowTitle("GRANDE · Trade history")
        self.setMinimumSize(350, 460)
        fit_screen(self, 920, 620)
        box = QVBoxLayout(self)
        row = QHBoxLayout()
        self.choose_button = QPushButton("Choose CSV files…")
        self.choose_button.clicked.connect(self._choose)
        row.addWidget(self.choose_button)
        row.addStretch()
        self.group = QComboBox()
        self.group.setAccessibleName("Group results by")
        for label, value in (("By symbol", "symbol"), ("By month", "month"), ("By year", "year"),
                             ("By holding time", "holding")):
            self.group.addItem(label, value)
        self.group.currentIndexChanged.connect(self._render)
        row.addWidget(self.group)
        box.addLayout(row)
        self.table = QTableWidget(0, 0)
        self.table.setAccessibleName("Realized results")
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setTabKeyNavigation(False)  # Tab leaves the table; the arrow keys move inside it.
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setAccessibleName("Coverage, exclusions and limits")
        parts = QSplitter(Qt.Orientation.Vertical)
        parts.setChildrenCollapsible(False)
        parts.addWidget(self.table)
        parts.addWidget(self.notes)
        parts.setSizes([300, 220])
        box.addWidget(parts, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        box.addWidget(self.status)
        footer = QHBoxLayout()
        self.export_button = QPushButton("Export closed lots…")
        self.export_button.clicked.connect(self._export)
        footer.addWidget(self.export_button)
        footer.addStretch()
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        box.addLayout(footer)
        self._clear("No files loaded")

    def _choose(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose Robinhood account-activity exports", "",
                                                "CSV files (*.csv);;All files (*)")
        if paths:
            self.load([Path(path) for path in paths])

    def load(self, paths):
        if self._task is not None and not self._task.done():
            return
        self._epoch += 1
        self._task = self.owner._spawn(self._read(paths, self._epoch))

    async def _read(self, paths, epoch):
        self._clear("Reading…")
        self.choose_button.setEnabled(False)
        try:
            loaded = await asyncio.to_thread(_load, paths)
            if epoch == self._epoch:
                self._loaded = loaded
                self._render()
                self.status.setText(f"Read {', '.join(path.name for path in paths)}")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if epoch == self._epoch:
                self._clear(f"Trade history unavailable: {str(error)[:1000]}")
        finally:
            if epoch == self._epoch:
                self.choose_button.setEnabled(True)

    def _clear(self, status):
        self._loaded = None
        self.notes.setPlainText(INTRODUCTION)
        self.status.setText(status)
        self._show_results(False)

    def _show_results(self, available):
        self.table.setVisible(available)
        self.group.setVisible(available)
        self.export_button.setEnabled(available)

    def _render(self):
        if self._loaded is None:
            return
        activity, history = self._loaded
        report = trade_report(activity, history, self.group.currentData())
        headers, rows = report_table(report)
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if row == len(rows) - 1:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.table.setItem(row, column, item)
        # The first three columns fit the narrowest window; the rest scroll.
        for column, width in zip(range(len(headers)), (100, 90, 125, 100, 120, 115), strict=False):
            self.table.setColumnWidth(column, width)
        self.notes.setPlainText("\n".join(report_notes(report, max_problems=200)))
        self._show_results(bool(rows))

    def _export(self):
        if self._loaded is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export closed lots to a new file", "closed-lots.csv",
                                             "CSV files (*.csv)", options=QFileDialog.Option.DontConfirmOverwrite)
        if not path:
            return
        target = Path(path)
        if not target.suffix:
            target = target.with_suffix(".csv")
        try:
            count = save_closed_lots(self._loaded[1], target)
            self.status.setText(f"Exported {count} closed lots to {target.name}")
        except (OSError, ValueError) as error:
            self.status.setText(f"Export was not saved: {str(error)[:1000]}")

    def _cancel_load(self):
        self._epoch += 1
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            self._clear("Loading was cancelled")
            self.choose_button.setEnabled(True)

    def reject(self):
        self._cancel_load()
        super().reject()

    def closeEvent(self, event):  # noqa: N802 - Qt API
        self._cancel_load()
        super().closeEvent(event)
