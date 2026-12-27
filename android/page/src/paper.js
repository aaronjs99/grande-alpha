// ---------- Paper: virtual money only, in a colour of its own ----------
const PAPER_FIELDS = { source: "demo", initial_cash: "1000", trade_cash: "100" };

function paperPage() {
  const run = paper() || saved(), on = paperOn(), demo = run?.source === "demo", phase = paper() && status.research.phase;
  if (!run) return h`<h1 tabindex="-1">Paper demo</h1>
    <p>Virtual money, no broker, nothing sent. It shows how GRANDE works, not what it would earn: paper uses test rules of its own.</p>${paperForm("Start paper demo")}`;
  const gain = run.equity - run.initial_cash;
  return h`<h1 tabindex="-1">${usd(run.equity)} virtual</h1>
    <p>${Math.abs(gain) < .005 ? "The same as" : `${usd(Math.abs(gain))} ${gain < 0 ? "less" : "more"} than`} the ${cap(run.initial_cash)} it started with. ${on ? "Running." : phase === "Error" ? sentence(status.research.error) : `${phase || "Ended"}, saved on this phone.`}</p>
    <p class="note virtual">${demo ? "Synthetic: random, made-up prices, the same in every run." : "Virtual fills at real quotes, without fees or liquidity."} Paper uses test rules of its own, so its results say nothing about a live session.</p>
    <div class="split"><div>${chart(run)}</div><div>${trades(run, on)}</div></div>
    ${!on && h`<h2>New paper run</h2>${paperForm("Start a new run")}`}`;
}

/** The journal remembers the last run after the app was closed, but not its curve. */
const saved = () => journal?.session && { ...journal.session, equity: journal.session.equity ?? journal.session.cash, equity_history: [] };

function paperForm(start) {
  const value = name => form[`paper-${name}`] ?? PAPER_FIELDS[name];
  const sources = [["demo", "Synthetic demo"], ["broker_quotes", "Current broker quotes", !status?.connected]];
  return h`${select("paper-source", "Price source", sources, value("source"), !status?.connected && "Broker quotes need a connection to Robinhood.")}
    <div class="two">${input("paper-initial_cash", "Starting amount ($)", value("initial_cash"))}${input("paper-trade_cash", "Amount per entry ($)", value("trade_cash"))}</div>
    ${!canConnect() && h`<p>${live() ? "Paper cannot run beside live trading. Press STOP first." : "Decide about the interrupted live session on the Today page first."}</p>`}
    ${row(button("paperStart", busy === "paperStart" ? "Starting…" : start, { kind: "go", off: !canConnect() }))}`;
}

/** The virtual equity over demo time; the slider under it reads any moment. */
function chart(run) {
  const points = run.equity_history.map(point => [ms(point.at), +point.equity]), start = +run.initial_cash;
  if (points.length < 2) return null;
  const at = Math.min(form.moment ?? points.length, points.length - 1), [moment, value] = points[at];
  const first = points[0][0], range = Math.max(points[points.length - 1][0] - first, 30 * MINUTE), gains = points.map(point => point[1] - start);
  const rough = Math.max(start * .001, ...gains.map(gain => Math.abs(gain) / 2)), ten = 10 ** Math.floor(Math.log10(rough));
  const step = ten * [1, 2, 5, 10].find(factor => factor * ten >= rough);
  const top = Math.max(1, Math.ceil(Math.max(...gains) / step)) * step, bottom = Math.min(-1, Math.floor(Math.min(...gains) / step)) * step;
  const x = time => ((time - first) / range * 100).toFixed(2), y = gain => ((top - gain) / (top - bottom) * 100).toFixed(2);
  const grid = Array.from({ length: Math.round((top - bottom) / step) + 1 }, (_, i) => top - i * step);
  return h`<h2>Virtual equity</h2><p><b>${usd(value)}</b> at ${clock(moment, NEW_YORK)}${run.source === "demo" && " demo time"}</p>
    <div class="plot"><div class="levels" aria-hidden="true">${grid.map(gain => h`<span style="top:${y(gain)}%">${(start + gain).toLocaleString("en-US", { maximumFractionDigits: 2 })}</span>`)}</div>
      <div class="curve"><svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="Virtual equity from ${usd(start)} to ${usd(run.equity)}">
        ${grid.map(gain => h`<path class="${Math.abs(gain) < step / 2 ? "start" : "grid"}" d="M0 ${y(gain)}H100"/>`)}<path class="equity" d="M${points.map(([time, value]) => `${x(time)} ${y(value - start)}`).join("L")}"/></svg>
        <i style="left:${x(moment)}%;top:${y(value - start)}%"></i></div></div>
    <input class="moment" id="moment" style="width:calc((100% - 3.4rem)*${x(points[points.length - 1][0]) / 100} + 24px)" type="range" min="0" max="${points.length - 1}" value="${at}" aria-label="Moment of the run" aria-valuetext="${clock(moment, NEW_YORK)}, ${usd(value)}">
    <p class="small">The dashed line is the virtual start.</p>
    ${more("values", "Chart as a table", table(["Time", "Virtual equity"], points.map(([time, value]) => [clock(time, NEW_YORK), usd(value)])))}`;
}

function trades(run, on) {
  const pairs = [], open = {};
  for (const fill of [...journal?.fills || []].reverse()) {
    if (fill.side === "buy") pairs.push(open[fill.key] = { ...fill, at: ms(fill.filled_at) });
    else if (open[fill.key]) Object.assign(open[fill.key], { sold: ms(fill.filled_at), for: fill.price, gain: fill.realized_pnl });
  }
  const more = journal?.fill_count > journal?.fills.length;
  return h`<h2>Virtual trades</h2><p>${count(run.fill_count, "fill")}${run.closed_trades ? `. ${run.wins} of ${count(run.closed_trades, "closed trade")} gained` : ""}. ${more && "The latest 100 fills are listed."}</p>
    <ol class="line paper">${pairs.map(pair => h`<li data-k="fill ${pair.number}" class="${pair.sold || !on ? "see" : "hold"}"><time class="at">${short(pair.at)}</time><div class="sp"><span class="dot ${pair.sold ? "" : "buy"}"></span></div>
      <div class="tx"><b>Bought ${shares(pair.quantity)} ${pair.key.split(":")[1]}</b><p>At ${usd(pair.price)}. ${pair.sold ? h`Sold ${span(pair.sold - pair.at)} later at ${usd(pair.for)}, <span class="nb">${usd(pair.gain, true)}</span>` : "Still held"}</p></div></li>`)}</ol>`;
}
