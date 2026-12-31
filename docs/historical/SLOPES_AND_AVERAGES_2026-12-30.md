# Four standard trading rules beside the present one, 2026-12-30

## Outcome

Of four new rules one may be offered for real money: **Day's average**. **Speed**, **Speeding up** and **Back to average**
buy sooner, but lost reliably against a steady holding of the same average size. They are for paper only.

"May be offered" means not reliably worse, the standard of the [test of eight rules](EIGHT_RULES_2026-12-28.md). It does not
mean that the rule earns money. In other years, 2010 to 2014 and since July 2025, Day's average trailed too.

## Why the first purchase takes time

The two hours are how far GRANDE looks back, not how long it waits. It waits 30 minutes to measure how much QQQ swings, so no
rule can buy before 10:00. After that Recent move needs a move of 0.30 %. On half of the days it had one by 10:03, on three of
four by 10:36, and on 3 days in 100 it had none. Looking back a shorter time did not bring it sooner. A smaller move would, with
more purchases and a lower result, but version 0.31.0 treats every setting under 0.30 % like 0.30 %. Starting after 10 instead
of 30 minutes would bring the usual first reason from 10:03 to 9:50, without a gain (-1.3 instead of -0.9 points).

## The rules

All use the QQQ price of each full minute. They buy TQQQ for up and SQQQ for down.

- **Speed**, the first derivative: the slope of the last 30 minutes. Buys at 0.15 % in half an hour, sells when it turns.
- **Speeding up**, the second derivative: buys at the same speed while the move gets faster, sells when it slows.
- **Back to average**, Bollinger bands: buys 2 standard deviations away from the 20-minute average, sells back at it.
- **Day's average**: buys when QQQ is 0.15 % above or below its average since the opening, sells when it crosses it.

## Results at 2 bps a side, 2,651 sessions, January 2015 to July 2025

| Rule | First reason to buy | Days without | Buys a year | Return a year | Largest fall | Against the steady holding, points a year | First / second half | Nights held | $1,000 with $100 held, a year |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Day's average | 10:02 | 0.6 % | 719 | +6.6 % | 10 % | +4.1 (-0.5 to +8.9) | +4.0 / +4.2 | 57 % | +$5 |
| Recent move (default) | 10:03 | 3.1 % | 622 | +1.2 % | 23 % | -0.9 (-6.0 to +4.1) | -2.9 / +1.0 | 45 % | -$7 |
| Speed | 10:00 | 0.4 % | 1,076 | -4.1 % | 37 % | **-6.1 (-9.1 to -2.9)** | -4.6 / -7.5 | 6 % | -$51 |
| Speeding up | 10:06 | 0.7 % | 1,098 | -5.6 % | 46 % | **-7.7 (-9.8 to -5.4)** | -7.4 / -8.0 | 1 % | -$54 |
| Back to average | 10:09 | 0.0 % | 1,128 | -6.4 % | 53 % | **-8.5 (-10.6 to -6.2)** | -9.6 / -7.3 | 0 % | -$56 |

Brackets hold 95 % ranges. Times are the middle of all days, for an account that holds nothing. The other live rules: Breakout 10:34
(1 minute) and 10:45 (5 minutes), without a reason on 7 and 9 % of the days. Day's move and Morning move about 15:30, without on
26 to 30 % and 44 %.

- **Costs decide.** Without costs all four were above zero. At 1 bp Speed came to -1.7 (-4.7 to +1.5) and Day's average to +7.1
  (+2.5 to +11.9). At 5 bps all lost, Day's average -4.6 (-9.2 to +0.2).
- **Day's average is not proven.** About 136 rules and variants have now been tried on these years, and its lead does not survive
  that count. Half of it came from 5 days. In the other years it had -1.7 (-7.5 to +4.3), since July 2025 -8.6 (-20.8 to +4.2).
  Filled one minute later it had +3.1, without nights +0.8. The idea is also known, so it was no blind pick.
- **With $1,000** its worst year was -$34 and its largest fall $118. Recent move had -$104 and $207.

## What the sliders may say

For 189 slider positions the app can show the past result beside the slider. The numbers mainly show costs: positions that buy
less lost less. For Recent move the largest lead over the present setting was 2.9 points, and chance alone gives about 3.1.
Speed gained up to 7.5 points by buying less than a third as often, but no position of it was reliably above the steady holding.
One of Day's average was, by a little (+0.7 to +10.5), too little for that many tries. So no position is recommended.

## Checks and limits

The rules and the verdict were written down before the first result. Written the way GRANDE runs its rules and fed through its
own code, they gave the same signals as the test in all but 404 of a million minutes, all exact ties, and its own planner the
same orders in every stretch compared. A second small simulator agreed on all but a few orders at such ties. Checks every five
seconds with lost, late and wide prices changed at most about one signal in a hundred. Shuffled days gave 4.5 % false alarms, as
they should. The present rules gave their published figures.

Not tested: trading at night with the new rules, taxes, loss stop, real spreads, and a start in the middle of the day. Day's
average needs the opening: started more than 15 minutes late, it waits for the next day. Minute prices of the funds are rebuilt
from Nasdaq futures. Past years say nothing certain about the next one.

## Independent check

A second program, written without the first one, computed the four new rules again from the same prices. It agrees within
rounding, and the verdicts stay the same:

| Rule | Against the steady holding, points a year | First / second half | $1,000 with $100 held, a year | Worst year | Largest fall |
|---|---:|---:|---:|---:|---:|
| Day's average | +4.1 (-0.5 to +8.8) | +4.0 / +4.1 | +$5.12 | -$34 | $118 |
| Speed | -6.1 (-9.1 to -2.9) | -4.6 / -7.5 | -$51.53 | -$93 | $548 |
| Speeding up | -7.7 (-9.7 to -5.5) | -7.4 / -8.0 | -$53.97 | -$108 | $574 |
| Back to average | -8.5 (-10.6 to -6.3) | -9.6 / -7.3 | -$55.29 | -$92 | $594 |

Its ranges differ by at most 0.2 points. One slider position lies on the border: Speeding up with 120 minutes and 0.45 % is
"worse" here with -8.4 to 0.0, and would be open with the +0.1 of the check. Both programs read the same rebuilt minute prices,
so the check finds errors of calculation, not of the prices.

## In GRANDE

The rules are in [slopes.py](../../scripts/strategy/slopes.py), all of these numbers in
[past_years.py](../../scripts/strategy/past_years.py). Exact ties count as no direction. GRANDE's own rules were compared with those
of the test on made-up prices: of 165,960 signals 24 differ, all of them such ties.
