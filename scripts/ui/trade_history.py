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
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from grande_alpha.data.robinhood_activity import read_activity
from grande_alpha.research.daily_prices import download_daily, latest_daily
from grande_alpha.research.live_trades import live_trades
from grande_alpha.research.trade_history import (
    match_fifo,
    qqq_closes,
    report_notes,
    report_table,
    save_closed_lots,
    trade_report,
)
from grande_alpha.ui.themes import fill_width, fit_screen

INTRODUCTION = (
    "“GRANDE's trades” shows the results and trading costs of GRANDE's own live orders, from the records on this PC.\n\n"
    "For your other trades, choose the account-activity CSV files you exported from Robinhood (Account, Reports and statements, "
    "Reports). Select every export of one account together; overlapping dates are counted once.\n\n"
    "The files are read on this PC and stay unchanged. Nothing is uploaded, only Export saves your results, "
    "and no broker is contacted. “Compare with QQQ” shows what the same money would have made in an index fund; "
    "it asks before it downloads prices and saves them on this PC."
)


def _load(paths: list[Path]):
    activity = read_activity(paths)
    return activity, match_fifo(activity), None


class TradeHistoryDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self._loaded = None
        self._qqq = None
        self._failed = False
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
        self.own_button = QPushButton("GRANDE's trades")
        self.own_button.clicked.connect(lambda: self.load(None))
        row.addWidget(self.own_button)
        row.addStretch()
        box.addLayout(row)
        row = QHBoxLayout()
        self.compare_button = QPushButton("Compare with QQQ")
        self.compare_button.clicked.connect(self._compare)
        row.addWidget(self.compare_button)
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
        """Read these exports, or GRANDE's own live trades when there are none."""
        if self._task is not None and not self._task.done():
            return
        self._epoch += 1
        self._task = self.owner._spawn(self._read(paths, self._epoch))

    async def _read(self, paths, epoch):
        self._clear("Reading…")
        self._set_loading(True)
        try:
            loaded = await (asyncio.to_thread(live_trades, self.owner.data_dir / "grande_alpha.db") if paths is None
                            else asyncio.to_thread(_load, paths))
            if epoch == self._epoch:
                self._loaded = loaded
                self._render()
                self.status.setText("GRANDE's own live trades, from the records on this PC" if paths is None
                                    else f"Read {', '.join(path.name for path in paths)}")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if epoch == self._epoch:
                self._clear(f"Trade history unavailable: {str(error)[:1000]}")
        finally:
            if epoch == self._epoch:
                self._set_loading(False)

    def _set_loading(self, loading):
        for button in (self.choose_button, self.own_button, self.compare_button):
            button.setEnabled(not loading)

    def _compare(self):
        """Use the newest saved prices; ask before a download that adds sessions or replaces an unusable file."""
        if self._loaded is None or self._task is not None and not self._task.done():
            return
        folder = self.owner.data_dir / "daily_history"
        saved, current = latest_daily(folder)
        download = (self._failed or not current) and QMessageBox.question(
            self, "Download daily QQQ prices?",
            "GRANDE asks Yahoo Finance once for the daily prices of QQQ, TQQQ and SQQQ and saves them on this PC. "
            "Your trades are not sent. The source is unofficial and may refuse; its accuracy is not verified."
            + ("" if saved is None else f"\n\nChoose No to use the prices saved in {saved.name}."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes
        if download or saved is not None:
            self._epoch += 1
            self._task = self.owner._spawn(self._load_prices(None if download else saved, folder, self._epoch))

    async def _load_prices(self, path, folder, epoch):
        self.status.setText("Downloading daily prices…" if path is None else "Reading daily prices…")
        self._set_loading(True)
        try:
            if path is None:
                path, _ = await download_daily(None, folder)
            closes = await asyncio.to_thread(qqq_closes, path)
            if epoch == self._epoch:
                self._qqq, self._failed = closes, False
                self._render()
                self.status.setText(f"Compared with QQQ prices up to {max(closes)}")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if epoch == self._epoch:
                self._failed = True
                self.status.setText(f"{'Prices not updated' if self._qqq else 'No comparison'}: "
                                    f"{str(error)[:1000] or 'the prices could not be read'}"
                                    + ("" if path is None else ". Compare again to download new prices."))
        finally:
            if epoch == self._epoch:
                self._set_loading(False)

    def _clear(self, status):
        self._loaded = None
        self.notes.setPlainText(INTRODUCTION)
        self.status.setText(status)
        self._show_results(False)

    def _show_results(self, available):
        self.table.setVisible(available)
        self.group.setVisible(available)
        self.compare_button.setVisible(available)
        self.export_button.setEnabled(available)

    def _render(self):
        if self._loaded is None:
            return
        activity, history, costs = self._loaded
        report = trade_report(activity, history, self.group.currentData(), self._qqq, costs)
        headers, rows = report_table(report)
        self.table.setColumnCount(len(headers))
        for column, header in enumerate(headers):
            item = QTableWidgetItem(header)
            item.setTextAlignment((Qt.AlignmentFlag.AlignRight if column else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter)
            self.table.setHorizontalHeaderItem(column, item)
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
        for column, width in zip(range(len(headers)), (100, 90, 125, 115, 115, 100, 120, 115), strict=False):
            self.table.setColumnWidth(column, width)
        fill_width(self.table, 100)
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

    def resizeEvent(self, event):  # noqa: N802 - Qt API
        super().resizeEvent(event)
        if self.table.columnCount():
            fill_width(self.table, 100)

    def _cancel_load(self):
        self._epoch += 1
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            if self._loaded is None:
                self._clear("Loading was cancelled")
            else:
                self.status.setText("The comparison was cancelled")
            self._set_loading(False)

    def reject(self):
        self._cancel_load()
        super().reject()

    def closeEvent(self, event):  # noqa: N802 - Qt API
        self._cancel_load()
        super().closeEvent(event)
