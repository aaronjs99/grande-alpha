"""Downloaded history, replay, earnings and paper-agent timing."""

from __future__ import annotations

import asyncio
import json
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
    permission = SimpleNamespace(data=SimpleNamespace(remote_market_data_enabled=False))
    args = SimpleNamespace(source="alpaca", interval="1m", allow_market_data=False)
    with patch("grande_alpha.interfaces.cli.research_commands.load_config", return_value=permission):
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
    require(permission.data.remote_market_data_enabled is False, "History enabled global network permissions")


async def _paper_cadence(quote_seconds: int, slow_after: int = 0) -> list[str]:
    """Run the real paper cycle on 5s polls and return the sides that filled."""
    from dataclasses import replace
    from datetime import timedelta

    from grande_alpha.domain.market_models import Quote
    from grande_alpha.research.agent_models import AgentSettings
    from grande_alpha.research.agent_runtime import AgentRuntime
    from grande_alpha.research.paper.ledger import PaperLedger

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
    adaptive = AgentSettings(equity_symbols=("ABC",), paper_strategy="adaptive")
    rejected(lambda: runtime.start_paper(adaptive, "broker_quotes", 1000, 401))  # Above the exposure limit it would never buy.
    runtime.start_paper(adaptive, "broker_quotes")
    runtime._task.cancel()
    await asyncio.gather(runtime._task, return_exceptions=True)
    runtime.snapshot = replace(runtime.snapshot, running=True)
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
    runtime.start_paper(AgentSettings(paper_strategy="adaptive", news_enabled=True, local_ai_enabled=True, local_ai_model="fixture",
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
    ledger.close()


async def _check_earnings(directory: Path) -> None:
    import hashlib
    import io
    import logging
    from datetime import timedelta

    import httpx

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
    from grande_alpha.domain.market_models import Bar
    from grande_alpha.domain.policy import market_session_allowed, session_bounds
    from grande_alpha.execution.candidate_execution import contract_from_config, size_entry
    from grande_alpha.persistence.store import AuditStore
    from grande_alpha.research.bar_replay import SandboxReplayEngine
    from grande_alpha.research.historical import assess_quality
    from grande_alpha.research.historical_models import HistoricalBundle, ReplayFrame
    from grande_alpha.research.historical_source import (
        HistoricalDataProvider,
        deterministic_demo,
        load_csv_history,
    )
    from grande_alpha.research.research_service import run_evidence_lab
    from grande_alpha.research.sandbox_models import SandboxConfig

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
    require(result.round_trips > 0, "Default daily replay could never trade")
    require(math.isclose(result.exposure_pct, 100 * result.round_trips / len(frames)),
            "Daily replay exposure ignored positions held from open to close")
    require(result.net_pnl != 0 and math.isclose(sum(result.daily_pnl.values()), result.net_pnl, abs_tol=1e-6),
            "Daily profit and loss does not add up to the replay total")
    try:
        run_evidence_lab(bundle, SandboxConfig(), None)
    except ValueError as error:
        require("intraday" in str(error), f"Daily bars reached the one-use holdout: {error}")
    midnight = [replace(frame, start=frame.start - timedelta(hours=9, minutes=30)) for frame in frames]
    require_declared_interval(bundle)
    rejected(lambda: require_declared_interval(replace(bundle, frames=midnight)))
    carried = SandboxReplayEngine(SandboxConfig(trend_threshold_bps=1, force_flat_at_end=False)).run(bundle)
    require(math.isclose(carried.exposure_pct, 100 * sum(point.position_symbol is not None for point in carried.equity_curve) / len(frames)),
            "Daily replay exposure counted a session whose position was sold at its open")
    # A warm-up longer than a five-session test block is refused before the one-use holdout is reserved.
    hourly = [ReplayFrame(start, *(bar(symbol, start, 100.0, 0.0) for symbol in ("QQQ", "TQQQ", "SQQQ")))
              for frame in frames for start in (frame.start + timedelta(hours=hour) for hour in range(7))]
    hourly = replace(bundle, frames=hourly, interval="60m", quality=assess_quality(hourly, "60m"))
    with (patch.object(HistoricalBundle, "evidence_provenance_eligible", True),
          patch("grande_alpha.research.research_service._quality_allows_holdout_reservation", return_value=True)):
        rejected(lambda: run_evidence_lab(hourly, SandboxConfig(slow_ema=34, warmup_bars=36), None))
        rejected(lambda: run_evidence_lab(hourly, SandboxConfig(), None), (AttributeError,))  # Reaches the reservation.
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


async def check_research(directory: Path) -> None:
    # Quotes slower than the 5s poll, then slower than the 15s freshness limit while holding.
    require(await _paper_cadence(10) == ["buy", "sell"], "Paper orders never filled when a quote repeated between polls")
    require(await _paper_cadence(30, slow_after=150) == ["buy", "sell"], "A paper stop never filled on slow quotes")
    _check_paper_intents()
    await _check_paper_ai(directory)
    await _check_earnings(directory)
    await _check_replay(directory)
    await _check_sources()
