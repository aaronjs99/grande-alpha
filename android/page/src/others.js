// ---------- Trades: results after costs. The middle line is zero ----------
let by = "month";

function tradesPage() {
  const heading = text => h`<h1 tabindex="-1">${text}</h1>`;
  if (!day?.last_order_at || report?.groups?.length === 0) return h`${heading("No live result yet")}<p>${heldHere() && `GRANDE holds ${heldHere()}, bought for ${paid()}. `}When GRANDE has sold something for real money, this page shows what was left after costs, next to what the same money would have made in QQQ.</p>`;
  if (!report?.totals) return h`${heading("Results after costs")}<p>${report ? sentence(report.refused) : "Reading GRANDE's records…"}</p>`;
  const { totals, groups, notes } = report, compared = totals.qqq_pnl != null;
  const reach = Math.max(.01, ...groups.flatMap(group => [Math.abs(group.realized_pnl), Math.abs(group.qqq_pnl || 0)]));
  const bar = (value, kind) => !!value && h`<i class="${kind} ${value < 0 && "less"}" style="width:${Math.abs(value) / reach * 47}%"></i>`;
  const name = group => by === "month" ? date(Date.parse(`${group}-15T17:00Z`), NEW_YORK, { weekday: undefined, day: undefined, year: "numeric" }) : group;
  return h`${heading("Results after costs")}<p>GRANDE's own live orders, by its records on this phone.</p>
    <div class="score"><div><b>${usd(totals.realized_pnl, true)}</b>GRANDE's trades</div>${compared && h`<div><b>${usd(totals.qqq_pnl, true)}</b>Same money in QQQ on the same days</div>`}</div>
    ${!compared && h`<p>Holding QQQ is the simple alternative. For the comparison, GRANDE downloads daily prices once from Yahoo; your trades stay on this phone.</p>${row(button("compare", busy === "compare" ? "Downloading…" : "Download QQQ's prices and compare"))}`}
    <div class="pick" role="group" aria-label="Group results by">${["month", "symbol", "year"].map(id => h`<button id="by-${id}" data-do="group" data-extra="${id}" aria-pressed="${by === id}">${capital(id)}</button>`)}</div>
    ${compared && h`<div class="key"><span><i class="mine"></i>GRANDE</span><span><i class="index"></i>QQQ</span></div>`}
    <ul class="bars">${groups.map(group => h`<li data-k="${group.group}"><span>${name(group.group)}</span><span class="zero" aria-hidden="true">${bar(group.realized_pnl, "mine")}${bar(group.qqq_pnl, "index")}</span>
      <b><span class="sr">GRANDE </span>${usd(group.realized_pnl, true)}</b>${compared && h`<b><span class="sr">QQQ </span>${group.qqq_pnl == null ? "–" : usd(group.qqq_pnl, true)}</b>`}</li>`)}</ul>
    <h2>How to read this</h2>${notes.map(text => h`<p>${text}</p>`)}`;
}

// ---------- Settings and help ----------
const HELP = [
  ["What does STOP do?", `It blocks new orders at once and ends a paper run. It cancels no order already sent and sells nothing. ${ROBINHOOD}`],
  ["When does GRANDE buy and sell?", "It compares the price of QQQ with its price two hours earlier. It buys TQQQ after a rise of at least 0.3%, SQQQ after such a fall, and keeps the fund until the move has turned around, for two days at most. Every morning, and after a gap in the prices, it first only collects prices for 30 minutes."],
  ["Can I lose more than the daily loss stop?", "Yes. It only blocks buying once GRANDE has lost that amount in a day. It does not sell what GRANDE holds, so the loss can grow past it. TQQQ and SQQQ can lose all the money you put in."],
  ["Why does GRANDE do nothing?", "Most often its rule asks for no order, or a limit holds it back. Today lists what each check said."],
  ["What if the phone is off, or Android ends the app?", "Then nothing is checked, bought or sold. What GRANDE holds stays at Robinhood. Open the app again and continue the saved session, or press STOP."],
  ["May I trade in the same account?", "No. GRANDE records only its own fills. Any other holding except SGOV or BIL, a sale of yours, a reinvested dividend or a stock split ends each session at its first check. It can trade again when Robinhood holds the recorded number of shares."],
];

function settingsPage() {
  const fine = device.battery_unrestricted && !device.battery_restricted && device.notifications_allowed;
  return h`<h1 tabindex="-1">Settings and help</h1>
    <h2>Trading while the screen is off</h2>${fine ? h`<p>Android lets GRANDE run without battery limits and show notifications with sound. A muted phone stays silent.</p>${row(button("battery", "Battery setting"), button("notifications", "Notification setting"))}` : permissions()}
    <h2>Robinhood sign-in</h2><p>${live() || interrupted() ? "Press STOP before you sign out." : "Signing out closes GRANDE's engine and removes the stored sign-in from this phone. An approval stays; withdraw it on the Live page."}</p>
    ${row(button("signOut", "Sign out", { off: live() || interrupted() }))}
    <h2>Close GRANDE completely</h2><p>This stops trading and ends GRANDE's engine. No order is cancelled and nothing is sold.</p>${row(button("shutdown", "Stop and exit"))}
    <h2>Help</h2>${HELP.map(([question, answer], i) => more(`help-${i}`, question, h`<p>${answer}</p>`))}
    <h2>About</h2><p>GRANDE Alpha ${device.version}. Free and open source under Apache-2.0. Experimental, no investment advice. No included strategy has been shown to be profitable.</p>
    <p><a href="https://github.com/aaronjs99/grande-alpha">Source code and guide</a></p>
    ${licences ? h`<pre tabindex="0" role="region" aria-label="Licences">${licences}</pre>` : row(button("licences", "Show the licences"))}`;
}
