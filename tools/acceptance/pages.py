"""The window itself: its places, the bar with STOP, Home, the ways back after an interruption, and that nothing has become unreachable."""

from __future__ import annotations

import asyncio
import contextlib
import re
import sys
import threading
from datetime import timedelta
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from grande_alpha.execution.candidate_profile import first_candidate
from grande_alpha.execution.day_records import blank_day
from grande_alpha.execution.situation import clock, instant, market_stretch, next_opening, situation, when
from grande_alpha.execution.worker_control import WorkerControlStore
from grande_alpha.interfaces.phone_view import view
from grande_alpha.ui.home import QUIET, REMEDIES
from grande_alpha.ui.session_status import with_checks

from .common import labels, require
from .desk import AWAY, HELD, LAST, NOW, READY, STOPPED, TABLE, _faults, _text_size, live, paper
from .strategy_page import begun

NIGHT, SUNDAY = NOW.replace(day=29, hour=3, minute=40), NOW - timedelta(days=1)  # Ten to eleven in the evening in New York, and a day without a market.
LIMITS = {"max_exposure_usd": 100.0, "max_order_usd": 50.0, "max_daily_notional_usd": 400.0, "max_orders": 10, "max_daily_loss_usd": 5.0}
MONEY = {"account": "R4821", "value": 512.37, "value_at": NOW.isoformat(), "marked_at": NOW.isoformat(),
         "prices": {"TQQQ": (68.31, NOW.isoformat()), "SQQQ": (14.2, NOW.isoformat())}}
# What a page never says: names of the machinery, a file or a command to type.
MACHINERY = re.compile(r"\b(worker|session|scope|digest|candidate|command|terminal)\b|grande[-_]alpha|\.json|\.db|[/\\]\w+[/\\]|--\w", re.IGNORECASE)


class _Window:
    """A window on made-up records. Nothing is asked: what it would send is in `sent`."""

    def __init__(self, directory: Path) -> None:
        from grande_alpha.ui.session_window import SessionWindow

        self.now, self.sent, self.answers = NOW, [], {}
        self._clocks = [patch(f"grande_alpha.{module}.utc_now", lambda: self.now) for module in ("ui.session_status", "execution.day_records", "ui.recovery")
                        if hasattr(__import__(f"grande_alpha.{module}", fromlist=["x"]), "utc_now")]
        for part in self._clocks:
            part.start()
        self.window = window = SessionWindow(directory, auto_probe=False)
        window.status_timer.stop()
        window._request, window._launcher = self._answer, self._launch
        window._poll = self._poll
        window.show()

    async def _poll(self) -> None:
        self.sent.append(("look", None))  # The records here are those of `show`.

    async def _answer(self, operation, payload, **_options):
        self.sent.append((operation, payload))
        if isinstance(answer := self.answers.get(operation, self.window._status), Exception):
            raise answer
        return answer(payload) if callable(answer) else answer

    def _launch(self, *_args, recover_existing=False, **_options):
        self.sent.append(("launch", recover_existing))
        if callable(meanwhile := self.answers.get("launch")):
            meanwhile()
        return SimpleNamespace(request=None)

    def show(self, status, *, last=None, day=None, now=NOW, seen=None, moment="", error="", stop_failed=False, stop_requested=False, unread="", unchecked=0) -> None:
        """Draw this state, as situation() takes it."""
        window, self.now = self.window, now
        window._status, window._last_worker_status, window._day = status, last or {}, with_checks(day) if day else {}
        window._last_status_at, window._checked_at = seen and seen.isoformat(), monotonic() - unchecked
        window._failure, window._stop_failed, window._stop_requested, window._unread = error, stop_failed, stop_requested, unread
        window._stop_in_flight, window._exit_in_flight = moment == "stopping", moment == "closing"
        window._busy, window._paper_busy = {"connecting": "connect", "starting": "start"}.get(moment, ""), "start" if moment == "playing" else ""
        window._show_situation()
        require(not window._undrawn, window._undrawn)
        QApplication.processEvents()  # What was made anew stands there from now on,
        QApplication.processEvents()  # and the parts in it have their places.

    async def settle(self) -> None:
        while self.window._tasks:
            await asyncio.gather(*self.window._tasks, return_exceptions=True)
        QApplication.processEvents()

    def close(self) -> None:
        self.window._closing = True
        self.window.close()
        for part in self._clocks:
            part.stop()


@contextlib.contextmanager
def _open(directory: Path):
    fixture = _Window(directory)
    try:
        yield fixture
    finally:
        fixture.close()


def _day(now=NOW, *, night=False, **more) -> dict:
    """Three orders of a session, with its limits and the prices that it read."""
    with patch("grande_alpha.execution.day_records.utc_now", lambda: now):
        day = blank_day()
    part = market_stretch(now, night)[0]
    if part.kind != "closed":
        day |= {"starts_at": part.starts_at.isoformat(), "ends_at": part.ends_at.isoformat()}
    starts = instant(day["starts_at"]) or now - timedelta(days=2)

    def order(minutes, side, price, result=None):
        return {"at": (starts + timedelta(minutes=minutes)).isoformat(), "side": side, "symbol": "TQQQ", "dollars": .3 * price, "quantity": .3, "price": price,
                "state": "filled", "result": result, "night": night, "reasons": [], "ref": f"ref-{minutes}"}

    orders = [order(30, "buy", 66.0), order(60, "sell", 67.1, .33), order(90, "buy", 66.4)]
    seconds = range(0, max(1, int((min(now, instant(day["ends_at"]) or now) - starts).total_seconds())), 300)
    return day | {"account": "R4821", "orders": orders, "last_order_at": orders[-1]["at"], "base": 610.0, "prices": [[at, 612 + at % 1700 / 400] for at in seconds],
                  "held": [{"symbol": "TQQQ", "quantity": .3, "cost": 19.92, "bought_at": orders[-1]["at"], "at_night": night}], "limits": dict(LIMITS),
                  "used": {"orders": 3, "traded": 59.97}, "approval": {"starts_at": starts.isoformat(), "expires_at": None, "night": night},
                  "poll_seconds": 5, "today": {"usd": 1.31, "since": None, "unsure": False}, "lost": 0.0} | more


def _full(told: dict) -> dict:
    """The day of a row of the table with all that the records say of it; without one there are records of no order."""
    day = _day(orders=[], held=[])
    order, held, loss = _day()["orders"][0], _day()["held"][0], {"paused": False, "today": False, "at": NOW.isoformat(), "until": None, "manual": True, "limit": 5.0, "lost": 5.2}
    return day | told | {"orders": [order | entry for entry in told.get("orders", [])], "held": [held | entry for entry in told.get("held", [])],
                         "loss": told.get("loss") and loss | told["loss"]}


def _seen(status, day, now=NOW, last=None, **more) -> dict:
    """What Home shows of it."""
    return view(status, last or status, {**day, "unread": "", "checks": []}, {}, now=now, **more)


def _words(part) -> list[str]:
    """All that this part of the window can say, shown or read aloud."""
    from PySide6.QtWidgets import QLabel, QPushButton, QWidget

    return [text for found in (part, *part.findChildren(QWidget)) if found.isVisibleTo(part)
            for text in (found.text() if isinstance(found, QLabel | QPushButton) else "", found.accessibleName(), found.accessibleDescription(), found.toolTip()) if text]


def _buttons(part, text: str = "") -> list:
    """The visible buttons of this part, or only those with this name."""
    from PySide6.QtWidgets import QLabel, QPushButton

    return [found for found in part.findChildren(QPushButton) if found.isVisibleTo(part)
            and (not text or text in (found.text(), *(line.text() for line in found.findChildren(QLabel))))]


def _press(part, text: str) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    found = _buttons(part, text)
    require(len(found) == 1 and found[0].isEnabled(), f"{len(found)} buttons {text!r} can be pressed")
    QTest.mouseClick(found[0], Qt.MouseButton.LeftButton)
    QApplication.processEvents()


# ---------- The frame ----------
def _placed(window, page, name: str, scale: float) -> None:
    """STOP is whole, large enough and covered by nothing, and nothing of the page is cut or too small to hit."""
    from PySide6.QtCore import QPoint, QRect

    stop, at = window.stop_button, f"{name} at {window.width()} x {window.height()} with text x {scale}"
    box = QRect(stop.mapTo(window, QPoint()), stop.size())
    require(stop.isVisible() and window.rect().contains(box) and window.childAt(box.center()) is stop and box.width() >= 112 * scale and box.height() >= 48 * scale,
            f"{at}: STOP lies at {box}")
    require(not (faults := _faults(window)), f"{at}: {faults}")
    shown = [part for part in _buttons(window) if part is not window.frame.scrim]
    least = {"filled": (96, 40), "outlined": (96, 40)}
    small = [(part.accessibleName() or part.text(), part.width(), part.height()) for part in shown
             if any(has < needed * scale - 1 for has, needed in zip((part.width(), part.height()), least.get(part.objectName(), (32, 32)), strict=True))]
    require(not small, f"{at}: {small} can hardly be hit")
    filled, head = [part.text() for part in _buttons(page) if part.objectName() == "filled"], [page.head.itemAt(at).widget() for at in range(page.head.count())]
    require(len(filled) <= 1 and sum(part in head for part in shown if part is not page.lead) <= 2, f"{at}: {filled} are filled, or the head has too many buttons")


async def _check_frame(directory: Path) -> None:
    """On every page and in every size STOP is there and is sent, by the mouse and by its keys, also from an opened menu."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    control, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
    trades = live(held=HELD) | {"money": MONEY}
    for scale in (1, 2):
        with _text_size(scale), _open(directory) as fixture:
            window, frame = fixture.window, fixture.window.frame
            begun(window)
            for size in ((390, 420), (800, 600), (1280, 800), (2560, 1440)):
                window.resize(*size)
                for name, page in frame.pages.items():
                    frame.show_page(name)
                    fixture.show(trades, last=trades, day=_day())
                    QApplication.processEvents()
                    _placed(window, page, name, scale)
                    for by_key in (False, True):
                        fixture.show(trades, last=trades, day=_day())
                        fixture.sent.clear()
                        if by_key:
                            QTest.keyClick(window.focusWidget() or window, Qt.Key.Key_S, control | shift)
                        else:
                            QTest.mouseClick(window.stop_button, Qt.MouseButton.LeftButton)
                        await fixture.settle()
                        require(fixture.sent[:1] == [("stop", {})], f"On {name} at {size} with text x {scale} STOP sent {fixture.sent}")
    with _open(directory) as fixture:
        window, frame = fixture.window, fixture.window.frame
        fixture.show(trades, last=trades, day=_day())
        for width, words, beside in ((390, False, False), (640, False, False), (641, False, True), (1007, False, True), (1008, True, True), (1600, True, True)):
            window.resize(width, 600)
            frame.show_page("home")
            QApplication.processEvents()
            pane = frame.pane
            require(pane.isVisible() is beside and window.home.lead.isVisible() is not beside, f"At {width} the pane is {'away' if beside else 'open'}")
            require(not beside or (pane.width() == (240 if words else 56) and all(place.words is words and bool(place.toolTip()) is not words for place in pane.places.values())),
                    f"At {width} the pane is {pane.width()} wide")
        # A menu that is open covers the page, never STOP, and its keys still work there. Esc closes it.
        window.resize(390, 420)
        window.activateWindow()
        QTest.keyClick(window, Qt.Key.Key_F10)
        QApplication.processEvents()
        require(frame.pane.isVisible() and frame.pane.places["home"].hasFocus() and frame.pane.geometry().bottom() < frame.bar.y()
                and window.childAt(window.stop_button.mapTo(window, window.stop_button.rect().center())) is window.stop_button,
                "The menu does not open by F10, or covers STOP")
        fixture.sent.clear()
        QTest.keyClick(window.focusWidget(), Qt.Key.Key_S, control | shift)
        await fixture.settle()
        require(fixture.sent[:1] == [("stop", {})], "An open menu keeps the keys of STOP")
        QTest.keyClick(window, Qt.Key.Key_Escape)
        require(not frame.pane.isVisible(), "Esc does not close the menu")
        for key, name in zip((Qt.Key.Key_1, Qt.Key.Key_2, Qt.Key.Key_3, Qt.Key.Key_4, Qt.Key.Key_Comma), frame.pane.places, strict=True):
            QTest.keyClick(window, key, control)
            require(frame.shown == name and frame.pane.places[name].isChecked() and frame.stack.currentWidget() is frame.pages[name], f"Its keys do not open {name}")
        # Tab goes round once: the pane, the page, then the bar with STOP.
        window.resize(1280, 800)
        for name in frame.pages:
            frame.show_page(name)
            fixture.show(trades, last=trades, day=_day())
            zones, order = (frame.pane, frame.pages[name], frame.bar), []
            frame.pane.places["home"].setFocus()
            while not order or window.focusWidget() is not frame.pane.places["home"]:
                order.append(next(at for at, zone in enumerate(zones) if zone.isAncestorOf(window.focusWidget())))
                require(len(order) < 60, f"Tab never comes round on {name}")
                QTest.keyClick(window.focusWidget(), Qt.Key.Key_Tab)
            require(order == sorted(order) and order.count(2) == 2, f"Tab goes through {name} in the order {order}")


def _check_moves(directory: Path) -> None:
    """Every place can be left for every other one by the mouse and by the keys, in every size, also with nothing running, when there is no bar
    to take the focus. While the menu covers the page, Tab stays in the menu and the bar."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    errors, trades, calm = [], live(held=HELD) | {"money": MONEY}, {**READY, "connected": False, "scope_digest": ""}
    with patch.object(sys, "excepthook", lambda _kind, error, _trace: errors.append(repr(error))):  # Qt goes on after an error in what it calls.
        for scale, size in ((1, (390, 420)), (1, (500, 700)), (2, (1280, 800))):
            with _text_size(scale), _open(directory) as fixture:
                window, frame = fixture.window, fixture.window.frame
                window.resize(*size)
                window.activateWindow()
                fixture.show(calm, day=_day(orders=[], held=[], account=None))
                for name in (*frame.pane.places, "home"):
                    frame.open_pane()
                    QTest.mouseClick(frame.pane.places[name], Qt.MouseButton.LeftButton)
                    QApplication.processEvents()
                    require(frame.shown == name and frame.stack.currentWidget() is frame.pages[name], f"At {size} the menu does not lead to {name}")
                for name in [*frame.pane.places][1:]:
                    frame.open_pane()
                    QTest.keyClick(window.focusWidget(), Qt.Key.Key_Down)
                    QApplication.processEvents()
                    require(frame.shown == name, f"At {size} the key down leads to {frame.shown}, not to {name}")
                for name in ("Try play money", "Use real money"):
                    frame.show_page("home")
                    _press(window.home, name)
                    require(frame.shown != "home", f"At {size} {name} leads nowhere")
                frame.show_page("home")
                if frame._narrow():
                    fixture.show(trades, last=trades, day=_day())
                    QTest.keyClick(window, Qt.Key.Key_F10)
                    for _step in range(12):
                        QTest.keyClick(window.focusWidget(), Qt.Key.Key_Tab)
                        require(any(part.isAncestorOf(window.focusWidget()) for part in (frame.pane, frame.bar)), "Tab goes under the opened menu")
    require(not errors, f"Between two pages {len(errors)} errors occurred, first {errors[:1]}")


async def _check_crossings(directory: Path) -> None:
    """STOP, an exit and a start that cross each other: a STOP is told until the start has seen it, and nothing begins without a window."""
    gone = {**AWAY, "absent": True, "held": ["0.300000 TQQQ"]}
    for begins, line1, line2 in (("_busy", "Stopping", "Orders can still fill"), ("_paper_busy", "Stopping", "Play money")):
        with _open(directory) as fixture:
            window, bar = fixture.window, fixture.window.frame.bar
            fixture.show({**READY, "connected": begins == "_busy"}, day=_day(held=[]), moment="starting" if begins == "_busy" else "playing")
            window._press = window._spawn(window._stop())
            for _step in range(3):  # While it is sent, when it is answered, and at every later look until the start has ended.
                await asyncio.sleep(0)
                window._show_situation()
                require(bar.lines.lines == (line1, line2) and bar.isVisible() and bar.stop.isEnabled() and not bar.stop.icon().isNull(),
                        f"After STOP during a start the bar says {bar.lines.lines}, {window.situation.words}")
                await fixture.settle()
            window._busy = window._paper_busy = ""
            window._stop_requested = False
            window._show_situation()
            require(not bar.isVisible() or bar.lines.lines[0] == "Stopped", f"Then it says {bar.lines.lines}")
            # Pressed again before the first answer: it is sent again.
            fixture.show(live(held=HELD), last=live(held=HELD), day=_day())
            fixture.sent.clear()
            first, second = window._spawn(window._stop()), window._spawn(window._stop())
            await asyncio.gather(first, second)
            require(fixture.sent.count(("stop", {})) == 2, f"Two presses of STOP sent {fixture.sent}")
        # Leaving: the question tells what begins, and the exit waits for a launch, else what it starts would go on without a window.
        with _open(directory) as fixture:
            window, asked, release, ends = fixture.window, [], threading.Event(), []
            fixture.answers["launch"] = lambda release=release, sent=fixture.sent: (release.wait(5), sent.append(("launched", None)))
            fixture.show(gone, last=LAST, day=_day(), moment="starting" if begins == "_busy" else "playing")
            window._worker_seen = True  # An engine that answered before, as before every Resume.
            with patch("grande_alpha.ui.session_lifecycle.ask", lambda *told, asked=asked, **_: asked.append(told)), patch.object(window, "_complete_close", lambda ends=ends: ends.append(1)):
                launching = window._spawn(window._launch(recover=True))
                await asyncio.sleep(.05)
                window.close()
                _owner, _title, words, line, answers, then = asked[0]
                require(answers == ("Stay", "Stop and exit") and words == ("Live is starting" if begins == "_busy" else "Play money is starting")
                        and (begins != "_busy" or line == "0.3 TQQQ stays held. Stopping does not sell."), f"Leaving during a start asks {words!r}, {line!r}, {answers}")
                fixture.sent.clear()
                then("Stop and exit")
                await asyncio.sleep(.15)
                require(not ends and ("shutdown", {}) not in fixture.sent, "The exit does not wait for the engine that is being started")
                release.set()
                await launching
                await fixture.settle()
                require([entry[0] for entry in fixture.sent] == ["launched", "shutdown"], f"The exit sent {fixture.sent}")
    # An exit whose STOP can be neither confirmed nor saved says so everywhere.
    with _open(directory) as fixture:
        window = fixture.window
        fixture.show(live(held=HELD), last=live(held=HELD), day=_day())
        fixture.answers["shutdown"] = TimeoutError("Fixture silence")
        with patch.object(window, "_write_durable_stop_fence", side_effect=OSError("Fixture disk")):
            window._begin_stop_and_exit()
            while window._exit_warning_box is None:
                await asyncio.sleep(.01)
        require(window._exit_warning_box.large.text() == window.frame.bar.told.line1 == window.situation.words == "STOP failed" and window.home.trouble.isVisibleTo(window.home),
                f"Beside its warning the bar says {window.frame.bar.told}, Home {window.situation.words!r}")
        window._exit_in_flight = False
    # The first look takes long: the STOP comes by itself after a second.
    with _open(directory) as fixture:
        window, began = fixture.window, monotonic()
        while monotonic() - began < 1.6:
            QApplication.processEvents()
            await asyncio.sleep(.02)
        require(window.stop_button.isVisible(), "While the first look takes long nothing shows STOP")


async def _check_day(directory: Path) -> None:
    """What was read of the day of one account is never shown for another one."""
    with _open(directory) as fixture:
        window, reviewed = fixture.window, {**READY, "connected": True, "account": "R7777", "account_masked": "7777", "scope_digest": "new", "generation": 9}
        for slow in (False, True):  # The second time a read of the earlier day is still under way.
            fixture.show(live(held=HELD) | {"running": False, "phase": "Stopped", "scope_digest": "old"}, day=_day())
            window._last_worker_status = dict(window._status)
            days, release = {"old": _day(), "new": _day(account="R7777", orders=[], held=[])}, threading.Event()

            def read(*_args, days=days, release=release, scope=None):
                scope = window._status["scope_digest"]
                if scope == "old":
                    release.wait(5)
                return days[scope]

            with patch("grande_alpha.ui.session_status.read_day", read):
                if slow:
                    window._day_check, window._day_read = None, -100.0
                    window._day = {}
                    window._spawn(window._refresh_day())
                    await asyncio.sleep(.05)
                window._apply_status(reviewed)
                require(not window._day and labels(window.today.orders) == ["Orders", "Reading"], f"The new account shows the orders of the earlier one: {labels(window.today.orders)}")
                release.set()
                await fixture.settle()
                await window._refresh_day()  # The next look.
                require(window._day.get("account") == "R7777", f"After the next look the day is that of {window._day.get('account')}")
                require(window._day == with_checks(days["new"]), "The day is kept without the times of its checks, so bar and page judge different days")


def _check_ways(directory: Path) -> None:
    """No trouble is a dead end: its button, at Home and in Details, leads to a page that offers the next step."""
    with _open(directory) as fixture:
        window, frame = fixture.window, fixture.window.frame
        frame.dress()
        for name, status, known, *_told in TABLE:
            known = {"now": NOW, **known}
            day, last = _full(known.pop("day", {})), known.pop("last", None)
            fixture.show(status, last=last, day=day, **known)
            troubles = [(trouble, window._remedy(trouble.key)) for trouble in window.situation.troubles]
            listed, offered = " ".join(labels(window.trouble_list)), [part.text() for part in _buttons(window.trouble_list)]
            require(all(trouble.words.replace("'", "&#x27;") in listed for trouble, _remedy in troubles) and offered == [REMEDIES[remedy] for _trouble, remedy in troubles if remedy not in ("", "stop")],
                    f"For {name} Details list {listed!r} with {offered}, not {troubles}")
            for _trouble, remedy in troubles:
                if remedy not in ("limits", "resolve", "resume") or known.get("moment"):  # While something is under way its page waits too.
                    continue
                frame.show_page("home")
                window._does[remedy]()
                fixture.show(status, last=last, day=day, **known)
                window._refresh_controls()
                page = frame.pages[frame.shown]
                words, steps = " ".join(labels(page)), [part.text() for part in _buttons(page) if part.objectName() == "filled" and part.isEnabled()]
                require(frame.shown == remedy and (steps or page is window.resume_page or "STOP" in words and window.stop_button.isVisible()),
                        f"For {name} the button {REMEDIES[remedy]!r} leads to {frame.shown}, which says {words!r} and offers {steps}")
        # Only what is known to be approved still can go on; what is not known is not told as a fact.
        gone = {**AWAY, "absent": True, "held": ["0.300000 TQQQ"]}
        window._candidate_document = first_candidate()
        with patch.object(window, "_unready", lambda: ""):
            for approval, wanted, ends in ((_day()["approval"], "resume", "When I press STOP"), (None, "limits", "Not known"),
                                           (_day()["approval"] | {"expires_at": (NOW - timedelta(hours=1)).isoformat()}, "limits", when(NOW - timedelta(hours=1), NOW))):
                fixture.show(gone, last=LAST, day=_day(approval=approval, **({} if approval else {"limits": None})))
                told = labels(window.resume_page)
                require(window._remedy("interrupted") == wanted and told[told.index("Ends") + 1] == ends and (approval or "Not known" in told) and "not set" not in told,
                        f"With the approval {approval} an interruption leads to {window._remedy('interrupted')}, and Resume says {told}")
            with patch("grande_alpha.ui.recovery.saved_live_session", side_effect=RuntimeError("Fixture record")):
                frame.show_page("home")
                window._open_resume()
                require(frame.shown == "home" and window._failure == "Records unreadable", f"Records that cannot be read lead to {frame.shown} and {window._failure!r}")
        # Practice says why it cannot start.
        for status, last, wanted in ((live(), live(), "Stop real trading first"), ({**AWAY, "recorded_running": True}, live(), "Resume or stop real trading first")):
            fixture.show(status, last=last, day=_day())
            desk = window.practice.desk
            require(desk.line.text().replace("\n", " ") == wanted and not desk.action.isEnabled(), f"Practice says {desk.line.text()!r}, not {wanted!r}")
            window.setup_dialog._show_paper()
            require(window.setup_dialog.line.text() == wanted, f"The setup of play money says {window.setup_dialog.line.text()!r}, not {wanted!r}")
        # An order that was listed and is clear by now.
        window._found = []
        fixture.show({**READY, "connected": True}, day=_day(orders=[]))
        require("There is none." in labels(window.resolve_page), f"Without an order in question the page says {labels(window.resolve_page)}")


def _check_sizes(directory: Path) -> None:
    """Every page can be read: at most five sizes of text and none below 15, what stands on the sky in full ink, no sign over another one or
    over the words, and at the usual size the first row of what is held without scrolling."""
    from PySide6.QtWidgets import QAbstractButton, QLabel

    from grande_alpha.ui.page import Row, Sign
    from grande_alpha.ui.themes import PAGES

    trades, idle = live(held=HELD) | {"money": MONEY | {"value_at": (NOW - timedelta(hours=1)).isoformat()}}, {**READY, "connected": False}
    states = (("home", trades, {"last": trades, "day": _day()}), ("home", idle, {"day": _day(orders=[], held=[], account=None)}), ("activity", trades, {"last": trades, "day": _day(night=True)}),
              ("practice", paper(), {"last": paper()}), ("practice", idle, {}), ("limits", trades, {"last": trades, "day": _day()}), ("settings", idle, {"day": _day()}),
              ("resume", {**AWAY, "absent": True, "held": ["0.300000 TQQQ"]}, {"last": LAST, "day": _day()}))
    for scale in (1, 2):
        with _text_size(scale), _open(directory) as fixture:
            window = fixture.window
            for size in ((390, 420), (800, 600), (1280, 800)):
                window.resize(*size)
                for name, status, known in states:
                    window.frame.show_page(name)
                    fixture.show(status, **known)
                    page, where = window.frame.pages[name], f"{name} at {window.size().toTuple()} with text x {scale}"
                    sizes = {part.fontInfo().pixelSize() for kind in (QLabel, QAbstractButton) for part in page.findChildren(kind) if part.isVisible() and part.text()}
                    require(len(sizes) <= 5 and min(sizes) >= 15, f"{where} has the sizes {sorted(sizes)}")
                    for row in filter(Row.isVisible, page.findChildren(Row)):
                        sign, words = next(iter(row.findChildren(Sign)), None), row.findChildren(QLabel)
                        gap = words[0].x() - sign.geometry().right() - 1 if sign and words else 2
                        require(gap >= 2, f"{where}: the sign stands {-gap} px over {words[0].text()!r}")
                window.frame.show_page("home")
                fixture.show(trades, last=trades, day=_day())
                picture, area = window.home.picture, window.home.area
                for part in (picture.at, picture.risk):
                    require(part.palette().color(part.foregroundRole()).name() == PAGES["night"]["ink"], f"On the sky {part.text()!r} is not in ink")
                first = next(filter(Row.isVisible, window.home.held.findChildren(Row)))
                below = first.mapTo(area.viewport(), first.rect().bottomLeft()).y()
                require(scale > 1 or size[1] < 600 or below <= area.viewport().height(), f"At {size} what is held ends {below - area.viewport().height()} px below the page")
            night = _day(NIGHT, night=True)
            fixture.show(trades, last=trades, day=night, now=NIGHT)
            window.frame.show_page("activity")
            badges = [sign for sign in window.today.findChildren(Sign) if sign._badge]
            require(badges and all(sign.width() > sign.height() for sign in badges), "The moon of a night order covers its arrow")


def _check_form(directory: Path) -> None:
    """The form of the limits: nothing is cut in any size, and a night that was impossible when it was saved is no choice against the night."""
    from grande_alpha.ui.candidate_editor import AMOUNT_PRESETS, CandidateEditor

    for scale in (1, 1.5, 2):
        with _text_size(scale), _open(directory) as fixture:
            fixture.show({**READY, "connected": False}, day=_day())
            form = CandidateEditor(directory / "limits.json", fixture.window)
            form.show()
            form._choose_amounts(AMOUNT_PRESETS[0])
            for symbols in ("", "TQQQ, SQQQ"):
                form.inputs["allowed_symbols"].setText(symbols)
                for size in (form.minimumSize().toTuple(), (form.minimumWidth() + 100, 700), (700, 700), (900, 900)):
                    form.resize(*size)
                    QApplication.processEvents()
                    QApplication.processEvents()  # The form breaks its lines again after it has its width.
                    require(not (wrong := _faults(form)), f"The limits at {form.size().toTuple()} with text x {scale}: {wrong}")
                    require(form.line.geometry().bottom() <= form.sheet.y() + 12, f"The sheet covers {form.line.text()!r} at {size} with text x {scale}")
            form.close()
    with _open(directory) as fixture:
        for symbols, night, wanted in ((["AAPL"], False, True), ([], False, False), (["TQQQ"], False, False), (["TQQQ"], True, True)):
            document = first_candidate()
            document["scope"] |= {"allowed_symbols": symbols, "night": night}
            form = CandidateEditor(directory / "limits.json", fixture.window, document=document)
            form.inputs["allowed_symbols"].setText("TQQQ, SQQQ")
            require(form.night.isEnabled() and form.night.isChecked() is wanted, f"Saved with {symbols} and night {night}, the limits offer night {form.night.isChecked()}")


def _check_bar(directory: Path) -> None:
    """The bar is there exactly when something runs or may run, says what the phone says, and no page names the machinery."""
    remedies = {"interrupted": "Approve again", "left": "Approve again", "ended": "Approve again", "unsettled": "Approve again", "order": "Resolve the order", "stop": "STOP again", "saved": "STOP again",
                "silent": "Try again", "records": "Try again", "lost": "Try again"}
    with _open(directory) as fixture:
        window = fixture.window
        for name, status, known, *_told in TABLE:
            known = {"now": NOW, **known}
            day = _full(known.pop("day", {}))
            last = known.pop("last", None)
            fixture.show(status, last=last, day=day, **known)
            expected = situation(status, last, with_checks(day), **known)
            require(window.situation == expected, f"For {name} the window judges {window.situation}, not {expected}")
            bar, shown = window.frame.bar, expected.bar
            require(bar.isVisible() is (shown is not None) and (shown is None or (bar.lines.lines == (shown.line1, shown.line2) and bar.stop.isVisible() is (shown.icon != "square"))),
                    f"For {name} the bar says {bar.lines.lines} and not {shown}")
            for page in window.frame.pages:
                window.frame.show_page(page)
                require(not (named := [text for text in _words(window.frame) if MACHINERY.search(text)]), f"For {name} the page {page} says {named}")
            window.frame.show_page("home")
            judged = situation(status, last, with_checks(day), play=False, **known)
            trouble = [found.key for found in judged.troubles if found.key not in QUIET]
            told = labels(window.home.trouble)
            require(not trouble or judged.troubles[0].words in told, f"For {name} the bar judges {judged.troubles}, Home {told}")
            buttons = [part.text() for part in _buttons(window.home.trouble)]
            remedies["loss"] = "Clear pause" if (day["loss"] or {}).get("paused") else None
            wanted = [*([remedies[trouble[0]]] if remedies.get(trouble[0]) else []), "Details"] if trouble else []
            require(buttons == wanted and (not trouble or window.home.trouble.isVisibleTo(window.home)), f"For {name} ({trouble}) Home offers {buttons}, not {wanted}")
            window._failure = ""
        # The same status on the phone.
        for status, day, now in ((live(held=HELD), _day(), NOW), (live(phase="Waiting for market", held=HELD) | {"market": {"night": True}}, _day(NIGHT, night=True), NIGHT),
                                 (live() | {"stopped_at": NOW.isoformat(), "running": False, "phase": "Stopped"}, _day(held=[]), NOW)):
            fixture.show(status, last=status, day=day, now=now)
            told = _seen(status, dict(day), now)["told"]["bar"]
            require(told and window.frame.bar.lines.lines == (told["line1"], told["line2"]), f"The phone says {told}, the window {window.frame.bar.lines.lines}")
        # Nobody has looked yet: the first second says nothing, then it says so.
        fixture.show({"worker_reachable": False, "control_record": "unchecked"})
        require(not window.frame.bar.isVisible(), "A bar stands there before the first look")
        window._checked_at -= 2
        window._show_situation()
        require(window.stop_button.isVisible(), "A look that takes long shows no STOP")
        with patch("grande_alpha.ui.home.Home.tell", side_effect=RuntimeError("Fixture page")):
            window._show_situation()
        require(window.stop_button.isVisible() and "Fixture page" in window._undrawn, "A page that fails takes STOP away")


# ---------- Home ----------
def _check_home() -> None:
    """Every figure says whose it is and of when it is, and what is not known is left out and never shown as nothing."""
    from grande_alpha.ui.home import Home, held_rows, order_rows
    from grande_alpha.ui.scene_view import scene

    home, status = Home(dict.fromkeys(("practice", "limits", "activity", "watch"), print), print), live(held=HELD) | {"money": MONEY}
    home.resize(1000, 700)
    home.show()

    def told(**money) -> tuple[str, str, str]:
        seen = _seen(status, _day())
        seen["told"]["money"] |= money
        home.tell(seen, NOW)
        picture = home.picture
        return tuple(part.text() if part.isVisible() else "" for part in (picture.value, picture.result, picture.at))

    old = NOW - timedelta(minutes=50)
    for money, wanted in (({}, ("$512.37", "+$1.31  GRANDE today", "")), ({"today": -2.5}, ("$512.37", "−$2.50  GRANDE today", "")),
                          ({"today_old": True, "today_at": old.isoformat()}, ("$512.37", "+$1.31  GRANDE today", f"at {clock(old)}")),
                          ({"today_old": True, "today_at": None}, ("$512.37", "", "")), ({"today": None}, ("$512.37", "", "")), ({"value": None}, ("", "+$1.31  GRANDE today", "")),
                          ({"value_old": True, "value_at": old.isoformat(), "today": None}, ("$512.37", "", f"at {clock(old)}")),
                          ({"today_since": NOW.replace(month=11, day=9).isoformat()}, ("$512.37", "+$1.31  GRANDE since Nov 9", "")),
                          ({"value": None, "today": None}, ("", "", ""))):
        require((shown := told(**money)) == wanted, f"Home shows {shown} for {money}, not {wanted}")
    require(told(today=-2.5) and home.picture.arrow._name == "down" and told() and home.picture.arrow._name == "up", "A loss has no arrow down, or a gain none up")
    # Rows: what is held, with its worth now or what was paid for it, and never "nothing" while it is not known.
    seen = _seen(status, _day())
    require([(row["title"], row["value"], row["below"]) for row in held_rows(seen["told"], _day(), NOW, playing=False)] == [("TQQQ", "$20.49", "+$0.57")], "A holding is told wrongly")
    seen["told"]["money"]["held"][0] |= {"old": True, "at": old.isoformat()}
    require({"value": "paid $19.92", "below": f"at {clock(old)}"}.items() <= held_rows(seen["told"], _day(), NOW, playing=False)[0].items(), "An old worth stands there as one of now")
    # What was bought in the day rests at night: until the opening, which on a Saturday is that of Monday, or until its approval ends before.
    saturday = NIGHT.replace(year=2027, month=1, day=2, hour=2)
    opens = f"Rests until {when(next_opening(NIGHT), NIGHT)}"
    for now, ends, wanted in ((NIGHT, None, opens), (saturday, None, opens.replace("until ", "until Mon ")), (NIGHT, NIGHT + timedelta(hours=2), f"Approval ends {when(NIGHT + timedelta(hours=2), NIGHT)}")):
        day = _day(now, night=True)
        day |= {"held": [day["held"][0] | {"at_night": False}], "approval": day["approval"] | {"expires_at": ends and ends.isoformat()}}
        cycle = live(held=HELD)["last_cycle"] | {"at": now.isoformat()}
        told = _seen(live(held=HELD) | {"market": {"night": True}, "money": MONEY, "last_cycle": cycle, "phase": "Running" if now is NIGHT else "Waiting for market"}, day, now)["told"]
        require((small := held_rows(told, day, now, playing=False)[0]["small"]) == wanted and (now is saturday or told["bar"]["line2"] == wanted.replace("Rests u", "U")),
                f"What rests says {small!r} beside {told['bar']}, not {wanted!r}")
    unknown = _seen({**AWAY, "control_record": "unavailable", "recorded_running": None}, _day(held=[]) | {"unread": "x"})
    unknown["told"] |= {"held": None}
    require([row["title"] for row in held_rows(unknown["told"], _day(account=None), NOW, playing=False)] == ["Holdings not known"], "Holdings that nobody knows are told as none")
    orders = _day()["orders"]
    rows = order_rows(orders, None, NOW)
    require([(row["title"], row["value"], row["below"]) for row in rows] == [("Bought TQQQ", "$19.92", "0.3 shares"), ("Sold TQQQ", "$20.13", "+$0.33"), ("Bought TQQQ", "$19.80", "0.3 shares")],
            f"Orders are told as {rows}")
    close = [orders[0] | {"at": (instant(orders[0]["at"]) + timedelta(minutes=minutes)).isoformat()} for minutes in (0, 5)]
    lost = orders[1] | {"state": "unknown", "side": "buy", "quantity": None, "price": None, "dollars": 19.8, "result": None}
    require([(row["title"], row["value"], row["below"]) for row in order_rows([*close, lost, orders[2]], None, NOW)]
            == [("Buy TQQQ", "$19.80", "No answer"), ("Bought TQQQ", "$19.92", "0.3 shares"), ("Bought TQQQ", "$39.60", "0.6 shares")], "Orders that belong together stand apart, or one without an answer does not come first")
    waits = orders[2] | {"state": "open", "quantity": None, "price": None, "night": True}
    waiting = {"shares": 1, "until": (NOW + timedelta(minutes=1)).isoformat(), "state": "working"}
    require((row := order_rows([waits], waiting, NOW)[0])["title"] == "Buying 1 TQQQ" and row["small"].startswith("Waits until") and row["badge"] == "moon", f"A night order that waits is told as {row}")
    # The picture covers the stretch that is traded: by day from the opening to the close, at night from the close to the opening under the moon.
    pictures = {}
    for name, now, night in (("day", NOW, False), ("night", NIGHT, True), ("closed", SUNDAY, False)):
        status, day = live(held=HELD) | {"market": {"night": night}, "money": MONEY, "phase": "Running" if name != "closed" else "Waiting for market"}, _day(now, night=night)
        status["last_cycle"] = status["last_cycle"] | {"at": now.isoformat()}
        home.tell(_seen(status, day, now), now)
        drawn, scale = home.picture._shown, [part.text() for part in home.picture.scale]
        pictures[name] = scene.still(390, 300, 1, drawn | {"top": 90, "land": 260})
        if name == "closed":
            require(drawn["at"] is None and scale[0] == "Market closed" and scale[2].startswith("Opens"), f"A closed market is drawn as {drawn} with {scale}")
            continue
        edges = [clock(instant(day[key])) for key in ("starts_at", "ends_at")]
        require(drawn["night"] is night and 0 < drawn["at"] < 1 and [scale[0], scale[2]] == edges and re.fullmatch(r"QQQ [+−]\d+\.\d\d%", scale[1]) and len(drawn["curve"]) > 5
                and len(drawn["held"]) == 2, f"The {name} is drawn as {drawn} with {scale}")
    sky = {name: sum(picture.pixelColor(x, 100).lightness() for x in range(5, 390, 9)) for name, picture in pictures.items()}
    require(sky["night"] < .6 * sky["day"], f"The night is as bright as the day: {sky}")
    # The first page: what it is, what can be lost, and both ways in.
    home.tell(_seen({**READY, "connected": False}, _day(orders=[], held=[], account=None, limits=None, used=None, approval=None, today=None)), NOW)
    require({"Trades TQQQ and SQQQ by itself", "No proven edge. You can lose all of it.", "Try play money", "Use real money"} <= set(_words(home)), f"The first page says {_words(home)}")
    home.close()


# ---------- What it waits for ----------
MOVE = {"unit": "move", "value": .001249, "price": 612.34, "at": NOW.isoformat(), "first": 611.6, "first_at": (NOW - timedelta(minutes=30)).isoformat(), "range": None,
        "buys": {"SQQQ": -.003, "TQQQ": .003}, "turns": {"SQQQ": 0, "TQQQ": 0}, "over": None, "settled": False}
RANGE = MOVE | {"unit": "price", "value": 610.4, "price": 610.4, "first": None, "first_at": None, "range": [609.2, 611.0], "buys": {"SQQQ": 609.02, "TQQQ": 611.18},
                "turns": {"SQQQ": 611.0, "TQQQ": 609.2}}
SINCE, DEAR = clock(NOW - timedelta(minutes=30)), "one share costs more than your limit"


def waiting(state="ready", gauge=None, *, held=None, note="", barred=(), held_until=(), due=(), **figures) -> dict:
    """A session whose rule waits: its status as the worker sends it after a check in which nothing was traded."""
    opens = NOW.replace(hour=14, minute=30).isoformat()
    seen = {"rule": "qqq_momentum", "only_at_close": False, "judges_from": opens, "buys_from": opens, "trades": ["SQQQ", "TQQQ"], "first_at": (NOW - timedelta(minutes=31)).isoformat(),
            "needed": 30, "done": 30, "qqq": [612.34, NOW.isoformat()], "gauge": gauge} | figures
    outlook = {"barred": {} if held else {"SQQQ": "", "TQQQ": ""} | dict(barred), "held_until": dict(held_until), "due": list(due)}
    return live(held=held, cover={"rule_state": state, "rule_note": note, "strategy": "Recent move v1", "figures": seen}, outlook=outlook) | {"money": MONEY}


# Name, status, what a screen reader hears, and what the window about it says beside what it always does. The same words as in android/page/test/watch.js.
WAITING = (
    ("prices", waiting("collecting", done=16.9, first_at=(NOW - timedelta(minutes=16)).isoformat()), f"16 of 30 minutes of prices. First buy possible {clock(NOW + timedelta(minutes=14))}",
     {"Collected", "16 of 30 minutes", "Can buy from", clock(NOW + timedelta(minutes=14))}),
    ("its hour", waiting("later", rule="close_momentum", only_at_close=True, buys_from=NOW.replace(hour=20, minute=31).isoformat()),
     f"Can buy from {clock(NOW.replace(hour=20, minute=31))}, in 2 hours 41 minutes", {"Can buy from", f"Not before {clock(NOW.replace(hour=20, minute=31))}"}),
    ("a move", waiting(gauge=MOVE), f"QQQ +0.12% since {SINCE}. Buys SQQQ −0.30%, Buys TQQQ +0.30%",
     {"QQQ moved", f"+0.12% since {SINCE}", "Compared with", f"$611.60 at {SINCE}", "Bought from QQQ +0.30%", "Bought from QQQ −0.30%"}),
    ("a range", waiting(gauge=RANGE, rule="opening_breakout"), "QQQ $610.40. Buys SQQQ $609.02, Buys TQQQ $611.18", {"Opening range", "$609.20 to $611.00", "Bought from QQQ $611.18"}),
    ("one fund", waiting(gauge=MOVE, barred={"TQQQ": "ONE_SHARE_OVER_LIMIT"}), f"QQQ +0.12% since {SINCE}. Buys SQQQ −0.30%, No TQQQ now, {DEAR}", {f"Not now: {DEAR}", "Bought from QQQ −0.30%"}),
    ("another day", waiting("not_today", note="Missed part of the opening range. It waits for the next trading day"), "No buying today, Missed part of the opening range",
     {"No buying today. Missed part of the opening range", "Not now"}),
    ("a sale", waiting(gauge=MOVE, held=HELD), "QQQ $612.34. Sells below QQQ $611.60",
     {"Sells", "below QQQ $611.60", "Sold below QQQ $611.60", "Not while TQQQ is held", "This can be a loss. The price moves with time."}),
    ("a sale of SQQQ", waiting(gauge=RANGE, rule="opening_breakout", held={"SQQQ": 1.0}, held_until={"SQQQ": (NOW + timedelta(hours=2)).isoformat()}),
     f"QQQ $610.40. Sells above QQQ $611.00, or by {clock(NOW + timedelta(hours=2))}", {"At the latest", clock(NOW + timedelta(hours=2)), "Not while SQQQ is held", "This can be a loss."}),
    ("a sale that is due", waiting(gauge=MOVE, held=HELD, held_until={"TQQQ": (NOW - timedelta(minutes=1)).isoformat()}), "Sells with the next check", {"Held", "At the latest"}),
    ("a sale that goes out", waiting(gauge=MOVE, held=HELD, due=["TQQQ"]), "Selling now, One order a minute", {"Selling now. One order a minute"}),
)


async def _check_waits(directory: Path) -> None:
    """Home says what the rule waits for in the words of the phone, a press says what is watched, and nothing promises a purchase."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from grande_alpha.ui.themes import PAGES
    from grande_alpha.ui.watch import figure, scale

    bare = _day(held=[])
    for size, text in ((390, 1), (390, 2), (1280, 1)):
        with _text_size(text), _open(directory) as fixture:
            window, waits, about = fixture.window, fixture.window.home.waits, fixture.window.watch_window
            window.resize(size, 700)
            for name, status, spoken, more in WAITING:
                holds = status["last_cycle"]["holdings"]
                fixture.show(status, last=status, day=_day(held=[_day()["held"][0] | {"symbol": symbol} for symbol in holds]) if holds else bare)
                at = f"{name} at {size} with text x {text}"
                require(waits.isVisible() and waits.accessibleName() == spoken, f"{at}: Home says {waits.accessibleName()!r}, not {spoken!r}")
                require(("QQQ" in window.home.picture.scale[1].text()) is ("% since" not in spoken), f"{at}: two moves of QQQ stand on one page, or none")
                require(("You have" if holds else "Nothing held") in labels(window.home) and not _buttons(window.home, "Nothing held"), f"{at}: {labels(window.home)}")
                window._does["watch"]()
                QApplication.processEvents()
                require({"QQQ", "Its price decides", "Not watched", "News, other stocks", "Checks", "every 5 seconds"} | more <= set(_words(about)),
                        f"{at}: the window about it says {_words(about)}")
                require(not (faults := _faults(window) + _faults(about)), f"{at}: {faults}")
                require(not re.search(r"will buy|buys (at|in) \d", " ".join(_words(window) + _words(about)), re.IGNORECASE), f"{at} promises a purchase")
                about.close()
    with _open(directory) as fixture:
        window, waits, about = fixture.window, fixture.window.home.waits, fixture.window.watch_window
        window.resize(500, 900)
        window.activateWindow()
        for barred, ends in ((), [True, False, True]), ({"SQQQ": "ONE_SHARE_OVER_LIMIT"}, [False, False, True]):  # Gold is only where the rule would buy.
            status = waiting(gauge=MOVE, barred=barred)
            fixture.show(status, last=status, day=bare)
            drawn = waits.grab().toImage()
            gold = [any(drawn.pixelColor(x, y).name() == PAGES["night"]["fill"] for y in range(drawn.height())) for x in (12, drawn.width() // 2, drawn.width() - 12)]
            require(gold == ends, f"Its line has gold at {gold}, not at {ends}")
        window.resize(800, 600)
        for _name, status, _spoken, _more in WAITING[:3]:  # Where nothing is held it is the first thing below the picture, which leaves room for all of it.
            fixture.show(status, last=status, day=bare)
            require(waits.mapTo(window, waits.rect().bottomLeft()).y() < window.frame.bar.y(), f"At 800 x 600 {waits.accessibleName()!r} is cut by the bar")
        window.resize(500, 900)
        # The next check changes what it says, but not the button: a press that has begun, and the focus, stay.
        waits.setFocus()
        QTest.mousePress(waits, Qt.MouseButton.LeftButton)
        status = waiting(gauge=MOVE | {"value": .0029999})
        fixture.show(status, last=status, day=bare)
        require("QQQ +0.29%" in waits.accessibleName() and waits.hasFocus(), f"A figure that is not reached looks reached: {waits.accessibleName()}")
        QTest.mouseRelease(waits, Qt.MouseButton.LeftButton)
        require(about.isVisible(), "A check during a press takes it away")
        status = waiting(gauge=MOVE | {"value": -.0011})
        fixture.show(status, last=status, day=bare)
        require(any(text.startswith("−0.11%") for text in _words(about)), "The window about it does not follow the checks")
        fixture.sent.clear()
        QTest.keyClick(about, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        await fixture.settle()
        require(fixture.sent[:1] == [("stop", {})], f"The window about it keeps the keys of STOP: {fixture.sent}")
        # Where nothing is awaited, or a card has said it already, Home does not say it.
        lost = {"loss": {"paused": True, "today": True, "at": NOW.isoformat(), "until": None, "manual": True, "limit": 5.0, "lost": 5.2}}
        for name, state, more in (("play money", paper(), {}), ("a first start", {**READY, "connected": False}, {"day": _day(account=None, orders=[], held=[])}), ("a stop", STOPPED, {}),
                                  ("a STOP on its way", status, {"moment": "stopping"}), ("a STOP that failed", status, {"stop_failed": True}), ("a closed market", status, {"now": SUNDAY}),
                                  ("a loss stop with its card", status, {"day": bare | lost})):
            fixture.show(state, **{"last": state, "day": bare} | more)
            require(not waits.isVisible() and (name.startswith("a loss") or "Right now it waits for no price." in _words(about)), f"Beside {name} Home says {waits.accessibleName()!r}")
    require([figure("move", value, way) for value, way in ((.003, 1), (.0030001, 1), (.0029999, -1), (-.0030001, -1), (0, 1), (-1e-9, 1))]
            == ["+0.30%", "+0.31%", "+0.29%", "−0.31%", "0.00%", "0.00%"], "A move is rounded the wrong way")
    require([figure("price", value, way) for value, way in ((611.176, -1), (611.184, 1), (611.18, -1), (611.18, 1))] == ["$611.17", "$611.19", "$611.18", "$611.18"],
            "A price that is not reached looks reached")
    for value in (-1, 1):  # However far QQQ is, its light stays on the line.
        told = _seen(waiting(gauge=MOVE | {"value": value}), bare)["told"]["watch"]
        require(scale(told)[0] in (2, 98), f"The light leaves the line at {scale(told)[0]}")


# ---------- The ways back ----------
async def _check_recovery(directory: Path) -> None:
    """Resume, an order without an answer and a pause of buying: each needs its word, goes to the engine, and STOP wins."""
    from PySide6.QtTest import QTest

    gone, pages = {**AWAY, "absent": True, "held": ["0.300000 TQQQ"]}, ("0.3 TQQQ still held", "Only this device may trade. Stop your phone first.", "You can lose all of it")
    with contextlib.closing(WorkerControlStore(directory / "grande_alpha.db")) as control:
        control.review(account="R4821", scope_digest="x", candidate_path="x", authorization_path="x", earnings_database="x", poll_seconds=5)

        def interrupt():
            control.start("x")

        interrupt()
        with _open(directory) as fixture, patch.object(fixture.window, "_unready", lambda: ""):
            window, page = fixture.window, fixture.window.resume_page
            window._candidate_document = first_candidate()
            refused = {**READY, "phase": "Recovery blocked", "error": "The approval has ended"}
            for meanwhile, answer, wanted in ((None, live(held=HELD), "home"), (None, refused, "resume"),
                                              (lambda: window._stop_requested or setattr(window, "_stop_requested", True), gone, "resume"), ("changed", gone, "resume")):
                window._activity_log.clear()
                fixture.answers["launch"] = meanwhile if callable(meanwhile) else None
                fixture.show(gone, last=LAST, day=_day())
                fixture.answers["status"] = answer
                window.frame.show_page("home")
                _press(window.home.trouble, "Resume")
                require(window.frame.shown == "resume" and page.entry.hasFocus() and not page.press.isEnabled(), "Resume begins without its word")
                require(all(any(part in text for text in _words(page)) for part in pages), f"The page Resume leaves out what is at stake: {_words(page)}")
                fixture.sent.clear()
                QTest.keyClicks(page.entry, "RESUM")
                require(not page.press.isEnabled(), "Half of the word is enough")
                QTest.keyClicks(page.entry, "E")
                if meanwhile == "changed":
                    control.stop()
                _press(page, "Resume")
                await fixture.settle()
                launched = [entry for entry in fixture.sent if entry[0] in ("launch", "stop")]
                require(launched == {None: [("launch", True)], "changed": []}.get(meanwhile if not callable(meanwhile) else 0, [("launch", True), ("stop", {})]) and window.frame.shown == wanted,
                        f"Resume sent {launched} and shows {window.frame.shown}")
                goes_on = any("goes on within" in str(entry) for entry in window._activity_log)
                require(not page.entry.text() and (window._failure == "Live did not start") is (answer is refused or meanwhile == "changed") and goes_on is (wanted == "home"),
                        f"After {answer.get('error') or meanwhile} the window says {window._failure!r}, and its log {list(window._activity_log)}")
            for name in ("launch", "status"):
                fixture.answers.pop(name)
            # An order without an answer. A look at Robinhood says what fits or what stands in the way, and only the owner's word settles it.
            lost = _day()["orders"][0] | {"state": "unknown", "quantity": None, "price": None}
            left = {**READY, "connected": False, "order_unresolved": True, "order_unclear": True}
            found = {"ref": "ref-1", "symbol": "TQQQ", "side": "buy", "dollar_amount": 19.8, "submitted_at": lost["at"]}
            offer = {"order_id": "order-7", "symbol": "TQQQ", "side": "buy", "state": "filled", "dollar_amount": 19.8, "quantity": .3, "created_at": lost["at"]}
            answers = []
            fixture.answers["resolve_order"] = lambda payload: {"reasons": []} | answers.pop(0) if payload else {"unresolved": [found]}
            page, asks = window.resolve_page, [("resolve_order", {}), ("resolve_order", {"ref": "ref-1"})]
            fixture.show(left, day=_day(orders=[lost]))
            window.frame.show_page("home")
            _press(window.home.trouble, "Resolve the order")
            require(window.frame.shown == "resolve" and {"Bought TQQQ?", "Nothing trades until it is clear.", "Connect"} <= set(_words(page)), f"The lost order is told as {_words(page)}")
            fixture.show({**left, "connected": True}, day=_day(orders=[lost]))
            # What it finds, what then stands there, the word and its button, what Robinhood answers, and what the window says in the end.
            for look, words, word, name, answer, said in (
                    ({"reasons": ["Fixture reason", "Another one"]}, {"Fixture reason. Another one.", "Look again"}, "", "", None, ""),
                    ({"offer": offer}, {"One order at Robinhood fits:", "Buy TQQQ", "$19.80", "If you did not place it, it is GRANDE's."}, "TAKE", "It is GRANDE's",
                     {"resolved": False, "reasons": ["That order no longer fits; look it up again"]}, "That order no longer fits; look it up again"),
                    ({"offer": offer}, {"Buy TQQQ"}, "TAKE", "It is GRANDE's", {"resolved": True, "state": "taken_over"}, "Taken over. Approve again."),
                    ({}, {"Look into Robinhood's own history first.", "It still counts for its day."}, "RESOLVE", "Record as absent",
                     {"resolved": True, "state": "resolved_absent", "doubt": "Fixture doubt"}, "Fixture doubt. Recorded as absent. It still counts for its day.")):
                answers[:] = [{"resolved": False} | look, *([answer] if answer else [])]
                fixture.sent.clear()
                _press(page, "Look again" if _buttons(page, "Look again") else "Look it up")
                await fixture.settle()
                require(fixture.sent == asks and words <= set(_words(page)) and len(_buttons(page, "Record as absent")) == (word == "RESOLVE"), f"After the look the page says {_words(page)}")
                if not word:
                    continue
                require(not _buttons(page, name)[0].isEnabled(), f"{name!r} needs no word")
                QTest.keyClicks(page.findChildren(type(window.resume_page.entry))[-1], word)
                fixture.sent.clear()
                _press(page, name)
                await fixture.settle()
                sent = {"ref": "ref-1", "phrase": f"{word} ref-1"} | ({"order_id": "order-7"} if word == "TAKE" else {})
                shown, told = window.frame.shown, window.frame.note_text.text() if answer["resolved"] else window.banner.text()
                require(fixture.sent[0] == ("resolve_order", sent) and shown == ("home" if answer["resolved"] else "resolve") and said in told, f"{fixture.sent} leads to {shown}, which says {told!r}")
                fixture.show({**left, "connected": True}, day=_day(orders=[lost]))
                window.frame.show_page("resolve")
            fixture.show({**live(), "order_unresolved": True}, last=live(), day=_day(orders=[lost]))
            window.frame.show_page("resolve")
            require("Stop real trading first." in _words(page) and not _buttons(page, "Look it up"), "A session that trades is asked about its own order")
            # A pause of buying after a loss: it can be cleared from the next day on.
            for today, offered in ((True, []), (False, ["Clear pause"])):
                pause = {"paused": True, "today": today, "at": NOW.isoformat(), "until": None, "manual": True, "limit": 5.0, "lost": 5.2}
                fixture.show(live(), last=live(), day=_day(loss=pause))
                window.frame.show_page("home")
                require([part.text() for part in _buttons(window.home.trouble)] == [*offered, "Details"], f"A pause of {'today' if today else 'yesterday'} offers {_words(window.home.trouble)}")
            fixture.answers["recovery_ack"] = {"recovery_pause_cleared": True}
            fixture.sent.clear()
            _press(window.home.trouble, "Clear pause")
            await fixture.settle()
            require(fixture.sent == [("recovery_ack", {}), ("look", None)] and window.frame.note_text.text() == "Pause cleared. Today's loss still counts.", f"Clear pause sent {fixture.sent}")


# ---------- Nothing is lost ----------
async def _check_places(directory: Path) -> None:
    """Everything that the old menu, its pictures and its windows offered is still one or two presses away, with STOP in each window."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from grande_alpha.ui.page import Row

    with _open(directory) as fixture:
        window, calm = fixture.window, {**READY, "connected": False, "scope_digest": ""}
        window.resize(1280, 800)
        for place, name, title in (("activity", "Results", "Results"), ("activity", "Play money", "Play money"), ("activity", "All checks", "Details"), ("practice", "Compare rules", "Compare rules"),
                                   ("practice", "Set up", "Set up"), ("limits", "Full terms", "Set up"), ("settings", "Ask your team", "Ask your team"), ("settings", "Log and research tools", "Details"),
                                   ("settings", "About", "About")):
            fixture.show(calm, day=_day(orders=[], held=[]))
            window._refresh_controls()
            window.frame.show_page(place)
            before = [part for part in QApplication.topLevelWidgets() if part.isVisible()]
            _press(window.frame.pages[place], name)
            await fixture.settle()
            opened = [part for part in QApplication.topLevelWidgets() if part.isVisible() and part.windowTitle() and part not in before]
            require([part.windowTitle() for part in opened] == [title], f"{name} opens {[part.windowTitle() for part in opened]}, not {title!r}")
            require(name != "Log and research tools" or window.activity.isVisible(), "The log does not open")
            require(name not in ("Set up", "Full terms") or window.setup_dialog.tabs.currentIndex() == (name == "Full terms"), f"{name} opens the wrong page")
            opened[0].close()
        for place, name in (("settings", "Look"), ("settings", "Look")):  # Once there and once back.
            before = window.settings.rows._told[0]
            window.frame.show_page(place)
            with patch("grande_alpha.ui.session_window.appearance_settings"):
                _press(window.settings, name)
            require(window.settings.rows._told[0] != before, "The look does not change")
        window.activateWindow()
        QApplication.processEvents()
        fixture.sent.clear()
        QTest.keyClick(window, Qt.Key.Key_F5)
        window.frame.show_page("activity")
        _press(window.today, "Check now")
        await fixture.settle()
        require(fixture.sent == [("look", None)] * 2, f"F5, then Check now lead to {fixture.sent}")
        fixture.sent.clear()
        window.frame.show_page("settings")
        _press(window.settings, "Robinhood")
        await fixture.settle()
        require(("connect", {"authenticate": True}) in fixture.sent, f"Settings do not sign in: {fixture.sent}")
        fixture.show(paper(), last=paper())
        window._refresh_controls()
        window.frame.show_page("practice")
        require(not _buttons(window.practice, "Start") and window.frame.bar.told.play and window.stop_button.isVisible(), "While play money runs it can be started again, or not be stopped")
        # During a session Limits says what is approved and how much of it is used, and Activity has every order of the day, Home the last ones.
        nine = [_day(NIGHT, night=True)["orders"][0] | {"at": (NIGHT - timedelta(minutes=20 * back)).isoformat(), "ref": f"ref-{back}", "symbol": symbol}
                 for back, symbol in enumerate(("TQQQ", "SQQQ") * 5)][:9]
        for night in (True, False):
            now = NIGHT if night else NOW
            fixture.show(live(held=HELD) | {"market": {"night": night}, "money": MONEY}, day=_day(now, night=night, orders=nine[::-1]), now=now)
            window._refresh_controls()
            window.frame.show_page("limits")
            QApplication.processEvents()
            words = _words(window.limits)
            require({"Approved", "Your limits", "Used since 8 PM New York.", "$59.97 of $400", "3 of 10", "When I press STOP"} <= set(words) and words[words.index("At night") + 1] == ("Yes" if night else "No")
                    and not _buttons(window.limits, "Edit limits"), f"During a session the page Limits says {words}")
        window.frame.show_page("activity")
        QApplication.processEvents()
        shown = [sum(row.isVisibleTo(part) for row in part.orders.findChildren(Row)) for part in (window.today, window.home)]
        require(shown == [9, 8], f"Of nine orders Activity and Home show {shown}")
        for leave in (lambda: _press(window.settings, "Exit"), lambda: QTest.keyClick(window, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)):
            fixture.show(STOPPED, day=_day(orders=[], held=[]))
            window.show()
            window.frame.show_page("settings")
            left = []
            with patch.object(window, "_complete_close", lambda left=left: left.append("closed")), patch("grande_alpha.ui.session_lifecycle.ask", lambda *told, left=left, **_: left.append("asked")):
                leave()
                await fixture.settle()
            require(left, "Exit does nothing")
            window._exit_in_flight = False


async def check_pages(directory: Path) -> None:
    from PySide6.QtWidgets import QApplication

    from grande_alpha.ui.themes import load_fonts

    _app = QApplication.instance() or QApplication([])
    load_fonts()
    for number, check in enumerate((_check_bar, _check_home, _check_waits, _check_frame, _check_moves, _check_crossings, _check_day, _check_ways, _check_sizes, _check_form, _check_recovery, _check_places)):
        (own := directory / str(number)).mkdir()
        found = check() if check is _check_home else check(own)
        if found is not None:
            await found
