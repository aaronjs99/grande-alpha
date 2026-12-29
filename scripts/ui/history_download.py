"""User-started historical download with masked keys. Nothing leaves this PC before Download is pressed."""

from __future__ import annotations

import asyncio

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
)

from grande_alpha.research.alpaca_history import (
    AlpacaHistoricalDataProvider,
    load_alpaca_credentials,
    save_alpaca_credentials,
)
from grande_alpha.ui.picture_window import PictureWindow, quiet
from grande_alpha.ui.themes import fit_screen, level_labels


class HistoryDownloadDialog(PictureWindow):
    history_ready = Signal(object)

    def __init__(self, comparison):
        super().__init__(comparison.owner, "Get prices", page=True)
        self._task = None
        self._closed = False
        self.setMinimumSize(350, 460)
        fit_screen(self, 560, 640)
        self.interval = QComboBox()
        self.interval.addItem("5 minutes", "5m")
        self.interval.addItem("1 minute, needs more memory", "1m")
        self.days = QSpinBox()
        self.days.setRange(1, 60)
        self.days.setValue(60)
        self.key, self.secret = QLineEdit(), QLineEdit()
        for field in (self.key, self.secret):
            field.setEchoMode(QLineEdit.EchoMode.Password)
            field.setMaxLength(512)
        self.form = form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setVerticalSpacing(6)
        form.addRow("Last days", self.days)
        form.addRow("Prices every", self.interval)
        signup = QLabel('<a href="https://app.alpaca.markets/">Get free keys at Alpaca</a>')
        signup.setOpenExternalLinks(True)
        self.remember = QCheckBox("Keep the keys safe on this PC")
        self.remember.setChecked(True)
        form.addRow("API key", self.key)
        form.addRow("API secret", self.secret)
        form.addRow(self.remember)
        form.addRow(signup)
        level_labels(form, beside=True)
        self.status = quiet("QQQ, TQQQ and SQQQ from Alpaca. Nothing is traded.")
        self.sheet.box.addWidget(self.status)
        self.sheet.box.addLayout(form)
        self.sheet.box.addStretch()
        self.download_button, self.change_button = QPushButton("Download"), QPushButton("Change keys")
        self.download_button.setObjectName("primary")
        self.download_button.clicked.connect(self._begin)
        self.change_button.clicked.connect(lambda: self._ask_keys(True))
        self.set_actions(self.download_button, self.change_button)
        self.details_button.hide()
        try:
            load_alpaca_credentials()
            self._ask_keys(False)
        except (RuntimeError, ValueError):
            self._ask_keys(True)
        self.days.valueChanged.connect(self._say)
        self._say()

    def _ask_keys(self, needed):
        """The fields for the keys, which stay away while a saved pair is used."""
        for row in range(2, self.form.rowCount()):
            self.form.setRowVisible(row, needed)
        self.offer(self.download_button, *([] if needed else [self.change_button]))

    def _say(self):
        days = self.days.value()
        self.large.setText(f"{days} day{'' if days == 1 else 's'} of prices")
        self.show_view({"kind": "print", "light": "point", "at": None}, self.large.text())

    def _begin(self):
        if self._task is None or self._task.done():
            self._task = self.owner._spawn(self._download())

    async def _download(self):
        self.download_button.setEnabled(False)
        for widget in (self.interval, self.days, self.key, self.secret, self.remember):
            widget.setEnabled(False)
        credentials = (self.key.text(), self.secret.text()) if self.key.text() or self.secret.text() else None
        self.key.clear()
        self.secret.clear()
        try:
            provider = AlpacaHistoricalDataProvider(credentials=credentials,
                                                  cache_dir=self.owner.data_dir / "sandbox_cache")
            self.status.setText("Downloading… Closing this window cancels it.")
            # A newly typed key must succeed against the provider before it can replace
            # remembered credentials; an existing cache cannot validate new credentials.
            bundle = await provider.fetch(self.days.value(), self.interval.currentData(), use_cache=credentials is None)
            if self._closed:
                return
            message = ""
            if credentials is not None and self.remember.isChecked():
                try:
                    await asyncio.to_thread(save_alpaca_credentials, credentials)
                except RuntimeError:
                    message = " The keys could not be remembered."
            if not self._closed:
                self.status.setText(f"Saved {bundle.quality.sessions} sessions.{message}")
                self.history_ready.emit(provider.cache_path)
                if not message:
                    self._closed = True
                    self.accept()
        except asyncio.CancelledError:
            raise
        except (ValueError, RuntimeError) as error:
            if not self._closed:
                self.status.setText(str(error))
        except Exception:
            if not self._closed:
                self.status.setText("Not downloaded or not saved. Check the connection and the data folder.")
        finally:
            credentials = None
            if not self._closed:
                for widget in (self.interval, self.days, self.key, self.secret, self.remember):
                    widget.setEnabled(True)
                self.download_button.setEnabled(True)

    def reject(self):
        self._closed = True
        self.key.clear()
        self.secret.clear()
        if self._task is not None and not self._task.done():
            self._task.cancel()
        super().reject()
