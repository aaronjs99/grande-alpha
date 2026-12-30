"""The places beside Home. What has no page of its own yet opens the window that it has always had."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from PySide6.QtWidgets import QPushButton, QWidget

from grande_alpha.ui.candidate_editor import LIMITS
from grande_alpha.ui.home import order_rows
from grande_alpha.ui.page import Facts, Page, Part, Row, button, card, heading, label, side_by_side
from grande_alpha.ui.research_desk import ResearchDesk
from grande_alpha.ui.session_components import limit_text
from grande_alpha.ui.themes import current_theme

# The five limits, and the meter that says how much of each is used.
METERS = {"max_exposure_usd": "exposure", "max_order_usd": "", "max_daily_notional_usd": "traded", "max_orders": "orders", "max_daily_loss_usd": "loss"}


def limit_facts(limits: dict, used: dict | None = None) -> list[tuple]:
    """The five limits, and of a session how much of each is used."""
    facts = []
    for key, meter in METERS.items():
        name, (spent, most) = LIMITS[key], (used or {}).get(meter) or (None, None)
        facts.append((name, limit_text(key, limits.get(key))) if spent is None or not most else
                     (name, f"{limit_text(key, round(spent, 2))} of {limit_text(key, most)}", spent / most))
    return facts


class Activity(Page):
    """What GRANDE did: today's orders, then the results, the play money and every check."""

    def __init__(self, does: dict[str, Callable[[], object]]) -> None:
        super().__init__("Activity", button("Check now", does["look"]))
        self.orders = Part(self._make_orders)
        self.first.addWidget(self.orders)
        self.second.addWidget(heading("More"))
        for sign, title, small, action in (("half", "Results", "Gains by month, fund and year", "results"), ("flask", "Play money", "Its trades and holdings", "journal"),
                                           ("clock", "All checks", "The last check, and the log", "details")):
            self.second.addWidget(Row(sign, title, small, action=does[action]))

    def tell(self, seen: dict | None, now: datetime) -> None:
        self.orders.tell(order_rows(seen["day"]["orders"], seen["told"]["night_order"], now) if seen else None)

    @staticmethod
    def _make_orders(rows: list[dict] | None) -> list[QWidget]:
        return [heading("Orders"), *([Row(**row) for row in rows or ()] or [label("Reading" if rows is None else "No orders yet", "small")])]


class Practice(Page):
    """The play money on its print."""

    theme = ""

    def __init__(self, does: dict[str, Callable[[], object]]) -> None:
        self.desk = ResearchDesk(does["play"], does["set up"], does["play strategy"])
        super().__init__("Practice", button("Compare rules", does["compare"]), filled_by=self.desk)

    def dress(self) -> None:
        super().dress()
        if self.desk.situation is not None:
            self.desk.arrange()


class Limits(Page):
    """What GRANDE may do with real money. Its one filled button is always the next step."""

    def __init__(self, does: dict[str, Callable[[], object]]) -> None:
        super().__init__("Limits")
        self._does, self._step_button = does, None
        self.step, self.rule, self.facts = Part(self._make_step), Part(self._make_rule), Part(self._make_facts)
        self.first.addWidget(self.step)
        self.first.addWidget(self.rule)
        self.first.addWidget(Row("info", "Full terms", "All that was checked, and how often GRANDE looks", action=does["live setup"]))
        self.second.addWidget(self.facts)

    def tell(self, step: tuple[str, str, QPushButton | None], limits: dict, used: dict | None, *facts: tuple[str, str], rule: str, can_change: bool) -> None:
        """`step` is what comes next and its button in the setup window, `used` how much of the limits a session has used, and `rule` the
        strategy in words, without any where the limits have no fund for it."""
        words, line, source = step
        self._step_button = source
        told = (source.text(), source.isEnabled()) if source else ("", False)
        self.step.tell(words, line, *told, can_change and told[0] != "Edit limits")
        self.rule.tell(rule)
        self.facts.tell(limit_facts(limits, used) if limits else [], [fact for fact in facts if fact[1]], bool(used))
        self.arrange()

    def _make_step(self, words: str, line: str, text: str, able: bool, can_change: bool) -> list[QWidget]:
        buttons = []
        if text:
            buttons.append(button(text, lambda: self._step_button.click(), "filled"))
            buttons[0].setEnabled(able)
        if can_change:
            buttons.append(button("Edit limits", self._does["edit limits"], "outlined"))
        return [card(label(words, "group"), *([label(f"{line[:1].upper()}{line[1:]}.")] if line else []), *([side_by_side(*buttons)] if buttons else []))]

    def _make_rule(self, rule: str) -> list[QWidget]:
        return [Row("wave", "Strategy", rule, action=self._does["strategy"])] if rule else []

    @staticmethod
    def _make_facts(limits: list[tuple], facts: list[tuple[str, str]], used: bool) -> list[QWidget]:
        if not limits:
            return []
        return [heading("Your limits"), card(Facts([*limits, *facts]), *([label("Used since 8 PM New York.", "small")] if used else []))]


class Settings(Page):
    """The look, the sign-in, and what is needed rarely."""

    theme = ""

    def __init__(self, does: dict[str, Callable[[], object]]) -> None:
        super().__init__("Settings")
        self._does, self.rows = does, Part(self._make_rows)
        self.first.addWidget(self.rows)

    def tell(self, account: str, *, can_connect: bool, connected: bool) -> None:
        self.rows.tell(current_theme(), account, can_connect and not connected)

    def _make_rows(self, look: str, account: str, can_connect: bool) -> list[QWidget]:
        does = self._does
        return [Row("sun" if look == "light" else "moon", "Look", "Real money always stands in the night", "Day" if look == "light" else "Night", action=does["theme"]),
                Row("person", "Robinhood", account, action=does["connect"] if can_connect else None),
                Row("question", "Ask your team", "A local model. May be wrong", action=does["chat"]),
                Row("clock", "Log and research tools", "MCP, for other AI programs", action=does["log"]),
                Row("info", "About", action=does["about"]), Row("power", "Exit", action=does["exit"])]
