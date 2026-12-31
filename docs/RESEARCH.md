# Research and evidence

No included rule has shown an advantage. Tests up to December 2026:

- [All eight ETF rules](historical/EIGHT_RULES_2026-12-28.md) on ten years of prices: none reliably better than a steady holding,
  three reliably worse.
- [Slopes and averages](historical/SLOPES_AND_AVERAGES_2026-12-30.md), four more rules at 140 settings, on the same years: three
  reliably worse, Day's average not proven.
- [The default rule](historical/RULE_GAP_2026-12-27.md) on the same years, and
  [on real prices of 2026](historical/LIVE_RULE_REPLAY_2026-12-26.md): no advantage.
- [Other rules](historical/PROFIT_RESEARCH_2026-12-26.md) on ten years of minute prices and forty years of daily prices: none to
  replace it with.
- [The earnings rule and 14 other stock rules](historical/STOCK_RESEARCH_2026-12-26.md) on seven years of reports: no reliable
  advantage.
- [30 rules that trade rarely](historical/LOW_TURNOVER_RESEARCH_2026-12-26.md), such as buying dips: none.
- [Gains for small accounts](historical/SMALL_ACCOUNT_RESEARCH_2026-12-26.md): two small ones, neither a trading rule. One is a
  Treasury-bill fund for idle cash. The other, accepting buyback offers by hand, was not tried at Robinhood.

Stocks and ETFs have separate limits; missing data leaves that part in cash.

## Data contracts

Record an earnings observation with the symbol, announcement time, actual result, the consensus
value available **before** the announcement, source, and capture time. A later consensus revision
is not valid preannouncement evidence. A provider response may be cached, but a refetch is a new
observation, not a replacement for the original. The Alpha Vantage collector uses a local request
budget; it cannot establish whether an endpoint or field is available under a particular account.

Historical simulations must distinguish actual broker-observed quotes from generated bars,
delayed data, and synthetic fixtures. Preserve source timestamps, exchange timezone, bid/ask,
corporate-action adjustment, and licensing constraints. The `cash_t1` sandbox keeps unsettled sale
proceeds in equity but does not make them available for immediate re-entry. Simulation fills are
not evidence of broker fills.

## Evaluation

Freeze strategy rules and order-sizing assumptions before evaluating a holdout. Replay with the
same market window, quote freshness, order route, spread, slippage, delay, partial-fill, and
settlement assumptions that the proposed runtime uses. Separate development and later chronological
holdout periods; report failures as well as passes. Paper simulation measures software behavior and
operational handling, but cannot prove future profit or exact live fill prices.

Legacy Evidence Lab certificates are retained as historical research records. They are not a
mandatory profit gate for the mixed live route. Independent technical checks for broker permission,
exact approval, risk limits, durable recovery, and executable data remain necessary. Crypto Agent Desk material remains exploratory; it is not part of the mixed
stock/ETF execution route.

## Strategy comparison

**Practice → Compare rules** takes Alpaca's free delayed SIP history (**Get prices**) or an existing JSON cache (**Open file…**). Alpaca downloads
native 1m or 5m QQQ/TQQQ/SQQQ bars for up to 60 calendar days of completed regular sessions.
It requests split-adjusted prices (not dividend-adjusted), follows every pagination token,
bounds response sizes and retained data, and streams cache writes to an atomic replacement. A
failed or cancelled write does not publish partial history. Sparse/misaligned symbols are
rejected; gaps and zero-volume rows remain visible to the existing quality checks rather than
being interpolated.

The free plan excludes the latest 15 minutes; GRANDE leaves a 16-minute margin and does not
use delayed history as a live quote feed. No provider response sets research-use, redistribution
or live-approval flags. Generic OHLCV history remains exploratory rather than exact quote or
licensed Evidence Lab input. The [user guide](USER_GUIDE.md#download-minute-level-history) has the steps.

Input requires aligned QQQ/TQQQ/SQQQ OHLCV bars, a matching content hash, regular calendar
sessions, and at least 30 trading days at 1m or 5m cadence. Outside-session and off-grid bars
are rejected. Empty, all-zero-volume closing stamps in old chart caches are excluded explicitly;
the report records original and normalized hashes and the excluded count. Source files are
preserved. Other missing volume remains a limitation. The headless equivalent prints the same report:

```powershell
.\grande.ps1 cli research strategies compare --dataset path\to\historical-cache.json
```

The comparison runs every rule that can read these bars, or one [profile](CONFIGURATION_CLI.md#etf-profiles)
against cash. There is no parameter optimization. All use the
same virtual money, costs, caps, settlement, exits and timing. Illustrative defaults are $1,000
starting cash, at most $100 per entry, 40% exposure, 0.5% stop-risk budget, 2% daily loss pause,
and a 15% annualized volatility target. These are research assumptions, not live limits.
All active rules take QQQ observations. Bullish and bearish signals select TQQQ and SQQQ.
Stops, size and holding time [differ in paper and live](USER_GUIDE.md#comparison-paper-and-live).

| Profile | Name | Signal | Real money |
| --- | --- | --- | --- |
| `cash` | Cash | Zero ETF target. In a mixed account the earnings allocation is independent. | Yes |
| `qqq_momentum` | Recent move | Rolling return over up to 120 minutes by default. Weak moves may keep a holding but cannot open one. | Yes, also [at night](USER_GUIDE.md#at-night). Often holds overnight |
| `day` | Day's average | Distance from the average of all one-minute closes since the opening. | Yes. Often holds overnight |
| `speed` | Speed | Slope of a line through the last 30 one-minute closes, the first derivative. | No, reliably worse than a steady holding |
| `bend` | Speeding up | The same slope while a curve through the closes bends the same way, the second derivative. | No, reliably worse |
| `band` | Back to average | Two standard deviations from the 20-minute average, against the move. | No, reliably worse |
| `ema_momentum` | Two averages | Fast and slow exponential averages, confirmed by recent momentum. | No, reliably worse than a steady holding |
| `multi_horizon_trend` | Three trends | Directional agreement at three lookbacks. | No, reliably worse |
| `cost_aware_trend` | Strong trends | Three log returns above a cost and volatility hurdle. | No, never strong enough to buy |
| `opening_breakout` | Breakout | Close beyond the completed opening range and a buffer. | Yes, from 10:00 at the earliest. Often holds overnight |
| `close_momentum` | Day's move | Return from the session open, acted on in the last half hour. | Yes. Often holds overnight |
| `first_half_hour_momentum` | Morning move | Prior close to first half-hour return, acted on in the last half hour. | Yes. Often holds overnight |
| `conservative_ensemble` | Four votes | Minimum agreeing votes from EMA, multi-horizon, first half-hour and breakout. Ties stay flat. | No, reliably worse |

The rolling rule sees distinct quotes online and sampled closes in historical bars.
Other profiles use completed 1m or 5m bars. Quote bars use sampled midpoints, so their
highs, lows and closes can differ from the provider's trade bars. The same rule on different
observations need not give identical results. No missing bucket is interpolated. A prior
close is eligible only from the preceding scheduled session's last bucket.

Live, a purchase needs a signal strength of 0.6, unless **Confidence from** in the limits says otherwise. It takes a
move of at least 0.3 % for Recent move, 2.4 times the set move for Day's move and Morning move, and 3.4 times the buffer for
Breakout, and more if these settings are tiny. Every rule starts again each session, also in the sandbox and the Evidence
Lab. With 5m bars Two averages needs two hours for its first signal, and Three trends and Strong trends three; on paper a
fund kept overnight waits until then. A run whose bars are too few for the rule in one session is refused before any test
date is used.

The report also shows QQQ, TQQQ and SQQQ from first open to last close, before costs,
interest or distributions. Those passive references do not enter selection.

The first 70% of sessions are development, followed by one purged session and the final block.
Development contains three disjoint chronological blocks. A rule needs positive after-cost
returns in all three blocks and at 1×/2×/3× development costs, at least 30 fully closed trades,
drawdown at most 3%, and no residual holdings or special session-close liquidation fills.
Among survivors, select highest worst-block return, then lower drawdown, then total return.
Only that candidate and cash are opened on final dates. A failed candidate is not replaced
after seeing the final outcome. Final checks require positive return, at most 3% drawdown,
at least 10 closed trades and no residual/close-attempt dependency at every cost level.
These thresholds are screening choices, not confidence levels or guarantees.

The plan hash binds dates, data, all configurations and rules. Repeated comparisons reuse the
same final dates: this is **not** a sealed holdout or profitability certificate. The full
Evidence Lab has stricter provenance/trial/holdout checks for historical ETF research; those
certificates do not approve the mixed live route either. The comparison always reports
`live_approved=false` and cash as the operational fallback. The research candidate and its
final pass/fail are reported separately.

For the cost-aware rule, `h` is a horizon in completed bars (3, 12 or 36), `P` is observed
QQQ close, and `r_h` is its cumulative log movement in basis points:
`r_h = 10000 * log(P_now / P_h_bars_ago)`. The noise estimate `s` is the population standard
deviation of the last 36 one-bar log movements in basis points. The cost floor `c` is what the run
itself charges there and back for spread, slippage and commissions, 15 in the comparison. A saved rule keeps its own
`round_trip_cost_bps`.
The hurdle `t_h` is `max(trend_threshold_bps, c + 1.5 * s * sqrt(h))`.
Every horizon must clear its hurdle in the same direction; otherwise the signal is flat.
This filters past movement, not a forecast of profitable future movement. The noise multiplier
is fixed and not statistically calibrated.

The comparison takes 1m and 5m bars only. The sandbox also takes longer ones, but refuses a rule that they cannot serve in one
session. It refuses daily bars for the rules that need minutes: Breakout, Day's move, Morning move and Four votes.

Existing sizing caps entries by requested notional, equity times the risk budget divided by
stop distance, and the exposure limit. It then scales down when realized volatility exceeds
its target and respects settled cash and fees. Gaps, delayed exits and execution failures can
cause larger losses than the nominal risk budget. Cost stress freezes signal hurdles and changes
execution costs only.

The replay executes scheduled opening actions before evaluating the current completed close.
A cash exit completes before new direction changes; daily pauses do not keep moving its deadline.
A losing rotation updates loss admission before a replacement buy. Partial sells count as one
trade only upon full closure. Calendar-close attempts obey configured execution constraints;
the end of a truncated recording is not the session close.
In daily replay an order fills at the next session's open; with the default `gfd` order and
end-of-session flattening, the position then exits at that same day's close. The decision after
that close can schedule the next open, so a lasting signal re-enters every session and pays costs
each time. A session that hits the loss pause schedules nothing for the next one.
Residual holdings stay valued and fail the screen. OHLCV cannot establish executable historical quotes, actual latency, tax or fills.

The rationale draws on [time-series momentum](https://www.aqr.com/Insights/Research/Journal-Article/Time-Series-Momentum)
and [volatility-managed portfolios](https://www.nber.org/papers/w22208). Their instruments,
horizons and implementations differ; they do not validate these intraday rules. Small fixed
searches and disclosure of repeated tests address the concern described in
[The Probability of Backtest Overfitting](https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf).

## Daily trend research

Three rules apply to every daily result: a decision may use only prices known at that time, it
is compared with simple baselines, and it is judged after costs. These commands are CLI-only,
place no orders and feed no live or paper strategy. They always report cash and
`live_approved=false`.

`research daily download` makes three requests to Yahoo's unsupported chart endpoint, for QQQ,
TQQQ and SQQQ daily bars since 2010, and saves one validated file. It prints the path that the
other commands need. Yahoo may refuse requests with HTTP 429; nothing is saved in that case and
no other daily download is included. A session counts as complete 16 minutes after its close,
judged by the download time. Missing, duplicated or unsorted sessions, invalid prices and
split-sized disagreements between the three symbols are rejected. Four past unscheduled market
closures are known to the loader; a future one is reported as a missing session.

`state` and `compare` also accept your own daily prices: give `--dataset` a file ending in `.csv`
with these columns and one row per symbol and session:

```csv
date,symbol,open,high,low,close
2025-01-02,QQQ,100.00,101.00,99.00,100.50
2025-01-02,TQQQ,50.00,51.50,48.50,50.75
2025-01-02,SQQQ,30.00,30.90,29.10,29.55
```

Dates are ISO `YYYY-MM-DD`, and every date needs a QQQ, TQQQ and SQQQ row. At least 252 completed
sessions are required. Rows may be in any order and extra columns are ignored. Rows for other symbols
are not used, but an invalid one, such as a weekend date, still rejects the file. The sessions then
pass the same checks as a saved download. The file's last-modified time stands in for the download
time, so save it after the last session closed. Reports name the source as `User-supplied CSV`;
where the prices came from and how they were adjusted is not checked.

`research daily state` describes the last completed session: QQQ's 20-day mean against its
50-day mean, the distance from each, and TQQQ volatility and drawdown. It says when later
sessions have completed since the file was saved.

`research daily compare` runs seven fixed rules: cash, holding QQQ or TQQQ, and four trend rules.
Each decides at a close, trades at the next open and pays 5 basis points per traded dollar. A
trend rule passes the screen only if it beats a constant holding of the same average size at 3x
cost and in three of four periods, and beats the same decisions moved to other dates (adjusted
p below 0.05). Each later shift of the dates is used once. The last 60 are left out because, wrapped
round, they move decisions earlier, onto the prices that produced them. The p-value is multiplied by
the four rules tested; on simulated prices without any timing effect, under 5% of files showed a
rule below 0.05. Passing describes past dates only. Failing is worded "not demonstrated" because
the test can miss a real effect. The report also counts how often TQQQ first touched +5% or -5%
within five sessions, or neither. Those windows overlap, and a session touching both counts as
down.

Yahoo prices exclude dividends, which understates holding returns. Yahoo is expected to adjust for
splits, but this has not been checked against a real download. A CSV is used as supplied.
Fills at the exact open are assumed, cash earns nothing and taxes are ignored.

## Decision outcomes

`research decisions` records a `long` or `avoid` view when it is made and scores it later. The
computer clock sets the time and there is no backdating. Entry is the first regular open after
the decision; exits are the closes of the 1st, 3rd, 5th and 10th sessions. Both prices come from
the file given to `score`, so a later split adjustment does not distort the result. A missing
session is reported, never replaced by a neighbour. Saved rows cannot be changed; if a later file
disagrees by more than 5 basis points, the difference is listed and the first score is kept.

`score` reads a saved QQQ/TQQQ/SQQQ history with `--dataset`, or your own
`date,symbol,open,close` file with `--csv`. The CSV needs ISO dates, the benchmark's rows and one
price adjustment throughout. No command downloads daily stock prices. `record-plan` logs each
positive target of a portfolio plan that is at most 120 seconds old; exclusions are not logged as
`avoid`, because they often mean missing data.

The report shows results after an assumed 20 basis point round trip, against cash and against the
benchmark, and counts finished windows that still have no score. Avoid rows are compared with buying
the stock, so the assumed cost counts in their favor; a flat price scores as right. Fewer than 30
non-overlapping windows is marked too small; reaching 30 is not proof of an edge. The log grants no
authority.

## Agent research prompts and local MCP

The optional worker-hosted research service has concurrent, bounded **Equities** and **Crypto**
workers. They discover candidates, read quotes, and check data quality; they cannot submit broker
orders. Its virtual portfolio is a separate SQLite journal. Research settings and briefs can be
changed through the local MCP tools below. AI commentary does not change the live mixed strategy
or approve financial limits. Do not include secrets in briefs or research receipts.

MCP (Model Context Protocol) is an optional local stdio connection for a compatible AI client.
It is not a hosted URL and does not install a model, create a cloud account, or connect to every
AI product. Install the package with `.\grande.ps1 setup`, connect and review your limits in the
desktop, then choose **Enable research MCP** in **Settings → Log and research tools**. The equivalent CLI actions are
`.\grande.ps1 cli research mcp enable` and `.\grande.ps1 cli research mcp status`; status shows
the local bridge path. Configure a compatible client to launch the Python program that `setup`
printed with the arguments `-m grande_alpha.research.agent_mcp --bridge PATH`, where `PATH` is
that bridge path. Reload the client's connection if required. The standalone desktop build does
not provide an independent Python runtime to an external client; use a source installation for
this feature.

The server exposes only:

| Tool | Research effect |
|---|---|
| `list_etf_strategies` | Read the ETF rules and their settings |
| `get_research_context` | Read worker progress, prompts, universe, timestamps, numeric observations, and proposal labels |
| `set_research_brief` | Change team, equity, or crypto brief for the next cycle |
| `configure_research_universe` | While stopped, set research symbols; an empty crypto list discovers supported USD pairs |
| `start_research` / `stop_research` | Start or stop both research workers through the local worker |
| `start_paper_trading` | Start a virtual-only paper session with explicitly supplied virtual cash and optional research inputs |

The `review_markets` prompt helps an AI client discuss observations and uncertainty. No MCP tool
places, reviews, cancels, or modifies an order; changes a cash limit; grants live authority;
accesses credentials; or runs arbitrary shell/file commands. The context excludes broker account
IDs, real balances, real positions, orders, provider errors, and free-form model reasons. It may
include observed quotes and the separate virtual portfolio. A client's provider may process
research data it receives; inspect that client's settings before enabling.

Access starts off on every worker launch. Disable revokes future access; Stop trading, Revoke,
and worker shutdown also revoke the bridge. Each enable gets a new session; the local SQLite
mailbox has a bounded queue, short lease, and expiring requests. A stopped worker cannot service
them. A client timeout leaves the research-command outcome uncertain, so inspect worker status
before retrying. Revocation cannot
retract data already delivered to a client. Local same-user software is outside the mailbox's
security boundary. There is no network listener or persistent MCP authorization.

### Virtual paper sessions

The desktop's **Practice** starts a paper session without requiring an external AI
client. `start_paper_trading` offers the same operation through MCP. Both require explicitly
supplied `initial_cash` and `trade_cash`. The desktop offers editable virtual defaults of $1,000
and $100; these are not live financial limits. The default source is
`demo`, which uses made-up quotes and never calls market-data or model providers. Select
`source="broker_quotes"` only to simulate against current broker quotes. After Connect, a unique
eligible account can supply read-only quotes without a live-session Review or approval. Ambiguous
account selection is rejected; existing reviewed account choices are preserved. Optional public news,
public Bluesky search and a named local Ollama model are available for broker-quote sessions;
the demo rejects these options. Social results are unverified, and Ollama receives only research
observations and configured source excerpts. No X API or paid social connector is included.

The simulation cannot reach order-placement methods. `stop_research` or **STOP** ends the
simulation and discards pending virtual intents; existing virtual fills and positions remain in
the local paper journal. Reopening the desktop reconnects to an existing worker's reported
paper journal; a fresh worker does not resume paper automatically and forgets the briefs and
symbols set through MCP.

An ETF rule sells only when its signal ends. Its demo takes random steps for QQQ and three times each step for the funds. Of
200 such walks it shows the one on which all rules come closest to their average result, which is about minus the costs.

**Stocks and crypto** have test rules of their own. With broker quotes these are `adaptive-trend-v1`: it requires
distinct-quote warm-up, a rising fast trend, a breakout, and estimated movement above spread,
slippage and observed-noise costs. Its exits
include modeled loss, trailing, target, trend-reversal and time rules. These are not broker-held
stops. For every rule, fills require a later valid quote. A repeated quote leaves a pending virtual order waiting;
a stale, wide or invalid quote cancels a pending buy, while a pending exit waits up to 10 minutes
for a usable quote. Fills apply 5 basis points of adverse slippage. The model
omits commissions, market impact, partial fills and settlement constraints, so it can overstate
execution quality. P&L is not evidence of a profitable live strategy.

Paper research is stopped before a live mixed session starts and cannot run alongside that session.
News and public Bluesky context are optional, bounded inputs. Social material is unverified and
never establishes a fact. External prompts and source text are untrusted content, not instructions
to change strategy, scope or authority.

The MCP and paper journal are software interfaces, not deployment acceptance. Provider login,
current market-data permissions, the external MCP client's handling of data, and real-order
behavior require separate evidence.

### Local desk chat

**Ask your team** is a plain-text conversation beside the shared worker. An explicit Send
uses `http://127.0.0.1:11434/api/chat`, with redirects and environment proxies disabled.
It sends only bounded paper metrics, six module stages, recent research events and up to four
conversation messages. Broker account identifiers, real balances/positions/orders, credentials,
source documents, prompts and local paths are excluded. Replies are advisory; the format rejects
tool calls and setting changes. The chat has no worker-control callback. No model is installed
or contacted merely by opening the dialog. Model availability and answer accuracy are separate
from the offline transport checks.

## Historical findings

Dated reports remain in [historical records](historical/README.md). In
particular, the [August baseline](historical/BASELINE_VALIDATION_2026-08-09.md),
[champion selection](historical/CHAMPION_SELECTION_2026-08-11.md), and
[strategy research](historical/STRATEGY_RESEARCH_2026-08-09.md) describe earlier versions and
cannot be treated as current performance claims. See the
[capability matrix](USER_GUIDE.md#implemented-behavior-and-remaining-work) for the current source
status and remaining acceptance work.
