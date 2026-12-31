// ---------- Practice: play money only, on paper ----------
const PAPER_FIELDS = { source: "demo", initial_cash: "1,000", trade_cash: "100" };
const paperField = name => form[`paper-${name}`] ?? PAPER_FIELDS[name];

/** The journal remembers the last run after the app was closed, but not its curve. */
const paperRun = () => paper() || journal?.session && { ...journal.session, equity: journal.session.equity ?? journal.session.cash, equity_history: [] };
const paperEnd = () => wrong("lost") ? "It may have ended" : { "Demo complete": "Run over", Disconnected: "Connection lost", Error: "Ended by an error" }[paper() && status.research.phase] || "Ended";
const paperBarred = () => live() ? "Stop real trading first." : stuck() && (wrong("interrupted") ? "Resume or stop real trading first." : `${told.words}.`);

/** The demo of a fund rule covers two trading days, without the night between them; the other one half an hour. */
const DAY_MINUTES = 390, demoMinutes = run => run.strategy_label ? 2 * DAY_MINUTES : 30;
/** How far a run was at the nth of its points, or at the newest. */
function paperMinute(run, n = run.equity_history.length - 1) {
  const at = i => ms(run.equity_history[i].at), minutes = n > 0 ? (at(n) - at(0)) / MINUTE : 0;
  return run.source === "demo" && run.strategy_label && minutes > DAY_MINUTES ? minutes - 1440 + DAY_MINUTES : minutes;
}
function passed(run) {
  const minutes = Math.round(paperMinute(run)), all = demoMinutes(run);
  return run.source !== "demo" ? count(minutes, "minute") : run.strategy_label ? `Day ${minutes < DAY_MINUTES ? 1 : 2} of 2` : minutes < all ? `${minutes} of ${all} min` : `${all} min`;
}

/** A time of a run, with its day when the run can last longer than one. */
const paperClock = (run, time) => `${run.strategy_label || run.source !== "demo" ? `${stamp(time, undefined, { weekday: "short" })} ` : ""}${clock(time)}`;

READS.practice = async () => { journal = await ask("app_paper_journal"); };

PAGES.practice = () => {
  const run = paperRun(), on = paperOn(), barred = paperBarred(), gain = run && run.equity - run.initial_cash, lost = wrong("lost");
  const sum = h`${lost && card({ title: lost.words, text: lost.line })}${run ? h`<p class="small">${on ? "Play money" : paperEnd()}</p><p class="value"><span class="sr">Play money</span> ${usd(run.equity)}</p>
      <p class="result">${change(gain)}<span>(${gain < 0 ? "−" : "+"}${Math.abs(gain / run.initial_cash * 100).toFixed(2)}%)</span></p>${run.equity_history.length > 1 && curve(run)}`
    : h`<p>The same engine with play money. Nothing is sent.</p>`}`;
  const rest = h`${on ? paperRows(run) : paperForm()}${run && acts(link("practice/details", "Details"))}`;
  return { title: "Practice", body: run ? cols(sum, rest) : h`${sum}${rest}`,
    foot: !on && h`${barred && note(barred)}${button("paperStart", run ? "Start again" : "Start", "filled", { off: barred })}` };
};

/** The curve of a run as a print on paper: a ridge below a sky. The dashed line is the start, and what is still to come stays empty. */
function curve(run) {
  const values = run.equity_history.map(({ equity }) => Number(equity)), start = Number(run.initial_cash), low = Math.min(start, ...values), high = Math.max(start, ...values), last = values.length - 1;
  const all = run.source === "demo" ? demoMinutes(run) : paperMinute(run), x = n => Math.min(100, paperMinute(run, n) / all * 100 || 0).toFixed(1), y = value => (78 - 48 * (value - low) / (high - low || 1)).toFixed(1), line = values.map((value, n) => `${x(n)} ${y(value)}`).join("L");
  return h`<div class="print"><svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><path d="M0 100L${line}V100"/><path d="M0 ${y(start)}H100"/><path d="M${line}"/></svg><i style="left:${x(last)}%;top:${y(values[last])}%"></i>
    <span class="${values[last] < start && "over"}" style="top:${y(start)}%">Start ${cap(start)}</span></div><p class="scale"><span>${run.source === "demo" ? "Made-up prices" : "Robinhood's prices"}</span><span>${passed(run)}</span></p>`;
}

/** What a run holds and what it did last. Only the worth of all holdings together is known, so of several each shows what was paid. */
function paperRows(run) {
  const held = paperTrades().filter(trade => !trade.sold), worth = held.length === 1 ? run.equity - run.cash : null;
  return h`${held.length > 0 && group("You would have")}${held.map(({ symbol, quantity, price }) => heldRow({ symbol, shares: quantity, paid: quantity * price, worth, gain: worth - quantity * price, play: true }))}
    ${journal?.fills.length > 0 && group("Orders")}${journal?.fills.slice(0, 3).map(({ side, key, filled_at, quantity, price, realized_pnl }) =>
      orderRow({ side, symbol: key.split(":")[1], state: "filled", quantity, dollars: quantity * price, result: side === "sell" ? realized_pnl : null }, paperClock(run, filled_at)))}`;
}

function paperForm() {
  return h`<div class="two">${[["initial_cash", "Start with"], ["trade_cash", "Per order"]].map(([name, label]) => input(`paper-${name}`, label, paperField(name), { money: true }))}</div>
    ${group("Prices")}${seg("paper-source", "Prices", [["demo", "Made up"], ["broker_quotes", "Robinhood", !status.connected]], paperField("source"))}${!status.connected && h`<div class="group"><p class="small">Connect first.</p>${link("limits/connect", "Connect")}</div>`}
    ${row({ to: "practice/rule", icon: "half", title: "Strategy", small: chosen("paper")?.label || "Choose" })}`;
}

/** What was bought, the oldest first, each with its sale. */
function paperTrades() {
  const trades = [], open = {};
  for (const { side, key, quantity, price, filled_at, realized_pnl } of [...journal?.fills || []].reverse()) {
    if (side === "buy") trades.push(open[key] = { symbol: key.split(":")[1], quantity, price, at: filled_at });
    else if (open[key]) Object.assign(open[key], { sold: filled_at, for: price, gain: realized_pnl });
  }
  return trades;
}

SHEETS["practice/details"] = () => {
  const run = paperRun(), on = paperOn();
  if (!run) return { title: "Details", body: h`<p>Nothing has run yet.</p>` };
  const points = run.equity_history;
  return { title: "Details", body: h`${facts([["State", on ? "Running" : paperEnd()], ["Strategy", plainRule(run.strategy_label) || ruleOf("")?.label], ["Started with", usd(run.initial_cash)], ["Result", change(run.equity - run.initial_cash)],
      ["Time", points.length > 0 && `${paperClock(run, points[points.length - 1].at)}${run.source === "demo" ? ", demo time" : ""}`], ["Prices", run.source === "demo" ? "Made up, the same in every run" : "Robinhood's, with made-up fills"],
      ["Orders", `${run.fill_count}`], ["Sales", run.closed_trades > 0 && `${run.wins} of ${run.closed_trades} gained`]])}
    ${status.research?.error && h`<p>${sentence(status.research.error)}</p>`}<p>Nothing is sent. It says nothing about real trading.${!run.strategy_label && " Play money has test rules of its own."}</p>
    ${journal?.session?.strategy_profile && journal.session.session_id === run.session_id && more("used", "Settings of the strategy", ruleFacts(journal.session.strategy_profile, journal.values))}
    ${journal?.fill_count > 0 && more("fills", journal.fill_count > journal.fills.length ? `Latest ${journal.fills.length} orders` : "All orders", table(["Time", "Bought", "Result"],
      paperTrades().map(trade => [paperClock(run, trade.at), `${shares(trade.quantity)} ${trade.symbol} at ${usd(trade.price)}${trade.sold ? `, sold ${paperClock(run, trade.sold)} at ${usd(trade.for)}` : ""}`, trade.sold ? usd(trade.gain, true) : on ? "held" : "not sold"])))}
    ${points.length > 1 && more("values", "Curve in numbers", table(["Time", "Play money"], points.map(point => [paperClock(run, point.at), usd(point.equity)])))}` };
};

DO.paperStart = () => run("paperStart", async () => {
  const before = stops, plain = name => { const text = paperField(name), number = amount(text); return Number.isFinite(number) ? `${number}` : text.trim(); };  // The engine itself refuses what is no number.
  await ask("research_paper_start", { ...Object.fromEntries(Object.keys(PAPER_FIELDS).map(name => [name, plain(name)])), strategy: await checkedRule("paper"), loop_demo: false, news_enabled: false, social_enabled: false, local_ai_enabled: false, local_ai_model: "" });
  if (stops > before) return void await ask("stop");  // STOP wins over a start that is still on its way.
  await refresh(true);  // Then the first number is there.
  next();
}, text => {
  const [id, need] = refusedRule(text) || [], cash = amount(paperField("initial_cash")), second = cash >= 1 && cash <= 1e6;
  if (id) return refuse(need, id, "practice/rule");
  refuse(text.split("; ")[+second] || text, /virtual|^Each buy/i.test(text) && (second ? "paper-trade_cash" : "paper-initial_cash"));  // One sentence of the engine tells of both amounts.
});
