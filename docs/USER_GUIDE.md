# User guide

GRANDE Alpha is a local application for trading research and controlled broker execution, for Windows
and, with [fewer functions](#on-an-android-phone), for Android.
It is experimental software, not investment advice. No included strategy has been shown to be
profitable. Leveraged and inverse ETFs can lose substantial value.

## Start here

Use Windows 10 or 11 and Python 3.11 or 3.12. From the repository root in PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process Bypass -Force
.\grande.ps1 setup
.\grande.ps1 run
```

Windows blocks scripts by default; the first line allows them in this window only.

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
of the whole session, recent activity and six research modules: NOVA (stocks), ORIN (crypto), VELA
(analysis), KADE (data checks), RUNE (paper fills) and ZARA (portfolio). **STOP** stays visible while
the desk scrolls.

**Start paper** opens the Paper setup tab with editable $1,000 starting cash and $100 per entry.
These defaults apply only to virtual money. With broker quotes, each entry can use at most 40% of the
starting cash. Press **Start paper** in the form to run the synthetic demo,
or choose broker quotes after Connect. With one eligible account, quote-only paper needs no
live-session Review or financial approval; it never changes live trading authority. Multiple
eligible accounts need an explicit account choice in broker setup. **Stop paper** keeps the virtual
journal. Paper trading and a live session cannot run at the same time: Review for a live session stops a
running paper session and keeps its journal.

**Stocks + crypto** keeps the original paper-only rules. Choose an ETF strategy instead to
watch QQQ and simulate TQQQ or SQQQ, one fund at a time. **Edit** changes its settings,
**Load** imports a profile, and **Stop paper** ends a run before switching. ETF mode uses
no social feeds, news or AI. Its demo covers two accelerated sessions. With broker quotes
the rule waits for fresh regular-session observations. A virtual fill requires a later fund quote.

**Repeat** applies only to the synthetic demo and clears when you switch to broker quotes. Demo
fills and chart marks use a fixed **Demo time** clock; the journal's session picker shows when the
run was actually started, and Activity uses the actual run time. The synthetic paths repeat
by design. They test the workflow and provide no evidence of an edge.

Select an **Activity** update to read and copy its full message. **Details** contains full
status, guidance, data coverage and the control log. **View → Switch light / dark** changes the
appearance, and the app remembers it. Setup tabs adapt to narrow windows.

## Paper journal

**Research → Paper journal** reads saved virtual fills independently of the worker. The session
picker lists the latest 100 sessions. Each page shows up to 100 fills, newest first; **Older fills**
continues through the complete journal, and **Refresh** returns to that session's latest page.
Hover over a number for its exact value. **Export page** preserves decimal quantities and
prices in CSV. **Save rule** recovers a verified ETF profile from a saved session when available.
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

1. Open **Research → Compare strategies**. Choose **Download** or **Open** a local history.
2. Compare **All ETF rules**, or choose one and use **Edit** or **Load**. Match the bar length
   to the data. Rolling momentum uses sampled closes in historical bars.
3. Press **Compare**. Select a row and press **Paper** to open a one-pass synthetic setup.
   Check the amounts and press **Start paper** when ready. Hover over a row for the screen result.
4. **Report** saves the comparison. **Save rule** writes one profile to a new JSON file.
   Reopen it in **Setup → Paper → Load**. To prepare separate broker terms, use
   **Broker session → New session → Strategy → Load**. Neither choice carries over money,
   permissions or positions. Review the exact rule and account limits before approving live use.

The comparison tests eight active rules and cash at 1×, 2× and 3× execution costs. It selects
on earlier dates and tests on later dates. Every active rule can fail. Saving a row works even
when it failed. See the [method and mathematics](RESEARCH.md#strategy-comparison).

### Download minute-level history

Open **Research → Compare strategies → Download**. Create a free Alpaca account at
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

Connecting lets GRANDE read data of all your Robinhood accounts, not only of the one that you choose. It uses
only the list of accounts and what the chosen account needs, and it can trade only there.

Open **Session → Broker session setup** and follow **Connect → Set limits → Review → Start**.
Choose your own account, allowed symbols, order and exposure caps, daily loss amount and recovery
policy; a new setup file leaves financial limits unfilled. The orders per day and the daily traded
amount stop purchases: a sale counts toward them, but is never held back by them. You may approve outside market
hours, but an order still needs a supported regular session, fresh broker data, broker permission
and intact risk controls.

**New session** opens a form; no setup file has to be written by hand. Its clearly labelled
example uses $10 per order, $100 total exposure, $200 daily traded amount, a $5 daily loss stop,
five orders per day and one per minute, with manual loss recovery and a one-hour window. These are
illustrative settings, not personalized risk advice or a guarantee that losses cannot exceed the
stop. The stop acts when GRANDE's result falls by that amount from its highest point since the last
check of the previous trading day, so it can act on a day that is still ahead. Fill your exact
account and allowed symbols, check the Strategy tab, and save the setup.

The list of allowed symbols is what turns the live rules on. It is empty in a new setup, also after
**Fill example**, and a setup without symbols cannot be reviewed or started. TQQQ and SQQQ turn on the ETF
rule, a stock the earnings rule. GRANDE only watches QQQ and never buys it. **STOP** turns the rules off
again. `session revoke` in the command line also withdraws the stored approval. It needs GRANDE's background
worker, so run it before **Stop and exit**, or run `session connect` first. Neither one sells what GRANDE holds.

**The default ETF rule**, rolling QQQ momentum, compares the price of QQQ with its price two hours earlier, or with the first price of the day or
since the session last had no prices for more than 15 minutes. GRANDE buys TQQQ when QQQ has risen by at least
0.3 %, and SQQQ when it has fallen by as much. It keeps the fund until the move has turned around. While the move
is smaller than 0.3 %, it adds nothing. After two days it sells the fund at the next check in market hours, so a
fund bought before a weekend can be held for four days. If the move is still at least 0.3 %, it buys the fund again.
The first 30 minutes of a session, of each trading day, and after such a gap in the prices, only collect prices: no
fund is bought then, and a sale that follows from the rule waits too. A stock is bought only after 30 minutes of its
own prices.

The **Strategy** tab also offers [other QQQ rules](RESEARCH.md#strategy-comparison). A bar
rule can take longer to warm up. A missed bar resets its state. Some rules need the session
open or the prior close. The broker still checks data freshness, volatility, confidence,
spreads and exposure. **Cash** targets zero ETF holdings and can sell existing fund shares.
Stocks follow the separate **Earnings** settings. Passive reference returns and daily studies
are research only.

**Edit setup** reopens a draft or complete setup and saves a new copy. Unfilled fields remain
blank; an incomplete setup cannot reach Review or Start. Preparing a file works while disconnected.
The setup panel displays saved limits; **Edit setup** is the one place to change them. Cancelling
the editor preserves the loaded setup. Opening the editor clears the review. Legacy version 1
setups use the default rolling profile. An older approval cannot authorize the new rule revision.

**Single stocks.** GRANDE trades TQQQ and SQQQ by itself, but never picks a stock by itself. It buys an
allowed stock only after a report in which the company earned much more than analysts expected, and
only if you enter that report:

1. Store a free [Alpha Vantage](https://www.alphavantage.co/support/#api-key) key once, before Start:
   `.\grande.ps1 cli data earnings key-set`. It allows 25 requests in 24 hours and each stock needs two a day,
   so allow at most six stocks; with more, some results can arrive hours late.
2. Run a session with the stock in its list during market hours on the last trading day before the report comes
   out. It saves the analysts' estimate and the price. Neither can be added later, and prices are kept for only
   seven days.
3. Run it again in the market hours after the report. It saves the result once Alpha Vantage lists it, and
   asks about once per trading day.
4. Enter the time at which the company published the report, with its UTC offset (`-05:00` for New York in
   winter, `-04:00` in summer):

```powershell
.\grande.ps1 cli data earnings add-report --symbol AAPL --announced-at 2026-10-29T16:30-04:00
```

The command shows the estimate, the result and the prices before and after the report that it found, or
says what is missing. The running session uses the entry from its next check. To correct the time, enter the
report again. If GRANDE finds no result for the new time, the earlier entry stays in use. If it finds the
result but no estimate or price, the earlier entry is dropped, and a running session sells the stock.

With the example limits, the result must beat the estimate by at least 1 % of the share price, such as $2.50
for a stock at $250. Few reports do. GRANDE buys the stock only while its price is at least 0.2 % above the
price after the report in your entry, and the report is at most three days old, weekends included. A running session
sells it when that rise is gone or the report is older, even if the maximum holding time is longer. **Details**
counts the entered reports as events, even those that are too old or too weak to buy on. All stocks
together can take at most the smaller of the stock and sector fractions, 40 % of the account in a new
setup, because GRANDE does not know the sectors and treats all stocks as one. A stock that GRANDE holds keeps its
place; another one is bought only with what is left. A stock is bought only while its volatility is below 80 % of the
maximum in the setup, and sold when it is above the maximum.

**Details** shows the latest strategy check, the last order, what GRANDE recorded as held, and when
GRANDE last read prices. While a session runs, the desk shows the same in place of the paper figures. The activity log
names each order; with **Check every** below three seconds it can leave some out. When Robinhood cannot be reached for more than five minutes of market hours, the desk shows an amber notice. A broker response is not proof of a fill; check orders, fills, balances and positions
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

An approval holds only for the trading rule it was given for. After an update that changes the rule, as 0.27.0
does, GRANDE asks for a new review and approval before it trades again.

The mixed runner stores one approval for an exact account, setup, list of symbols, and limits
until revoked. A setup with other dates or limits needs a fresh approval, and the question for it says
that approving also withdraws the earlier one. After a crash or restart, only
`session resume` in the command line, or **Continue the saved session** on the phone, continues the saved session.
It may use the unchanged approval only after checking the durable ledger and account lease; it must not blindly repeat
an uncertain order. While Robinhood cannot be reached it waits, until **STOP** or the end of the approved time. Manual loss-stop recovery requires an explicit acknowledgement. A timed delay makes recovery
eligible only after its stored deadline, and never resets the same day's loss latch. A loss stop can
allow backed, risk-reducing exits; ordinary Stop or Revoke cannot.

If a placement times out or is interrupted, GRANDE cannot know whether the broker received it, so
trading on that account stays blocked until broker records identify the order. GRANDE also closes
the broker connection, so that the order cannot be sent later; connect again to continue. If the
broker's own order history shows the order never arrived, stop trading, connect the broker and run
`session resolve-order` to list it (this needs the worker that `session connect` starts), then
`session resolve-order <ref>` to record it as absent. The command checks broker orders and holdings
again and refuses if any could be that order. From one day after the attempt, only an open order or changed
holdings can stand in the way. It never cancels or resends anything, and the attempt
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

A wide quote can block purchases. A gap of more than 15 minutes between usable prices
restarts risk collection. The holding limits for missing data still apply.

## On an Android phone

The Android app runs the same engine as the desktop inside the phone, with the same ETF catalog,
limits and approval. Choose the rule and expand **Settings** separately in Paper and broker
setup. The original Android release was tested in an emulator with a stand-in broker.
The new controls have browser and Python bridge checks. Begin with the paper demo.
It needs a 64-bit phone with Android 8 or later and is built from this repository as [android/README.md](../android/README.md)
describes. It has the paper demo and paper trading with broker quotes, the last paper run with its latest 100 fills, live
sessions with TQQQ and SQQQ, and the trade history of its own orders. Older paper runs, single stocks, Robinhood's CSV files,
strategy comparison, news and AI exist only on the PC.

- **Let only one device trade an account.** The PC and the phone do not know about each other: each has its own records,
  approval, daily limits and loss stop. Change from one to the other only while GRANDE holds nothing and no order is open.
  The other device does not know what this one bought, so it ends each session at its first check, and nobody manages the
  holding. It also counts the day's orders and losses from zero. Choose **Stop and exit** on the one device before you
  connect the other. On the phone it is under **Settings and help**, the symbol at the top right.
- **Allow notifications and unrestricted battery use** when the app asks. It refuses to approve, start or continue a live
  session while Android's battery setting for GRANDE is **Restricted**, while its notifications or one of their two kinds,
  **Session** and **Alerts**, are off, and while **Alerts** are silent. With a battery setting between Restricted and
  Unrestricted it trades, but Android can put it to sleep while the phone lies still, and it can then neither buy nor sell.
  If you turn the notifications off during a session, it goes on, but you hear no alarm. GRANDE does not check whether the
  phone is muted or on Do Not Disturb; then you do not hear its alarms either.
- **To approve**, you type `AUTHORIZE`; the app adds the code of the setup, which it shows under the field. On the PC you type
  both.
- **What you see and hear.** The **Today** page shows the day's checks, orders and limits. While GRANDE's engine runs, one
  notification shows what it does and has its own **STOP**. During a live session, others call you:

  | Notification | When it comes |
  |---|---|
  | **Order sent** | After an order. Check the fill in the Robinhood app |
  | **Loss stop reached** | At once. Nothing is bought for the rest of the day, or for longer if your setup says so |
  | **GRANDE stopped trading** or **GRANDE stopped** | The session has ended by itself, also at the end of the approved time |
  | **Robinhood refuses an order** | At the first refusal. GRANDE asks again at every check |
  | **Android holds GRANDE back** | Battery use is now **Restricted**, **Session** is off or **Alerts** are silent |
  | **GRANDE does not answer** | The engine has not answered for one minute |
  | **This phone's clock is slow** | After two minutes. GRANDE can neither buy nor sell until you set the clock |
  | **Robinhood cannot be reached** | After five minutes of market hours without an answer |
  | **An order waits at Robinhood** | It has been open for five minutes. No other order is sent until it ends |
  | **GRANDE has stopped checking** | There was no check for seven minutes of market hours |
  | **STOP is saved** or **STOP failed** | You pressed STOP in the notification, but the engine did not confirm it. Check your orders in the Robinhood app |

  Each trouble is told once until it is over. The app itself sends these, so none comes while the phone is off or after
  Android has ended the app.
- **What ends a session.** **STOP**, the end of the approved time, or an error that GRANDE cannot wait out, such as a holding
  that it did not buy. A session goes on while the screen is off. It keeps the phone awake, so leave the phone on its charger.
- **Android can end the app**, for example when memory is short. A restart of the phone and an update of the app end it, too.
  Then nothing trades, and what GRANDE bought stays in the account without anyone managing it. The notification **Live
  session interrupted** tells you, after a restart only once you have unlocked the phone. It can come late or not at all.
  Nothing goes on by itself: open the app, type `RESUME` and press **Continue the saved session**, or press **STOP**. Before
  you install an update, choose **Stop and exit**.
- **STOP**, on every page and in the notification, blocks new orders and ends the session or the paper run. **Stop and exit**
  also ends GRANDE's engine. Neither cancels an order already sent or sells anything. To trade again, you review and approve
  again.
- **Buttons instead of commands.** The **Live** page has **Withdraw the approval** for `session revoke`, which needs no
  connection to Robinhood, **Clear the loss pause** for `session recovery-ack`, and **An order has no answer** for
  `session resolve-order`. **Settings and help** has **Sign out** for `broker forget`.
- **Remove the app only while GRANDE holds nothing.** This deletes the setup, the approval, all records and the sign-in, which
  is encrypted with a key that Android keeps for this app. A new installation does not know the holding and cannot trade the
  account until it is sold. Removing the app does not revoke access at Robinhood and does not sell anything.

## Idle money

Robinhood pays no interest on idle cash without Gold. SGOV and BIL are funds that hold short-term
Treasury bills; in December 2026 they paid about 4 % a year. You may buy either one yourself in
GRANDE's account. GRANDE counts it in the account value, which its order sizes follow, but never
buys or sells it, so it cannot be an allowed symbol. Buy or sell it while no session runs, because an
open order of yours ends the session.

GRANDE can only buy with the cash that is left. In a cash account the money from a sale is free
again on the next trading day, so with too little cash it trades less often. During and after a session,
**Details** says how much cash was more than the setup's limits let GRANDE use at one time: the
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
orders, and holdings remain unverified. If an order was still open or its outcome unknown, or if GRANDE still holds
something that no session manages, the desk says so also after a restart. A later connection requires a new review before Start.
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
**Details** and enable **research MCP** for this worker session, or use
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
The app is free: it has no checkout, licence check or paid plan.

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
| Mixed earnings-stock and TQQQ/SQQQ allocation | Implemented | No reliable advantage found on past prices; you enter the time of each earnings report yourself |
| Mixed background autonomous runner | Implemented in source | Exact provider behavior and deployment acceptance |
| Named saved settings and backed-up flat-file upgrade | Implemented | Existing users must run the explicit upgrade |
| Persistent, exact-scope mixed authorization | Implemented in source | Provider-observed account acceptance |
| Durable references, deduplicated fills, process lease | Implemented in source | Provider-observed ambiguous-submission and partial-fill recovery |
| Daily mixed loss stop and recovery delay | Implemented in source | Live reconciliation across external broker activity |
| User-started hidden mixed worker and local control | Implemented in source | Installed Windows operation, restart, and provider-observed recovery |
| Android app with the same worker, notifications and alarms | Implemented in source | A real phone, the Robinhood sign-in and a real session; so far tested only in an emulator with a stand-in broker |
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
