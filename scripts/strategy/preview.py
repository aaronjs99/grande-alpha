"""At which moments a rule would have bought and sold on a day whose prices are known, and what a picture shows of it.

The rule is the real one, fed as in a session, and everything drawn comes from `Signal.gauge`: no formula of a rule is in here.
Sizes, limits of a day and the prices of the funds are left out. The checks compare every moment with the whole live way.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, NamedTuple

from grande_alpha.domain.market_models import Gauge, Quote

from .base import MAX_GAP, MIN_SAMPLES, MIN_SPAN, RISK_WINDOW
from .choices import CHOICES, CONFIDENCE
from .mixed_portfolio import ETFS, MAX_BLIND_HOLD_MINUTES, MAX_WARMING_HOLD_MINUTES, AllocationPolicy
from .registry import StrategyProfile
from .stream import FUNDS, QuoteStream, market_direction

HALF_HOUR = 1800  # Seconds.
AVERAGES = {"day", "band", "ema_momentum"}  # Their `first` is an average: it is drawn all day long, with the lines that the price has to reach.
LINE_STEP, CURVE_STEP = 180, 120  # Seconds between two points of a drawn line.


@dataclass(frozen=True)
class Terms:
    """What stands between a signal and an order, beside the rule itself."""

    confidence: float = CONFIDENCE  # The least that buys.
    funds: frozenset[str] = ETFS  # Those that are approved. A signal for another one counts as none for either side.
    # A session waits for half an hour of prices, buys nothing on a day that swings too much, and sells after too long without a signal.
    session: bool = True


PRACTICE = Terms(0.0, session=False)  # It follows every signal of the rule at once.


class Check(NamedTuple):
    at: datetime
    quote: Quote
    good: bool  # Not too wide to be a price.
    ready: bool  # Half an hour of prices is there.
    price: float | None  # The last good price and its time.
    priced: datetime | None
    cleared: bool  # A hole of more than 15 minutes ended just now.
    collecting: bool  # A good price is at most 15 minutes old.
    calm: bool  # QQQ swings no more than the setup allows.


class Mark(NamedTuple):
    at: datetime
    price: float
    buys: bool
    fund: str
    gauge: Gauge | None
    why: str = ""  # Why it was sold, if not for the rule.


@dataclass
class Found:
    marks: list[Mark] = field(default_factory=list)
    first: datetime | None = None  # When it could first buy.
    gauges: list[tuple[datetime, Gauge]] = field(default_factory=list)  # One for each complete bar, with the end of the bar.
    nearest: Mark | None = None  # The largest move, for a day without a purchase.
    wild: bool = False  # The rule asked for a fund, and only the swings of QQQ stood against it.


def prepare(rows: Iterable[tuple[datetime, float, float]], policy: AllocationPolicy) -> list[Check]:
    """What does not depend on the rule, once for a day of [time, price, spread in basis points]."""
    checks, latest, price, priced = [], None, None, None
    points, squares = deque(), 0.0  # Good prices, each with the squared step from the one before it, and the sum of all steps between them.
    for at, mid, spread in rows:
        if cleared := latest is not None and at - latest > MAX_GAP:
            points.clear()
        latest, good, half = at, spread <= policy.max_spread_bps, mid * spread / 20_000
        if good:
            step = math.log(mid / price) ** 2 if points else 0.0
            points.append((at, step))
            squares += step
            price, priced = mid, at
        while points and at - points[0][0] > RISK_WINDOW:
            points.popleft()
            squares -= points[0][1] if points else 0.0
        if len(points) < 2:
            squares = 0.0
        span = points[-1][0] - points[0][0] if points else timedelta(0)
        ready = len(points) >= MIN_SAMPLES and span >= MIN_SPAN
        calm = not ready or math.sqrt(max(0.0, squares) * 390 / (span.total_seconds() / 60)) <= policy.max_daily_volatility
        checks.append(Check(at, Quote("QQQ", mid - half, mid + half, mid, at, at, at), good, ready, price, priced, cleared,
                            bool(points) and at - points[-1][0] <= MAX_GAP, calm))
    return checks


def moments(stream: QuoteStream, checks: list[Check], terms: Terms, before: Iterable[Check] = ()) -> Found:
    """`stream` is new, with the rule, and `before` the last minutes of the day before.

    A time without prices counts as one in which a session ran without them, for these records cannot tell whether one did.
    """
    for check in before:  # As a restarted session reads them.
        if check.price:
            stream.observe(check.at, check.price, check.priced)
    rule, window, found = stream.rule, stream.window_rule if terms.session else None, Found()
    span, points, held, last, largest = getattr(rule, "window", RISK_WINDOW), deque(), None, None, 0.0
    blind, seen = timedelta(0), None  # How long the fund is held without a signal, and the check before this one that held it.
    for at, quote, good, ready, price, priced, cleared, collecting, calm in checks:
        if not (good or terms.session):
            continue  # Practice does not read a wide quote at all.
        if window is not None:
            if cleared:
                points.clear()
            if good:
                points.append((at, price))
            while points and at - points[0][0] > span:
                points.popleft()
            signal = window.on_window(points, quote, at) if points else None
        else:
            signal = stream.observe(at, price, priced) if price else None
            if signal is not None and signal is not last and signal.ready and signal.gauge:
                found.gauges.append((signal.timestamp + stream.step, signal.gauge))
            last = signal
        if signal is None or not signal.ready or terms.session and not ready:  # Nothing is bought, and a holding stays for a while.
            if held and terms.session:
                blind, seen = blind + (at - seen if seen else timedelta(0)), at
                if blind >= timedelta(minutes=(most := MAX_WARMING_HOLD_MINUTES if collecting else MAX_BLIND_HOLD_MINUTES)):
                    found.marks.append(Mark(at, price, False, held, None, f"No signal for {most} min"))
                    held = None
            continue
        blind, seen = timedelta(0), at if held else None
        regime, sure = market_direction(signal)
        waits = getattr(rule, "later", "")  # For its hour. Until then no move could have bought.
        if found.first is None and not waits:
            found.first = at
        calm = calm or not terms.session
        if ((gauge := signal.gauge) and found.first and not gauge.band and calm and abs(gauge.value) > largest
                and (side := FUNDS["bull" if gauge.value > 0 else "bear"]) in terms.funds):
            largest, found.nearest = abs(gauge.value), Mark(at, price, True, side, gauge)
        fund = FUNDS.get(regime) if FUNDS.get(regime) in terms.funds else None
        if held and (fund != held or not calm):  # Also at a wide quote, as in the plan.
            found.marks.append(Mark(at, price, False, held, gauge) if fund != held else Mark(at, price, False, held, None, "QQQ swings too much"))
            held = None
            if terms.session:
                continue  # It buys at the next check, once the sale is done. Practice turns at once.
        if not held and fund and good and signal.can_enter and sure >= terms.confidence:
            if calm:
                found.marks.append(Mark(at, price, True, fund, gauge))
                held, seen = fund, None
            found.wild |= not calm
    return found


@dataclass(frozen=True)
class Sketch:
    """What the picture shows of one rule. `second` counts from the opening, `confidence` is the least that buys."""

    profile: StrategyProfile
    second: Callable[[datetime], int]
    confidence: float

    def _setting(self, *names: str) -> int:
        """A time that the rule looks at, in seconds; 0 if it looks at none."""
        return next((60 * getattr(self.profile.config, name) for name in names if name in self.profile.rule.parameters), 0)

    def why(self, mark: Mark, largest: bool = False) -> str:
        if mark.why:
            return mark.why
        name, gauge, rising = self.profile.name, mark.gauge, mark.fund == "TQQQ"
        up, down, sells = CHOICES[name].why
        if not mark.buys:
            return sells
        if gauge is None:
            return up if rising else down
        move, widths = f"{abs(gauge.value) * 100:.2f}%", f"{abs(gauge.value):.1f}"
        if largest:
            return f"Largest {widths} widths" if name == "band" else f"Largest {'gap' if name == 'ema_momentum' else 'move'} {move}"
        minutes = round((self.second(mark.at) - self.second(gauge.since)) / 60) if gauge.since else 0
        return (up if rising else down).format(move=move, widths=widths, minutes=minutes)

    def mark(self, mark: Mark, largest: bool = False) -> dict[str, Any]:
        """One moment with what the rule sees then: the time it looks back (`band`), its range, a line, and the price to reach (`levels`)."""
        gauge, at, name = mark.gauge, self.second(mark.at), self.profile.name
        shown = {"at": at, "price": round(mark.price, 2), "buys": mark.buys, "fund": mark.fund, "why": self.why(mark, largest)}
        if gauge is None:
            return shown
        if back := self._setting("lookback_minutes", "slope_minutes", "band_minutes"):  # All of it, also where that reaches before the opening.
            shown["band"] = [at - back, at]
        if gauge.band:
            shown |= {"band": [0, self._setting("opening_range_minutes")], "range": [round(price, 2) for price in gauge.band]}
            shown["levels"] = [round(price, 2) for price in gauge.buys(self.confidence)] if mark.buys else []
        elif gauge.line:
            start, last = self.second(gauge.since), len(gauge.line) - 1
            shown["line"] = [[round(start + (at - start) * i / last), round(price, 2)] for i, price in enumerate(gauge.line)]
        elif name not in AVERAGES:
            ends = HALF_HOUR if name == "first_half_hour_momentum" else at  # Its move is over then, and it only acts near the close.
            shown["line"] = [[self.second(gauge.since) if gauge.since else 0, round(gauge.first, 2)], [ends, round(gauge.first, 2)]]
            shown["levels"] = [round(gauge.price_at(gauge.buys(self.confidence)[mark.fund == "TQQQ"]), 2)] if mark.buys else []
        return shown

    def _thin(self, gauges: list[tuple[datetime, Gauge]], seconds: int) -> list[tuple[datetime, Gauge]]:
        """Fewer points than bars, but always the last one."""
        step = max(1, seconds // self.profile.interval_seconds)
        return gauges[::step] if (len(gauges) - 1) % step == 0 else [*gauges[::step], gauges[-1]]

    def lines(self, found: Found) -> list[list[list[float]]]:
        """Over the price: the average with the lines that the price has to reach, or the two averages that are compared."""
        if self.profile.name not in AVERAGES or not found.gauges:
            return []
        gauges = [(self.second(at), gauge) for at, gauge in self._thin(found.gauges, LINE_STEP)]
        prices = [lambda gauge: gauge.first, lambda gauge: gauge.price] if self.profile.name == "ema_momentum" else [
            lambda gauge: gauge.first, *(lambda gauge, side=side: gauge.price_at(gauge.buys(self.confidence)[side]) for side in (0, 1))]
        return [[[at, round(price(gauge), 2)] for at, gauge in gauges] for price in prices]

    def curves(self, found: Found) -> list[dict[str, Any]]:
        """Below the price, in percent: the speed with its smallest move, and how it grows."""
        if not found.gauges or not found.gauges[-1][1].line:
            return []
        gauges = [(self.second(at), gauge) for at, gauge in self._thin(found.gauges, CURVE_STEP)]
        speed = {"name": "Speed", "points": [[at, round(gauge.value * 100, 3)] for at, gauge in gauges],
                 "smallest": round(gauges[-1][1].buys(self.confidence)[1] * 100, 3)}
        faster = {"name": "Speeding up", "points": [[at, round(gauge.second * 100, 3)] for at, gauge in gauges if gauge.second is not None]}
        return [speed, faster] if faster["points"] else [speed]
