"""Read Robinhood account-activity CSV exports without a broker connection or saved state.

Robinhood does not publish a specification for this file. The codes below follow community
descriptions of real exports; anything unrecognised makes that symbol's results unknown
instead of being guessed.
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from itertools import combinations
from pathlib import Path

MAX_FILE_BYTES = 64 * 1024 * 1024
COLUMNS = ("activity date", "process date", "settle date", "instrument", "description",
           "trans code", "quantity", "price", "amount")
OPTION_CODES = frozenset({"BTO", "STO", "BTC", "STC", "OEXP", "OASGN", "OEXCS", "OEXER", "OCA"})
CASH_CODES = frozenset({"CDIV", "MDIV", "INT", "SLIP", "DFEE", "DTAX"})
# Shares that arrive or leave without a price: account transfers, receipts, mergers, conversions.
SHARE_CODES = frozenset({"ACATI", "ACATO", "REC", "MRGS", "SXCH", "SOFF", "CONV"})
SPLIT_CODES = frozenset({"SPL", "SPR"})
_SYMBOL = re.compile(r"[A-Z][A-Z0-9.]{0,9}\Z")
_NUMBER = re.compile(r"(?:[0-9]{1,3}(?:,[0-9]{3}){1,4}|[0-9]{1,15})(?:\.[0-9]{1,12})?\Z|\.[0-9]{1,12}\Z")


@dataclass(frozen=True)
class Activity:
    """One row that changes a share position, or explains a split's rounding."""

    day: date
    symbol: str
    kind: str  # buy, cancelled_buy, sell, split, reverse_split, shares_in, shares_out, cash_in_lieu
    quantity: Decimal  # negative only for the shares a reverse split removes
    amount: Decimal = Decimal(0)  # cost of a buy or net proceeds of a sale, never negative


@dataclass(frozen=True)
class ActivityFile:
    rows: tuple[Activity, ...]  # oldest day first, export order within a day
    unreadable: frozenset[str]  # symbols named in a problem, whose results are unknown
    other: dict[str, tuple[int, Decimal]]  # code -> (rows, net cash) for rows outside share P/L
    problems: tuple[str, ...]
    first_day: date | None
    last_day: date | None
    duplicate_rows: int


def _decimal(raw: str) -> Decimal:
    if not _NUMBER.match(raw):
        raise ValueError(f"unreadable number {raw[:40]!r}")
    return Decimal(raw.replace(",", ""))


def _money(raw: str) -> Decimal:
    """Parse $1,234.50, with (…) or a leading minus for money paid."""
    negative = (raw.startswith("(") and raw.endswith(")")) or raw.startswith("-")
    text = raw[1:-1] if raw.startswith("(") and raw.endswith(")") else raw.removeprefix("-")
    value = _decimal(text.removeprefix("$"))
    return -value if negative else value


def _day(raw: str) -> date:
    for pattern in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y"):
        try:
            return datetime.strptime(raw, pattern).date()
        except ValueError:
            continue
    raise ValueError(f"unreadable date {raw[:40]!r}")


def _oldest_first(rows: list) -> list:
    """Exports list the newest row first; keep a file that is clearly the other way round."""
    try:
        ascending = _day(rows[0][1][0]) < _day(rows[-1][1][0])
    except (IndexError, ValueError):
        ascending = False
    return rows if ascending else rows[::-1]


def _read_file(path: Path):
    """Return (rows as (place, nine fields), damaged rows as (place, fields), account types)."""
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"{path.name} is larger than 64 MB")
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError(f"{path.name} is not a UTF-8 text file") from error
    # Strict: an unclosed quote would otherwise swallow every later row as one field.
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    rows, damaged, accounts = [], [], set()
    try:
        header = [name.strip().lower() for name in next(reader, [])]
        missing = [name for name in COLUMNS if name not in header]
        if missing:
            raise ValueError(f"{path.name} is not a Robinhood account-activity export; "
                             f"missing columns: {', '.join(missing)}")
        columns = [header.index(name) for name in COLUMNS]
        line = reader.line_num + 1
        for values in reader:
            place, line = f"{path.name} line {line}", reader.line_num + 1
            fields = [value.strip() for value in values]
            if not any(fields[:len(header)]):  # blank line or the closing disclaimer
                continue
            if len(fields) != len(header):
                damaged.append((place, fields))
                continue
            rows.append((place, tuple(fields[column] for column in columns)))
            if "account type" in header:
                accounts.add(fields[header.index("account type")])
    except csv.Error as error:
        raise ValueError(f"{path.name} is damaged near line {reader.line_num}: {error}") from error
    return _oldest_first(rows), damaged, accounts - {""}


def _trade(day: date, symbol: str, code: str, quantity: str, price: str, amount: str) -> Activity:
    shares, each, cash = _decimal(quantity), _money(price), _money(amount)
    # The amount is net of fees and the price is rounded, so they agree only approximately.
    rounding = Decimal(1).scaleb(each.as_tuple().exponent) / 2
    allowed = max(Decimal(1), shares * each / 100) + shares * rounding
    wrong_side = cash > 0 if code == "BUY" else cash < 0  # a cancelled buy pays its cost back
    if shares <= 0 or each < 0 or wrong_side or abs(abs(cash) - shares * each) > allowed:
        raise ValueError("amount does not agree with side, quantity and price")
    if code == "BUY" and not cash and not each:  # shares received free of charge have no known cost
        return Activity(day, symbol, "shares_in", shares)
    return Activity(day, symbol, "cancelled_buy" if code == "BCXL" else code.lower(), shares, abs(cash))


def _share_event(day: date, symbol: str, code: str, quantity: str, amount: str) -> Activity:
    if code not in SHARE_CODES | SPLIT_CODES:
        raise ValueError(f"code {code or '(blank)'} with a share quantity is not recognised")
    if not quantity:
        raise ValueError(f"{code} row has no share quantity")
    if amount and _money(amount):
        raise ValueError(f"{code} row moves shares for cash ({amount}), which this report cannot value")
    leaving = quantity.upper().endswith("S") or code == "ACATO"
    shares = _decimal(quantity.upper().removesuffix("S"))
    if shares <= 0:
        raise ValueError("quantity must be positive")
    if code == "SPR":
        return Activity(day, symbol, "reverse_split", -shares if leaving else shares)
    if code == "SPL" and not leaving:
        return Activity(day, symbol, "split", shares)
    return Activity(day, symbol, "shares_out" if leaving else "shares_in", shares)


def _activity(fields: tuple[str, ...]) -> Activity | None:
    """Convert one row; None means it does not change a share position."""
    at, _process, _settle, instrument, _description, code, quantity, price, amount = fields
    symbol, code = instrument.upper(), code.upper()
    if code == "CIL" and symbol:
        return Activity(_day(at), symbol, "cash_in_lieu", Decimal(0))
    trade = code in {"BUY", "SELL", "BCXL"}
    moves_shares = quantity.strip("0.") or (symbol and code in SHARE_CODES | SPLIT_CODES)
    if not trade and (code in OPTION_CODES or code in CASH_CODES or not moves_shares):
        return None
    if not _SYMBOL.match(symbol):
        raise ValueError(f"{code or 'share'} row has no usable instrument")
    if trade:
        return _trade(_day(at), symbol, code, quantity, price, amount)
    return _share_event(_day(at), symbol, code, quantity, amount)


def _row_key(fields: tuple[str, ...]) -> tuple:
    """Identify a row by its values: descriptions and number formats can differ between exports."""
    def value(parse, raw):
        try:
            return parse(raw)
        except ValueError:
            return raw

    at, _process, _settle, instrument, _description, code, quantity, price, amount = fields
    return (value(_day, at), instrument.upper(), code.upper(), value(_decimal, quantity.upper()),
            value(_money, price), value(_money, amount))


def _disagreements(exports: list[tuple[str, set]]):
    """Yield (problem, symbols) for every two files that contradict each other.

    An export lists everything in its dates, so of two exports the later one repeats every row the
    earlier one has in the dates they share. If it lacks one, a repeated row cannot be told from a
    separate one on those days. When both end on the same day either may be the later one, so they
    conflict only if each has a row the other lacks. An export that ends no earlier and has every row
    of both settles it.
    """
    dated = [(name, rows, {key[0] for key, _copy in rows}) for name, rows in exports if rows]
    for pair in combinations(dated, 2):
        (first, left, left_days), (second, right, right_days) = sorted(pair, key=lambda export: max(export[2]))
        start, end = max(min(left_days), min(right_days)), max(left_days)
        only_left, only_right = ({row for row in rows if start <= row[0][0] <= end}
                                 for rows in (left - right, right - left))
        shared = {row for row in left | right if start <= row[0][0] <= end}
        settled = any(shared <= rows and max(days) >= max(right_days) for _name, rows, days in dated)
        if only_left and not settled and (only_right or max(right_days) > end):
            unclear = {key[0] for key, _copy in only_left | only_right}
            symbols = {key[1] for key, _copy in left | right if key[0] in unclear}
            when = f"{len(unclear)} dates from {min(unclear)} to {max(unclear)}" if len(unclear) > 1 else min(unclear)
            yield (f"{first} and {second}: {', '.join(sorted(symbols))}: different rows on {when}, "
                   "so repeated and separate trades look the same"), symbols


def _without_cancelled_buys(rows: list[Activity]) -> tuple[list[Activity], list[Activity]]:
    """Drop each cancelled buy with the buy it cancels; also return cancellations that match none.

    Robinhood corrects a fill by cancelling it and adding it again at the right price.
    """
    kept, unmatched = [row for row in rows if row.kind != "cancelled_buy"], []
    for row in rows:
        if row.kind == "cancelled_buy":
            buy = replace(row, kind="buy")
            if buy in kept:
                kept.remove(buy)
            else:
                unmatched.append(row)
    return kept, unmatched


def read_activity(paths: list[Path]) -> ActivityFile:
    """Merge exports of ONE account; overlapping date ranges are counted once.

    Identical rows inside one file are separate fills. Across files, the nth copy of a row in one
    file is the same fill as the nth copy in another, so the highest count in any file wins.
    """
    merged: dict[tuple[tuple, int], tuple[str, tuple[str, ...]]] = {}
    exports: list[tuple[str, set]] = []
    read = []
    problems, unreadable, accounts, total = [], set(), set(), 0
    for path in map(Path, paths):
        records, damaged, types = _read_file(path)
        accounts |= types
        if len(accounts) > 1:
            raise ValueError("These rows come from more than one account type; export one account at a time")
        for place, fields in damaged:
            problems.append(f"{place}: wrong number of fields")
            # Its columns cannot be trusted, so distrust every symbol it could refer to.
            unreadable |= {field for field in fields if _SYMBOL.match(field)}
        total += len(records)
        copies, size = Counter(), Counter(_row_key(fields)[0] for _place, fields in records)
        exports.append((path.name, set()))
        for place, fields in records:
            key = _row_key(fields)
            copies[key] += 1
            read.append(((str(key[0]), -size[key[0]]), (key, copies[key]), (place, fields)))
            exports[-1][1].add((key, copies[key]))
    # Oldest day first. A later export can add rows within a day, so the longest list of a day sets its order.
    for _order, row, source in sorted(read, key=lambda item: item[0]):
        merged.setdefault(row, source)
    rows, share_rows, other, days = [], set(), {}, []
    for row, (place, fields) in merged.items():
        symbol, code = fields[3].upper(), fields[5].upper()
        try:
            item = _activity(fields)
            days.append(_day(fields[0]))
            if item is None or item.kind == "cash_in_lieu":
                count, cash = other.get(code, (0, Decimal(0)))
                other[code] = (count + 1, cash + (_money(fields[8]) if fields[8] else 0))
        except ValueError as error:
            problems.append(f"{place}: {symbol or 'no symbol'}: {error}")
            if _SYMBOL.match(symbol):
                unreadable.add(symbol)
            continue
        if item is not None:
            rows.append(item)
            share_rows.add(row)
            if code == "SOFF":  # the row does not name the parent, whose cost partly belongs to these shares
                problems.append(f"{place}: {symbol}: shares from a spin-off; the parent's cost is not reduced, "
                                "so its later results are too low")
    rows, unmatched = _without_cancelled_buys(rows)
    for item in unmatched:
        problems.append(f"{item.symbol}: the cancelled buy on {item.day} matches no buy of that day in these files")
        unreadable.add(item.symbol)
    legs = defaultdict(set)
    for item in rows:
        if item.kind == "reverse_split":
            legs[item.day, item.symbol].add(item.quantity > 0)
    for (day, symbol), added in legs.items():
        if len(added) == 1:
            problems.append(f"{symbol}: the reverse split on {day} lists only the shares "
                            f"{'added' if added == {True} else 'removed'}")
            unreadable.add(symbol)
    for problem, symbols in _disagreements([(name, found & share_rows) for name, found in exports]):
        problems.insert(0, problem)
        unreadable |= symbols
    rows.sort(key=lambda item: item.day)  # stable, so export order survives within a day
    return ActivityFile(tuple(rows), frozenset(unreadable), other, tuple(problems),
                        min(days, default=None), max(days, default=None), total - len(merged))
