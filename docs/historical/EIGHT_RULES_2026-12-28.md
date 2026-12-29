# Which ETF rule is best? A test of all eight, 2026-12-28

## Outcome

None of the eight rules that version 0.29.0 offered for real money can be called best. After costs none was reliably better
than a steady holding of the same average size, and three were reliably worse. One never buys. Breakout looks best, but its
lead can still be chance.

Version 0.30.0 therefore offers four of them and cash for real money. The three worse ones and the one that never buys are
for paper and comparison only.

All numbers here belong to the eight rules as they are in version 0.30.0. The first run, with the rules of 0.29.0, had the same
outcome. In it Breakout on 5-minute bars had +3.4 points (-1.5 to +8.2), and +5.3 (+0.4 to +10.1) at 1 bp, which the
correction for 15 tests did not support.

## Method

The rules, costs and marks were written down before the first result. Every rule ran at its default settings and at every bar
length, through GRANDE's own signal and allocation code, on 2,651 sessions from January 2015 to July 2025. QQQ, TQQQ and SQQQ
inside the day were rebuilt from one-minute Nasdaq futures, as in the [earlier test](RULE_GAP_2026-12-27.md), and joined to official
opening and closing prices. Their hourly moves match the real funds with a correlation of 0.998.

As in a broker session, a fifth of the account goes into the fund, a signal needs a confidence of 0.60 to buy, a holding is kept
overnight for up to two days, and money from a sale waits a day. An order fills at the opening price of the minute in which it
is decided. With fills one minute later Recent move came to -0.2 points instead of -0.9 and Breakout on 1-minute bars to +1.3
instead of +2.0; only what Two averages lost on 5-minute bars could then be chance. On prices with shuffled days the test gave a
false alarm in 5.3 % of 6,500 runs, as it should.

A steady holding is QQQ and Treasury bills in the shares that give the rule's average exposure. Idle money earns bill interest,
which alone made 2.0 % a year. QQQ made 18.3 % and TQQQ 34.3 %, with falls of 35 % and 82 % on the way.

## Results at 2 bps a side

| Rule | Bars | Buys a year | Return a year | Largest fall | Against the steady holding, points a year | First / second half |
|---|---|---:|---:|---:|---:|---:|
| Breakout | 5 min | 449 | +5.3 % | 15 % | +3.0 (-1.9 to +7.9) | +2.0 / +4.1 |
| | 1 min | 574 | +4.4 % | 13 % | +2.0 (-2.7 to +6.7) | +0.5 / +3.5 |
| Day's move | 5 min | 176 | +3.8 % | 14 % | +1.7 (-2.8 to +6.4) | +3.0 / +0.4 |
| | 1 min | 188 | +3.6 % | 13 % | +1.5 (-3.0 to +6.2) | +2.0 / +1.1 |
| Strong trends | both | 0 | +2.0 % | 0 % | it never bought | |
| Recent move (default) | quotes | 622 | +1.2 % | 23 % | -0.9 (-6.0 to +4.1) | -2.9 / +1.0 |
| Morning move | 5 min | 142 | -1.0 % | 27 % | -3.1 (-6.9 to +0.7) | +0.7 / -6.9 |
| | 1 min | 142 | -1.3 % | 25 % | -3.3 (-7.0 to +0.3) | +0.2 / -6.8 |
| Two averages | 1 min | 618 | -1.9 % | 24 % | **-3.8 (-5.2 to -2.4)** | -4.1 / -3.6 |
| | 5 min | 611 | -2.1 % | 31 % | **-3.9 (-6.6 to -1.4)** | -5.2 / -2.7 |
| Three trends | 1 min | 969 | -4.0 % | 35 % | **-5.9 (-7.3 to -4.6)** | -5.4 / -6.5 |
| | 5 min | 659 | -5.3 % | 49 % | **-7.2 (-10.5 to -4.0)** | -7.5 / -6.9 |
| Four votes | 5 min | 547 | -4.9 % | 49 % | **-7.0 (-11.6 to -2.8)** | -7.9 / -6.0 |
| | 1 min | 952 | -5.2 % | 46 % | **-7.4 (-9.2 to -5.7)** | -7.5 / -7.3 |

Brackets hold 95 % ranges from a block bootstrap. Bold results stay below zero after a correction for all 15 tests.
For the rules that may trade real money the corrected p is 0.6 or more, so their results can be chance.

- **Costs decide.** At 1 bp Breakout on 5-minute bars came to +4.8 (0.0 to +9.7), which can still be chance, and only Three
  trends and Four votes on 1-minute bars stayed reliably worse. At 5 bps every rule that trades trailed.
- **Proof takes long.** If Breakout truly earned its 3.0 points, a paper trial would need about 55 years to show it.
- **With $1,000 and at most $100 held,** a year brought +$9 to +$18 (Breakout), +$11 to +$12 (Day's move), -$7 (Recent move),
  -$12 to -$13 (Morning move), -$30 to -$37 (Two averages), -$45 to -$46 (Three trends) and -$42 to -$50 (Four votes),
  without interest.
- **Nights count.** Recent move held a fund on 45 % of the nights, Breakout on 52 to 59 %, Morning move on 56 % and Day's move on
  69 to 71 %. The worst night took $20 of $100 with Recent move, and $30 to $34 with the other three, before 16 March 2020.
  **Compare** sells every evening, so it does not show this.
- **Strong trends** never reached the confidence of 0.60 that a purchase needs; its strongest signal had 0.48.

## Limits

The [limits of the price file](PROFIT_RESEARCH_2026-12-26.md#limits) apply, and earlier tests had already used these years. The default rule
was checked once a minute, not every five seconds. Taxes, the loss stop and the daily limits of a setup are left out. Real fund prices
from October to December 2026 are too few to judge a rule. Other settings than the defaults were not tested.
