# Test of the earnings rule and of stock picking, 2026-12-26

## Outcome

None of 15 rules reliably beat an index fund held with the same market exposure: not the live earnings
rule, not seven other earnings rules, and not seven published ways to pick stocks. Together with the
[search over 20 rules](PROFIT_RESEARCH_2026-12-26.md) of the same day, 35 rules were tested and none is
good enough to risk money on.

"Not reliably" is not proof of zero. The test covers seven years. For an 80 % chance of passing the mark for
the whole period alone, a rule would have needed a true advantage of 9 to 42 points a year, depending on how
much it swings.

Every rule and pass mark was written down before the first result. A second program was then written from
that text, without sight of the first one's code. Both reach the same verdict for every rule. The figures
below include the second program's corrections. Checks added after results were known are weaker evidence:
the 21 starting days, the 2.8 %, the share counts for the high-turnover rule and the simulated prices.

## What the live earnings rule does

- It needs an analyst estimate that was saved before the report, the reported result, and an entry of that
  report with `data earnings import-event`. Without the entry it never buys a stock.
- With the example limits it buys if the result beats the estimate by at least 1 % of the share price and
  the price has risen by at least 0.2 % since the report. Only 3.7 % of the reports of the 1,000 most
  traded stocks beat the estimate by that much.
- It sells if the price falls back or the report is more than three days old. A trade lasted 1.6 sessions
  on average.
- All stocks together stay under 40 % of the account, because GRANDE treats all stocks as one sector.

$1,000 became, from October 2019 to November 2026, after trading costs and before tax:

| | $1,000 became |
|---|---:|
| Live earnings rule, idle money in T-bills | $1,334 |
| SPY and T-bills with the same market exposure | $1,312 |
| T-bills only | $1,231 |
| SPY | $2,729 |
| QQQ | $3,633 |

On average only 8 % of the money was in stocks. Without interest on the idle money, as at Robinhood without
Gold, $1,000 would have become $1,102. The rule gained until March 2023 and lost most of that advantage
afterwards. At twice the trading cost, or without its ten best trades, it did worse than the same exposure in
SPY.

**The rule was tested with two price checks a day, not every five seconds as in the app.** A public set of
minute prices of US stocks exists, but without a clear licence, and it was not used. On simulated prices,
more checks raised the yearly cost from 1.5 to between 2.6 and 3.6 points. Whether the result then gets better
or worse depends on how the prices are simulated.

**Added on 2026-12-27.** From 0.27.0 the live rule keeps a stock until its rise since the report is gone, buys another
one only with what the holdings leave, no longer sizes a stock by that rise, and buys only below 80 % of the volatility
limit. This was changed to end needless orders, which a test with two checks a day hardly sees. The same test gives +1.5
points against the market (-2.4 to +5.4) and +1.6 against the same stocks (-2.2 to +5.4), or +0.4 and +0.5 at twice the
cost. That is still no clear advantage.

## Method

- The test uses 27,788 reports of the 1,000 most traded US stocks for the live rule, and up to 73,657 reports
  of the 3,000 most traded for five others. The stock-picking rules use prices of the 1,000 most traded.
  Stocks that were delisted later are included.
- Estimates are the Zacks figures that a public DoltHub archive saved about once a week. The last one before
  each report was used. Release times come from filings with the SEC, or for about one in ten from a calendar.
- A side cost 3, 6 or 15 bps, by trading volume, about twice what Robinhood's execution reports show. Sale
  money waits a day, and idle money earns the T-bill rate. Taxes are left out.
- "Against the market" compares with SPY and T-bills at the same market exposure. "Against the same stocks"
  compares with all stocks the rule could have picked. Both are percentage points a year with 95 % intervals
  from a block bootstrap.
- To pass, both 95 % ranges had to lie above zero: in the whole period after a correction for 15 rules, and in
  each half. Both advantages also had to stay positive at twice the cost, one session later, without the ten
  best trades and among the more liquid stocks alone, with at least 100 trades.

## Results

The ranges here are not corrected for the number of rules; the pass mark is.

| Earnings rule | Against the market | Against the same stocks |
|---|---:|---:|
| Live rule | +0.5 (-4.1 to +4.7) | +0.5 (-3.9 to +4.7) |
| Live rule, reports up to 20 days old | +0.1 (-7.0 to +7.2) | +0.6 (-5.9 to +7.0) |
| Largest surprise against analysts, held 60 sessions | +5.8 (-7.0 to +19.6) | +11.6 (+3.8 to +19.8) |
| Largest growth in earnings against a year ago | +1.3 (-6.5 to +9.2) | +6.1 (+0.2 to +11.8) |
| Largest price rise on the report | -3.4 (-16.5 to +9.8) | +3.0 (-6.3 to +12.5) |
| Earnings and revenue both strong | +3.2 (-2.8 to +9.3) | +7.3 (+0.2 to +14.0) |
| Earnings and price rise both strong | -4.9 (-14.4 to +3.8) | +0.5 (-6.4 to +7.0) |
| Held through the expected report, from 2023 | -0.4 (-15.3 to +14.6) | +5.1 (-11.1 to +20.9) |

| Stock-picking rule, 20 stocks | Against the market | Against the same stocks |
|---|---:|---:|
| Winners of the last year | +4.7 (-18.2 to +26.1) | +14.1 (-7.5 to +35.0) |
| Near the 52-week high | +2.3 (-3.6 to +8.1) | -1.0 (-9.3 to +7.6) |
| Low volatility | -3.2 (-14.1 to +6.7) | -6.7 (-18.5 to +5.3) |
| Losers of the last month | -14.3 (-34.1 to +7.4) | -1.8 (-23.0 to +19.8) |
| Winners of the last month with high turnover | -4.1 (-25.4 to +17.2) | +3.8 (-16.7 to +25.1) |
| Low volatility, then winners, from 2021 | +2.7 (-7.1 to +12.1) | +5.6 (-3.8 to +15.3) |
| Winners after market effects, from 2021 | +2.2 (-10.7 to +14.9) | +7.6 (-5.0 to +20.3) |

- **Largest surprise against analysts** shows the clearest sign of real information: the best tenth of the
  reports beat the average stock by 2.8 % before costs over 60 sessions. New data would have to confirm it. The
  average stock trailed SPY, which used up much of that. The test as planned gave +7.1 and +12.7 points, but
  the starting day alone moves the first figure between -1.3 and +13.5, so the table shows the average of 21
  starting days. The rule fell by 48 % at worst. A paper trial would need decades to confirm it, so none was
  built.
- **Growth in earnings**, alone or with revenue: random picks from the same reports also gained about 2 points
  against the same stocks, so that part comes from the kind of stock and not from the rule.
- **Winners of the last year** turned $1,000 into $2,937, a little more than SPY. Without its ten best trades
  it was $1,236. It fell by 60 % at worst.
- **Low volatility** made only 64 trades, fewer than the 100 that the plan asked for.

## Limits

We found no free prices from before September 2018 with all delisted stocks, so nothing earlier was tested. The
app's spread limit, dollar caps, daily loss stop and one-hour expiry are not in the test, nor is the limit of
the free earnings key, which covers about a dozen stocks a day. 302 of the 3,916 holdings of the stock-picking
rules have no second price source. Counting the 20 rules of the other search would make the pass mark stricter.
