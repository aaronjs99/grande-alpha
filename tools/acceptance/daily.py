"""Daily strategy comparison and next-session decisions on synthetic history."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from grande_alpha.configuration.json_inputs import load_json

from .common import rejected, require


def daily_fixture(count: int, *, first: str = "2024-06-03"):
    """Synthetic daily bars with exact 3x ETFs; each session opens at the prior close."""
    import math
    from datetime import date

    from grande_alpha.domain.market_models import Bar
    from grande_alpha.research.daily_prices import next_session, session_time
    from grande_alpha.research.historical_models import ReplayFrame

    day, frames, closes = date.fromisoformat(first), [], {"QQQ": 400.0, "TQQQ": 60.0, "SQQQ": 40.0}
    for index in range(count):
        start, bars = session_time(day).astimezone(UTC), []
        move = .01 * math.sin(index / 9) + .004 * math.sin(index * 1.7)
        for symbol, leverage in (("QQQ", 1), ("TQQQ", 3), ("SQQQ", -3)):
            opened = closes[symbol]
            closes[symbol] = closed = opened * (1 + leverage * move)
            bars.append(Bar(symbol, start, opened, max(opened, closed) * 1.001, min(opened, closed) * .999, closed, 1, 1000))
        frames.append(ReplayFrame(start, *bars))
        day = next_session(day)
    return frames


def save_history(path: Path, frames, downloaded: datetime, interval: str = "1d") -> Path:
    from grande_alpha.research.historical import dataset_hash
    from grande_alpha.research.historical_models import HistoricalBundle
    from grande_alpha.research.historical_storage import save_bundle

    save_bundle(HistoricalBundle("Synthetic fixture", downloaded, list(frames), interval, dataset_hash(frames)), path)
    return path


def run_cli(directory: Path, *arguments: str) -> tuple[int, str]:
    import contextlib
    import io

    from grande_alpha.cli import main as cli_main

    output = io.StringIO()
    with patch("grande_alpha.configuration.config.data_dir", return_value=directory), \
         contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        code = cli_main(list(arguments))
    return code, output.getvalue()


def check_daily_research(directory: Path) -> None:
    from dataclasses import replace
    from datetime import timedelta

    import httpx
    import numpy as np

    from grande_alpha.research.daily_prices import DailyHistory, download_daily, load_daily, session_time
    from grande_alpha.research.daily_regime import (
        _features,
        _performance,
        barrier_outcomes,
        compare_daily,
        daily_state,
    )
    from grande_alpha.research.historical_source import HistoricalDataProvider

    frames = daily_fixture(320)
    last = frames[-1].start.date()
    evening, midday = session_time(last, closing=True) + timedelta(hours=2), session_time(last) + timedelta(hours=2)
    requests = []

    def yahoo(request: httpx.Request) -> httpx.Response:
        symbol = request.url.path.rsplit("/", 1)[-1]
        requests.append(symbol)
        bars = [getattr(frame, symbol.lower()) for frame in frames]
        # Like the provider, stamp the live bar at its last trade, which differs by symbol.
        stamps = [int(bar.start.timestamp()) for bar in bars[:-1]] + [int(midday.timestamp()) + len(requests)]
        quote = {name: [getattr(bar, name) for bar in bars] for name in ("open", "high", "low", "close", "volume")}
        return httpx.Response(200, json={"chart": {"error": None, "result": [
            {"timestamp": stamps, "indicators": {"quote": [quote]}}]}})

    def download(output, handler=yahoo, now=midday):
        return asyncio.run(download_daily(output, directory / "daily", now=lambda: now,
                                          transport=httpx.MockTransport(handler)))

    with patch("grande_alpha.research.daily_prices.download_daily", side_effect=AssertionError("Unconsented request")):
        code, text = run_cli(directory, "research", "daily", "download", "--allow-market-data")
    require(code == 2 and "--acknowledge-community-data" in text, "Daily download did not require both consents")
    path, _ = download(None)
    require(requests == ["QQQ", "TQQQ", "SQQQ"], "Daily download made unexpected requests")
    require(load_daily(path, now=midday).days[-1] == frames[-2].start.date(), "A live bar entered the daily download")
    rejected(lambda: download(path), (FileExistsError,))
    require(download(directory / "evening.json", now=evening)[1].days[-1] == last,
            "Differing live timestamps lost the newest completed session")
    rejected(lambda: download(directory / "refused.json", lambda _request: httpx.Response(429)))
    require(not (directory / "refused.json").exists() and len(requests) == 6, "A refused download saved or re-requested data")
    with (patch("grande_alpha.research.historical_source.utc_now", lambda: evening),
          patch("grande_alpha.research.historical_source.httpx.AsyncClient",
                lambda real=httpx.AsyncClient, **options: real(transport=httpx.MockTransport(yahoo), **options))):
        replay = asyncio.run(HistoricalDataProvider().fetch(600, "1d", use_cache=False))
    require([frame.start for frame in replay.frames] == [frame.start for frame in frames],
            "Differing live timestamps cost a daily replay its newest session")
    closing, count = session_time(last, closing=True), len(requests)
    with (patch("grande_alpha.research.historical_source.utc_now", lambda: moment[0]),
          patch("grande_alpha.research.historical_source.data_dir", lambda: directory),
          patch("grande_alpha.research.historical_source.httpx.AsyncClient",
                lambda real=httpx.AsyncClient, **options: real(transport=httpx.MockTransport(yahoo), **options))):
        for minutes, downloads in ((5, 1), (10, 1), (30, 2), (40, 2)):  # Final bars replace a file saved too early, once.
            moment = [closing + timedelta(minutes=minutes)]
            asyncio.run(HistoricalDataProvider().fetch(600, "1d"))
            require(len(requests) == count + 3 * downloads, "A daily replay kept a file without its last session, or never reused one")

    whole = load_daily(save_history(directory / "whole.json", frames, evening), now=evening)
    partial = load_daily(save_history(directory / "partial.json", frames, midday), now=evening + timedelta(days=9))
    require(len(whole.days) == 320 and partial.days == whole.days[:-1] and partial.dropped_session == last,
            "A bar saved mid-session was later treated as final")

    def supply(rows, saved=evening) -> Path:
        """Write newest-first user rows, plus one unrelated symbol, last modified at ``saved``."""
        fields, target = ("open", "high", "low", "close"), directory / "supplied.csv"
        lines = [",".join((row.start.date().isoformat(), bar.symbol, *(repr(getattr(bar, name)) for name in fields)))
                 for row in reversed(rows) for bar in (row.qqq, row.tqqq, row.sqqq) if bar is not None]
        target.write_text("\n".join((",".join(("date", "symbol", *fields)), "2024-06-03,AAPL,1,1,1,1", *lines)), encoding="utf-8")
        os.utime(target, (saved.timestamp(), saved.timestamp()))
        return target

    supplied = load_daily(supply(frames), now=evening)
    require((supplied.days, supplied.prices) == (whole.days, whole.prices) and supplied.source_kind == "user_supplied"
            and supplied.source == "User-supplied CSV: supplied.csv", "A user price CSV changed the prices or hid its source")
    require(load_daily(supply(frames, midday), now=evening + timedelta(days=9)).dropped_session == last,
            "A CSV row saved mid-session was later treated as final")

    def broken(reason, change=lambda rows: rows, *, csv_reason: str | None = "", interval="1d", downloaded=evening):
        rows = change(list(frames))
        files = [(save_history(directory / "broken.json", rows, downloaded, interval), reason)]
        if csv_reason is not None:
            files.append((supply(rows, downloaded), csv_reason or reason))
        for target, expected in files:
            try:
                load_daily(target, now=evening)
            except ValueError as error:
                require(expected in str(error), f"Daily history was rejected for another reason: {error}")
            else:
                raise AssertionError(f"Daily history was accepted: {target.suffix} {reason}")

    def reprice(index, **values):
        def change(rows):
            rows[index] = replace(rows[index], tqqq=replace(rows[index].tqqq, **values))
            return rows
        return change

    def split(rows):
        return rows[:200] + [replace(row, tqqq=replace(row.tqqq, **{
            name: getattr(row.tqqq, name) / 2 for name in ("open", "high", "low", "close")})) for row in rows[200:]]

    broken("possible unadjusted split", split)
    broken("nonpositive price", reprice(100, close=-1.0), csv_reason="finite and positive")
    broken("outside its high-low range", reprice(100, high=1.0))
    broken("duplicated or out of order", lambda rows: rows[:100] + rows[99:], csv_reason="duplicate QQQ row")
    broken("duplicated or out of order", lambda rows: [*rows[:100], rows[101], rows[100], *rows[102:]], csv_reason=None)
    broken("1 trading sessions are missing", lambda rows: rows[:100] + rows[101:])
    broken("at least 252", lambda rows: rows[:251])
    broken("needs 1d bars", interval="1m", csv_reason=None)
    broken("later than its download time", downloaded=evening - timedelta(days=9))
    broken("in the future", downloaded=evening + timedelta(days=9), csv_reason=None)
    for index in (0, 100, -1):
        rows = list(frames)
        rows[index] = replace(rows[index], sqqq=None)
        rejected(lambda rows=rows: load_daily(supply(rows), now=evening), (ValueError,))
    text = (directory / "whole.json").read_text(encoding="utf-8")
    close = f'"close":{frames[100].tqqq.close!r}'
    require(close in text, "Nonfinite fixture did not find its price")
    (directory / "nan.json").write_text(text.replace(close, '"close":NaN', 1), encoding="utf-8")
    rejected(lambda: load_daily(directory / "nan.json", now=evening), (ValueError,))

    def cut(count: int, scale: float = 1) -> DailyHistory:
        """Keep every session but rescale prices after ``count``."""
        return replace(whole, prices={name: {field: tuple(value * (scale if index >= count else 1)
                       for index, value in enumerate(values)) for field, values in fields.items()}
                       for name, fields in whole.prices.items()})

    before, after = _features(whole), _features(cut(200, 1.5))
    require(all(np.array_equal(before[name][:200], after[name][:200], equal_nan=True) for name in before)
            and not np.array_equal(before["mean20"], after["mean20"], equal_nan=True), "Daily state used future prices")
    short = replace(whole, days=whole.days[:30], prices={name: {field: values[:30] for field, values in fields.items()}
                                                         for name, fields in whole.prices.items()})
    require(daily_state(short, now=evening)["trend"] is None, "Missing history became a trend")
    require(daily_state(partial, now=evening)["completed_sessions_since"] == 1, "Stale daily state looked current")

    def near(actual: float, expected: float) -> bool:
        return abs(actual - expected) < 1e-9

    result = _performance(np.array([1.0, 1.0, 0.0]), np.array([.10, -.10, .50]), 5)
    require(near((1 + result["annual_return_pct"] / 100) ** (3 / 252), 1.1 * .9 * .9995 ** 2), "Daily costs were miscounted")
    require(near(_performance(np.ones(2), np.array([-.3, .1]), 0)["max_drawdown_pct"], 30), "First-day loss was not a drawdown")
    report = compare_daily(whole)
    rules = {row["rule"]: row for row in report["rules"]}
    opens = whole.prices["TQQQ"]["open"]
    require(near((1 + rules["hold_tqqq"]["annual_return_pct"] / 100) ** (269 / 252), opens[319] / opens[50] * .9995),
            "Daily rules did not trade at the open after the decision")
    require(rules["cash"]["annual_return_pct"] == 0 and len(report["timing_tests"]) == 4, "Daily baselines regressed")
    rising = replace(whole, prices={**whole.prices, "QQQ": {name: tuple(100 + index for index in range(320))
                                                           for name in ("open", "high", "low", "close")}})
    always = next(row for row in compare_daily(rising)["timing_tests"] if row["rule"] == "tqqq_trend")
    require(always["adjusted_p_value"] == 1 and not always["passed_screen"], "Always holding looked like timing skill")
    # Independent returns have no timing effect: about 5% of files may show one, neither far more nor none.
    generator, found = np.random.default_rng(3), 0
    for _ in range(200):
        moves, prices = generator.normal(.0005, .013, 252), {}
        for name, leverage in (("QQQ", 1), ("TQQQ", 3), ("SQQQ", -3)):
            closes = np.cumprod(1 + leverage * moves)
            prices[name] = {"open": np.r_[1, closes[:-1]], "high": closes, "low": closes, "close": closes}
        random = compare_daily(replace(whole, days=whole.days[:252], prices=prices))
        shifts, lowest = random["assumptions"]["timing_shifts"], min(row["adjusted_p_value"] for row in random["timing_tests"])
        require(shifts == 141 and lowest >= 4 / shifts, "The timing test claimed more shifts than the history has")
        found += lowest < .05
    require(3 <= found <= 16, f"Random prices showed timing skill in {found} of 200 files")
    require(report["recommendation"] == "cash" and report["live_approved"] is False, "Daily research claimed live approval")

    flat = {name: [100.0] * 54 for name in ("open", "high", "low", "close")}
    flat["high"][50] = flat["high"][52] = 106.0
    flat["low"][51] = flat["low"][52] = 94.0
    hand = replace(whole, days=whole.days[:54], prices={name: {field: tuple(values) for field, values in flat.items()}
                                                       for name in whole.prices})
    base = barrier_outcomes(hand, horizon=1)["rows"][0]
    require((base["decisions"], base["up_pct"], base["down_pct"], base["neither_pct"]) == (4, 25, 50, 25),
            "Barrier outcomes misread up, down, both or neither")
    base = barrier_outcomes(hand, horizon=2)["rows"][0]
    require(base["decisions"] == 3 and near(base["up_pct"], 100 / 3) and near(base["down_pct"], 200 / 3),
            "Barrier outcomes ignored the first touch or an incomplete tail")

    saved = directory / "report.json"
    arguments = ("research", "daily", "compare", "--dataset", str(directory / "whole.json"), "--output", str(saved))
    code, text = run_cli(directory, *arguments)
    require(code == 0 and "Not approved for live trading" in text, "Daily comparison command failed")
    require(load_json(saved, max_bytes=65_536)["live_approved"] is False, "Saved daily report regressed")
    require(run_cli(directory, *arguments)[0] == 2, "Daily report overwrote an existing file")
    require(run_cli(directory, "research", "daily", "state", "--dataset", str(directory / "whole.json"))[0] == 0,
            "Daily state command failed")
    for command in ("state", "compare"):
        code, text = run_cli(directory, "research", "daily", command, "--dataset", str(supply(frames)))
        require(code == 0 and "Source: User-supplied CSV" in text, f"Daily {command} refused a user price CSV")


def check_decisions(directory: Path) -> None:
    import sqlite3
    from dataclasses import asdict, replace
    from datetime import date, timedelta

    from grande_alpha.domain.policy import EASTERN
    from grande_alpha.research.daily_prices import load_price_csv, load_session_prices
    from grande_alpha.research.decision_outcomes import DecisionStore, first_session_after, nth_session
    from grande_alpha.strategy.mixed_portfolio import AllocationPolicy

    def eastern(*parts: int) -> datetime:
        return datetime(*parts, tzinfo=EASTERN)

    for moment, expected in ((eastern(2026, 11, 25, 9, 29), "2026-11-25"), (eastern(2026, 11, 25, 9, 30), "2026-11-27"),
                             (eastern(2026, 11, 27, 20), "2026-11-30"), (eastern(2026, 12, 24, 14), "2026-12-28")):
        require(first_session_after(moment).isoformat() == expected, "Decision was anchored to the wrong session")
    first = date(2026, 11, 25)
    days = [nth_session(first, count) for count in range(1, 11)]
    require(days[2] == date(2026, 11, 30), "Holding sessions ignored the holiday calendar")
    code, text = run_cli(directory / "absent", "research", "decisions", "report")
    require(code == 0 and "No decisions" in text and not (directory / "absent").exists(), "Reading no decisions created files")

    clock = [eastern(2026, 11, 25, 8)]
    store = DecisionStore(directory / "decisions.db", now=lambda: clock[0])
    try:
        for arguments in (("AAPL,MSFT", "long"), ("AAPL", "short")):
            rejected(lambda values=arguments: store.record(*values))
        rejected(lambda: store.record("TQQQ", "long", cost_bps=float("nan")))
        rejected(lambda: store.record("TQQQ", "long", confidence=float("nan")))
        store.record("TQQQ", "long")
        store.record("TQQQ", "avoid")
        prices = {"TQQQ": {day: (100.0 + index, 101.0 + index) for index, day in enumerate(days)},
                  "QQQ": {day: (100.0, 100.0) for day in days}}
        clock[0] = eastern(2026, 11, 25, 12)
        require(store.score(prices, "a")["scored"] == 0, "A decision was scored before its session closed")
        clock[0] = eastern(2026, 11, 30, 17)
        require(store.score(prices, "a")["scored"] == 4, "Finished decisions were not scored")
        halved = {symbol: {day: (opened / 2, closed / 2) for day, (opened, closed) in rows.items()}
                  for symbol, rows in prices.items()}
        again = store.score(halved, "b")
        require(again["already_scored"] == 4 and not again["conflicts"], "A new price basis looked like a revision")
        revised = {**prices, "TQQQ": {**prices["TQQQ"], days[0]: (90.0, 101.0)}}
        require(len(store.score(revised, "c")["conflicts"]) == 4, "A revised price was not reported")
        clock[0] = eastern(2026, 12, 2, 17)
        gap = {**prices, "TQQQ": {day: row for day, row in prices["TQQQ"].items() if day not in (days[0], days[4])}}
        result = store.score(gap, "d")
        require(result["scored"] == 0 and len(result["missing"]) == 2 and result["already_scored"] == 4,
                "A missing session was replaced or an existing score was forgotten")
        report = store.report()
        rows = {(row["stance"], row["horizon_sessions"]): row for row in report["rows"]}
        require(abs(rows["long", 3]["mean_vs_cash_bps"] - 280) < 1e-6 and abs(rows["avoid", 3]["mean_vs_cash_bps"] + 280) < 1e-6,
                "Decision scores ignored entry, cost or direction")
        require(report["finished_without_score"] == 2 and report["authority_granted"] is False
                and report["live_approved"] is False and not any(row["minimum_sample_met"] for row in report["rows"]),
                "Decision report hid missing scores or overstated its evidence")
        require(any("Avoid" in item and "cost" in item for item in report["limitations"]),
                "Decision report did not say that avoid rows are credited with the cost")
        for statement in ("UPDATE decisions SET stance='avoid'", "DELETE FROM decision_scores",
                          "INSERT OR REPLACE INTO decision_scores SELECT * FROM decision_scores"):
            rejected(lambda sql=statement: store.db.execute(sql), (sqlite3.IntegrityError,))
    finally:
        store.close()

    source = directory / "prices.csv"

    def price_file(*lines: str, header: str = "date,symbol,open,close") -> Path:
        source.write_text("\n".join((header, *lines)), encoding="utf-8")
        written = eastern(2026, 11, 27, 11).timestamp()
        os.utime(source, (written, written))
        return source

    loaded, _, unfinished = load_price_csv(price_file("2026-11-27,aapl,1,2", "2026-11-25,aapl,1,2"), now=clock[0])
    require(list(loaded["AAPL"]) == [first] and unfinished == 1, "An unfinished CSV session was accepted")
    for lines in (("2026-11-25,AAPL,nan,2",), ("2026-11-25,AAPL,-1,2",), ("2026-11-25,AAPL,1",), ("2026-11-26,AAPL,1,2",),
                  ("2026-11-25,AAPL,1,2", "2026-11-25,aapl,1,2")):
        rejected(lambda rows=lines: load_price_csv(price_file(*rows), now=clock[0]), (ValueError,))
    history = daily_fixture(5)
    evening = history[-1].start + timedelta(hours=9)
    loaded, _ = load_session_prices(save_history(directory / "five.json", history, evening), now=evening)
    require(loaded["TQQQ"][history[2].start.date()] == (history[2].tqqq.open, history[2].tqqq.close),
            "Saved history did not supply decision prices")
    minutes = [replace(frame, start=start, **{name: replace(getattr(frame, name), start=start) for name in ("qqq", "tqqq", "sqqq")})
               for frame in history for start in (frame.start, frame.start + timedelta(minutes=389))][:-1]
    loaded, _ = load_session_prices(save_history(directory / "minutes.json", minutes, evening, "1m"), now=evening)
    require(len(loaded["TQQQ"]) == 4 and history[4].start.date() not in loaded["TQQQ"],
            "A session without its closing bar supplied a decision price")
    hourly = [replace(frame, start=start, **{name: replace(getattr(frame, name), start=start) for name in ("qqq", "tqqq", "sqqq")})
              for frame in history for start in (frame.start + timedelta(hours=hour) for hour in range(7))]
    loaded, _ = load_session_prices(save_history(directory / "hours.json", hourly, evening, "60m"), now=evening)
    require(len(loaded["TQQQ"]) == 5, "Hourly prices, whose last bar is shorter, supplied no decision price")

    require(run_cli(directory, "research", "decisions", "record", "--symbol", "tqqq", "--stance", "long")[0] == 0,
            "Recording a decision failed")
    code, text = run_cli(directory, "research", "decisions", "list", "--json")
    require(code == 0 and json.loads(text)[0]["symbol"] == "TQQQ", "Recorded decision was not listed")
    stamp = datetime.now(UTC).isoformat()
    request = {
        "capital_usd": 1000, "policy": asdict(AllocationPolicy()), "stock_risk": [], "holdings": [],
        "earnings": {"schema_version": 1, "as_of": stamp, "events": [],
                     "thresholds": {"min_surprise_bps": 1, "min_momentum_bps": 1, "max_spread_bps": 20,
                                    "max_event_age_days": 5, "max_quote_age_seconds": 30}},
        "market": {"observed_at": stamp, "available_at": stamp,
                   "regime": "bull", "confidence": 1, "daily_volatility": .01, "spread_bps": 1},
    }
    target = directory / "plan.json"
    target.write_text(json.dumps(request), encoding="utf-8")
    code, text = run_cli(directory, "research", "decisions", "record-plan", "--input", str(target), "--json")
    require(code == 0 and [(row["symbol"], row["source"]) for row in json.loads(text)["recorded"]] == [("TQQQ", "mixed-plan")],
            "A fresh plan target was not recorded")
    old = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    target.write_text(json.dumps(request).replace(stamp, old), encoding="utf-8")
    code, text = run_cli(directory, "research", "decisions", "record-plan", "--input", str(target))
    require(code == 2 and "within 120 seconds" in text, "An old plan was recorded as a current decision")
