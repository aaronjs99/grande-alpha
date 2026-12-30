"""Broker-isolated mixed-portfolio research. Targets are not executable orders."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from grande_alpha.configuration.json_inputs import load_json
from grande_alpha.data.earnings import _number, _time, screen
from grande_alpha.data.earnings import template as earnings_template
from grande_alpha.domain.market_calendar import regular_session_times
from grande_alpha.domain.policy import EASTERN
from grande_alpha.strategy.registry import DEFAULT_LIVE_STRATEGY, StrategyProfile, parse_strategy
from grande_alpha.strategy.stream import FUNDS

ETFS = frozenset(FUNDS.values())
# Shown before each live approval of stocks; see STOCK_RESEARCH, 2026-12-26, in docs/historical.
STOCK_EVIDENCE = ("GRANDE buys a stock only after you enter its earnings report. A test on seven years of reports, "
                  "with far fewer price checks than GRANDE makes, showed no clear advantage of that rule over an "
                  "index fund.")
NIGHT_EVIDENCE = ("GRANDE trades day and night. At night it orders whole shares at a fixed price, and past prices showed no extra gain. "
                  "Day and night share the money and the daily limits, which begin anew at 8 PM New York time. If GRANDE is cut off, "
                  "a night order can stay open until then.")
# A holding worth this much or less may be too small to sell, so it counts as flat.
RESIDUE_USD = .01
# Longest a position is held without usable market data, in regular-session minutes.
# Not policy fields: those are part of the approved candidate digest.
MAX_BLIND_HOLD_MINUTES = 45
# The same clock's limit while prices are being collected or the rule is warming up, and the hard limit in every case:
# 45 minutes, a 30-minute warm-up, and slack for the slowest poll interval. A broker session refuses a rule that wakes up later.
MAX_WARMING_HOLD_MINUTES = 90


def regular_session_seconds(start: datetime, end: datetime) -> float:
    """Scheduled regular-session time between two instants; closed-market time is zero."""
    first, last = start.astimezone(EASTERN), end.astimezone(EASTERN)
    total, day = 0.0, first.date()
    while day <= last.date():
        hours = regular_session_times(day)
        if hours is not None:
            opened, closed = (datetime.combine(day, value, EASTERN) for value in hours)
            total += max(0.0, (min(last, closed)-max(first, opened)).total_seconds())
        day += timedelta(days=1)
    return total


def symbols_without_data(payload: dict[str, Any]) -> set[str]:
    """Symbols whose signal cannot be evaluated, which is not the same as a neutral signal."""
    listed, market = payload.get("data_unavailable"), payload.get("market")
    no_regime = isinstance(market, dict) and market.get("regime") == "unavailable"
    return (set(listed) if isinstance(listed, dict) else set()) | (ETFS if no_regime else set())


def approval_evidence(symbols, strategy: StrategyProfile = DEFAULT_LIVE_STRATEGY, *, night: bool = False) -> str:
    """What past prices say about the rules that may trade these symbols, and what the owner approves with the night."""
    symbols = set(symbols)
    parts = [strategy.evidence] if symbols & ETFS else []
    parts += [STOCK_EVIDENCE] if symbols - ETFS - {"QQQ"} else []
    parts += [NIGHT_EVIDENCE] if night else []
    return " ".join([*parts, "Every order costs money. Use only money you can afford to lose."])


def blind_hold_limit(payload: dict[str, Any], symbol: str, minutes: float) -> int:
    """For the owner to read: the session minutes without usable data after which a holding is sold, if nothing changes.

    Without a good QQQ price now nothing is collected, so the longer limit ends before it is reached. It is still the
    only one left for a holding that has outlived the shorter one.
    """
    priced = symbol not in ETFS or payload["market"]["spread_bps"] <= payload["policy"]["max_spread_bps"]
    longer = symbol in payload.get("warming_up", ()) and (priced or minutes >= MAX_BLIND_HOLD_MINUTES)
    return MAX_WARMING_HOLD_MINUTES if longer else MAX_BLIND_HOLD_MINUTES


@dataclass(frozen=True)
class AllocationPolicy:
    # Research starting points, not optimized parameters or personal risk advice.
    max_invested_fraction: float = .8
    max_stock_fraction: float = .6
    max_etf_fraction: float = .2
    max_single_stock_fraction: float = .2
    max_sector_fraction: float = .4
    max_gross_leverage_proxy: float = 1.0
    volatility_floor: float = .01
    max_daily_volatility: float = .10
    min_regime_confidence: float = .6
    max_spread_bps: float = 20
    max_signal_age_seconds: float = 30
    max_risk_age_days: float = 3
    max_stock_holding_days: float = 20
    max_etf_holding_days: float = 2
    rebalance_band_fraction: float = .03

    def validate(self) -> None:
        for item in fields(self):
            value = _number(getattr(self, item.name), item.name, positive=True)
            if ("fraction" in item.name or item.name == "min_regime_confidence") and value > 1:
                raise ValueError(f"{item.name} must be at most one")
        if self.volatility_floor > self.max_daily_volatility:
            raise ValueError("Volatility floor exceeds maximum")


def template() -> dict[str, Any]:
    return {
        "capital_usd": None,
        "policy": asdict(AllocationPolicy()),
        "earnings": earnings_template(),
        "market": {key: None for key in (
            "observed_at", "available_at", "regime", "confidence", "daily_volatility", "spread_bps",
        )},
        "stock_risk": [{key: None for key in ("symbol", "sector", "daily_volatility", "available_at")}],
        "holdings": [],
    }


def plan(payload: Any) -> dict[str, Any]:
    """Compute targets.

    Optional data_unavailable maps symbols to minutes held without usable data, and optional
    warming_up lists those whose price history is being collected again.
    """
    if not isinstance(payload, dict) or set(payload) - {"data_unavailable", "warming_up", "strategy"} != {
        "capital_usd", "policy", "earnings", "market", "stock_risk", "holdings",
    }:
        raise ValueError("Exact mixed-portfolio request schema is required")
    strategy = parse_strategy(payload["strategy"]) if "strategy" in payload else DEFAULT_LIVE_STRATEGY
    capital = _number(payload["capital_usd"], "capital_usd", positive=True)
    raw_policy = payload["policy"]
    if not isinstance(raw_policy, dict) or set(raw_policy) != {f.name for f in fields(AllocationPolicy)}:
        raise ValueError("Every allocation policy field must be supplied")
    policy = AllocationPolicy(**raw_policy)
    policy.validate()
    earnings = screen(payload["earnings"])
    now = _time(earnings["as_of"], "as_of")
    if any(row["status"] == "INVALID_INPUT" for row in earnings["results"]):
        raise ValueError("Invalid earnings rows must be corrected before allocation")
    market = payload["market"]
    if not isinstance(market, dict) or set(market) != {
        "observed_at", "available_at", "regime", "confidence", "daily_volatility", "spread_bps",
    }:
        raise ValueError("Exact market observation fields are required")
    observed = _time(market["observed_at"], "observed_at")
    available = _time(market["available_at"], "available_at")
    if not observed <= available <= now:
        raise ValueError("Market observation contains future information")
    if market["regime"] not in {"bull", "bear", "neutral", "unavailable"}:
        raise ValueError("Market regime must be bull, bear, neutral or unavailable")
    blind_minutes = payload.get("data_unavailable", {})
    if not isinstance(blind_minutes, dict) or any(
            not isinstance(symbol, str) or _number(minutes, "minutes without data") < 0
            for symbol, minutes in blind_minutes.items()):
        raise ValueError("data_unavailable must map symbols to nonnegative minutes")
    warming = payload.get("warming_up", [])
    if not isinstance(warming, list) or any(not isinstance(symbol, str) for symbol in warming):
        raise ValueError("warming_up must be a list of symbols")
    blind = symbols_without_data(payload)
    confidence = _number(market["confidence"], "confidence")
    spread = _number(market["spread_bps"], "spread_bps")
    volatility = _number(market["daily_volatility"], "daily_volatility", positive=True)
    if not 0 <= confidence <= 1 or spread < 0:
        raise ValueError("Invalid market confidence or spread")
    risk_rows = payload["stock_risk"]
    if not isinstance(risk_rows, list) or len(risk_rows) > 10_000:
        raise ValueError("stock_risk must be a bounded list")
    risk = {}
    for row in risk_rows:
        if not isinstance(row, dict) or set(row) != {"symbol", "sector", "daily_volatility", "available_at"}:
            raise ValueError("Exact stock-risk fields are required")
        if (not isinstance(row["symbol"], str) or not row["symbol"]
                or not isinstance(row["sector"], str) or not row["sector"].strip()
                or row["symbol"] in risk):
            raise ValueError("Stock risk requires unique symbols and nonempty sectors")
        timestamp = _time(row["available_at"], "risk available_at")
        if timestamp > now:
            raise ValueError("Stock risk contains future information")
        risk[row["symbol"]] = (row["sector"], _number(row["daily_volatility"], "volatility", positive=True),
                                (now-timestamp).total_seconds()/86400)
    holdings = payload["holdings"]
    if not isinstance(holdings, list) or len(holdings) > 10_000:
        raise ValueError("holdings must be a bounded list")
    existing, exits = {}, {}
    for row in holdings:
        if not isinstance(row, dict) or set(row) != {"symbol", "market_value", "opened_at", "thesis_valid"}:
            raise ValueError("Exact holding fields are required")
        symbol = row["symbol"]
        if not isinstance(symbol, str) or not symbol or symbol in existing:
            raise ValueError("Holdings must have unique symbols")
        amount = _number(row["market_value"], "holding value")
        if amount < 0 or type(row["thesis_valid"]) is not bool:
            raise ValueError("Long-only holdings and explicit thesis status are required")
        opened = _time(row["opened_at"], "opened_at")
        if opened > now:
            raise ValueError("Holding cannot open in the future")
        age = (now-opened).total_seconds()/86400
        horizon = policy.max_etf_holding_days if symbol in {"TQQQ", "SQQQ"} else policy.max_stock_holding_days
        existing[symbol] = amount
        if amount <= RESIDUE_USD:
            continue
        if not row["thesis_valid"] or age >= horizon:
            exits[symbol] = "THESIS_INVALID" if not row["thesis_valid"] else "HOLDING_HORIZON_REACHED"
        elif symbol in blind and blind_minutes.get(symbol, 0) >= (
                MAX_WARMING_HOLD_MINUTES if symbol in warming else MAX_BLIND_HOLD_MINUTES):
            exits[symbol] = "DATA_UNAVAILABLE"
    if sum(existing.values()) > capital + 1e-8:
        raise ValueError("Holdings exceed supplied total portfolio capital")
    scores, exclusions = {}, {}
    seen = set()
    held = {symbol for symbol, amount in existing.items() if amount > RESIDUE_USD}
    wide = set()  # Only the spread fails: no reason to buy, but none to sell either.
    fading = set()  # Its rise is under the minimum but not gone, or its volatility is over 80 % of the limit: kept, never added to.
    for row in earnings["results"]:
        symbol = row["symbol"]
        if symbol in seen:
            raise ValueError("Multiple earnings events for one symbol require explicit event selection")
        seen.add(symbol)
        if symbol in {"TQQQ", "SQQQ"}:
            raise ValueError("Leveraged ETFs cannot also be earnings-stock candidates")
        failed = set(row["failed_thresholds"])
        stays = (symbol in held and failed <= {"max_spread_bps", "min_momentum_bps"}
                 and row["metrics"]["post_announcement_momentum_bps"] > 0)
        if symbol in exits or (row["status"] != "RESEARCH_CANDIDATE" and not stays):
            exclusions[symbol] = exits.get(symbol, "EARNINGS_SCREEN_FAILED")
            continue
        if symbol not in risk:
            exclusions[symbol] = "MISSING_STOCK_RISK"
            continue
        _, vol, age = risk[symbol]
        # Bought only at 80 % of the limit, or the noise of the estimate would sell and buy a volatile stock all day.
        calm = vol <= policy.max_daily_volatility*.8
        if age > policy.max_risk_age_days or vol > policy.max_daily_volatility or not (calm or symbol in held):
            exclusions[symbol] = "STALE_OR_EXCESSIVE_STOCK_RISK"
            continue
        # A move since the report or in QQQ decides whether to buy, not how much: each small change of it would be an order.
        strength = min(3, row["metrics"]["price_scaled_surprise_bps"]/payload["earnings"]["thresholds"]["min_surprise_bps"])
        # A held stock with a wide quote keeps its share, so that the other holdings are not resized.
        scores[symbol] = strength * policy.volatility_floor/max(vol, policy.volatility_floor)
        if "max_spread_bps" in failed:
            wide.add(symbol)
        elif failed or not calm:
            fading.add(symbol)
    etf = FUNDS.get(market["regime"])
    etf_score, strong = 0.0, confidence >= policy.min_regime_confidence
    # A held fund stays, but never grows, until the move turns around, and so does a stock until its rise is gone.
    # With one threshold for buying and selling, a price that hovers around it would trade all day.
    if (etf is not None and etf not in exits and (strong or etf in held)
            and (now-observed).total_seconds() <= policy.max_signal_age_seconds
            and volatility <= policy.max_daily_volatility):
        if spread <= policy.max_spread_bps:
            etf_score = max(.6, policy.min_regime_confidence) * policy.volatility_floor/max(volatility, policy.volatility_floor)
        else:
            wide.add(etf)
    if etf and not etf_score:
        exclusions[etf] = exits.get(etf, "ETF_SIGNAL_UNQUALIFIED")
    # Scores are deterministic heuristics, not probabilities or estimated returns.
    stock_score = sum(scores.values())/len(scores) if scores else 0.0
    total_score = stock_score + etf_score
    # The scores share out only what both limits together leave in dispute, so a purchase shrinks no holding that fits beside it.
    etf_budget = (min(policy.max_etf_fraction, max(policy.max_invested_fraction*etf_score/total_score,
                                                   policy.max_invested_fraction - policy.max_stock_fraction)) if etf_score else 0)
    stock_budget = min(policy.max_stock_fraction, policy.max_invested_fraction - etf_budget)
    shares = {symbol: stock_budget*score/sum(scores.values()) for symbol, score in scores.items() if symbol not in fading}
    if etf_score and strong:
        shares[etf] = etf_budget
    # Holdings first keep what they have within the limits, and only what is left goes to additions and new positions. Sizes that
    # follow every candidate would sell a holding for one that is not bought yet, and buy it back when that one fades. The fund
    # comes last: it takes three times its size of the leverage limit, so a small rise of it would sell part of a stock.
    ranked = sorted([*scores, *([etf] if etf_score else [])], key=lambda s: (s not in held, s in ETFS, -existing.get(s, 0), -scores.get(s, 0), s))
    weights, taken = {}, {}
    for wanted in ({symbol: existing[symbol]/capital for symbol in held}, shares):
        for symbol in ranked:
            if symbol not in wanted:
                continue
            others = {s: w for s, w in taken.items() if s != symbol}
            room = [policy.max_invested_fraction - sum(others.values()),
                    (policy.max_gross_leverage_proxy - sum(w*(3 if s in ETFS else 1) for s, w in others.items()))/(3 if symbol in ETFS else 1)]
            if symbol in ETFS:
                room += [policy.max_etf_fraction]
            else:
                room += [policy.max_single_stock_fraction, policy.max_stock_fraction - sum(w for s, w in others.items() if s not in ETFS),
                         policy.max_sector_fraction - sum(w for s, w in others.items() if s not in ETFS and risk[s][0] == risk[symbol][0])]
            weights[symbol] = max(0, weights.get(symbol, 0), min(wanted[symbol], *room))
            # A holding a little over its limit is not sold, so it takes more of the limits that it shares.
            size = existing.get(symbol, 0)/capital
            taken[symbol] = size if 0 < size - weights[symbol] < policy.rebalance_band_fraction else weights[symbol]
    gross_proxy = sum(w*(3 if s in ETFS else 1) for s, w in weights.items())
    targets = {s: round(capital*w, 8) for s, w in weights.items() if w > 0}
    holding_blind = (held & blind) - set(exits)
    kept = holding_blind | (held & wide) - set(exits)
    if market["regime"] == "unavailable" or kept:
        # Missing data or a wide spread is not a signal: keep the holding and add nothing anywhere.
        for symbol in set(targets) - held:
            targets.pop(symbol)
            exclusions[symbol] = "DATA_UNAVAILABLE"
        targets = {symbol: min(target, existing[symbol]) for symbol, target in targets.items()}
        targets |= {symbol: existing[symbol] for symbol in kept}
        gross_proxy = sum(v*(3 if s in ETFS else 1) for s, v in targets.items())/capital
    # Only a bar rule can ask for cash. The rolling rule always follows one side, and a neutral regime with a strength is a
    # move whose fund is not approved.
    turned = "RULE_WANTS_CASH" if strategy.interval_seconds and market["regime"] == "neutral" and not confidence else "MOVE_TURNED_AROUND"
    for symbol in held - set(targets) - set(exits):  # The owner's records say why a holding was sold, not only that it was.
        exits[symbol] = turned if symbol in ETFS and symbol != etf else exclusions.get(
            symbol, "NO_ROOM_IN_LIMITS" if symbol in scores or symbol == etf else "NO_EARNINGS_REPORT")
    deltas = []
    for symbol in sorted(set(existing) | set(targets)):
        delta = targets.get(symbol, 0)-existing.get(symbol, 0)
        deltas.append({"symbol": symbol, "target_usd": targets.get(symbol, 0), "delta_usd": round(delta, 8),
                       # A zero target means fully out, however small the remainder of a capped exit is.
                       "review_rebalance": (symbol in held and symbol not in targets
                                            or abs(delta) >= capital*policy.rebalance_band_fraction),
                       "exit_reason": exits.get(symbol)})
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {
        "schema_version": 1, "status": "RESEARCH_TARGETS_ONLY", "as_of": now.isoformat(),
        "input_sha256": hashlib.sha256(canonical.encode()).hexdigest(), "policy": asdict(policy),
        "targets_usd": targets, "cash_target_usd": round(capital-sum(targets.values()), 8),
        "gross_leverage_proxy": gross_proxy, "rebalance_reviews": deltas, "exclusions": exclusions,
        "held_without_data": {symbol: blind_minutes.get(symbol, 0.0) for symbol in sorted(holding_blind)},
        "wide_quotes": (["QQQ"] if etf in wide else []) + [
            row["symbol"] for row in earnings["results"] if row["symbol"] in wide or row["failed_thresholds"] == ["max_spread_bps"]],
        "authority_granted": False, "live_eligible": False, "backtest_performed": False,
        "limitations": ["Heuristic scores are not predicted returns", "No covariance or hedge-offset credit",
                        "Targets are not fills; no unsettled sale proceeds may fund orders",
                        "Risk metadata and earnings provenance are user-supplied and unverified"],
    }


def command_plan(args: Any) -> int:
    print(json.dumps(plan(load_json(Path(args.input), max_bytes=8_000_000)), indent=2, allow_nan=False))
    return 0


def command_template(args: Any) -> int:
    print(json.dumps(template(), indent=2))
    return 0
