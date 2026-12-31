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

## The five places

The window on the PC and the app on the phone have the same places, the window at its left, the app at its foot. In a narrow
window the button at the top left (F10) opens them, and Ctrl+1 to Ctrl+4 and Ctrl+comma lead there too.

| Place | What is there |
|---|---|
| **Home** | The account value, what GRANDE made today, what it holds, [what it waits for](#what-it-waits-for) and the latest orders |
| **Activity** | The orders, the results and every check |
| **Practice** | [Play money](#practice-with-play-money) |
| **Limits** | [Real money](#broker-session): the sign-in, your limits and your approval |
| **Settings** | The rest. On the phone it opens with the wheel at the top right |

**While something runs,** or may run, two lines at the foot say what it does, with **STOP** beside them on every page. In the
window Ctrl+Shift+S is STOP too, from every page and window, and F5 checks now.

**Details** says more: the last check, the signal, how much of the limits is used and every problem in full. The two lines at the
foot open it.

**The picture** on **Home** is the market day. The light crosses the sky from the opening to the close, at night it is the moon.
The dark ridge is the price of QQQ, gold where a fund was held.

**If something is wrong,** a card on **Home** says what, with the button that helps. In the window the light changes too. A veiled
sun in haze: GRANDE runs, but waits. An eclipse: something is held or an order is open, and nobody watches it. Cold fog without a
sun: nobody knows what GRANDE does now.

Pages with real money are dark. Play money stands on light paper.

### What it waits for

While a live session runs, **Home** shows what the rule waits for:

- **A ring** while it collects prices or waits for its hour, such as 16 of 30 minutes, with the first time at which it could buy.
- **A line** once it can judge. The light on it is QQQ at the last check, and the gold ends are where the rule buys TQQQ or SQQQ.
  While a fund is held, the line shows QQQ and the price at which the rule sells, with the latest time of that sale.
- **A reason** when nothing can be bought or sold now.

Nothing there promises an order: your limits, a wide quote or Robinhood can still prevent it. A press opens **What it watches**.

## Practice with play money

**Practice → Start** runs $1,000 of play money for about a minute. The prices are random numbers, the same in every run, so gains
are luck and the costs of trading add up. It needs no account.

In the window **Set up** has the other choices, on the phone they stand on the page:

- **Strategy** [chooses what decides](#choose-a-strategy). **Stocks and crypto** are test rules that never trade live. An [ETF
  rule](RESEARCH.md#strategy-comparison) watches QQQ and holds TQQQ or SQQQ, one fund at a time. Its demo covers two market days.
  The strategy for real money is chosen apart, in **Limits**.
- **Real prices**, on the phone **Robinhood's prices**, work after **Connect**, need no approval and cannot trade. A purchase is
  filled at a later price, and an ETF rule waits for market hours. If several of your accounts are eligible, choose one in
  **Limits** first.
- With an ETF rule or Robinhood's prices a purchase can use at most 40 % of the starting cash.
- In the window, **Details** in **Set up** can repeat the demo, read news and ask a local model. The six lanterns on the picture
  are NOVA (stocks), ORIN (crypto), VELA (analysis), KADE (data checks), RUNE (paper fills) and ZARA (portfolio); the one at work
  is awake.

**STOP** ends a run and keeps its journal. Play money and a live session cannot run together: the check before an approval ends a
running play money run.

## Choose a strategy

**Strategy** in **Limits** is for real money, the one in **Practice** for play money. Choose a card. The picture shows a day of
QQQ and when this strategy buys (filled triangle) and sells (open triangle), below it which fund it holds. The arrows lead from one
moment to the next.

- **Would buy** and **Would sell** are worked out afterwards from the prices that GRANDE saw. **Bought** and **Sold** stand only
  for orders in its own records.
- **The sliders** change the settings, and the picture follows. The field beside a slider also takes a value between two steps, and
  **Reset** brings back the value it came with. Tap the name of a setting to see what it means. **Look back**, for example, is how
  long ago the price was that GRANDE compares with now. Nothing you try counts before **Save**.
- **Limits may stop after 1 buy** means that your limits allow at least that many purchases a day. What was bought in the night
  counts too.
- **The days** are up to five on which GRANDE recorded prices. Before the first one you see a made-up day.
- **No proven edge.** The line beside it says what ten years of past prices said about these settings. Tap it for more.
- **While GRANDE trades** you can look at every strategy. This changes nothing.
- In the window **Open file…** reads a rule from a file. In **Practice**, **More settings** has the finer numbers and **Save file…**.

A day shown here leaves out costs, and one good day proves nothing.

## Saved runs

In the window, **Activity → Play money** shows the saved runs, the latest 100, also while nothing runs. **Details** lists the trades
of a run, 100 on a page, and **Older** shows earlier ones. **Export…** saves the page as CSV with exact numbers. **Save rule…** writes
the ETF rule of that run to a file. Virtual fills leave out fees and liquidity, and the last prices can be old, so a result is no
proof of an advantage.

## Trade history

**Activity → Results** shows what sold shares brought after costs. Shares that are still held are named and not counted. It opens
with GRANDE's own live orders. **Details**, on the phone **How to read this**, also tells what trading cost: how much worse the
fills were than the middle of the last bid and ask before each order. That quote can be some seconds old, and a few fills say
little.

**Compare with QQQ** adds what the same money would have made in that fund over the same days, by closing prices. A same-day trade
counts as zero for QQQ, and money that waited between trades is left out. It downloads daily prices from Yahoo.

In the window, **Details → My other trades…** reads account-activity files (CSV) of Robinhood instead. Select every file of one
account together, ideally from its opening. Days that occur twice are counted once. Sales whose cost the files do not prove are
listed with the reason and left out; [the command line](CONFIGURATION_CLI.md#research-and-records) has the exact rules.

Your trades stay on this device, and no broker is contacted. Options, dividends and wash sales are not included; use Robinhood's
own forms for tax.

## Strategy comparison

1. In the window, open **Practice → Compare rules** and press **Get prices** or **Open file…**. **Change** in **Details** picks one
   rule instead of all.
2. **Compare** tests all rules that can read these bars, and cash, with the same play money at one, two and three times the costs.
   It selects a rule on earlier dates, tests it on later ones, and can reject every rule.
   [Research](RESEARCH.md#strategy-comparison) describes the method.
3. **Save rule…** writes the selected rule to a file for play money or for your limits, also one that failed. **Save report…**
   keeps the result.

Nothing here starts a session.

### Comparison, paper and live

The same rule does not do the same everywhere, so neither the comparison nor play money predicts a live session:

| | Comparison | Play money, ETF rule | Live |
|---|---|---|---|
| Stops | At 1 % loss and 2 % gain; no purchase after 2 % loss in a day | No purchase after a fall of 3 % | The loss limit you set |
| Holding time | 45 minutes | Until the rule sells | Until the rule sells, or two days |
| Kept overnight | Never | If the rule keeps the fund | If the rule keeps the fund |
| Trades [at night](#at-night) | Never | Never | Yes, unless you turn it off |
| Size of a purchase | Up to $100 of $1,000, less when prices swing | Always the amount you set | Up to 20 % of the account, within your limits; none when prices swing more than 10 % a day |
| Strength of a signal | Any | Any | 0.6 or more |
| Price checks | Once per bar | Every 5 seconds, in the demo once per step | Every 5 seconds, or as you set it; at night not more often than every 30 seconds |

### Download minute-level history

1. Create a free account at [Alpaca](https://app.alpaca.markets/) and generate an API key and secret.
2. Open **Practice → Compare rules → Get prices** and enter both there only. **Keep the keys safe on this PC** keeps them in
   Windows Credential Manager after a download that worked; **Change keys** replaces them.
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

Press **Use real money** on **Home**, or open **Limits**. Its filled button is always the next step:

1. **Connect** opens the sign-in of Robinhood in your browser; a phone [needs a PC](#on-an-android-phone) for it. You have 15
   minutes. If Robinhood opens an account for the agent then and offers margin, decline it, because GRANDE needs a cash account.
2. **Set limits** in the window opens a form, and **Edit limits** changes it later. The phone leads through the same in five steps:
   - **Account:** one that you leave [to GRANDE alone](#an-account-for-grande-alone).
   - **Funds:** TQQQ, SQQQ or both.
   - **Strategy:** Recent move, or [another one](#choose-a-strategy).
   - **Amounts:** **$100**, **$250** and **$500** each fill in all five, and you can change any. $100 means $100 in total, $50 per
     order, $400 traded a day, ten orders a day and a loss limit of $5. This is no advice, and nothing is chosen for you.
   - **Time:** until you press **STOP** or until a time that you set, and whether to [trade at night](#at-night).

   The rest is preset, such as the largest spread and one order a minute: **Details** in the form, **Fine limits** on the phone.
3. **Check and approve**, on the phone **Review**, lets Robinhood check the setup and then shows what you approve. Type
   `AUTHORIZE`. If it says that it **buys nothing before it ends**, nothing can be bought with this approval.

You may approve outside market hours. The orders per day and the traded amount hold back purchases, never a sale. The daily loss
stop acts when GRANDE's result falls by your loss limit from its highest point since the last check of the previous trading day, so
it can act on a day that is still ahead. It only stops buying, so a loss can exceed it.

An approval holds for one account, setup, list of symbols, set of limits and trading rule, until you withdraw it. Any change, also
an update that changes the rule, needs a new one, which withdraws the earlier one. **Full terms** in **Limits**, on the phone **All
terms**, shows everything that was checked. While GRANDE trades, press **STOP** before you change the limits; on the phone **Change
limits** does that.

**The default rule, Recent move,** compares the price of QQQ with its price two hours earlier. Until two hours have passed it
takes the first price of the day, of the night, of the session or after a gap of more than 15 minutes. GRANDE never buys QQQ
itself. It buys TQQQ when QQQ has risen by at least 0.3 %, and SQQQ when it has fallen by as much. It keeps the fund until the move
has turned around. After two days it sells at the next check in market hours, so a fund bought before a weekend can be held for
four days, and buys again if the move is still large enough. The first 30 minutes of a session, a day, a night or after such a gap
only collect prices: nothing is bought, and a sale by the rule waits too.

**Strategy** offers four more, [Day's average, Breakout, Day's move and Morning move](RESEARCH.md#strategy-comparison). They read
bars of one or five minutes, Day's average of one, and like the default rule they often keep the fund overnight. If they miss a
price that they need, such as the opening, they wait for the next trading day, and a fund still held is sold after up to 90 minutes.
Start before 9:30 in New York: with 5-minute bars, a start up to five minutes late takes its first price as the opening. The
opening range of Breakout can last at most 88 minutes with 1-minute bars and 80 with 5-minute bars. **Day's average** buys TQQQ
when QQQ is 0.15 % above its average since the opening, SQQQ when it is as far below, and sells when QQQ crosses that average.
Start it at most 15 minutes after the opening, or it waits for the next trading day. **Cash** buys no fund and sells those that
GRANDE holds. All others are for paper and comparison only, because over ten years they did worse or never bought ([eight
rules](historical/EIGHT_RULES_2026-12-28.md), [slopes and averages](historical/SLOPES_AND_AVERAGES_2026-12-30.md)). Among them are
**Speed** and **Speeding up**, the first and the second derivative of the price, and **Back to average**.

With less than three seconds between two checks the log can leave out an order. Robinhood's answer to an order is no proof of a
fill, so check orders and holdings in its app.

### At night

GRANDE trades day and night. The night is on by default. To turn it off, switch off **Trade at night**: in the window in the form
of your limits, on the phone in **Limits → Time**.

The night is Robinhood's 24 Hour Market outside the regular hours: from Sunday 8 PM to Friday 8 PM in New York, but not on
holidays, and only until 5 PM on a half day.

- **Past prices showed no extra gain at night.** Most likely it cost a little ([test](historical/NIGHT_2026-12-30.md)).
- **Review and approve every live setup again** after the update to version 0.31.0. An earlier approval covers only the day.
- **Day and night share the money and the daily limits.** They count from 8 PM in New York, so what the night uses is missing in the
  day.
- **At night GRANDE buys whole shares at a fixed price.** It buys nothing if one share costs more than **Per order** allows, or more
  than a fifth of the account.
- **A night order waits for one minute.** If nobody takes it, GRANDE has it cancelled and tries again: to buy after 5, 15 and then
  every 60 minutes, to sell after 1, 2 and then every 5.
- **What the day bought rests at night.** GRANDE cannot sell it before 9:30. What the night bought is sold at 9:30, or earlier if
  the rule says so.
- **If GRANDE is cut off,** for example because the phone dies, nobody cancels its night order. It can stay open, and fill, until
  8 PM in New York. Cancel it in the Robinhood app. GRANDE does so itself only once it is connected again: after a crash that takes
  **Resume**, or **STOP** and **Connect**.

Only Recent move trades at night, and only TQQQ and SQQQ. The other rules, single stocks and the ETF rules of **Practice** keep to
the day.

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

- With the preset limits the result must beat the estimate by at least 1 % of the share price, such as $2.50 for a stock at $250.
  Few reports do.
- GRANDE buys while the price is at least 0.2 % above the price after the report, the report is at most three days old, weekends
  included, and the stock has 30 minutes of its own prices. It sells when the rise is gone or the report is older.
- All stocks together take at most 40 % of the account in a new setup. A stock is bought only while it swings less than 80 % of
  the largest swing that the setup allows, and sold above that.

## Stop, close, and recover

**STOP** blocks new orders and ends the session. It has an open [night order](#at-night) cancelled, but no other, and does not
sell. GRANDE looks for the end of the night order for 20 seconds and then every minute, as long as it runs. What filled before
stays in the account.

When the approved time ends, holdings stay in the account too, and GRANDE sells nothing until you approve again. `session revoke`,
on the phone **Limits → All terms → Withdraw the approval**, stops the session and takes the approval back.

Closing the window asks when something still runs or starts. **Close the window only** leaves the worker trading, with an icon in
the tray. **Stop and exit** ends it, also when Robinhood does not answer, and warns about anything that you must check there.
**Stay** goes back.

### An account for GRANDE alone

Let only GRANDE trade the account, and turn dividend reinvestment off. It records its own fills, never yours. Any other holding
except [SGOV or BIL](#idle-money), a sale you make yourself, a reinvested dividend or a stock split ends each session at its first
check. The message names the symbol with both quantities. GRANDE can trade there again only when they are equal, which takes a
trade of the difference in the Robinhood app.

TQQQ and SQQQ have both split several times. After a split into more shares, selling the extra ones makes the quantities equal,
but GRANDE counts a loss that never happened, and its daily loss limit can block buying. After a reverse split into fewer shares,
do not buy the difference: it costs several times what you hold. GRANDE can then no longer trade that account, so manage the
holding in the Robinhood app.

### After the loss limit or a crash

After the daily loss limit GRANDE buys nothing for the rest of the day, but can still sell. It then buys again only after **Clear
pause** on **Home**, or `session recovery-ack`. Your limits can name a time instead of **when I clear it**, but never on the same
day.

After a crash or restart **Resume** on **Home**, or `session resume`, continues the session. [On the phone](#on-an-android-phone)
it mostly goes on by itself. It first finds out what became of an order that was on its way, and never repeats an uncertain one.
While Robinhood cannot be reached it waits, until **STOP** or the end of the approved time. Once that time is over, **Home** offers
**Approve again** instead.

A session that goes on after its process ended also looks who else has traded. If Robinhood lists an order of an agent that these
records do not know, made since GRANDE last looked, it sends nothing, stops and calls you: **Another device has traded this
account**.

### An order without an answer

If GRANDE cannot know whether Robinhood took an order, it says **Checking the last order**, sends nothing else and looks for it
itself, as a rule for two to three minutes. If Robinhood lists the order, GRANDE goes on with it. If two looks a minute apart show
no trace of it and the holdings agree, GRANDE records that it never arrived and goes on. **STOP** works all the time. After it
GRANDE trades nothing, but goes on looking every minute while it runs and is connected, and has a night order cancelled. If GRANDE
itself ended, **Resume** or approve again.

At night this takes up to 15 minutes, because a [night order](#at-night) can wait at Robinhood without a trace in what you hold.
Once GRANDE finds it, it has it cancelled after its minute, like every other. If the last order before 9:30 gets no answer, the
first sale of the day can wait until about 9:40.

If Robinhood took an order but does not list it, GRANDE reads the fill from what you hold. If that does not show it either, it says
**Last order not listed** after ten minutes and sends nothing else. If the order is open in the Robinhood app, cancel it there. The
session goes on by itself once the end is known, at the latest an hour after the order's trading day.

An order that never arrived or that Robinhood rejected is not repeated at once: GRANDE waits 5, 15, then 60 minutes before the
next purchase, and 1, 2, then 5 minutes before the next sale of that symbol. After three in a row it says **Robinhood takes no
orders** and why. **Details** also says what Robinhood said, on this device only.

Only if the signs stay unclear for ten minutes does the session end with **One order has no answer**. Look for the order in the
Robinhood app. Then:

1. Press **STOP** and connect.
2. Open **Resolve the order** on **Home** and choose **Look it up**. `.\grande.ps1 cli session resolve-order` lists the order, and
   with its reference looks it up.
3. If exactly one order at Robinhood fits and explains what you hold, GRANDE shows it. Unless you placed it yourself, type `TAKE`,
   and after a new approval GRANDE manages it. If none fits, type `RESOLVE` to record that it never arrived. Otherwise it says what
   stands in the way. The command asks for the reference after either word.

In the first minute after the attempt, and for a night order in the first 15 minutes, GRANDE does not record it as absent. From one
day after the attempt, only an open order, a request that still waits for your yes, or changed holdings stand in the way. Nothing is
cancelled or sent again, and the attempt still counts toward the day's limits.

### Missing prices and lost connections

If prices are missing, GRANDE buys nothing and keeps what it holds. After 45 minutes of market time it sells at the next fresh
quote, or after 90 while it collects prices again. Time without a session does not count, and neither does the night. Sales for age
or a lost earnings report still happen.

Quotes that stay too wide bar every purchase and count as missing: with Recent move after about 90 minutes, with a rule that reads
bars after one and a half bars. One faulty wide quote can still make Recent move sell and buy again.

If a connection is lost, GRANDE connects again by itself and asks again, but never sends an order twice. If the sign-in can
no longer be renewed, or Robinhood has changed its trading tools, the session ends and asks you to connect. A new sign-in
begins only while GRANDE connects.

While one of its orders is open, GRANDE sends no other, not even a sale. If you cancel that order in the Robinhood app, GRANDE
sends it again while it is still due, so press **STOP** first. A holding that cannot be sold or priced does not hold up the sale
of another one, but nothing is bought until that clears. After five minutes the screen says **Cannot sell**.

## On an Android phone

The app runs the same engine as the desktop inside the phone, with the same ETF rules, limits and approval. It has been signed in
through a PC and has traded on a real phone: **real orders were placed with version 0.30.2**. The night, and an order without an
answer, were only tested with a stand-in for Robinhood, so begin with play money. It needs a 64-bit phone with Android 8 or later,
and you [build it yourself](../android/README.md). Older play money runs, single stocks, Robinhood's CSV files, strategy comparison,
news and AI exist only on the PC.

- **Sign in on a PC.** Robinhood refuses its sign-in page on phones. In **Limits** choose **Send link**, for example by mail to
  yourself. Open it in the browser of your PC and sign in. The last page cannot open, and that is right: send its whole address,
  which begins with `localhost:37654`, back to the phone, put it into **The whole address** and choose **Finish**. You have 15
  minutes in all. If the link is used up or too old, **New link** begins again. The address works once and only on this phone, but
  show it to nobody. If Robinhood ends the sign-in later, you need a PC again. Until then GRANDE cannot sell; use the Robinhood app.
- **Let only one device trade an account.** The PC and the phone do not know about each other: each has its own records, approval,
  daily limits and loss limit. The other device does not know what this one bought, so its sessions end at the first check, and
  nobody manages the holding. Change only while GRANDE holds nothing and no order is open, and choose **Stop and exit** on the one
  before you connect the other.
- **Allow notifications and unrestricted battery use**, both in **Settings**. The app does not approve, start or continue a live
  session while the battery setting is **Restricted**, while its notifications or one of their two kinds, **Session** and
  **Alerts**, are off, and while **Alerts** are silent or only vibrate. With a battery setting between the two, Android can put
  GRANDE to sleep while the phone lies still, and it can then neither buy nor sell. It does not check whether the phone is muted or
  on Do Not Disturb.
- **The bar says what happens now.** **Live, watching** means that the rule can give a signal. Otherwise you read what it waits
  for, such as **Live, collecting prices** or **Live, waiting** with the time. If the rule missed prices that it needs while
  something is held, **Home** says when that is sold. **Left in another account** means that an earlier session for another account
  still holds something or has an order open there. This session does not manage it.
- **One notification** stays while GRANDE's engine runs. It has its own **STOP** and says what the bar says. A tap on it opens
  **Home**. During a live session others call you, once for each trouble:

  | Notification | When it comes |
  |---|---|
  | **Order filled** or **Order not filled** | Once the end of an order is known, several in a row in one message. Nothing comes for a night order that nobody took |
  | **Order sent** | Only while GRANDE cannot read its own records. Check the fill in the Robinhood app |
  | **Loss limit reached** | At once |
  | **Cannot sell** | What GRANDE holds has had no usable price for five minutes, or Robinhood would not take a sale. GRANDE cannot sell it then |
  | **No QQQ prices** or **QQQ quote too wide** | After five minutes, while something is held. The rule cannot judge without them |
  | **Approved time is over**, **Ended by itself**, **Ended by another order**, **Holdings differ** or **Nobody is watching** | The session has ended without your STOP |
  | **Order refused** | At the first refusal by Robinhood. GRANDE asks again at every check |
  | **Robinhood wants your yes** or **Order needs your yes** | After one or two minutes. Until you answer in the Robinhood app, nothing else is bought or sold |
  | **Order still open** | After five minutes. No other order is sent until it ends |
  | **Last order not listed** | After ten minutes. If it is open in the Robinhood app, cancel it there. No other order is sent until its end is known |
  | **Robinhood takes no orders** | After three failed orders in a row. The reason stands below it |
  | **TQQQ could not be sold** | The last sale before the close failed. Nothing sells it before the market opens, unless you do in the Robinhood app |
  | **One order has no answer** | GRANDE looked for ten minutes and cannot tell. [What to do](#an-order-without-an-answer) |
  | **Robinhood is silent** | After five minutes of market hours without an answer |
  | **No checks** | After seven minutes of market hours without a check |
  | **Phone clock is slow** | After two minutes. GRANDE can neither buy nor sell until you set the clock |
  | **May still trade** | The engine has not answered for one minute |
  | **Live session interrupted** or **Could not continue** | Android ended the app, and the session did not go on by itself. The reason stands beside it |
  | **Another device has traded this account** | Before a session that went on sends anything, or later. It has stopped |
  | **Android holds GRANDE back** | Battery use is now **Restricted**, **Session** is off or **Alerts** make no sound |
  | **STOP is saved** or **STOP not confirmed** | The engine did not confirm your STOP. Check your orders in the Robinhood app |
  | **STOP failed** | GRANDE may still trade. Use the Robinhood app at once |
  | **Order filled**, with a ring | An order that was still open when a session ended has filled after all. No session manages what it bought |
  | **Night order may be open** | GRANDE could not cancel an order of the night market for ten minutes. It can still fill. Cancel it in the Robinhood app |

- **In the night market** only these ring: **Night order may be open**, **Loss limit reached**, **could not be sold**, **Robinhood
  wants your yes** after ten minutes that hold back a sale, **Live session interrupted**, a **STOP** in the notification that is
  not confirmed, and the end of a session. The first request of a night for your yes comes without a sound. If a session ended
  only because the connection was lost, and GRANDE's records have nothing held and no order open, you see it without a sound, and
  it rings at the opening. An order, and one that fills after the session, comes without a sound. Everything else waits, and rings
  after the opening if it is still wrong.
- **Android can end the app**, for example when memory is short; so do a restart of the phone and an update of GRANDE, or of
  **Android System WebView** (on Android 8 and 9 **Chrome**), which the Play Store can install by itself. Until the app runs again,
  nothing trades and nobody manages what GRANDE bought.
  - **The live session then goes on by itself**, within the same approval. A silent notice, **Continued by itself**, names the
    gap. It mostly takes a minute or two, sometimes half an hour.
  - **After a restart of the phone, or more than two hours off, it asks you first**, because another device may trade the account
    by then. It calls you with **Live session interrupted**; open the app and press **Resume**. Unlock the phone once after a
    restart: before that nothing starts.
  - **It does not go on** after **STOP**, after a session that ended by itself, after **Sign out**, without a valid approval, or
    when Android ended it a fourth time within an hour. If it should have gone on but could not, GRANDE calls you with the reason.
    Then open the app and press **Resume** or **STOP**.
  - An order of the night that rests is cancelled, whether the session goes on or not. Where that fails, the call names it. It can
    still fill: cancel it in the Robinhood app.
  - Outside the day, that call rings only while something is held or an order is open. Else it waits without a sound, and rings at
    the next opening.
  - **Force stop** in Android's settings, which some phones also do when you swipe the app away, holds everything back, alarms
    included, until you open GRANDE. After **Stop** in Android's list of active apps GRANDE only calls you, and waits for
    **Resume**. Neither replaces **STOP**.
- **Keep the phone on its charger.** A session goes on while the screen is off, and keeps the phone awake.
- **Remove the app only while GRANDE holds nothing.** This deletes the setup, the approval, all records and the sign-in, which is
  encrypted with a key that Android keeps for this app. A new installation does not know the holding and cannot trade the account
  until it is sold. Robinhood still lists the access until you remove it there.

## Idle money

Robinhood pays no interest on idle cash without Gold. SGOV and BIL are funds that hold short-term Treasury bills; in December 2026
they paid about 4 % a year. You may buy either one yourself in GRANDE's account, but only while no session runs. GRANDE counts it
in the account value, which its order sizes follow, but never buys or sells it.

After each check **Log** in **Details** of the window, and `spare_cash` in `session status`, name the cash that the limits did not
let GRANDE use at one time. That is the free cash without the largest total holding and one day's largest purchases, $100 and $400
with the amounts of **$100**. That part can go into such a fund. It is the amount of the last check, so do not buy twice. The
window leaves out an amount that would earn less than $1 a year.

After losing more than about half of one day's largest purchases, GRANDE may lack the cash for a purchase; then sell some of the
fund. Do so too before you use higher limits. These funds are not bank deposits. Their yield changes, and it is taxed as income.

## When worker status is unavailable

The worker is the hidden program that trades. When it does not answer, GRANDE says **May still trade** if a session is recorded as
running, **Records unreadable** if the record cannot be read, and **Nobody is watching** if the worker has ended. **Try again**,
or in the window **F5**, asks again. Nothing can be connected or started until you press **STOP**.

If the worker has ended while a session ran, **Resume** on **Home** goes on with exactly the terms that you approved, in the window
after you have typed `RESUME`. If your setup has changed meanwhile, or is not complete, approve again instead.

**STOP** then writes a stop into the records, which the worker obeys before every order. **STOP not confirmed**, but saved: it is
written, but orders already sent are not checked. **STOP failed**: it is not, so stop your orders in the Robinhood app. After
either you need a new review.

## Optional AI

Everything works with AI off, which is the default. Opening GRANDE or the chat starts no model.

**Settings → Ask your team**, in the window, asks a local Ollama model that you have installed and started. It gets a small
snapshot of the play money and recent messages on this PC, and it cannot start sessions, change settings or send orders. GRANDE
refuses models that run in a cloud, checks the free memory first and keeps 2 GiB of it, but cannot guarantee it. It never downloads
a model. Cancelling ends the wait, not always the model's work.

To connect your own AI client for research, connect and review your limits. Then choose **Enable research MCP** in **Settings →
Log and research tools**, or use `research mcp enable`. It starts off and has no access to orders. STOP, withdrawing the approval
or ending the worker closes it. What was already shared cannot be recalled. See the [research connection
guide](RESEARCH.md#agent-research-prompts-and-local-mcp) and [privacy](../PRIVACY.md).

## Local data and privacy

The records are in the `GRANDEAlpha` folder of your Windows application data. Keep the databases when you update: they hold
orders, fills, risk history and research. `.\grande.ps1 cli records notifications --unread` lists warnings; GRANDE sends no email.
`broker forget`, on the phone **Sign out** in **Settings**, removes the stored Robinhood sign-in once nothing runs.
[Privacy](../PRIVACY.md) names each service contacted and how to remove its keys. GRANDE is free: it has no checkout, licence
check or paid plan.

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
| Live TQQQ, SQQQ and earnings stocks within one approved scope | Implemented. Real orders were placed with version 0.30.2 | Weeks of real trading. No reliable advantage was found on past prices |
| Trading at night | Implemented, tested with a simulated broker | A real night order and its cancellation. Past prices showed no extra gain |
| Recorded orders, partial fills, uncertain orders and recovery | Implemented, tested with a simulated broker | The real answers of Robinhood |
| Daily loss limit and recovery | Implemented | Changes in the account from outside |
| Android app with the same worker and alarms | Implemented. The sign-in through a PC works on a real phone. Real orders were placed with 0.30.2, whose answers it did not understand | A session over several days |
| Trade history from GRANDE's fills or Robinhood files | Implemented, read only | A real file with splits and transfers |
| Play money, comparison and the AI connection | Implemented, research only | No advantage shown |
| Daily trend study and decision log (command line) | Implemented, research only | A real Yahoo download or your own prices, and enough decisions |
| Signed installer, scheduler, paid plan | Not included | |

The old attended ETF and live-shadow routes are gone.

## Troubleshooting

| Symptom | First check |
|---|---|
| The browser sign-in does not finish | Sign in only on Robinhood's own page, then return to GRANDE. If you closed that page, connect again, on the phone with **Send link**. Close a second GRANDE. |
| Robinhood says **Use your desktop web browser** | Open the link of the phone app [on a PC](#on-an-android-phone). |
| Account or buying power looks wrong | Compare the Agentic account in the Robinhood app. |
| Quotes are missing | The clock of the PC or phone: if it is more than two seconds slow, or fast by more than **Oldest price**, no quote can be used, not even to sell. In Windows Settings open Time & language, Date & time and choose Sync now. What GRANDE does meanwhile: [missing prices](#missing-prices-and-lost-connections). |
| **Robinhood wants your yes** or **Robinhood asks you about each order** | Robinhood lets you approve each order of an agent. For GRANDE to trade alone, open the Robinhood app, your agent, **Safety Controls**, and turn **Trade approvals** off. GRANDE never changes this and never approves anything there. Robinhood may still ask about single orders: approve or decline them in its app. GRANDE sends nothing else meanwhile. |
| **Robinhood takes no orders** | The reason stands below it, and what Robinhood said in **Details**. GRANDE keeps trying, at most once an hour to buy and every five minutes to sell. If you hold something, you can sell it in the Robinhood app after **STOP**. |
| A stock is never bought | [Single stocks](#single-stocks): the estimate must be saved before the report. |
| Nothing is bought at night | [At night](#at-night): one share must fit into **Per order**. |
| The rule stays idle | [**Home**](#what-it-waits-for), like `last_cycle` in `session status`, names what it waits for. This is often normal. If reading the account takes longer than **Oldest price**, nothing can be sold either; a higher value in a new approval also accepts older quotes. |
| STOP leaves a holding | STOP does not sell. Sell it in the Robinhood app, and see [an account for GRANDE alone](#an-account-for-grande-alone). |
| Closing warns about orders | Check them in the Robinhood app. A saved stop does not prove that an order was cancelled. |
| A session runs after closing | **Close the window only** does not stop it. Open GRANDE and choose **Stop and exit**. |

Never put keys, account numbers, balances or whole logs into a public issue. If GRANDE behaves unlike its source, update or
install it again; a running program does not change with its files.
