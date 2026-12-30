# Changelog

## 0.31.0 - 2026-12-30

**Review and approve your live setup again after this update.** An earlier approval covers only the day.

**GRANDE trades at night too.** It uses Robinhood's 24 Hour Market from Sunday 8 PM to Friday 8 PM in New York. This is on by
default; **Trade at night** in **Limits** turns it off. [How it works](docs/USER_GUIDE.md#at-night)

- Past prices showed no extra gain at night. Most likely it cost a little ([test](docs/historical/NIGHT_2026-12-30.md)).
- At night GRANDE buys whole shares at a fixed price and has the order cancelled after a minute. **Per order** must allow at least
  one share.
- Day and night share the money and the daily limits, which count from 8 PM in New York.
- **STOP** has an open night order cancelled. It cancels no other order and does not sell. If GRANDE is cut off, a night order can
  stay open until 8 PM in New York.
- A night order without an answer is settled as by day, but it counts as absent only after 15 minutes. Once found, it is cancelled
  after its minute. If the last order before 9:30 gets no answer, the first sale of the day can wait until about 9:40.
- Tested with a stand-in, not yet with Robinhood.

**New places on the phone and the desktop**

- **Home**, **Activity**, **Practice** and **Limits**, and **Settings** for the rest. They replace the menu and most windows.
- **Home** shows the account value, what GRANDE made today, what it holds and the latest orders. The picture also covers the night,
  if GRANDE may trade then.
- **Home** also shows [what a live session waits for](docs/USER_GUIDE.md#what-it-waits-for): a ring while it collects prices, then
  how far QQQ is from a purchase or a sale. A tap says what GRANDE watches and what not.
- Two short lines beside **STOP** say what runs, on every page. When nothing runs, they are gone.
- Three choices of amounts that fit each other replace the example, and none is chosen for you. A first setup trades from now until
  you press **STOP**, day and night if its rule can. Until now the example ended after one hour.

**Strategies by picture**, on the phone and the desktop

- **Strategy**, in **Limits** and in **Practice**, replaces the list of rules. It shows a day of QQQ and when each strategy buys and
  sells. Sliders change the settings, and the picture follows. [How to read it](docs/USER_GUIDE.md#choose-a-strategy)
- While GRANDE trades, the page shows what it really bought and sold today. You can look at other strategies, and nothing changes.
- The night stays as you chose it when you try a strategy that only trades by day.

**Also**

- Four new rules. **Day's average** follows QQQ above or below its average of the day, and may trade real money. **Speed** and
  **Speeding up** follow the first and the second derivative of the price, and **Back to average** buys against the move. These three
  are for paper only: over ten years they did [worse than a steady holding](docs/historical/SLOPES_AND_AVERAGES_2026-12-30.md).
- The engine itself now refuses a rule that is for paper only, whatever brought the setup to it.
- GRANDE also follows a long list of orders when Robinhood names its next page by a plain value instead of a link. Until now such
  an answer would have ended the session.
- Troubles are told in fewer words. If GRANDE cannot read its own records, it says **Records unreadable**.
- While a session runs, GRANDE also says what an earlier one has left in another account: **Left in another account**.
- What an order bought or sold is shown within seconds, however rarely you have the prices checked, and also when you press **STOP**
  right after it.
- While nobody knows how an order ended, GRANDE says **Holdings not known**, or that it may be more or less than it shows. Until now
  it could say **Nothing held**.
- An order that is filled in part shows both numbers, such as **2 of 7 filled**, and its limit in place of a price that nobody paid.
  A night order that has run out unseen says **May have filled**.
- If an order that is not from GRANDE ends a session, GRANDE names it: **Ended by another order**.
- The daily loss stop is now called **Loss limit** everywhere. It has never sold anything.
- While nobody knows how an order ended, GRANDE says **Holdings not known**, or that it may be more or less than it shows. Until now
  it could say **Nothing held**.
- An order that is filled in part shows both numbers, such as **2 of 7 filled**, and its limit in place of a price that nobody paid.
  A night order that has run out unseen says **May have filled**.
- If an order that is not from GRANDE ends a session, GRANDE names it: **Ended by another order**.
- The daily loss stop is now called **Loss limit** everywhere. It has never sold anything.

**On the desktop**

- After an interruption **Resume**, **Resolve the order** and **Clear pause** are buttons now. They needed the command line.
- **STOP** during a start says **Stopping** until the start has ended, and every further press sends it again.
- If you close GRANDE while something starts, it asks first and waits for the start, so that nothing begins without a window.
- Play money has one name, **Play money**, on **Home**, in **Practice** and in its windows. It was also called Demo and Paper.
- **Compare rules** tests every rule that can read the prices, also the new ones.
- Limits that were saved with a rule that cannot trade at night no longer keep the night off for the next rule.

**On the phone**

- The sign-in through a PC, a session and real orders have worked on a real phone. The orders were placed with version 0.30.2.
- The lasting notification says the same as the two lines beside **STOP**, and a tap on it opens **Home**.
- Before **Stop and exit** and **Withdraw** the page says what that ends and whether an order stays open at Robinhood.
- When a session has ended and something is still held, the bar says so on every page.
- Before **Stop and exit** and **Withdraw** the page says what that ends and whether an order stays open at Robinhood.
- When a session has ended and something is still held, the bar says so on every page.
- You can look up the orders of earlier days. Each sale shows what it brought after costs.
- The prices of both funds are there as soon as Robinhood is connected.
- In the night market only what cannot wait rings, such as a night order that GRANDE cannot cancel for ten minutes, the loss limit,
  and the end of a session. If only the connection was lost and nothing is left, that end rings at the opening. An order comes
  without a sound.
- If an order that a session left open fills later, the phone says so: **Order filled**.

## 0.30.4 - 2026-12-30

- **Order sent** comes only once Robinhood has the order, and after the close the screen no longer stays on **Checking the last
  order**.
- An order that Robinhood lists late, or a list that cannot be read for a moment, no longer ends the session.
- An order that Robinhood rejects after taking it is not repeated at once either.
- If Robinhood asks for your yes and does not list that request, GRANDE does not buy again. Until you answer, nothing can be sold
  either, and GRANDE says so.
- **Resolve the order** shows the one order at Robinhood that fits. GRANDE manages it once you confirm it with a typed word. A list
  of approvals that cannot be read no longer blocks the account for good.

## 0.30.3 - 2026-12-30

**An order without a clear answer no longer ends the session.** GRANDE looks for it at Robinhood by itself, sends nothing else
meanwhile, and goes on ([how](docs/USER_GUIDE.md#an-order-without-an-answer)). Tested with a stand-in, not yet with Robinhood.

- As Robinhood describes its tools, an order that went through an approval gets a reference of Robinhood's own, also if Robinhood
  approves it by itself. GRANDE took such an answer for a wrong one and stopped. Now it knows the order.
- If an order was left without an answer, approve again. **Resolve the order** is only for what GRANDE cannot tell.
- If Robinhood asks you to approve each order, GRANDE says so before you start and waits while an order needs your yes. For GRANDE
  to trade alone, turn **Trade approvals** off: Robinhood app, your agent, **Safety Controls**.
- An order that Robinhood does not take is not repeated at once. After three in a row GRANDE tells you why.
- A purchase that Robinhood lists in the middle of its fill, without its fee, or with times a moment apart no longer ends a session.
- A long order list, which Robinhood sends in several parts, no longer ends a session.

## 0.30.2 - 2026-12-29

- Robinhood refuses its sign-in page on phones. The Android app now sends the link to your PC. Sign in there, bring the address of
  the last page back, and GRANDE runs without the PC ([how](docs/USER_GUIDE.md#on-an-android-phone)). Tested with a stand-in, not
  yet with Robinhood. On the phone **New link** in **Details** replaces **Sign in again**.
- You have 15 minutes to sign in, not five. If you do not want to wait for an open sign-in page on the desktop, press **STOP**.
- A sign-in that you cancel, that Robinhood refuses, or that gets no answer for half a minute is told as such.

## 0.30.1 - 2026-12-29

- If you close Robinhood's sign-in page, choose **Sign in again**. Before, GRANDE waited up to five minutes for the closed page.
- On the desktop, no words of the live setup fade into a bright sky at a large text size.

**On the phone**

- While the app starts for the first time it says **Opening**. On a slow phone it had said **May still trade** and **STOP failed**,
  although nothing of GRANDE runs yet at that moment.
- The first tap on **Done** counts while the keyboard is open.
- An open sign-in page holds up nothing else in the app.
- If Android ends a live session without a word, for example at an update of Android System WebView, **Live session interrupted**
  now comes on every version of Android, as a rule within half an hour. Only you can resume the session.
- Alarms still sound when many old ones wait unread, times follow a change of the time zone, and before the market opens the
  notification no longer says that a check is running.

## 0.30.0 - 2026-12-29

**Review and approve your live setup again after this update, because the trading rules were repaired. Until then GRANDE does not
manage what it holds.**

**What you must do**

- If your rule is now for paper only, choose another. It takes over a fund that is still held.
- Real money can follow Recent move, Breakout, Day's move, Morning move or Cash. Two averages, Three trends, Four votes and
  Strong trends are for paper and comparison only. In a [test on ten years of prices](docs/historical/EIGHT_RULES_2026-12-28.md)
  three of them did worse than a steady holding, and one never bought. The others showed no clear advantage either.
- Breakout, Day's move, Morning move and Four votes decide differently now. Save files of these rules again.

**What you see**

- One picture and a few words. The market day is a sky, GRANDE is the light that crosses it, and the mountain is the price of QQQ
  or your play money. The rest is under **Details**.
- Real money fills the screen. Play money is a print with a margin of paper.
- **STOP** is the red seal at the bottom right. Nothing else is red. With nothing to stop it says **Nothing was running**.
- STOP is saved on the device after half a second even if GRANDE hangs. Before, that took eight seconds, and an order could still
  go out in between.
- What GRANDE holds is named on the first screen, also after STOP or a crash. After five minutes in which it cannot be sold, the
  screen says **Cannot sell**.
- An order without an answer is shown after one minute.
- **Trades** follows a session that is running. Shares of one symbol in two accounts are added up.
- The approval says when it **buys nothing before it ends**. What you can lose always stands above the word to type.
- Absurd limits are refused at their field. On the desktop **Save** writes one setup file instead of a copy each time.

**What was repaired in the rules**

- In 0.29.0 a rule that reads bars forgot its signal 30 seconds after each bar. It bought and sold late or not at all, and with
  a long **Check every** a holding could be sold as if prices were missing. The signal now holds until the next bar, but no
  longer than one and a half bars after the last good price, and a rule needs two checks in each bar. It treats quotes that stay
  too wide like missing ones.
- In 0.29.0 Recent move collected prices anew after 15 minutes of wide quotes. It now keeps the last good price.

**The phone**

- No live session starts while **Alerts** only vibrate. Silent ones already prevented it.
- **Today** says what the rule waits for, and within how many minutes a fund will be sold because prices are missing.
- New alarms: **Cannot sell**, and **No QQQ prices** or **QQQ quote too wide** while something is held.

**Paper and past prices**

- The demo of the ETF rules uses random prices. In 0.29.0 they were a smooth wave on which trend rules had to win.
- Since 0.29.0 `research sandbox run` gives other results, because rules start again every trading day, as they do live.
- A paper run shows this PC's time, a demo New York time. The chart always showed Pacific time.

**What is gone**

- The `config` commands and `config.json`: only one saved setting did anything. Allow each download of past prices with
  `--allow-market-data`. An old settings file stays where it is and is not read.
- `data runtime-trace` with its exact replay, and `research qualification-check`. Nothing recorded for them any more.

## 0.29.0 - 2026-12-27

**You must review and approve a live setup again after this update. Until then GRANDE does not manage what it holds.**

- Reuse one versioned QQQ signal profile in historical replay, ETF paper sessions and broker
  setup. Eight active rules and cash share a catalog. Single-stock earnings and the original
  stocks + crypto paper mode remain separate.
- Compare all rules or a saved profile against cash. Reports include passive references,
  after-cost screens and the exact profiles. Run one trial at a time with bounded signal state.
- Choose a rule on desktop or Android. Open **Edit** for parameters on desktop, or **Settings**
  on Android. Select a comparison row and press **Paper** to prepare a synthetic demo. Save a
  profile from the desktop comparison, editor or paper journal. Hover over amounts for full precision.
- Version 1 broker setups retain rolling QQQ momentum. Updated approvals bind the complete
  profile. Review and approve the new terms before real-money use. Research never starts trading.
- Added [CLI profile, paper and replay commands](docs/CONFIGURATION_CLI.md#etf-profiles)
  and isolated tests for signal agreement, outages, stale approvals and restarts.

## 0.28.0 - 2026-12-27

**Android**

- GRANDE Alpha now also runs on an Android phone: paper trading, live sessions with TQQQ and SQQQ, the last paper run and
  the trade history, with the same ETF rule, limits and approval as on the PC. You build the app from this source. It was
  tested in an emulator with a stand-in broker, not on a real phone and not with Robinhood. Read
  [what differs](docs/USER_GUIDE.md#on-an-android-phone) before you use it.
- A notification shows a running session and has its own **STOP**. Others call you when an order was sent, when the loss stop
  is reached, and when a session ends, stalls or is held back. No live session starts while the app's notifications are off,
  its alerts are silent or Android's battery setting for GRANDE is Restricted.

**Windows**

- The chart of a paper run is blue. It was green, also when the run had lost money.
- The paper journal opens again after GRANDE was cut off in the middle of a save. Until the next run it called itself unreadable.
- The packaged build also contains the command line, as `grande-alpha-cli.exe`, and the licence texts of everything in it.
  It leaves out Qt parts that GRANDE never uses.
- The guides name the command that lets PowerShell run the scripts. Without it, a new Windows PC refused the first step.

**Live trading**

- A session continued with `session resume` waits while Robinhood cannot be reached, until **STOP** or the end of its
  approved time. Before, the first failed connection ended the saved session, which then needed a new review and approval.
- Every sale of a whole holding now records its reason, also when the move it was bought for has turned around.
- A session that has ended because the disk is full is shown as ended. The desk and `session status` still called it running.
- The amber notice that Robinhood cannot be reached counts only market hours of the same day. An outage before the close
  could show it again at the next opening.
- Without internet, Connect says that Robinhood cannot be reached instead of asking for a new sign-in. It also says when no
  browser could be opened for the sign-in. A wrong account number is named as such in the review.

## 0.27.0 - 2026-12-27

**You must review and approve a live setup again after this update, because the trading rule changed.**

**Live trading**

- The ETF rule no longer buys and sells at the same threshold. It still buys at a two-hour move of 0.3 % in QQQ,
  but keeps the fund until the move has turned around. On ten years of prices, checked every minute, a cash account
  sends about five orders a day instead of nine. The rule still shows
  [no clear advantage](docs/historical/RULE_GAP_2026-12-27.md), and the account swings more because the fund is
  held longer.
- The same for stocks: a stock is bought when it stands 0.2 % above its price after the report, and now sold only when
  that rise is gone. In [the test on seven years of reports](docs/historical/STOCK_RESEARCH_2026-12-26.md) this changed
  nothing that can be told from chance.
- The size of a purchase no longer follows each small move of a price. What GRANDE holds keeps its place, and another stock
  or fund is bought only with what the limits leave. Before, a holding could be cut for a stock that was not bought yet,
  and bought back when that one faded. A stock is bought only below 80 % of "Maximum daily volatility" and sold above all
  of it. In simulations of a cash account with three reported stocks and checks every five seconds, days with 9 to 17
  orders became days with 2 to 10.
- A holding that rose a little past its limit no longer blocks the purchase of something else, which is made smaller instead.
- An approval now also belongs to the trading rule. When an update changes the rule, GRANDE asks again.
- Review refuses a setup whose time window has ended. Before, only Start did, after the approval was typed.
  `session run` withdraws an earlier approval with the new one, as the desktop does; `session revoke` is not needed.
- Just before an order, GRANDE checks the newest quote against the spread limit, and measures the cost of the
  order with that quote. It used one that could be some seconds older.
- An outage at Robinhood while the sign-in is renewed no longer ends the session.
- The message after a refused order says so, and that the next start checks whether the order exists. When the
  outcome of an order is unknown, the message names the order.
- `session resolve-order` can clear an order again when other orders of the same symbol were filled on that day:
  one day later, the holdings decide.
- An amount that is exactly at the daily limit or the loss stop counts as reaching it, without rounding errors.

**Single stocks**

- `data earnings add-report` enters an earnings report with the symbol and the time of the announcement. GRANDE
  finds the saved estimate, result and prices itself. It replaces `record-fact`, `normalize`, `verify-event` and
  `import-event`, which needed a file that no guide explained. It uses the last estimate before the report, and
  a result that Alpha Vantage has corrected counts from the time of the correction. The guide names the condition that
  few reports meet: the result must beat the estimate by 1 % of the share price.

**Desktop**

- The activity log names each order, also one that is still unanswered when you press **STOP**. **Session details** shows
  the last order and what GRANDE holds.
- The desk shows an amber notice when Robinhood cannot be reached for more than five minutes. It stayed green.
- **Session details** says when GRANDE is still collecting the first 30 minutes of prices.
- The start after an ordinary **Stop and exit** no longer looks like a failure, and closing an idle window no
  longer raises an alarm. While no session runs, the desk and `session status` name an order that is unresolved and
  what GRANDE still holds, also after a restart.
- **Start paper** is not offered during a live session, where it could not start.
- While a live session runs, the desk shows its last check, its holdings and its last order. It showed empty paper figures.
- **STOP** and Ctrl+Shift+S work while the activity details, the strategy comparison, a download of prices or another
  window of GRANDE is open. Some of these windows blocked them. The setup form and the approval still do.
- The review and the approval window use the names of the setup form and readable times. They showed raw names such as
  `daily notional usd`.
- Plainer words throughout: a "candidate" is now a setup, the "local permit" your approval. The command line and the
  files keep their names.
- Smaller faults: the Refresh button no longer flickers, the money axis no longer mixes $1,000 with $1,000.50, options
  that cannot be used look so, and headings and labels stand level with their columns and fields.
- On Windows, **Stop and exit** and `session shutdown` without a running worker no longer wait 8 to 10 seconds.
  `session shutdown` says that it is not running.

**Paper and research**

- The chart of virtual equity covers the whole paper session. It showed only the last minutes. Its axes show exact
  dollars and times, with the day when it covers more than one.
- Paper looks at another symbol at once when a place becomes free.
- The paper setup says that paper uses test rules of its own, so its results say nothing about a live session.
- A price replay sold at the maximum holding time one bar too late. Results of rules that often sell on time
  change: one loss on hourly prices was understated by 6.5 points. No rule that failed passes now.
- A price replay decides at the end of a bar, as the replay of recorded quotes does. It used the start for the time
  limits of an entry, so long bars entered a bar too late. The replay of quotes left one bar too late at the daily loss stop.
- Yearly figures use the true number of bars in a day, also when the last one is shorter.
- The daily research commands accept hourly price files.
- A replay of recorded quotes counts partial sales of one position as one trade. In a replay with partly filled orders
  in whole shares, the last share can be sold.
- The forward record of the mixed portfolio refuses a frame from outside market hours, which made its report fail.
- A paper entry of exactly 40 % of the starting cash can buy.
- The comparison with random entries uses the size of the strategy's own orders.
- Missing bars at the start or end of a day count as missing.
- A replay with extended hours ends at 17:00 New York time on days with an early close. It kept its position open.
- The offline research demo follows the exchange's calendar. It traded on holidays and after an early close.
- The paper demo uses random prices and runs for a minute. It used one fixed path, on which every trade lost.
- **Trade history** leaves out older results of a symbol when a later sale proves that shares are missing from the
  files. Those results could be wrong.
- **Session details** no longer shows too little idle cash for a setup with only TQQQ and SQQQ, or only stocks.

**Other**

- The guides say that connecting lets GRANDE read data of all your Robinhood accounts.
- `config plans` and the announcement of a paid "Pro" plan are gone. The app is free.

## 0.26.1 - 2026-12-26

- The setup form says that the list of allowed symbols is what turns the two live rules on, and that neither
  showed a clear advantage on past prices. As before, the list is empty in a new setup.
- The form no longer saves a setup whose only symbol is QQQ. GRANDE only watches QQQ, so such a session could
  never buy anything.

## 0.26.0 - 2026-12-26

- **Session details** says how much of the account's cash was, at the last check, more than the setup's
  limits let GRANDE use at one time, and what it would earn in SGOV. Robinhood pays nothing on idle cash
  without Gold. GRANDE does not buy the fund itself. The amount also appears in `session status`.
- When the exposure limit or a daily limit blocks a purchase anyway, **Session details** no longer adds the
  hint about missing free cash.
- A new review removes the last check of the earlier setup from **Session details**.

## 0.25.1 - 2026-12-26

- The review before a live approval now covers the rule for single stocks too: GRANDE buys a stock only
  after you enter its earnings report, and a test on seven years of reports showed no clear advantage. The
  guide says when GRANDE buys and sells a stock.
- A [dated test of 15 stock rules](docs/historical/STOCK_RESEARCH_2026-12-26.md), the live earnings rule
  among them, found none that is good enough to risk money on.

## 0.25.0 - 2026-12-26

**Trade history**

- **Compare with QQQ** shows what the money of each closed trade would have made in that index fund over
  the same days, and the difference. It uses saved daily prices and asks before downloading any. In the
  command line, `records trades --prices` compares with a price file that you name.
- **GRANDE's trades** shows the results of GRANDE's own live orders, which no window showed before, and
  what trading them cost. GRANDE now keeps the bid and ask of each order for this. In the command
  line it is `records trades` without a file.

**Idle money**

- You may keep idle money in SGOV or BIL, funds of short-term Treasury bills, in GRANDE's account. It
  counts in the account value, and GRANDE never trades it. Any such holding ended the session before.
- If an open order of your own ends the session, the message names it. If a purchase is blocked for too
  little free cash, Session details say what cannot be used.

**Evidence**

- The review before a live approval says what ten years of prices showed about the TQQQ/SQQQ rule: no
  clear advantage over a steady holding of the same average size.
- A [dated search for a better rule](docs/historical/PROFIT_RESEARCH_2026-12-26.md) tested 20 rules. None
  is good enough to risk money on.

## 0.24.9 - 2026-12-26

**Research results**

- A price CSV that repeats a symbol and time with different values is refused. The order of the rows
  decided the result, and a loss could turn into a gain.
- The Deflated Sharpe gate of `research evidence run` compares a strategy with everything tried on the
  same data. It used only settings close to the current one, so it could pass when it should fail.
- The sandbox replay no longer trades fractions of a cent and counts them as trades. The number of
  trades and the win rate can differ slightly from older reports. The return differs only if the replay
  also simulates rejected or partly filled orders.
- Evidence receipts, sandbox runs and `records runs` name the strategy.
- A refused evidence run says which dates are used up and which data would be accepted.

**Trading**

- An order that Robinhood accepted but never lists no longer blocks the account for good. From one day
  after it was sent, `session resolve-order` can record it as absent.
- A purchase that is blocked by its own quote, by Robinhood or by its share of the account gives way to
  the next one. One halted stock could hold back every later purchase.
- If Robinhood's review refuses an order that is due, the window turns amber, with one message a day. It
  looked like a healthy session.
- An empty warning field in an order review no longer counts as a warning.
- Session details name a quote that is too wide to buy on, and say that a cancelled order is sent again
  while it is still due.

**Paper trading and optional AI**

- If local AI cannot run, the desk says so and why. It kept showing the model as active.
- Crypto gets AI comments while the stock market is open, and requests with news fit the size limit.
- AI chat sends a long question in full instead of its first 800 characters.
- After a lost connection the window says that the paper session has ended. It promised to resume it.

**Desktop**

- If the data folder or the log cannot be written, a message says so. The app did not open at all.
- The main window fits a 1366x768 screen at 125 % and 150 % scaling.

## 0.24.8 - 2026-12-26

**When GRANDE sells**

- One unusually wide quote no longer sells a holding, which GRANDE then bought back. A quote wider
  than the approved limit still bars buying. A turned signal, a failed thesis, a stock that became too
  volatile and the holding period still sell. Until the quote narrows, the last good price decides, as
  far as the current bid and ask allow it, so a sale can come later than before. Wide quotes no longer
  enter the trend and volatility figures.
- If only one of TQQQ and SQQQ is approved, a move toward the other one sells the holding. It ended
  the session and left the holding unmanaged. A session with stocks only ended the same way.
- A session that still holds a symbol missing from its setup names that symbol and the remedy.

**Unusual replies from Robinhood**

- A refusal, a warning, a missing permission or an unusable quote in the review of one order bars only
  that order. It ended the session, so another holding that was due for sale was never sold. If the
  review itself is gone or the sign-in has ended, the session still ends.
- The first check after connecting may take two minutes instead of 30 seconds. With a very long order
  history and slow replies it never finished, and nothing was ever sold.
- "Internal server error", "Rate limit exceeded" and similar replies to a read or an order review are
  retried, like any other outage. A placement or cancellation is still never repeated.
- An old order with an empty field that GRANDE does not use no longer ends every session at its first
  check.
- For 30 seconds after a fill, buys and partial sales wait, because the account total may not include
  the fill yet. A full exit does not wait. With one order a minute, the setup
  form's starting value, this delays nothing unless an order takes longer than 30 seconds to fill.
- For up to 30 seconds after an order, GRANDE waits if Robinhood's order list lacks it or still shows
  an older state of it. Both ended the session.
- An execution that Robinhood lists only after it ended the order is recorded if it explains the
  holding. Every later session ended until you traded the difference yourself.
- A filled order is recorded even if the replies leave out GRANDE's own reference.
- Session details name the order that a session waits for, and say that it may need approval in the
  Robinhood app.

**Computer and files**

- If the computer sleeps while GRANDE reads the account, the session goes on after waking. The
  interrupted check sends nothing. It ended the session and left the holding unmanaged.
- After a computer clock that ran fast is corrected, an approval stays valid and can be revoked. The
  session ended, and GRANDE could be neither started nor revoked until the time of approval had passed.
  A start time set on the fast clock still applies: nothing is bought or sold before it, unless you
  approve a new setup.
- A program that briefly locks the approval file, such as a virus scanner, no longer ends the session.
- The live quote history keeps seven days. It was never cleared and could grow by 400 MB a year.
- Paper journal, Trade history and Compare strategies open no larger than the screen.
- The user guide covers stock splits, reinvested dividends and quotes that stay too wide.

**Setup**

- The session editor refuses a rebalance band larger than any position the other limits allow; such
  a session never bought anything and did not say why.
- Paper trading with broker quotes refuses more than 40 % of the starting cash per entry; it started
  and then never bought.

## 0.24.7 - 2026-12-26

**Desktop**

- Session details say why no order was placed. After a daily loss stop with manual recovery, they name
  the `session recovery-ack` command; until now nothing said that buying stays off.
- A live session that ends by itself, for example because its time window is over, is shown in amber
  with the reason, and says that holdings are no longer managed. A window hidden in the tray sends a
  notification.
- **Connect Robinhood** says that a sign-in page may be waiting in the browser.
- The approved limits stay visible while a session runs. A refused second review no longer leaves the
  old limits on screen as if they were ready to approve.
- Windows open no larger than the screen, so the buttons at the bottom stay reachable on a laptop.
- Tab leaves tables, the selected control is visible, and pale texts and green buttons have more
  contrast. Enter no longer triggers **Approve and start**.

**Commands and guides**

- The evidence report no longer recommends downloading data that can never pass its own check. It
  names the import and audit steps that can.
- Guides and messages use `.\grande.ps1 cli`, because the installed programs are normally not on PATH.
- `config glossary` no longer explains screens that do not exist, and long number lists are gone from
  `--help`.
- Removed code and database tables that nothing used. Existing databases are not changed.

## 0.24.6 - 2026-12-26

**Live sessions**

- A long order history no longer stops trading. Every check read the account's whole history twice.
  Once that took longer than quotes stay fresh, no order was sent, including a sale that was due, and
  the status only said that it was waiting for newer market data.
- After an update, the desktop and command line say when an older background worker is still running
  and do not connect, review or start through it. It used to trade on with its old code unnoticed.
- The desktop can approve a second session. An approval for other dates or limits blocked it, and only
  the command line could withdraw that approval. The dialog now says that approving withdraws the
  earlier approval. In the command line, the refusal names `session revoke`.

**Storage and old data**

- Research checks without a proposal are no longer saved. Broker-quote paper trading wrote about
  500 MB a day into the database that also holds live orders. Existing records stay.
- An empty order file left by version 0.17 no longer blocks live sessions. If it holds orders, the
  message names the file and the command that imports them.
- An approval file from version 0.17 is kept as a backup and no longer blocks a new approval.

## 0.24.5 - 2026-12-26

**Live sessions**

- Withdrawing the spare cash while GRANDE holds a position no longer ends every session before a due
  sale is sent. An account without money, or a broker reply without the account total, now waits
  instead of ending the session, and sells nothing.
- Buying and selling the same symbol within 30 seconds no longer ends the session when the broker's
  list of holdings is a few seconds late.
- A loss stop on a second day renews a recovery pause that is still running. With a delay longer
  than a day, buying used to resume too early. With manual recovery, the acknowledgement was undone.
- The user guide says that the daily loss stop counts from the day's best result, so it can act on a
  day that is still ahead.

**Connections and files**

- An older sign-in tab, its icon or another web page can no longer end a Robinhood sign-in or choose
  the error text shown for it.
- The research MCP no longer tells the AI client to cite news sources that it never sends.
- Text from a file, such as a repeated field name, is no longer shown as HTML in hover tips.

## 0.24.4 - 2026-12-26

- Review and start refuse a Robinhood account that is inactive or not a cash account, and say why.
  Before, setup and approval succeeded and then every order was blocked, including sales. The user
  guide and README now state this requirement.
- A [dated check on real prices](docs/historical/LIVE_RULE_REPLAY_2026-12-26.md) records that neither
  the live ETF rule nor the research rules showed an advantage. No trading rule changed.
- `verify` no longer fails when a busy computer is slow to start reopening a connection.

## 0.24.3 - 2026-12-25

**Live sessions**

- A computer clock running up to two seconds slow no longer hides current quotes. Half a second was
  enough to stop a holding from being sold and to hide its loss from the daily loss stop. The
  session monitor now says when the clock is too slow to use any quote.
- Time asleep no longer counts as time without market data, so waking the computer cannot sell a
  holding for that reason. As after a restart, price history is collected again first.
- A slow or silent earnings provider no longer delays trading, including a sale that is due, by
  minutes. Each check spends a few seconds on earnings and continues with the next one.
- An unusable quote is no longer reported as a daily loss stop.

**Files on Windows**

- Saving into a folder that refuses new files fails at once with a message. It used to hang, and
  could freeze the session worker when writing a permit.
- A new trading candidate can be saved on drives formatted as exFAT or FAT32.
- Ctrl+C stops `session connect`, `review` and `run` at once instead of after up to five minutes.

**Research**

- Evidence Lab checks the warm-up length before it uses up the one-time holdout dates.
- Daily CSV bars not stamped during the regular session are refused. They replayed wrongly without
  a warning.
- Daily replay exposure no longer counts sessions in which a position was only sold at the open, and
  a file downloaded just after the close is replaced once that session's bar is final.
- The optional Bluesky search asks for each symbol separately, because Bitcoin posts crowded out
  the funds.

**Slow computers**

- Opening the paper journal no longer ends a running paper session with a false disk space error,
  and a slow disk no longer switches off the research MCP connection.
- The app waits up to 30 seconds for its background worker to start, instead of 10 or 12.

**Desktop and verification**

- The decision cadence accepts both 2.5 and 2,5. Depending on the computer's language, one of them
  used to become 25 seconds.
- The chat box keeps the keyboard focus after a reply.
- `verify` works when the Windows user name contains an accented letter.
- `verify` no longer fails at random on a slower computer. One sign-in check allowed 0.3 seconds for
  work that needs almost that long on a fast one.

## 0.24.2 - 2026-12-25

**Live sessions**

- A holding's quote that is too old or too wide to trade on no longer counts as a loss. One such
  quote could trip the daily loss stop. Buying still waits until every holding has a usable quote.
- A session continues after the computer slept between checks, unless something else took over the
  account. Correcting a fast computer clock no longer ends a session either.
- When a session ends by itself during a check, the status says so instead of showing a plain Stopped.
  If local records cannot be written, for example on a full disk, the status says that the session
  ended and saves it as soon as it can.
- If the account's holdings differ from GRANDE's records, the error names the symbol and both
  quantities. The user guide explains why GRANDE needs an account of its own.

**Trade history**

- A break-even sale of a fractional position no longer stops the whole report.
- The order in which overlapping files are chosen no longer changes the results, and one export
  covering a disputed period now settles it.
- A free share or a transfer out no longer hides earlier sales whose cost is known.
- A spin-off is listed as a problem, because the parent's cost is not reduced.

**Research**

- The optional Bluesky search returns posts. It never found any before.
- Replays refuse a CSV whose bars do not match `--interval`, which gave inflated Sharpe and Sortino
  ratios, and print their warnings. Daily replays report exposure and include the newest session.
- Evidence Lab refuses daily bars before it uses up the one-time holdout dates, and an early close
  no longer stops an hourly run.
- A refused Yahoo download explains itself in plain words everywhere.

**Desktop and command line**

- Running a research command before first opening the app no longer disables Start virtual paper and Connect.
- Scrolling a setup page no longer changes settings under the pointer.
- Enter sends a chat message instead of clearing the conversation.
- Setup shows failures in its own window, and the paper journal uses the same demo time as the chart.
- Redirected output on Windows no longer fails on characters outside its code page.

## 0.24.1 - 2026-12-24

- Trade history understands Robinhood's `BCXL` rows, which cancel a buy, usually to add it again at a
  corrected price. One such row used to keep every sale of that symbol out of the results. A
  cancellation that matches no buy in the files still does, and is listed.

## 0.24.0 - 2026-12-23

**After updating**

- Delete `worker.log` files from earlier versions. They can contain your Alpha Vantage key in
  plain text; consider replacing the key.
- Sign in to Robinhood once more so later sign-ins can be refreshed automatically.
- Produce evidence again if you rely on it. The evidence policy is now version 17, and saved
  Sortino and daily profit-and-loss figures are not comparable with new ones.

**Added**

- Research → Trade history and `records trades`: realized results from your own Robinhood
  account-activity CSV exports, by symbol, month, year or holding time. Sales are matched
  first-in, first-out with splits applied. Sales whose cost the files do not prove are listed
  with a reason and kept out of every total. No broker is contacted. This is not a tax record.
- `research daily download`, `state` and `compare`: a daily QQQ/TQQQ trend study that tests a few
  fixed rules against cash, buy-and-hold and same-size holdings after costs.
  Results always recommend cash and never enable trading. Downloads use Yahoo's unsupported endpoint
  and need two flags each time; your own price CSV also works.
- `research decisions`: log a long or avoid view when you make it and score it later, after costs,
  against cash and a benchmark. Entries cannot be edited or backdated.
- `session resume`: continue a live session after a crash or restart, with a typed confirmation.
  `session connect`, `review` and `run` no longer continue one by themselves.
- `session resolve-order`: list orders with an unknown outcome and record one the broker never
  received, after a typed phrase and a fresh check of broker orders and holdings.
- `broker forget`: remove the stored Robinhood sign-in from this computer.

**Live sessions**

- An order can no longer be sent after it timed out, was cancelled or was stopped, and never waits
  for a browser sign-in. An interrupted placement closes the broker connection and stays marked as
  unknown; connect again to continue. Browser sign-in happens only while connecting.
- Missing market data no longer sells holdings straight away. They are kept and nothing new is
  opened; after 45 minutes of regular-session time without data, or 90 while price history is being
  rebuilt, the holding is sold once a fresh quote allows it. Closed hours do not count.
- One unusable quote no longer ends a session, and a holding that cannot be sold no longer blocks
  the exit of another. Nothing is bought while a due exit is blocked.
- The decision cadence (`--poll-seconds`) is limited to 360 seconds, because price history needs six
  samples in 30 minutes.
- The engine waits for its own open order, for positions that trail a fill, and for temporary
  broker read failures, and shows what it is waiting for. Unknown or foreign orders still stop trading.
- Fixed sessions ending when a quote updated during its own request, when an earnings refresh aged
  the quotes, or when a price move pushed a planned order just over an allocation cap.
- Fixed full exits leaving a small remainder that could block the opposite ETF, and unsent tickets
  blocking the account after a restart.
- Expired Robinhood sign-ins are refreshed when the provider allows it. Slow broker reads are
  retried; a slow order placement never is.
- A broker read or order review that gets no answer, or a dropped or expired connection, no longer
  ends a session: GRANDE reconnects without a browser sign-in and asks again. It never does so after
  Stop or a disconnect, never resends an order, and stops if Robinhood's tools have changed.
- Every due exit gets its turn: slow checks, the order rate limit or an order the broker keeps
  rejecting can no longer hold up another exit indefinitely.
- Only failures known to be safe are repeated. The wording of an error can no longer cause a
  cancellation or placement to be sent again.
- Two GRANDE programs no longer collide when they refresh the Robinhood sign-in at the same moment,
  and a sign-in you removed with `broker forget` is never saved again.
- Start and resume refuse a decision interval above 360 seconds saved by an earlier version and ask
  for a new review.
- An order that carries GRANDE's exact reference is reconciled even when this computer's clock is
  ahead of the broker's; a warning asks you to correct the clock.
- Connect reports at once when another program uses the sign-in port, and stopping the worker no
  longer waits for an unfinished sign-in.
- Worker errors explain what to fix. A session can be approved again after Revoke.
- The worker can start again after being killed on Linux and macOS.

**Paper, research and data**

- Fixed paper trading on slow quotes: a repeated quote no longer cancels a pending virtual order,
  and a pending exit waits up to 10 minutes for a usable quote.
- Fixed daily replay, which could not trade with the default order settings, and daily profit and
  loss, which did not add up to the replay total. A lasting signal now enters every session.
- Corrected the overstated Sortino ratio.
- Kept the Alpha Vantage key out of error messages and logs. Earnings refresh waits an hour after a
  failed request and takes symbols in turn.
- CSV replay rejects timestamps without a UTC offset instead of assuming the local time zone.
- Alpaca history uses split-adjusted prices; saved files keep their raw prices. Yahoo history saved
  during a session is downloaded again after the close.
- JSON inputs accept files written by Windows PowerShell's `>`.
- Bluesky search uses a host that allows public search.

**Desktop, commands and documentation**

- The unverified-broker exit warning stays until you close it. Opening the app twice says it is
  already open. Old error banners clear, and cancelled comparisons say so.
- The error banner and the desk's status line use a warning colour when something is wrong. Long
  activity messages can be read in full, setup checkboxes no longer sit on a grey strip, scrollbar
  tracks have no dotted pattern on Windows, and the light or dark choice is remembered again.
- The paper journal shows full prices and realized P/L.
- Records commands work before anything has been recorded. `config show` reports a missing `--path`
  and no longer lists two broker settings that never did anything; existing files still load.
- Exports and reports are saved whole or not at all.
- `grande.ps1 build -PythonExecutable <path>` reaches the builder, and build, release and install
  refuse options they do not know.
- `grande.ps1 doctor -Full` and `-Broker` run the checks they name.
- `--source remote` and `full-daily` work again with their two explicit options.
- Shorter README with current screenshots. The user guide follows the order in which the app is used,
  and the privacy, security, support and contributor documents match what the software does.
- Removed the unused crypto order route, the unused stores of the retired ETF route, unused research
  and desktop code, the retired interface audit with its screenshots, and duplicate icons. Existing
  databases, settings, approvals and evidence keep working.
- The local checker gained scenarios for the live engine, broker transport, worker control, research
  accuracy, trade history, daily research and the decision log. The scenarios are organised by topic
  in `tools/acceptance/`; `python tools/verify.py` runs them as before. No pytest or CI was added.

## 0.23.0 - 2026-11-03

- Added Alpaca's delayed consolidated history for QQQ/TQQQ/SQQQ at 1-minute or 5-minute
  resolution. Downloads cover completed regular sessions, paginate sequentially, cap the
  date range and response sizes, and retain saved history when a request fails.
- Added Download history beside Compare, with masked API keys, optional system-credential
  storage, explicit per-download network permission, and cancellation on close.
- History caches now stream to an atomic replacement instead of duplicating the entire
  dataset during serialization. Cached history is reused without a network or key request.
- Added `--source alpaca --allow-market-data` for exploratory CLI research. Existing Yahoo
  and CSV paths remain available; downloaded bars do not grant live authority or data rights.
- Added one history acceptance scenario to the existing local checker; no pytest or CI added.

## 0.22.0 - 2026-10-19

- Let quote-only paper start after Connect when one eligible account is available, without
  creating a live review or approval. Reject ambiguous accounts and retain Stop/start fencing.
- Removed raw provider errors from research status and restored actionable storage-failure
  messages when concurrent paper workers fail together. A rejected paper Start no longer
  changes the active session's account or AI settings, including simultaneous Starts. Paper
  errors and disconnections stay visible instead of appearing successfully saved.
- Preselect saved intraday history without loading or running it, simplify comparison and saved-paper
  status, and remove the numeric epoch multiplier from the chart's clock axis. Unavailable
  cache files no longer prevent manual history selection.
- Added an optional source-child recovery check that reuses the packaged lifecycle scenario,
  keeping source and frozen-executable evidence separate when Windows blocks unsigned builds.

- Made manual release packaging reuse its audited, pinned desktop environment. The runtime
  dependency report now includes desktop packages, and archiving stops if the source changes
  during the build.

- Replaced eleven separate validator suites with seven local acceptance scenarios in one script;
  removed both GitHub Actions workflows. Local verification no longer rebuilds distribution archives.
  Windows builds now exercise the actual packaged paper worker, saved journal/CSV, Stop, restart and
  paper-only exit. Manual release packaging builds its own fresh wheel.

- Fixed paper-only shutdown showing a broker-verification warning despite having no reviewed
  broker scope or transport. Uncertain stops, reviewed accounts, unreadable execution records,
  open orders and holdings still warn; paper-only exit never claims a verified or flat account.
- Separated actual activity time from the fixed demo clock, labeled synthetic chart/journal
  timestamps, formatted paper amounts consistently, and distinguished broker monitoring from paper status.

- Added a read-only desktop paper journal with session selection, complete fill pagination and
  atomic CSV export of the displayed page. It needs no worker, broker or AI connection and
  preserves virtual-data limitations, exact decimals and existing database files.
- Consolidated candidate limits into one editor with a read-only saved summary. Cancelling keeps
  the loaded setup; saving a copy clears its review. Enter no longer replaces edits with examples.
- Kept records inspection from creating or migrating databases, made sandbox settings saves
  atomic, and rejected duplicate main-settings fields before reads, saves or explicit upgrades.

- Fenced delayed paper startup and terminal worker cleanup against Stop and newer sessions;
  failed broker teardown keeps ownership until cleanup can be retried. Shutdown cancels and
  bounds pending Connect cleanup, and rejects late connection success.
- Rejected malformed/nonfinite research settings before replay, kept unsaved CLI replays out
  of the records database, and preserved disposable saved-run round trips.
- Fixed narrow setup status overflow and disabled the demo-only repeat option for broker quotes.

- Fixed Connect rejecting valid no-parameter and nullable parameter schemas from Robinhood's
  current MCP catalog. Restored immutable account, portfolio, position, tradability and equity
  order records whose missing constructors also broke account decoding and inherited tickets.
- Kept safe capability failures visible through local control without exposing arbitrary
  provider exceptions. Activity updates are painted once; click or activate either row cell
  to read and copy a stable full-message snapshot in a separate dialog.

- Added a fixed five-rule strategy comparison in the desktop and CLI, development-only
  selection, a chronological final block, frozen signal rules under cost stress, explicit
  cash fallback, dataset identities and source/coverage limitations. It grants no trading authority.
- Added an experimental cost-aware multi-horizon trend rule using log returns and observed
  volatility. Kept existing capped volatility/risk sizing; no model or parameter search is required.
- Corrected generic replay phase ordering so a later close cannot change an earlier opening
  fill; latched cash exits so latency cannot postpone them indefinitely; applied loss-streak
  admission between rotation legs; and counted partial exits only after a full round trip.
  Calendar-close liquidation attempts respect fill constraints; truncated recordings retain
  their remaining holdings. Evidence policy version 16 invalidates earlier strategy fingerprints.

- Added first-use broker session creation/editing with visible example settings, saved drafts,
  full candidate validation before Review, and source-file preservation. Preparation remains
  local and grants no approval or order authority.
- Kept Ollama optional and off by default. Chat and analyst requests now share installed-local
  model checks, conservative RAM admission, bounded context/output, and a cross-process request
  lock. Cloud-routed and embedding-only models are rejected; no model is downloaded or loaded
  on desktop/chat startup.
- Removed the execution-policy bypass from source shortcuts and added packaged shortcut
  installation without changing shared Python packages.
- Isolated native dependency lookup during Windows packaging after an unrelated Poppler ICU
  DLL broke Qt startup. Builds now exercise the frozen desktop and setup with disposable data
  before reporting success. Retired shortcuts are backed up before removal.
- Kept Windows packaging compatible with PowerShell 5.1 by reading its declared tool dependencies
  from a Python file, avoiding native argument rewriting of embedded quotes.
- Restored Antonio's visual Agent desk, six bot cards, paper chart, compact activity, and local
  read-only chat around the shared worker. Moved setup/status details into dialogs, kept Stop
  visible while scrolling, and restored pyqtgraph only in the optional desktop dependency set.
- Bounded desktop research status to paper metrics, recent chart marks and handoffs. Offline
  views stop animation and mark cached data; chat has no settings or order authority.
- Made desktop Connect/demo startup skip live recovery and refuse saved running intent under
  the process lock. Protected paper Stop and research changes from stale status probes.
- Restored frozen dataclass constructors for Quote/Bar/Signal lost during domain extraction;
  the synthetic demo now completes with actual virtual fills. Added Agent desk acceptance to
  verification, CI and isolated packaging.
- Made desktop and CLI worker recovery distinguish unreachable activity, recorded local stop
  fences, and broker state. Added status retry, stale-observation labels, and safe disconnected
  close/exit; fallback Stop refuses missing or incompatible control records.
- Prevented stale cross-process Start and concurrent Start during Stop/shutdown cleanup from
  restoring running intent. Added a focused offline worker-recovery acceptance validator to
  development verification and CI, using disposable data and no broker connection.
- Isolated Windows packaging from shared Python packages and unrelated plugins. Builds run
  worker acceptance in the temporary environment, record resolved versions, and fail on
  vulnerable packaged dependencies; short temporary paths avoid changing Windows path settings.
- Required the current cryptography patch line for source/runtime installs after the packaged
  audit identified an older vulnerable dependency. Shared Python installations are left intact.

- Separated historical research records from data transformations and centralized the exchange
  timezone and exact-quote validator contract to avoid drift between persistence, research,
  execution, and strategy code.
- Kept the local notification inbox command with the other records commands and removed its
  unused terminal-delivery helper. Documented how to read and acknowledge inbox entries.
- Fixed Windows release SBOM versioning by taking the application version from the isolated
  installed wheel when CycloneDX leaves the dynamic project version unset.
- Integrated Antonio's multi-market research runtime, adaptive virtual-paper strategy and durable
  paper journal into the existing single worker. The desktop can start a paper session with
  user-entered virtual amounts; research MCP exposes the same paper-only operations.
- Prevented research and paper quote loops from running alongside a live session. Paper history
  persists locally but never resumes automatically; neither the simulator nor MCP has broker-order
  tools.
- Retained the five-guide documentation structure, shared worker and exact-scope approval.
  The duplicate background supervisor, paid X connector and Codex-specific setup wizard remain retired.
- Removed the old automated regression suite and its runner dependencies. The focused worker
  recovery validator uses only the standard library and existing desktop dependencies.
- Removed the disconnected nine-action research module, its stale plan/glossary claims, redundant
  source-map page, and unreferenced screenshots; dated research records remain intact.
- No installed-Windows acceptance, provider-observed execution, or profitability result is claimed
  for this integration.

## 0.19.0 - 2026-09-24

- Retired the attended ETF and live-shadow order/session routes. The mixed stock/ETF worker is
  the only supported live route; offline replay and existing historical records remain intact.
- Removed the unused broker-writing agent executor, legacy desktop controller and window, and
  their route-specific tests. No local account database or authorization file was deleted.
- Split CLI data, research, records, and broker commands from the parser. Removed superseded
  policy, activation, and direct-permit commands in favor of the shared worker controls.
- Removed the internal flat-settings adapter. New saved risk preferences have no financial
  defaults; live limits still require an explicit reviewed candidate and separate approval.
- Fixed Windows bundling for the `scripts/` package mapping; frozen version and worker
  entrypoints now load from the built artifact.
- Local regression and packaging results are development evidence, not provider-observed
  execution, installed-product acceptance, or a profitability claim.

## 0.18.0 - 2026-09-23

- Reorganized the `scripts/` package by responsibility. The package root now holds only the
  version, entrypoints, and a short map; configuration, data, domain, execution, persistence,
  research, strategy, broker, and desktop code live in focused subpackages.
- Replaced the launched desktop with a responsive local-worker control panel using the same mixed
  execution service as the CLI. Stop and exit can write a durable local fence when the broker or
  control connection is unavailable; neither action claims to cancel orders already sent.
- Added exact-scope, user-started background operation, request-limited earnings collection,
  recoverable execution-store upgrade, and an optional research-only MCP bridge. Fast crash
  recovery waits for an old account lease rather than abandoning the previously running session.
- Ported Antonio's broker shutdown and concurrent research improvements from PR #13 into this
  layout. The current guides now separate implemented behavior, local checks, and provider-observed
  acceptance still outstanding.
- This release does not certify a profitable strategy, provider-observed autonomous execution, or
  a signed public Windows installer. Attended and shadow CLI modes remain foreground paths.

### Intermediate development notes

The entries below record changes made during the development cycle. Some described temporary
limitations or earlier interfaces that were superseded by the 0.18.0 release summary above.

- Ported the stalled Robinhood transport, STOP, and disconnect fixes from Antonio's open
  PR #13 into the current `scripts/` layout. Active and queued callers now release on
  transport interruption; shutdown has bounded waits, and a read-only session does not
  require another broker order read to stop. An unverified disconnect requires an explicit
  decision and retains durable order records.
- Reorganized current documentation into five guides and preserved dated findings under
  `docs/historical/`. Reworked the README to distinguish implemented code, local tests,
  and provider-observed deployment evidence.
- Grouped saved settings by responsibility with stricter validation. Existing flat files
  require an explicit backed-up upgrade; ordinary startup and settings saves do not
  silently migrate or overwrite them.
- Added exact-scope persistent mixed authorization, a bounded earnings request cache,
  internal mixed strategy inputs, a daily loss recovery timer, and read-only retry rules.
  These changes are not a claim of live autonomous qualification.

- Consolidated desktop and CLI terminology, removed an unused desktop stylesheet, and corrected
  obsolete scheduled-shadow wording. Verification now lints tests and builds wheels from a fresh
  source distribution so stale files in a developer checkout cannot enter the package.
- Updated GitHub's checkout and Python setup actions to their current Node 24 releases.

- Revoked local authority and closed a partial Robinhood connection after account-read failure;
  allowed a local-only detach when the MCP transport had already dropped. Neither path cancels
  orders or certifies broker cleanup.
- Documented a provider-neutral research-agent workflow. Optional local Ollama analysis is separate
  from execution; no cloud bot, scheduler, or model-controlled broker execution was added.

- Removed the previous automated test and UI-capture harness at the maintainer's request. Antonio's
  integration restores focused multi-market and UI regression tests, but the former full suite has
  not been restored; passing the new tests is not live-broker qualification.

- Added isolated stock-capable ticket serialization, bounded multi-day scope validation,
  portfolio-wide risk preflight and immutable equity intent/fill accounting. Old ETF permissions
  are unchanged. These primitives are not yet integrated into live strategy dispatch.

- Added multi-day mixed-portfolio paper replay: later-quote execution, modeled spread/slippage/fees,
  separate settled/unsettled cash, overnight holding provenance, gap-aware daily-loss stops and
  explicit residual holdings. Synthetic tests do not qualify historical performance or live equities.

- Added broker-isolated mixed earnings-stock/TQQQ/SQQQ target allocation with dynamic sleeve weights,
  cash reserves, concentration/gross-exposure caps, causal input checks and multi-day holding reviews.
  These are research targets, not qualified individual-stock or multi-day live execution.
- Added a persistent on-device warning/error inbox, acknowledgement and live-terminal notices.
  No email transport, OS toast, GUI notification window or recurring task was installed.

- Added explicit evidence-gated standing sessions with a pinned Robinhood discovery contract,
  a separate review-bypass consent policy, automatic bounded tickets, and durable local stop control.
  Unknown submissions never retry; restart cannot restore authority. Cancellation remains attended.
  Prior offline failure-path checks did not establish real-money qualification or indefinite operation.

- Removed irrelevant universal AI/earnings prerequisites from the current-strategy readiness report,
  separated optional work from required gates, and added explicit offline setup/policy checks.
  Recorded budgets no longer appear missing when supplied, but never grant trading authority.
- Rebuilt native workspace navigation around Overview, Session, Research, Readiness and Records,
  with a restrained theme, responsive header/sidebar, scrollable session and collapsible research details.
  Kept run/export controls reachable, deferred hidden-page redraws and preserved explicit trading consent.
  Historical offline layout captures imply no native DPI, RAM benchmark or trading qualification.
- Added research-only, point-in-time PEAD screening with explicit thresholds, chronology validation,
  unverified-provenance labels and canonical input fingerprints; no backtest or stock execution is implied.
- Added an offline unattended-readiness inventory and consolidated operator/engineering handoff.
- Refreshed account truth after session approval while still read-only, and hardened JSON policy/research
  parsing against duplicate keys, nonfinite constants and oversized UTF-8 inputs.

- Added foreground headless shadow operation and full MCP metadata inspection, including provider
  descriptions and a contract fingerprint. Neither command grants broker write authority.
- Added explicit live-policy validation and an attended real-order CLI using the existing controller,
  risk limits, session expiry, receipts, instance lock, and fresh exact-ticket terminal approvals.
  Piped approval is rejected; failures revoke local authority without implying cancellation or liquidation.
- Prior offline headless/live lifecycle and policy checks were not real-money validation. No unattended
  authorization, cloud deployment, LLM trading stage, or live PEAD strategy is claimed by these changes.

- Added the Stocks + Crypto Agent workspace for bounded equity and USD crypto discovery,
  provider observations, optional local Ollama proposals, and account/activity views. It has
  no order-writing callback or model-controlled broker execution path.
- Added an account-scoped, default-deny stock/crypto execution journal with atomic cash
  reservations, one-use order references, cancellation records, and read-only restart recovery.
  Uncertain submissions are never retried automatically; these primitives are not wired to
  the Agent proposals or a live multi-market authority.
- Hardened live reconciliation against broker execution/inventory mismatches and enforced
  a fee-inclusive consecutive-loss limit before and after order review.
- Reworked the Agent dashboard for light/dark themes and smaller windows. STOP + CANCEL now
  stops local automation before broker checks and shows non-blocking progress; broker
  cancellation still needs exact confirmation and terminal verification.
- Restored focused regression tests for Agent discovery, execution accounting, broker
  compatibility, stop behavior, and desktop layout. These do not qualify live trading.

## 0.17.0 - 2026-08-31

- Removed the Windows scheduled executor, auto-shadow launch mode, heartbeat/lifecycle machinery,
  morning-check launcher, installer shortcuts, and their dedicated tests and runbooks. Manual live
  shadow and safe read-only broker checks remain inside the normal desktop application.
- Added centralized ownership, duplicate suppression, exception reporting, cancellation, and orderly
  shutdown for GUI-created asynchronous tasks.
- Changed exact runtime-trace ingestion to stream synchronized quote batches from SQLite instead of
  materializing the complete raw batch and quote tables in memory before replay construction.
- Reorganized the public README and documentation index around user goals, corrected stale scheduler
  references, added local-link and current-doc consistency tests, and added GitHub issue and pull-request
  templates with explicit privacy and broker-safety boundaries.
- Reframed repository documentation as a deployment-independent product contract, added semantic
  versioning, release-process, and measurable 1.0.0 roadmap documents, removed internal project-family
  coupling from the architecture, and moved dated data/results out of current product claims.
- Preserved the autonomous live-order evidence and runtime-parity locks; this release does not claim
  that the remaining provider and execution-lifecycle blockers have been resolved.

## 0.16.0 - 2026-08-19

- Added an explicit free Community plan, a truthful Pro-coming-soon dialog, and a local entitlement
  model that reports no checkout or paid backend. Implemented safety, evidence, provenance, risk,
  privacy, stop, and per-order consent controls remain available without a paid plan.
- Made the desktop session action prefer the original evidence-gated authority when the exact grant
  has a current certificate; otherwise it clearly opens the bounded supervised route. Both paths
  retain a fresh confirmation for every reviewed order.
- Added a separate supervised experimental authority mode for attended $10 tickets. It is restricted
  to regular-hours market/GFD cash-account routing, capped at $50 gross daily notional and $40 total
  exposure, and requires a fresh immutable Robinhood preview plus explicit confirmation for every
  individual order. It does not satisfy or bypass autonomous evidence eligibility.
- Added hash-chained same-session virtual-shadow checkpoints for cash, T+1 settlement, positions,
  fills, pending transitions, counters, volatility history, and deterministic RNG state. Recovery
  requires the exact account, candidate, execution contract, session, and intact checkpoint chain.
- Added a foreground scheduled-shadow restart supervisor and atomic event-loop heartbeat. Scheduler
  status now distinguishes healthy, waiting, and degraded operation without granting broker writes.
- Routed exact runtime quote traces through the causal execution engine for base replay, parameter
  sensitivity, 1x/2x/3x cost stress, random control, walk-forward folds, and the one-use sealed
  holdout. Generic OHLCV inputs remain explicitly ineligible for the exact-observation gate.
- Added read-only, range-bound runtime-trace audit and manifest-template CLI workflows. An explicit
  Evidence Lab run rejects unattested, incomplete, stale, or under-breadth input before opening the
  writable evidence ledger or reserving a holdout.
- Reworked the desktop UI for exact 900x1200, 1024x700, 1366x768, and 1920x1080 layouts. Header
  actions, metric cards, chart/quotes, Sandbox, Live Readiness, Settings, and supervised confirmation
  dialogs reflow or scroll while keeping safety actions visible.
- Kept autonomous non-cash runtime parity uncertified and the scheduled runtime broker-write-blocked.
  This release does not establish an investment edge or guarantee profit.

## 0.15.1 - 2026-08-19

- Pause quote and account-reconciliation timers until broker connection and auto-shadow startup
  have fully settled, preventing qasync task re-entry and destroyed pending tasks during expired-OAuth
  reconnects.
- Surface the actionable leaf broker/OAuth failure when AnyIO wraps it in a TaskGroup exception.
- Run scheduled shadow as the hidden task host's foreground Python child so Task Scheduler retains
  ownership of the supervisor instead of reporting Ready while a detached retry process survives.

## 0.15.0 - 2026-08-11

- Added session-scoped live-pilot machinery with typed, non-persistent authority bound to one
  Agentic account, the exact TQQQ/SQQQ ticker set, order route, candidate fingerprint,
  Eastern-day expiry, and explicit order, turnover, exposure, loss, rate, spread, and quote-age
  limits.
- Added fresh account, position, order, and venue-timestamp quote preflight; durable intent
  provenance before broker placement; conservative restart restoration of daily placement usage;
  and hash-chained authority-action receipts.
- Added visible pause and revoke controls while retaining fail-closed reconciliation, unknown-order,
  stale-data, settings-change, and expired-authority locks.
- Added a unified Live Readiness checklist in the GUI and CLI with explicit app, research, user,
  and external-review owners; a structurally read-only safe-refresh path; and reversible bounded-pilot
  route previews that do not save, authorize, or place orders.
- Made every autonomous exit one-shot, revoking authority after one known placement response so
  stale position data cannot trigger a duplicate sell. The daily-loss transition is additionally
  liquidation-only: it can only sell existing leveraged inventory and never add exposure. Exact
  inventory-reducing exits may exceed the entry-notional cap only up to fresh reconciled sellable
  inventory, while buy-side and total risk controls remain unchanged.
- Added provider-backed execution provenance for cumulative and partial fills, including immutable
  execution IDs, quantities, prices, fees, and fill timestamps; persisted those executions across
  restart and bound entry counts and holding clocks to the reconciled Agentic-account inventory.
- Restricted live authorization/start to the regular-session entry window and atomically discarded
  all pre-start/premarket signal state before the live warm-up begins.
- Added a recurring U.S. cash-equity holiday and scheduled early-close calendar, while continuing to
  fail closed because emergency closures, venue outages, and symbol halts need current provider data.
- Hardened Morning Check behind a structural read-only broker facade, exact-one Agentic-account
  selection, exact fresh venue-quote validation, and conservative unknown-order-state handling.
- Bumped evidence policy to v13 and the runtime-observation, quote-batch, and exact-validator
  contracts to v2 so pre-book-clock receipts and traces remain visible history but cannot be
  mistaken for current activation evidence.
- Added a shared immutable candidate execution/sizing contract for replay, live shadow, and bounded
  runtime order preparation, without presenting simulated execution assumptions as broker facts.
- Added a query-only historical-data audit, exact CSV/provenance-manifest contract, native-cadence
  checks that reject 1-minute/daily relabeling as 5-second data, and a one-use holdout checklist.
  Evidence policy v12 now binds this provenance to holdout and promotion receipts, requires exact
  runtime quote-observation replay, and ignores human-readable source labels when deciding
  historical-source eligibility. It requires 120
  complete development sessions, one purge session, and 20 complete later holdout sessions; rejects
  omitted exchange sessions, overlapping holdouts, future/stale timestamps, and mutable CSV reads;
  and applies durable trial counts to trial-adjusted significance.
- Made scheduled shadow apply an audited, process-local regular-hours read-only route so a saved
  normal-app 24-hour/limit/GTC preference cannot prevent the next observation run; no setting is
  persisted and the broker-write facade remains active. Its watchdog permits a 14-hour read-only
  run so an early manual start can still reach the deterministic regular-session close.
- Kept deterministic CASH / hold as the normal and scheduled champion. The non-cash runtime-sizing
  parity flag remains false because the complete runtime execution-parity assessment is still blocked;
  no strategy currently receives live authority, and this release makes
  no profitability or investment-performance guarantee.

## 0.14.0 - 2026-08-11

- Made deterministic CASH / hold the normal and scheduled runtime champion after every existing
  intraday family produced negative purged out-of-sample returns under three-times modeled costs.
- Added deliberate runtime-strategy selection in Settings, visible champion labels, safe strategy
  hot-reload, and migration of older settings to the cash default.
- Kept research strategies available for explicit shadow experiments without granting real-order
  authority or making a profitability claim.
- Aligned controller-driven shadow fills with replay/live causality: a completed-bar decision uses
  the first available quote of the next bar, with no extra-bar delay or duplicate fill.
- Timestamped a skewed accepted quote batch at its latest consumed venue observation so a virtual
  fill can never be recorded before the TQQQ/SQQQ quote that priced it.
- Made every signal or bar-setting change atomically replace both the strategy and bar builder,
  discard any partial bucket, and retain only the latest-observation duplicate guard.
- Upgraded evidence policy to version 9, binding all material execution, sizing, risk, lifecycle,
  and random-seed fields into the candidate fingerprint.
- Made cost stress scale static and volatility-driven spread, slippage, and commission components.
- Rejected evidence that depends on a simulator-only, failure-bypassing forced close.
- Added an explicit runtime-sizing-parity gate and storage lock; non-cash candidates cannot receive
  live-review eligibility until replay, shadow, and live use one certified sizing contract.
- Published the purged, cost-stressed champion tournament while leaving its terminal five-session
  block untouched for a future frozen candidate.

## 0.13.0 - 2026-08-11

- Added an opt-in, per-user Windows task that launches GRANDE Alpha at 6:20 AM local time on
  weekdays, can wake an already logged-in sleeping computer, never stores a Windows password,
  never catches up a missed start, and prevents overlapping runs.
- Added a dedicated `--auto-shadow` runtime with a broker-level read-only facade that rejects order
  review, placement, and cancellation regardless of UI or controller state.
- Required cached noninteractive OAuth, exactly one active Agentic account, no open Agentic orders,
  no real TQQQ/SQQQ position, a valid reconciled portfolio, and exact fresh venue-timestamped
  QQQ/TQQQ/SQQQ quotes before an automatic shadow run can begin.
- Connected at the scheduled pre-open time, waited until 9:30 AM ET, discarded premarket strategy
  state, and failed closed if readiness was not achieved by 9:35 AM ET.
- Stopped virtual execution and disconnected without broker writes after data or account transport
  failure, and automatically ended each scheduled run at the 4:00 PM ET regular-session close.
- Stopped manufacturing a current timestamp for provider quotes that omit venue timestamps; those
  rows are now unusable for automatic freshness checks.

## 0.12.0 - 2026-08-10

- Added a one-use, purged final holdout lifecycle that reserves the unseen block before candidate
  work, freezes the exact strategy fingerprint, claims the block before reading it, and permanently
  consumes or invalidates it after one evaluation.
- Required every live-review certificate to include a current-policy, consumed holdout for the exact
  strategy and to pass the holdout after three-times modeled execution costs.
- Modeled cash-account T+1 settlement in replay and live shadow: sale proceeds remain equity but
  cannot fund another purchase until the next observed trading session.
- Forced cash Agentic accounts to use the T+1 model for shadow and real-order eligibility, while
  retaining broker-reported buying power as the authority for any future submitted order.
- Added a read-only `Morning Check.cmd` preflight that verifies the local app and Robinhood read path
  without reviewing, placing, modifying, or canceling an order.
- Revoked live authority on every runtime-settings change and revalidated the exact current evidence
  immediately before each automatic decision, broker review, and final placement call.
- Rejected non-finite or malformed grants, quotes, order sizes, portfolio values, exposure values, and
  stored risk envelopes at the model, risk-engine, and evidence-storage trust boundaries.
- Rebuilt the live signal strategy and reset its warm-up whenever fingerprinted signal settings change,
  keeping the running implementation aligned with its evidence certificate.
- Made the connected account card identify cash accounts and added settlement warnings to the
  live-session permission flow, sandbox controls, glossary, runbooks, and product documentation.

## 0.11.0 - 2026-08-10

- Added user-selectable regular, extended, and Robinhood 24 Hour Market routes in Settings, the
  per-session authority dialog, and the isolated sandbox.
- Enforced the Trading MCP matrix: extended and overnight routes are limit-only; market orders are
  regular-hours GFD; automatic limits use whole-share quantities and explicit prices.
- Derived buy limits from ask plus a configurable offset and sell limits from bid minus that offset,
  with cent-safe rounding and fail-closed handling when a whole share cannot fit the grant.
- Bound session, order type, time in force, and limit offset into evidence-policy version 7 and added
  a complete-session data-coverage gate.
- Added session-aware risk windows and sandbox grouping, pre/post-market community-data requests,
  and a hard refusal to claim complete 24-hour evidence from that incomplete source.
- Added live 24-hour symbol-eligibility checks and preserved pending-order deduplication, broker
  review, bounded grants, and the STOP + CANCEL path.
- Moved the authenticated MCP transport, tool calls, and teardown into one dedicated async owner
  task so connect/disconnect no longer crosses AnyIO cancel-scope task boundaries.
- Bound Desktop and Start-menu shortcuts to the running app's Windows identity, added a readiness
  check, and verified that a branded taskbar pin survives close and relaunch.
- Added dashed-underlined contextual terms across the dashboard, Settings, Sandbox, and live-session
  review, plus hover/click explanations, accessible descriptions, evidence-row help, and an F1 glossary.
- Made disabled Settings saves explain the exact blocker and how to preserve broker-only or research
  changes without attempting an ineligible live-order permission.
- Made every table column manually adjustable, added header fit/reset controls, and gave compact
  fields such as Status narrower defaults so evidence observations and requirements remain usable.
- Added selected-gate explanations and defensible next actions, while clarifying that a pass count is
  not a progress score because every independent promotion gate is mandatory.
- Added `grande-alpha-cli` with shared sandbox and Evidence Lab execution, local status, evidence,
  saved-run, receipt, glossary, wrapping-table, adjustable-width, and JSON commands.

## 0.10.0 - 2026-08-10

- Made the analysis and trade clocks explicit: the default completed analysis bar is 5 seconds and
  a pair-action decision occurs every 3 bars, so nominal `t_analysis=5s < t_trade=15s`.
- Expressed each live target transition in the exact nine-action `(T,S)` command vocabulary and
  recorded the selected command, source analysis, inventory, target, cadence, and state feasibility.
- Added a visible pair-action status card and separate analysis/trade cadence controls.
- Added a configurable research decision stride and bound it into evidence fingerprints, invalidating
  older timing-mismatched certificates under evidence policy version 6.
- Preserved long-only inventory, mutual-exclusion, sells-before-buys, open-order, cooldown, broker
  review, risk-envelope, and shadow/evidence gates; no failed research result was promoted.

## 0.9.3 - 2026-08-10

- Stored oversized Robinhood OAuth material as integrity-verified chunks in Windows Credential Manager.
- Preserved direct legacy credentials and migrated them without deleting the recoverable originals.
- Disabled an unsupported MCP session-termination request that produced a false provider 400 warning.
- Added complete File, View, Broker, Research, Safety, and Help desktop menus with keyboard shortcuts.
- Redesigned Settings & Permissions into a scrollable, accessible account-scope and capability review.
- Registered a stable Windows app identity so the GRANDE Alpha logo is used for the window and taskbar.

## 0.9.2 - 2026-08-10

- Added a local Desktop and Start Menu installer using the trusted PowerShell/Python launch path.
- Added an explicit read-only Robinhood OAuth diagnostic covering accounts, portfolio response, quotes, positions, and orders.
- Kept all order review, placement, and cancellation methods outside the diagnostic path.

## 0.9.1 - 2026-08-09

- Added a readiness doctor and native main-window cadence regression test.
- Verified the signed-Python source launcher under Windows Smart App Control.
- Labeled PyInstaller output as an unsigned candidate after Code Integrity correctly blocked it.
- Added a runnable Windows source release bundle alongside the unsigned binary candidate.
- Moved source-bundle environments to a short managed runtime path to avoid PySide6 long-path installation failures.
- Documented the trusted Authenticode signing gate instead of presenting an unsigned executable as public-ready.

## 0.9.0 - 2026-08-09

- Split batched quote observation from slower portfolio, position, and order reconciliation.
- Added configurable 0.25-5 second quote targets, 1-300 second completed decision bars, and 2-60 second account reconciliation.
- Coalesced overlapping quote reads so provider latency creates backpressure instead of request queues.
- Preserved independent quote-age, spread, open-order, 12-second cooldown, and orders-per-minute gates.
- Added immediate local open-order state after submission and cadence regression tests.
- Documented why this is retail low-latency automation rather than exchange-colocated HFT.

## 0.8.0 - 2026-08-09

- Added a paper-faithful first-half-hour QQQ signal that trades only the final half hour.
- Replaced unpurged fold boundaries with a configurable purged walk-forward gap.
- Added Probabilistic and Deflated Sharpe calculations, a persistent unique-trial ledger, and evidence-policy version 5.
- Added causal fixed-exposure, volatility-managed, and volatility-plus-SMA200 daily benchmarks to the Action Lab.
- Invalidated the legacy positive closing-momentum claim after correcting unintended overnight exposure.
- Expanded tests and primary-source research documentation; no strategy is promoted for live use.

## 0.7.0 - 2026-08-09

- Added an exact nine-action `(T,S)` command model with long-only inventory masks and an auditable offline Q-learning lab.
- Added a full common-history daily QQQ/TQQQ/SQQQ source, local caching, provenance, and a chronological 70/30 holdout.
- Corrected offline rewards to include causal close-to-next-close exposure and modeled transaction costs.
- Corrected replay hold duration to use elapsed time and made session-end virtual flattening the safe default.
- Added the Action Lab matrix, holdout action ledger, research receipts, tests, documentation, and restrained public social assets.
- Fixed GitHub packaging so CI uses the active runner Python when a local `.venv` is absent.

## 0.6.1 - 2026-08-09

- Added an interactive sandbox trade timeline with TQQQS/SQQQS price paths and every virtual fill.
- Distinguished buys, profitable sales, losing sales, and flat sales with both shape and color.
- Added hover details, marker-to-fill-ledger selection, a realized-sales summary, and synchronized replay cursors.
- Added a regression test that requires every virtual fill to appear on the chart.
- Published a readable static preview from the frozen 40-session closing-momentum benchmark.

## 0.6.0 - 2026-08-09

- Added a causal research-only strategy library for closing momentum, multi-horizon trend, opening-range breakout, and conservative signal agreement.
- Added strategy selection and parameter controls to the sandbox, plus same-dataset tournament comparison.
- Bound evidence certificates to the bar interval, exact strategy candidate, policy version, and tested live-risk envelope.
- Added trial-adjusted significance, ending-flat, exact-candidate, and 120-session data-breadth gates.
- Allowed risk-reducing sells through the full regular session while blocking new entries in the configured close window.
- Forced live-shadow decision settings to match the live EMA signal stream and recorded its fingerprint.
- Published the complete 40-session tournament, including negative candidates and the close-momentum candidate's failed promotion gates.

## 0.5.0 - 2026-08-09

- Added persisted, 30-day evidence certificates bound to the exact strategy fingerprint.
- Added data-recency, minimum-trade, profit-factor/expectancy, random-control, 3x-cost, and stronger walk-forward gates.
- Made Settings, live authorization, strategy start, and live-control visibility fail closed when evidence is absent, stale, or mismatched.
- Expanded evidence tables, receipts, tests, and public documentation for the new policy.
- Published the current 40-session negative baseline result instead of making a profitability claim.

## 0.4.0 - 2026-08-09

- Added research-first onboarding and a Getting Started workspace.
- Split broker access, real orders, remote market data, and the optional capital planning ledger into independent permissions.
- Added immediate revocation, credential-forget support, and redacted diagnostic export.
- Disabled remote community data by default and added per-session disclosure.
- Added application branding, version metadata, privacy/security/support policies, and public release automation.
- Reworked public documentation to remove installation-specific legal-status, account, and balance assumptions.

## 0.3.0

- Added sandbox evidence lab, shadow execution, configurable costs, and local research-fund ledger.
