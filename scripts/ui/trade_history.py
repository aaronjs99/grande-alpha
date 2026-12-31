"""Review past trades from the owner's Robinhood CSV exports; no broker, worker or saved copy."""

from __future__ import annotations

import asyncio
import math
from collections import Counter
from pathlib import Path

from PySide6.QtCore import QRectF, QStandardPaths, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from grande_alpha.data.robinhood_activity import read_activity
from grande_alpha.execution.situation import briefly, dollars
from grande_alpha.research.daily_prices import download_daily, latest_daily
from grande_alpha.research.live_trades import live_trades
from grande_alpha.research.trade_history import (
    FEW_SALE_DAYS,
    match_fifo,
    qqq_closes,
    report_notes,
    report_table,
    save_closed_lots,
    trade_report,
)
from grande_alpha.ui.file_window import ask_file, not_saved
from grande_alpha.ui.picture_window import HEAD, PictureWindow, ReadTable, quiet, words
from grande_alpha.ui.themes import fit_screen, large_font, text_scale

# What the table shows of the report, in few words; the whole report is in the command line.
COLUMNS = {"Symbol": "Fund", "Month": "Month", "Year": "Year", "Held": "Held", "Lots closed": "Lots", "Sale days": "Days",
           "Realized P/L": "GRANDE", "Same in QQQ": "QQQ", "Difference": "Difference", "Win rate": "Won"}
QQQ_BLUE = "#b4d8f2"  # The mountains of QQQ in the picture.
MOST_MONTHS = 24
INTRODUCTION = (
    "GRANDE's trades are its own live orders, with their costs, from the records on this PC.\n\n"
    "For your other trades, choose the account-activity CSV files from Robinhood (Account, Reports and statements, "
    "Reports). Select every export of one account together; overlapping dates are counted once.\n\n"
    "The files are read on this PC and stay unchanged. Nothing is uploaded and no broker is contacted. "
    "QQQ shows what the same money would have made in an index fund. Its daily prices come from Yahoo Finance, once, "
    "with those of TQQQ and SQQQ, after you say yes, and are saved on this PC. The source is unofficial and may refuse; "
    "its accuracy is not verified."
)


def _months(groups):
    """The results of every month from the first sale to the last, also of those without one."""
    results = {group["group"]: (float(group["realized_pnl"]), None if group.get("qqq_pnl") is None else float(group["qqq_pnl"]))
               for group in groups}
    if not results:
        return [], []
    (year, month), names = map(int, min(results).split("-")), []
    while (name := f"{year}-{month:02}") <= max(results):
        names.append(name)
        year, month = year + month // 12, month % 12 + 1
    names = names[-MOST_MONTHS:]
    return names, [results.get(name, (None, None)) for name in names]


class _MonthNames(QWidget):
    """The names of the months at the foot of the lake; January shows its year."""

    def __init__(self, parent, scene):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._scene, self.names = scene, []

    def paintEvent(self, event):
        centers = self._scene.place()["months"]
        if not self.names or len(centers) != len(self.names):
            return
        painter = QPainter(self)
        every = 1 if len(centers) < 2 else math.ceil(44 * text_scale() / (centers[1] - centers[0]))
        for index, (name, center) in enumerate(zip(self.names, centers, strict=True)):
            if index % every == 0:
                year, month = name.split("-")
                text = year if month == "01" else "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[int(month) - 1]
                painter.drawText(QRectF(center - 40, 0, 80, self.height()), Qt.AlignmentFlag.AlignCenter, text)


def _load(paths: list[Path]):
    activity = read_activity(paths)
    return activity, match_fifo(activity), None


class TradeHistoryDialog(PictureWindow):
    def __init__(self, owner):
        super().__init__(owner, "Results", night=True)
        self._loaded = None
        self._qqq = None
        self._failed = False
        self._own = True
        self._current = False
        self._late = False
        self._task = None
        self._epoch = 0
        self.setMinimumSize(350, 460)
        fit_screen(self, 920, 640)
        self.other, self.other_line = words(self, "large"), words(self, "line")
        for label in (self.other, self.other_line):
            label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.other_line.setWordWrap(True)
        self._in_qqq = ""
        self.month_names = _MonthNames(self, self.scene)
        self.own_button = QPushButton("GRANDE's trades")
        self.own_button.clicked.connect(lambda: self.load(None))
        self.choose_button = QPushButton("My other trades…")
        self.choose_button.clicked.connect(self._choose)
        self.compare_button = QPushButton("Update QQQ")
        self.compare_button.clicked.connect(self._compare)
        self.export_button = QPushButton("Export…")
        self.export_button.clicked.connect(self._export)
        self.question = QLabel("Get QQQ prices from Yahoo? Your trades are not sent.")
        self.question.setWordWrap(True)
        self.yes_button, self.no_button = QPushButton("Get prices"), QPushButton("Not now")
        self.yes_button.setObjectName("primary")
        self.yes_button.clicked.connect(lambda: self._answer(True))
        self.no_button.clicked.connect(lambda: self._answer(False))
        self.set_actions(self.question, self.yes_button, self.no_button, self.details_button, self.compare_button,
                         self.own_button, self.choose_button, self.export_button)
        self._asked = False
        self.group = QComboBox()
        self.group.setAccessibleName("Group results by")
        for label, value in (("By symbol", "symbol"), ("By month", "month"), ("By year", "year"),
                             ("By holding time", "holding")):
            self.group.addItem(label, value)
        self.group.currentIndexChanged.connect(self._render)
        self.table = ReadTable("Realized results", narrow=(0, 2, 3))
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.document().setDocumentMargin(0)
        self.notes.setAccessibleName("Coverage, exclusions and limits")
        self.status = quiet()
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.sheet.box.addWidget(self.group, 0, Qt.AlignmentFlag.AlignLeft)
        self.sheet.box.addWidget(self.table, 3)
        self.sheet.box.addWidget(self.status)
        self.sheet.box.addWidget(self.notes, 2)
        self._clear("", "Real money, after costs")

    def showEvent(self, event):
        super().showEvent(event)
        self.read_own()

    def read_own(self):
        """GRANDE's own trades need no question: they are only read, and only from this PC. Again whenever there may be more."""
        if self._task is not None and not self._task.done():
            self._task.add_done_callback(lambda _task: self.read_own())
        elif self._asked:
            self._late = True
        elif self.isVisible() and (self._loaded is None or self._own):
            self.load(None)

    def show_details(self, shown):
        super().show_details(shown)
        self._show_actions()

    def _show_actions(self):
        """Few on the picture; on the sheet also what is needed seldom."""
        loaded, sheet = self._loaded is not None, not self.sheet.isHidden()
        for part in (self.other, self.other_line, self.month_names, self.note):
            part.setVisible(not sheet)
        self.compare_button.setText("Compare with QQQ" if self._qqq is None else "Update QQQ")
        if self._asked:
            self.offer(self.question, self.yes_button, self.no_button)
            return
        old = loaded and self.table.rowCount() and (self._qqq is None or self._failed or not self._current)
        self.offer(self.details_button, *([self.compare_button] if old else []), *([] if not sheet else [
            *([] if loaded and self._own else [self.own_button]), self.choose_button, *([self.export_button] if loaded else [])]))

    def _place(self):
        super()._place()
        self.month_names.setGeometry(0, int(self.scene.place()["names"]) - 12, self.width(), round(24 * text_scale()))

    def _place_words(self, land):
        """GRANDE and QQQ stand side by side where there is room, else below each other."""
        beside = self.wide and self.width() >= 500 * text_scale() and bool(self._in_qqq)
        self.other.setText(self._in_qqq if beside or not self._in_qqq else f"{self._in_qqq} in QQQ")
        self.other_line.setVisible(beside and self.sheet.isHidden())
        if not beside:
            bottom = super()._place_words(land)
            if self._in_qqq:
                self.other.setStyleSheet(f"color: {QQQ_BLUE}; font-size: 26px;")
                self.other.setGeometry(self.edge, bottom - 12, self.width() - 2 * self.edge, 34)
                bottom += 34
            return bottom
        self.mark.adjustSize()
        self.mark.move(self.edge, 22)
        half = (self.width() - 2 * self.edge) // 2
        self.note.setWordWrap(True)
        broad = min(half, self.note.fontMetrics().horizontalAdvance(self.note.text()) + 2)
        self.note.setGeometry(self.width() - self.edge - broad, 24, broad, self.note.heightForWidth(broad))
        y = max(HEAD, self.note.geometry().bottom()) + 8
        size = min(large_font(label.text(), half - 40, (land - HEAD) * .24).pixelSize() for label in (self.large, self.other))
        for x, label, line in ((self.edge, self.large, self.line), (self.edge + half, self.other, self.other_line)):
            color = QQQ_BLUE if label is self.other else ""
            label.setStyleSheet(f"font-size: {size}px;" + (f"color: {color};" if color else ""))
            label.setGeometry(x - size // 24, y, half, int(size * 1.5))
            line.setGeometry(x, y + int(size * 1.2), half - 24, line.heightForWidth(half - 24))
        return max(self.line.geometry().bottom(), self.other_line.geometry().bottom()) + 12

    def _choose(self):
        ask_file(self, "Choose Robinhood account-activity exports",
                 Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)),
                 "CSV files (*.csv);;All files (*)", self.load, several=True)

    def load(self, paths):
        """Read these exports, or GRANDE's own live trades when there are none."""
        if self._task is not None and not self._task.done():
            return
        self._epoch += 1
        self._task = self.owner._spawn(self._read(paths, self._epoch))

    async def _read(self, paths, epoch):
        self._clear("Reading…", "Reading")
        self._set_loading(True)
        folder = self.owner.data_dir / "daily_history"
        try:
            loaded = await (asyncio.to_thread(live_trades, self.owner.data_dir / "grande_alpha.db") if paths is None
                            else asyncio.to_thread(_load, paths))
            if epoch == self._epoch:
                self._loaded, self._own = loaded, paths is None
                saved, self._current = latest_daily(folder)
                self._render()
                self.status.setText("GRANDE's own live trades, from the records on this PC" if paths is None
                                    else f"Read {', '.join(path.name for path in paths)}")
                if saved is not None and self._qqq is None:
                    await self._load_prices(saved, folder, epoch)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if epoch == self._epoch:
                nothing = paths is None and isinstance(error, ValueError)
                self._clear(str(error)[:1000], "Real money, after costs" if nothing else "They cannot be read",
                            "No trades yet" if nothing else "Trades")
        finally:
            if epoch == self._epoch:
                self._set_loading(False)

    def _set_loading(self, loading):
        if loading:
            self.setFocus()  # Not on to STOP, when the chosen button turns off.
        for button in (self.choose_button, self.own_button, self.compare_button):
            button.setEnabled(not loading)

    def _compare(self):
        """Use the newest saved prices; ask before a download that adds sessions or replaces an unusable file."""
        if self._loaded is None or self._task is not None and not self._task.done():
            return
        folder = self.owner.data_dir / "daily_history"
        saved, self._current = latest_daily(folder)
        if self._failed or not self._current:
            self._asked = True  # In the window, not in front of it: STOP must stay within reach.
            self._show_actions()
            self.no_button.setFocus()
        else:
            self._get_prices(saved, folder)

    def _answer(self, yes):
        self._asked = False
        if yes:
            self._get_prices(None, self.owner.data_dir / "daily_history")
        self._show_actions()
        if self._late:  # Something was sold while the question stood.
            self._late = False
            self.read_own()

    def _get_prices(self, path, folder):
        self._epoch += 1
        self._task = self.owner._spawn(self._load_prices(path, folder, self._epoch))

    async def _load_prices(self, path, folder, epoch):
        self.status.setText("Downloading daily prices…" if path is None else "Reading daily prices…")
        self._set_loading(True)
        try:
            if path is None:
                path, _ = await download_daily(None, folder)
                self._current = True
            closes = await asyncio.to_thread(qqq_closes, path)
            if epoch == self._epoch:
                self._qqq, self._failed = closes, False
                self._render()
                self.status.setText(f"QQQ is counted from close to close, up to {max(closes)}. Small differences say little.")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if epoch == self._epoch:
                self._failed = True
                self._render()
                self.status.setText(f"{'Prices not updated' if self._qqq else 'No comparison'}: "
                                    f"{str(error)[:1000] or 'the prices could not be read'}"
                                    + ("" if path is None else ". Compare again to download new prices."))
        finally:
            if epoch == self._epoch:
                self._set_loading(False)

    def _clear(self, status, line, large="Trades"):
        self._loaded, self._asked = None, False
        self.table.setRowCount(0)
        self.notes.setPlainText(INTRODUCTION)
        self.status.setText(status)
        self.export_button.setEnabled(False)
        self.table.hide()
        self.group.hide()
        self._say(large, line)

    def _say(self, large, line, other="", other_line="", note="", names=(), months=()):
        self.mark.setText("Results" if self._loaded else "")
        self.large.setText(large)
        self.line.setText(line)
        self._in_qqq = other
        self.other_line.setText(other_line)
        self.note.setText(note)
        self.month_names.names = names
        self.month_names.update()
        self._view = {"kind": "lake", "months": months}
        self.scene.setAccessibleName(" ".join(filter(None, (large, line, other, other and other_line, note))))
        self._show_actions()

    def _render(self):
        if self._loaded is None:
            return
        activity, history, costs = self._loaded
        report = trade_report(activity, history, self.group.currentData(), self._qqq, costs)
        headers, rows = report_table(report)
        chosen = [column for column, header in enumerate(headers) if header in COLUMNS]
        self.table.show_rows([COLUMNS[headers[column]] if self._own or headers[column] != "Realized P/L" else "Result" for column in chosen],
                             [[row[column] for column in chosen] for row in rows])
        self.notes.setPlainText("\n".join(report_notes(report, max_problems=200)).replace("-$", "−\u2060$").replace("+$", "+\u2060$"))
        self.export_button.setEnabled(bool(rows))
        self.table.setVisible(bool(rows))
        self.group.setVisible(bool(rows))
        self._tell(report, trade_report(activity, history, "month", self._qqq, costs)["groups"])

    def _tell(self, report, months):
        """What the picture and its words say."""
        totals = report["totals"]
        left_out = "" if report["complete"] else "Some trades are left out"
        shares = Counter()  # One symbol can be held in two accounts.
        for item in report["open"]:
            shares[item["symbol"]] += float(item["quantity"])
        held = briefly(shares)  # The notes name them all.
        if not totals["sale_days"]:
            self._say("No result yet", f"{held} still held" if held else "No sale has a known cost", note=left_out)
            return
        few = "Too few trades to judge" if totals["sale_days"] < FEW_SALE_DAYS else ""
        qqq = totals.get("qqq_pnl")
        names, results = _months(months)
        self._say(dollars(totals["realized_pnl"], signed=True),
                  f"{'GRANDE' if self._own else 'You'}, from sold shares, after costs{f'. {held} still held, not counted' if held else ''}",
                  dollars(qqq, signed=True),
                  "in QQQ, for some of them" if totals.get("uncompared_lots") else "the same money in QQQ",
                  ". ".join(filter(None, (left_out, few))), names, results)

    def _export(self):
        if self._loaded is None:
            return
        history = self._loaded[1]

        def write(target, _overwrite):
            try:
                self.status.setText(f"Exported {save_closed_lots(history, target)} closed lots to {target.name}")
            except (OSError, ValueError) as error:
                self.status.setText(not_saved(error))

        ask_file(self, "Export to a new file", self.owner.data_dir / "closed-lots.csv", "CSV files (*.csv)", write, save=True, replace=False)

    def _cancel_load(self):
        if self._asked:
            self._answer(False)
        self._epoch += 1
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            if self._loaded is None:
                self._clear("Cancelled", "Real money, after costs")
            else:
                self.status.setText("The comparison was cancelled")
            self._set_loading(False)

    def reject(self):
        self._cancel_load()
        super().reject()
