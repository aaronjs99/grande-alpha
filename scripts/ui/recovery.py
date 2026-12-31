"""What follows an interruption: go on with the saved session, clear an order without an answer, or end a pause of buying."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from functools import partial

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QBoxLayout, QWidget

from grande_alpha.execution.situation import dollars, instant, shares, when
from grande_alpha.execution.worker_status import saved_live_session, session_end
from grande_alpha.ui.approval import TypedWord
from grande_alpha.ui.page import Facts, Page, Part, Row, button, card, label, side_by_side
from grande_alpha.ui.places import limit_facts
from grande_alpha.ui.themes import grown


class Typed(QWidget):
    """The word that the owner types, and the button that only then can be pressed: beside it, or below it where there is no room."""

    def __init__(self, word: str, action: Callable[[], object], text: str, kind: str) -> None:
        super().__init__()
        self._say, self.entry, self.press = label("Type", wraps=False), TypedWord(word), button(text, action, kind)
        self.press.setEnabled(False)
        self.entry.textChanged.connect(lambda: self.press.setEnabled(self.entry.complete))
        self._line = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._line.setContentsMargins(0, 0, 0, 0)
        for part in (side_by_side(self._say, self.entry), self.press):
            self._line.addWidget(part)
        self._line.addStretch(1)

    def minimumSizeHint(self) -> QSize:
        return QSize(max(self._say.sizeHint().width() + grown(100), self.press.sizeHint().width()), super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        room = self.width() - self._say.sizeHint().width() - 16
        beside = room - self.press.sizeHint().width() >= grown(120)
        self._line.setDirection(QBoxLayout.Direction.LeftToRight if beside else QBoxLayout.Direction.TopToBottom)
        self.entry.fit(min(grown(220), room - self.press.sizeHint().width() * beside))


class Resume(Page):
    """An interrupted session goes on under the terms that were approved, after the owner has typed the word."""

    def __init__(self, does: dict[str, Callable[[], object]]) -> None:
        super().__init__("Resume")
        line = Typed("RESUME", does["go on"], "Resume", "filled")
        self.entry, self.press = line.entry, line.press
        self.told = Part(self._make_facts)
        self.first.addWidget(self.told)
        self.second.addWidget(card(label("GRANDE checks everything again first."), label("Only this device may trade. Stop your phone first."),
                                   label("STOP does not sell. You can lose all of it.")))
        self.second.addWidget(line)

    def tell(self, account: str, held: str, limits: dict, rule: str, ends: str) -> None:
        self.told.tell(account, held, limit_facts(limits) if limits else [("Your limits", "Not known")], rule, ends)

    @staticmethod
    def _make_facts(account: str, held: str, limits: list[tuple], rule: str, ends: str) -> list[QWidget]:
        return [Row("person", f"Account {account}" if account else "Account not known", f"{held} still held" if held else ""), card(Facts([*limits, ("Strategy", rule), ("Ends", ends)]))]


class Resolve(Page):
    """An order that GRANDE could not settle by itself. After a look at Robinhood stands here the one order there that fits, for the owner to
    recognise, or else what is in the way, or his word that there is none."""

    def __init__(self, does: dict[str, Callable[..., object]]) -> None:
        super().__init__("One order has no answer")
        self._does, self.listed = does, Part(self._make)
        self.first.addWidget(self.listed)

    def tell(self, lost: list[dict], found: list[dict] | None, now: datetime, *, stopped: bool, connected: bool, busy: bool) -> None:
        """`lost` are the orders in question by the records, and `found` those of the engine, each with what it `looked` up."""
        def row(order: dict, title: str) -> dict[str, str]:
            at, paid, quantity = instant(order.get("submitted_at") or order.get("created_at") or order.get("at")), order.get("dollar_amount") or order.get("dollars"), order.get("quantity")
            return {"sign": order["side"], "title": title, "small": when(at, now) if at else "", "value": dollars(paid) if paid else f"{shares({'': quantity}).strip()} shares" if quantity else ""}

        rows = []
        for order in lost if found is None else found:
            looked = order.get("looked") or {}
            offer = looked.get("offer")
            rows.append((row(order, f"{'Bought' if order['side'] == 'buy' else 'Sold'} {order['symbol']}?"), order.get("ref", ""), ". ".join(looked.get("reasons") or ()),
                         offer and row(offer, f"{offer['side'].title()} {offer['symbol']}"), offer["order_id"] if offer else ""))
        self.listed.tell(rows, found is not None, stopped, connected, busy)

    def _make(self, rows: list[tuple], looked: bool, stopped: bool, connected: bool, busy: bool) -> list[QWidget]:
        parts = []
        for row, ref, reasons, offer, order_id in rows:
            parts.append(Row(**row))
            if not looked or not stopped:
                continue
            if offer:
                parts += [label("One order at Robinhood fits:"), Row(**offer), card(label("If you did not place it, it is GRANDE's."), self._sign("TAKE", "It is GRANDE's", "filled", busy, ref, order_id))]
            else:
                parts.append(label(f"{reasons}.") if reasons else card(label("Look into Robinhood's own history first."), self._sign("RESOLVE", "Record as absent", "outlined", busy, ref),
                                                                      label("It still counts for its day.", "small")))
        if not stopped:
            return [*parts, label("Stop real trading first.")]
        if looked and not any(reasons and not offer for _row, _ref, reasons, offer, _id in rows):
            return parts or [label("There is none.")]
        press = button("Look again" if looked else "Look it up", self._does["look up"], "filled") if connected else button("Connect", self._does["connect"], "filled")
        press.setEnabled(not busy)
        return [*parts, *([] if looked else [label("Nothing trades until it is clear.")]), side_by_side(press)]

    def _sign(self, word: str, text: str, kind: str, busy: bool, *order: str) -> Typed:
        line = Typed(word, partial(self._does["settle"], *order), text, kind)
        line.entry.setEnabled(not busy)
        return line


class SessionRecovery:
    """The actions behind these pages and behind "Clear pause". Each goes to the local engine, which checks everything again."""

    async def _resume(self) -> None:
        if self._busy or self._stop_in_flight or self._exit_in_flight or not self.resume_page.entry.complete:
            return
        self._stop_requested = False  # An earlier STOP does not block this one; one from now on does.
        self._set_busy("start")
        self._clear_banner()
        try:
            if await asyncio.to_thread(saved_live_session, self.data_dir) != self._interrupted or not self._interrupted.get("running"):
                raise RuntimeError("The saved session changed meanwhile")
            await self._launch(recover=True)
            if self._stop_requested:  # STOP wins over a start that is still on its way.
                await self._request("stop", {}, timeout_seconds=8)
                self._log("warning", "STOP was pressed while the session went on, so it was stopped again.")
            else:
                status = await self._request("status", {}, timeout_seconds=8)
                self._apply_status(status)
                if status.get("running") is not True:
                    raise RuntimeError(session_end(status) or status.get("error") or "GRANDE did not say why")
                self._stop_failed = False
                self._log("success", "The saved session goes on within the terms you approved.")
                self.frame.show_page("home")
        except Exception as error:
            self._show_error(f"The saved session did not go on: {error}", "Live did not start")
        finally:
            self.resume_page.entry.clear()
            await self._refresh_status(show_errors=False)
            self._set_busy("")

    async def _ask_engine(self, operation: str, payload: dict, failure: str, *, seconds: float = 30) -> dict | None:
        """One question to the engine, which starts for it when it has to. None: it did not work, and the window says so."""
        if self._busy or self._stop_in_flight or self._exit_in_flight or self._paper_busy:
            return None
        self._set_busy("ask")
        self._clear_banner()
        try:
            if self._status.get("worker_reachable") is not True:
                await self._launch()
            return await self._request(operation, payload, timeout_seconds=seconds)
        except Exception as error:
            self._show_error(f"{failure}: {error}", failure)
            return None
        finally:
            self._set_busy("")

    async def _clear_pause(self) -> None:
        if (answer := await self._ask_engine("recovery_ack", {}, "The pause was not cleared")) is not None:
            self._read_again()
            self._say("Pause cleared. Today's loss still counts." if answer.get("recovery_pause_cleared") else "There was no pause.")

    async def _look_up(self) -> None:
        """Which orders are in question, and of each whether one at Robinhood fits."""
        failure, found = "Robinhood could not be asked", []
        if (answer := await self._ask_engine("resolve_order", {}, failure)) is None:
            return
        for order in answer["unresolved"]:
            if (looked := await self._ask_engine("resolve_order", {"ref": order["ref"]}, failure, seconds=90)) is None:
                return
            found.append(order | {"looked": looked})
        self._found = found
        self._refresh_controls()

    async def _settle(self, ref: str, order_id: str = "") -> None:
        """The owner has recognised that order at Robinhood, or says that there is none."""
        word = {"phrase": f"TAKE {ref}", "order_id": order_id} if order_id else {"phrase": f"RESOLVE {ref}"}
        answer = await self._ask_engine("resolve_order", {"ref": ref, **word}, "The order was not recorded", seconds=90)
        if answer is None:
            return
        self._found = None  # What was found is old now, also when Robinhood says something else.
        if answer.get("resolved") is not True:
            self._show_error(". ".join(answer.get("reasons") or ("Robinhood did not say why",)), "The order was not recorded")
            self._refresh_controls()
            return
        self._read_again()
        self._say("Taken over. Approve again." if order_id else ". ".join(filter(None, (answer.get("doubt"), "Recorded as absent. It still counts for its day."))))
        self.frame.show_page("home")

    def _read_again(self) -> None:
        """What was read of the records is old after this."""
        self._day_check, self._day_read = None, 0.0
        self._spawn(self._poll())

    def _tell_recovery(self, seen: dict, now: datetime) -> None:
        """Keep both pages true while they are open."""
        day, told, status = seen["day"], seen["told"], seen["status"]
        approval = day["approval"] or {}
        ends = "Not known" if "expires_at" not in approval else when(at, now) if (at := instant(approval["expires_at"])) else "When I press STOP"
        coverage = (self._last_worker_status.get("data_coverage") or {}).get("strategy") or ""
        self.resume_page.tell((day["account"] or "")[-4:], told["held"] or "", day["limits"] or {}, coverage, ends)
        self.resolve_page.tell([order for order in day["orders"] if order["state"] == "unknown"], self._found, now, stopped=told["free"],
                               connected=status.get("connected") is True, busy=bool(self._busy))

    def _open_resume(self) -> None:
        """What is saved now is what goes on; when it has changed until the word is typed, nothing starts."""
        try:
            self._interrupted = saved_live_session(self.data_dir)
        except RuntimeError as error:
            self._show_error(f"{error}.", "Records unreadable")
            return
        self.resume_page.entry.clear()
        self.frame.show_page("resume")
        self.resume_page.entry.setFocus()

    def _open_resolve(self) -> None:
        self._found = None
        self._show_situation()
        self.frame.show_page("resolve")
