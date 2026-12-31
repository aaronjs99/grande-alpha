# Architecture

GRANDE Alpha keeps trading decisions, broker access, durable records, and presentation separate.
The Python package lives in `scripts/` and is installed as `grande_alpha`. `grande.ps1` is a
development launcher; the command line and desktop entrypoints are `grande-alpha-cli` and
`grande-alpha`.

## Current components

| Responsibility | Main modules | Boundary |
|---|---|---|
| Broker access | `broker/robinhood_mcp.py`, `broker/robinhood_transport.py`, `broker/robinhood_contract.py`, `broker/permissions.py` | Typed broker operations are separate from MCP session ownership and response-contract parsing |
| Domain records and policy | `domain/market_models.py`, `domain/account_models.py`, `domain/order_models.py`, `domain/crypto_models.py`, `domain/policy.py` | Market observations, account snapshots, order records, and shared exchange-time rules have separate validation boundaries |
| Market and earnings inputs | `data/live_data.py`, `data/earnings_feed.py`, `data/dataset_manifest.py`, `data/csv_inspection.py`, `research/historical_models.py`, `research/historical.py`, `research/historical_source.py`, `research/historical_storage.py`, `domain/market_calendar.py` | Shared history records and provenance are separate from transformations, provider acquisition, file storage, and fresh broker observations |
| Strategy and replay | `strategy/`, `data/earnings.py`, `research/sandbox_models.py`, `research/sandbox_execution.py`, `research/bar_replay.py`, `research/evidence_contract.py`, `research/evidence_search.py`, `research/evidence_promotion.py`, `research/evidence_replay.py`, `research/evidence_statistics.py` | Replay coordination, virtual fills, source provenance, experiment search, and evidence gates are separate; research results do not authorize orders |
| Past trades | `data/robinhood_activity.py`, `research/live_trades.py`, `research/trade_history.py`, `interfaces/cli/trade_commands.py`, `ui/trade_history.py` | Reads the owner's CSV exports or GRANDE's recorded live fills and, for the comparison with QQQ, daily prices that are saved or, after **Compare with QQQ**, downloaded; no broker or order access, and unknown costs stay out of totals |
| Mixed execution | `execution/mixed_engine.py`, `execution/equity_execution.py`, `execution/equity_ledger.py` | Exact-scope permit, limits, one durable reference per intent, fill reconciliation, and stop state |
| Persistence | `persistence/`, `persistence/execution_authority.py`, `persistence/execution_risk.py`, `persistence/research_holdouts.py`, `persistence/research_evidence.py`, `execution/authorization.py` | Focused records share one SQLite transaction manager where authorization, orders, fills, and daily risk must remain consistent |
| Research agent | `research/agent_runtime.py`, `research/agent_source_analysis.py`, `research/agent_quote_screening.py`, `research/agent_analyst.py`, `research/agent_bridge.py`, `research/agent_mcp.py` | The coordinator delegates source analysis and quote screening; optional AI remains research-only with a separate per-session MCP mailbox |
| Local worker controls | `execution/session_worker.py`, `execution/worker_control.py`, `execution/worker_ipc.py`, `execution/worker_process.py` | User-started hidden mixed worker and authenticated local controls; installed and provider acceptance remain outstanding |
| Interfaces | `cli.py`, `interfaces/cli/`, `app.py`, frame and pages: `ui/frame.py`, `ui/page.py`, `ui/home.py`, `ui/watch.py`, `ui/places.py`, `ui/recovery.py`, `ui/research_desk.py`, `ui/icons.py`; the page Strategy: `ui/strategy_page.py`, `ui/strategy_parts.py`, `ui/strategy_plot.py`; picture: `ui/scene.py`, `ui/scene_view.py`; windows: `ui/picture_window.py`, `ui/setup_window.py`, `ui/approval.py`; status and exit: `ui/session_*.py`; `ui/themes.py` | CLI prompts and output stay in interface adapters; the words about a session come from `execution/situation.py` alone; one stylesheet serves three palettes: light, dark and night |
| Android | `interfaces/phone.py`, `interfaces/phone_view.py`, `android/` | The same worker runs in a thread of the app's process. The page has no network access and reaches the worker only through `PhoneApp.answer`; what it says of the moment comes ready from `execution/situation.py`; the shell provides the visible service, notifications, an encrypted store and Android's share list for the link of the sign-in, and names the Android setting under which no live session may run |

Daily research never imports broker or execution code, and the desktop uses it only for the
comparison with QQQ. `research/daily_prices.py`
downloads daily prices, reads saved or user-supplied files and validates both for the comparison
with QQQ in `research/trade_history.py`, `research/daily_regime.py` (state and fixed-rule
comparison) and `research/decision_outcomes.py` (an append-only log in its own database). Their
commands live in `interfaces/cli/daily_commands.py` and `interfaces/cli/decision_commands.py`.

The desktop and CLI use one user-owned hidden worker. Attended ETF and live-shadow modes were
retired; historical research and offline replay records remain. Source checks do not establish an
installed or provider-validated trading service. In particular,
the research MCP and the broker's trading MCP are separate protocols and permissions.
The research bridge cannot inherit a trading grant, and its prompts and proposals cannot reach
an order path. Headless code must not import Qt; the desktop dependency set is optional.

`ui/frame.py` holds the pane with the five places, one page at a time, and below every page the bar with STOP. `ui/home.py` shows what
`interfaces/phone_view.py` has gathered, the same as on the phone, and `ui/watch.py` what the rule waits for; `ui/places.py` has the other places, which open the older windows
where they have no page of their own yet, and `ui/research_desk.py` the play money on its print. `ui/strategy_page.py` asks `execution/strategy_look.py` in a thread of its own and draws the answer;
what is chosen there goes through the form of the limits, which alone checks and saves it. The bar is told first, and
a page that cannot be drawn never takes STOP away. None of them decides anything. `execution/situation.py`, which has no Qt, turns a worker status, or the records when no worker answers, into the words, the quiet line and every trouble in its
order. Details, which `ui/session_panels.py` builds, shows the rest with the figures and the chart of `ui/details_parts.py`.
`research/desk_snapshot.py` allows only bounded metrics, at most 160 equity marks of the whole run, six stages,
and twelve handoff events across IPC. The complete virtual journal remains in the worker.
Offline views freeze and mark prior data as last reported. `research/agent_chat.py` and
`ui/desk_chat.py` provide read-only loopback conversation with no control or order callback.

Desktop and CLI worker startup passes `--no-recovery`; only the CLI's `session resume`, the desktop's button for it after a
typed confirmation, and the phone app start a worker that may recover saved live intent. Under the process lock, this mode refuses saved
live intent before creating a runtime or IPC server, and skips live recovery entirely. This
prevents an intent changed after a stale desktop probe from being recovered by a demo click or a
CLI connect.

On the phone the approval is enough. After Android ended the process, `EngineService.goOn` reads the saved intent and asks
`PhoneApp.app_continue`, which starts the worker as `session resume` does; the worker checks the approval again. A continuation
keeps the control generation, and every STOP raises it, so a STOP saved at any moment fences it. The shell notes a STOP before
Python sees it, because the process may end in between. `execution/continuation.py` counts the tries of one generation: it refuses
a fourth within an hour, unless the session has lasted ten minutes since. It also refuses after a restart of the phone or two hours
without a renewed lease, and the shell passes on that the owner ended the app in Android's list. Then only `app_resume` goes on.
A refusal cancels a resting night order (`end_night_orders()` in `execution/worker_process.py`) and returns the call for the owner.

Every recovered engine, also that of `session resume`, has `alone_since`: the last lease renewal before the process ended, kept in
`equity_v1_away` until a look at the order list. An order of an agent that the ledger does not know, made since then, ends the
session before anything is sent.
An already-running worker keeps its own state; paper start is still rejected during live activity.

The research MCP starts disabled each worker session. An explicit desktop or CLI opt-in creates a
new local mailbox lease; a compatible AI client starts a stdio server and can exchange only bounded
research commands with the worker. Stop, Revoke, or shutdown revokes the lease and discards queued
work; expired commands cannot become later broker actions.
The bridge has no public listener, account export, or broker credentials. See
[research and setup](RESEARCH.md#agent-research-prompts-and-local-mcp).

The day that a screen draws (hours, prices of QQQ, orders, holdings, limits, loss stop, GRANDE's own result) comes from
`execution/day_records.py`, which only reads GRANDE's own files; the phone adds the line of its checks.
The account value, the prices and the last mark of that result come with the worker's status as `money`, each with its time.
`money()` in `execution/situation.py` joins both for either screen. What stands beside STOP and in the phone's lasting
notification is the `bar` of the same judgement (`session_bar()` there): two short lines, or none when for certain nothing runs.

All of it goes by the trading day, which begins at 8 PM New York time, and by the part of the market that is traded: the regular
session, or the night from its close to the next opening. That part is `starts_at` to `ends_at` of the day. Whether the night
counts is what the engine says once it is at work, before that what is approved (`trades_night()` in `execution/situation.py`).

`order_unresolved`, `night_order` and `held` of the worker's status are what the records call open or held and no session manages:
of every account while no session runs, else of the other accounts only.

Disconnected worker status and emergency fallback fencing share `execution/worker_status.py`.
Status opens only an existing database with SQLite `mode=ro`; fallback Stop uses `mode=rw`
and validates the singleton before changing its generation. Neither initializes a control record.
Recorded running intent is separate from worker reachability and broker truth. The desktop keeps
previous observations marked unverified and rejects status probes that predate a control change.
Start changes intent through an atomic scope/generation comparison; in-process Stop and shutdown
also block concurrent Start during cleanup.

## Strategy modules

The portable unit is a `StrategyProfile` from [the registry](../scripts/strategy/registry.py).
Its JSON holds a name, rule version, interval in seconds, active parameters and, for a
voting rule, exact component versions. The profile fingerprint identifies those settings.
The research trial fingerprint also covers the execution contract and data cadence.
The broker digest binds the reviewed rule to account scope, allocation and earnings limits.
The worker rereads the setup before authorization and recovery. A changed profile requires
a fresh review. A strategy file cannot import code, choose an account or grant authority.

| Component | Responsibility |
| --- | --- |
| [base](../scripts/strategy/base.py) and [registry](../scripts/strategy/registry.py) | Frozen parameters, limits, constructors and supported cadences. |
| [trends](../scripts/strategy/trends.py), [intraday](../scripts/strategy/intraday.py), [rolling](../scripts/strategy/rolling.py), [slopes](../scripts/strategy/slopes.py), [ensemble](../scripts/strategy/ensemble.py) | Per-run state. Consume one observation and produce direction, confidence, readiness and entry eligibility. |
| [stream](../scripts/strategy/stream.py) | Distinct book times and regular-session boundaries. Close a bar only on a later bucket. |
| [choices](../scripts/strategy/choices.py), [past years](../scripts/strategy/past_years.py) | The few words, sliders and steps of each rule, and what the tests say about each step. Phone and desktop take all of it from here. |
| [preview](../scripts/strategy/preview.py), [strategy look](../scripts/execution/strategy_look.py) | At which moments a rule would have traded on a recorded day, with the same rule object as in a session, and what the limits would have stopped. Only reads. |
| [market](../scripts/strategy/market.py) | Shared QQQ risk history for broker and mixed replay. At most two hours or 28,801 usable samples. |
| [ETF paper](../scripts/research/paper/etf.py) | Read three quotes and propose virtual decisions for the paper ledger. |
| [historical comparison](../scripts/research/strategy_selection.py) | Reuse immutable frames, evaluate profiles sequentially and retain summary metrics. |
| [mixed portfolio](../scripts/strategy/mixed_portfolio.py) | Combine the ETF signal with earnings, holdings, account limits and risk policy. |

### Adding a rule

1. Implement `SignalStrategy` with bounded, private state. Provide `on_bar`, `on_gap`, `reset`,
   `warmup_minutes` and `waits`, the reason why it cannot act today any more. Return `ready=False`
   while inputs are missing. A deliberate flat target can exit a holding. Use `can_enter=False`
   for directional holds that may not add exposure.
2. Add a `Rule` in `STRATEGIES` with its constructor, version, active keys and supported
   intervals. `evidence` says what past prices showed; `paper_only`, a reason, bars it from real money.
   Use seconds 60 and 300 for bars or 0 for distinct quote observations. A quote
   rule may implement `WindowStrategy` to reuse the risk history. Use `new_session` only for
   explicit carry between adjacent sessions. Bump the rule version when its math changes.
3. Say in [choices](../scripts/strategy/choices.py) what it is called in a few words, which settings have sliders, and why it buys and sells.
4. For new inputs, add defaults and validation in `StrategyParameters` and `StrategyConfig`.
   Set an optional sensitivity `sweep` with ranges in [evidence search](../scripts/research/evidence_search.py).
   Desktop, phone and CLI use the same allowlist. Keep risk and order handling outside the rule.
5. Add a small known tape to [the acceptance checks](../tools/acceptance/strategies.py).
   Check warm-up, no lookahead, both directions where relevant, gaps and restarts. Run
   `.\grande.ps1 verify`. A matching signal does not imply matching fills.

For mixed portfolio replay, pass a top-level `strategy` profile and a QQQ book in every
frame to recompute direction and volatility. An inconsistent frame profile is rejected.
Legacy inputs without a profile use recorded market observations. The independent daily
research and stock earnings paths do not become selectable intraday signals.

## Order lifecycle

1. Reconcile the exact broker account, positions, orders, and executable quotes.
2. Build a deterministic decision. A stock with missing point-in-time earnings data stays in
   cash; missing stock allocation is not shifted to leveraged ETFs. Data that cannot be
   evaluated is reported as unavailable, never as a neutral signal (see below).
3. Check the exact approved account, strategy revision, universe, order route, financial limits,
   data freshness, broker permissions, market window, and daily loss state independently.
4. Record an order intent and stable reference before any external placement call.
5. Review and submit only through the connected broker's supported contract.
6. Reconcile order and fill truth. A placement never waits for a browser sign-in. If one is
   interrupted, times out or is cancelled, the broker connection closes so that it cannot be sent
   later. Only a read may open it again. An uncertain placement stays `unknown` and is settled before
   anything else is sent (see below); it is never blindly retried. Repeated fills are
   deduplicated by broker identity. A fill that the broker lists only after it ended the order is recorded
   if it explains the broker's quantity. An exact order reference, the reply to the placement
   itself or an already recorded order ID identifies an order whatever its timestamps say. An order
   dated more than five seconds before its ticket writes an audit warning to correct this computer's
   clock.

A read or order review that times out closes the connection. A dropped connection, a
server error or an HTTP 404, which means that Robinhood no longer knows the connection, also ends
it. The next request that is not a placement opens a new one within ten seconds, without a browser
sign-in. A read or review may then be asked again, as may one whose reply says that the server is
busy or failed. A placement is refused on a lost connection and never opens one. The new
connection must offer exactly the same tools. Changed tools, a required sign-in or another refusal
end the session. A server that answers a new connection with HTTP 404 may be restarting, so that is
waited out like an outage for ten minutes and then ends the session. Nothing reopens after Stop, a
disconnect or a failed placement until the user acts.

Every GRANDE process of one user shares the stored sign-in, and a refresh may replace its refresh
token. The file lock `sign-in.lock` in the application-data folder lets one process at a time read,
refresh and save it. A process that cannot get the lock within 20 seconds refreshes nothing and
reports an outage.

A cycle that cannot act yet reports a waiting status, sends nothing and renews no authority. It
waits for its own open order (`WAITING_ON_ORDER`, with one audit warning after five minutes; for up
to 30 seconds the broker's order list may lack a new order or show an older state of a finished
one), for positions that trail a fill by up to 30 seconds (`WAITING_ON_POSITION`), for a current
market snapshot (`WAITING_ON_DATA`), and for a temporary read or review failure before an order is
reserved (`READ_UNAVAILABLE`). An unknown, foreign, duplicate or missing order, or any other
position difference, still ends the session. Only `CASH_FUNDS`, the owner's Treasury-bill funds, are
left out of the positions, and stay in the account value. Holdings worth one cent or less may be too
small to sell and count as flat. The broker's account total may trail a fill as well, so for the
same 30 seconds no order is sized from it: buys and partial sales wait, while a full exit does not.

A cycle sends at most one order, and due exits come first. An exit that is blocked by its own
quote, eligibility, order review or sellable shares gives way to the next due exit, never to a buy,
and `RISK_BLOCKED` names each blocked symbol. A buy that the broker refuses to check, or warns about,
or that its own quote, eligibility or allocation cap blocks, gives way to the next buy. The exit tried
first in a cycle, sent or not, is tried last afterwards. Every due exit therefore gets a first turn
with fresh quotes, however slow the eligibility checks are and even if the broker keeps rejecting
another one. While the order rate limit holds every exit back, the first keeps its turn. Quote age and
spread are checked for the symbol being sold; a buy needs them for every holding, because its exposure
limit depends on them.

The broker adapter leaves out a symbol whose own quote row is unusable, for example untraded,
inactive, one-sided, crossed or without venue times. A malformed response or duplicate symbols
still end the session. A holding without a quote is named in `WAITING_ON_DATA` and bars every buy.
The day's profit and loss is not observed while a holding has no quote or one too old or too wide to
trade on, and other holdings can still exit.

When quotes or price history are missing, `plan()` receives the regime `unavailable` or lists the
stock in `data_unavailable`. It then keeps that holding and opens nothing, while thesis and
holding-age exits still apply. A quote wider than the strategy or earnings limit likewise bars
buying but is no reason to sell. The rules then see the last good price. For a bar rule a price older
than one and a half bars is no price: it enters no bar, a signal that rests on it ends, and the rule
is told of a gap. A single wide quote between two good ones counts as seen for that gap. The
default rule sees that price limited to the current bid and ask, so one faulty wide quote can still
turn its signal. Over 15 minutes without any quote restart risk collection.
The limit without data is `MAX_BLIND_HOLD_MINUTES`, 45 minutes of
regular-session time, after which an exit with reason `DATA_UNAVAILABLE` is due. Like every
order, it still needs a fresh quote for that symbol. The total is stored per account and symbol
in `equity_v1_blind_holds`. Each plan adds the session time since that session last checked the
holding, using the local market calendar, so polling cannot reset it and closed hours do not
count. It survives a restart, but time with no session running or the computer asleep is not added.
Only complete data clears it. A gap of more than 15 minutes in QQQ or stock price history starts a
new 30-minute warm-up of at least six samples.

While that warm-up is under way, meaning a usable sample arrived within the last 15 minutes, the
limit is `MAX_WARMING_HOLD_MINUTES`, 90 minutes. The clock keeps running through the warm-up, so
90 minutes is the hard limit however often data comes and goes. It covers a 45-minute outage, the
warm-up, and the slowest accepted poll interval of 360 seconds. A replay frame that does not list
`warming_up` symbols uses the 45-minute limit.

`last_cycle` in the worker's status holds `unread_since`, since when Robinhood has not answered, and
`without`, since when and why a holding could not be sold, QQQ had no price or the rule gave no signal.

Ordinary Stop or Revoke blocks new automatic submissions. A loss stop blocks new entries while
allowing an already-authorized, inventory-backed risk-reducing exit. Neither Stop nor window close
sells anything at the broker, and only an order for the night market is ever cancelled: check open
orders and positions at the broker after an outage.

## The night

`market_stretch` in `domain/policy.py` is the one place that knows whether the market is open for the
day, for the night or not at all, until when, and what comes next. An approval covers the night only if
its scope says `night`. The trading day of the limits, the loss stop and the records begins at 8 PM New
York time, as Robinhood's does.

An order goes out in one of two ways only: at the market in the regular session, or as a limit order
for whole shares in Robinhood's 24 Hour Market. The second kind can wait, so it is the only one that is
cancelled, by the number under which GRANDE recorded it. The request is noted in `equity_v1_night_orders`
before it goes out, and repeated after 15, 30 and 60 seconds and then every minute. An answer proves
nothing: only the order list tells the end, and until then no other order goes out. A session that ends
saves its stop first and then looks for that end for up to 20 seconds, afterwards every minute while the
worker runs. If Robinhood offers no way to cancel, the night rests and the day goes on.

## Recovery and ownership

The mixed engine uses a process lease, immutable account/order references, and an exact-scope
permit. A process restart must reacquire the lease and reconcile unresolved orders before it can
act. A lease that lapsed while the computer slept is taken back unless another engine holds it: a
check it interrupted sends nothing, and an order being sent at that moment stays `unknown`.
A ticket recorded but never sent is released once the new session holds the lease. An order
left `unknown` or `submitting`, in this session or an earlier one, is settled by
`execution/settling.py` before anything else is sent, at any hour. Robinhood places an order under
the id of its approval, so the order is found by our reference, by that id, or as the only one that an
agent made at that moment for the same symbol, side and amount and that no other ticket claims.
A request that waits for the owner's yes is waited for. Two complete looks at least a minute apart
(15 seconds after an explicit refusal) without a sign of it, and matching holdings, record it as
`resolved_absent`. A request for a yes that Robinhood named but does not show is no proof of absence.
If the order is listed later after all, it is taken over and not sent twice. Whatever stays
unclear for ten minutes ends the session, whether an order or a list that cannot be read. An order whose
listed fills contradict each other counts as not read, and the next check reads it again. A failed order,
whether it never arrived or was rejected, puts off the next purchase, or the next sale of that symbol, in the
same stretch of the market: what failed at night says nothing about the day.

An accepted order that is not listed never ends the session. After one minute its fill is taken from the
holdings if they show just its shares at what they should have cost. After ten minutes the owner is told, and
an hour after its trading day it is recorded as absent if the holdings do not differ. Nothing else is sent
meanwhile.

A stop ends trading, not the looking. While the worker runs and is connected, the same judge looks every
minute after what the session left without a known end, also after a request for a yes that the owner answers
later, and has a night order cancelled. `order_look` in the status names what it finds. It records and
cancels, and never sends an order.

A night order without an answer is settled in the same way, except for four things. It counts as absent
only 15 minutes after it was sent: it can rest at Robinhood without a trace in the holdings, so the
order list alone shows it. Its limit price is one of the terms that have to fit. Once it is found, it is
cancelled when its minute is over, or at once if that is so already. Shares that appear after it counted
as absent are looked into for a day, not for an hour. An order that goes out on the owner's later yes is dated
from that moment, for its minute and for the day that it counts toward.

After night orders that nobody took, the next purchase waits 5, 15 and then 60 minutes, and the next sale of
that symbol 1, 2 and then 5, as after a failure: a sale is held back no longer than it must be.

An order that stays unclear, or one that the broker accepted but does not list, blocks the account
until broker records identify it or a user resolves it, with **Resolve the order** or
`session resolve-order`. That needs stopped trading, a typed phrase and fresh broker orders and positions. If exactly one order fits the
ticket and explains the holdings, the user can recognise it, and it is bound to the ticket. Recording the
ticket as absent is refused if any order or holding
could be it. Without our reference, that means any unfinished order for the same symbol and
side, or a finished one dated later than five minutes before the ticket. A night order must also be 15
minutes old, and an accepted order a day, because either may only be listed late, and so must a ticket whose
request for a yes cannot be read. A request that still waits always blocks. The resulting
state, `resolved_absent`, still counts toward daily limits and writes an audit receipt. Approval
does not expand when a strategy or limit changes. Loss recovery deadlines are stored separately
from the daily loss latch, so restarting cannot shorten a delay or erase that day's loss. Alpha
Vantage requests are reserved in a local rolling daily budget before a network call.

Application data belongs to the current user and must not be deleted during upgrades. Broker
OAuth and data-provider keys belong in the operating-system credential store, not the repository.
Worker control and execution-store migration code need targeted integration and installed-Windows
acceptance before they can be treated as operational guarantees. The execution-store upgrade is
explicit and offline; startup does not silently replace historical journals.
See the [capability matrix](USER_GUIDE.md#implemented-behavior-and-remaining-work)
for the current state and [development and release](DEVELOPMENT_RELEASE.md) for source checks.
