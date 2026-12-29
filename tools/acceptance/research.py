"""Downloaded history, replay, earnings and paper-agent timing."""

from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from .common import rejected, require


@patch("grande_alpha.research.alpaca_history.utc_now", new=lambda: datetime(2026, 11, 4, tzinfo=UTC))
async def check_history(directory: Path) -> None:
    import httpx

    from grande_alpha.application.gate_guidance import gate_detail
    from grande_alpha.research.alpaca_history import AlpacaHistoricalDataProvider

    calls = []
    stamps = [f"2026-11-02T14:{30 + index:02d}:00Z" for index in range(30)]
    rows = [{"t": stamp, "o": 100, "h": 101, "l": 99, "c": 100, "v": 500, "n": 10} for stamp in stamps]

    def response(request):
        calls.append(request)
        require(request.url.host == "data.alpaca.markets", "History sent credentials to another host")
        require(request.url.params["adjustment"] == "split", "History would show a stock split as a price move")
        require(request.url.params["feed"] == "sip" and request.url.params["limit"] == "2000",
                "History did not request bounded consolidated data")
        require(request.headers["APCA-API-KEY-ID"] == "fixture", "History credentials were not supplied")
        if "page_token" not in request.url.params:
            return httpx.Response(200, json={"bars": {"QQQ": rows}, "next_page_token": "second"})
        return httpx.Response(200, json={"bars": {"TQQQ": rows, "SQQQ": rows}, "next_page_token": None})

    provider = AlpacaHistoricalDataProvider(credentials=("fixture", "PRIVATE_SECRET"), cache_dir=directory,
                                          transport=httpx.MockTransport(response))
    bundle = await provider.fetch(60, "1m")
    require(len(calls) == 2 and len(bundle.frames) == 30, "History lost symbols across pagination")
    require(bundle.provenance.provider == "Alpaca" and not bundle.provenance.evidence_eligible,
            "History invented data rights or source identity")
    advice = gate_detail({"name": "Historical source", "observed": "kind=community_unattested"})
    require("--manifest PATH" in advice and "--source remote" not in advice,
            "Evidence guidance recommended a download that can never count as evidence")
    require("PRIVATE_SECRET" not in provider.cache_path.read_text(), "History cache contains credentials")
    cached = await provider.fetch(60, "1m")
    require(cached.dataset_hash == bundle.dataset_hash and len(calls) == 2, "Saved history was downloaded again")
    original = provider.cache_path.read_bytes()

    def denied(_request):
        return httpx.Response(403, text="PRIVATE_SECRET provider account details")

    failed = AlpacaHistoricalDataProvider(credentials=("fixture", "PRIVATE_SECRET"), cache_dir=directory,
                                        transport=httpx.MockTransport(denied))
    try:
        await failed.fetch(60, "1m", use_cache=False)
    except RuntimeError as error:
        require("PRIVATE_SECRET" not in str(error) and "403" in str(error), "History exposed a provider error")
    else:
        raise AssertionError("Denied history download was accepted")
    require(provider.cache_path.read_bytes() == original, "Failed refresh changed saved history")

    def repeated(_request):
        return httpx.Response(200, json={"bars": {}, "next_page_token": "stuck"})

    failed = AlpacaHistoricalDataProvider(credentials=("fixture", "PRIVATE_SECRET"), cache_dir=directory,
                                        transport=httpx.MockTransport(repeated))
    try:
        await failed.fetch(60, "1m", use_cache=False)
    except RuntimeError:
        pass
    else:
        raise AssertionError("History accepted a looping pagination token")
    require(provider.cache_path.read_bytes() == original, "Incomplete download changed saved history")
    from grande_alpha.research.historical_storage import save_bundle

    with patch("grande_alpha.research.historical_storage.os.replace", side_effect=OSError("Fixture disk failure")):
        rejected(lambda: save_bundle(bundle, provider.cache_path), (OSError,))
    require(provider.cache_path.read_bytes() == original, "Interrupted history save destroyed the previous cache")
    from threading import Event

    cancelled = Event()
    with patch("grande_alpha.research.historical_storage.os.fsync", side_effect=lambda _fd: cancelled.set()):
        rejected(lambda: save_bundle(bundle, provider.cache_path, cancelled=cancelled), (InterruptedError,))
    require(provider.cache_path.read_bytes() == original, "Cancelled history save published a new cache")
    from grande_alpha.interfaces.cli.research_commands import _bundle_from_args

    config = SimpleNamespace(lookback_days=60, market_hours="regular_hours")
    args = SimpleNamespace(source="alpaca", interval="1m", allow_market_data=False)
    try:
        await _bundle_from_args(args, config)
    except RuntimeError:
        pass
    else:
        raise AssertionError("CLI history ignored missing per-download permission")
    args.allow_market_data = True
    with patch("grande_alpha.research.alpaca_history.AlpacaHistoricalDataProvider", return_value=provider):
        require((await _bundle_from_args(args, config)).dataset_hash == bundle.dataset_hash,
                "CLI Alpaca source did not return the selected history")
    remote = SimpleNamespace(source="remote", interval="5m", allow_market_data=False, acknowledge_community_data=True)
    fetched = []

    async def fetch(_provider, *_args, **_options):
        fetched.append(True)
        return bundle

    with patch("grande_alpha.interfaces.cli.research_commands.HistoricalDataProvider.fetch", new=fetch):
        for allowed, acknowledged in ((False, True), (True, False)):
            remote.allow_market_data, remote.acknowledge_community_data = allowed, acknowledged
            try:
                await _bundle_from_args(remote, config)
            except RuntimeError as error:
                require(("--acknowledge-community-data" if allowed else "--allow-market-data") in str(error),
                        "Community history refusal did not name the missing option")
            else:
                raise AssertionError("Community history ignored a missing permission")
        require(not fetched, "Refused community history was requested")
        remote.acknowledge_community_data = True
        require(await _bundle_from_args(remote, config) is bundle and fetched == [True],
                "Community history stayed unreachable with both options")


async def _paper_cadence(quote_seconds: int, slow_after: int = 0) -> list[str]:
    """Run the real paper cycle on 5s polls and return the sides that filled."""
    from dataclasses import replace
    from datetime import timedelta

    from grande_alpha.domain.market_models import Quote
    from grande_alpha.research.agent_models import AgentDecision, AgentSettings, AssetClass, Instrument
    from grande_alpha.research.agent_runtime import AgentRuntime
    from grande_alpha.research.paper.ledger import PaperLedger
    from grande_alpha.strategy.paper import limit_entries

    start = datetime(2026, 1, 6, 16, tzinfo=UTC)
    clock = [start]

    async def quotes(symbols):
        elapsed = int((clock[0] - start).total_seconds())
        step = quote_seconds if elapsed >= slow_after else 5
        seconds = elapsed // step * step
        at = start + timedelta(seconds=seconds)
        # Rise long enough to enter, then fall through the 1% stop.
        price = 100 + seconds * 0.008 if seconds <= 200 else 101.6 - (seconds - 200) * 0.03
        return {symbol: Quote(symbol, price, price * 1.0001, price, at, at, at) for symbol in symbols}

    async def empty(*_args):
        return {}

    ledger = PaperLedger()
    runtime = AgentRuntime(equity_quotes=quotes, crypto_pairs=empty, crypto_quotes=empty,
                           connected=lambda: True, log=lambda *_a, **_k: None,
                           clock=lambda: clock[0], paper=ledger)
    adaptive = AgentSettings(equity_symbols=("ABC",))
    rejected(lambda: runtime.start_paper(adaptive, "broker_quotes", 1000, 401))  # Above the exposure limit it would never buy.
    runtime.start_paper(adaptive, "broker_quotes", "17.15", "6.86")  # Exactly 40 %, the most that one entry may use.
    runtime._task.cancel()
    await asyncio.gather(runtime._task, return_exceptions=True)
    runtime.snapshot = replace(runtime.snapshot, running=True)
    buys = [AgentDecision(Instrument(AssetClass.EQUITY, symbol), None, "buy", "", "") for symbol in ("TQQQ", "A", "SQQQ", "B", "C", "D")]
    taken = limit_entries(buys, {"positions": {}, "pending": {}, "trade_cash": 10, "initial_cash": 1000, "max_drawdown_pct": 0})
    require("".join(item.action[0] for item in taken) == "bbhbbh", f"Paper holds too much at once: {taken}")
    for _ in range(100):
        await runtime.cycle()
        clock[0] += timedelta(seconds=5)
    sides = [fill["side"] for fill in runtime.paper_context()["fills"]]
    ledger.close()
    return sides


async def _check_paper_ai(directory: Path) -> None:
    """Both markets get the one local model in turn, whole requests fit its client, and a missing model is named."""
    from dataclasses import replace
    from datetime import timedelta

    import httpx

    from grande_alpha.domain.market_models import Quote
    from grande_alpha.execution.process_lock import ProcessLock
    from grande_alpha.research.agent_analyst import OllamaAnalyst
    from grande_alpha.research.agent_models import AgentSettings, AssetClass, Instrument
    from grande_alpha.research.agent_runtime import AgentRuntime
    from grande_alpha.research.agent_sources import ResearchSources
    from grande_alpha.research.desk_snapshot import desk_snapshot
    from grande_alpha.research.local_ollama import LocalOllamaClient

    clock, asked, models = [datetime(2026, 1, 6, 16, tzinfo=UTC)], [], [{"name": "fixture:latest", "size": 2**30}]

    async def ollama(request):
        await asyncio.sleep(0)
        if not request.url.path.endswith("/chat"):
            return httpx.Response(200, json={"models": models, "capabilities": ["completion"]})
        keys = list(json.loads(request.content)["format"]["properties"]["decisions"]["properties"])
        asked.append(keys[0].split(":")[0])
        answer = {"decisions": {key: {"action": "hold", "reason": "Fixture", "source_ids": []} for key in keys}}
        return httpx.Response(200, json={"done": True, "message": {"content": json.dumps(answer)}})

    async def quotes(symbols):
        return {symbol: Quote(symbol, 100 / 3, 100.01 / 3, 100 / 3, clock[0], clock[0], clock[0]) for symbol in symbols}

    async def pairs():
        return [Instrument(AssetClass.CRYPTO, f"FIXTURE{number}-USD") for number in range(20)]

    async def no_feeds(*_args, **_kwargs):
        pass

    sources = ResearchSources(clock=lambda: clock[0])
    sources.refresh = no_feeds
    client = LocalOllamaClient(lock_path=directory / "ai.lock", memory_available=lambda: 2**36, client_factory=lambda **options:
                               httpx.AsyncClient(transport=httpx.MockTransport(ollama), **options))
    runtime = AgentRuntime(equity_quotes=quotes, crypto_pairs=pairs, crypto_quotes=lambda items: quotes([item.symbol for item in items]),
                           connected=lambda: True, log=lambda *_a, **_k: None, clock=lambda: clock[0],
                           analyst=OllamaAnalyst(client=client), sources=sources)
    runtime.start_paper(AgentSettings(news_enabled=True, local_ai_enabled=True, local_ai_model="fixture",
                                      research_brief="x" * 2000, crypto_brief="x" * 2000), "broker_quotes")
    runtime._task.cancel()
    await asyncio.gather(runtime._task, return_exceptions=True)
    runtime.snapshot = replace(runtime.snapshot, running=True)
    chat = ProcessLock(directory / "ai.lock")
    for poll in range(50):
        if poll == 24:
            require(chat.acquire(), "A finished AI request kept the model")
        if poll == 26:
            chat.release()
        if poll == 36:
            models.clear()
        await runtime.cycle()
        await asyncio.gather(*runtime._background_tasks)
        require(not models or "unavailable" not in runtime.snapshot.analyst, "A chat question made the desk call local AI unavailable")
        clock[0] += timedelta(seconds=5)
    require(asked == ["equity", "crypto"] * 2, f"A market got no AI context: {asked}")
    require("not installed" in desk_snapshot(runtime.snapshot)["team_status"]["VELA"], "The desk hid why local AI does not work")
    await runtime.close()


def _check_paper_intents() -> None:
    from datetime import timedelta

    from grande_alpha.domain.market_models import Quote
    from grande_alpha.research.agent_models import AgentDecision, AssetClass, Instrument
    from grande_alpha.research.paper.ledger import PaperLedger

    start = datetime(2026, 1, 6, 16, tzinfo=UTC)
    instrument = Instrument(AssetClass.EQUITY, "ABC")
    ledger = PaperLedger()
    ledger.start("broker_quotes", 1000, 100)

    def observe(seconds: int, action: str, status: str = "Data checks passed") -> None:
        at = start + timedelta(seconds=seconds)
        ledger.consume([AgentDecision(instrument, Quote("ABC", 100, 100.01, 100, at, at, at), action, "", status)], at, 15)

    observe(0, "buy")
    observe(5, "hold", "Blocked")
    observe(10, "hold")
    require(ledger.state["fill_count"] == 0, "An unusable quote did not cancel a pending paper buy")
    observe(15, "buy")
    observe(20, "exit")
    observe(25, "hold", "Blocked")
    observe(30, "hold", "Warming up")
    require([fill["side"] for fill in ledger.state["fills"]] == ["buy", "sell"],
            "An unusable quote cancelled a pending paper exit")
    observe(35, "buy")
    observe(40, "exit")
    observe(45, "hold", "Blocked")
    observe(700, "hold")
    require(ledger.state["fill_count"] == 3 and not ledger.state["pending"], "An expired paper exit filled or stayed pending")
    for seconds in range(705, 4300, 5):
        observe(seconds, "hold")
    times = [(datetime.fromisoformat(point["at"]) - start).total_seconds() for point in ledger.state["equity_history"]]
    recent = [when for when in times if when >= 3000]
    require(len(times) == 160 and times[0] == 0 and times[-1] == 4295 and 80 <= len(recent) <= 140
            and max(later - earlier for earlier, later in zip(recent, recent[1:], strict=False)) <= 60,
            f"The paper chart does not cover the whole session, or not its newest part closely: {times}")
    ledger.close()


async def _check_earnings(directory: Path) -> None:
    import hashlib
    import io
    import logging
    from datetime import timedelta

    import httpx

    from grande_alpha.cli import main as cli
    from grande_alpha.data.earnings_feed import AlphaVantageEarningsClient, EarningsObservationStore

    key, real_client, captured = "PRIVATEKEY123", httpx.AsyncClient, io.StringIO()
    handler = logging.StreamHandler(captured)
    root, level = logging.getLogger(), logging.getLogger().level
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    def unreachable(request):
        raise httpx.ConnectError(f"No route to {request.url}", request=request)

    try:
        for reply in (lambda _request: httpx.Response(503),
                      unreachable,
                      lambda _request: httpx.Response(200, json={"quarterlyEarnings": []})):
            def client(reply=reply, **options):
                return real_client(transport=httpx.MockTransport(reply), **options)

            with patch("grande_alpha.data.earnings_feed.httpx.AsyncClient", client):
                try:
                    await AlphaVantageEarningsClient(key).fetch("AAPL", "EARNINGS")
                except (RuntimeError, httpx.HTTPError) as error:
                    require(key not in str(error), "An earnings failure exposed the provider key")
    finally:
        root.removeHandler(handler)
        root.setLevel(level)
    require(key not in captured.getvalue(), "An earnings request logged the provider key")

    start = datetime(2026, 1, 5, tzinfo=UTC)
    clock, calls = [start], []

    class Provider:
        payload = {"quarterlyEarnings": [], "estimates": []}

        async def fetch(self, symbol, dataset):
            calls.append((symbol, dataset))
            if self.payload is None:
                raise RuntimeError("Fixture outage")
            raw = json.dumps({"provider": "alpha_vantage", "dataset": dataset, "symbol": symbol,
                              "payload": self.payload}, sort_keys=True, separators=(",", ":"))
            return {"provider": "alpha_vantage", "dataset": dataset, "symbol": symbol,
                    "observed_at": clock[0].isoformat(), "payload": self.payload,
                    "sha256": hashlib.sha256(raw.encode()).hexdigest()}

    async def refresh(name, symbols, provider, step, count):
        clock[0] = start
        calls.clear()
        store = EarningsObservationStore(directory / name)
        for index in range(count):
            if callable(provider):
                provider(index)
            coverage = await store.refresh_observations(symbols, Provider(), now=clock[0])
            clock[0] += step
        store.close()
        return coverage

    with patch.object(Provider, "payload", None):
        coverage = await refresh("outage.db", {"AAPL"}, None, timedelta(seconds=5), 120)
    require(len(calls) == 2 and coverage["AAPL"]["EARNINGS"]["status"] == "retry_later",
            "A short earnings outage used the daily request budget")
    with patch("grande_alpha.data.earnings_feed.time", SimpleNamespace(monotonic=lambda: 6 * len(calls))):
        await refresh("slow.db", {"AAPL", "MSFT"}, None, timedelta(seconds=5), 2)
    require(len(calls) == 2, "A slow earnings provider held up a trading cycle")
    symbols = {f"S{letter}" for letter in "ABCDEFGHIJKLMNOP"}
    await refresh("rotation.db", symbols, None, timedelta(hours=3), 24)
    require({symbol for symbol, _ in calls} == symbols, "Later symbols never received an earnings request")

    def alternate(index):
        Provider.payload = {"quarterlyEarnings": [], "estimates": [], "version": 1 if 12 < index <= 36 else 0}

    await refresh("reverted.db", {"AAPL"}, alternate, timedelta(hours=1), 72)
    require(len(calls) <= 12, "A reverted earnings response disabled the cache")

    # A report published on Tuesday after the close, entered on Wednesday from what two sessions saved.
    day = timedelta(days=1)
    tuesday, published = datetime(2026, 1, 6, 15, tzinfo=UTC), datetime(2026, 1, 7, 1, tzinfo=UTC)
    rows = {"quarterlyEarnings": [{"fiscalDateEnding": "2025-09-30", "reportedDate": "2025-10-07", "reportedEPS": "1.0"}],
            "estimates": [{"date": "2025-12-31", "horizon": "fiscal quarter", "eps_estimate_average": "2.0"}]}
    older = [{**rows["estimates"][0], "eps_estimate_average": "1.5"}]
    result = {"fiscalDateEnding": "2025-12-31", "reportedDate": "2026-01-06", "reportedEPS": "3.5"}
    prices, store = directory / "prices.db", EarningsObservationStore(directory / "report.db")
    with contextlib.closing(sqlite3.connect(prices)) as history, history:
        history.execute("CREATE TABLE quote_samples (symbol TEXT, quote_at TEXT, mid REAL, spread_bps REAL)")
        history.executemany("INSERT INTO quote_samples VALUES(?,?,?,?)", [
            (symbol, when.isoformat(), mid, spread) for symbol, when, mid, spread in (
                ("AAPL", tuesday - day, 90.0, 2), ("AAPL", tuesday, 100.0, 2), ("MSFT", tuesday + timedelta(minutes=1), 400.0, 2),
                ("MSFT", tuesday + day, 410.0, 2), ("AAPL", tuesday + day, 180.0, 900),
                ("AAPL", tuesday + day + timedelta(minutes=1), 110.0, 2), ("AAPL", tuesday + day + timedelta(minutes=9), 112.0, 2))])

    async def saved(store, when, **payload):
        clock[0] = when
        with patch.object(Provider, "payload", rows | payload):
            await store.refresh_observations({"AAPL"}, Provider(), now=when)

    # The estimate returns to 2.0 after one day at 1.5: the last look before the report decides.
    for when, estimates in ((tuesday - 2 * day, rows["estimates"]), (tuesday - day, older), (tuesday, rows["estimates"])):
        await saved(store, when, estimates=estimates)
    rejected(lambda: store.add_report("AAPL", published, prices))  # The result has not been saved yet.
    await saved(store, tuesday + day, quarterlyEarnings=[result, *rows["quarterlyEarnings"]])
    rejected(lambda: store.add_report("AAPL", published + timedelta(hours=5), prices))  # Another day than the provider's.
    store.add_report("AAPL", published, prices)
    event = store.events_for_symbols({"AAPL"})[0]
    require((event["consensus_eps"], event["actual_eps"], event["reference_price"], event["post_price"])
            == (2.0, 3.5, 100.0, 110.0), "An entered report holds other numbers than the saved ones")
    with contextlib.closing(sqlite3.connect(directory / "none.db")) as empty, empty:
        empty.execute("CREATE TABLE quote_samples (symbol TEXT, quote_at TEXT, mid REAL, spread_bps REAL)")
    rejected(lambda: store.add_report("AAPL", published, directory / "none.db"))
    require(store.events_for_symbols({"AAPL"}), "Entering the same report again removed it after its prices were deleted")
    rejected(lambda: store.add_report("AAPL", tuesday - 3 * day, prices))  # No result that day: the entry stays.
    require(store.events_for_symbols({"AAPL"}), "A mistyped day removed the report")
    rejected(lambda: store.add_report("AAPL", published - timedelta(hours=1), directory / "none.db"))
    require(not store.events_for_symbols({"AAPL"}), "A refused correction left the wrong report in use")
    store.add_report("AAPL", published, prices)
    store.close()

    def add_report(when):
        output = io.StringIO()
        with patch("grande_alpha.interfaces.cli.earnings_commands.data_dir", return_value=directory), \
             contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            try:
                code = cli(["data", "earnings", "add-report", "--symbol", "aapl", "--announced-at", when])
            except SystemExit as error:
                code = error.code
        return code, output.getvalue()

    (directory / "report.db").replace(directory / "earnings.db")
    code, text = add_report(published.isoformat())
    require(code != 0 and "saved prices" in text, f"A missing price file was not explained: {text}")
    prices.replace(directory / "market_v1.db")
    code, text = add_report(published.isoformat())
    entry = json.loads(text)
    require(code == 0 and [entry[name] for name in ("estimate", "result", "price_before_report", "price_after_report")]
            == [2.0, 3.5, 100.0, 110.0], f"The command shows other numbers than the saved ones: {text}")
    code, text = add_report("2026-01-06 8pm")
    require(code != 0 and "write the time like" in text and "fromisoformat" not in text, f"A wrong time was not explained: {text}")
    prices, store = directory / "market_v1.db", EarningsObservationStore(directory / "earnings.db")
    corrected = {**result, "reportedEPS": "1.9"}
    await saved(store, tuesday + 2 * day, quarterlyEarnings=[corrected])
    rejected(lambda: store.add_report("AAPL", published, prices))  # No price since the correction yet.
    require(not store.events_for_symbols({"AAPL"}), "A result that the provider has corrected stayed in use")
    with contextlib.closing(sqlite3.connect(prices)) as history, history:
        history.executemany("INSERT INTO quote_samples VALUES('AAPL',?,?,2)", [
            ((tuesday + 2 * day + timedelta(minutes=minute)).isoformat(), 90.0 + minute) for minute in (1, 2)])
    await saved(store, tuesday + 3 * day, quarterlyEarnings=[corrected, *rows["quarterlyEarnings"]])  # The same result again.
    await saved(store, tuesday + 4 * day, estimates=older)  # An estimate seen again after the report does not count.
    store.add_report("AAPL", published, prices)
    event = store.events_for_symbols({"AAPL"})[0]
    require((event["consensus_eps"], event["actual_eps"], event["post_price"]) == (2.0, 1.9, 91.0), "A corrected result was not used from its correction on")
    store.close()
    store = EarningsObservationStore(directory / "late.db")
    await saved(store, tuesday + day, quarterlyEarnings=[result])
    rejected(lambda: store.add_report("AAPL", published, prices))  # Its only estimate came after the report.
    store.close()


async def _check_replay(directory: Path) -> None:
    import math
    from dataclasses import replace
    from datetime import timedelta

    import httpx

    from grande_alpha.data.data_readiness import (
        audit_csv_dataset,
        load_audited_csv_dataset,
        require_declared_interval,
    )
    from grande_alpha.domain.market_models import Bar, Regime, Signal
    from grande_alpha.domain.policy import market_session_allowed, session_bounds
    from grande_alpha.execution.candidate_execution import contract_from_config, size_entry
    from grande_alpha.persistence.store import AuditStore
    from grande_alpha.research.bar_replay import SandboxReplayEngine
    from grande_alpha.research.evidence_replay import can_signal
    from grande_alpha.research.evidence_statistics import forced_flatten_count, random_entry_control
    from grande_alpha.research.historical import assess_quality
    from grande_alpha.research.historical_models import HistoricalBundle, ReplayFrame
    from grande_alpha.research.historical_source import (
        HistoricalDataProvider,
        deterministic_demo,
        load_csv_history,
    )
    from grande_alpha.research.qualification_evidence import _validate_forward_frame
    from grande_alpha.research.research_service import run_evidence_lab
    from grande_alpha.research.sandbox_models import SandboxConfig
    from grande_alpha.strategy.registry import STRATEGIES

    def bar(symbol, start, price, change):
        close = price * (1 + change)
        return Bar(symbol, start, price, max(price, close) * 1.001, min(price, close) * 0.999, close, 1, 1e6)

    frames, prices, day = [], [500.0, 50.0, 40.0], datetime(2025, 1, 2, 16, tzinfo=UTC)
    while len(frames) < 200:
        if market_session_allowed(day, 0, 0, "regular_hours"):
            opened = session_bounds(day, "regular_hours")[0].astimezone(UTC)
            move = 0.004 * math.sin(len(frames) / 9) + 0.003 * math.cos(len(frames) * 2.1)
            changes = (move, 3 * move, -3 * move)
            frames.append(ReplayFrame(opened, *(bar(symbol, opened, price, change) for symbol, price, change
                                                in zip(("QQQ", "TQQQ", "SQQQ"), prices, changes, strict=True))))
            prices = [price * (1 + change) for price, change in zip(prices, changes, strict=True)]
        day += timedelta(days=1)
    quality = assess_quality(frames, "1d")
    bundle = HistoricalBundle(source="Fixture", downloaded_at=datetime.now(UTC), frames=frames, interval="1d",
                              dataset_hash=quality.dataset_hash, quality=quality)
    result = SandboxReplayEngine(SandboxConfig(trend_threshold_bps=1)).run(bundle)
    require(forced_flatten_count(result) == result.round_trips > 0, "Default daily replay could never trade, or its sales at the close are not counted")
    require(math.isclose(result.exposure_pct, 100 * result.round_trips / len(frames)),
            "Daily replay exposure ignored positions held from open to close")
    require(result.net_pnl != 0 and math.isclose(sum(result.daily_pnl.values()), result.net_pnl, abs_tol=1e-6),
            "Daily profit and loss does not add up to the replay total")
    try:
        run_evidence_lab(bundle, SandboxConfig(), None)
    except ValueError as error:
        require("intraday" in str(error), f"Daily bars reached the one-use holdout: {error}")
    able = {name for name in STRATEGIES if can_signal(bundle, SandboxConfig(strategy_name=name))}
    require(able == {"cash", "ema_momentum", "multi_horizon_trend"}, f"Other rules run on daily bars, although they need minutes: {able}")
    midnight = [replace(frame, start=frame.start - timedelta(hours=9, minutes=30)) for frame in frames]
    require_declared_interval(bundle)
    rejected(lambda: require_declared_interval(replace(bundle, frames=midnight)))
    carried = SandboxReplayEngine(SandboxConfig(trend_threshold_bps=1, force_flat_at_end=False)).run(bundle)
    require(math.isclose(carried.exposure_pct, 100 * sum(point.position_symbol is not None for point in carried.equity_curve) / len(frames)),
            "Daily replay exposure counted a session whose position was sold at its open")
    # A rule that starts again every session and needs more bars than one has is refused before the one-use holdout is reserved.
    hourly = [ReplayFrame(start, *(bar(symbol, start, 100.0, 0.0) for symbol in ("QQQ", "TQQQ", "SQQQ")))
              for frame in frames for start in (frame.start + timedelta(hours=hour) for hour in range(7))]
    hourly = replace(bundle, frames=hourly, interval="60m", quality=assess_quality(hourly, "60m"))
    with (patch.object(HistoricalBundle, "evidence_provenance_eligible", True),
          patch("grande_alpha.research.research_service._quality_allows_holdout_reservation", return_value=True)):
        rejected(lambda: run_evidence_lab(hourly, SandboxConfig(), None))
        rejected(lambda: run_evidence_lab(hourly, SandboxConfig(strategy_name="opening_breakout"), None), (AttributeError,))  # Reaches the reservation.
    # A rejected good-for-day order waits for a new delayed signal; a GTC order is retried next session.
    attempts = [len(SandboxReplayEngine(SandboxConfig(
        trend_threshold_bps=1, rejection_rate_pct=100, order_type="limit", latency_bars=2, initial_cash=5000,
        order_notional=1000, time_in_force=time_in_force)).run(bundle).execution_events) for time_in_force in ("gfd", "gtc")]
    require(0 < attempts[0] < attempts[1], "A daily good-for-day order was carried into later sessions")
    # A steady signal enters at every open; a session that hits the loss pause schedules nothing for the next.
    def climb(crash=None):
        prices, rows = (100.0, 100.0, 100.0), []
        for index, frame in enumerate(frames):
            changes = (-.05, -.15, .15) if index == crash else (.004, .012, -.012)
            rows.append(ReplayFrame(frame.start, *(bar(symbol, frame.start, price, change) for symbol, price, change
                                                   in zip(("QQQ", "TQQQ", "SQQQ"), prices, changes, strict=True))))
            prices = [price * (1 + change) for price, change in zip(prices, changes, strict=True)]
        run = SandboxReplayEngine(SandboxConfig(trend_threshold_bps=1, initial_cash=1000, order_notional=500)).run(replace(bundle, frames=rows))
        bought = {fill.timestamp for fill in run.fills if fill.side == "buy"}
        return [index for index, frame in enumerate(frames) if frame.start in bought]

    entries = climb()
    require(entries == list(range(entries[0], len(frames))) and entries[0] < 60, "Daily replay skipped sessions of a steady signal")
    require(150 in climb(crash=150) and 151 not in climb(crash=150), "Daily replay entered straight after a loss pause")
    ratio = SandboxReplayEngine._risk_adjusted
    require(math.isclose(ratio([0.002, -0.001] * 50, 1, True), math.sqrt(0.5), rel_tol=1e-9)
            and math.isclose(ratio([-0.001] * 50, 1, True), -1), "Sortino does not use standard downside deviation")

    def observed(when):
        quote = {"bid": 1.0, "ask": 1.01, "observed_at": when, "available_at": when}
        with patch("grande_alpha.research.qualification_evidence.plan", return_value={"as_of": when}):
            _validate_forward_frame({"request": {}, "quotes": {"AAPL": quote}, "theses": {}, "corporate_actions": []})

    observed("2026-01-06T20:59:00+00:00")
    rejected(lambda: observed("2026-01-06T21:00:00+00:00"))  # After the close: no later report could use the record.
    for today, days, bars in ((datetime(2026, 12, 27, 18, tzinfo=UTC), 4, 210), (datetime(2026, 7, 5, 18, tzinfo=UTC), 1, 390),
                              (datetime(2026, 7, 17, 18, tzinfo=UTC), 2, 780)):
        with patch("grande_alpha.research.historical_source.utc_now", return_value=today):
            demo = deterministic_demo(days)
        require((demo.quality.aligned_bars, demo.quality.invalid_session_bars, demo.quality.clean) == (bars, 0, True),
                f"The demo traded on a holiday or after an early close: {demo.quality}")
    for day, hour in ((25, 20), (27, 17)):  # Late trading ends at 17:00 New York time after an early close.
        require(session_bounds(datetime(2026, 11, day, 18, tzinfo=UTC), "extended_hours")[1].hour == hour,
                f"Late trading on November {day} ends at the wrong hour")
    brief = SandboxConfig(max_hold_minutes=5, initial_cash=1000, settlement_model="instant")
    quick = SandboxReplayEngine(brief).run(demo)
    held = [sale.timestamp - purchase.timestamp for purchase, sale in zip(quick.fills, quick.fills[1:], strict=False)
            if sale.reason.startswith("Maximum hold")]
    require(held and set(held) == {timedelta(minutes=5)}, f"The maximum hold of 5 minutes was not kept: {held}")
    require(random_entry_control(demo, brief, quick) == random_entry_control(demo, replace(brief, order_notional=400), quick),
            "The random entries do not use the strategy's own order size")
    cut = assess_quality([frame for index, frame in enumerate(demo.frames) if index % 390 not in {0, 389}], "1m")
    require((cut.missing_intervals, cut.complete_sessions) == (4, 0), f"Missing first and last bars were not counted: {cut}")

    # Decisions are made at the end of a bar, also at a loss stop.
    class Steady:
        def reset(self):
            pass

        def on_bar(self, current):
            return Signal(Regime.BULLISH, 1, "fixture", timestamp=current.start)

    opened, minutes, price = demo.frames[0].start, [], [100.0, 50.0, 50.0]
    for minute in range(390):
        changes = (-.005, -.015, .015) if minute == 50 else (0.0, 0.0, 0.0)
        minutes.append(ReplayFrame(opened + timedelta(minutes=minute), *(
            bar(symbol, opened + timedelta(minutes=minute), last, change)
            for symbol, last, change in zip(("QQQ", "TQQQ", "SQQQ"), price, changes, strict=True))))
        price = [last * (1 + change) for last, change in zip(price, changes, strict=True)]
    guarded = replace(brief, slow_ema=15, warmup_bars=17, max_hold_minutes=1000, order_notional=500, max_daily_loss_pct=.001, hard_stop_pct=.4, risk_budget_pct=1)
    with patch("grande_alpha.research.bar_replay.build_strategy", return_value=Steady()):
        plain = SandboxReplayEngine(guarded).run(replace(demo, frames=minutes))
        coarse = SandboxReplayEngine(guarded).run(replace(demo, frames=[
            replace(frame, **{name: replace(getattr(frame, name), start=frame.start) for name in ("qqq", "tqqq", "sqqq")})
            for frame in minutes[::15]], interval="15m"))
        closing = SandboxReplayEngine(replace(guarded, max_daily_loss_pct=.5)).run(replace(demo, frames=[
            replace(frame, **{name: replace(getattr(frame, name), start=frame.start) for name in ("qqq", "tqqq", "sqqq")})
            for frame in minutes[::5]], interval="5m"))
    require((closing.fills[-1].timestamp - opened).total_seconds() == 380 * 60, "The last ten minutes of a day started a bar late")
    moments = [[(fill.side, (fill.timestamp - opened).total_seconds() / 60) for fill in run.fills] for run in (plain, coarse)]
    require(moments[0] == [("buy", 5), ("sell", 51)] and moments[1][0] == ("buy", 15),
            f"The replay trades at other moments than its decisions: {moments}")

    parts = SandboxReplayEngine(replace(brief, fill_fraction_pct=40)).run(demo)
    bought = sum(fill.side == "buy" for fill in parts.fills)
    require(0 < parts.round_trips == bought < len(parts.fills) - bought, "Partial sales of one position counted as several trades")
    shares = SandboxReplayEngine(replace(brief, fill_fraction_pct=50, order_type="limit", order_notional=300)).run(demo)
    require(shares.fills and shares.ending_position is None, "The last whole share could never be sold")
    require(math.isclose(parts.expectancy * parts.round_trips, sum(fill.realized_pnl or 0 for fill in parts.fills), abs_tol=1e-9),
            "Trades do not add up to the profit and loss of their sales")

    require(size_entry(contract_from_config(SandboxConfig()), equity=50, settled_cash=1e-15, price=50,
                       realized_volatility=None).requested_quantity == 0, "Replay counted a rounding residue as a trade")
    store, compared = AuditStore(directory / "evidence.db"), []
    with patch("grande_alpha.research.evidence_promotion.deflated_sharpe_ratio",
               side_effect=lambda _returns, sharpes, total_trials: compared.append((len(sharpes), total_trials)) or 0.0):
        for name in ("multi_horizon_trend", "cash", "close_momentum"):
            run_evidence_lab(deterministic_demo(1), SandboxConfig(strategy_name=name), store)
    require(max(compared[-2:]) == (6, 6), "Deflated Sharpe left out strategies tried earlier on the same data, or counted cash")
    require(store.research_promotion().get("strategy_name") == "close_momentum", "An evidence receipt does not name its strategy")
    store.close()

    source = directory / "history.csv"

    def write_csv(suffix):
        opened = datetime(2026, 1, 6, 14, 30)
        rows = ["timestamp,symbol,open,high,low,close,volume,market_hours"]
        rows += [f"{(opened + timedelta(minutes=minute)).isoformat()}{suffix},{symbol},100,101,99,100,1000,regular_hours"
                 for minute in range(60) for symbol in ("QQQ", "TQQQ", "SQQQ")]
        source.write_text("\n".join(rows), encoding="utf-8")

    write_csv("Z")
    require(load_csv_history(source).frames[0].start == datetime(2026, 1, 6, 14, 30, tzinfo=UTC), "CSV times moved")
    require_declared_interval(load_csv_history(source))
    rejected(lambda: require_declared_interval(load_csv_history(source, "5m")))
    text = source.read_text(encoding="utf-8")
    repeated = text.splitlines()[1]
    source.write_text(f"{text}\n{repeated}", encoding="utf-8")
    require(len(load_csv_history(source).frames) == 60, "A CSV row repeated without a change was refused")
    source.write_text(f"{text}\n{repeated.replace('101', '102')}", encoding="utf-8")
    rejected(lambda: load_csv_history(source))  # The order of the rows would decide the result.
    require(not audit_csv_dataset(source, "1m").input_ready, "The audit accepted a CSV that contradicts itself")
    write_csv("")
    rejected(lambda: load_csv_history(source))
    rejected(lambda: load_audited_csv_dataset(source, "1m"))
    require(not audit_csv_dataset(source, "1m").input_ready, "The audit accepted CSV times without an offset")

    clock, requests, real_client = [None], [], httpx.AsyncClient

    def chart(request):
        requests.append(request)
        opened = datetime(2026, 1, 6, 14, 30, tzinfo=UTC)
        count = min(390, int((clock[0] - opened).total_seconds() // 60))
        prices = {name: [100.0] * count for name in ("open", "high", "low", "close")}
        return httpx.Response(200, json={"chart": {"result": [{
            "timestamp": [int((opened + timedelta(minutes=minute)).timestamp()) for minute in range(count)],
            "indicators": {"quote": [prices | {"volume": [1000] * count}]}}]}})

    module = "grande_alpha.research.historical_source"
    with (patch(f"{module}.data_dir", lambda: directory), patch(f"{module}.utc_now", lambda: clock[0]),
          patch(f"{module}.httpx.AsyncClient",
                lambda **options: real_client(transport=httpx.MockTransport(chart), **options))):
        for hour, expected, bars in ((15, 3, 60), (16, 3, 60), (22, 6, 390), (23, 6, 390)):
            clock[0] = datetime(2026, 1, 6, hour, 30, tzinfo=UTC)
            history = await HistoricalDataProvider().fetch(1, "1m")
            require(len(requests) == expected and len(history.frames) == bars,
                    "History saved during the session was reused after the close, or a complete day was downloaded again")


async def _check_sources() -> None:
    import httpx

    from grande_alpha.research.agent_sources import ResearchSources

    real_client, now = httpx.AsyncClient, datetime(2026, 1, 6, 15, tzinfo=UTC)

    def bluesky(request):
        # The live search reads the word OR as text to find, and | as either.
        posts = [{"uri": f"at://did:plc:fixture/app.bsky.feed.post/{term[1:]}",
                  "record": {"text": f"{term} moved", "createdAt": now.isoformat()}}
                 for term in request.url.params["q"].replace('"', "").split(" | ") if " " not in term]
        return httpx.Response(200, json={"posts": posts})

    sources = ResearchSources(clock=lambda: now)
    with patch("grande_alpha.research.agent_sources.httpx.AsyncClient",
               lambda **options: real_client(transport=httpx.MockTransport(bluesky), **options)):
        await sources.refresh(("AAPL", "BTC"), social=True, news=False)
    require(sorted(item["title"] for item in sources.summary()["items"]) == ["$AAPL moved", "$BTC moved"],
            "The social search did not ask for each symbol separately")


def _check_refusals(directory: Path) -> None:
    """The command line says what is wrong with a file, not what Python made of it."""
    from .daily import run_cli

    compare = ("research", "strategies", "compare", "--dataset")
    broken = []
    for text in ("no JSON", "{}", '{"frames":[{"start":"yesterday"}]}', "[" * 200_000):
        broken.append(directory / f"broken{len(broken)}.json")
        broken[-1].write_text(text, encoding="utf-8")
    prices = directory / "broken.csv"
    prices.write_text("timestamp,symbol,open,high,low,close\n2026-01-06T14:30:00Z,QQQ,1,1,1,none\n", encoding="utf-8")
    for command, words in (*(((*compare, str(path)), f"{path.name} is damaged or is not a GRANDE Alpha history file") for path in broken),
                           ((*compare, str(directory / "none.json")), "none.json does not exist"),
                           (("research", "sandbox", "run", "--source", "csv", "--csv", str(prices)), "Line 2 of the CSV has no valid"),
                           (("research", "portfolio", "plan", "--input", str(broken[0])), "not valid JSON"),
                           (("research", "sandbox", "run", "--source", "cache"), "needs --dataset")):
        code, text = run_cli(directory, *command)
        require(code == 2 and words in text and "Errno" not in text, f"Unclear refusal of {command[-1]}: {text}")


async def check_research(directory: Path) -> None:
    # Quotes slower than the 5s poll, then slower than the 15s freshness limit while holding.
    require(await _paper_cadence(10) == ["buy", "sell"], "Paper orders never filled when a quote repeated between polls")
    require(await _paper_cadence(30, slow_after=150) == ["buy", "sell"], "A paper stop never filled on slow quotes")
    _check_paper_intents()
    await _check_paper_ai(directory)
    await _check_earnings(directory)
    await _check_replay(directory)
    await _check_sources()
    await asyncio.to_thread(_check_refusals, directory)  # The command line starts an event loop of its own.
