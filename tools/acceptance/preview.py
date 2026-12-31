"""The page Strategy: its moments are those of a session, its steps those of the test, and it changes nothing."""

from __future__ import annotations

import copy
import hashlib
import json
import random
import sqlite3
from contextlib import ExitStack, closing
from dataclasses import asdict, replace
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from grande_alpha.data.earnings import LIMITS
from grande_alpha.domain.market_models import Quote
from grande_alpha.domain.policy import EASTERN
from grande_alpha.execution import day_records
from grande_alpha.execution.candidate_profile import (
    AMOUNT_PRESETS,
    candidate_template,
    check_live_rule,
    example_candidate,
    first_candidate,
)
from grande_alpha.execution.situation import clock as told_clock
from grande_alpha.execution.strategy_look import (
    EXAMPLE,
    NOT_CHOSEN,
    TOO_WILD,
    _walk,
    costs,
    example_day,
    look,
    new_start,
    recorded_days,
    stops_after,
)
from grande_alpha.execution.worker_control import WorkerControlStore
from grande_alpha.interfaces.phone import PhoneApp
from grande_alpha.research.agent_models import AgentSettings
from grande_alpha.research.paper.etf import etf_decisions
from grande_alpha.strategy.choices import CHOICES, CONFIDENCE, ORDER, buys_from, card, chosen, values
from grande_alpha.strategy.market import MarketHistory, market_input
from grande_alpha.strategy.mixed_portfolio import ETFS, AllocationPolicy, plan, symbols_without_data
from grande_alpha.strategy.past_years import (
    CHANGED,
    EIGHT,
    LINES,
    MONEY,
    OPEN,
    TRIED,
    approval_evidence,
    past,
)
from grande_alpha.strategy.preview import PRACTICE, Mark, Terms, moments, prepare
from grande_alpha.strategy.registry import DEFAULT_LIVE_STRATEGY, STRATEGIES, parse_strategy, strategy_profile
from grande_alpha.strategy.stream import QuoteStream

from .common import record_order, rejected, require
from .night import ACCOUNT
from .watch import _Watched

DAY = date(2026, 12, 28)
OPENED = datetime(2026, 12, 28, 14, 30, tzinfo=UTC)
# TRIED, MONEY and EIGHT as they were compared, number by number, with the results of the two tests. Other numbers need another test.
RESULTS = "edf99dd2bdd5f369c03a6e0861e7191bba0bc630dc0b0cad92e7a4d99965a91f"


def _whole(profile, rows, before, policy, funds) -> tuple[list[tuple], datetime | None]:
    """The moments as a live check finds them, with everything that it works out beside them."""
    stream, history, held, marks, first, blind, seen = QuoteStream(profile), MarketHistory(), None, [], None, 0.0, None
    for at, mid, _spread in before:
        stream.observe(at, mid, at)
    for at, mid, spread in rows:
        half = mid * spread / 20_000
        history.add(at, mid, spread, policy.max_spread_bps)
        market, _signal = market_input(stream, history, Quote("QQQ", mid - half, mid + half, mid, at, at, at), at, policy)
        if {"bull": "TQQQ", "bear": "SQQQ"}.get(market["regime"]) in ETFS - funds:
            market["regime"] = "neutral"
        request = {
            "capital_usd": 1000.0, "policy": asdict(policy), "market": market, "stock_risk": [], "strategy": profile.as_dict(),
            "warming_up": sorted(ETFS) if market["regime"] == "unavailable" and history.collecting(at) else [],
            "earnings": {"schema_version": 1, "events": [], "thresholds": dict.fromkeys(LIMITS, 1.0), "as_of": at.isoformat()},
            "holdings": [{"symbol": held[0], "market_value": 200.0, "opened_at": held[1].isoformat(), "thesis_valid": True}] if held else []}
        # As the engine counts the minutes that it holds without a signal.
        blind, seen = blind + (at - (seen or at)).total_seconds() / 60 if held and held[0] in symbols_without_data(request) else 0.0, at if held else None
        targets = plan(request | {"data_unavailable": {held[0]: blind} if blind else {}})["targets_usd"]
        if held and not targets.get(held[0]):
            marks.append((at, False, held[0]))
            held = None
        elif not held and targets:
            (held,) = ((symbol, at) for symbol in targets)
            marks.append((at, True, held[0]))
        if first is None and market["regime"] != "unavailable" and not getattr(stream.rule, "later", ""):
            first = at
    return marks, first


def _in_practice(profile, rows, before) -> list[tuple]:
    """The moments as Practice decides them, with every proposal filled at once."""
    stream, held, marks = QuoteStream(profile), {}, []
    for at, mid, _spread in before:
        stream.observe(at, mid, at)
    for at, mid, spread in rows:
        half, at = mid * spread / 20_000, at.astimezone(UTC)
        quotes = {name: Quote(name, price - wide, price + wide, price, at, at, at) for name, price, wide in (("QQQ", mid, half), ("TQQQ", 80, .01), ("SQQQ", 20, .005))}
        for item in sorted(etf_decisions(stream, quotes, at, AgentSettings(), {"positions": held, "source": "broker_quotes"}), key=lambda item: item.action == "buy"):
            if item.action in ("buy", "exit"):
                held = {item.instrument.key: 1} if item.action == "buy" else {}
                marks.append((at, item.action == "buy", item.instrument.symbol))
    return marks


def _profiles() -> list:
    """Every rule as it comes, and with all of its sliders at either end."""
    presets = [strategy_profile(name) for name in STRATEGIES]
    return presets + [chosen(preset, [slider["stops"][end] for slider in card(preset.name)["sliders"]]) for preset in presets if CHOICES[preset.name].sliders for end in (0, -1)]


def _same_moments() -> None:
    chance = random.Random(5)
    before = [row for row in _walk(1, date(2026, 12, 24), 612.0, .009, returns=False)[-60:]]
    plain, other = (_walk(seed, DAY, 610.0, .012, returns=False)[::4] for seed in (11, 12))
    holes = [(3600, 3840), (5000, 6300), (12000, 15700)]  # Of 4, 21 and 61 minutes.
    wide = [(9000, 9700), (19500, 22900)]  # Too wide to read for 12 and for 57 minutes.
    rough = [(at, mid, 45.0 if chance.random() < .05 or any(begins < (at - OPENED).total_seconds() < ends for begins, ends in wide) else spread) for at, mid, spread in plain
             if not any(begins <= (at - OPENED).total_seconds() < ends for begins, ends in holes)]
    policy, found = AllocationPolicy(), dict.fromkeys(("session", "practice", "No signal for 45 min", "No signal for 90 min", "one fund", "swings"), 0)
    # On this day QQQ first swings by less than this limit, and later by more.
    calm = replace(policy, max_daily_volatility=.0118)

    def same(profile, name, rows, way, terms=None, policy=policy) -> None:
        checks, last = prepare(rows, policy), prepare(before, policy)
        short = moments(QuoteStream(profile), checks, terms or Terms(), last)
        marks, first = (_in_practice(profile, rows, before), short.first) if way == "practice" else _whole(profile, rows, before, policy, (terms or Terms()).funds)
        told = [(mark.at, mark.buys, mark.fund) for mark in short.marks]
        require(told == marks and short.first == first, f"{profile.label} {values(profile)} on a {name} day, {way}: the page shows {told[:6]}, the real way {marks[:6]}, first {short.first} and {first}")
        found[way] += len(marks)
        for mark in short.marks:
            found[mark.why or way] = found.get(mark.why or way, 0) + bool(mark.why)

    for name, rows in {"rough": rough, "plain": other, "late": other[330:]}.items():
        for profile in _profiles():
            same(profile, name, rows, "session")
            if name == "rough":
                same(profile, name, rows, "practice", PRACTICE)
    for rule in STRATEGIES:
        for fund in sorted(ETFS):
            same(strategy_profile(rule), "rough", rough, "one fund", Terms(funds=frozenset({fund})))
        same(strategy_profile(rule), "plain", other, "swings", policy=calm)
    require(found["session"] > 500 and found["practice"] > 200 and min(found.values()) > 9, f"The days for this check have only {found} moments")


async def _same_as_the_engine(directory: Path, clock: list) -> None:
    """The preview beside the real service, engine and ledger: a hole after which the day has no signal, one approved fund, and a day that begins to swing."""
    whole = [(at.astimezone(UTC), mid, spread) for at, mid, spread in _walk(21, date(2026, 11, 4), 610.0, .012, returns=False)[:2400:6]]
    hole = [row for row in whole if not 5000 <= (row[0] - whole[0][0]).total_seconds() < 6300]
    for number, (rows, symbols, limit, expected) in enumerate(((hole, ("TQQQ", "SQQQ"), .10, "No signal for 90 min"), (whole[:200], ("TQQQ",), .10, ""), (whole[:200], ("TQQQ", "SQQQ"), .012, "QQQ swings too much"))):
        with patch("grande_alpha.strategy.mixed_portfolio.AllocationPolicy", partial(AllocationPolicy, max_daily_volatility=limit)):
            desk = _Watched(directory / f"engine-{number}", clock, f"{rows[0][0].astimezone(EASTERN):%m-%d %H:%M}", "day", night=False, symbols=symbols)
        desk.broker.lags, done = dict.fromkeys(desk.broker.prices, 0), []
        try:
            for at, mid, spread in rows:
                desk.advance(seconds=(at - clock[0]).total_seconds())
                desk.price(mid, mid * spread / 20_000)
                before = len(desk.orders)
                await desk.check(0)
                done += [(at, side == "buy", symbol) for side, symbol in desk.orders[before:]]
        finally:
            desk.close()
        marks = moments(QuoteStream(desk.profile), prepare(rows, desk.source.policy), Terms(funds=frozenset(symbols))).marks
        require([(mark.at, mark.buys, mark.fund) for mark in marks] == done and done and (not expected or expected in [mark.why for mark in marks]),
                f"The page shows {[(f'{mark.at:%H:%M:%S}', mark.buys, mark.fund, mark.why) for mark in marks]}, the engine did {[(f'{at:%H:%M:%S}', *row) for at, *row in done]}")


def _steps() -> None:
    """A step is exactly the tested setting, the words cover every rule, and nobody's saved setting moves by itself."""
    live = {name for name, rule in STRATEGIES.items() if rule.live}
    require(set(CHOICES) == set(STRATEGIES) == set(ORDER["paper"]) and set(ORDER["f"]) == live and ORDER["f"][-1] == ORDER["paper"][-1] == "cash", "A rule has no card")
    for name in STRATEGIES:
        preset, shown = strategy_profile(name), card(name)
        require(shown["few"] and len(shown["few"].split()) <= 3 and chosen(preset, shown["values"]) == preset and shown["values"] == [slider["preset"] for slider in shown["sliders"]], f"{name}: {shown}")
        for i, slider in enumerate(CHOICES[name].sliders):
            require(getattr(preset.config, slider.key) in slider.stops and len(set(shown["sliders"][i]["stops"])) == len(slider.stops), f"{name}: {slider}")
            for stop, told in zip(slider.stops, shown["sliders"][i]["stops"], strict=True):
                at = [told if number == i else value for number, value in enumerate(shown["values"])]
                require(getattr(chosen(preset, at).config, slider.key) == stop, f"{name}: the step {told} is not {stop}")
        if name in TRIED:
            grid = {()}
            for slider in CHOICES[name].sliders:
                grid = {(*row, stop) for row in grid for stop in slider.stops}
            require(set(TRIED[name]) == grid, f"{name}: the steps are not the tested ones: {set(TRIED[name]) ^ grid}")
        result = past(preset)
        require(result["line"] != LINES[None] and result["words"] and past(preset, policy=replace(AllocationPolicy(), min_regime_confidence=.7))["line"] == LINES[None if name != "cash" else "never buys"], f"{name} says of past years: {result}")
    require(hashlib.sha256(repr((TRIED, MONEY, EIGHT)).encode()).hexdigest() == RESULTS, "The numbers of past years are not those of the tests")
    # Recent move was also tested with three smaller moves, at which a session does not buy yet.
    require(sum(map(len, TRIED.values())) + 3 * 7 == 189, "Other settings were tested than the sheet says")
    # Recent move as it was approved: the same rule, the same identity, and a saved 0.20 % stays although no step has it.
    old = strategy_profile("qqq_momentum", lookback_minutes=100, entry_bps=20.0)
    require(DEFAULT_LIVE_STRATEGY.as_dict() == {"name": "qqq_momentum", "version": 1, "interval_seconds": 0, "parameters": {"lookback_minutes": 120, "entry_bps": 30.0}}, "The approved rule is another one")
    require(values(old) == [100, .2] and chosen(old, [100, .2]) == old and chosen(old, [60, .2]).config.entry_bps == 20 and buys_from(old, .6) == "Buys from 0.30%", "A saved setting moved")
    require(past(strategy_profile("qqq_momentum", entry_bps=20.0))["line"] == LINES[OPEN], "0.20% buys like 0.30% and has another result")
    # The approval says the same of each step as the line below its picture, and what was tested was both funds within the first allocation limits.
    for name in ORDER["f"][:-1]:
        for number, slider in enumerate(CHOICES[name].sliders):
            for stop in card(name)["sliders"][number]["stops"]:
                tried = chosen(strategy_profile(name), [stop if i == number else value for i, value in enumerate(values(strategy_profile(name)))])
                line, told = past(tried)["line"], approval_evidence(ETFS, tried)
                reading = next(reading for reading, text in LINES.items() if text == line)
                require(told.startswith(CHANGED[reading] if tried.changed else STRATEGIES[name].evidence), f"{name} with {slider.label} {stop}: the page says {line!r}, the approval {told!r}")
    preset, both = strategy_profile("qqq_momentum"), dict(funds=ETFS, policy=AllocationPolicy())
    require(past(preset, **both) == past(preset), "The tested setup has another result")
    for other in ({"funds": {"TQQQ"}}, {"funds": {"SQQQ", "QQQ"}}, *({"policy": replace(AllocationPolicy(), **{limit: value})} for limit, value in (
            ("min_regime_confidence", .7), ("max_spread_bps", 10.0), ("max_daily_volatility", .05), ("max_etf_holding_days", 1)))):
        found, setup = past(preset, **both | other), both | other
        require(found["line"] == LINES[None] and not found["facts"] and "both funds" in " ".join(found["words"])
                and approval_evidence(setup["funds"], preset, setup["policy"]).startswith(CHANGED[None]), f"A setup that nobody tested shows results: {other}, {found}")
    require(past(preset, policy=replace(AllocationPolicy(), max_etf_fraction=.1)) == past(preset), "A limit that decides about no purchase takes the results away")
    typed = chosen(strategy_profile("opening_breakout"), [30, .12]).config.breakout_buffer_bps
    require(abs(typed * (1 + 4 * CONFIDENCE) - 12) < 1e-4 and CHOICES["opening_breakout"].sliders[1].show(typed, CONFIDENCE) == .12, f"0.12% typed is stored as {typed}")
    require(chosen(strategy_profile("ema_momentum"), [8, 55]).config.warmup_bars == 57, "The slow average is asked before it is complete")
    for name, shown in (("qqq_momentum", [30, .3]), ("qqq_momentum", [60.5, .3]), ("qqq_momentum", [60]), ("qqq_momentum", [60, "0.3"]), ("qqq_momentum", [60, float("nan")]), ("day", [.5]), ("day", [True])):
        rejected(lambda name=name, shown=shown: chosen(strategy_profile(name), shown))


def _limits() -> None:
    """After how many purchases the limits stop: worked out by hand, a fund bought and sold ten times."""
    marks = [Mark(OPENED, 600.0, buys, "TQQQ", None) for _ in range(10) for buys in (True, False)]
    for exposure, order, daily, orders, bought in ((100, 50, 400, 10, 2), (100, 50, 1000, 10, 3), (100, 100, 1000, 10, 5), (20, 50, 400, 10, 5), (100, 50, 300, 10, 2), (25, 12.5, 100, 10, 2), (10, 50, 1e6, 500, None)):
        found = stops_after(marks, {"max_exposure_usd": exposure, "max_order_usd": order, "max_daily_notional_usd": daily, "max_orders": orders}, 1e9)
        require(found == bought, f"${exposure} in orders of ${order}, ${daily} and {orders} orders a day stop after {found}, not {bought}")
    limits = {"max_exposure_usd": 100, "max_order_usd": 50, "max_daily_notional_usd": 400, "max_orders": 10}
    # A fund bought and sold in the night leaves one purchase, two of them none. The orders alone can run out as well.
    for used, bought in (((4, 200.0), 1), ((8, 400.0), 0), ((9, 10.0), 1), ((10, 10.0), 0)):
        require((found := stops_after(marks, limits, 200, used)) == bought, f"After {used} in the night the limits stop after {found}, not {bought}")
    # A fifth of $300 is $60: bought and sold twice it takes $240 and eight orders, and the third purchase finds $160 and two orders. $40 is one
    # order of ten, bought and sold five times. While nobody knows the account, only used up limits are told.
    for most, used, bought in ((60, (0, 0.0), 3), (40, (0, 0.0), 5), (None, (0, 0.0), None), (None, (4, 200.0), None), (None, (8, 400.0), 0)):
        require((found := stops_after(marks, limits, most, used)) == bought, f"With at most {most} in a fund after {used} the limits stop after {found}, not {bought}")


def _made_up_day() -> None:
    """No rule may live on the shape of the day that a new owner sees first."""
    _day, rows, before = example_day()
    checks, results = prepare(rows, AllocationPolicy()), {}
    for name in STRATEGIES:
        money, bought = 1.0, None
        for mark in [*moments(QuoteStream(strategy_profile(name)), checks, Terms(), prepare(before, AllocationPolicy())).marks, None]:
            if bought:
                move = (mark.price if mark else rows[-1][1]) / bought.price - 1
                money *= 1 + (3 if bought.fund == "TQQQ" else -3) * move - (2 if mark else 1) * .0002
            bought = mark if mark and mark.buys else None
        results[name] = 100 * (money - 1)
    require(abs(rows[-1][1] / rows[0][1] - 1) < .001 and max(results.values()) <= 0 and all(-2 < results[name] < 0 for name in ("speed", "qqq_momentum")), f"The made-up day favors a rule: {results}")


def _store(directory: Path, rows) -> Path:
    """Prices of QQQ as a session records them."""
    directory.mkdir(exist_ok=True)
    with closing(sqlite3.connect(directory / "market_v1.db")) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS quote_samples (symbol TEXT NOT NULL,quote_at TEXT NOT NULL,mid REAL NOT NULL,spread_bps REAL NOT NULL,PRIMARY KEY(symbol,quote_at))")
        db.executemany("INSERT INTO quote_samples VALUES('QQQ',?,?,?)", ((at if isinstance(at, str) else at.astimezone(UTC).isoformat(), mid, spread) for at, mid, spread in rows))
    return directory


def _costs(directory: Path, clock: list) -> None:
    """What a choice costs, with the prices that a new session finds: none, or those of today and of the last close."""
    close, ended = datetime(2026, 12, 24, 17, 45, tzinfo=UTC), OPENED + timedelta(minutes=32)
    day = [(at + timedelta(seconds=20 * i + 1), 600.0 + i % 7, 1.0) for at, count in ((close, 45), (OPENED, 1170)) for i in range(count)]
    tomorrow, night, off, on = "Buys from tomorrow.", "Day only. Turns off night trading.", "Turns off night trading.", "Turns on night trading."

    def before(minutes: int, opened: datetime = OPENED) -> str:
        return f"Start before {told_clock(opened + timedelta(minutes=minutes))}."

    for number, (rows, tries) in enumerate((
            ([], (("12-28 14:20", "day", True, [night, before(15)]), ("12-28 14:44", "day", False, [before(15)]), ("12-28 14:46", "day", False, [tomorrow]),
                  ("12-28 14:31", "opening_breakout", False, [tomorrow]), ("12-31 15:00", "close_momentum", False, ["Buys from Monday."]),
                  ("12-28 22:00", "day", False, [before(15, OPENED + timedelta(days=1))]), ("12-28 14:20", "first_half_hour_momentum", False, [tomorrow]),
                  ("12-28 15:00", "qqq_momentum", True, []), ("12-28 15:00", "cash", True, [off]), ("12-28 15:00", "cash", False, []),
                  # The third is whether the setup trades at night now, the last whether its owner wants that.
                  ("12-28 15:00", "qqq_momentum", False, [on], True), ("12-28 15:00", "qqq_momentum", True, [off], False), ("12-28 15:00", "cash", False, [], True))),
            # A session recorded since the opening, so that every rule goes on from there and buys today.
            (day, (("12-28 15:21", "day", True, [night]), ("12-28 15:21", "opening_breakout", False, []), ("12-28 15:21", "close_momentum", False, []),
                   ("12-28 15:21", "first_half_hour_momentum", False, []), ("12-28 14:20", "first_half_hour_momentum", False, [before(25)]))),
            # It ended at 10:02, and more than 15 minutes are missing. Only the average of the day needs them.
            ([row for row in day if row[0] < ended], (("12-28 15:21", "day", False, [tomorrow]), ("12-28 15:21", "opening_breakout", False, []))),
            ([(f"{OPENED:%Y-%m-%dT%H:%M}:01zzz", 600.0, 1.0)], (("12-28 15:21", "day", False, []),)))):
        place = _store(directory / f"costs-{number}", [row for row in rows if isinstance(row[0], str) or row[0] < OPENED + timedelta(minutes=51)]) if rows else directory / "none"
        for at, name, at_night, expected, *wanted in tries:
            clock[0] = datetime.fromisoformat(f"2026-{at}").replace(tzinfo=UTC)
            told = costs(strategy_profile(name), new_start(place, AllocationPolicy()), ["TQQQ", "SQQQ"], at_night, *wanted or [at_night])
            require(told == expected, f"{name} at {at} with {len(rows)} prices costs {told}, not {expected}")


def _ramp(way: int, step: float = .7) -> list[tuple]:
    """QQQ at 600, for a large step once at 601 and once at 599, and from 10:30 on ten steps up or down, one a minute. A price every 20 seconds from 9:30:02 on.
    Before it the last half hour of December 24, lower for a day that rises, so that its first half hour has the same direction."""
    closing = datetime(2026, 12, 24, 17, 30, tzinfo=UTC)
    return [(closing + timedelta(seconds=20 * i + 2), 600.0 - 3 * way, 1.0) for i in range(90)] + [
        (OPENED + timedelta(seconds=20 * i + 2), 600 + {5: 1, 10: -1}.get(i // 3, 0) * (step > .5) + way * step * min(10, max(0, i // 3 - 59)), 1.0) for i in range(1170)]


def _by_hand(directory: Path) -> None:
    """The first purchase of each rule with all that the picture shows of it, worked out on paper. A rule on bars acts when the next minute begins."""
    form, key = first_candidate(), DAY.isoformat()

    def first(way, name, mode, step=.7, document=form, rows=None, shown=None) -> dict:
        place = directory / f"hand-{way}-{step}" if rows is None else directory / f"hand-{name}-{len(rows)}"
        if not place.exists():
            _store(place, _ramp(way, step) if rows is None else rows)
        return look(place, name, key, mode, [shown or values(strategy_profile(name))], document=document)["positions"][0]

    minute, back = 60, {"qqq_momentum": 120, "speed": 30, "bend": 30, "band": 20}
    for name, at, prices, funds, why, more in (
            # 602.10 is 0.35% above the first price. It buys from 0.30% on.
            ("qqq_momentum", 62, (602.1, 597.9), "TS", ("Up 0.35% in 62 min", "Down 0.35% in 62 min"),
             ({"line": [[2, 600], [3722, 600]], "levels": [601.8]}, {"line": [[2, 600], [3722, 600]], "levels": [598.2]})),
            # 601.40 beside the average of 60 minutes at 600, one at 600.70 and itself.
            ("day", 62, (602.1, 597.9), "TS", ("0.23% above average", "0.23% below average"), ({}, {})),
            # The range is 599 to 601. It buys 0.03% and 0.072% outside of it.
            ("opening_breakout", 63, (602.8, 597.2), "TS", ("Above the first range", "Below the first range"),
             ({"band": [0, 1800], "range": [599, 601], "levels": [598.39, 601.61]},) * 2),
            ("close_momentum", 361, (607, 593), "TS", ("Up 1.17% since the opening", "Down 1.17% since the opening"),
             ({"line": [[0, 600], [21662, 600]], "levels": [602.16]}, {"line": [[0, 600], [21662, 600]], "levels": [597.84]})),
            ("first_half_hour_momentum", 361, (607, 593), "TS", ("Up 0.50% after the first half hour", "Down 0.50% after the first half hour"),
             ({"line": [[0, 597], [1800, 597]], "levels": [599.15]}, {"line": [[0, 603], [1800, 603]], "levels": [600.83]})),
            # Four steps in 30 minutes: a slope of 94.5 / 2247.5 dollars a minute through the average of 600.2333.
            ("speed", 64, (603.5, 596.5), "TS", ("Rises 0.21% in 30 min", "Falls 0.21% in 30 min"),
             ({"line": [[2040, 599.58], [3842, 600.84]]}, {"line": [[2040, 600.42], [3842, 599.16]]})),
            ("bend", 64, (603.5, 596.5), "TS", ("Rises 0.21%, faster", "Falls 0.21%, faster"), (None, None)),
            # One price of 20 lies 0.70 beside the others: 0.665 from the average, with a deviation of 0.1526.
            ("band", 61, (601.4, 598.6), "ST", ("4.4 widths above average", "4.4 widths below average"), ({}, {}))):
        for side, way in enumerate((1, -1)):
            position = first(way, name, "f" if STRATEGIES[name].live else "paper")
            mark, seconds = position["marks"][0], at * minute + 2
            wanted = {"at": seconds, "price": prices[side], "buys": True, "fund": {"T": "TQQQ", "S": "SQQQ"}[funds[side]], "why": why[side]}
            wanted |= {"band": [seconds - back[name] * minute, seconds]} if name in back else {}
            line = {"line": mark.pop("line")} if name == "bend" else {}
            require(mark == wanted | (more[side] or {}) and (name != "bend" or len(line["line"]) == 9), f"{name} shows {mark}, not {wanted | (more[side] or {})}")
            require(position["closing"] == (21660 if at == 361 else None) and position["from"] == "", f"{name}: {position['closing']}, {position['from']}")
    require([curve["name"] for curve in first(1, "bend", "paper")["curves"]] == ["Speed", "Speeding up"] and first(1, "speed", "paper")["curves"][0]["smallest"] == .15, "The curves are others")
    # At 10:32 the average of 20 minutes is 600.105 and the deviation 0.3339: the lines are it, and two of them above and below.
    require([line for line in zip(*first(1, "band", "paper")["lines"], strict=True) if line[0][0] == 3720] == [([3720, 600.11], [3720, 600.77], [3720, 599.44])], "The band lies elsewhere")
    for way, fund, level in ((1, "TQQQ", 601.8), (-1, "SQQQ", 598.2)):  # 0.20% is too little, so the largest move is told.
        near = first(way, "qqq_momentum", "f", .12)["near"]
        require((near["at"], near["fund"], near["why"], near["levels"]) == (4142, fund, "Largest move 0.20%", [level]), f"The largest move is {near}")
    # The first half hour is over at 10:00, but this rule may only buy, or miss it by so much, from 15:30 on.
    quiet = [(at, 599.4 if at < OPENED else 600.0, spread) for at, _mid, spread in _ramp(1)]
    near = first(1, "first_half_hour_momentum", "f", rows=quiet)["near"]
    require((near["at"], near["why"], near["levels"]) == (21662, "Largest move 0.10%", [601.56]), f"The largest move of the morning is {near}")
    # Practice has no least confidence: it buys at the stored distance, and says so.
    practice = first(1, "opening_breakout", "paper")
    require(practice["from"] == "Buys from 0.03%" and practice["marks"][0]["levels"] == [598.82, 601.18] and practice["marks"][0]["at"] == 3722, f"Practice shows {practice['from']}, {practice['marks'][0]}")

    def setup(policy=(), **more) -> dict:
        return form | {"allocation_policy": form["allocation_policy"] | dict(policy), "scope": form["scope"] | more}

    # The saved limits: quotes of 8 bp until 10:35 are too wide for 5, and with a confidence of 0.8 it buys from 0.40% on.
    wide = [(at, mid, 8.0 if 3600 <= (at - OPENED).total_seconds() < 3900 else 1.0) for at, mid, _spread in _ramp(1)]
    mark = first(1, "qqq_momentum", "f", document=setup({"max_spread_bps": 5, "min_regime_confidence": .8}), rows=wide)["marks"][0]
    require((mark["at"], mark["why"], mark["levels"]) == (3902, "Up 0.70% in 65 min", [602.4]), f"The saved limits are not used: {mark}")
    preset = strategy_profile("opening_breakout")
    position = first(1, preset.name, "f", document=setup({"min_regime_confidence": .8}), shown=values(preset, .8))
    require(values(preset, .8) != values(preset) and position["profile"] == preset.as_dict() and position["from"] == "", f"Another least confidence moved the setting: {position['profile']}, {position['from']}")
    saved = strategy_profile("close_momentum", interval_seconds=300).as_dict()
    require(first(1, "close_momentum", "f", document=form | {"strategy": saved})["profile"] == saved, "The saved rule lost a setting without a slider")
    for document, way, waits in ((setup({"volatility_floor": .003, "max_daily_volatility": .003}), 1, TOO_WILD), (setup(allowed_symbols=["AAPL"]), 1, NOT_CHOSEN), (setup(allowed_symbols=["TQQQ"]), -1, "")):
        position = first(way, "qqq_momentum", "f", document=document)
        require(not position["marks"] and not position["near"] and position["waits"] == waits, f"A setup that cannot buy shows {position['marks']}, {position['near']}, {position['waits']}")
    jumps = [(at, 600 + 1.2 * (-1) ** int((at - OPENED).total_seconds() // 60), 1.0) for at, _mid, _spread in _ramp(1)[90:]]
    position = first(1, "day", "f", rows=jumps)
    require(position["error"] == "Too many to show" and not position["marks"], f"{len(position['marks'])} moments of a day are drawn")


def _damaged(directory: Path, clock: list) -> None:
    """A row that cannot be read takes away its own day, and says so."""
    clock[0] = datetime(2026, 12, 29, 22, 0, tzinfo=UTC)
    good = [(at + timedelta(days=1), mid, spread) for at, mid, spread in _ramp(1)[90:]]
    for number, row in enumerate((("2026-12-28T20:59:59zzz", 600.0, 1.0), ("2026-12-28T20:59:59", 600.0, 1.0), ("2026-12-28T16:00:00+00:00", "x", 1.0), ("2026-12-28T16:00:00+00:00", 600.0, "x"))):
        place = _store(directory / f"damaged-{number}", [*_ramp(1)[90:], *good, row])
        require("2026-12-29" in [day["id"] for day in recorded_days(place)], f"{row} takes away all days")
        try:
            look(place, "day", "2026-12-28", "f", [[.15]], document=first_candidate())
        except ValueError as error:
            require(str(error) == "The prices of this day cannot be read", f"{row} is told as {error}")
        else:
            raise AssertionError(f"{row} is drawn")
        require(look(place, "day", "2026-12-29", "f", [[.15]], document=first_candidate())["positions"][0]["marks"], "The day beside it is not drawn")


def _own_night(directory: Path) -> None:
    """A rule for the day alone keeps the night off, and the owner's own choice comes back with the next rule that follows quotes."""
    app, document = PhoneApp(directory / "night", SimpleNamespace()), example_candidate()
    document["scope"] |= {"account_number": "TEST-1", "allowed_symbols": sorted(ETFS)}
    day_only = strategy_profile("day").as_dict()

    def save(rule, night, own) -> dict:
        app.answer("app_setup_save", json.dumps({"document": document | {"strategy": rule, "scope": document["scope"] | {"night": night}}, "poll_seconds": 5, "night": own}))
        return json.loads(app.answer("app_setup_read", "{}"))

    def cost(name, night) -> list[str]:
        return json.loads(app.answer("app_strategy_look", json.dumps({"name": name, "day": EXAMPLE, "mode": "f", "positions": [card(name)["values"]], "ticket": 1, "night": night})))["positions"][0]["cost"]

    require(json.loads(app.answer("app_setup_read", "{}"))["night"] is True, "The night is not on by default")
    require(not cost("qqq_momentum", False) and not cost("qqq_momentum", True), "Before anything is saved the night goes on or off")
    for own in (True, False):
        form = save(day_only, False, own)
        require(form["night"] is own and form["document"]["scope"]["night"] is False, f"With a rule for the day the owner's choice {own} is told as {form['night']}")
        require(("Turns on night trading." in cost("qqq_momentum", own)) is own, f"The owner chose {own}, and the change costs {cost('qqq_momentum', own)}")
        form = save(document["strategy"], own, own)
        require(form["night"] is own and form["document"]["scope"]["night"] is own, f"The choice {own} is lost: {form['night']}")
    (app.directory / "phone.json").write_text("[]")
    require(json.loads(app.answer("app_setup_read", "{}"))["poll_seconds"] == 5, "A damaged file kept the setup shut")


def _unsaved(directory: Path) -> None:
    """Before anything is saved the picture shows what stands on the screen: its funds, its limits and its amounts. While a session runs only the saved ones count."""
    app, form = PhoneApp(directory / "unsaved", SimpleNamespace()), first_candidate()
    app.last = {"money": {"account": "TEST-1", "value": 1000.0}}

    def shown(scope=(), policy=(), name="qqq_momentum", shown_at=(120, .3)) -> dict:
        document = form | {"scope": form["scope"] | dict(scope), "allocation_policy": form["allocation_policy"] | dict(policy)}
        return json.loads(app.answer("app_strategy_look", json.dumps({"name": name, "day": EXAMPLE, "mode": "f", "positions": [list(shown_at)], "ticket": 1, "form": document})))["positions"][0]

    def funds(position) -> set[str]:
        return {mark["fund"] for mark in position["marks"]}

    amounts = {"account_number": "TEST-1", "allowed_symbols": ["SQQQ", "TQQQ"], "max_order_usd": 50, "max_exposure_usd": 100, "max_daily_notional_usd": 400, "max_orders": 10}
    require(funds(shown()) == ETFS and shown()["limit"] == "", f"The made-up day shows {funds(shown())}")
    one = shown({"allowed_symbols": ["SQQQ"]})
    require(funds(one) == {"SQQQ"} and one["past"]["line"] == LINES[None], f"With SQQQ alone the picture shows {funds(one)}, {one['past']['line']}")
    sure = shown(policy={"min_regime_confidence": .9})
    require(sure["from"] == "Buys from 0.45%" and sure["values"] == [120, .3] and sure["past"]["line"] == LINES[None], f"The least confidence on the screen is not used: {sure['from']}")
    night = ", sooner after night trades"
    for more, told in (({}, f"Limits may stop after 2 buys{night}."), ({"max_exposure_usd": 50}, ""), ({"max_order_usd": 150}, ""), ({"max_order_usd": None}, ""), ({"account_number": "TEST-2"}, ""),
                       ({"allowed_symbols": ["AAPL", "SQQQ", "TQQQ"]}, "")):
        require((found := shown(amounts | more)["limit"]) == told, f"With {more} the limits are told as {found!r}")
    with patch("grande_alpha.interfaces.phone.saved_live_session", lambda _directory: {"running": True}):
        require(funds(shown({"allowed_symbols": ["SQQQ"]})) == ETFS, "While a session runs the page can show other limits than its own")
    form["scope"].pop("max_orders")
    try:
        shown()
    except RuntimeError as error:
        require("scope field" in str(error), f"A form with a hole is refused with {error}")
    else:
        raise AssertionError("A form that could not be saved is drawn")


def _before_saving(directory: Path) -> None:
    """For real money a rule from a file is drawn as it is, and what stands in a form counts before it is saved."""
    document, key, place = first_candidate(), DAY.isoformat(), directory / "form"
    document["scope"] |= AMOUNT_PRESETS[0]
    _store(place, _walk(4, DAY, 600.0, .01, returns=False)[::4])

    def shown(rule, **more) -> dict:
        return look(place, rule.name, key, "f", [values(rule)], document=document, rule=rule.as_dict(), **more)["positions"][0]

    for rule in (strategy_profile("opening_breakout", interval_seconds=300), strategy_profile("opening_breakout", breakout_buffer_bps=12.0), strategy_profile("qqq_momentum", entry_bps=20.0)):
        found = shown(rule)
        require(found["profile"] == rule.as_dict() and found["marks"], f"{rule} is drawn as {found['profile']}, with {found['marks']}")
    rejected(lambda: shown(strategy_profile("speed")))
    rule, form = strategy_profile("qqq_momentum"), copy.deepcopy(document)
    form["scope"] |= {"max_daily_notional_usd": 100_000, "max_orders": 1_000}
    form["allocation_policy"]["min_regime_confidence"] = .9
    saved, entered = shown(rule, value=1000.0), shown(rule, form=form, value=1000.0)
    require(saved["stops"] is not None and entered["stops"] is None and (saved["from"], entered["from"]) == ("", "Buys from 0.45%"), f"Saved is {saved['limit']!r}, {saved['from']!r}, in the form {entered['limit']!r}, {entered['from']!r}")
    form["scope"]["max_order_usd"] = None
    require(shown(rule, form=form, value=1000.0)["limit"] == "", "Limits with a gap are told")


def _practice(directory: Path) -> None:
    """With a stricter setup the sliders show other numbers, also in Practice, and there too a step stands for its stored setting."""
    app, document = PhoneApp(directory / "practice", SimpleNamespace()), first_candidate()
    document["allocation_policy"]["min_regime_confidence"] = .8
    app.directory.mkdir()
    app.candidate.write_text(json.dumps(document))
    preset = strategy_profile("close_momentum").as_dict()
    shown = next(row for row in json.loads(app.answer("app_setup_read", "{}"))["strategies"] if row["profile"] == preset)["values"]
    require(shown == values(strategy_profile("close_momentum"), .8) != values(strategy_profile("close_momentum")), f"The sliders show {shown}")
    question = {"name": "close_momentum", "day": EXAMPLE, "mode": "paper", "positions": [shown], "ticket": 1}
    (position,) = json.loads(app.answer("app_strategy_look", json.dumps(question)))["positions"]
    require(position["profile"] == preset and position["past"] == past(strategy_profile("close_momentum")), f"Practice tries {position['profile']}")
    for profile, stands in ((preset, shown), (preset | {"version": 1}, None), (None, None)):
        with patch("grande_alpha.research.paper.journal.read_journal", lambda _path, profile=profile: {"session": {"strategy_profile": profile}, "fills": [], "fill_count": 0}):
            require(json.loads(app.answer("app_paper_journal", "{}")).get("values") == stands, f"The last run with {profile} stands elsewhere")


def _bytes(directory: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in directory.iterdir() if path.is_file() and not path.name.endswith(("-wal", "-shm"))}


def _requests(directory: Path, clock: list) -> None:
    """What the page asks and gets, from days as a session records them. No question writes anything."""
    app = PhoneApp(directory, SimpleNamespace())

    def ask(operation, **values):
        return json.loads(app.answer(operation, json.dumps(values)))

    def refused(reason, **values):
        try:
            answer = app.answer("app_strategy_look", json.dumps({"day": EXAMPLE, "mode": "f", "positions": [[120, .3]], "name": "qqq_momentum", "ticket": 1} | values))
        except RuntimeError as error:
            require(reason in str(error), f"{values} is refused with {error}")
        else:
            raise AssertionError(f"{values} is answered with {answer[:300]}")

    clock[0] = datetime(2026, 12, 29, 18, 0, 7, tzinfo=UTC)
    require(ask("app_strategy_days") == {"days": []}, "Days without prices are offered")
    with sqlite3.connect(directory / "market_v1.db") as db:
        db.execute("CREATE TABLE quote_samples (symbol TEXT NOT NULL,quote_at TEXT NOT NULL,mid REAL NOT NULL,spread_bps REAL NOT NULL,PRIMARY KEY(symbol,quote_at))")
        for number, day in enumerate((date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23), date(2026, 12, 24), DAY, date(2026, 12, 29))):
            rows = [row for row in _walk(number, day, 610.0, .012, returns=False)[::4] if row[0] < clock[0]]
            db.executemany("INSERT INTO quote_samples VALUES('QQQ',?,?,?)", ((at.astimezone(UTC).isoformat(), mid, spread) for at, mid, spread in (rows[:60] if day.day == 23 else rows)))
    db.close()
    document = first_candidate()
    document["scope"] |= AMOUNT_PRESETS[0]
    app.candidate.write_text(json.dumps(document))
    stood = _bytes(directory)
    days = ask("app_strategy_days")["days"]
    require([(day["id"], day["short"], day["name"], day["seconds"]) for day in days] == [
        ("2026-12-29", "Today", "Today", 23400), ("2026-12-28", "Mon", "Monday, December 28", 23400), ("2026-12-24", "Thu", "Thursday, December 24", 12600),
        ("2026-12-22", "Tue", "Tuesday, December 22", 23400), ("2026-12-21", "Mon", "Monday, December 21", 23400)], f"The page offers {days}")
    require(12580 < days[0]["now"] <= 12607 and days[1]["now"] == 23400 and datetime.fromtimestamp(days[1]["opened"] / 1000, UTC) == OPENED, f"The times are {days}")
    for mode, names in ORDER.items():
        for number, name in enumerate(names):
            shown = card(name)
            for day in ("2026-12-28", "2026-12-29", EXAMPLE):
                answer = ask("app_strategy_look", name=name, day=day, mode=mode, positions=[shown["values"]], prices=True, ticket=number)
                (position,) = answer["positions"]
                marks, last = position["marks"], answer["day"]["now"]
                require(parse_strategy(position["profile"]) == strategy_profile(name) and position["past"]["line"] == past(strategy_profile(name))["line"], f"{name} is answered as {position['profile']}")
                require([mark["buys"] for mark in marks] == [i % 2 == 0 for i in range(len(marks))] and all(0 <= mark["at"] <= last and mark["why"] for mark in marks), f"{name} on {day}: {marks}")
                require(answer["prices"][0][0] == 0 and answer["prices"][-1][0] == last and len(answer["prices"]) <= 391 and len(json.dumps(answer)) < 60_000, f"{name} on {day} is drawn with {len(answer['prices'])} prices")
                require(mode == "f" or position["stops"] is None and not position["cost"], f"Practice has limits: {position['stops']}, {position['cost']}")
                for curve in position["curves"]:
                    require(curve["points"][-1][0] <= last and curve["name"] in {"Speed", "Speeding up"}, f"{name} draws {curve['name']}")
    many = ask("app_strategy_look", name="speed", day="2026-12-28", mode="paper", positions=[[30, step] for step in card("speed")["sliders"][1]["stops"]], ticket=9)
    counts = [len(position["marks"]) for position in many["positions"]]
    require(many["prices"] is None and len(counts) == 7 and counts[0] > counts[-1] and [row["values"][1] for row in many["positions"]] == card("speed")["sliders"][1]["stops"], f"The steps show {counts} moments")
    require(ask("app_strategy_look", name="speed", day=EXAMPLE, mode="f" if STRATEGIES["speed"].live else "paper", positions=[[30, .15]], ticket=1)["positions"], "A page that was loaded again gets no answer")
    whole = strategy_profile("multi_horizon_trend", trend_long_bars=60).as_dict()
    require(ask("app_strategy_look", name="multi_horizon_trend", day=EXAMPLE, mode="paper", positions=[[]], rule=whole, ticket=2)["positions"][0]["profile"] == whole, "Practice lost a setting without a slider")
    # Somebody moved on: the work on the older question ends at the next position.
    with patch("grande_alpha.interfaces.phone.time.sleep", lambda _seconds: setattr(app, "asked", 99)):
        require(ask("app_strategy_look", name="day", day=EXAMPLE, mode="f", positions=[[.15], [.2]], ticket=3) == {"dropped": True}, "An old question is worked on to its end")
    for name, rule in STRATEGIES.items():
        if not rule.live:
            refused(f"{rule.label} is for paper and comparison only", name=name, positions=[card(name)["values"]])
    refused("Look back: 31 to 120 minutes", positions=[[30, .3]])
    refused("no prices of this day", day="2026-12-23x")
    refused("no prices of this day", day="2026-12-25")
    refused("1 to 7 positions", positions=[[120, .3]] * 8)
    refused("1 to 7 positions", mode=["f"])
    form = ask("app_setup_read")
    require(form["order"] == {mode: list(names) for mode, names in ORDER.items()} and [row["few"] for row in form["strategies"]][1:] == [CHOICES[row["profile"]["name"]].few for row in form["strategies"][1:]], "The form has other cards")
    require(next(row for row in form["strategies"] if row["profile"]["name"] == "qqq_momentum")["values"] == [120, .3], "The sliders do not stand at the saved rule")
    require(_bytes(directory) == stood, "A question of the page changed a file")


async def _records(directory: Path, clock: list) -> None:
    """Today, with the rule that a session follows: what GRANDE really bought and sold, a fund of the night before it, and nothing of the rule."""
    desk = _Watched(directory / "records", clock, "11-04 15:40", night=False)
    control, desk.broker.lags = WorkerControlStore(desk.directory / "grande_alpha.db"), dict.fromkeys(desk.broker.prices, 0)
    document = first_candidate() | {"strategy": desk.profile.as_dict()}

    def shown(positions=((120, .3),), running=True, day="2026-11-05", value=1000.0) -> list[dict]:
        return look(desk.directory, "qqq_momentum", day, "f", [list(row) for row in positions], document=document, value=value, running=running)["positions"]

    try:
        control._db.execute("UPDATE worker_control SET account=?,candidate_path='' WHERE id=1", (ACCOUNT,))
        control._db.commit()
        for at, change in (("11-04 15:40", .006), ("11-05 11:00", .004), ("11-05 11:20", -.001), ("11-05 13:00", -.007)):
            desk.go(at)
            desk.lay(lambda moment, end=clock[0], change=change: 600 * (1 + change * max(0, 1 - (end - moment).total_seconds() / 3600)), at[:5] + " 09:30")
            await desk.check()
            desk.advance(seconds=5)
            await desk.check()  # What was filled is recorded.
        with closing(sqlite3.connect(desk.directory / "market_v1.db")) as copy:  # Its name in a session.
            desk.source.db.backup(copy)
        require(desk.orders == [("buy", "TQQQ"), ("sell", "TQQQ"), ("buy", "SQQQ")], f"The days for this check brought {desk.orders}")
        real, other = shown(((120, .3), (90, .3)))
        require(real["real"] and not other["real"] and [(mark["at"] < 0, mark["buys"], mark["fund"]) for mark in real["marks"]] == [
            (True, True, "TQQQ"), (False, False, "TQQQ"), (False, True, "SQQQ")], f"What was done is shown as {real['marks']}")
        orders = day_records.read_day(desk.directory)["orders"]
        opened = datetime(2026, 11, 5, 14, 30, tzinfo=UTC)
        require([mark["at"] for mark in real["marks"][1:]] == [round((datetime.fromisoformat(order["at"]) - opened).total_seconds()) for order in orders]
                and [mark["why"] for mark in real["marks"][1:]] == [f"${order['dollars']:,.2f}" for order in orders], f"Activity shows {orders}, the picture {real['marks']}")
        require(real["marks"][0]["why"].endswith(", held since Wednesday") and not real["night"] and not real["others"], f"What was held is told as {real['marks'][0]['why']}, {real['night']}")
        require(not shown(running=False)[0]["real"], "Without a session the picture says what GRANDE did")
        _store(desk.directory, _walk(3, date(2026, 11, 4), 600.0, .01, returns=False)[::12])
        require(not look(desk.directory, "qqq_momentum", "2026-11-04", "f", [[120, .3]], document=document, running=True)["positions"][0]["real"], "An older day is told as done")
        limits = {"max_order_usd": 50, "max_exposure_usd": 100, "max_daily_notional_usd": 400, "max_orders": 10}
        with closing(sqlite3.connect(desk.directory / "grande_alpha.db")) as db, db:
            record_order(db, ACCOUNT, "evening", "sell", .1, 20.0, "2026-11-05T23:00:00+00:00", symbol="SQQQ", night=True)
        clock[0] = datetime(2026, 11, 6, 0, 30, tzinfo=UTC)  # 7:30 PM: the evening still belongs to this trading day, but not to its picture.
        late = shown()[0]
        require(late["marks"] == real["marks"] and late["night"] == "1 sale at night" and [(mark["buys"], mark["why"]) for mark in late["others"]] == [(False, "$2.00")], f"After the evening the day shows {late}")
        clock[0] = datetime(2026, 11, 6, 3, 0, tzinfo=UTC)  # 10 PM: another trading day has begun, and nothing of its prices is there.
        require(not shown()[0]["real"], "After 8 PM New York the day before is still today")
        require([day["id"] for day in recorded_days(desk.directory, True)][:2] == ["2026-11-06", "2026-11-05"] and recorded_days(desk.directory)[0]["id"] == "2026-11-05", "A session of the evening has no Today")
        empty = look(desk.directory, "qqq_momentum", "2026-11-06", "f", [[120, .3]], document=document, running=True, prices=True)
        require(empty["prices"] == [] and empty["day"]["now"] == 0 and empty["positions"][0]["real"], f"A day without prices is told as {empty}")
        with closing(sqlite3.connect(desk.directory / "grande_alpha.db")) as db, db:
            # The last purchase took two orders, as in the list of the app.
            for number, (side, quantity, sent) in enumerate((("buy", 5, "02:00"), ("sell", 5, "03:00"), ("buy", 2.5, "04:00"), ("buy", 2.5, "04:09"))):
                record_order(db, ACCOUNT, f"night-{number}", side, quantity, 20.0, f"2026-11-06T{sent}:00+00:00", symbol="TQQQ", night=True)
        clock[0] = datetime(2026, 11, 6, 17, 0, tzinfo=UTC)
        waves = [600.0, 603.0, 597.0, 603.0]  # The rule turns twice after its first purchase.
        _store(desk.directory, [(datetime(2026, 11, 6, 14, 30, 2, tzinfo=UTC) + timedelta(seconds=20 * i), waves[min(3, i // 105)], 1.0) for i in range(420)])
        real = shown(day="2026-11-06")[0]
        require(real["night"] == "2 buys and 1 sale at night" and [(mark["at"], mark["why"]) for mark in real["marks"] if mark["fund"] == "TQQQ"] == [(-37800, "$100.00, held from the night")]
                and len(real["others"]) == 2, f"The night is told as {real}")
        # What the night has used is missing for the day. $300 of $400 are gone.
        document["scope"] |= limits
        for daily, value, told in ((400, 1000.0, "Limits may stop after 1 buy."), (400, None, ""), (300, 1000.0, "The night used up your limits."), (300, None, "The night used up your limits.")):
            document["scope"] |= {"max_daily_notional_usd": daily}
            found = shown(((120, .4),), day="2026-11-06", value=value)[0]
            require(found["limit"] == told and (found["stops"] is None) is not told, f"With ${daily} a day and an account of {value} the limits are told as {found['stops']}, {found['limit']}")
        # What the picture counts is what Activity counts: a purchase in three orders is one, and one after more than ten minutes is another.
        with closing(sqlite3.connect(desk.directory / "grande_alpha.db")) as db, db:
            for number, minute in enumerate((0, 1, 9, 20)):
                record_order(db, ACCOUNT, f"part-{number}", "buy", 1, 20.0, f"2026-11-06T15:{minute:02}:00+00:00", symbol="TQQQ")
        require([(mark["at"], mark["why"]) for mark in shown(day="2026-11-06")[0]["marks"] if mark["at"] > 0] == [(1800, "$60.00"), (3000, "$20.00")], f"One purchase is drawn as {shown(day='2026-11-06')[0]['marks']}")
    finally:
        control.close()
        desk.close()


def _refused_in_the_engine() -> None:
    """Whatever brings the setup: a rule for paper only cannot be saved for real money. The engine itself is asked in check_strategies."""
    for name, rule in STRATEGIES.items():
        for seconds in rule.intervals if not rule.live else ():
            rejected(lambda name=name, seconds=seconds: check_live_rule(strategy_profile(name, interval_seconds=seconds)))
    require(candidate_template()["strategy"] == DEFAULT_LIVE_STRATEGY.as_dict(), "The template has another rule")


async def check_preview(directory: Path) -> None:
    clock = [OPENED]
    with ExitStack() as stack:
        for module in ("data.live_data", "execution.day_records", "execution.mixed_engine", "execution.order_watch", "execution.session_runtime", "execution.strategy_look", "persistence.store"):
            stack.enter_context(patch(f"grande_alpha.{module}.utc_now", new=lambda: clock[0]))
        await _records(directory, clock)
        await _same_as_the_engine(directory, clock)
    clock = [OPENED]
    _steps()
    _limits()
    _made_up_day()
    _refused_in_the_engine()
    with patch("grande_alpha.execution.strategy_look.utc_now", new=lambda: clock[0]):
        _costs(directory, clock)
        _by_hand(directory)
        _damaged(directory, clock)
        _own_night(directory)
        _unsaved(directory)
        _before_saving(directory)
        _practice(directory)
        _requests(directory, clock)
    _same_moments()
