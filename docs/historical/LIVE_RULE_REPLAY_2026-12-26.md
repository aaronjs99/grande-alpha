# Real-price check of the live ETF rule and the research rules, 2026-12-26

## Outcome

No rule in GRANDE Alpha 0.24.3 showed an advantage on real prices. The live ETF rule could not be
told apart from chance before costs, and its frequent orders make even small trading costs a steady
drag. The earnings-stock part of the live strategy was not tested, because it needs consensus
estimates recorded before each announcement. Nothing was tuned on these prices.

## Live ETF rule

The rule targets 20% of capital in TQQQ when QQQ has risen at least 0.3% over the session's last two
hours, in SQQQ when it has fallen as much, and otherwise in neither. Regimes were computed as
`data/live_data.py` does and passed to the real `strategy/mixed_portfolio.plan()` at each bar's
open. Orders filled at that same price plus the cost shown. Order caps, the daily loss stop,
settlement delay and the earnings part were left out.

| Real prices | Cost per side | Return on capital | Max drawdown | Orders/day | Mean per session (95% range) |
|---|---:|---:|---:|---:|---:|
| 5-minute, 42 sessions from 2026-10-27 | 0 bps | -4.56% | 8.8% | 10.9 | -10.3 bps (-52 to +26) |
| | 2 bps | -6.28% | 10.0% | 10.9 | -14.6 bps (-57 to +21) |
| 60-minute, 501 sessions from 2024-12-26 | 0 bps | +6.37% | 9.7% | 2.8 | +1.4 bps (-4.2 to +6.8) |
| | 2 bps | +0.58% | 12.9% | 2.8 | +0.3 bps (-5.3 to +5.7) |

- With the same signals moved to shuffled days, 18% of 1,000 trials did at least as well on the
  60-minute prices before costs.
- Results depend on how often the rule is checked. On the 42 sessions, before costs, checking every
  5, 15 and 60 minutes returned -4.6%, +2.5% and +10.4%. Such spread for one rule is a sign of noise,
  not a reason to choose 60 minutes.
- More checks mean more orders, because there is no gap between the buying and the selling threshold.
  One-minute prices for four sessions gave 18 orders a day. The live default checks every five
  seconds, so a live session is likely to use up its approved daily order limit.

## Daily trend rules

`research daily compare` on 4,244 sessions from 2010-02-11 to 2026-12-24, at 5 bps per traded dollar.
The excess is over a constant holding of the same average size, as a difference of log returns.

| Rule | Annual return | Max drawdown | Excess per year | Positive periods |
|---|---:|---:|---:|---:|
| Hold QQQ | +16.9% | 37.1% | | |
| Hold TQQQ | +35.8% | 81.6% | | |
| `qqq_trend` | +7.3% | 30.7% | -4.3% | 0 of 4 |
| `tqqq_trend` | +14.1% | 71.4% | -12.3% | 0 of 4 |
| `tqqq_trend_capped` | +12.6% | 77.9% | -12.9% | 0 of 4 |
| `tqqq_trend_vol` | +13.3% | 45.1% | -7.8% | 0 of 4 |

## Intraday shortlist

`research strategies compare` on the 42 five-minute sessions rejected all four trading rules. On its
29 development sessions, after costs, EMA momentum returned -0.98%, multi-horizon trend -0.87% and
the cost-aware trend -0.04%. Opening-range breakout returned +0.26% and turned negative at twice the
cost.

## Limits

The prices come from Yahoo's unsupported endpoint, whose accuracy and usage rights are unverified.
They exclude dividends and contain no bid or ask. Two months and two years are short samples: these
tests can miss a small real effect, and cannot show that a rule will lose in future.
