# Test of rules that trade rarely, 2026-12-26

## Outcome

None of 30 rules and fixed mixes, taken or adapted from publications, is good enough to risk money on. Most of
them earned something extra before they were published and little or nothing after it. With the
[first search](PROFIT_RESEARCH_2026-12-26.md) and the [test of stock rules](STOCK_RESEARCH_2026-12-26.md) of
the same day, 65 rules have been tested without finding one. Nothing was added to the app, not even for paper
trading.

- Three ways of buying after a dip are the only rules that both programs rate as promising, two of them also
  with 3x funds. Promising means a range above zero over the whole period, before the correction for many
  rules, and some gain since publication. At the tested cost of 0.02 % a side, what is left of them since their
  publication cannot be told from luck. The best one on a 1x fund would need about 37 years of paper trading to
  prove itself if its whole gain since 2000 went on, and about 69 years at its gain since publication.
- One rule, accelerating dual momentum, met every mark that was written beforehand in the first program. It was
  marked down after the result was known; the reasons are given below.

Rules, costs and pass marks were written down before the first result. To pass, the range had to stay above zero
after a correction for the number of rules, and the gain had to hold in both halves of the time, since
publication, at twice the cost, without the ten best trades or months, and in another market or period.

For each of the three parts a second program was written from that text and run before its author opened the
first one's code. Its author already knew the first results. Both programs give nearly the same figures. This
record uses the second program's figures and says where one comes from the first program only.

## How to read the tables

- Figures are percentage points a year above a constant holding with the same market exposure.
  - First table: the same fund and Treasury bills, with the same average amount in the fund.
  - Second table: a mix of SPY and Treasury bills that moves with the market as much as the rule does, for
    example 57 % SPY for the put-writing fund. For the two rules on SPY itself it is their average amount of SPY.
  - Third table: the rule's own funds in their average shares, and for sectors and countries all of them in equal
    parts. The fixed mixes are compared with SPY at equal risk instead.
- Brackets hold 95 % ranges from a block bootstrap, without a correction for the number of rules tested. After
  a correction for all 65 rules only the range of the trend rule in the last table stays above zero, and that
  rule gained only in the rebuilt years before 2008. That of accelerating dual momentum does so only with some
  settings of the bootstrap.
- "Since" starts after the publication: in the next January in the first two tables, mostly in the next month
  in the third.
- Costs are 1 to 10 bps a side by fund (1 bp is 0.01 %), and for bitcoin 1 % before 2018 and 0.5 % until January
  2024. Taxes are left out; all gains of the first table would be short-term.
- Calendar rules trade at the close. Rules that need closing prices trade in the next session, the dip rules and
  the month-end shift at its open. Sale money can be used one session later and earns nothing until then; other
  idle money earns Treasury bill interest. For the dip rules the money must be free before the signal is final,
  so the tested timing is only nearly possible.
- Two parts are simpler. The country rule until 1996 and the trend rule until early 2008 trade at the same
  month-end prices that give the signal, which is not possible. For the trend rule this matters, because its gain
  lies in those years. The mixes are reset at month-end prices without a wait.
- The rules trade far less than the live rule: from one purchase that is simply held to about 110 small orders a
  year for the country rule. The rule on closes near the day's low makes about 40 purchases and 40 sales a year
  with all the money.

## Dips and calendar days

SPY from 1994 and QQQ from 2000, to December 2026. "Uptrend" means a close above the average of the last 200
closes. The RSI runs from 0 to 100 and is low after falls. The VIX is the swing that option prices expect of the
S&P 500 over the next 30 days. "Near the day's low" means in the lowest fifth of the day's range. That rule holds
for one session, the other dip rules until prices have recovered.

| Rule | SPY | QQQ | SPY since | QQQ since |
|---|---:|---:|---:|---:|
| Two-day RSI below 5 in an uptrend | +1.9 (0.4 to 3.5) | +1.7 (0.2 to 3.3) | +0.7 | +1.2 |
| Close near the day's low | +1.9 (-0.9 to 4.8) | +5.8 (1.2 to 10.8) | -0.4 | +3.4 |
| Lowest of seven closes in an uptrend | +2.3 (0.3 to 4.5) | +2.9 (-0.2 to 5.9) | +0.3 | +0.7 |
| High VIX in an uptrend | +1.0 (-1.3 to 2.9) | +1.1 (-1.2 to 3.5) | -0.9 | +0.2 |
| Turn of the month | +0.3 (-1.9 to 2.6) | +0.6 (-3.0 to 4.3) | -0.5 | +0.2 |
| Day of a Federal Reserve decision | +0.7 (-0.5 to 2.0) | +1.2 (-0.8 to 3.1) | -0.9 | +0.2 |
| Day before a holiday | -0.4 (-1.3 to 0.4) | -0.6 (-1.7 to 0.5) | the same | the same |
| Month-end shift between stocks and bonds | +1.6 (-0.5 to 3.9) | -0.8 (-4.8 to 2.8) | one year | one year |

None of the ranges since publication lies above zero. Holding the fund with all the money on a few days swings
more than a small constant holding, and four of the rules also pick wild days. Against a mix of the same fund and
Treasury bills that swings as much, no range of the whole period lies above zero either.

A gain in this table does not mean more money than plain holding, because the rules are in the fund on only 3 to
30 % of the days. Over the whole period only the second rule on QQQ made more than SPY (9.8 % a year, SPY 8.1 %,
QQQ 8.4 %). Since 2014 it made 8.4 %, QQQ 18.0 %.

Four of the rules were also tested with 3x funds, which move about three times as much as their index each day.
They gained more and fell further, but in the years in which those funds existed none can be told from zero. The
second rule with TQQQ gained +13.6 (-0.4 to 28.0) since 2000 with the planned simulation of the years before 2010,
and fell by 90 % at worst. With a corrected simulation, made after the results were known, it gained +18.7 (5.3 to
33.0) and fell by 81 %.

Buying QQQ after a close near the day's low looks best and has four weaknesses:

- On 11 other index funds since 2014 the same rule trailed by 3.4 points a year (-6.1 to -0.9), and gained nothing
  reliable even before costs. Almost half of the gain on QQQ came in 2000 to 2002; from 2003 on it is +3.6
  (-0.2 to 7.6).
- It hangs on the time of the order. With minute prices from 2015 to 2025 it gained 3.7 when it bought at the
  next open, as in the table, and 0.6 when it decided at 15:50. Neither can be told from zero.
- It hangs on the cost. The table charges 2 bps a side. At 0.5 bps, near what Robinhood reports for small orders
  in TQQQ and SQQQ, the gain is +7.7 (3.1 to 12.8), and +5.2 (0.5 to 9.8) since 2014. After a correction for 59
  rules the range since 2000 then stays just above zero. The rule would still not pass, because it did not work
  on the other funds. What a small order costs at the open was not measured.
- With TQQQ it made 24.2 % a year since 2014, but a constant mix of QQQ and TQQQ that swings as much made 24.4 %.

## Selling insurance against falls

The first four rows start in 2006, the fifth in 2000, put-writing in 1996 and covered calls in 2002. A
put-writing fund sells insurance on the S&P 500 and keeps the premium. A covered-call fund holds the stocks and
sells away part of their further gains; JEPI does this in part.

| Rule | Points a year | Since publication |
|---|---:|---:|
| 20 % in a fund that bets on a calm market (SVXY), always | +0.2 (-1.9 to 2.1) | -1.4 |
| The same, only while VIX futures cost more than the VIX | +1.8 (0.4 to 3.2) | +0.2 |
| The same, only while expected swings exceed recent ones | +1.7 (-0.3 to 3.5) | -0.1 |
| SPY only while the VIX is below its three-month version | -1.3 (-4.6 to 2.5) | -2.9 |
| SPY weighted by the price of insurance, monthly | -0.6 (-4.1 to 3.1) | -0.8 |
| Put-writing fund (PUTW, now WTPI) | +0.9 (-1.1 to 2.7) | -1.3 |
| Covered-call fund (PBP) | -1.3 (-3.5 to 0.6) | -1.4 |
| JEPI, since May 2020 | +0.1 (-3.6 to 3.7) | the same |

Two rows are close calls. The mark written beforehand asked them to beat both the mix of SPY and Treasury bills
and the same fund held all the time. Against the fund the second row gained +1.2 (-0.2 to 2.5) and the third +1.3
(0.2 to 2.6).

- **Second row.** With funds twice as strong and half the money it beats both comparisons over the whole period.
  Since March 2018, when SVXY got its present form, it trails SPY and Treasury bills by 0.8 with either fund.
- **Third row.** It beats the fund but not reliably the mix. Its lead over the fund is gone when recent swings
  are measured over 5, 21 or 42 days instead of 10, or without the ten best months.

Such funds can lose most of their value in a day or two. On 5 and 6 February 2018 SVXY, then twice as strong as
today, fell by 88 %. On 5 August 2024 it fell by 21 % and the stronger SVIX by 39 %. A day like October 1987 would
cost today's SVXY an estimated 65 to 100 %, or 13 to 20 % of an account with 20 % in it. The second rule was out
of the fund on those days of 2018 and 2024, but in it on 3 of the 15 worst days since 2006. The ranges in the
table cannot show a day worse than those, so they look safer than they are.

Funds that pay out option income trailed SPY, dividends included:

| Fund, since | Fund a year | SPY a year |
|---|---:|---:|
| PUTW/WTPI, 2016 | 8.0 % | 14.9 % |
| PBP, 2007 | 5.2 % | 10.9 % |
| XYLD, 2013 | 8.2 % | 14.1 % |
| JEPI, 2020 | 11.0 % | 16.6 % |

They also carry less risk than SPY. None of them reliably beat SPY and Treasury bills with the same market
exposure.

## Across markets, and fixed mixes

| Rule | Tested from | Points a year | Since publication |
|---|---:|---:|---:|
| Three US sectors with the best returns of the last 1 to 12 months | 1927 | +1.5 (0.2 to 2.7) | -0.4 |
| Three of 16 countries with the best last six months | 1975 | +1.7 (-0.2 to 3.7) | 0.0 |
| Trend: stocks, bonds, gold, commodities, currencies, each held only while its last year beat Treasury bills | 1972 | +1.5 (0.7 to 2.2) | -0.2 |
| Accelerating dual momentum | 1991 | +6.1 (2.6 to 9.9) | +2.0 (-1.9 to 6.3) |
| Vigilant asset allocation: the best of four stock and bond funds, or safer bonds if one of them is weak | 2004 | +2.5 (-1.7 to 7.1) | -1.5 |
| Bitcoin while above its ten-month average | 2011 | +13.9 (-0.2 to 27.8) | see below |
| Mix: 60 % stocks, 40 % bonds | 1962 | -0.7 (-1.8 to 0.4) | -0.8 |
| Mix: 55 % stocks, 45 % long Treasuries (known as UPRO and TMF) | 1962 | -0.7 (-2.8 to 1.5) | -7.9 |
| Mix: stocks, long Treasuries and gold | 1973 | -0.9 (-4.9 to 3.1) | +1.4 |
| Mix: 60/40 with 20 % trend funds | 1973 | +1.7 (0.0 to 3.3) | -2.0 |

All four mixes borrow to reach the risk of SPY. The borrowing is inside 3x funds; no margin loan is used.

- **The trend rule** missed only one mark, the gain since publication: -0.2, or +0.1 with another way of averaging
  the comparison. With real funds since 2008 it made +0.1 (-1.2 to 1.5). Its gain lies in the years before, which
  were rebuilt from indices.
- **Accelerating dual momentum** adds up the returns of the last one, three and six months, for SPY and for
  foreign small companies. It holds the one with the higher sum, or long Treasuries if both sums are negative.
  The correction for many rules holds only with some settings, and years that had been counted as unseen had
  been used by the rule's author, who chose it from many versions. Since publication it is ahead of its own
  average mix with the month-end signal, but behind it on 18 of 21 possible signal days of the month, and behind
  SPY on all 21. From March 2018 the month-end version made 10.5 % a year, SPY 13.8 %.
- **Bitcoin.** Without the ten best months the gain is gone. Since 2018 it is about +8 with the month-end signal
  and -0.4 on average over 21 signal days. The rule trailed on three other coins, and its largest fall was 84 %.
- **The mix with gold** was ahead of SPY in the second half of the period and behind it in the first. Since 2000
  the 95 % range, from the first program, is -3.8 to +7.8. It lost much less than SPY in 2000 to 2002 (5 %
  against 38 %) and from November 2007 to February 2009 (20 % against 51 %), but more in 2022 (27 % against
  18 %). The other mixes also lost less in the two long falls and more in 2022.
- **The mix with trend funds** owes its gain to a trend series rebuilt for the years before March 2007. With real
  trend funds since then it is -0.8 (-3.1 to 1.4).

## Limits

- Funds were rebuilt from indices, futures and bond yields for the years before they existed. The largest gains
  often fall in those years.
- The second programs mostly used the price files that the first ones had downloaded. Main series were compared
  with a second source where one was free.
- Minute prices cover only the Nasdaq from 2015 to July 2025, and their origin is unverified.
- Several original papers and books were not read; their rules come from public descriptions.
- Checks added after results were known are weaker evidence: the 11 other funds, the signal days, the cost of
  0.5 bps, the funds twice as strong, and the mix that swings as much.
- A range that includes zero is not proof of zero. A small true advantage could have been missed.
