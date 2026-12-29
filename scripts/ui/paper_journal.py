"""Inspect the saved fills of play money without starting a worker or connecting a broker."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime
from decimal import Decimal

from PySide6.QtWidgets import (
    QComboBox,
    QPushButton,
)

from grande_alpha.domain.policy import EASTERN
from grande_alpha.execution.situation import (
    DEMO_DAYS,
    DEMO_MINUTES,
    clock,
    dollars,
    rule_name,
)
from grande_alpha.research.paper.journal import read_journal, save_journal_csv
from grande_alpha.strategy.registry import parse_strategy
from grande_alpha.ui.file_window import ask_file, not_saved
from grande_alpha.ui.picture_window import PictureWindow, ReadTable, quiet, words
from grande_alpha.ui.research_desk import moments, trading_days
from grande_alpha.ui.strategy_picker import save_profile
from grande_alpha.ui.themes import fit_screen


class PaperJournalDialog(PictureWindow):
    def __init__(self, owner):
        super().__init__(owner, 'Paper')
        self._path = owner.data_dir / 'agent-paper.db'
        self._snapshot = self._profile = None
        self._task = None
        self._epoch = 0
        self._closed = False
        self.setMinimumSize(350, 440)
        fit_screen(self, 920, 640)
        self.sessions = QComboBox(self)
        self.sessions.setAccessibleName('Saved paper session')
        self.sessions.activated.connect(self._selected)
        self.start_label = words(self, 'eyebrow')
        self.table = ReadTable('Saved trades with play money, newest first', narrow=(0, 2, 3, 6))
        self.status = quiet()
        self.sheet.box.addWidget(self.table, 1)
        self.sheet.box.addWidget(self.status)
        self.older_button = QPushButton('Older')
        self.older_button.clicked.connect(self._older)
        self.export_button = QPushButton('Export…')
        self.export_button.clicked.connect(self._export)
        self.rule_button = QPushButton('Save rule…')
        self.rule_button.clicked.connect(self._save_rule)
        self.set_actions(self.details_button, self.older_button, self.export_button, self.rule_button)
        self._say('Paper', 'Reading the saved runs')
        self._set_busy(False)

    def _say(self, large, line, view=None):
        """The words and the picture; without a run there is only the empty print."""
        self.large.setText(large)
        self.line.setText(line)
        self.show_view({'kind': 'print', 'light': 'point', 'at': 0} | (view or {}), f'{self.mark.text()} {large}. {line}')
        self.show_details(not self.sheet.isHidden() and self._snapshot is not None)

    def show_details(self, shown):
        super().show_details(shown)
        self.older_button.setVisible(shown and self._older_page() is not None)
        self.export_button.setVisible(shown and bool(self._snapshot and self._snapshot['fills']))
        self.rule_button.setVisible(shown and self._profile is not None)
        self.start_label.setVisible(not shown and bool(self.start_label.text()))
        self._place()

    def _place(self):
        self.start_label.adjustSize()
        self._view['name'] = self.start_label.width()
        super()._place()
        self.sessions.adjustSize()
        self.sessions.move(self.width() - self.edge - self.sessions.width(), 12)
        self.sessions.raise_()
        self.start_label.move(*(round(at) for at in self.scene.place()['start']))

    def showEvent(self, event):  # noqa: N802 - Qt API
        super().showEvent(event)
        self._closed = False
        self.refresh()

    def refresh(self):
        self._reload(self.sessions.currentData(), None)

    def _selected(self, _index):
        self.refresh()

    def _older_page(self):
        return self._snapshot and self._snapshot['next_before']

    def _older(self):
        if (before := self._older_page()) is not None:
            self._reload(self._snapshot['session']['session_id'], before)

    def _reload(self, session_id, before):
        if self._task is not None and not self._task.done():
            return
        self._epoch += 1
        self._task = self.owner._spawn(self._load(session_id, before, self._epoch))

    async def _load(self, session_id, before, epoch):
        self._set_busy(True)
        try:
            result = await asyncio.to_thread(read_journal, self._path, session_id=session_id, before=before, limit=100)
            if not self._closed and epoch == self._epoch:
                self._render(result)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if not self._closed and epoch == self._epoch:
                self._snapshot = self._profile = None
                self.table.setRowCount(0)
                self.status.setText(str(error)[:1000])
                self._empty('No journal', 'The saved runs cannot be read')
        finally:
            if not self._closed and epoch == self._epoch:
                self._set_busy(False)

    def _empty(self, large, line):
        self.mark.clear()
        self.start_label.clear()
        self.sessions.hide()
        self._say(large, line)

    def _render(self, result):
        self._snapshot, self._profile = deepcopy(result), None
        self.sessions.clear()
        for session in result['sessions']:
            at = datetime.fromisoformat(session['created_at']).astimezone()
            source = '' if session['source'] == 'demo' else ', real prices'
            self.sessions.addItem(f'{at:%b %d}, {clock(at)}{source}', session['session_id'])
        selected = result['session']
        demo = selected is not None and selected['source'] == 'demo'
        if selected is None:
            self.table.setRowCount(0)
            self._empty('No paper yet', 'Start it on the desk')
            return
        self.sessions.setVisible(True)
        self.sessions.setCurrentIndex(self.sessions.findData(selected['session_id']))
        shown = []
        for fill in result['fills']:
            at = datetime.fromisoformat(fill['filled_at']).astimezone(EASTERN if demo else None)
            at = at.strftime('%Y-%m-%d %H:%M:%S')
            shown.append((str(fill['number']), at, fill['key'].split(':')[-1], fill['side'], f"{Decimal(fill['quantity']):.6f}",
                          dollars(fill['price']), dollars(fill['realized_pnl'], signed=True) if fill['side'] == 'sell' else ''))
        # The saved decimals stay readable in full, as the export writes them.
        fields = ('number', 'filled_at', 'key', 'side', 'quantity', 'price', 'realized_pnl')
        self.table.show_rows(('Trade', 'Demo time' if demo else 'Time (local)', 'What', 'Side', 'Quantity', 'Price', 'Result'),
                             shown, [[fill[name] for name in fields] for fill in result['fills']])
        count = len(result['fills'])
        pages = f'{count} of {result["fill_count"]} trades, newest first. Export saves these. '
        if len(result['sessions']) >= 100:
            pages += 'Only the latest 100 runs can be chosen. '
        told, name = '', selected.get('strategy_label') or ''
        if name:
            told = f'Rule {name}. '
            try:  # Reading an old run never sets up a new one: the rule can only be saved to a file.
                self._profile = parse_strategy(selected.get('strategy_profile'))
                if self._profile.fingerprint != selected.get('strategy_fingerprint'):
                    raise ValueError('its saved fingerprint differs')
            except ValueError as error:
                self._profile = None
                told += f'It cannot be saved for use: {error}. '
        self.status.setText(told + pages + 'Prices can be old, and fills leave out fees and liquidity. Says nothing about live.')
        self.mark.setText('Demo' if demo else 'Paper')
        equity, start = selected.get('equity'), selected['initial_cash']
        self.start_label.setText(f'${Decimal(start):,.0f}')
        trades = f"{result['fill_count']} trade{'' if result['fill_count'] == 1 else 's'}"
        gain = '' if equity is None else dollars(Decimal(equity) - Decimal(start), signed=True)
        self._say('Paper' if equity is None else dollars(equity), f'{gain or trades}, {rule_name(name)}' if name else
                  f'{gain} after {trades}' if gain else trades,
                  self._picture(selected))

    @staticmethod
    def _picture(session):
        """The saved curve: a demo against its half hour or its two days, a run on real prices against its own length."""
        points = moments(session['equity_history'])
        if not points:
            return {}
        if session['source'] == 'demo' and session.get('strategy_label'):
            days = trading_days(points)
            length = max(DEMO_DAYS, days[-1])
            return {'at': days[-1] / length, 'start': float(session['initial_cash']),
                    'curve': [(day / length, value) for day, (_at, value) in zip(days, points, strict=True)]}
        first, last = points[0][0], points[-1][0]
        length = max(last - first, DEMO_MINUTES * 60 - 30 if session['source'] == 'demo' else 1)
        return {'at': (last - first) / length, 'start': float(session['initial_cash']),
                'curve': [((at - first) / length, value) for at, value in points]}

    def _set_busy(self, busy):
        self.sessions.setEnabled(not busy)
        self.older_button.setEnabled(not busy)
        self.export_button.setEnabled(not busy and bool(self._snapshot and self._snapshot['fills']))

    def _save_rule(self):
        if self._profile is not None:
            save_profile(self, self._profile, self.status.setText)

    def _export(self):
        if self._snapshot is None or not self._snapshot['fills']:
            return
        snapshot = self._snapshot  # The page that was on screen, also when another one is chosen meanwhile.

        def write(target, overwrite):
            try:
                save_journal_csv(snapshot, target, overwrite=overwrite)
                self.status.setText(f'Exported {len(snapshot["fills"])} trades to {target.name}.')
            except (OSError, ValueError) as error:
                self.status.setText(not_saved(error))

        ask_file(self, 'Export these trades', self.owner.data_dir / 'paper-fills.csv', 'CSV files (*.csv)', write, save=True)

    def _cancel_load(self):
        self._closed = True
        self._epoch += 1
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()

    def reject(self):
        self._cancel_load()
        super().reject()
