"""Compact offline research comparison; never applies a strategy to an account."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from threading import Event

from PySide6.QtWidgets import QAbstractItemView, QPushButton

from grande_alpha.configuration.atomic_files import write_text_atomic
from grande_alpha.research.sandbox_models import interval_minutes
from grande_alpha.research.strategy_selection import compare_strategies, load_strategy_dataset
from grande_alpha.strategy.registry import parse_strategy
from grande_alpha.ui.file_window import ask_file, close_files, not_read, not_saved
from grande_alpha.ui.picture_window import PictureWindow, ReadTable, bring_up, quiet
from grande_alpha.ui.strategy_picker import StrategyPicker, rule_title, save_profile
from grande_alpha.ui.themes import fit_screen

ALL = "Eight rules"


class StrategyComparisonDialog(PictureWindow):
    def __init__(self, owner):
        super().__init__(owner, "Compare", scrolls=True)
        self.path, self.report = None, None
        self._task = None
        self._download_dialog = None
        self._cancel = Event()
        self._closed = False
        self.setMinimumSize(350, 510)
        fit_screen(self, 920, 640)
        self.mark.setText("Research only")
        self.note.setText("$1,000 of play money, all sold every evening")
        self.run_button = QPushButton("Compare")
        self.run_button.setObjectName("primary")
        self.run_button.clicked.connect(self.start)
        self.download = QPushButton("Get prices")
        self.download.setObjectName("primary")
        self.download.clicked.connect(self._open_download)
        self.choose = QPushButton("Open file…")
        self.choose.clicked.connect(self._choose)
        self.save = QPushButton("Save report…")
        self.save.clicked.connect(self._save)
        self.paper = QPushButton("Try play money")
        self.paper.setObjectName("primary")
        self.paper.clicked.connect(self._prepare_paper)
        self.save_rule = QPushButton("Save rule…")
        self.save_rule.clicked.connect(self._save_rule)
        self.set_actions(self.run_button, self.download, self.paper, self.details_button, self.save_rule, self.choose, self.save)
        self.strategy = StrategyPicker(empty=("All eight rules", ""))
        self.strategy.changed.connect(self._reset_results)
        self.table = ReadTable("Development-period strategy comparison", narrow=(0, 1))
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setMinimumHeight(5 * self.table.verticalHeader().defaultSectionSize())
        self.table.itemSelectionChanged.connect(self._show_actions)
        self.summary, self.status = quiet(), quiet()
        self.sheet.box.addWidget(self.strategy)
        self.sheet.box.addWidget(self.summary)
        self.sheet.box.addWidget(self.table, 1)
        self.sheet.box.addWidget(self.status)
        self.sheet.box.addStretch()
        self._reset_results()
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
            self._ready(self.path)

    def _reset_results(self):
        self.report = None
        self.table.setRowCount(0)
        self.table.hide()
        self.summary.setText("Up to $100 a purchase, after costs. Live has other stops and holds a fund overnight.")
        self.status.setText("Needs 30 days of prices of QQQ, TQQQ and SQQQ, 1 or 5 minutes apart."
                            if self.path is None else f"Prices from {self.path.name}. Nothing is sent.")
        rule = self.strategy.profile
        self._say(self._asked, "Does one beat cash?" if rule is None else
                  "Every rule is measured against it" if rule.name == "cash" else "Does it beat cash?")

    @property
    def _asked(self):
        """What is compared with cash."""
        return self.strategy.profile.rule.label if self.strategy.profile else ALL

    def _ready(self, path):
        self.path = path
        self._reset_results()

    def _say(self, large, line):
        self.large.setText(large)
        self.line.setText(line.replace(" -", " −"))
        self.show_view({"kind": "print", "light": "point", "at": 0}, f"{large}. {line}. {self.note.text()}")
        self._show_actions()

    def show_details(self, shown):
        super().show_details(shown)
        self._show_actions()

    def _show_actions(self):
        """One thing to do next. While the window for prices is open, that is it."""
        waits = self.path is None or self._download_dialog is not None
        choose = [] if self._download_dialog is not None else [self.choose]
        row = self._row()
        if self.report:  # Why the selected rule failed, or what the whole comparison says.
            self.status.setText(self._told if row is None else f"{self.table.item(row, 0).text()}. {self.table.item(row, 0).toolTip()}")
        if self.sheet.isHidden():
            self.offer(self.download if waits else self.run_button, self.details_button, *(choose if self.path is None else ()))
        elif row is not None:
            self.offer(self.paper, self.details_button, self.save_rule, self.save)
        else:
            self.offer(self.download, self.details_button, *choose, *([self.save] if self.report else ()))

    def _row(self):
        rows = self.table.selectionModel().selectedRows() if self.report else ()
        return rows[0].row() if rows else None

    def _chosen(self):
        """The rule of the row that is selected in the table."""
        return None if (row := self._row()) is None else parse_strategy(self.report["candidates"][row]["profile"])

    def _save_rule(self):
        if not self.strategy.resume_edit() and (profile := self._chosen()):
            save_profile(self, profile, self.status.setText)

    def _prepare_paper(self):
        """Fill in the paper page with this rule and made-up prices. The owner starts it there."""
        owner, profile = self.owner, self._chosen()
        if profile is None or self.strategy.resume_edit() or owner.paper_strategy.resume_edit():
            return
        if not owner.paper_strategy.isEnabled():
            self.status.setText("Play money runs already. End it first.")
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
            self._show_actions()
        bring_up(self._download_dialog)  # Not modal: STOP must stay within reach.

    def _download_closed(self, _result):
        self._download_dialog = None
        self._show_actions()

    def _download_ready(self, path):
        if not self._closed:
            self._ready(path)

    def showEvent(self, event):
        self._closed = False
        self._set_busy(self._task is not None and not self._task.done())
        super().showEvent(event)

    def _set_busy(self, busy):
        if busy:
            close_files(self)  # Another file would stand above the result of this one.
        for part in (self.strategy, self.choose, self.download, self.run_button):
            part.setEnabled(not busy)

    def _choose(self):
        ask_file(self, "Open saved prices", self.owner.data_dir / "sandbox_cache", "JSON history (*.json)", self._ready)

    def start(self):
        if self.path is None or (self._task is not None and not self._task.done()) or self.strategy.resume_edit():
            return
        self._cancel = Event()
        self._task = self.owner._spawn(self._run(self.path, self._cancel))

    async def _run(self, path, cancel):
        self.setFocus()  # Not on to STOP, when the chosen button turns off.
        self._set_busy(True)
        self._reset_results()
        self.status.setText("Comparing on this PC…")
        self._say(self._asked, "Comparing…")
        try:
            def compute():
                bundle = load_strategy_dataset(path)
                rule = self.strategy.for_bars(round(interval_minutes(bundle.interval) * 60))
                return compare_strategies(bundle, profile=rule, cancelled=cancel.is_set)
            report = await asyncio.to_thread(compute)
            if not self._closed and not cancel.is_set():
                self.render(report)
        except asyncio.CancelledError:
            cancel.set()
            raise
        except Exception as error:
            if not self._closed and not cancel.is_set():
                told = not_read(error) if isinstance(error, OSError) else str(error)
                self.status.setText(told)
                self._say("No result", told if isinstance(error, OSError | ValueError) and len(told) < 120 else
                          "These prices cannot be compared, see Details")
        finally:
            if not self._closed:
                self._set_busy(False)

    def render(self, report):
        rows, notes = [], []
        for row in report["candidates"]:
            rows.append((rule_title(parse_strategy(row["profile"])), f"{row['return_pct']:+.2f}%", f"{row['max_drawdown_pct']:.2f}%", str(row["round_trips"])))
            why = "The others have to beat it" if row["strategy"] == "cash" else ". ".join(row["rejection_reasons"]) or "Passed the first test"
            notes.append([why] * len(rows[-1]))
        self.table.show_rows(("Rule", "Result", "Largest fall", "Trades"), rows, notes)
        self.table.show()
        self.report = report
        dataset, split = report["dataset"], report["split"]
        last = date.fromisoformat(split["development_end"][:10])
        self.summary.setText(f"{dataset['sessions']} days of {interval_minutes(dataset['interval']):g}-minute prices, after costs. "
                             f"Chosen until {last:%b} {last.day}, tested on the days after")
        selected, result = report["selected_for_holdout"], report["holdout"]["base"]["return_pct"]
        names = {row["strategy"]: shown[0] for row, shown in zip(report["candidates"], rows, strict=True)}
        name = names.get(selected, selected)
        reference = ((report.get("benchmarks_pct") or {}).get("holdout") or {}).get("QQQ")
        self._told = ". ".join(("Select a rule to see more", *report["blockers"]))
        itself = "" if reference is None else f", QQQ {reference:+.2f}%"  # In the same later test, before costs.
        if selected != "cash" and report["holdout"]["passed"]:
            self._say(name, f"Test {result:+.2f}%{itself}. No reason to trade")
        else:
            rules = [told + "," * ("," in told) for key, told in names.items() if key != "cash"]  # "Breakout, changed, failed"
            self._say("Keep cash", "No other rule was compared" if not rules else
                      f"{rules[0]} failed the test{itself}" if selected == "cash" and len(rules) == 1 else
                      f"No rule passed the test{itself}" if selected == "cash" else f"{name}: test {result:+.2f}%{itself}, failed")

    def _save(self):
        if (report := self.report) is None:
            return

        def write(target, overwrite):
            try:
                write_text_atomic(target, json.dumps(report, indent=2, allow_nan=False) + "\n", overwrite=overwrite)
                self.status.setText(f"Saved {target.name}. It approves no trading.")
            except (OSError, ValueError) as error:
                self.status.setText(not_saved(error))

        ask_file(self, "Save the report", self.owner.data_dir / "strategy-comparison.json", "JSON report (*.json)", write,
                 save=True, keep=self.path)

    def reject(self):
        self._closed = True
        self._cancel.set()
        if self._task is not None and not self._task.done():
            self.status.setText("The comparison was cancelled")
            self._say(self._asked, "Cancelled")
        if self._download_dialog is not None:
            self._download_dialog.reject()
        super().reject()
