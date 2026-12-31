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
    QSizePolicy,
    QSpacerItem,
    QStackedWidget,
)

from grande_alpha.data.earnings import _number
from grande_alpha.execution.candidate_profile import (
    AMOUNT_PRESETS,
    SESSION_FIELDS,
    check_candidate_entries,
    check_candidate_shape,
    example_candidate,
    first_candidate,
    keep_app_settings,
    night_works,
    save_candidate_document,
    wanted_night,
    with_night,
)
from grande_alpha.execution.situation import clock, instant
from grande_alpha.interfaces.phone_view import least_confidence
from grande_alpha.strategy.mixed_portfolio import ETFS
from grande_alpha.strategy.registry import DEFAULT_LIVE_STRATEGY, StrategyProfile, parse_strategy
from grande_alpha.ui.file_window import ask_file, not_saved
from grande_alpha.ui.picture_window import PictureWindow, quiet, scrolled
from grande_alpha.ui.rule_row import CHOOSE, JSON, RuleRow
from grande_alpha.ui.themes import COLORS, fit_screen, level_labels, text_scale

# A field in an accepted 64 KiB candidate must fit without silent truncation.
MAX_FIELD_CHARS = 65_536

# The one list of short names for the limits. The refusals of the engine and the phone use the long ones in SESSION_FIELDS.
LIMITS = {
    "max_exposure_usd": "Buys up to", "max_order_usd": "Per order", "max_daily_notional_usd": "Traded a day", "max_orders": "Orders a day",
    "max_daily_loss_usd": "Loss limit", "max_orders_per_minute": "Orders a minute", "max_spread_bps": "Largest spread",
    "max_quote_age_seconds": "Oldest price",
}
# The first page.
FIRST = {"account_number": "Account"} | {key: LIMITS[key] for key in AMOUNT_PRESETS[0]} | {"expires_at": "Until"}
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

# What may stay as it is set: nobody has to choose these.
FINE = {"scope": ("starts_at", "max_orders_per_minute", "max_spread_bps", "max_quote_age_seconds"), "earnings_thresholds": tuple(EARNINGS_LABELS)}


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
    if isinstance(document, dict) and document.get("schema_version") in (2, 3) and "strategy" in document:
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


def _across(text: str = "") -> QLabel:
    """A quiet text beside or below a field. With less than the whole width Qt gives it too few lines."""
    label = quiet(text)
    policy = label.sizePolicy()
    policy.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
    label.setSizePolicy(policy)
    return label


class CandidateEditor(PictureWindow):
    strip, tall = 170, .4

    def __init__(self, target: Path, owner, *, document=None, in_use=lambda: False):
        super().__init__(owner, "Limits", night=True, page=True, scrolls=False)
        self.target, self.saved_path = target, None  # Where Save writes, and where it was written.
        self.in_use = in_use  # Whether a session may still trade; it reads its limits from its file.
        document = copy.deepcopy(document if document is not None else first_candidate())
        rule, why = read_setup(document)
        self.original, example = with_night(document), example_candidate()
        for group, names in FINE.items():
            self.original[group] |= {key: example[group][key] for key in names if self.original[group][key] is None}
        self.setMinimumSize(340, 440)
        fit_screen(self, 600, 820)
        self._forms, self._fields = [], {}
        self.tabs = QStackedWidget()
        self.sheet.box.addWidget(self.tabs, 1)
        scope, long = self.original["scope"], {key: label for key, label, _kind in SESSION_FIELDS}
        limits, rules = self._tab("Limits"), self._tab("Details")
        self.inputs = {key: QLineEdit(", ".join(scope[key]) if kind == "symbols" and isinstance(scope[key], list) else _shown(scope[key], key))
                       for key, _label, kind in SESSION_FIELDS}
        for key, control in self.inputs.items():
            control.setPlaceholderText("no end date, this PC's time" if key == "expires_at" else "not set")
        # What the owner wants. Where it is not possible the switch is off all the same, and an "off" that was saved then is no choice.
        self._at_night = wanted_night(owner.data_dir, self.original)
        accounts = self.owner.setup_dialog.accounts or ()
        self.inputs["account_number"].setPlaceholderText(f"full number{f', ends {accounts[0]}'.replace('•', '') if len(accounts) == 1 else ''}")
        for key, name in NAMES.items():
            if key == "max_exposure_usd":
                self._add_presets(limits)
            self._add_field(limits if key in FIRST else rules, key, long[key], self.inputs[key], name)
            if key == "account_number":
                self._add_funds(limits, RuleRow(empty=(CHOOSE, why) if why else None, profile=rule, confidence=least_confidence(self.original)))
            elif key == "max_daily_loss_usd":
                self.small = quiet()
                limits.addRow("", _across("Stops buying. It does not sell."))
                limits.addRow(self.small)
                limits.addItem(QSpacerItem(0, 14))
            elif key == "allowed_symbols":
                rules.addRow("", _across("It turns the live rules on"))
        self.night, self.hours = QCheckBox("Trade at night"), _across()
        self.night.setObjectName("switch")
        self.night.clicked.connect(self._choose_night)
        limits.addRow("", self.night)
        limits.addRow("", self.hours)
        self.recovery_unit = QComboBox()
        self.recovery_unit.wheelEvent = lambda event: event.ignore()  # Scrolling the page must not edit it.
        for unit in ("manual", "minutes", "hours", "days", "weeks", "months", "years"):
            self.recovery_unit.addItem("when I clear it" if unit == "manual" else f"after {unit}", unit)
        if (chosen := self.recovery_unit.findData(scope["loss_recovery_unit"])) < 0:
            raise ValueError("Unknown loss recovery unit")
        self.recovery_unit.setCurrentIndex(chosen)
        self.recovery_delay = QLineEdit(_shown(scope["loss_recovery_delay"]))
        self.recovery_delay.setPlaceholderText("a whole number for a timed delay")
        self._add_field(rules, "loss_recovery_unit", "Buy again after the loss limit", self.recovery_unit)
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
        other.clicked.connect(lambda: self.save(ask=True))
        rules.addRow("Another file", other)
        self.status = quiet()
        self.sheet.box.addWidget(self.status)
        self.save_button = QPushButton("Save")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(lambda: self.save())
        self.set_actions(self.save_button, self.details_button)
        self.save_button.setDefault(True)
        self.strategy.changed.connect(self._follow)
        self.inputs["allowed_symbols"].textChanged.connect(self._show_funds)
        for key in AMOUNT_PRESETS[0]:
            self.inputs[key].textChanged.connect(self._follow)
        self._show_funds()

    def _add_funds(self, form, picker: RuleRow) -> None:
        buys = QHBoxLayout()
        buys.setSpacing(10)
        self.funds = [QCheckBox(fund) for fund in FUNDS]
        for fund in self.funds:
            fund.clicked.connect(self._choose_funds)
            buys.addWidget(fund)
        buys.addStretch()
        form.addRow(QLabel("Buys"), buys)
        self.strategy = picker
        picker.changed.connect(self._edited)
        picker.wanted.connect(self.choose_strategy)
        form.addRow(QLabel("Strategy"), picker)
        self._fields["strategy"] = "Strategy", form, picker

    def choose_strategy(self) -> None:
        """On the page Strategy, for what stands in this form. What cannot be read there counts as missing."""
        form = copy.deepcopy(self.original)
        form["scope"] |= {"allowed_symbols": self._symbols()} | {key: self._entered(key) for key in AMOUNT_PRESETS[0]}
        with suppress(ValueError):
            form["allocation_policy"] = {key: _numeric(field.text(), key) for key, field in self.policy_inputs.items()}
        self.owner.open_live_strategy(self.strategy.profile, self.strategy.set_profile, "Done", self.original, form=form, empty=self.strategy.empty, asker=self, night=self._at_night)

    def _add_presets(self, form) -> None:
        """Amounts that fit each other. None of them is chosen for the owner."""
        row, self.presets = QHBoxLayout(), []
        row.setSpacing(8)
        for amounts in AMOUNT_PRESETS:
            choice = QPushButton(usd(amounts["max_exposure_usd"]))
            choice.setObjectName("choice")
            choice.setCheckable(True)
            choice.setAutoDefault(False)
            choice.setAccessibleDescription(f"Buys up to {choice.text()}. Sets all five amounts")
            choice.clicked.connect(lambda _checked, amounts=amounts: self._choose_amounts(amounts))
            self.presets.append(choice)
            row.addWidget(choice)
        row.addStretch()
        form.addItem(QSpacerItem(0, 14))
        form.addRow(QLabel("Amounts"), row)
        form.addRow("", _across("Sets all five. Change any."))

    def _choose_amounts(self, amounts: dict) -> None:
        for key, value in amounts.items():
            self.inputs[key].setText(f"{'$' if key.endswith('_usd') else ''}{value:g}")
        self._edited()
        self._follow()

    def _choose_night(self, wanted: bool) -> None:
        self._at_night = wanted
        self._edited()
        self._follow()

    def _follow(self) -> None:
        """Say what follows from the entries. The sum that GRANDE may hold is the large thing here too, once it is one."""
        amounts, symbols = {key: self._entered(key) for key in AMOUNT_PRESETS[0]}, self._symbols()
        for choice, preset in zip(self.presets, AMOUNT_PRESETS, strict=True):
            choice.setChecked(amounts == preset)
        most, each = (value and usd(value) for value in (amounts["max_exposure_usd"], amounts["max_order_usd"]))
        self.large.setText(most or "Your limits")
        self.line.setText("You decide what GRANDE may do" if not most else f"{each} per order" if each else "")
        self.show_view({"kind": "live", "at": None}, f"{'Limits ' if most else ''}{self.large.text()}. {self.line.text()}")
        able = night_works(symbols, self.strategy.profile or DEFAULT_LIVE_STRATEGY)
        self.night.setEnabled(able)
        self.night.setChecked(able and self._at_night)
        self.hours.setText(f"{self._night_hours()}. Whole shares at a fixed price. Day and night share your limits. Past prices showed no extra gain at night." if able else
                           f"Only with {DEFAULT_LIVE_STRATEGY.rule.label}" if ETFS & set(symbols) else f"Only with {' or '.join(FUNDS)}")
        self.night.setAccessibleDescription(self.hours.text())
        self.small.setText(self.owner.night_note(symbols, amounts["max_order_usd"]) if self.night.isChecked() else "")
        self.small.setVisible(bool(self.small.text()))

    def _night_hours(self) -> str:
        """From the close to the opening in New York, on this PC's clock."""
        closes, opens = (instant((self.owner._day or {}).get(key)) for key in ("closes_at", "opens_at"))
        return f"{clock(closes)} to {clock(opens)}" if closes and opens else "Between the close and the opening"

    def _entered(self, key: str) -> float | None:
        with suppress(ValueError):
            return _numeric(self.inputs[key].text(), key, integer=key == "max_orders")
        return None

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
        self._follow()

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
        for form, least in zip(getattr(self, "_forms", ()), (360, 560), strict=False):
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
        self._tell("")  # What was refused may be right now.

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

    def _document(self):
        rule = self.strategy.profile
        if rule is None:
            if ETFS & set(self._symbols()):
                raise ValueError("Strategy: choose one")
            rule = DEFAULT_LIVE_STRATEGY  # A setup without the funds has no use for it, but its file names one.
        document = copy.deepcopy(self.original) | {"strategy": rule.as_dict()}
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
        scope["night"] = self._at_night and night_works(scope["allowed_symbols"], rule)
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

    def save(self, *, ask=False):
        """Into the one setup file of the program, or into another one under Details."""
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
            keep_app_settings(self.owner.data_dir, night=self._at_night)
        except (OSError, ValueError) as error:
            self._tell(not_saved(error), "gold")
            return
        self.accept()
