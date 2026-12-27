// ---------- Today: real money only. The line runs from the opening of the exchange to its close ----------
const GAP = 7 * MINUTE;  // The slowest allowed rhythm is six minutes; after a longer silence nothing was recorded.

function today() {
  const { title, text, alarm } = situation();
  return h`<h1 tabindex="-1">${title}</h1><p class="${alarm && "note"}">${text}</p>
    ${status?.control_record === "missing" && introduction()}
    ${ended() && resumption()}
    ${uncertain() && row(button("lookUp", "Resolve the order", { kind: "go" }))}
    ${unmanaged() && h`${row(link("live", "Approve a new time", "go"))}<p>GRANDE manages it again under a new approval${heldElsewhere() && " for that account"}. If you sell it yourself in the Robinhood app, GRANDE cannot trade this account until Robinhood holds the recorded number of shares again.</p>`}
    ${live() && day?.loss && !day.loss.today && row(clearPause())}
    ${paperOn() ? h`${row(link("paper", "Show the paper run", "go"))}<p>Today's real trades are shown again when it has ended.</p>`
      : day && h`${live() && permissions(true)}<div class="split"><div>${line()}</div><div>${limits()}</div></div>${!live() && !ended() && permissions()}`}`;
}

const introduction = () => h`<div class="note calm"><p>GRANDE buys and sells TQQQ and SQQQ by itself in your own Robinhood account, within limits that you approve.</p>
  <p>${EDGE}</p><p>${ONE_DEVICE}</p></div>`;

const clearPause = () => button("clearPause", "Clear the loss pause");

/** Android may pause the app or hide its alarms; urgent while real money is traded. */
function permissions(urgent) {
  const restricted = device.battery_restricted, battery = restricted || device.battery_unrestricted === false, alarms = device.notifications_allowed === false;
  return (battery || alarms) && h`<div class="note ${!urgent && "calm"}">
    ${(restricted || alarms) && !live() && h`<p><b>No live session can start yet.</b></p>`}
    ${battery && h`<p><b>${restricted ? "Android's battery setting for GRANDE is Restricted, which stops the checks." : "Android may stop the checks."}</b> ${ASLEEP}</p>${row(button("battery", restricted ? "Change the battery setting" : "Allow unrestricted battery use"))}`}
    ${alarms && h`<p><b>GRANDE's notifications are off, or its alerts are silent.</b> You could miss that trading ended by itself, and STOP may be missing from the notifications. Allow both kinds, Session and Alerts, and let Alerts make a sound.</p>${row(button("notifications", "Allow notifications"))}`}</div>`;
}

const savedTerms = () => day?.limits && `at most ${cap(day.limits.max_order_usd)} per order, no purchase once it holds ${cap(day.limits.max_exposure_usd)}, ${
  day.approval.expires_at ? `until ${when(ms(day.approval.expires_at))}` : "without an end"}`;

const resumption = () => h`<h2>Continue the saved session</h2>
  <p>GRANDE checks its approval, the account and unresolved orders again and then goes on trading real money${savedTerms() && `: ${savedTerms()}`}. STOP ends the session for good.</p>
  <p>${ONE_DEVICE}</p>${permissions(true)}
  ${wordField("resume", "RESUME", "", "Continue the saved session")}`;

function limits() {
  const { used, limits: most } = day;
  if (!used || !most || !(live() || used.orders)) return null;
  const meter = (name, now, max, show, next = 0) => h`<li><span>${name}</span><b>${now >= max ? `${show(now)}. Buying stopped at ${show(max)}, sales still run`
      : `${show(now)} of ${show(max)}${now + next > max ? ". Too little left to buy a full order, sales still run" : ""}`}</b>
    <i class="${now >= max * .8 && "near"}"><i style="width:${Math.min(100, now / max * 100)}%"></i></i></li>`;
  return h`<h2>Today against your limits</h2><ul class="use">${meter("Orders", used.orders, most.max_orders, n => n)}${meter("Traded", used.traded, most.max_daily_notional_usd, cap, most.max_order_usd)}</ul>
    ${terms([["Buys until it holds", cap(most.max_exposure_usd)], ["Daily loss stop", `${cap(most.max_daily_loss_usd)}${day.loss?.today ? `, reached at ${short(ms(day.loss.at))}` : ""}`]])}
    <p class="small">These limits hold back buying; sales can still run. A reply from Robinhood is not proof of a fill. ${ROBINHOOD}</p>`;
}

function line() {
  const now = ms(day.now), rows = lineRows(), key = { see: "Watching", hold: "Holding", left: "Held, no checks", idle: "Not recorded" };
  return h`${elsewhere(now) && h`<p class="small">The line shows New York time. It is ${clock(now, NEW_YORK)} there and ${clock(now)} here.</p>`}
    <ol class="line" aria-label="Today at the exchange, New York time">${rows.map(drawRow)}</ol>
    <div class="key">${rows.some(row => row.ticks.length) && h`<span><i class="tick"></i>Checks</span>`}${Object.keys(key).filter(look => rows.some(row => row.look === look)).map(look => h`<span><i class="${look}"></i>${key[look]}</span>`)}</div>
    ${day.checks.length > 0 && more("checks", day.checks.length > 200 ? "The latest 200 results of checks" : "Every check today", table(["Time", "Result", "Checks"],
      day.checks.slice(-200).reverse().map(check => [`${short(check.from)} to ${short(check.to)}`, said(check), check.count])))}`;
}

/** The stretches in which checks were recorded. */
function watched() {
  const runs = [], now = ms(day.now);
  for (const check of day.checks) {
    const last = runs[runs.length - 1], { from, to } = check;
    if (last && from - last.to <= GAP) last.to = to; else runs.push({ from, to });
  }
  const last = runs[runs.length - 1];
  if (live() && last && now - last.to <= GAP) last.to = now;
  return runs;
}

/** What happened and what comes next, in order of time. Each row knows how the line below it looks. */
function lineRows() {
  const [now, open, close, again] = [day.now, day.opens_at, day.closes_at, day.next_opens_at].map(ms);
  const rows = [], runs = watched(), groups = grouped(day.orders);
  const add = (at, title, text, dot) => rows.push({ at, title, text, dot, key: `${title} ${at}` });
  if (open) {
    const missing = !runs.length || runs[0].from - open > GAP;
    add(open, now < open ? "Market opens" : "Market opened", now < open ? when(open)
      : `${date(open)}. ${missing && now - open > GAP ? `Not recorded ${runs.length ? `until ${short(runs[0].from)}` : "since"}.` : ""}`, "cap");
    add(close, now < close ? "Market closes" : "Market closed", now < close && `${elsewhere(close) ? `${time(close)}. ` : ""}${live() && heldText() ? "What is held stays overnight." : ""}`, "cap");
  }
  if (!open || now >= close) add(again, "Market opens again", `${when(again)}, in ${span(again - now)}`, "todo");
  runs.forEach((run, i) => {
    const next = runs[i + 1];
    if (run.from - open > GAP) add(run.from, i ? "Checks went on" : "Checks began");
    if (next || Math.min(now, close) - run.to > GAP) add(run.to, "Last check", `Not recorded ${next ? `until ${short(next.from)}` : "since"}.`, "warn");
  });
  const end = ms(day.approval?.expires_at);
  if (live() && end > now && end < close) add(end, "Your approval ends", `${elsewhere(end) ? `${time(end)}. ` : ""}Holdings stay. GRANDE sells nothing after this.`, "todo");
  for (const order of groups) add(order.at, ...told(order));
  for (const { at, to, check } of interruptions()) add(at, CHECKS[check.status], `${sentence(why(check.reasons))} Last at ${short(to)}.`, "warn");
  rows.push({ at: now, now: true, key: "now", dot: "" });
  rows.sort((a, b) => a.at - b.at || (a.now ? 1 : b.now ? -1 : 0));

  const signed = order => order.side === "buy" ? order.quantity : -order.quantity;
  const net = until => groups.reduce((sum, order) => sum + (order.quantity && order.at <= until ? signed(order) : 0), 0);
  const before = day.held.reduce((sum, item) => sum + item.quantity, 0) - net(now);  // Held since an earlier day.
  const perMinute = Math.min(1.1, Math.max(.6, (innerHeight - 420) / 390));
  return rows.map((entry, i) => {
    const to = rows[i + 1]?.at ?? entry.at, middle = (entry.at + to) / 2, seen = runs.some(run => run.from <= middle && middle <= run.to);
    const outside = !open || middle < open || middle > close || !rows[i + 1];
    const look = outside ? "end" : middle >= now ? "todo" : before + net(middle) > 1e-6 ? seen ? "hold" : "left" : seen ? "see" : "idle";
    const height = outside ? 0 : (to - entry.at) / MINUTE * perMinute * (look === "todo" ? .5 : 1);
    return { ...entry, look, height, ticks: look === "todo" || outside ? [] : ticks(entry.at, to, open) };
  });
}

/** Orders of one kind that follow each other within ten minutes make one row. */
function grouped(orders) {
  const groups = [];
  for (const order of orders) {
    const at = ms(order.at), dollars = order.quantity ? order.quantity * order.price : order.dollars, last = groups[groups.length - 1];
    if (last && ["symbol", "side", "state"].every(name => last[name] === order[name]) && at - last.to <= 10 * MINUTE)
      Object.assign(last, { to: at, number: last.number + 1, quantity: last.quantity + order.quantity, dollars: last.dollars + dollars });
    else groups.push({ ...order, at, to: at, dollars, number: 1 });
  }
  return groups;
}
function told({ side, symbol, state, quantity, dollars, number, to, reasons }) {
  const what = `${side} ${symbol}`, about = `About ${usd(dollars)}.`;
  if (state === "filled") return [`${side === "buy" ? "Bought" : "Sold"} ${shares(quantity)} ${symbol}`,
    `${usd(dollars)} at ${usd(dollars / quantity)}${number > 1 ? `, in ${number} orders until ${short(to)}` : ""}. ${sentence(why(reasons))}`, side];
  return {
    open: [`Order sent: ${what}`, `${about} No fill is recorded yet.`],
    ended: [`Order ended unfilled: ${what}`, about],
    absent: [`Recorded as absent: ${what}`, `${about} It still counts toward today's limits.`],
    unknown: [`Order without an answer: ${what}`, `${about} GRANDE cannot know whether Robinhood received it.`, "warn"],
  }[state];
}

/** Each kind of interruption of four minutes or more is one row, at its first time; the ticks and the table keep every check. */
function interruptions() {
  const kinds = {};
  for (const check of day.checks) if (weight(check) && check.to - check.from >= 4 * MINUTE)
    (kinds[said(check)] ||= { at: check.from, check }).to = check.to;
  return Object.values(kinds);
}

/** One tick for each five minutes with a check, as heavy as the most telling one. */
function ticks(from, to, open) {
  const marks = [];
  for (let at = open; at < to; at += 5 * MINUTE) {
    if (at < from) continue;
    const hits = day.checks.filter(check => check.from < at + 5 * MINUTE && check.to >= at).map(weight);
    if (hits.length) marks.push(h`<i class="${hits.includes("b") ? "b" : hits.includes("w") && "w"}" style="top:calc(12px + ${(at - from) / (to - from) * 100}%)"></i>`);
  }
  return marks;
}

const drawRow = ({ at, now, title, text, dot, key, look, height, ticks }) => h`<li data-k="${key}" class="${look} ${now && "now"}" style="min-height:${Math.round(height)}px">
  <time class="at">${short(at)}</time><div class="sp">${ticks}<span class="dot ${dot}"></span></div><div class="tx">${now ? nowText() : h`<b>${title}</b>${text && h`<p>${text}</p>`}`}</div></li>`;

function nowText() {
  const cycle = status?.last_cycle || {}, [now, open, close] = [day.now, day.opens_at, day.closes_at].map(ms);
  const closes = open && now >= open && now < close && `Market closes in ${span(close - now)}.`;
  if (live() && status.phase === "Running" && unseen() <= GAP) return h`<b>${!cycle.status ? "No check reported yet"
      : status.data_coverage?.collecting_prices && /NO_TICKET|HOLDING/.test(cycle.status) ? "Collecting 30 minutes of QQQ prices" : cycle.status === "NO_TICKET" && status.data_coverage?.market_history_ready === false ? "No usable prices of QQQ" : cycle.submitted ? `Order sent: ${cycle.order.text}` : CHECKS[cycle.status] || "Strategy check completed"}</b>
    <p>${sentence(why(cycle.reasons))} ${advice(cycle)} ${capital(count(day.poll_seconds, "second"))} between checks. ${closes}</p>`;
  const market = !open ? "The exchange is closed today" : now < open ? `Market opens in ${span(open - now)}` : now < close ? closes.slice(0, -1) : "The exchange is closed";
  return h`<b>${market}</b>${live() ? unseen() <= GAP && h`<p>GRANDE waits.</p>` : !interrupted() && !uncertain() && !heldText() && row(link("paper", "Try the paper demo", !day.limits && "go"), link("live", "Set up live trading"))}`;
}
