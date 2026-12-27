"""Realized results of past share trades: FIFO lots, net of fees, unknown costs kept out of totals.

Read-only arithmetic on the owner's own exports or GRANDE's records. Nothing here can place, size or approve an order.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict, deque
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from grande_alpha.configuration.atomic_files import write_text_atomic
from grande_alpha.data.robinhood_activity import Activity, ActivityFile

DUST = Decimal("0.000001")  # Robinhood keeps shares to six decimals
SPLIT_ROUNDING = Decimal("0.0001")  # but reports split quantities to four
CASH_IN_LIEU_DAYS = timedelta(days=60)
FEW_SALE_DAYS = 30
GROUPS = ("symbol", "month", "year", "holding")
HOLDING_BUCKETS = ((0, "Same day"), (5, "1-5 days"), (30, "6-30 days"), (365, "31-365 days"),
                   (None, "Over 365 days"))
LOT_COLUMNS = ("symbol", "opened", "closed", "days_held", "quantity", "proceeds", "cost", "realized_pnl")
EXPORT_LIMITATION = ("Use every export of one account from its opening. Shares bought before the first row are only "
                     "noticed when a sale exceeds the recorded shares.")
LIVE_LIMITATION = ("These are the fills that GRANDE recorded on this device for its own live orders. It records neither "
                   "share splits nor trades you make yourself, so after either of them these results can differ from what "
                   "you really made or lost.")
LIMITATIONS = (
    "Realized share trades only: no options (including premiums on assigned shares), dividends, "
    "interest or wash-sale adjustment. This is not a tax record; Robinhood's tax forms prevail.",
    "Past results do not authorize or size any order.",
)

NO_COST = "shares arrived without a recorded cost"
PARTIAL_TRANSFER = "only part of the position was transferred out"
MISSING_SHARES = "more shares left than the files show arriving"
UNCLEAR_SPLIT = "a split does not match the recorded shares"
LISTED_PROBLEM = "see the problems listed"


@dataclass(frozen=True)
class ClosedLot:
    symbol: str
    opened: date
    closed: date
    quantity: Decimal
    proceeds: Decimal
    cost: Decimal

    @property
    def pnl(self) -> Decimal:
        return self.proceeds - self.cost

    @property
    def days_held(self) -> int:
        return (self.closed - self.opened).days


@dataclass(frozen=True)
class SaleDay:
    """One symbol's sales on one day: the unit of a win or a loss, because exports have no times."""

    symbol: str
    day: date
    proceeds: Decimal
    lots: tuple[ClosedLot, ...]  # empty when the cost is unknown
    unknown: str = ""

    @property
    def pnl(self) -> Decimal:
        if self.unknown:
            raise ValueError("A sale with an unknown cost has no realized result")
        # Rounded, or the division residue of a break-even sale would count as a win or a loss.
        return round(sum((lot.pnl for lot in self.lots), Decimal(0)), 6)


@dataclass(frozen=True)
class OpenPosition:
    symbol: str
    quantity: Decimal
    cost: Decimal | None  # None when unknown


@dataclass(frozen=True)
class TradeHistory:
    known: tuple[SaleDay, ...]
    excluded: tuple[SaleDay, ...]
    open: tuple[OpenPosition, ...]
    assumed_flat: tuple[str, ...]  # results that rely on older, unrecorded shares being gone


@dataclass
class _Lot:
    day: date
    quantity: Decimal
    cost: Decimal


def _split_ratio(before: Decimal, after: Decimal) -> Fraction | None:
    """Find the simplest ratio (2:1, 3:2, 1:250 ...) that explains a share count rounded to four decimals.

    None when nothing simple fits or the holding is too small to tell neighbouring ratios apart.
    """
    if min(before, after) < 100 * SPLIT_ROUNDING:
        return None

    def fits(large: int, small: int) -> bool:
        expected = before * large / small if after > before else before * small / large
        return abs(expected - after) <= SPLIT_ROUNDING

    for small in range(1, 21):
        large = round(small * max(before, after) / min(before, after))
        if fits(large, small):
            if fits(large + 1, small) or fits(large - 1, small):
                return None
            return Fraction(large, small) if after > before else Fraction(small, large)
    return None


class _Position:
    """One symbol's lots, plus its sales since the recorded position was last zero.

    Doubt covers that whole stretch: shares missing from the files would have been sold first, so
    earlier matches in it, and the results before it, are wrong too. Shares that arrive without a cost or leave by transfer cast
    doubt only from that day. It clears at zero, when no doubtful share is left.
    """

    def __init__(self, symbol: str, *, unreadable: bool, cash_in_lieu: list[date]):
        self.symbol = symbol
        self.lots: deque[_Lot] = deque()
        self.sales: dict[date, list[ClosedLot]] = {}
        self.proceeds: dict[date, Decimal] = defaultdict(Decimal)
        self.permanent_doubt = LISTED_PROBLEM if unreadable else ""
        self.doubt = self.permanent_doubt
        self.doubt_from = date.max
        self.cash_in_lieu = cash_in_lieu
        self.shortage_day: date | None = None
        self.known: list[SaleDay] = []
        self.excluded: list[SaleDay] = []

    @property
    def held(self) -> Decimal:
        return sum((lot.quantity for lot in self.lots), Decimal(0))

    def apply_day(self, day: date, rows: list[Activity]) -> None:
        """Apply one day in a fixed order; for a long-only account FIFO gives the same result."""
        kinds: dict[str, list[Activity]] = defaultdict(list)
        for row in rows:
            kinds[row.kind].append(row)
        for row in kinds["split"]:
            self._split(day, removed=Decimal(0), added=row.quantity)
        if legs := [row.quantity for row in kinds["reverse_split"]]:
            self._split(day, removed=-sum((leg for leg in legs if leg < 0), Decimal(0)),
                        added=sum((leg for leg in legs if leg > 0), Decimal(0)))
        for row in rows:
            if row.kind == "buy":
                self.lots.append(_Lot(day, row.quantity, row.amount))
            elif row.kind == "shares_in":
                self._add_without_cost(day, row.quantity)
        for row in kinds["shares_out"]:
            self._remove(day, row.quantity)
        for row in kinds["sell"]:
            self._sell(day, row)
        if not self.lots:
            self.settle()

    def settle(self) -> None:
        """File the pending sales as known or excluded, and start again from zero."""
        for day, lots in self.sales.items():
            if self.permanent_doubt or day >= self.doubt_from:
                self.excluded.append(SaleDay(self.symbol, day, self.proceeds[day], (), self.doubt))
            else:
                self.known.append(SaleDay(self.symbol, day, self.proceeds[day], tuple(lots)))
        self.sales, self.proceeds, self.doubt = {}, defaultdict(Decimal), self.permanent_doubt
        self.doubt_from = date.max

    def _question(self, reason: str, since: date = date.min) -> None:
        self.doubt = self.doubt or reason
        self.doubt_from = min(self.doubt_from, since)

    def _take(self, day: date, quantity: Decimal) -> list[tuple[date, Decimal, Decimal]]:
        """Remove the oldest shares, returning (opened, quantity, cost) for each lot used."""
        pieces = []
        while quantity > 0 and self.lots:
            lot = self.lots[0]
            used = min(quantity, lot.quantity)
            if lot.quantity - used <= DUST:
                cost = lot.cost
                self.lots.popleft()
            else:
                cost = lot.cost * used / lot.quantity
                lot.quantity -= used
                lot.cost -= cost
            pieces.append((lot.day, used, cost))
            quantity -= used
        if quantity > DUST:
            self._question(MISSING_SHARES)
            self.shortage_day = day
            # First in, first out would have sold the missing shares earlier, so the earlier results are unknown too.
            self.excluded += [replace(sale, lots=(), unknown=MISSING_SHARES) for sale in self.known]
            self.known.clear()
        return pieces

    def _sell(self, day: date, row: Activity) -> None:
        pieces = self._take(day, row.quantity)
        matched = sum((used for _opened, used, _cost in pieces), Decimal(0))
        lots, unassigned = self.sales.setdefault(day, []), row.amount
        for index, (opened, used, cost) in enumerate(pieces, 1):
            share = unassigned if index == len(pieces) else row.amount * used / matched
            unassigned -= share
            lots.append(ClosedLot(self.symbol, opened, day, used, share, cost))
        self.proceeds[day] += row.amount

    def _add_without_cost(self, day: date, quantity: Decimal) -> None:
        self.lots.append(_Lot(day, quantity, Decimal(0)))
        self._question(NO_COST, day)

    def _remove(self, day: date, quantity: Decimal) -> None:
        if abs(self.held - quantity) <= SPLIT_ROUNDING:
            self.lots.clear()
            return
        self._take(day, quantity)
        if self.lots:
            self._question(PARTIAL_TRANSFER, day)

    def _split(self, day: date, *, removed: Decimal, added: Decimal) -> None:
        """Scale every lot and keep its cost; otherwise treat the rows as unexplained share moves."""
        before = self.held
        after = added if removed else before + added
        settled_in_cash = any(day <= paid <= day + CASH_IN_LIEU_DAYS for paid in self.cash_in_lieu)
        whole_position = not removed or abs(removed - before) <= SPLIT_ROUNDING
        ratio = _split_ratio(before, after) if before and after and whole_position and not settled_in_cash else None
        if ratio is not None:
            for lot in self.lots:
                lot.quantity = lot.quantity * ratio.numerator / ratio.denominator
            return
        self._question(UNCLEAR_SPLIT)
        if removed:
            self._remove(day, removed)
        if added:
            self._add_without_cost(day, added)


def match_fifo(activity: ActivityFile) -> TradeHistory:
    """Match sales to the oldest shares, separating every sale whose cost the files do not prove."""
    by_symbol: dict[str, dict[date, list[Activity]]] = defaultdict(lambda: defaultdict(list))
    cash_in_lieu: dict[str, list[date]] = defaultdict(list)
    for row in activity.rows:
        if row.kind == "cash_in_lieu":
            cash_in_lieu[row.symbol].append(row.day)
        else:
            by_symbol[row.symbol][row.day].append(row)
    known, excluded, still_open, assumed_flat = [], [], [], []
    for symbol, days in sorted(by_symbol.items()):
        position = _Position(symbol, unreadable=symbol in activity.unreadable,
                             cash_in_lieu=cash_in_lieu[symbol])
        for day in sorted(days):
            position.apply_day(day, days[day])
        if position.lots:
            cost = None if position.doubt else sum((lot.cost for lot in position.lots), Decimal(0))
            still_open.append(OpenPosition(symbol, position.held, cost))
            position.settle()
        else:
            cost = None
        if position.shortage_day and (cost is not None or any(
                sale.day > position.shortage_day for sale in position.known)):
            assumed_flat.append(symbol)
        known += position.known
        excluded += position.excluded
    return TradeHistory(tuple(known), tuple(excluded), tuple(still_open), tuple(assumed_flat))


def qqq_closes(path: Path) -> dict[date, Decimal]:
    """QQQ's split-adjusted closes from a file that `research daily download` saved or a daily price CSV."""
    from grande_alpha.research.daily_prices import load_daily

    history = load_daily(path)
    return dict(zip(history.days, (Decimal(str(value)) for value in history.prices["QQQ"]["close"]), strict=True))


def _cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


def _results(outcomes: list[Decimal]) -> dict:
    count, total = len(outcomes), sum(outcomes, Decimal(0))
    won = sum((value for value in outcomes if value > 0), Decimal(0))
    lost = -sum((value for value in outcomes if value < 0), Decimal(0))
    wins = sum(value > 0 for value in outcomes)
    return {"sale_days": count, "realized_pnl": _cents(total),
            "win_rate": (Decimal(wins) / count).quantize(Decimal("0.0001")) if count else None,
            "per_sale_day": _cents(total / count) if count else None,
            "profit_factor": _cents(won / lost) if lost else None}


def _against_index(lots: list[ClosedLot], closes: dict[date, Decimal] | None) -> dict:
    """What the same money would have made in QQQ from the close of each buying day to that of the selling day."""
    if closes is None:
        return {}
    compared = [lot for lot in lots if lot.opened in closes and lot.closed in closes]
    index = _cents(sum((lot.cost * (closes[lot.closed] / closes[lot.opened] - 1) for lot in compared), Decimal(0)))
    difference = _cents(sum((lot.pnl for lot in compared), Decimal(0))) - index  # Rounded, so the columns add up.
    return {"compared_lots": len(compared), "uncompared_lots": len(lots) - len(compared),
            "qqq_pnl": index if compared else None, "difference": difference if compared else None}


def _groups(sales: tuple[SaleDay, ...], by: str, closes: dict[date, Decimal] | None) -> list[dict]:
    if by == "holding":
        lots: dict[str, list[ClosedLot]] = defaultdict(list)
        for sale in sales:
            for lot in sale.lots:
                label = next(name for limit, name in HOLDING_BUCKETS if limit is None or lot.days_held <= limit)
                lots[label].append(lot)
        return [{"group": label, "closed_lots": len(lots[label]),
                 "realized_pnl": _cents(sum((lot.pnl for lot in lots[label]), Decimal(0))),
                 **_against_index(lots[label], closes)}
                for _limit, label in HOLDING_BUCKETS if lots[label]]
    grouped: dict[str, list[SaleDay]] = defaultdict(list)
    for sale in sales:
        grouped[{"symbol": sale.symbol, "month": f"{sale.day:%Y-%m}", "year": f"{sale.day:%Y}"}[by]].append(sale)
    order = (sorted(grouped, key=lambda label: (-sum(sale.pnl for sale in grouped[label]), label))
             if by == "symbol" else sorted(grouped))
    return [{"group": label, **_results([sale.pnl for sale in grouped[label]]),
             **_against_index([lot for sale in grouped[label] for lot in sale.lots], closes)} for label in order]


def _excluded(sales: tuple[SaleDay, ...]) -> dict:
    symbols: dict[str, dict] = {}
    for sale in sales:
        entry = symbols.setdefault(sale.symbol, {"sale_days": 0, "proceeds": Decimal(0), "reasons": []})
        entry["sale_days"] += 1
        entry["proceeds"] += sale.proceeds
        if sale.unknown not in entry["reasons"]:
            entry["reasons"].append(sale.unknown)
    return {"sale_days": len(sales), "proceeds": _cents(sum((sale.proceeds for sale in sales), Decimal(0))),
            "symbols": symbols}


def trade_report(activity: ActivityFile, history: TradeHistory, by: str = "symbol",
                 qqq: dict[date, Decimal] | None = None, costs: dict | None = None) -> dict:
    """Summarize known results by group and state everything that was left out.

    ``qqq`` holds QQQ's daily closes, split-adjusted, to compare each closed lot with. ``costs`` comes
    with GRANDE's own live trades and says what trading them cost.
    """
    if by not in GROUPS:
        raise ValueError(f"Group results by one of: {', '.join(GROUPS)}")
    totals = _results([sale.pnl for sale in history.known])
    if by == "holding":
        totals["closed_lots"] = sum(len(sale.lots) for sale in history.known)
    totals |= _against_index([lot for sale in history.known for lot in sale.lots], qqq)
    groups = _groups(history.known, by, qqq)
    for row in (totals, *groups):
        if row.get("compared_lots") and not row["uncompared_lots"]:
            row["difference"] = row["realized_pnl"] - row["qqq_pnl"]  # From the figures shown, so they add up.
    return {
        "operation": "read_only_trade_history", "broker_calls": 0, "grouped_by": by,
        "first_day": activity.first_day, "last_day": activity.last_day,
        "complete": not (history.excluded or history.assumed_flat or activity.problems),
        "totals": totals, "groups": groups,
        "excluded": _excluded(history.excluded), "assumed_flat": list(history.assumed_flat),
        "open": [{"symbol": item.symbol, "quantity": plain(item.quantity),
                  "cost": None if item.cost is None else _cents(item.cost)} for item in history.open],
        "other": {code: {"rows": count, "net_cash": cash} for code, (count, cash) in sorted(activity.other.items())},
        "duplicate_rows": activity.duplicate_rows, "problems": list(activity.problems),
        "limitations": [EXPORT_LIMITATION if costs is None else LIVE_LIMITATION, *LIMITATIONS],
    } | ({} if qqq is None else {"qqq_prices": {"first_day": min(qqq), "last_day": max(qqq)}}
         ) | ({} if costs is None else {"trading_costs": costs | {name: _cents(costs[name]) for name in ("traded", "cost")} | {
             "basis_points": _cents(costs["cost"] / costs["traded"] * 10_000) if costs["traded"] else None}})


def plain(quantity: Decimal) -> str:
    """Write a share quantity to six decimals without trailing zeros or an exponent."""
    text = f"{quantity:.6f}".rstrip("0").rstrip(".")
    return text or "0"


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _dollars(value: Decimal | None, *, signed: bool = False) -> str:
    if value is None:
        return "-"
    sign = "-" if value < 0 else "+" if signed and value > 0 else ""
    return f"{sign}${abs(value):,.2f}"


def report_table(report: dict) -> tuple[list[str], list[list[str]]]:
    """Return headers and text rows, ending with the overall row."""
    first = {"symbol": "Symbol", "month": "Month", "year": "Year", "holding": "Held"}[report["grouped_by"]]
    rows = [*report["groups"], {"group": "All", **report["totals"]}] if report["groups"] else []
    index = "qqq_prices" in report
    headers = [first, "Lots closed" if report["grouped_by"] == "holding" else "Sale days", "Realized P/L",
               *(["Same in QQQ", "Difference"] if index else [])]

    def compared(row: dict) -> list[str]:
        mark = "*" if row["compared_lots"] and row["uncompared_lots"] else ""
        return [_dollars(row[name], signed=True) + mark for name in ("qqq_pnl", "difference")]

    cells = [[row["group"], str(row["closed_lots" if report["grouped_by"] == "holding" else "sale_days"]),
              _dollars(row["realized_pnl"], signed=True), *(compared(row) if index else [])] for row in rows]
    if report["grouped_by"] == "holding":
        return headers, cells
    return [*headers, "Win rate", "Per sale day", "Profit factor"], [
        [*cell, f"{row['win_rate']:.0%}", _dollars(row["per_sale_day"], signed=True),
         "-" if row["profit_factor"] is None else str(row["profit_factor"])]
        for cell, row in zip(cells, rows, strict=True)]


def _cost_notes(costs: dict) -> list[str]:
    notes = []
    if costs["measured_fills"]:
        notes.append(f"Trading cost: {_dollars(costs['cost'])} on {_dollars(costs['traded'])} traded, or "
                     f"{costs['basis_points']} basis points ({_dollars(costs['basis_points'] / 10)} per $1,000). That is how much "
                     f"{'better' if costs['basis_points'] < 0 else 'worse'} {_count(costs['measured_fills'], 'fill')} came out than "
                     "the middle of the last bid and ask that GRANDE read before the order, with fees. That quote can be some "
                     "seconds old, so price moves count too, and a few fills say little. It is already in the results, or in the "
                     "cost of shares still open.")
    if costs["unmeasured_fills"]:
        notes.append(f"Cost not measured: {_count(costs['unmeasured_fills'], 'fill')} without a saved quote. "
                     "GRANDE saves it since version 0.25.0, unless the broker's reply to the order was lost.")
    return notes


def _index_notes(report: dict) -> list[str]:
    totals, prices = report["totals"], report["qqq_prices"]
    notes = []
    if totals["compared_lots"]:
        index, gap = totals["qqq_pnl"], totals["difference"]
        notes.append(f"Compared with QQQ: these trades made {_dollars(index + gap, signed=True)}. The same money in QQQ, "
                     "from the close of the day you bought to the close of the day you sold, would have made "
                     f"{_dollars(index, signed=True)}, a difference of {_dollars(gap, signed=True)}.")
    if totals["uncompared_lots"]:
        notes.append(f"Not compared: {_count(totals['uncompared_lots'], 'closed lot')} opened or closed on a day without "
                     f"a QQQ price; prices cover {prices['first_day']} to {prices['last_day']}."
                     + (" Figures marked * leave such lots out; Realized P/L includes them." if totals["compared_lots"] else ""))
    return [*notes, "QQQ is measured by closing prices only: a same-day trade counts as zero whatever QQQ did that day, "
            "so the difference says little about trades held a day or two. Dividends and money that waited between "
            "trades are not counted: QQQ held all the time could have made far more or less. Leveraged funds take more "
            "risk than QQQ, so beating it in a rising market with them is not skill by itself."]


def report_notes(report: dict, *, max_problems: int = 20) -> list[str]:
    """Explain coverage, exclusions and limits in plain sentences."""
    if report["first_day"] is None:
        notes = ["No dated activity was found."]
    else:
        notes = [f"Dates covered: {report['first_day']} to {report['last_day']}."]
    count = report["totals"]["sale_days"]
    if not count:
        notes.append("No share sale has a known cost, so there is no result to report.")
    elif count < FEW_SALE_DAYS:
        notes.append(f"{_count(count, 'sale day')}: too few to judge an edge.")
    if count and "qqq_prices" in report:
        notes += _index_notes(report)
    if "trading_costs" in report:
        notes += _cost_notes(report["trading_costs"])
    excluded = report["excluded"]
    if excluded["sale_days"]:
        notes.append(f"Excluded, cost unknown: {_count(excluded['sale_days'], 'sale day')} "
                     f"with {_dollars(excluded['proceeds'])} proceeds.")
        notes += [f"  {symbol}: {_count(entry['sale_days'], 'sale day')}, {_dollars(entry['proceeds'])}: "
                  f"{'; '.join(entry['reasons'])}." for symbol, entry in excluded["symbols"].items()]
    if report["assumed_flat"]:
        notes.append(f"Assumed: older shares missing from these files were already sold before later results "
                     f"for {', '.join(report['assumed_flat'])}. Add earlier exports to confirm.")
    if report["open"]:
        notes.append("Still open; compare with Robinhood: " + ", ".join(
            f"{item['symbol']} {item['quantity']} "
            f"({'cost unknown' if item['cost'] is None else 'cost ' + _dollars(item['cost'])})"
            for item in report["open"]) + ".")
    if report["other"]:
        notes.append("Not in these results: " + ", ".join(
            f"{code or 'no code'} {_count(item['rows'], 'row')}, net {_dollars(item['net_cash'], signed=True)}"
            for code, item in report["other"].items()) + ".")
    if report["duplicate_rows"]:
        notes.append(f"Ignored {_count(report['duplicate_rows'], 'row')} repeated across overlapping files.")
    if problems := report["problems"]:
        notes.append(f"{_count(len(problems), 'problem')} in these files. Results exclude any symbol named here; "
                     "a problem without one may affect other results.")
        notes += [f"  {problem}" for problem in problems[:max_problems]]
        if len(problems) > max_problems:
            notes.append(f"  and {len(problems) - max_problems} more.")
    return notes + report["limitations"]


def save_closed_lots(history: TradeHistory, target: Path) -> int:
    """Write the known closed lots to a new CSV; an existing file is never replaced."""
    lots = [lot for sale in history.known for lot in sale.lots]
    if not lots:
        raise ValueError("There are no closed lots with a known cost to export")
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(LOT_COLUMNS)
    for lot in sorted(lots, key=lambda lot: (lot.closed, lot.symbol)):
        writer.writerow([lot.symbol, lot.opened, lot.closed, lot.days_held, plain(lot.quantity),
                         *(f"{value:.6f}" for value in (lot.proceeds, lot.cost, lot.pnl))])
    write_text_atomic(target, output.getvalue())
    return len(lots)
