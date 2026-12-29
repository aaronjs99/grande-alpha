"""Prepare local session candidates; this dialog has no worker or broker access."""

from __future__ import annotations

import copy
import re
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QDateTime, QLocale
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpacerItem,
    QStackedWidget,
)

from grande_alpha.data.earnings import _number
from grande_alpha.execution.candidate_profile import (
    SESSION_FIELDS,
    candidate_template,
    check_candidate_entries,
    check_candidate_shape,
    example_candidate,
    save_candidate_document,
)
from grande_alpha.execution.situation import instant
from grande_alpha.strategy.mixed_portfolio import ETFS
from grande_alpha.strategy.registry import DEFAULT_LIVE_STRATEGY, StrategyProfile, parse_strategy
from grande_alpha.ui.file_window import ask_file, not_saved
from grande_alpha.ui.picture_window import PictureWindow, quiet, scrolled
from grande_alpha.ui.strategy_picker import CHOOSE, JSON, StrategyPicker
from grande_alpha.ui.themes import COLORS, fit_screen, level_labels, text_scale

# A field in an accepted 64 KiB candidate must fit without silent truncation.
MAX_FIELD_CHARS = 65_536

# The one list of short names for the limits. The refusals of the engine and the phone use the long ones in SESSION_FIELDS.
LIMITS = {
    "max_order_usd": "Per order", "max_exposure_usd": "Buys up to", "max_daily_notional_usd": "Per day", "max_orders": "Orders a day",
    "max_daily_loss_usd": "Loss stop", "max_orders_per_minute": "Orders a minute", "max_spread_bps": "Largest spread",
    "max_quote_age_seconds": "Oldest price",
}
# The first page.
FIRST = {"account_number": "Account", "expires_at": "Until"} | {key: LIMITS[key] for key in (
    "max_order_usd", "max_exposure_usd", "max_daily_notional_usd", "max_orders", "max_daily_loss_usd")}
NAMES = FIRST | {"allowed_symbols": "Symbols", "starts_at": "Starts", "max_orders_per_minute": LIMITS["max_orders_per_minute"],
                 "max_spread_bps": f"{LIMITS['max_spread_bps']} (0.01%)", "max_quote_age_seconds": f"{LIMITS['max_quote_age_seconds']} (seconds)"}
FUNDS = ("TQQQ", "SQQQ")
TIME = "MMM d, yyyy, h:mm AP"
# Refusals that do not begin with the name of their field.
PLACES = (("^Per-order limit|^Order cap", "max_order_usd"), ("^Scope", "starts_at"), ("(?i)expiry", "expires_at"),
          ("symbols|QQQ|universe", "allowed_symbols"), ("explicit account", "account_number"), ("order count", "max_orders"),
          ("order-rate", "max_orders_per_minute"), ("(?i)loss recovery", "loss_recovery_delay"),
          ("^Rebalance band", "rebalance_band_fraction"), ("^Volatility floor", "volatility_floor"), ("^Opening range", "strategy"))

POLICY_LABELS = {
    "max_invested_fraction": "Invested",
    "max_stock_fraction": "Stocks",
    "max_etf_fraction": "Funds",
    "max_single_stock_fraction": "One stock",
    "max_sector_fraction": "Sector",
    "max_gross_leverage_proxy": "Leverage",
    "volatility_floor": "Volatility from",
    "max_daily_volatility": "Volatility to (funds: QQQ)",
    "min_regime_confidence": "Confidence from",
    "max_spread_bps": "Rule's spread (0.01%)",
    "max_signal_age_seconds": "Signal age (seconds)",
    "max_risk_age_days": "Risk age (days)",
    "max_stock_holding_days": "Stock held (days)",
    "max_etf_holding_days": "Fund held (days)",
    "rebalance_band_fraction": "Rebalance band",
}

EARNINGS_LABELS = {
    "min_surprise_bps": "Surprise from (0.01%)",
    "min_momentum_bps": "Momentum from (0.01%)",
    "max_spread_bps": "Stock's spread (0.01%)",
    "max_event_age_days": "Report age (days)",
    "max_quote_age_seconds": "Price age (seconds)",
}


def usd(value: Any) -> str:
    """$1,000 or $2.50, and a part of a cent as it is; a missing amount is told, not hidden."""
    if not isinstance(value, int | float):
        return "$?"
    return f"${value:,.2f}".removesuffix(".00") if abs(value - round(value, 2)) < 1e-9 else f"${value:,.12g}"


def why_unfinished(document: dict, error: ValueError) -> str:
    """What this setup lacks, or what is wrong with it, in the words of the form."""
    names = NAMES | {"allowed_symbols": "Funds"}
    empty = [names[key] for key in names if key != "expires_at" and document["scope"][key] in (None, "", [])]
    empty += [labels[key] for group, labels in (("allocation_policy", POLICY_LABELS), ("earnings_thresholds", EARNINGS_LABELS))
              for key in labels if document[group][key] is None]
    if empty:
        first, *more = empty if len(empty) < 4 else [*empty[:2], f"{len(empty) - 2} more"]
        more = [f"{name[0].lower()}{name[1:]}" for name in more]
        return " and ".join(filter(None, (", ".join((first, *more[:-1])), *more[-1:]))) + " missing"
    names |= {"loss_recovery_delay": "Recovery delay"} | POLICY_LABELS | {f"earnings {key}": label for key, label in EARNINGS_LABELS.items()}
    said, long = str(error), {label: key for key, label, _kind in SESSION_FIELDS}
    key = next((key for key in names if re.match(rf"{key}\b", said)), None) or long.get(said.partition(":")[0]) or _place(said)
    return f"Check this value: {names[key]}" if key in names else said


def _place(refusal: str) -> str | None:
    return next((key for pattern, key in PLACES if re.search(pattern, refusal)), None)


def read_setup(document) -> tuple[StrategyProfile | None, str]:
    """The ETF rule of a saved setup, or why it has to be chosen again. All else in the setup must have its exact shape."""
    rule, why = DEFAULT_LIVE_STRATEGY, ""
    if isinstance(document, dict) and document.get("schema_version") == 2 and "strategy" in document:
        try:
            rule = parse_strategy(document["strategy"])
        except (TypeError, ValueError):
            rule, why = None, "Yours has changed"
        else:
            if not rule.rule.live:
                rule, why = None, f"{rule.rule.label} is for paper only"
        document = document | {"strategy": DEFAULT_LIVE_STRATEGY.as_dict()}
    check_candidate_shape(document)
    return rule, why


def _numeric(text: str, label: str, *, integer=False):
    text = text.strip().removeprefix("$")
    if not text:
        return None
    try:
        whole = re.fullmatch(r"[0-9]+", text) is not None
        if integer and not whole:
            raise ValueError()
        value = int(text) if whole else float(text)
        if integer:
            if value <= 0:
                raise ValueError()
        else:
            _number(value, label, positive=True)
        return value
    except (ValueError, OverflowError) as error:
        raise ValueError(f"{label}: " + ("write it without a comma" if "," in text else
                                         f"enter a positive {'whole number' if integer else 'number'}")) from error


def _shown(value, key="") -> str:
    """A saved value as the form shows it: money with its sign, a time on this PC's clock."""
    if value is None or not key.endswith("_at") or not (at := instant(value)):
        return "" if value is None else f"{'$' if key.endswith('_usd') else ''}{value}"
    return QLocale.c().toString(QDateTime.fromSecsSinceEpoch(int(at.timestamp())), TIME)


def _time(text, label) -> str:
    """The typed time, with the zone of this PC when it names none."""
    at, typed = instant(text), QLocale.c().toDateTime(text, TIME)
    if at is None and typed.isValid():
        at = datetime.fromtimestamp(typed.toSecsSinceEpoch()).astimezone()
    if at is None:
        raise ValueError(f"{label}: write it like Dec 28, 2026, 4:00 PM, in this PC's time")
    return at.isoformat()


class CandidateEditor(PictureWindow):
    strip, tall = 170, .4

    def __init__(self, target: Path, owner, *, document=None, example=False, in_use=lambda: False):
        super().__init__(owner, "Limits", night=True, page=True, scrolls=False)
        self.target, self.saved_path = target, None  # Where Save writes, and where it was written.
        self.in_use = in_use  # Whether a session may still trade; it reads its limits from its file.
        self.original = copy.deepcopy(document if document is not None else candidate_template())
        rule, why = read_setup(self.original)
        self.setMinimumSize(340, 440)
        fit_screen(self, 600, 820)
        self._forms, self._fields = [], {}
        self.tabs = QStackedWidget()
        self.sheet.box.addWidget(self.tabs, 1)
        self.inputs = {}
        scope = self.original["scope"]
        limits, rules = self._tab("Limits"), self._tab("Details")
        for key, label, kind in SESSION_FIELDS:
            raw = scope[key]
            control = QLineEdit(", ".join(raw) if kind == "symbols" and isinstance(raw, list) else _shown(raw, key))
            control.setPlaceholderText("no end date, this PC's time" if key == "expires_at" else "not set")
            self.inputs[key] = control
            if key == "max_order_usd":
                limits.addItem(QSpacerItem(0, 14))
            self._add_field(limits if key in FIRST else rules, key, label, control, NAMES[key])
            if key == "allowed_symbols":
                rules.addRow("", quiet("It turns the live rules on"))
                buys = QHBoxLayout()
                buys.setSpacing(10)
                self.funds = [QCheckBox(fund) for fund in FUNDS]
                for fund in self.funds:
                    fund.clicked.connect(self._choose_funds)
                    buys.addWidget(fund)
                buys.addStretch()
                limits.addRow(QLabel("Buys"), buys)
                self.strategy = StrategyPicker(empty=(CHOOSE, why) if why else None, profile=rule, night=True)
                self.strategy.changed.connect(self._edited)
                limits.addRow(QLabel("Rule"), self.strategy)
                self._fields["strategy"] = "Rule", limits, self.strategy
                control.textChanged.connect(self._show_funds)
                self._show_funds()
        accounts = self.owner.setup_dialog.accounts or ()
        self.inputs["account_number"].setPlaceholderText(f"full number{f', ends {accounts[0]}'.replace('•', '') if len(accounts) == 1 else ''}")
        for key in ("max_exposure_usd", "max_order_usd"):
            self.inputs[key].textChanged.connect(self._say)
        self.recovery_unit = QComboBox()
        self.recovery_unit.wheelEvent = lambda event: event.ignore()  # Scrolling the page must not edit it.
        for unit in ("manual", "minutes", "hours", "days", "weeks", "months", "years"):
            self.recovery_unit.addItem("when I clear it" if unit == "manual" else f"after {unit}", unit)
        if (chosen := self.recovery_unit.findData(scope["loss_recovery_unit"])) < 0:
            raise ValueError("Unknown loss recovery unit")
        self.recovery_unit.setCurrentIndex(chosen)
        self.recovery_delay = QLineEdit(_shown(scope["loss_recovery_delay"]))
        self.recovery_delay.setPlaceholderText("a whole number for a timed delay")
        self._add_field(rules, "loss_recovery_unit", "Buy again after a loss stop", self.recovery_unit)
        self._add_field(rules, "loss_recovery_delay", "Recovery delay", self.recovery_delay)
        self.recovery_unit.currentIndexChanged.connect(lambda index: rules.setRowVisible(self.recovery_delay, index > 0))
        rules.setRowVisible(self.recovery_delay, chosen > 0)
        self.policy_inputs, self.earnings_inputs = {}, {}
        for group, labels, controls, told in (
            ("allocation_policy", POLICY_LABELS, self.policy_inputs,
             "Allocation limits, not optimized"),
            ("earnings_thresholds", EARNINGS_LABELS, self.earnings_inputs, "Stocks wait for an earnings report you enter"),
        ):
            rules.addItem(QSpacerItem(0, 14))
            rules.addRow(quiet(told))
            for key, label in labels.items():
                control = controls[key] = QLineEdit(_shown(self.original[group][key]))
                control.setPlaceholderText("not set")
                self._add_field(rules, key if group == "allocation_policy" else f"earnings {key}", label, control)
        other = QPushButton("Save as…")
        other.setAutoDefault(False)
        other.clicked.connect(lambda: self._save(ask=True))
        rules.addRow("Another file", other)
        self.status = quiet()
        self.sheet.box.addWidget(self.status)
        self.save_button = QPushButton("Save")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(lambda: self._save())
        self.example_button = QPushButton("Example")
        self.example_button.clicked.connect(self.apply_example)
        self.set_actions(self.save_button, self.example_button, self.details_button)
        self.save_button.setDefault(True)
        if example:
            self.apply_example()
        self._say()

    def _say(self) -> None:
        """The sum that GRANDE may hold is the large thing here too, once it is one."""
        most, each = map(self._sum, ("max_exposure_usd", "max_order_usd"))
        self.large.setText(most or "Your limits")
        self.line.setText("You decide what GRANDE may do" if not most else f"{each} per order" if each else "")
        self.show_view({"kind": "live", "at": None}, f"{'Limits ' if most else ''}{self.large.text()}. {self.line.text()}")

    def _sum(self, key: str) -> str:
        with suppress(ValueError):
            if (value := _numeric(self.inputs[key].text(), key)) is not None:
                return usd(value)
        return ""

    def show_details(self, shown: bool) -> None:
        """This window always shows its sheet, so Details turns its page."""
        turned = self.tabs.currentIndex() == 0
        self.tabs.setCurrentIndex(int(turned))
        self.details_button.setText("Back" if turned else "Details")
        self._place()

    def _symbols(self) -> list[str]:
        return [item.upper() for item in re.split(r"[\s,]+", self.inputs["allowed_symbols"].text()) if item]

    def _show_funds(self) -> None:
        """The rule is one for the funds: without them there is none to choose."""
        for fund in self.funds:
            fund.setChecked(fund.text() in self._symbols())
        self._fields["strategy"][1].setRowVisible(self.strategy, bool(ETFS & set(self._symbols())))

    def _choose_funds(self) -> None:
        chosen = [fund.text() for fund in self.funds if fund.isChecked()]
        self.inputs["allowed_symbols"].setText(", ".join([*chosen, *(symbol for symbol in self._symbols() if symbol not in FUNDS)]))
        self._edited()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.inputs["account_number"].setFocus()

    def _tab(self, title):
        area, column = scrolled(title)
        column.setContentsMargins(0, 8, 10, 0)
        form = QFormLayout()
        form.setVerticalSpacing(6)
        form.setHorizontalSpacing(20)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        column.addLayout(form)
        column.addStretch()
        self._forms.append(form)
        self.tabs.addWidget(area)
        return form

    def resizeEvent(self, event):  # noqa: N802 - Qt API
        for form, least in zip(getattr(self, "_forms", ()), (330, 560), strict=False):
            beside = self.width() >= least * text_scale()
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows if beside else QFormLayout.RowWrapPolicy.WrapAllRows)
            level_labels(form, beside=beside)
        super().resizeEvent(event)

    def _add_field(self, form, key, name, control, shown=""):
        """`name` is the one that refusals and screen readers use, `shown` a shorter one."""
        control.setAccessibleName(name)
        if isinstance(control, QLineEdit):
            control.setMaxLength(MAX_FIELD_CHARS)
            control.setCursorPosition(0)
            control.textEdited.connect(self._edited)
        label = QLabel(shown or name)
        if key not in FIRST:
            label.setWordWrap(True)
            label.setMinimumWidth(250)
        label.setBuddy(control)
        form.addRow(label, control)
        self._fields[key if key not in self._fields else f"strategy {key}"] = name, form, control

    def _tell(self, text, shade="quiet"):
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {COLORS['night'][shade]};")

    def _edited(self):
        self._tell("")  # What was refused, or the sums of the example, no longer hold.

    def _refuse(self, text):
        """Say what is wrong where it is always in sight, by the name on the form, and go to its field."""
        said = re.match(r"(earnings )?\w*", text)[0]  # The rule's own limits have no other name in a refusal than that of the file.
        key = next((key for key, (name, *_) in reversed(self._fields.items())
                    if text.startswith(f"{name}:") or said == key.removeprefix("strategy ")), None) or _place(text)
        if key is not None:
            name, form, control = self._fields[key]
            text = re.sub(rf"^({re.escape(name)}|{key.removeprefix('strategy ')})", NAMES.get(key, name), text)
            area = self.tabs.widget(self._forms.index(form))
            if self.tabs.currentWidget() is not area:
                self.show_details(True)
            control.setFocus()
            area.ensureWidgetVisible(control, 0, 40)
        self._tell(f"Not saved. {text}", "gold")

    def apply_example(self):
        """Visible illustrative values, never an account choice or an approval."""
        example = example_candidate()
        for key, value in example["scope"].items():
            if key in self.inputs and key not in {"account_number", "allowed_symbols"}:
                self.inputs[key].setText(_shown(value, key))
                self.inputs[key].setCursorPosition(0)
        for key, value in example["earnings_thresholds"].items():
            self.earnings_inputs[key].setText(str(value))
        self.recovery_unit.setCurrentIndex(0)
        self.recovery_delay.clear()
        self._tell("An example for one hour, $10 per order")

    def _document(self):
        rule = self.strategy.profile
        if rule is None:
            if ETFS & set(self._symbols()):
                raise ValueError("Rule: choose one")
            rule = DEFAULT_LIVE_STRATEGY  # A setup without the funds has no use for it, but its file names one.
        document = copy.deepcopy(self.original) | {"schema_version": 2, "strategy": rule.as_dict()}
        scope = document["scope"]
        for key, label, kind in SESSION_FIELDS:
            text = self.inputs[key].text().strip()
            if kind in {"number", "integer"}:
                scope[key] = _numeric(text, label, integer=kind == "integer")
            elif kind == "symbols":
                scope[key] = self._symbols()
            elif kind == "time" and text:
                if instant(scope[key]) is None or text != _shown(scope[key], key):  # An untouched time keeps its seconds and its zone.
                    scope[key] = _time(text, label)
            else:
                scope[key] = text or None
        scope["loss_recovery_unit"] = self.recovery_unit.currentData()
        scope["loss_recovery_delay"] = (
            None
            if scope["loss_recovery_unit"] == "manual"
            else _numeric(self.recovery_delay.text(), "Recovery delay", integer=True)
        )
        for group, labels, controls in (
            ("allocation_policy", POLICY_LABELS, self.policy_inputs),
            ("earnings_thresholds", EARNINGS_LABELS, self.earnings_inputs),
        ):
            document[group] = {
                key: _numeric(control.text(), labels[key]) for key, control in controls.items()
            }
        check_candidate_entries(document)
        return document

    def _save(self, *, ask=False):
        """Into the one setup file of the program, or into another one under Details."""
        if self.strategy.resume_edit():
            return
        try:
            self._document()
        except ValueError as error:
            self._refuse(str(error))
            return
        if ask:
            ask_file(self, "Save these limits", self.target.with_name("limits.json"), JSON, self._save_as, save=True)
        else:
            self._save_as(self.target)

    def _save_as(self, target: Path, overwrite: bool = True) -> None:
        if target.exists() and self.in_use():
            self._tell("Not saved. A session uses this file. Save as… under Details takes another", "gold")
            return
        try:
            self.saved_path = save_candidate_document(target, self._document(), overwrite=overwrite)
        except (OSError, ValueError) as error:
            self._tell(not_saved(error), "gold")
            return
        self.accept()
