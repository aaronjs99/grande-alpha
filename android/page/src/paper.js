// ---------- Paper: play money only, a print ----------
const PAPER_FIELDS = { source: "demo", initial_cash: "1000", trade_cash: "100" };
/** The demo of a fund rule covers two trading days, without the night between them; the other one half an hour. */
const DAY_MINUTES = 390, demoMinutes = run => run.strategy_label ? 2 * DAY_MINUTES : 30;

/** The journal remembers the last run after the app was closed, but not its curve. */
const saved = () => journal?.session && { ...journal.session, equity: journal.session.equity ?? journal.session.cash, equity_history: [] };
const paperRun = () => paper() || saved();
const paperRule = run => plainRule(run.strategy_label) || ruleOf("")?.label;
/** The minutes of a run until one of its points, or until its newest. */
function paperMinutes(run, { at } = run.equity_history[run.equity_history.length - 1] || {}) {
  const minutes = at ? (ms(at) - ms(run.equity_history[0].at)) / MINUTE : 0;
  return run.source === "demo" && run.strategy_label && minutes > DAY_MINUTES ? minutes - 1440 + DAY_MINUTES : minutes;
}
const paperEnd = () => ({ "Demo complete": "Demo over", Disconnected: "Connection lost", Error: "Ended by an error" })[paper() && status.research.phase] || "Ended";
const paperBarred = () => live() ? ["Stop live trading first"] : !stuck() ? [] : [wrong("interrupted") ? "Resume or stop the live session first" : told.words];
const startPaper = text => button("paperStart", busy === "paperStart" ? "Starting" : text, { kind: "slip" });

/** Times, with the weekday when they span more than one day. */
const clocks = times => {
  const days = new Set(times.map(at => date(at))).size > 1;
  return at => `${days ? `${stamp(at, undefined, { weekday: "short" })} ` : ""}${clock(at)}`;
};

function paperPage() {
  const run = paperRun(), barred = paperBarred(), way = !barred.length && startPaper(run ? "Again" : "Start");
  const next = chosen("paper")?.label, choice = next && !barred.length && link("paper/rule", run && next !== paperRule(run) ? `Next: ${next}` : next);
  if (!run) return screen({ title: "Play\u00a0money", lines: [...barred, choice], acts: [way] });
  const gain = usd(run.equity - run.initial_cash, true), minutes = Math.round(paperMinutes(run));
  const broke = !paperOn() && /^(Disconnected|Error)$/.test(paper() && status.research.phase) && paperEnd(), passed = run.source !== "demo" ? `${gain} in ${count(minutes, "minute")}` : run.strategy_label ? `Day ${minutes < DAY_MINUTES ? 1 : 2} of 2` : `${minutes} of ${demoMinutes(run)} minutes`;
  // The strip may tell of real money, so the print itself says what this is.
  return screen({ title: h`<small>Play money</small> ${usd(run.equity)}`, plain: usd(run.equity).padStart(9, "$"), lines: paperOn() ? [passed, paperRule(run)] : [gain, broke, ...barred, choice || paperRule(run)],
    acts: [!paperOn() && way], picture: `Play money from ${usd(run.initial_cash)} to ${usd(run.equity)}.` });
}

function paperSheet() {
  const run = paperRun(), on = paperOn(), points = run?.equity_history || [], fund = run ? run.strategy_label : chosen("paper")?.profile.name, time = clocks(points.map(point => ms(point.at)));
  return ["Play money", h`${run && lines([
      ["Now", usd(run.equity)], ["State", on ? "running" : paperEnd()], ["Rule", paperRule(run)], ["Started with", usd(run.initial_cash)], ["Result", usd(run.equity - run.initial_cash, true)],
      ["Time", points.length > 0 && `${time(ms(points[points.length - 1].at))}${run.source === "demo" ? ", demo time" : ""}`],
      ["Prices", run.source === "demo" ? "made up, the same in every run" : "real quotes, made-up fills"], ["Fills", `${run.fill_count}`],
      ["Closed trades", run.closed_trades > 0 && `${run.wins} of ${run.closed_trades} gained`]])}
    ${status.research?.error && h`<p>${sentence(status.research.error)}</p>`}
    <p>Nothing is sent. ${fund ? "The rule is the same as in live trading, but fills and limits are not" : "Paper has test rules of its own"}, so it says nothing about live trading.</p>
    ${!on && paperForm(run)}
    ${journal?.session?.strategy_profile && journal.session.session_id === run?.session_id && more("used", `Settings of ${paperRule(run)}`, ruleLines(journal.session.strategy_profile))}
    ${journal?.fill_count > 0 && more("fills", journal.fill_count > journal.fills.length ? `Latest ${journal.fills.length} fills` : "All trades", table(["Time", "Trade", "Result"], paperTrades(on)))}
    ${points.length > 1 && more("values", "The curve in numbers", table(["Time", "Play money"], points.map(point => [time(ms(point.at)), usd(point.equity)])))}`];
}

function paperForm(run) {
  const value = name => form[`paper-${name}`] ?? PAPER_FIELDS[name], barred = paperBarred();
  return h`<h3>${run ? "Next run" : "Your run"}</h3>
    ${select("paper-source", "Prices", [["demo", "Made up"], ["broker_quotes", "Robinhood quotes", !status.connected]], value("source"), !status.connected && "Connect for Robinhood quotes.")}
    ${rows([["paper/rule", "Rule", chosen("paper")?.label]])}
    <div class="two">${input("paper-initial_cash", "Start with ($)", value("initial_cash"))}${input("paper-trade_cash", "Per trade ($)", value("trade_cash"))}</div>
    ${barred.length ? h`<p>${barred.join(". ")}.</p>` : row(startPaper("Start"))}`;
}

function paperTrades(on) {
  const pairs = [], open = {};
  for (const fill of [...journal.fills].reverse()) {
    if (fill.side === "buy") pairs.push(open[fill.key] = { ...fill, at: ms(fill.filled_at) });
    else if (open[fill.key]) Object.assign(open[fill.key], { sold: ms(fill.filled_at), for: fill.price, gain: fill.realized_pnl });
  }
  const time = clocks(pairs.map(pair => pair.at));
  return pairs.map(pair => [time(pair.at), `${shares(pair.quantity)} ${pair.key.split(":")[1]} at ${usd(pair.price)}${pair.sold ? `, sold ${span(pair.sold - pair.at)} later at ${usd(pair.for)}` : ""}`,
    pair.sold ? usd(pair.gain, true) : on ? "held" : "not sold"]);
}
