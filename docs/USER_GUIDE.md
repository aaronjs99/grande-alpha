# User guide

GRANDE Alpha is a local Windows application for trading research and controlled broker execution.
It is experimental software, not investment advice. No included strategy has been shown to be
profitable. Leveraged and inverse ETFs can lose substantial value.

## Start here

Use Windows 10 or 11 and Python 3.11 or 3.12. From the repository root in PowerShell:

```powershell
.\grande.ps1 setup
.\grande.ps1 run
```

`setup` uses the selected system Python; a persistent virtual environment is not required. The
desktop package is optional for command-line use: install the core package without the desktop
extra and run `.\grande.ps1 cli --help`. Opening the desktop does not start the worker or connect a
broker. Broker access begins only after Connect and the broker's own consent.

`.\grande.ps1 install` runs setup and adds desktop and Start Menu shortcuts that start Python
directly. After a [build](DEVELOPMENT_RELEASE.md#packaging-and-distribution),
`.\grande.ps1 install -Packaged` points them at the built executable instead and leaves the installed
Python packages alone. Neither shortcut bypasses the PowerShell execution policy.

Before updating, choose **Stop and exit** in the desktop or run `.\grande.ps1 cli session shutdown`. The
background worker keeps the version it was started with; the new version says so and does not connect,
review or start through it.

If you have an earlier flat settings file, run `.\grande.ps1 cli config upgrade` before launching
the desktop. This validates the old file and keeps a backup; startup never converts it silently.
Keep credentials in Windows Credential Manager, not a JSON file or a Git commit.

## Agent desk and paper trading

The Agent desk shows **virtual** equity, paper P&L, simulated fills, closed-trade win rate, a chart
of recent marks, recent activity and six research modules: NOVA (stocks), ORIN (crypto), VELA
(analysis), KADE (data checks), RUNE (paper fills) and ZARA (portfolio). **STOP** stays visible while
the desk scrolls.

**Start paper** opens the Paper setup tab with editable $1,000 starting cash and $100 per entry.
These defaults apply only to virtual money. With broker quotes, each entry can use at most 40% of the
starting cash. Press **Start virtual paper** to run the synthetic demo,
or choose broker quotes after Connect. With one eligible account, quote-only paper needs no
live-session Review or financial approval; it never changes live trading authority. Multiple
eligible accounts need an explicit account choice in broker setup. **Stop paper** keeps the virtual
journal.

**Repeat** applies only to the synthetic demo and clears when you switch to broker quotes. Demo
fills and chart marks use a fixed **Demo time** clock; the journal's session picker shows when the
run was actually started, and Activity uses the actual run time. A repeated demo reuses the same
synthetic price path, so its results are a workflow check, not strategy evidence.

Select an **Activity** update to read and copy its full message. **Session details** contains full
status, guidance, data coverage and the control log. **View → Switch light / dark** changes the
appearance, and the app remembers it. Setup tabs adapt to narrow windows.

## Paper journal

**Research → Paper journal** reads saved virtual fills independently of the worker. The session
picker lists the latest 100 sessions. Each page shows up to 100 fills, newest first; **Older fills**
continues through the complete journal, and **Refresh** returns to that session's latest page.
**Export page** saves exactly the displayed page as CSV, preserving decimal quantities and prices.
Replacing an existing export requires confirmation. The viewer never initializes or resumes a
paper session, and malformed journals produce an error. Saved equity uses saved virtual marks,
which may be stale; virtual fills omit fees and liquidity and do not establish a trading edge.

## Trade history

**Research → Trade history** shows realized results of real share trades. **GRANDE's trades** reads
GRANDE's own live orders from its records on this PC, and shows what trading cost: how much worse
the fills came out than the middle of the last bid and ask that GRANDE read before each order. That
quote can be some seconds old, so price moves count too, and a few fills say little. **Choose CSV
files** reads Robinhood account-activity exports instead. Select every export of one account
together, ideally from its opening, because missing earlier purchases cannot always be detected.
Overlapping dates are counted once; if the files disagree about them, the affected symbols are left
out. Results can be grouped by symbol, month, year or holding time. Sales whose cost the files do
not prove, and symbols with a row that cannot be used, are excluded and listed with the reason,
below the table. **Compare with QQQ** adds what the same money would have made in that index fund
over the same days, by closing prices. Holding QQQ all the time could have made far more or less: a
same-day trade counts as zero for QQQ, and money that waited between trades is left out. It uses
daily prices saved on this PC and asks before downloading any. **Export closed lots** saves a new
CSV and never replaces a file. Opening the window loads nothing, your trades stay on this PC, and no
broker is contacted. Options, dividends and wash sales are not included. Use Robinhood's own forms
for tax. The same report is available as
[`records trades`](CONFIGURATION_CLI.md#research-and-records).

## Strategy comparison

**Research → Compare strategies** compares five fixed rules, one of them cash, on local historical
data with identical virtual sizing and 1×/2×/3× execution costs. It selects a rule on development
dates only, then tests that rule on later dates, and can reject every active strategy. It never
starts or changes a session. See the [method and mathematics](RESEARCH.md#strategy-comparison).

### Download minute-level history

Open **Research → Compare strategies → Download history**. Create a free Alpaca account at
[the Alpaca dashboard](https://app.alpaca.markets/) and generate its API key and secret. Enter
them only in GRANDE's masked local fields. The download uses the market-data service; it does
not connect Alpaca for trading or require a funded account. Leave **Remember keys securely on
this PC** checked to keep the pair in Windows Credential Manager after a successful request.
Newly typed keys always make a fresh request before replacing remembered keys.

Choose **5 minutes / 60 calendar days** for lower memory use, or **1 minute** for finer history.
Tick **Allow this market-data download**, then **Download**. Permission applies to this action;
saved global permissions and broker controls are unchanged. Close cancels active requests.
On success the new cache is selected in Compare; press **Compare** separately to evaluate it.
Opening either dialog never starts a download. Existing caches can be reused without keys or
a network request. Failed requests and interrupted saves preserve prior history.

The free feed's most recent 15 minutes are restricted, so GRANDE requests only completed
regular sessions and leaves a 16-minute margin. It downloads consolidated SIP bars for
QQQ/TQQQ/SQQQ in small sequential pages, capped at 60 calendar days. It needs no additional
SDK or Ollama model. Prices are OHLCV adjusted for splits but not dividends, not
historical executable bid/ask. History saved by earlier versions keeps its raw prices.
Independent source-rights review and the existing research limits remain in effect.
See [Alpaca's historical-data FAQ](https://docs.alpaca.markets/us/docs/market-data-faq).

For exploratory command-line replay, credentials can come from the local form or the standard
`APCA_API_KEY_ID` / `APCA_API_SECRET_KEY` environment variables:

```powershell
.\grande.ps1 cli research sandbox run --source alpaca --allow-market-data --days 60 --interval 5m
```

Never put secrets into command arguments or configuration JSON. This option permits one
market-history download; it does not enable any trading session. The demo remains the CLI
default. `--source csv` reads a local file. The unsupported Yahoo source (`--source remote` or
`full-daily`) needs both `--allow-market-data` and `--acknowledge-community-data`; a saved
`data.remote_market_data_enabled` preference can replace the first.

## Broker session

Live sessions work only in an active Robinhood **cash** account that allows Agentic trading. Review
refuses any other type, including margin and limited margin, because every order would be blocked.
Money from a sale can be spent again once it settles, normally on the next trading day.

Open **Session → Broker session setup** and follow **Connect account → Set limits → Review → Start**.
Choose your own account, allowed symbols, order and exposure caps, daily loss amount and recovery
policy; the candidate template leaves financial limits unfilled. You may approve outside market
hours, but an order still needs a supported regular session, fresh broker data, broker permission
and intact risk controls.

**New session** opens a form; no candidate file has to be written by hand. Its clearly labelled
example uses $10 per order, $100 total exposure, $200 daily traded amount, a $5 daily loss stop,
five orders per day and one per minute, with manual loss recovery and a one-hour window. These are
illustrative settings, not personalized risk advice or a guarantee that losses cannot exceed the
stop. The stop acts when GRANDE's result falls by that amount from its highest point since the last
check of the previous trading day, so it can act on a day that is still ahead. Fill your exact
account and allowed symbols, check the Strategy tab, and save the candidate.

The list of allowed symbols is what turns the live rules on. It is empty in a new setup, also after
**Fill example**, and a setup without symbols cannot be reviewed or started. TQQQ and SQQQ turn on the ETF
rule, a stock the earnings rule. GRANDE only watches QQQ and never buys it. **STOP** turns the rules off
again. `session revoke` in the command line also withdraws the stored approval. It needs GRANDE's background
worker, so run it before **Stop and exit**, or run `session connect` first. Neither one sells what GRANDE holds.

**Edit setup** reopens a draft or complete candidate and saves a new copy. Unfilled fields remain
blank; incomplete candidates cannot reach Review or Start. Preparing a file works while disconnected.
The setup panel displays saved limits; **Edit setup** is the one place to change them. Cancelling
the editor preserves the loaded candidate and its review. Saving a changed copy clears the review.

**Single stocks.** GRANDE trades TQQQ and SQQQ by itself, but never picks a stock by itself. It buys an
allowed stock only after a report in which the company earned much more than analysts expected, and
only if you enter that report with `data earnings import-event` in the command line. The entry is a file
that must name the saved estimate and the saved result by their codes. The guides do not explain that
file, so do not count on GRANDE to buy a stock. The estimate has to be saved before the report comes out:
a session does that only during market hours, and only with an Alpha Vantage key stored before Start.

With the example limits, GRANDE buys and keeps a stock only while its price is at least 0.2 % above the
price after the report in your entry, and the report is at most three days old, weekends included.
Otherwise a running session sells it, even if the maximum holding time is longer. **Session details**
counts the entered reports as events, even those that are too old or too weak to buy on. All stocks
together can take at most the smaller of the stock and sector fractions, 40 % of the account in a new
setup, because GRANDE does not know the sectors and treats all stocks as one.

**Session details** shows the latest strategy check and when the worker last received a market
snapshot. A broker response is not proof of a fill; check orders, fills, balances and positions
directly with Robinhood. Desktop Connect and paper startup never recover saved live intent; an
unresolved running intent needs Stop and a new review.

Practice trading and historical replay are optional. They are not mandatory activation periods or
profit certificates.

## Stop, close, and recover

**Stop trading** blocks new local submissions. It does not reverse a sent order, cancel an
accepted order, or sell a filled position. Check the broker directly after a disconnection, unresolved placement, or shutdown.
The same applies when the approved time window ends, after one hour in the example: holdings stay in
the account, and GRANDE sells nothing until you review and start a setup that expires later.

Use an account that only GRANDE trades, with dividend reinvestment turned off. It records its own
fills, never yours, so any other holding except [SGOV or BIL](#idle-money), a sale you make
yourself, a reinvested dividend, or a stock split ends each session at its first check. The error
names the symbol with both quantities. GRANDE can trade that account again only when the broker's
quantity equals the recorded one, which takes a trade of the difference in the broker's own app.

TQQQ and SQQQ have both split several times. After a split into more shares, selling the extra ones
makes the quantities match, but GRANDE then counts a loss that never happened, and its daily loss
stop can block buying; with manual recovery, until you run `session recovery-ack`. After a reverse
split into fewer shares, do not buy the difference: it costs several times what you hold. GRANDE can
then no longer trade that account, so manage the holding in the broker's own app.

When closing the desktop, choose **Keep running in tray**, **Stop and exit** or **Cancel**. The tray choice leaves the already-started worker running; it is not a Windows
scheduler or startup service. Stop-and-exit completes even when broker cleanup cannot be verified,
and retains local records for later reconciliation. When it has a warning to show, the app stays
open until you close that message.
A confirmed shutdown with no reviewed broker scope or attempted broker connection exits without a broker
warning. This describes only this worker's session; it does not verify external accounts. Reviewed
or uncertain broker state, unreadable execution records, open orders and holdings still warn.

The approval dialog, or the review in the command line, says what past prices showed about the rules
that the session uses: neither the TQQQ/SQQQ rule nor the rule for stocks had a clear advantage over a
steady holding of the same average size.

The mixed runner stores one approval for an exact account, candidate, symbol universe, and limits
until revoked. A candidate with other dates or limits needs a fresh approval. In the desktop, the
approval dialog says that approving also withdraws the earlier one. In the command line, run
`session revoke` first. After a crash or restart, only
`session resume` in the command line continues the saved session. It may use the unchanged approval
only after checking the durable ledger and account lease; it must not blindly repeat an uncertain
order. Manual loss-stop recovery requires an explicit acknowledgement. A timed delay makes recovery
eligible only after its stored deadline, and never resets the same day's loss latch. A loss stop can
allow backed, risk-reducing exits; ordinary Stop or Revoke cannot.

If a placement times out or is interrupted, GRANDE cannot know whether the broker received it, so
trading on that account stays blocked until broker records identify the order. GRANDE also closes
the broker connection, so that the order cannot be sent later; connect again to continue. If the
broker's own order history shows the order never arrived, stop trading, connect the broker and run
`session resolve-order` to list it (this needs the worker that `session connect` starts), then
`session resolve-order <ref>` to record it as absent. The command checks broker orders and holdings
again and refuses if any could be that order. It never cancels or resends anything, and the attempt
still counts toward daily limits. The same command helps if Robinhood accepted an order but never lists
it, from one day after it was sent.

A browser sign-in opens only while GRANDE is connecting, including when a review or Start has to
connect first. If a broker read or order review is lost during a session, GRANDE reconnects by itself
and asks again; it never sends an order again. If the sign-in can no longer be renewed, or Robinhood
has changed its trading tools, the session ends and asks you to connect again. GRANDE does not
reconnect by itself after you press Stop or disconnect.

If market data goes missing, the session keeps existing holdings and opens nothing new. After 45
minutes of regular-session time without usable data for a holding, it sells that holding as soon
as a fresh quote for it passes the order checks. When quotes have returned and the 30-minute price
history is being collected again, it waits longer, but never past 90 minutes in total, so an outage
of more than about an hour can still end in a sale. Closed hours do not count, and neither does time
when no session is running or the computer is asleep. Exits for age or a lost earnings thesis still
apply. If the broker itself cannot be reached, nothing can be sold until it responds. While one of
its orders is open, the session waits and cannot send another order, including an exit. If you cancel
that order in the Robinhood app, GRANDE sends it again while it is still due, so press **STOP** first.
A holding that cannot be sold or priced does not hold up the exit of another one, but nothing is
bought until that clears.

One unusually wide quote sells nothing, but can bar every purchase until it narrows. If quotes stay
too wide, they count as missing after about 90 minutes, and the limits above then apply.

## Idle money

Robinhood pays no interest on idle cash without Gold. SGOV and BIL are funds that hold short-term
Treasury bills; in December 2026 they paid about 4 % a year. You may buy either one yourself in
GRANDE's account. GRANDE counts it in the account value, which its order sizes follow, but never
buys or sells it, so it cannot be an allowed symbol. Buy or sell it while no session runs, because an
open order of yours ends the session.

GRANDE can only buy with the cash that is left. In a cash account the money from a sale is free
again on the next trading day, so with too little cash it trades less often. During and after a session,
**Session details** says how much cash was more than the setup's limits let GRANDE use at one time: the
free cash without the largest total holding and one day's largest purchases, $100 and $50 with the
example limits. That part can go into such a fund, and GRANDE still trades as before. Two things to know:

- Losses use up the cash that stays behind. After losing more than about half of one day's largest
  purchases, GRANDE may lack the cash for a purchase; then sell some of the fund. Do so too before you
  use higher limits.
- The amount is the one of the last check. It does not change after you buy the fund, so do not buy
  twice. While GRANDE holds something, the amount is lower than it could be.

Nothing is said if the interest would be less than $1 a year. These funds are not bank deposits. Their
yield changes, and it is taxed as income.

## When worker status is unavailable

An unreachable worker appears as **Unknown — worker unreachable** when local running intent
is recorded or cannot be read. Previous strategy checks and market snapshots are marked as
last reported; account, data coverage, research, and paper status are unverified. Use
**Refresh status** or **F5** to retry without starting a worker. Connect and Start stay locked
while running intent is unresolved.

The main **STOP** button can write a durable fence to an existing worker record when communication
fails. **Local stop recorded** confirms that local fence, while worker activity, already-sent
orders, and holdings remain unverified. A later connection requires a new review before Start.
Stop cannot create or repair a missing, corrupt, or incompatible control record; the app reports
that failure. **Stop and exit** also attempts the fence after a cold disconnected launch
and distinguishes an unconfirmed stop from a recorded fence.

## Optional AI

Ollama is optional. Paper trading, broker setup, Review and live controls work with AI off, which
is the default. Opening the app or chat does not start Ollama or load any model.

**AI chat** is a read-only conversation. Enter an installed Ollama model name and send a
question. It receives a bounded paper snapshot and recent messages at loopback only; it cannot
start sessions, apply settings or send orders. Missing models show an error; replies can be
cancelled and retried. Chat requires Ollama to be running separately. Before inference, GRANDE
checks installed-model metadata and available RAM, rejects cloud-routed and embedding-only models,
and uses explicit context and reply limits. It keeps a conservative 2 GiB RAM reserve and allows
one GRANDE request at a time. This is an admission estimate, not a memory guarantee. A model observed
cold is requested with immediate release after the reply; already-loaded models are not explicitly
unloaded. Cancelling a reply stops the local wait; it cannot guarantee the Ollama server has stopped
generating. GRANDE never downloads a model, kills other applications, or changes Ollama settings.

To connect a compatible local AI client for research, review a connected account, then open
**Session details** and enable **research MCP** for this worker session, or use
`research mcp enable` from the CLI. It starts off, is separate from trading, and exposes only
bounded research context and controls.
Stop, Revoke, or worker shutdown closes the connection and discards queued requests. Already
shared data cannot be recalled; do not put secrets in prompts. See the
[research connection guide](RESEARCH.md#agent-research-prompts-and-local-mcp) and
[privacy policy](../PRIVACY.md).

## Local data and privacy

Application records are stored under the current Windows user's `GRANDEAlpha` application-data
directory. Preserve the databases when upgrading: they contain order identities, fills, risk
history, and research evidence. Alpha Vantage access keys use credential storage or a process
environment variable; never paste them into issues or examples. Warning and error notifications
are kept in the local inbox; view them with
`.\grande.ps1 cli records notifications --unread`. They are not sent by email.
`broker forget` removes the stored Robinhood sign-in once no worker is running; see
[privacy](../PRIVACY.md) for each service contacted and how to remove its credentials.
The app is free: it has no checkout, licence check or paid plan. Pro is a roadmap, shown by
`config plans`; nothing is sold.

## Safety and account responsibilities

Sandbox and historical replay do not place broker orders. A saved connection preference is not
trading authorization. Approval applies only to the reviewed account, strategy, symbols, route,
and limits; broker permission and live data checks are separate. The app cannot guarantee fills,
settlement, liquidity, or continuous availability, and a market gap can exceed a local loss limit.
TQQQ and SQQQ target daily leveraged or inverse returns; multi-day returns can differ markedly
from a simple multiple of QQQ. Read the current fund and broker disclosures before using them.

Account eligibility, trading rules, jurisdiction, employment, residency, tax treatment, and use
of another person's capital depend on facts the app does not collect or certify. Consult the
broker and appropriately qualified professionals where needed. Broker confirmations and tax
forms—not the app's estimated P/L—are authoritative. Retain those records, including transfers,
fees, fills, and tax lots. Do not treat an app consent checkbox as legal or tax clearance.

The local calendar handles scheduled sessions, not every emergency closure, halt, or venue
outage. Fresh broker and venue responses remain authoritative. During an outage, use the broker's
own controls to inspect or manage open orders and holdings. App exit, a timed loss recovery, or
a cancellation request is never proof that an order is terminal or a holding is flat.

## Implemented behavior and remaining work

This is the authoritative capability matrix for the current checkout. “Implemented” describes
source code, not verified live broker behavior.

| Capability | Source status | Remaining before public/live claim |
|---|---|---|
| Desktop mixed-worker control, status, responsive layout, and Stop | Implemented | Installed Windows and provider-observed acceptance |
| Optional equity/crypto research and local MCP | Implemented; research only | Client-specific setup; no live order authority or model-performance claim |
| Trade history from GRANDE's live fills or Robinhood CSV exports | Implemented; read-only | Check against a real export, including splits and transfers |
| Daily trend state and fixed-rule comparison (CLI) | Implemented; research only | Successful real Yahoo download or your own price CSV; no edge demonstrated |
| Decision log and later scoring (CLI) | Implemented; research only | User-supplied daily stock prices and enough forward decisions |
| Mixed earnings-stock and TQQQ/SQQQ allocation | Implemented | No reliable advantage found on past prices; you enter each earnings report yourself |
| Mixed background autonomous runner | Implemented in source | Exact provider behavior and deployment acceptance |
| Named saved settings and backed-up flat-file upgrade | Implemented | Existing users must run the explicit upgrade |
| Persistent, exact-scope mixed authorization | Implemented in source | Provider-observed account acceptance |
| Durable references, deduplicated fills, process lease | Implemented in source | Provider-observed ambiguous-submission and partial-fill recovery |
| Daily mixed loss stop and recovery delay | Implemented in source | Live reconciliation across external broker activity |
| User-started hidden mixed worker and local control | Implemented in source | Installed Windows operation, restart, and provider-observed recovery |
| Public signed binary or paid plan | Not included | Signing, support, provider and legal review; billing is not included |

The desktop and CLI control the same user-started hidden worker. The old attended ETF and
live-shadow routes are retired; offline replay and historical records remain. An Agent desk research
status does not show that a live session is active or authorized.

## Troubleshooting

| Symptom | First check |
|---|---|
| Browser connection does not finish | Complete login only on the broker domain, then return to the local callback; inspect the local log and confirm no second app instance owns the lock. |
| Account or buying power looks wrong | Compare the exact Agentic account in the broker; refresh read-only state before any approval. |
| Quotes or earnings are missing | Check this computer's clock first: if it runs more than two seconds slow, no quote can be used, not even to sell. In Windows Settings, open Time & language, Date & time and choose Sync now. Then check timestamps, symbol coverage, provider permissions, quota, and whether consensus was captured before the announcement. Missing stock allocation stays in cash. Existing holdings are kept for up to 45 session minutes without data, or 90 in total while price history is being collected again, then sold. |
| A strategy remains idle | Inspect market window, fresh quotes, available buying power, approval scope, loss state, and the selected policy. The session monitor, like `last_cycle` in `session status`, names what a running session is waiting for. If reading the account keeps taking longer than the quote age limit, nothing can be sold either. A higher **Maximum quote age** in a new approval allows for it, but also accepts older quotes. An idle result is not necessarily an error. |
| Stop leaves a holding | Stop blocks local submissions; selling a filled holding is a separate reviewed action. Verify the broker position. |
| Exit warns about unverified orders | Check the broker directly. The local stop fence does not prove cancellation, and durable records remain for reconciliation. |
| The desktop closes but a session appears active | Check the worker's session status. Keep running in tray and closing a terminal do not stop it; Stop and exit writes the local fence. |

Never paste credentials, account identifiers, balances, or unredacted diagnostics into a public
issue. If an installed app behaves differently from the source, update or reinstall the exact
build; changing files does not change a process already running in memory.

See [configuration and CLI](CONFIGURATION_CLI.md) for exact commands,
[architecture](ARCHITECTURE.md) for execution boundaries, and
[development and release](DEVELOPMENT_RELEASE.md) for evidence required before distribution.
