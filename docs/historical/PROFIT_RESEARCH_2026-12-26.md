# Search for a better rule, 2026-12-26

## Outcome

None of the 20 rules tested earned more than simply holding an index fund, with enough certainty to risk
money on it. The live ETF rule showed no advantage over ten years. One idea, a small layer on a held QQQ
position, is weakly promising. The dependable gains are few orders and interest on idle cash. Holding
longer than a year also lowers tax, but only if there is a gain.

Every rule and pass mark was written down before its first result, and a second program was written from
that text without sight of the first one's code. The figures below include the second program's
corrections. Checks added after results were known are weaker evidence: the reported order cost, the
results since 2009, from 2010 or without 2000-2002, and the six check times.

## Method

- A rule is compared with a constant holding of the same average size, not with cash. Otherwise any rule
  that holds stocks looks good in a rising market.
- Decisions use only prices known at that time and fill at the next price. Costs are per side.
- Ranges are 95 % intervals from a block bootstrap. "Points" are percentage points a year.
- Daily prices: the Nasdaq-100 since 1986 and seven other markets. The 2x and 3x Nasdaq funds are
  simulated before they began in 2006 and 2010.
- Minute prices: Nasdaq futures from January 2015 to July 2025, from which QQQ, TQQQ and SQQQ inside the
  day were rebuilt. They match real hourly fund prices with a correlation of 0.998 or more. The other
  Nasdaq years (2010-2014 and after July 2025), the S&P 500, the DAX and the FTSE come from free index
  files without a formal licence.

## Rules that decide within the day

2,655 sessions, 2 bps per side unless stated.

| Rule | Against the same average holding |
|---|---:|
| Live ETF rule, checked every 5 minutes | -7.2 (-14.4 to -0.8); before costs +1.8 (-5.4 to +8.2) |
| Live ETF rule, every minute, in a cash account | -5.5 (-9.0 to -2.1) |
| First half hour predicts the last, QQQ | -11.4 (-14.8 to -7.6) |
| Return to 15:30 predicts the last half hour, QQQ | -8.5 (-11.6 to -5.1) |
| Opening-range breakout, QQQ | -4.0 (-9.1 to +1.4) |
| Only overnight, QQQ since 1999 | -4.0 (-8.6 to +0.5); it trails holding QQQ since 2009 even without costs |
| Only by day, QQQ since 1999 | -17.9 (-22.6 to -13.3) |
| Noise-area momentum, QQQ | +3.4 (-0.6 to +7.7) |
| Noise-area momentum, all money in TQQQ or SQQQ | +23.6 (+12.2 to +35.6); on other Nasdaq years +7.2 (-7.2 to +21.3) |
| Noise-area layer: a third of the money, on top of 1/2 QQQ and 1/6 TQQQ | +6.2 (+2.5 to +10.2); on other Nasdaq years +4.9 (+0.5 to +9.3) |

With 3x funds, the opening-range breakout came to +5.4 (-9.8 to +20.8), which can be chance. The
last-half-hour, overnight and day-only rules came to between -4.0 and -25.9.

The noise-area rule buys when the price leaves the range that is usual for that time of day. It failed
on the S&P 500 after April 2024, the DAX and the FTSE. The layer looks best only when checked exactly on
the hour and half hour: averaged over six check times it gains about 3.5 points for 2010-2026, 1.6 since
May 2024, and nothing at 5 bps. It would fall about as far as QQQ. If the layer truly earned 5 points, a
paper trial would need about 13 years to show it, so none was built.

## Rules that decide by the day or month

200-day and 10-month averages, 12-month momentum, volatility scaling, constant 1.5x and 2x funds and
dual momentum: none was reliably better. Without 2000-2002, all eight timing rules trailed a constant
holding on the Nasdaq-100. From 2010, they trailed it in all eight markets. Constant leverage adds risk,
not skill.

| Held since March 1999, rest in T-bills | Return a year | Largest loss |
|---|---:|---:|
| 50 % QQQ | 6.9 % | 54 % |
| 75 % QQQ | 8.9 % | 71 % |
| 100 % QQQ | 10.5 % | 83 % |

Even with dividends, QQQ needed almost 15 years to regain its peak of March 2000.

## Costs

- Robinhood's own execution reports put the cost of orders under $1,000 at about 0.3 to 0.6 bps per side
  for TQQQ and SQQQ. The 2 bps above are cautious; at the reported cost the live rule gained or lost
  nothing that can be told from zero.
- A cash account reuses sale money on the next day, which limits the live rule to about ten orders a
  day. For orders of 20 % of the account, that costs about $15 to $30 a year per $1,000 at the reported
  cost. (Corrected on 2026-12-27: the first version said $10 to $17.)
- Limit orders did not lower the cost of small orders. Avoiding the first and last five minutes would
  change little, because the live rule sends under 4 % of its orders then.
- Idle cash in a T-bill fund earned about 4 % at the time, or about $32 a year per $1,000 if 80 % of the
  account is idle. GRANDE ended a session when it found such a fund; from 0.25.0 it leaves SGOV and BIL
  alone.

## Limits

The origin and licence of the futures file are unverified, and its years have been studied by many
authors. Taxes are left out. A long slow fall as in 2000-2002 would favour the trend rules again. The
earnings-stock part of the live strategy is not covered here; a
[separate test](STOCK_RESEARCH_2026-12-26.md) of the same day covers it.
