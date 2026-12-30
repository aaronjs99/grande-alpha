# User guide

GRANDE Alpha runs on Windows and, with [fewer functions](#on-an-android-phone), on Android. It is experimental software, not
investment advice. No included strategy has been shown to be profitable. Leveraged and inverse ETFs can lose all the money you put
in.

## Start here

Install and start GRANDE as the [README](../README.md#install) says. Windows blocks scripts by default; the first line there
allows them in this window only. After the setup you can also double-click **Start GRANDE Alpha.cmd**.

- `.\grande.ps1 install` runs the setup and adds desktop and Start Menu shortcuts. With `-Packaged` they open the program that you
  [built](DEVELOPMENT_RELEASE.md#packaging-and-distribution).
- `.\grande.ps1 help` lists the other tasks, and `.\grande.ps1 cli --help` the [commands](CONFIGURATION_CLI.md).
- Before an update choose **Stop and exit**, or run `.\grande.ps1 cli session shutdown`. The background worker keeps the version
  it was started with, and the new version does not work through it.

Opening GRANDE starts nothing and contacts nobody.

## The desk and paper trading

The desk is one picture with a few words.

- **A print with a margin of paper is play money.** The mountain is that money over time, the line at its foot is what you started
  with, and the light crosses the sky once in a demo.
- **A picture that fills the window is real money**, or nothing runs. The light crosses it while the market is open, and the
  mountain is the price of QQQ. A warm light means that something is held.
- **Trouble changes the light.** A veiled sun in haze: GRANDE runs, but waits. An eclipse: something is held or an order is open,
  and nobody watches it. Cold fog without a sun: nobody knows what GRANDE does now. The words say what is wrong.

The six lanterns are NOVA (stocks), ORIN (crypto), VELA (analysis), KADE (data checks), RUNE (paper fills) and ZARA (portfolio);
the one at work is awake. **STOP** is always in the lower right corner. **Details** holds the figures, the chart, the last check,
the limits and every problem in full, and its **Log** the activity. The symbol at the top right (F10) opens the menu.

**Try play money** runs the demo with $1,000 for a minute. Its prices are random numbers, the same in every run, so gains are luck
and the costs of trading add up. It needs no account.

**Menu → Paper setup** has the other choices:

- **Change** chooses the rule. **Stocks and crypto** are test rules that never trade live. An [ETF
  rule](RESEARCH.md#strategy-comparison) watches QQQ and holds TQQQ or SQQQ, one fund at a time. Its demo covers two market days.
  **Settings** holds the numbers of a rule, and **Load…** and **Save…** read and write it as a file. The rule for real money is
  chosen apart.
- **Real prices** work after **Connect**, need no approval and cannot trade. A purchase is filled at a later price, and an ETF
  rule waits for market hours. If several of your accounts are eligible, choose one in the live setup first.
- **Details** there has the rest, such as $100 per purchase. With an ETF rule or real prices a purchase can use at most 40 % of
  the starting cash.

**End** keeps the journal. Paper trading and a live session cannot run together: **Check and approve** ends a running paper
session.

## Paper journal

**Menu → Journal** shows the saved paper runs, the latest 100, also while nothing runs. **Details** lists the trades of a run, 100
on a page, and **Older** shows earlier ones. **Export…** saves the page as CSV with exact numbers. **Save rule…** writes the ETF
rule of that run to a file. Virtual fills leave out fees and liquidity, and the last prices can be old, so a result is no proof of
an advantage.

## Trade history

**Trades** shows what sold shares brought after costs. Shares that are still held are named and not counted. It opens with
GRANDE's own live orders. **Details** shows what trading cost: how much worse the fills were than the middle of the last bid and
ask before each order. That quote can be some seconds old, and a few fills say little.

**Details → My other trades…** reads account-activity files (CSV) of Robinhood instead. Select every file of one account together,
ideally from its opening. Days that occur twice are counted once. Sales whose cost the files do not prove are listed with the
reason and left out; [the command line](CONFIGURATION_CLI.md#research-and-records) has the exact rules.

**Compare with QQQ** adds what the same money would have made in that fund over the same days, by closing prices. A same-day trade
counts as zero for QQQ, and money that waited between trades is left out. It asks before it downloads daily prices, and **Update
QQQ** renews them.

Your trades stay on this PC, and no broker is contacted. Options, dividends and wash sales are not included; use Robinhood's own
forms for tax.

## Strategy comparison

1. In **Menu → Compare**, press **Get prices** or **Open file…**. **Change** in **Details** picks one rule instead of all.
2. **Compare** tests eight rules and cash with the same play money at one, two and three times the costs. It selects a rule on
   earlier dates, tests it on later ones, and can reject every rule. [Research](RESEARCH.md#strategy-comparison) describes the
   method.
3. Select a row in **Details**. **Try play money** fills in the paper setup. **Save rule…** writes the rule to a file for paper or
   for your limits, also one that failed.

Nothing here starts a session.

### Comparison, paper and live

The same rule does not do the same everywhere, so neither the comparison nor paper predicts a live session:

| | Comparison | Paper, ETF rule | Live |
|---|---|---|---|
| Stops | At 1 % loss and 2 % gain; no purchase after 2 % loss in a day | No purchase after a fall of 3 % | The daily loss stop of your limits |
| Holding time | 45 minutes | Until the rule sells | Until the rule sells, or two days |
| Overnight | Never | If the rule keeps the fund | If the rule keeps the fund |
| Size of a purchase | Up to $100 of $1,000, less when prices swing | Always the amount you set | Up to 20 % of the account, within your limits; none when prices swing more than 10 % a day |
| Strength of a signal | Any | Any | 0.6 or more |
| Price checks | Once per bar | Every 5 seconds, in the demo once per step | Every 5 seconds, or as set in **Check every** |

### Download minute-level history

1. Create a free account at [Alpaca](https://app.alpaca.markets/) and generate an API key and secret.
2. Open **Menu → Compare → Get prices** and enter both there only. **Keep the keys safe on this PC** keeps them in Windows
   Credential Manager after a download that worked; **Change keys** replaces them.
3. **Last days** takes up to 60 calendar days. **Prices every** 5 minutes needs less memory, 1 minute is finer.
4. **Download** fetches these prices once and selects them in Compare. Closing the window cancels it, and earlier files stay as
   they were.

The prices are completed regular sessions of QQQ, TQQQ and SQQQ, adjusted for splits but not for dividends. They are not bid and
ask, and Alpaca is not connected for trading. See also [Alpaca's own
answers](https://docs.alpaca.markets/us/docs/market-data-faq).

In the command line the keys can also come from `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY`. Never write them into a command or a
settings file.

```powershell
.\grande.ps1 cli research sandbox run --source alpaca --allow-market-data --days 60 --interval 5m
```

## Broker session

You need an active Robinhood **cash** account that allows Agentic trading; every other type is refused. Money from a sale can be
spent again once it settles, normally on the next trading day. Connecting lets GRANDE read data of all your Robinhood accounts. It
uses only the list of accounts and what the chosen one needs, and it can trade only there.

Press **Go live** and follow **Connect → Limits → Approve**:

1. **Connect** opens the sign-in of Robinhood in your browser; a phone [needs a PC](#on-an-android-phone) for it. You have 15
   minutes. If Robinhood opens an account for the agent then and offers margin, decline it, because GRANDE needs a cash account.
2. **Set limits** opens a form. **Example** fills in $10 per order, $100 in total, $200 traded a day, a $5 daily loss stop, five
   orders a day, one a minute and one hour. This is no advice. Enter your account number, tick the funds that GRANDE may buy, and
   **Save**. Without a ticked fund or a stock nothing can be approved. **Edit limits** changes them later.
3. **Check and approve** lets Robinhood check the setup. Then a window asks for your approval of exactly that. You type
   `AUTHORIZE`. If the window says **buys nothing before it ends**, nothing can be bought with this
   approval.

You may approve outside market hours. The orders per day and the traded amount hold back purchases, never a sale. The daily loss
stop acts when GRANDE's result falls by that amount from its highest point since the last check of the previous trading day, so it
can act on a day that is still ahead. A loss can exceed it.

An approval holds for one account, setup, list of symbols, set of limits and trading rule, until you revoke it. Any change, also
an update that changes the rule, needs a new one, which withdraws the earlier one. **Terms** shows everything, also what past
prices said about the rule.

**The default rule, Recent move,** compares the price of QQQ with its price two hours earlier. Until two hours have passed it
takes the first price of the day, of the session or after a gap of more than 15 minutes. GRANDE never buys QQQ itself. It buys
TQQQ when QQQ has risen by at least 0.3 %, and SQQQ when it has fallen by as much. It keeps the fund until the move has turned
around. After two days it sells at the next check in market hours, so a fund bought before a weekend can be held for four days,
and buys again if the move is still large enough. The first 30 minutes of a session, a day or after such a gap only collect
prices: nothing is bought, and a sale by the rule waits too.

**Change** beside **Rule** offers three more, [Breakout, Day's move and Morning move](RESEARCH.md#strategy-comparison). They read
bars of one or five minutes, and like the default rule they often keep the fund overnight. If they miss a price that they need,
such as the opening, they wait for the next trading day, and a fund still held is sold after up to 90 minutes. Start before 9:30
in New York: with 5-minute bars, a start up to five minutes late takes its first price as the opening. The opening range of
Breakout can last at most 88 minutes with 1-minute bars and 80 with 5-minute bars. **Cash** buys no fund and sells those that
GRANDE holds. The other four are for paper and comparison only ([why](historical/EIGHT_RULES_2026-12-28.md)).

**While a session runs**, the desk says the most important, and **Details** the last check, what is held and how much of the day's
limits is used. With **Check every** below three seconds the log can leave out an order. Robinhood's answer to an order is no
proof of a fill, so check orders and holdings in its app.

### Single stocks

GRANDE never picks a stock by itself. It buys an allowed stock only after a report in which the company earned much more than
analysts expected, and only if you enter that report:

1. Store a free [Alpha Vantage](https://www.alphavantage.co/support/#api-key) key once: `.\grande.ps1 cli data earnings key-set`.
   It allows 25 requests in 24 hours and each stock needs two a day, so allow at most six stocks.
2. Run a session with the stock in its list during market hours on the last trading day before the report. It saves the analysts'
   estimate and the price. Neither can be added later, and prices are kept for only seven days.
3. Run it again in the market hours after the report. It asks about once per trading day until Alpha Vantage lists the result.
4. Enter when the company published the report, with the UTC offset (`-05:00` for New York in winter, `-04:00` in summer):

```powershell
.\grande.ps1 cli data earnings add-report --symbol AAPL --announced-at 2026-10-29T16:30-04:00
```

The command shows what it found, or says what is missing. The running session uses the entry from its next check. To correct the
time, enter the report again. If GRANDE then finds no result, the earlier entry stays in use. If it finds the result but no
estimate or price, the earlier entry is dropped, and a running session sells the stock.

- With the example limits the result must beat the estimate by at least 1 % of the share price, such as $2.50 for a stock at $250.
  Few reports do.
- GRANDE buys while the price is at least 0.2 % above the price after the report, the report is at most three days old, weekends
  included, and the stock has 30 minutes of its own prices. It sells when the rise is gone or the report is older.
- All stocks together take at most 40 % of the account in a new setup. A stock is bought only while it swings less than 80 % of
  the largest swing that the setup allows, and sold above that.
- **Details** counts the entered reports, also those that are too old or too weak.

## Stop, close, and recover

**STOP** blocks new orders and ends the session. It cancels no order already sent and does not sell. With nothing to stop it
says **Nothing was running**. When the approved time ends, holdings also stay in the account, and GRANDE sells nothing until you
approve again. `session revoke`, or **Withdraw the approval** on the phone, also withdraws the approval.

Closing GRANDE asks when something still runs. **Close the window only** leaves the worker trading, with an icon in the tray.
**Stop and exit** ends it, also when Robinhood does not answer, and warns about anything that you must check there. **Stay** goes
back.

### An account for GRANDE alone

Let only GRANDE trade the account, and turn dividend reinvestment off. It records its own fills, never yours. Any other holding
except [SGOV or BIL](#idle-money), a sale you make yourself, a reinvested dividend or a stock split ends each session at its first
check. The message names the symbol with both quantities. GRANDE can trade there again only when they are equal, which takes a
trade of the difference in the Robinhood app.

TQQQ and SQQQ have both split several times. After a split into more shares, selling the extra ones makes the quantities equal,
but GRANDE counts a loss that never happened, and its daily loss stop can block buying. After a reverse split into fewer shares,
do not buy the difference: it costs several times what you hold. GRANDE can then no longer trade that account, so manage the
holding in the Robinhood app.

### After a loss stop or a crash

After the daily loss stop GRANDE buys nothing for the rest of the day, but can still sell. With **when I clear it**, as in the
example, it buys again only after `session recovery-ack`, otherwise after the time you set, but never on the same day.

After a crash or restart only `session resume`, or **Resume** on the phone, continues the session. It first finds out what became of
an order that was on its way, and never repeats an uncertain one. While Robinhood cannot be reached it waits, until **STOP** or
the end of the approved time.

### An order without an answer

If GRANDE cannot know whether Robinhood took an order, it says **Checking the last order**, sends nothing else and looks for it
itself, as a rule for two to three minutes. If Robinhood lists the order, GRANDE goes on with it. If two looks a minute apart show
no trace of it and the holdings agree, GRANDE records that it never arrived and goes on. **STOP** works all the time. If the session
ends meanwhile, approve again, and GRANDE goes on looking.

An order that never arrived or that Robinhood rejected is not repeated at once: GRANDE waits 5, 15, then 60 minutes before the
next purchase, and 1, 2, then 5 minutes before the next sale of that symbol. After three in a row it says **Robinhood takes no
orders** and why. **Details** also show what Robinhood said, on this device only.

Only if the signs stay unclear for ten minutes does the session end with **One order has no answer**. Look for the order in the
Robinhood app. Then:

1. Press **STOP** and connect.
2. `.\grande.ps1 cli session resolve-order` lists the order. This needs the worker that `session connect` starts.
3. `.\grande.ps1 cli session resolve-order <ref>` looks at Robinhood again. If exactly one order there fits and explains what you
   hold, it shows that order. Unless you placed it yourself, type `TAKE <ref>`, and after a new approval GRANDE manages it. If
   none fits, type `RESOLVE <ref>` to record that it never arrived. Otherwise it says what stands in the way.

On the phone, **Resolve the order** does the same. From one day after the attempt, only an open order, a request that still waits
for your yes, or changed holdings stand in the way. Nothing is cancelled or sent again, and the attempt still counts toward the
day's limits. The same helps, from one day after it was sent, if Robinhood accepted an order but never lists it.

### Missing prices and lost connections

If prices are missing, GRANDE buys nothing and keeps what it holds. After 45 minutes of market time it sells at the next fresh
quote, or after 90 while it collects prices again. Time without a session does not count. Sales for age or a lost earnings report
still happen.

Quotes that stay too wide bar every purchase and count as missing: with Recent move after about 90 minutes, with a rule that reads
bars after one and a half bars. One faulty wide quote can still make Recent move sell and buy again.

If a connection is lost, GRANDE connects again by itself and asks again, but never sends an order twice. If the sign-in can
no longer be renewed, or Robinhood has changed its trading tools, the session ends and asks you to connect. A new sign-in
begins only while GRANDE connects.

While one of its orders is open, GRANDE sends no other, not even a sale. If you cancel that order in the Robinhood app, GRANDE
sends it again while it is still due, so press **STOP** first. A holding that cannot be sold or priced does not hold up the sale
of another one, but nothing is bought until that clears. After five minutes the screen says **Cannot sell**.

## On an Android phone

The app runs the same engine as the desktop inside the phone, with the same ETF rules, limits and approval. It has started on a
real phone, but its sign-in and its sessions were tested only with a stand-in, **not with Robinhood**, so begin with play money.
It needs a 64-bit phone with Android 8 or later, and you [build it yourself](../android/README.md). Older paper runs, single
stocks, Robinhood's CSV files, strategy comparison, news and AI exist only on the PC.

- **Sign in on a PC.** Robinhood refuses its sign-in page on phones. In **Live** choose **Connect Robinhood** and **Send link**,
  for example by mail to yourself. Open it in the browser of your PC and sign in. The last page cannot open, and that is right:
  send its whole address, which begins with `localhost:37654`, back to the phone, choose **Paste** and **Finish**. You have 15
  minutes in all; **New link** in **Details** begins again. The address works once and only on this phone, but show it to nobody.
  If Robinhood ends the sign-in later, you need a PC again. Until then GRANDE cannot sell; use the Robinhood app.
- **Let only one device trade an account.** The PC and the phone do not know about each other: each has its own records, approval,
  daily limits and loss stop. The other device does not know what this one bought, so its sessions end at the first check, and
  nobody manages the holding. Change only while GRANDE holds nothing and no order is open, and choose **Stop and exit** on the one
  before you connect the other.
- **Allow notifications and unrestricted battery use.** The app does not approve, start or continue a live session while the
  battery setting is **Restricted**, while its notifications or one of their two kinds, **Session** and **Alerts**, are off, and
  while **Alerts** are silent or only vibrate. With a battery setting between the two, Android can put GRANDE to sleep while the
  phone lies still, and it can then neither buy nor sell. It does not check whether the phone is muted or on Do Not Disturb.
- **Choose a rule** with a tap on its name, in **Paper** below the number, in **Live** under **Rule**. **Live** offers only rules
  that may trade real money. When the rule of a saved setup may no longer, or an update has changed it, **Live** asks you to
  choose.
- **Today** says what happens now, and **Details** has the day's checks, orders and limits. **Watching** means that the rule can
  give a signal. Otherwise you read what it waits for, such as **Collecting prices**, **Waiting for 3:30 PM** or **No buying
  today**. If the rule missed prices that it needs while something is held, **Today** counts down to the sale, such as **Sale
  within 53 minutes**.
- **One notification** stays while GRANDE's engine runs. It has its own **STOP** and shows **Live** with the time of the last
  check, **Paper**, or **Not trading**. During a live session others call you, once for each trouble:

  | Notification | When it comes |
  |---|---|
  | **Order sent** | Once Robinhood has the order. Check the fill in the Robinhood app |
  | **Loss stop reached** | At once |
  | **Cannot sell** | What GRANDE holds has had no usable price for five minutes, or Robinhood would not take a sale. Not even the loss limit can sell it then |
  | **No QQQ prices** or **QQQ quote too wide** | After five minutes, while something is held. The rule cannot judge without them |
  | **Approved time is over**, **Ended by itself**, **Holdings differ** or **Nobody is watching** | The session has ended without your STOP |
  | **Order refused** | At the first refusal by Robinhood. GRANDE asks again at every check |
  | **Robinhood wants your yes** or **Order needs your yes** | After one or two minutes. Until you answer in the Robinhood app, nothing else is bought or sold |
  | **Order still open** | After five minutes. No other order is sent until it ends |
  | **Robinhood is silent** | After five minutes of market hours without an answer |
  | **No checks** | After seven minutes of market hours without a check |
  | **Phone clock is slow** | After two minutes. GRANDE can neither buy nor sell until you set the clock |
  | **May still trade** | The engine has not answered for one minute |
  | **Android holds GRANDE back** | Battery use is now **Restricted**, **Session** is off or **Alerts** make no sound |
  | **STOP is saved** or **STOP not confirmed** | The engine did not confirm your STOP. Check your orders in the Robinhood app |
  | **STOP failed** | GRANDE may still trade. Use the Robinhood app at once |

- **Android can end the app**, for example when memory is short; so do a restart of the phone and an update of GRANDE, or of
  **Android System WebView** (on Android 8 and 9 **Chrome**), which the Play Store can install by itself. Then nothing trades,
  nobody manages what GRANDE bought, and no alarm comes. **Live session interrupted** tells you afterwards, but it can come late or
  not at all. Press **Resume** and type `RESUME`, or press **STOP**. Look for these updates before a session, and choose **Stop and
  exit** before you install one.
- **Keep the phone on its charger.** A session goes on while the screen is off, and keeps the phone awake.
- **Buttons instead of commands.** In the **Details** of **Live**, **Withdraw the approval** stands for `session revoke` and
  **Order without an answer** for `session resolve-order`; **Today** offers **Resolve the order** if only you can tell. **Clear pause**
  stands for `session recovery-ack`. In the settings, the symbol at the top right, **Sign out** stands for `broker forget`, and
  **Exit** has **Stop and exit**.
- **Remove the app only while GRANDE holds nothing.** This deletes the setup, the approval, all records and the sign-in, which is
  encrypted with a key that Android keeps for this app. A new installation does not know the holding and cannot trade the account
  until it is sold. Robinhood still lists the access until you remove it there.

## Idle money

Robinhood pays no interest on idle cash without Gold. SGOV and BIL are funds that hold short-term Treasury bills; in December 2026
they paid about 4 % a year. You may buy either one yourself in GRANDE's account, but only while no session runs. GRANDE counts it
in the account value, which its order sizes follow, but never buys or sells it.

During and after a session **Details** says how much cash was more than the limits let GRANDE use at one time: the free cash
without the largest total holding and one day's largest purchases, $100 and $50 with the example limits. That part can go into
such a fund. It is the amount of the last check, so do not buy twice. An amount that would earn less than $1 a year is not named.

After losing more than about half of one day's largest purchases, GRANDE may lack the cash for a purchase; then sell some of the
fund. Do so too before you use higher limits. These funds are not bank deposits. Their yield changes, and it is taxed as income.

## When worker status is unavailable

The worker is the hidden program that trades. When it does not answer, the desk says **May still trade** if a session is recorded
as running or the record cannot be read, and **Nobody is watching** if the worker has ended. **Try again** or **F5** asks again.
Connect and Start stay locked until you press **STOP**.

**STOP** then writes a stop into the records, which the worker obeys before every order. **STOP not confirmed**, but saved: it is
written, but orders already sent are not checked. **STOP failed**: it is not, so stop your orders in the Robinhood app. After
either you need a new review.

## Optional AI

Everything works with AI off, which is the default. Opening GRANDE or the chat starts no model.

**Menu → Ask your team** asks a local Ollama model that you have installed and started. It gets a small paper snapshot and recent
messages on this PC, and it cannot start sessions, change settings or send orders. GRANDE refuses models that run in a cloud,
checks the free memory first and keeps 2 GiB of it, but cannot guarantee it. It never downloads a model. Cancelling ends the wait,
not always the model's work.

To connect your own AI client for research, connect and check your limits, then press **Enable research MCP** in
**Details → Log**, or use `research mcp enable`. It starts off and has no access to orders. STOP, revoking the approval or ending the worker closes it. What was already
shared cannot be recalled. See the [research connection guide](RESEARCH.md#agent-research-prompts-and-local-mcp) and
[privacy](../PRIVACY.md).

## Local data and privacy

The records are in the `GRANDEAlpha` folder of your Windows application data. Keep the databases when you update: they hold
orders, fills, risk history and research. `.\grande.ps1 cli records notifications --unread` lists warnings; GRANDE sends no email.
`broker forget` removes the stored Robinhood sign-in once no worker runs. [Privacy](../PRIVACY.md) names each service contacted
and how to remove its keys. GRANDE is free: it has no checkout, licence check or paid plan.

## Safety and account responsibilities

GRANDE cannot guarantee fills, settlement or its own availability, and a jump of the price can exceed any loss limit. TQQQ and
SQQQ aim at three times the daily move of QQQ, up or down; over several days they can differ much from that. Read the current
papers of the funds. Its calendar knows planned market days, not sudden halts or closures.

It does not know whether the law, your employer, your country or your taxes allow you to trade, or to trade for others. Ask
Robinhood or a professional. Its confirmations and tax forms count, not GRANDE's results.

## Implemented behavior and remaining work

“Implemented” describes the source code, not proven behavior with the real broker.

| Capability | State | Still to prove |
|---|---|---|
| Desktop and command line control one hidden worker, with STOP | Implemented | An installed Windows program with the real broker |
| Live TQQQ, SQQQ and earnings stocks within one approved scope | Implemented | A real session. No reliable advantage was found on past prices |
| Recorded orders, partial fills, uncertain orders and recovery | Implemented, tested with a simulated broker | The real answers of Robinhood |
| Daily loss stop and recovery | Implemented | Changes in the account from outside |
| Android app with the same worker and alarms | Implemented | The Robinhood sign-in through a PC, and a real session |
| Trade history from GRANDE's fills or Robinhood files | Implemented, read only | A real file with splits and transfers |
| Paper trading, comparison and the AI connection | Implemented, research only | No advantage shown |
| Daily trend study and decision log (command line) | Implemented, research only | A real Yahoo download or your own prices, and enough decisions |
| Signed installer, scheduler, paid plan | Not included | |

The old attended ETF and live-shadow routes are gone.

## Troubleshooting

| Symptom | First check |
|---|---|
| The browser sign-in does not finish | Sign in only on Robinhood's own page, then return to GRANDE. If you closed that page, choose **Sign in again**, on the phone **New link** in **Details**. Close a second GRANDE. |
| Robinhood says **Use your desktop web browser** | Open the link of the phone app [on a PC](#on-an-android-phone). |
| Account or buying power looks wrong | Compare the Agentic account in the Robinhood app. |
| Quotes are missing | The clock of the PC or phone: if it is more than two seconds slow, or fast by more than **Oldest price**, no quote can be used, not even to sell. In Windows Settings open Time & language, Date & time and choose Sync now. What GRANDE does meanwhile: [missing prices](#missing-prices-and-lost-connections). |
| **Robinhood wants your yes** or **Robinhood asks you about each order** | Robinhood lets you approve each order of an agent. For GRANDE to trade alone, open the Robinhood app, your agent, **Safety Controls**, and turn **Trade approvals** off. GRANDE never changes this and never approves anything there. Robinhood may still ask about single orders: approve or decline them in its app. GRANDE sends nothing else meanwhile. |
| **Robinhood takes no orders** | The reason stands below it, and what Robinhood said in **Details**. GRANDE keeps trying, at most once an hour to buy and every five minutes to sell. If you hold something, you can sell it in the Robinhood app after **STOP**. |
| A stock is never bought | [Single stocks](#single-stocks): the estimate must be saved before the report. |
| The rule stays idle | **Details**, like `last_cycle` in `session status`, names what it waits for. This is often normal. If reading the account takes longer than **Oldest price**, nothing can be sold either; a higher value in a new approval also accepts older quotes. |
| STOP leaves a holding | STOP does not sell. Sell it in the Robinhood app, and see [an account for GRANDE alone](#an-account-for-grande-alone). |
| Closing warns about orders | Check them in the Robinhood app. A saved stop does not prove that an order was cancelled. |
| A session runs after closing | **Close the window only** does not stop it. Open GRANDE and choose **Stop and exit**. |

Never put keys, account numbers, balances or whole logs into a public issue. If GRANDE behaves unlike its source, update or
install it again; a running program does not change with its files.
