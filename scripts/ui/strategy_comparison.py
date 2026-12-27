"""Compact offline research comparison; never applies a strategy to an account."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from threading import Event

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from grande_alpha.configuration.atomic_files import write_text_atomic
from grande_alpha.research.strategy_selection import compare_strategies, load_strategy_dataset
from grande_alpha.strategy.registry import STRATEGY_NAMES, parse_strategy
from grande_alpha.ui.strategy_picker import StrategyPicker, save_profile
from grande_alpha.ui.themes import fill_width, fit_screen


class StrategyComparisonDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner, self.path, self.report = owner, None, None
        self._task = None
        self._download_dialog = None
        self._cancel = Event()
        self._closed = False
        self.setWindowTitle("GRANDE · Compare strategies")
        self.setMinimumSize(350, 460)
        fit_screen(self, 920, 620)
        box = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        box.addWidget(self.summary)
        self.strategy = StrategyPicker(empty="All ETF rules")
        box.addWidget(self.strategy)
        row = QHBoxLayout()
        self.choose = QPushButton("Open…")
        self.choose.setToolTip("Local history · QQQ, TQQQ and SQQQ · JSON")
        self.choose.clicked.connect(self._choose)
        self.run_button = QPushButton("Compare")
        self.run_button.setObjectName("primary")
        self.run_button.setEnabled(False)
        self.run_button.clicked.connect(self.start)
        self.download = QPushButton("Download…")
        self.download.clicked.connect(self._open_download)
        row.addWidget(self.choose)
        row.addWidget(self.download)
        row.addWidget(self.run_button)
        box.addLayout(row)
        self.source = QLabel("1m / 5m · 30+ sessions")
        self.source.setTextFormat(Qt.TextFormat.PlainText)
        self.source.setWordWrap(True)
        box.addWidget(self.source)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(("Strategy", "Net return", "Drawdown", "Trades", "Worst block", "3× costs"))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setTabKeyNavigation(False)  # Tab leaves the table; the arrow keys move inside it.
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setAccessibleName("Development-period strategy comparison")
        box.addWidget(self.table, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        footer = QHBoxLayout()
        self.save = QPushButton("Report…")
        self.save.setAccessibleName("Save comparison report")
        self.save.setEnabled(False)
        self.save.clicked.connect(self._save)
        self.save_rule = QPushButton("Save rule…")
        self.save_rule.setEnabled(False)
        self.save_rule.clicked.connect(self._save_rule)
        self.paper = QPushButton("Paper…")
        self.paper.setObjectName("primary")
        self.paper.setToolTip("Open a synthetic paper setup with this rule")
        self.paper.clicked.connect(self._prepare_paper)
        self.table.itemSelectionChanged.connect(self._selected)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        footer.addWidget(self.save)
        footer.addWidget(self.save_rule)
        footer.addWidget(self.paper)
        footer.addStretch()
        footer.addWidget(close)
        box.addLayout(footer)
        self._reset_results()
        self.strategy.changed.connect(self._reset_results)
        # Offer the newest saved intraday cache without loading prices or running
        # a comparison until the user presses Compare.
        cache_dir = self.owner.data_dir / "sandbox_cache"
        newest = float("-inf")
        try:
            for path in cache_dir.glob("*.json"):
                if "_5m_" not in path.name and "_1m_" not in path.name:
                    continue
                try:
                    modified = path.stat().st_mtime if path.is_file() else float("-inf")
                except OSError:
                    continue
                if modified > newest:
                    self.path, newest = path, modified
        except OSError:
            pass  # Automatic discovery is optional; manual history selection remains available.
        if self.path is not None:
            self._download_ready(self.path)

    def _reset_results(self):
        self.report = None
        self.table.setRowCount(0)
        self.save.setEnabled(False)
        self.save.setText("Report…")
        self.save.setToolTip("Save comparison report")
        self.save_rule.setEnabled(False)
        self.paper.hide()
        self.summary.hide()
        self.status.clear()
        self.status.hide()
        self.status.setToolTip("")

    def _selected(self):
        selected = self.report is not None and bool(self.table.selectedIndexes())
        self.save_rule.setEnabled(selected)
        self.paper.setVisible(selected)

    def _selected_profile(self):
        if self.report is not None and (rows := self.table.selectionModel().selectedRows()):
            return parse_strategy(self.report["candidates"][rows[0].row()]["profile"])
        return None

    def _save_rule(self):
        if not self.strategy.resume_edit() and (profile := self._selected_profile()):
            save_profile(self, profile)

    def _prepare_paper(self):
        if self.strategy.resume_edit() or not (profile := self._selected_profile()):
            return
        owner = self.owner
        if not owner.desk_start_button.isEnabled() or not owner.paper_strategy.isEnabled():
            self.status.setText("Paper unavailable · check session status")
            self.status.show()
            return
        if owner.paper_strategy.resume_edit():
            return
        owner.paper_source.setCurrentIndex(owner.paper_source.findData("demo"))
        owner.paper_loop_demo.setChecked(False)
        owner.paper_strategy.set_profile(profile)
        self.hide()
        owner._show_setup("paper")

    def _open_download(self):
        from grande_alpha.ui.history_download import HistoryDownloadDialog

        if self._download_dialog is None:
            dialog = HistoryDownloadDialog(self)
            self._download_dialog = dialog
            dialog.history_ready.connect(self._download_ready)
            dialog.finished.connect(self._download_closed)
            dialog.finished.connect(dialog.deleteLater)
            self.choose.setEnabled(False)
            self.run_button.setEnabled(False)
        self._download_dialog.show()  # Not modal: STOP must stay within reach.
        self._download_dialog.raise_()

    def _download_closed(self, _result):
        self._download_dialog = None
        self.choose.setEnabled(True)
        self.run_button.setEnabled(self.path is not None)

    def _download_ready(self, path):
        if not self._closed:
            self.path = path
            self._reset_results()
            self.strategy.suggest_interval(300 if "_5m_" in path.name else 60 if "_1m_" in path.name else None)
            self.source.setText(path.name)
            self.source.setToolTip(str(path))
            self.run_button.setEnabled(True)

    def _fit_table(self):
        fill_width(self.table, 200)
        self.table.resizeRowsToContents()

    def resizeEvent(self, event):  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._fit_table()

    def showEvent(self, event):
        self._closed = False
        busy = self._task is not None and not self._task.done()
        self.strategy.setEnabled(not busy)
        self.choose.setEnabled(not busy)
        self.download.setEnabled(not busy)
        self.run_button.setEnabled(not busy and self.path is not None)
        super().showEvent(event)

    def _choose(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose local historical dataset",
                                             str(self.owner.data_dir / "sandbox_cache"), "JSON history (*.json)")
        if path:
            self._download_ready(Path(path))

    def start(self):
        if self.path is None or (self._task is not None and not self._task.done()) or self.strategy.resume_edit():
            return
        self._cancel = Event()
        self._task = self.owner._spawn(self._run(self.path, self._cancel, self.strategy.profile))

    async def _run(self, path, cancel, profile=None):
        self.strategy.setEnabled(False)
        self.choose.setEnabled(False)
        self.download.setEnabled(False)
        self.run_button.setEnabled(False)
        self._reset_results()
        self.status.show()
        self.status.setText("Comparing locally…")
        try:
            def compute():
                return compare_strategies(load_strategy_dataset(path), profile=profile, cancelled=cancel.is_set)
            report = await asyncio.to_thread(compute)
            if not self._closed and not cancel.is_set():
                self.render(report)
        except asyncio.CancelledError:
            cancel.set()
            raise
        except Exception as error:
            if not self._closed and not cancel.is_set():
                self.status.setText(f"Comparison unavailable: {error}")
        finally:
            if not self._closed:
                self.strategy.setEnabled(True)
                self.choose.setEnabled(True)
                self.download.setEnabled(True)
                self.run_button.setEnabled(self.path is not None)

    def render(self, report):
        self.report = report
        self.table.setRowCount(len(report["candidates"]))
        for index, row in enumerate(report["candidates"]):
            values = (row["label"], f"{row['return_pct']:+.2f}%", f"{row['max_drawdown_pct']:.2f}%",
                      str(row["round_trips"]), f"{row['worst_block_return_pct']:+.2f}%",
                      f"{row['cost_stress']['3']['return_pct']:+.2f}%")
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                explanation = "Zero-return cash reference" if row["strategy"] == "cash" else (
                    "\n".join(row["rejection_reasons"]) or "Passed development screen")
                item.setToolTip(explanation)
                self.table.setItem(index, column, item)
        self._fit_table()
        dataset, split = report["dataset"], report["split"]
        self.summary.setText(f"Development · {dataset['sessions']} sessions total · {dataset['interval']}")
        self.summary.setToolTip(f"{split['development_start'][:10]} – {split['development_end'][:10]} · Net of costs")
        self.summary.show()
        selected = report["selected_for_holdout"]
        result = report["holdout"]["base"]["return_pct"]
        verdict = "Passed" if report["holdout"]["passed"] else "Failed"
        outcome = ("Cash only" if len(report["candidates"]) == 1 else "No rule passed") if selected == "cash" else (
            f"{STRATEGY_NAMES[selected]} · Test {result:+.2f}% · {verdict}")
        caveat = "" if dataset.get("provenance_verified") else " · Unverified data"
        reference = report.get("benchmarks_pct", {}).get("holdout", {}).get("QQQ")
        comparison = f"Test QQQ before costs {reference:+.2f}%\n" if reference is not None else ""
        self.status.setText(f"Research · {outcome}{caveat}")
        self.status.setToolTip(comparison + "\n".join(report["blockers"]))
        self.status.show()
        self.save.setEnabled(True)

    def _save(self):
        if self.report is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save strategy comparison", "strategy-comparison.json", "JSON report (*.json)")
        if path:
            try:
                target = Path(path)
                if self.path is not None and (target.resolve() == self.path.resolve() or
                                              (target.exists() and target.samefile(self.path))):
                    raise ValueError("Choose a separate report file; the source history is preserved")
                encoded = json.dumps(self.report, indent=2, allow_nan=False) + "\n"
                write_text_atomic(target, encoded, overwrite=True)
                self.save.setToolTip(str(target))
                self.save.setText("Saved ✓")
            except (OSError, ValueError) as error:
                self.status.setText(f"Report was not saved: {error}")

    def reject(self):
        self._closed = True
        self._cancel.set()
        if self._task is not None and not self._task.done():
            self.status.setText("Comparison cancelled")
        if self._download_dialog is not None:
            self._download_dialog.reject()
        super().reject()
