from __future__ import annotations

from collections import deque
from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QTextOption
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from grande_alpha.execution.worker_control import MAX_POLL_SECONDS
from grande_alpha.ui.strategy_picker import StrategyPicker

SIGN_IN_PROMPT = (
    "Connecting… Your browser may open a Robinhood page, possibly behind this window. Finish signing in there "
    "within five minutes, then return here."
)
REVIEW_PROMPT = ""
START_PROMPT = "Real money · Review required"


class _OptionLabel(QLabel):
    """A wrapping label that keeps its native checkbox's mouse and keyboard action."""

    def __init__(self, text: str, checkbox: QCheckBox) -> None:
        super().__init__(text)
        self.checkbox = checkbox
        self.setWordWrap(True)
        self.setMinimumWidth(0)
        policy = self.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        self.setSizePolicy(policy)
        self.setBuddy(checkbox)
        checkbox.setAccessibleName(text)
        checkbox.installEventFilter(self)
        self.setEnabled(checkbox.isEnabled())

    def eventFilter(self, watched, event):  # noqa: N802 - Qt API
        if watched is self.checkbox and event.type() == QEvent.Type.EnabledChange:
            self.setEnabled(self.checkbox.isEnabled())
        return super().eventFilter(watched, event)

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton and self.checkbox.isEnabled():
            self.checkbox.click()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class SessionPanelBuilder:
    def _build_monitor_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("card")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(11)

        heading = QLabel("Broker session monitor")
        heading.setObjectName("dialogTitle")
        self.monitor_summary = QLabel("No broker session")
        self.monitor_summary.setObjectName("settingsDescription")
        self.monitor_summary.setWordWrap(True)

        cycle_heading = QLabel("Latest strategy check")
        cycle_heading.setObjectName("settingsDescription")
        self.monitor_cycle = QLabel("No check yet")
        self.monitor_cycle.setObjectName("dialogTitle")
        self.monitor_cycle.setWordWrap(True)
        self.monitor_cycle_time = QLabel("")
        self.monitor_cycle_time.setObjectName("settingsDescription")
        self.monitor_cycle_time.setWordWrap(True)
        self.monitor_cycle_time.setTextFormat(Qt.TextFormat.PlainText)  # It quotes the broker's order state.

        data_heading = QLabel("Market data")
        data_heading.setObjectName("settingsDescription")
        self.monitor_data = QLabel("No prices read yet")
        self.monitor_data.setWordWrap(True)
        self.monitor_idle = QLabel("")
        self.monitor_idle.setObjectName("settingsDescription")
        self.monitor_idle.setWordWrap(True)

        self.monitor_note = QLabel("Verify fills and holdings with Robinhood.")
        self.monitor_note.setObjectName("settingsDescription")
        self.monitor_note.setWordWrap(True)

        for widget in (
            heading,
            self.monitor_summary,
            cycle_heading,
            self.monitor_cycle,
            self.monitor_cycle_time,
            data_heading,
            self.monitor_data,
            self.monitor_idle,
            self.monitor_note,
        ):
            layout.addWidget(widget)
        layout.addStretch()
        return panel

    def _build_flow_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("card")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(11)

        self.connect_group = QGroupBox("1  Connect")
        connect_layout = QVBoxLayout(self.connect_group)
        self.connect_button = QPushButton("Connect Robinhood")
        self.connect_button.setObjectName("primary")
        self.connect_button.clicked.connect(lambda: self._spawn(self._connect()))
        self.connect_detail = QLabel("Not connected")
        self.connect_detail.setObjectName("settingsDescription")
        self.connect_detail.setWordWrap(True)
        connect_layout.addWidget(self.connect_button)
        connect_layout.addWidget(self.connect_detail)
        layout.addWidget(self.connect_group)

        self.limits_group = QGroupBox("2  Set limits")
        limits_layout = QVBoxLayout(self.limits_group)
        self.limits_group.setToolTip("Choose a setup file. Edit setup changes its settings and saves a new copy.")

        candidate_row = QHBoxLayout()
        self.candidate_edit = QLineEdit()
        self.candidate_edit.setPlaceholderText("Choose or prepare a setup (.json)")
        self.candidate_edit.setReadOnly(True)
        self.candidate_edit.setAccessibleName("Session setup file")
        candidate_button = QPushButton("Choose…")
        candidate_button.clicked.connect(self._choose_candidate)
        candidate_row.addWidget(self.candidate_edit, 1)
        candidate_row.addWidget(candidate_button)
        limits_layout.addLayout(candidate_row)
        prepare_row = QHBoxLayout()
        self.new_candidate_button = QPushButton("New session…")
        self.new_candidate_button.clicked.connect(lambda: self._edit_candidate(new=True))
        self.edit_candidate_button = QPushButton("Edit setup…")
        self.edit_candidate_button.clicked.connect(lambda: self._edit_candidate(new=False))
        prepare_row.addWidget(self.new_candidate_button)
        prepare_row.addWidget(self.edit_candidate_button)
        prepare_row.addStretch()
        limits_layout.addLayout(prepare_row)

        self.candidate_limits = QPlainTextEdit()
        self.candidate_limits.setAccessibleName("Limits of the chosen setup")
        self.candidate_limits.setReadOnly(True)
        self.candidate_limits.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.candidate_limits.setFixedHeight(126)
        self.candidate_limits.setVisible(False)
        self.candidate_limits.textChanged.connect(
            lambda: self.candidate_limits.setVisible(bool(self.candidate_limits.toPlainText())))
        limits_layout.addWidget(self.candidate_limits)

        files = QWidget()
        support_form = QFormLayout(files)
        support_form.setContentsMargins(0, 0, 0, 0)
        support_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self._setup_forms.append(support_form)
        self.authorization_edit = QLineEdit(str(self.data_dir / "mixed-authorization.json"))
        self.authorization_edit.setAccessibleName("File that holds your approval")
        self.authorization_edit.textChanged.connect(self._review_input_changed)
        authorization_row = self._path_row(self.authorization_edit, self._choose_authorization)
        support_form.addRow("Your approval", authorization_row)
        self.earnings_edit = QLineEdit(str(self.data_dir / "earnings.db"))
        self.earnings_edit.setAccessibleName("Local earnings observations database")
        self.earnings_edit.textChanged.connect(self._review_input_changed)
        earnings_row = self._path_row(self.earnings_edit, self._choose_earnings_database)
        support_form.addRow("Earnings data", earnings_row)
        self.poll_seconds = QDoubleSpinBox()
        self.poll_seconds.wheelEvent = lambda event: event.ignore()  # Scrolling the page must not edit it.
        # Accept either decimal sign; Qt drops the other one, which turned 2.5 into 25 on a German PC.
        point, validate = self.poll_seconds.locale().decimalPoint(), self.poll_seconds.validate
        self.poll_seconds.validate = lambda text, at: validate(text.replace(",", point).replace(".", point), at)
        self.poll_seconds.setRange(0.25, MAX_POLL_SECONDS)
        self.poll_seconds.setDecimals(2)
        self.poll_seconds.setValue(5.0)
        self.poll_seconds.setSuffix(" s")
        self.poll_seconds.valueChanged.connect(self._review_input_changed)
        cadence = QHBoxLayout()
        cadence.addWidget(QLabel("Check every"))
        cadence.addWidget(self.poll_seconds)
        cadence.addStretch()
        paths_button = QPushButton("Files")
        paths_button.setAccessibleName("Approval and earnings files")
        paths_button.setCheckable(True)
        paths_button.toggled.connect(files.setVisible)
        files.hide()
        cadence.addWidget(paths_button)
        limits_layout.addLayout(cadence)
        limits_layout.addWidget(files)

        self.candidate_state = QLabel()
        self.candidate_state.setTextFormat(Qt.TextFormat.PlainText)
        self.candidate_state.setObjectName("settingsDescription")
        self.candidate_state.setWordWrap(True)
        limits_layout.addWidget(self.candidate_state)
        layout.addWidget(self.limits_group)

        self.review_group = QGroupBox("3  Review")
        review_layout = QVBoxLayout(self.review_group)
        self.review_summary = QPlainTextEdit(REVIEW_PROMPT)
        self.review_summary.setReadOnly(True)
        self.review_summary.setAccessibleName("Complete reviewed session")
        self.review_summary.setMinimumHeight(92)
        self.review_summary.setMaximumHeight(260)
        self.review_summary.hide()
        self.review_summary.textChanged.connect(
            lambda: self.review_summary.setVisible(bool(self.review_summary.toPlainText())))
        self.review_button = QPushButton("Review exact session")
        self.review_button.clicked.connect(lambda: self._spawn(self._review()))
        review_layout.addWidget(self.review_summary)
        review_layout.addWidget(self.review_button)
        layout.addWidget(self.review_group)

        self.start_group = QGroupBox("4  Start")
        start_layout = QVBoxLayout(self.start_group)
        self.start_summary = QLabel(START_PROMPT)
        self.start_summary.setObjectName("settingsDescription")
        self.start_summary.setWordWrap(True)
        self.start_button = QPushButton("Review first")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self._prompt_start)
        start_layout.addWidget(self.start_summary)
        start_layout.addWidget(self.start_button)
        layout.addWidget(self.start_group)

        layout.addStretch()
        return panel

    def _build_paper_panel(self) -> QWidget:
        self.research_panel = QFrame()
        self.research_panel.setObjectName("card")
        research_layout = QVBoxLayout(self.research_panel)
        research_layout.setContentsMargins(12, 10, 12, 12)
        self.research_status = QLabel("Off · orders unavailable")
        self.research_status.setWordWrap(True)
        policy = self.research_status.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        self.research_status.setSizePolicy(policy)
        self.research_status.setMinimumWidth(0)
        self.research_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.research_button = QPushButton("Enable research MCP")
        self.research_button.clicked.connect(lambda: self._spawn(self._toggle_research()))
        paper_form = QFormLayout()
        paper_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self._setup_forms.append(paper_form)
        self.paper_source = QComboBox()
        self.paper_source.wheelEvent = lambda event: event.ignore()
        self.paper_source.addItem("Synthetic demo", "demo")
        self.paper_source.addItem("Current broker quotes", "broker_quotes")
        self.paper_strategy = StrategyPicker(empty="Stocks + crypto")
        self.paper_initial_cash = QLineEdit("1000")
        self.paper_initial_cash.setAccessibleName("Virtual starting cash")
        self.paper_initial_cash.setPlaceholderText("Virtual starting cash")
        self.paper_trade_cash = QLineEdit("100")
        self.paper_trade_cash.setAccessibleName("Virtual cash per entry")
        self.paper_trade_cash.setPlaceholderText("Virtual cash per entry")
        self.paper_loop_demo, repeat_row = self._paper_option("Repeat")
        self.paper_news, news_row = self._paper_option("Headlines")
        self.paper_social, social_row = self._paper_option("Bluesky · unverified")
        self.paper_social.setEnabled(False)
        self.paper_local_ai, ai_row = self._paper_option("Ollama · advisory")
        self.paper_ai_model = QLineEdit()
        self.paper_ai_model.setPlaceholderText("Installed local model name")
        self.paper_ai_model.setEnabled(False)
        paper_form.addRow("Price source", self.paper_source)
        paper_form.addRow("Strategy", self.paper_strategy)
        paper_form.addRow("Virtual cash ($)", self.paper_initial_cash)
        paper_form.addRow("Per entry ($)", self.paper_trade_cash)
        paper_form.addRow("Demo", repeat_row)
        paper_form.addRow("Research", news_row)
        paper_form.addRow("Social", social_row)
        paper_form.addRow("Local AI", ai_row)
        paper_form.addRow("Ollama model", self.paper_ai_model)
        self._paper_extras = (paper_form, (news_row, social_row, ai_row, self.paper_ai_model))
        research_layout.addLayout(paper_form)
        paper_buttons = QHBoxLayout()
        paper_buttons.setSpacing(6)
        self.paper_start_button = QPushButton("Start paper")
        self.paper_start_button.setObjectName("primary")
        self.paper_start_button.clicked.connect(lambda: self._spawn(self._start_paper()))
        self.paper_stop_button = QPushButton("Stop paper")
        self.paper_stop_button.clicked.connect(lambda: self._spawn(self._stop_paper()))
        self.paper_stop_button.setEnabled(False)
        for button in (self.paper_start_button, self.paper_stop_button):
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        paper_buttons.addWidget(self.paper_start_button)
        paper_buttons.addWidget(self.paper_stop_button)
        research_layout.addLayout(paper_buttons)
        self.paper_initial_cash.textChanged.connect(self._refresh_controls)
        self.paper_trade_cash.textChanged.connect(self._refresh_controls)
        self.paper_source.currentIndexChanged.connect(self._refresh_controls)
        self.paper_source.currentIndexChanged.connect(self._update_paper_options)
        self.paper_strategy.changed.connect(self._update_paper_options)
        self.paper_loop_demo.toggled.connect(self._refresh_controls)
        self.paper_news.toggled.connect(self.paper_social.setEnabled)
        self.paper_news.toggled.connect(
            lambda enabled: self.paper_social.setChecked(False) if not enabled else None
        )
        self.paper_local_ai.toggled.connect(self.paper_ai_model.setEnabled)
        self.paper_local_ai.toggled.connect(self._refresh_controls)
        self.paper_ai_model.textChanged.connect(self._refresh_controls)
        research_layout.addStretch()
        return self.research_panel

    def _update_paper_options(self) -> None:
        current_quotes = self.paper_source.currentData() == "broker_quotes"
        self.paper_loop_demo.setEnabled(not current_quotes)
        if current_quotes:
            self.paper_loop_demo.setChecked(False)
        extras = current_quotes and self.paper_strategy.profile is None
        form, rows = self._paper_extras
        form.setRowVisible(self.paper_loop_demo.parentWidget(), not current_quotes)
        for row in rows:
            form.setRowVisible(row, extras)
        self.paper_news.setEnabled(extras)
        if not extras:
            self.paper_news.setChecked(False)
            self.paper_social.setChecked(False)
            self.paper_local_ai.setChecked(False)
        self.paper_social.setEnabled(extras and self.paper_news.isChecked())
        self.paper_local_ai.setEnabled(extras)
        self.paper_ai_model.setEnabled(extras and self.paper_local_ai.isChecked())
        self._refresh_controls()

    @staticmethod
    def _paper_option(text: str) -> tuple[QCheckBox, QWidget]:
        checkbox = QCheckBox()
        label = _OptionLabel(text, checkbox)
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        layout.addWidget(checkbox, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(label, 1)
        return checkbox, row

    @staticmethod
    def _path_row(line_edit: QLineEdit, callback: Callable[[], None]) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        button = QPushButton("Choose…")
        button.clicked.connect(callback)
        layout.addWidget(line_edit, 1)
        layout.addWidget(button)
        return row

    def _build_activity_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("card")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 12, 14, 14)
        title = QLabel("Activity")
        title.setObjectName("dialogTitle")
        self._activity_log = deque(maxlen=200)
        self.activity = QTextEdit()
        self.activity.setReadOnly(True)
        self.activity.setAccessibleName("Session activity")
        layout.addWidget(title)
        layout.addWidget(self.activity, 1)
        self._log("info", "Ready")
        return panel
