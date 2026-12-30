"""The page Strategy of the window: what a hand, the keys and a screen reader do there, and what it saves. The judging itself is checked in preview.py."""

from __future__ import annotations

import asyncio
import json
import threading
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from .common import require
from .desk import READY, _choose_file, _text_size, live
from .preview import _store, _walk

EVENING = datetime(2026, 12, 29, 22, 0, tzinfo=UTC)  # After the close of a Tuesday.
EDGE = "No proven edge."


def answered(page) -> None:
    """Wait for the thread of the page, then let it draw."""
    from PySide6.QtWidgets import QApplication

    page._pool.submit(int).result(timeout=30)
    QApplication.processEvents()
    QApplication.processEvents()


def _limits(**scope) -> dict:
    from grande_alpha.execution.candidate_profile import example_candidate

    document = example_candidate()
    document["scope"] |= {"account_number": "FIXTURE", "allowed_symbols": ["TQQQ", "SQQQ"], **scope}
    return document


def begun(window):
    """Both pages with a rule and its picture, as from Limits and from Practice."""
    from grande_alpha.strategy.registry import strategy_profile

    rule = strategy_profile("qqq_momentum")
    window.strategy_page.begin(rule, print, "Save", document=_limits(), night=True, saved=rule)
    window.frame.show_page("strategy")
    answered(window.strategy_page)
    window.paper_strategy.set_profile(strategy_profile("bend"))
    window.open_practice_strategy()
    answered(window.play_strategy_page)
    return window.strategy_page, window.play_strategy_page


def _type(field, text: str) -> None:
    """Put this into a field in one go, in place of what stands there."""
    from PySide6.QtWidgets import QApplication

    field.selectAll()
    if text:
        QApplication.clipboard().setText(text)
        field.paste()
    else:
        field.del_()


def _files(directory: Path) -> dict[str, bytes]:
    return {str(path.relative_to(directory)): path.read_bytes() for path in directory.rglob("*") if path.is_file()}


def _until(true) -> None:
    """Let the window live until this is so, on a busy machine too."""
    from PySide6.QtTest import QTest

    end = monotonic() + 20
    while not true() and monotonic() < end:
        QTest.qWait(10)


def _said(page) -> tuple[str, str]:
    return page._title.text(), page._why.text()


def _check_cards(window) -> None:
    """Every rule that may be used here has its card, and no other. Every one can be looked at, and none ever stands there without the warning."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from grande_alpha.strategy.choices import ORDER
    from grande_alpha.strategy.registry import STRATEGIES

    before = _files(window.data_dir)
    for page, mode in zip(begun(window), ("f", "paper"), strict=True):
        cards = {card.rule["profile"]["name"]: card for card in page.cards.cards}
        real = [name for name, rule in STRATEGIES.items() if rule.live]
        require([name for name in cards if name] == list(ORDER[mode]) and sorted(filter(None, cards)) == sorted(real if mode == "f" else STRATEGIES) and ("" in cards) is (mode == "paper")
                and (page.cards.more is not None) is (mode == "f"), f"For {mode} these can be chosen: {list(cards)}")
        window.frame.show_page("strategy" if mode == "f" else "play strategy")
        for name, card in cards.items():
            QTest.mouseClick(card, Qt.MouseButton.LeftButton)
            require(EDGE in page._line.text() and card.isChecked(), f"{name} stands there without its warning while its picture is made")
            answered(page)
            require(EDGE in page._line.text() and card.accessibleName().startswith(card.rule["label"]) and sum(other.isChecked() for other in cards.values()) == 1, f"{name} is not shown")
            require(bool(name) is (page._shown is not None) and "" not in (page._title.text(), card.toolTip()) and page._error == "", f"{name} says {_said(page)}, {page._error}")
            require(not name or page.profile().name == name and len(page.slides) == len(card.rule["sliders"]), f"{name} is shown as {page.profile()}")
        # The arrow keys choose the next card, and Tab stops only at the chosen one.
        first, second = page.cards.cards[:2]
        QTest.mouseClick(first, Qt.MouseButton.LeftButton)
        QTest.keyClick(first, Qt.Key.Key_Right)
        answered(page)
        require(second.isChecked() and page._name == second.rule["profile"]["name"]
                and [card for card in page.cards.cards if card.focusPolicy() & Qt.FocusPolicy.TabFocus] == [second], "The arrow keys do not choose the next strategy")
    require(_files(window.data_dir) == before, "Looking at strategies wrote something")


def _check_room(directory: Path) -> None:
    """In no size does a card lie beyond the others, or the page beyond the window."""
    for scale in (1, 2):
        with _text_size(scale), _window(directory) as window:
            page, _other = begun(window)
            window.frame.show_page("strategy")
            window.setMinimumSize(1, 1)  # With large text the window itself never gets this narrow, unless its screen is.
            for size in ((390, 420), (600, 700), (800, 600), (1280, 800), (2560, 1440)):
                window.resize(*size)
                answered(page)
                cards, area = page.cards, page.area
                out = [card.accessibleName() for card in (*cards.cards, cards.all, cards.more) if card.isVisible() and not cards.rect().contains(card.geometry())]
                require(not out and area.widget().width() <= area.viewport().width(), f"At {size} with text x {scale} these cards are cut: {out}, the page is {area.widget().width()} wide")


def _check_numbers(window) -> None:
    """A slider stands on tested steps, a field takes any number of its range, and what nobody has touched stays as it was saved."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QAccessible
    from PySide6.QtTest import QTest

    from grande_alpha.strategy.registry import strategy_profile

    saved, page, used = strategy_profile("qqq_momentum", lookback_minutes=47, entry_bps=33.0), window.strategy_page, []
    page.begin(saved, used.append, "Save", document=_limits(), night=True, saved=saved)
    window.frame.show_page("strategy")
    answered(page)
    back, least = page.slides
    require(page.profile() == saved and back.field.text() == "47" and "approval" not in page._cost.text() and not back.home.isHidden(), f"Opened, it is {page.profile()}")
    stops = back._slider["stops"]
    higher = next(stop for stop in stops if stop > 47)
    QTest.keyClick(back.steps, Qt.Key.Key_Right)
    require(back._value == higher and page.profile().config.entry_bps == 33.0, f"From 47 the right key leads to {back._value}, and the other number is {page.profile()}")
    answered(page)
    require("Needs your approval." in page._cost.text() and page._shown["spot"]["values"][0] == higher, f"Another number costs {page._cost.text()!r}")
    for key, value in ((Qt.Key.Key_End, stops[-1]), (Qt.Key.Key_Right, stops[-1]), (Qt.Key.Key_Home, stops[0]), (Qt.Key.Key_Left, stops[0]), (Qt.Key.Key_PageUp, stops[2])):
        QTest.keyClick(back.steps, key)
        require(back._value == value and back.field.text() == f"{value:g}", f"{key} leads to {back._value}")
    # A screen reader hears the number and can set another one, which goes to the nearest step.
    told = QAccessible.queryAccessibleInterface(back.steps)
    told.valueInterface().setCurrentValue(stops[1] + 1)
    require(back._value == stops[1] and told.valueInterface().currentValue() == stops[1] and told.text(QAccessible.Text.Name) == "Look back"
            and "minutes" in told.text(QAccessible.Text.Description), f"A screen reader set {back._value} and hears {told.text(QAccessible.Text.Description)!r}")
    # The mouse takes the nearest step, also while it is drawn along.
    QTest.mousePress(back.steps, Qt.MouseButton.LeftButton, pos=QPoint(round(back.steps._x(3)) + 3, 20))
    require(back._value == stops[3], f"A press at the fourth step gives {back._value}")
    QTest.mouseMove(back.steps, QPoint(back.steps.width() + 50, 20))
    QTest.mouseRelease(back.steps, Qt.MouseButton.LeftButton, pos=QPoint(back.steps.width() + 50, 20))
    require(back._value == stops[-1], f"Drawn past the end it gives {back._value}")
    QTest.keyClick(back.steps, Qt.Key.Key_Left)
    # What is typed counts at once. What is no number of the range counts never, is said below its field, and cannot be saved.
    least.field.setFocus()
    for text, value, fine in (("0,45", .45, True), ("0.5", .5, True), ("9", .5, False), ("", .5, False), ("x", .5, False), ("1e-1", .5, False), ("\u0660.5", .5, False), (".6", .6, True)):
        _type(least.field, text)
        require(least._value == value and least.trouble.isHidden() is fine and page.done.isEnabled() is fine and bool(least.field.accessibleDescription()) is not fine,
                f"{text!r} is taken as {least._value}, says {least.trouble.words.text()!r}")
    _type(least.field, "9")
    QTest.keyClick(least.field, Qt.Key.Key_Tab)
    require(least.field.text() == "0.60" and least.trouble.isHidden() and page.done.isEnabled(), f"Left, the field shows {least.field.text()!r}")
    window.resize(800, 420)
    answered(page)
    page.area.verticalScrollBar().setValue(0)
    _type(least.field, "9")
    answered(page)
    require(least.trouble.visibleRegion().boundingRect().height() == least.trouble.height() > 0, "What is wrong with a number is said out of sight")
    _type(least.field, "0.60")
    window.resize(1280, 800)
    least.home.click()
    require(least._value == least._slider["preset"] and least.home.isHidden() and not back.home.isHidden(), "Preset does not lead back")
    answered(page)
    chosen = page.profile()
    page.done.click()
    require(used == [chosen] and used[0].config.lookback_minutes == back._value and not page.isVisible(), f"Save gave {used}")


def _check_answers(window) -> None:
    """The window never waits for a picture, an answer that is late is never shown, and what cannot be shown says so."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from grande_alpha.ui import strategy_page

    page, _other = begun(window)
    window.frame.show_page("strategy")
    gate, asked, look = threading.Event(), [], strategy_page.look

    def slow(directory, name, *rest, **more):
        asked.append((name, more["positions"]))
        gate.wait(30)
        return look(directory, name, *rest, **more)

    with patch.object(strategy_page, "look", slow):
        page._choose("day")
        _until(lambda: asked)
        page._choose("opening_breakout")
        steps = page.slides[0].steps
        for key in (Qt.Key.Key_End, Qt.Key.Key_Left, Qt.Key.Key_Left):
            QTest.keyClick(steps, key)
        _until(lambda: not page._title.text())
        require(page.isVisible() and page._shown["name"] == "qqq_momentum" and page._title.text() == "" and EDGE in page._line.text(), f"While it waits the page says {_said(page)}")
        gate.set()
        answered(page)
    values = [slide._value for slide in page.slides]
    require([name for name, _positions in asked] == ["day", "opening_breakout"] and page._shown["name"] == "opening_breakout" and asked[-1][1] == [values]
            and page._shown["spot"]["values"] == values, f"These were asked: {asked}, shown is {page._shown['name']}")
    for error, told, logged in ((ValueError("Fixture words"), "Fixture words", 0), (KeyError("fixture"), "The log says why", 1)):
        with patch.object(strategy_page, "look", side_effect=error), patch.object(window, "_log") as log:
            page._ask()
            answered(page)
            require(_said(page) == ("Cannot be shown", told) and EDGE in page._line.text() and log.call_count == logged, f"{error!r} is told as {_said(page)}")
    page._ask()
    answered(page)
    require(page._shown is not None and page._error == "", "After an error the picture does not come back")


def _check_words(window) -> None:
    """What was done and what would be done have different words, a day is chosen by its name, and what is explained follows the hand."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from grande_alpha.ui import strategy_page

    page, _other = begun(window)
    window.frame.show_page("strategy")
    require([chip.text() for chip in page._day_chips.values()] == ["Today", "Mon", "Thu"] and page._made_up.isHidden(), f"The days are {[chip.text() for chip in page._day_chips.values()]}")
    require([chip.accessibleName() for chip in page._day_chips.values()][1:] == ["Monday, December 28", "Thursday, December 24"], "The days have no names")
    for key, chip in page._day_chips.items():
        QTest.mouseClick(chip, Qt.MouseButton.LeftButton)
        answered(page)
        require(page._shown["day"]["id"] == key and [other for other in page._day_chips.values() if other.isChecked()] == [chip], f"{chip.text()} is not shown")
    marks = page._shown["spot"]["marks"]
    require(len(marks) > 2 and page._title.text().startswith("Would ") and page._at == 0 and not page._earlier.isEnabled(), f"The day begins with {_said(page)}, of {len(marks)}")
    QTest.mouseClick(page._later, Qt.MouseButton.LeftButton)
    require(page._at == 1 and page._title.text().startswith(f"Would {'buy' if marks[1]['buys'] else 'sell'} {marks[1]['fund']}, ") and page._why.text() == marks[1]["why"], f"The next moment says {_said(page)}")
    QTest.mouseClick(page.plot, Qt.MouseButton.LeftButton, pos=QPoint(page.plot.width() - 1, 40))
    require(page._at == len(marks) - 1 and not page._later.isEnabled(), "A click at the end of the day does not explain its last moment")
    look = strategy_page.look

    def told(**changed):
        def answer(*rest, **more):
            found = look(*rest, **more)
            found["positions"][0] |= changed
            return found

        with patch.object(strategy_page, "look", answer):
            page._ask()
            answered(page)
        return _said(page), page._until.text(), page._count.text()

    done = {"at": 60, "price": 600.0, "buys": True, "fund": "TQQQ", "why": "$125.00"}
    night = {"at": -9000, "price": None, "buys": True, "fund": "SQQQ", "why": "$50.00"}
    for changed, said, middle, number in (
            ({"real": True, "marks": [done, done | {"at": 90, "buys": False}]}, "Sold TQQQ, ", "What GRANDE did", "1 buy"), ({"real": True, "marks": []}, "Nothing bought or sold", "What GRANDE did", "0 buys"),
            ({"marks": [], "waits": "Fixture reason. More"}, "Cannot buy this day", "Cannot buy", "0 buys"), ({"marks": [], "near": None}, "No buy this day", "Collects prices until ", "0 buys")):
        (title, why), until, counted = told(**changed)
        require(title.startswith(said) and until.startswith(middle) and counted == number and (not changed.get("waits") or why == "Fixture reason") and EDGE in page._line.text(),
                f"{changed} is told as {title!r}, {why!r}, {until!r}, {counted!r}")
        require(changed.get("real") or "Would" in title or title.startswith(("Cannot", "No ")), f"{title!r} sounds as if it had been done")
    # The windows one tap away say the same.
    told(real=True, marks=[done], others=[night], night="1 buy at night")
    page._nights.click()
    require(page._moments.isVisible() and page._moments.windowTitle().endswith(", 1 buy, 1 buy at night"), f"The moments are called {page._moments.windowTitle()!r}")
    rows = page._make_moments([(0, "buys", "TQQQ", "a", "b", True)], False)
    require("Would buy TQQQ" in rows[0].accessibleName() and "The rule alone" in rows[-1].text(), f"A moment is told as {rows[0].accessibleName()!r}")
    page._info.click()
    require(page._past.isVisible(), "The past years do not open")
    window.frame.go_back()
    require(not page._past.isVisible() and not page._moments.isVisible(), "What belongs to the page stays without it")


def _check_saving(window) -> None:
    """Save changes the rule in the limits and nothing else, never those of a session, and the owner's wish for the night outlives a rule for the day."""
    from PySide6.QtWidgets import QApplication

    page, target, wish, document = window.strategy_page, window.setup_file, window.data_dir / "phone.json", _limits()
    target.write_text(json.dumps(document), encoding="utf-8")
    window._apply_status({**READY, "scope_digest": ""})
    window._load_candidate(target)

    def choose(name: str) -> dict:
        window._open_strategy()
        answered(page)
        page._choose(name)
        answered(page)
        require(page.done.text() == "Save" and page.done.isEnabled(), f"{name} cannot be saved: {page._cost.text()!r}")
        page.done.click()
        QApplication.processEvents()
        return json.loads(target.read_text(encoding="utf-8"))

    kept = target.read_bytes(), target.stat().st_mtime_ns
    choose("qqq_momentum")
    require((target.read_bytes(), target.stat().st_mtime_ns) == kept and window._candidate_editor is None, "Saving the same strategy wrote the limits anew")
    window._review_result = {"scope_digest": "a"}
    for name, night in (("day", False), ("qqq_momentum", True)):
        found = choose(name)
        require(found["strategy"]["name"] == name and found["scope"] == document["scope"] | {"night": night}
                and {key: value for key, value in found.items() if key not in ("scope", "strategy")} == {key: value for key, value in document.items() if key not in ("scope", "strategy")},
                f"{name} was saved with other terms: {found['scope']}")
        require(window._candidate_ready and window._candidate_editor is None and window._review_result is None and window.frame.shown != "strategy", f"After {name} the limits are not ready for a new approval")
    require(not wish.exists() or json.loads(wish.read_text())["night"] is True, "A rule for the day changed the owner's wish for the night")
    document["scope"]["night"] = False
    target.write_text(json.dumps(document), encoding="utf-8")
    window._load_candidate(target)
    require(choose("day")["scope"]["night"] is False and choose("qqq_momentum")["scope"]["night"] is False, "The night came back that the owner had turned off")
    wish.unlink(missing_ok=True)
    # From the open form: Done fills it in and saves nothing.
    window._edit_candidate(new=False)
    form, kept = window._candidate_editor, target.read_bytes()
    form.strategy.edit.click()
    answered(page)
    require(page.isVisible() and not form.isVisible() and page.done.text() == "Done", "The form does not lead to the page")
    page._choose("opening_breakout")
    answered(page)
    page.done.click()
    QApplication.processEvents()
    require(form.isVisible() and form.strategy.profile.name == "opening_breakout" and not form.night.isEnabled() and target.read_bytes() == kept, "Done did not fill in the form, or saved it")
    form.reject()
    # A session keeps what was approved. Everything can be looked at, nothing saved.
    window._apply_status(live() | {"scope_digest": "a", "account": "FIXTURE"})
    window._open_strategy()
    answered(page)
    page._choose("day")
    answered(page)
    require(page.done.text() == "Done" and page._cost.text().startswith("Live keeps ") and _files(window.data_dir)[target.name] == kept, f"In a session the page says {page._cost.text()!r}")
    page.done.click()
    require(target.read_bytes() == kept and window._candidate_editor is None, "A session lost the rule that was approved")
    window._apply_status({**READY, "scope_digest": ""})


def _check_files(window) -> None:
    """Play money has the finer settings and the files of rules. A wrong number or file changes nothing, and nothing is replaced without a question."""
    from PySide6.QtWidgets import QApplication

    from grande_alpha.strategy.registry import strategy_profile
    from grande_alpha.ui.file_window import ask_file

    page, row, path, broken, named = window.play_strategy_page, window.paper_strategy, window.data_dir / "rule.json", window.data_dir / "broken.json", []
    require(not window.strategy_page._more.isVisibleTo(window.strategy_page), "Real money has settings that nobody tested")
    row.set_profile(strategy_profile("ema_momentum"))
    window.open_practice_strategy()
    answered(page)
    page._more.click()
    answered(page)
    require(page.finer.visibleRegion().boundingRect().height() >= min(page.finer.height(), 200), "More settings opens out of sight")
    fields = {key: field for key, (field, _trouble) in page.finer._fields.items()}
    require("fast_ema" not in fields and fields["trend_threshold_bps"].text() == "0.04", f"The finer settings are {list(fields)}")
    for key, wrong, told in (("warmup_bars", "x", "Enter a whole number"), ("warmup_bars", "0", "enter"), ("trend_threshold_bps", "1,000", "Use a point"), ("trend_threshold_bps", "", "Enter a number")):
        kept = fields[key].text()
        _type(fields[key], wrong)
        said = page.finer._fields[key][1].words.text()
        require(told.lower() in said.lower() and not page.done.isEnabled() and page.profile() == strategy_profile("ema_momentum"), f"{wrong!r} was taken for {key}: {said!r}")
        _type(fields[key], kept)
    require(page.done.isEnabled(), "A corrected number still holds Done back")
    _type(fields["trend_threshold_bps"], "0.05")
    page.slides[0]._change(7)
    answered(page)
    changed = page.profile()
    require((changed.config.trend_threshold_bps, changed.config.fast_ema) == (5, 7) and row.profile == strategy_profile("ema_momentum"), f"Typed is {changed}")
    page._save_file()
    _choose_file(page, "rule")
    saved = path.read_bytes()
    require(json.loads(saved) == changed.as_dict(), "The file holds another rule")
    ask_file(page, "Fixture", window.data_dir / "CAPITALS.JSON", "Rule (*.json)", lambda target, _over: named.append(target.name), save=True)
    _choose_file(page)
    require(named == ["CAPITALS.JSON"], f"An ending in capitals is doubled: {named}")
    page.slides[0]._change(9)
    page._save_file()
    files = _choose_file(page, "rule.json")
    require(files.isVisible() and path.read_bytes() == saved, "A file was replaced without a question")
    files.accept()
    require(json.loads(path.read_bytes())["parameters"]["fast_ema"] == 9, "Replace did not replace the file")
    path.write_bytes(saved)
    broken.write_text(saved.decode().replace('"fast_ema": 7', '"fast_ema": 7, "code": 1'), encoding="utf-8")
    page._choose("speed")
    answered(page)
    for chosen, name in ((broken, "speed"), (path, "ema_momentum")):
        page._open_file()
        _choose_file(page, chosen.name)
        answered(page)
        require(page.profile().name == name, f"Opening {chosen.name} shows {page.profile()}")
    require(page.profile() == changed, "The opened rule has other numbers")
    page.done.click()
    QApplication.processEvents()
    require(row.profile == changed and row.title_label.text() == "Two averages, changed", f"Done gave the play money {row.profile}")
    begun(window)
    window.frame.show_page("strategy")
    window.strategy_page.open_rule(path)
    require(window.strategy_page.profile().name == "qqq_momentum", "Real money takes a rule that is for paper only")
    for file in (path, broken):
        file.unlink()


@contextmanager
def _window(directory: Path):
    from grande_alpha.ui.session_window import SessionWindow

    window = SessionWindow(directory, auto_probe=False)
    window.status_timer.stop()
    window.resize(1280, 800)
    window.show()
    try:
        yield window
    finally:
        window._closing = True
        window.close()


async def check_strategy_page(directory: Path) -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    with patch("grande_alpha.execution.strategy_look.utc_now", lambda: EVENING):
        with _window(directory) as window:
            page, _other = begun(window)
            require(page._made_up.isVisibleTo(page) and not page._day_chips and page._shown["day"]["id"], "Without a recorded day none is made up, or it is not called so")
            for number, day in enumerate((date(2026, 12, 24), date(2026, 12, 28), date(2026, 12, 29))):
                _store(directory, _walk(number + 3, day, 600.0, .01, returns=False)[::12])
            for check in (_check_cards, _check_numbers, _check_answers, _check_words, _check_saving, _check_files):
                check(window)
                await asyncio.gather(*window._tasks)
        _check_room(directory)
