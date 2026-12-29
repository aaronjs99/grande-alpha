// ---------- Trades: results after costs ----------
let grouping = "month";
const monthName = (group, parts) => date(Date.parse(`${group}-15T17:00Z`), NEW_YORK, { weekday: undefined, day: undefined, year: undefined, ...parts });
/** The report by month, once it is there and has something to show. */
const results = () => reports.month?.groups?.length ? reports.month : null;

/** Why nobody can say whether there are results. */
const unreadable = () => !day ? "GRANDE does not answer" : day.unread || !/^GRANDE has not recorded/.test(reports.month?.refused) && reports.month?.refused;

function tradesPage() {
  const report = results();
  if (unreadable()) return screen({ title: "Trades unreadable", lines: [holding()] });
  if (!day.last_order_at || reports.month && !report) return screen({ title: "No result yet", lines: [holding()] });
  if (!report) return screen({ title: "Reading" });
  const { totals, groups, notes } = report, compared = totals.qqq_pnl != null;
  return screen({ title: usd(totals.realized_pnl, true), lines: ["GRANDE, after costs", compared && h`<i>${usd(totals.qqq_pnl, true)} the same money in QQQ</i>`, holding()],
    acts: [!compared && button("compare", busy === "compare" ? "Loading" : "Compare with QQQ", { kind: "slip" })],
    foot: h`<div class="scale"><span>${monthName(groups[0].group, { month: "short" })}</span><span>${!compared ? "Loads prices from Yahoo" : notes.some(note => /too few to judge/.test(note)) && "Too few trades to judge"}</span>
      <span>${groups.length > 1 && monthName(groups[groups.length - 1].group, { month: "short" })}</span></div>`,
    picture: `Results of ${count(groups.length, "month")}. The figures are under Details.` });
}

function tradesSheet() {
  const report = reports[grouping], compared = report?.totals?.qqq_pnl != null;
  if (!results()) return [unreadable() ? "Trades unreadable" : "No result yet", h`${lines([["Held", told.held], ["Paid", day?.held.length > 0 && paid()]])}<p>After a sale: what is left after costs, beside the same money in QQQ.</p>${unreadable() && h`<p>${sentence(unreadable())}</p>`}`];
  return ["After costs", h`${pick("group", "Group results by", ["month", "symbol", "year"].map(id => [id, capital(id)]), grouping)}
    ${report?.groups && h`<div class="bars">${table([capital(grouping), "GRANDE", ...compared ? ["QQQ"] : []], [...report.groups, { ...report.totals, group: "All" }].map(group =>
      [grouping === "month" && group.group !== "All" ? monthName(group.group, { year: "numeric" }) : group.group, usd(group.realized_pnl, true), ...compared ? [group.qqq_pnl == null ? "–" : usd(group.qqq_pnl, true)] : []]))}</div>`}
    ${report?.refused && h`<p>${sentence(report.refused)}</p>`}
    <p>GRANDE's own orders on this phone. ${compared ? "QQQ: the same money on the same days, by closing prices." : "To compare, GRANDE loads daily prices of QQQ once from Yahoo. Your trades stay on this phone."}</p>
    ${report?.notes && more("notes", "How to read this", report.notes.map(text => h`<p>${text}</p>`))}`];
}

// ---------- Settings: first what can be done, then what can be read ----------
const settingsPage = () => h`<div class="say"><h1 tabindex="-1" class="flat" style="--size:3.75rem;--n:4">Settings</h1></div>
  <div class="foot">${[["android", "signout", "exit"], ["rule", "stop", "risk", "account", "about"]].map(ids => rows(ids.map(id => [`settings/${id}`, SETTINGS[id][0]])))}</div>`;

const SETTINGS = {
  android: ["Android settings", () => h`${android.length ? permissions() : h`<p>Android is ready: no battery limits, alarms with sound. A muted phone stays silent.</p>${row(button("battery", "Battery setting"), button("notifications", "Notification setting"))}`}
    <p>If the phone is off or Android ends the app, nothing is traded and holdings stay. Open GRANDE again, then resume or press STOP.</p>`],
  stop: ["What STOP does", () => h`<p>It blocks new orders at once and ends play money. ${KEEPS} ${ROBINHOOD}</p>`],
  rule: ["How it trades", () => h`<p>A rule reads QQQ. When it points up, GRANDE buys TQQQ, when it points down, SQQQ. It sells when the rule no longer asks for the fund, after two days at most.</p>
    <p>You choose the rule under Live, and another one for play money under Paper.</p>
    <p>Every morning, and after a gap in the prices, it first collects prices for at least 30 minutes. A rule that missed a price it needs waits for the next trading day.</p><p>When it does nothing, Today says why under Details.</p>`],
  risk: ["Risk", () => h`<p>${RISK}</p><p>${EDGE}</p>`],
  account: ["Your account", () => h`<p>Leave the account to GRANDE. Other holdings, your own sales, reinvested dividends or a stock split end its session at the first check. SGOV and BIL may stay.</p>
    <p>It trades again when Robinhood holds the number of shares that GRANDE recorded.</p>`],
  signout: ["Sign out", () => h`<p>Signing out closes the engine and removes the Robinhood sign-in from this phone. A new one needs a PC. Your approval stays; withdraw it under Live.</p>
    ${!told.free ? h`<p>Press STOP first.</p>` : row(button("signOut", "Sign out", { kind: "slip" }))}`],
  exit: ["Exit", () => h`<p>This stops trading and ends the engine. ${KEEPS}</p>${row(button("shutdown", "Stop and exit", { kind: "slip" }))}`],
  about: ["About", () => h`<p>GRANDE Alpha ${device.version}. Experimental, no investment advice.</p>
    <p>Free and open source, Apache-2.0.</p>${row(h`<a class="link" href="https://github.com/aaronjs99/grande-alpha">Source code and guide</a>`, !licences && button("licences", "Licences"))}
    ${licences && h`<pre tabindex="0" role="region" aria-label="Licences">${licences}</pre>`}`],
};
