// ---------- Activity: what was bought and sold, and what came of it ----------

let earlier, grouping = "month";  // Orders of earlier days, as far as they were read: { orders, more, upTo }.

READS.activity = async () => {
  const { orders = [], last_order_at: last } = day || {}, upTo = `${orders[0]?.at} ${last}`;  // Another day or another order makes them old.
  if (shown === "activity" && earlier?.upTo !== upTo) earlier = { orders: [], upTo, ...await ask("app_orders", { before: orders[0]?.at || new Date(now()).toISOString() }).catch(() => ({ upTo: "" })) };
  const by = grouping;
  if (shown === "activity/results" && last && !reports[by]?.totals) reports[by] = await ask("app_trade_report", { by, download: false }).catch(error => ({ refused: error.message }));
};
const activity = body => ({ title: "Activity", tabs: [["activity", "Orders"], ["activity/results", "Results"]], aside: true, body });
/** Why nobody can say what was bought and sold. */
const unread = (reason = !day ? "GRANDE does not answer" : day.unread) => reason && activity(card({ title: "Records unreadable", text: sentence(reason) }));

/** "12:20 to 12:40 PM" */
const between = (from, to, start = clock(from), end = clock(to)) => start === end ? end : `${start.slice(-2) === end.slice(-2) ? start.slice(0, -3) : start} to ${end}`;
/** What the engine said of a check: ["Order held back", "loss limit"]. */
const saidOf = check => check.said.split(/: (.*)/);
/** When nobody checked today, and what held GRANDE back for four minutes or more: one line for each, at its last time. */
function pauses() {
  const kinds = {}, stretches = [], line = (at, title, small) => ({ at, html: row({ icon: "clock", look: "later", title, small: cut(small) }) });
  for (const { status, said, from, to } of day.checks) {
    const last = stretches[stretches.length - 1];
    if (last && last.said === said && ms(from) - ms(last.to) <= 7 * MINUTE) last.to = to; else stretches.push({ status, said, from, to });  // After more it is a gap.
  }
  for (const stretch of stretches) if (/BLOCKED|UNAVAILABLE|WAITING|SETTLING|WITHOUT|NOT_VALID/.test(stretch.status) && ms(stretch.to) - ms(stretch.from) >= 4 * MINUTE) (kinds[stretch.said] = kinds[stretch.said] || []).push(stretch);
  return [...day.gaps.map(([from, to]) => line(ms(from), "No checks", to ? between(from, to) : `Since ${clock(from)}`)), ...Object.values(kinds).map(times => {
    const last = times[times.length - 1], [what, reason] = saidOf(last), from = ms(last.from), to = ms(last.to), refusal = /refused/.test(reason), cause = reason && !refusal && capital(reason);
    return line(from, refusal ? "Order refused" : /loss limit/.test(reason) ? "Not bought" : what,
      [cause, times.length > 1 ? `${times.length} times, last ${cause ? `until ${clock(to)}` : between(from, to)}` : cause ? `until ${clock(to)}` : between(from, to)].filter(Boolean).join(", "));
  })];
}
const cut = text => h`<span class="cut">${text}</span>`;

PAGES.activity = () => {
  const orders = grouped(day?.orders || []), open = orders.filter(({ state }) => /open|unknown/.test(state)), line = order => ({ at: order.at, html: orderRow(order, cut([clock(order.at), order.reasons].filter(Boolean).join(", "))) });
  if (unread()) return unread();
  const today = [...orders.filter(order => !open.includes(order)).map(line), ...pauses()].sort((a, b) => b.at - a.at), groups = [["Open", open.map(line)], ["Today", today]];
  for (const order of grouped(earlier?.orders || []).filter(({ state }) => state !== "ended")) {  // What was not filled matters for one day.
    const title = date(order.at), last = groups[groups.length - 1];
    if (last[0] === title) last[1].push(line(order)); else groups.push([title, [line(order)]]);
  }
  const drawn = groups.filter(([, lines]) => lines.length).map(([title, lines]) => h`${group(title)}${lines.map(({ html }) => html)}`);
  if (!drawn.length && !earlier && day.last_order_at) return activity(LOADING);
  return activity(h`${drawn.length ? drawn : h`<p>No orders yet</p><p class="small">They stand here after the first one.</p>`}${earlier && !earlier.upTo && day.last_order_at && h`<p class="small">Only today's orders are here.</p>`}
    ${acts(earlier?.more && button("earlier", "Earlier"), day.checks.length > 0 && link("activity/checks", "All checks"))}${noted("earlier")}`);
};
SHEETS["activity/order"] = n => {
  const order = grouped([...day?.orders || [], ...earlier?.orders || []]).find(order => order.n === n);
  if (!order) return { title: "Order", body: h`<p>This order is not here any more.</p>` };
  const { state, until: end } = nightOrder(order), some = partly(order), number = order.quantity || order.asked;
  return { title: orderName(order), body: h`<p class="hero">${usd(order.dollars)}</p>${facts([["Time", until(order.at)], ["Shares", some || number && shares(number)],
    ["Price", order.state === "filled" ? usd(order.dollars / order.quantity) : order.limit && `${usd(order.limit)} at ${order.side === "buy" ? "most" : "least"}`], [order.state === "ended" ? "Tries" : "Orders", order.number > 1 && `${order.number}`], ["Result", order.result != null && change(order.result)],
    ["Reason", order.reasons && capital(order.reasons)], ["Market", order.night && "Night"], ["State", state === "cancelling" ? "Being cancelled" : some && order.state === "open" ? "Partly filled" : STATES[order.state]], [state === "waiting" ? "Waits until" : "Can fill until", end && coming(end)]])}` };
};
PAGES["activity/checks"] = () => {
  const checks = [...day?.checks || []].reverse();
  return { title: "Checks", body: h`${checks.length > 200 && h`<p class="small">The latest 200.</p>`}${checks.slice(0, 200).map(check => {
    const [what, reason] = saidOf(check), { from, to } = check;
    return row({ title: what, small: `${between(from, to)}${reason ? `, ${reason}` : ""}`, below: count(check.count, "check") });
  })}${!checks.length && h`<p>No checks today.</p>`}` };
};

/** Results side by side: GRANDE's bar is filled, QQQ's an outline, and all begin at one zero line. The sum has no bars, it would dwarf the others. */
function bars(lines, sum) {
  const both = line => [["GRANDE", line.realized_pnl], ["QQQ", line.qqq_pnl]].filter(([, value]) => value != null), all = [0].concat(...lines.map(line => both(line).map(([, value]) => value))), low = Math.min(...all), wide = (Math.max(...all) - low || 1) / 100;
  const part = (line, look, inside) => h`<b class="${look}">${line.name}</b><div class="${look || "track"}">${inside}</div><div class="${look}">${both(line).map(([who, value]) => h`<div><span class="sr">${who}</span> ${usd(value, true)}</div>`)}</div>`;
  return h`<div class="bars" style="--zero:${-low / wide}%">${lines.map(line => part(line, "", both(line).map(([who, value]) => h`<i class="mark-${who}" style="margin-left:${(Math.min(value, 0) - low) / wide}%;width:${Math.abs(value) / wide}%"></i>`)))}${part(sum, "sum")}</div>`;
}

PAGES["activity/results"] = () => {
  const report = reports[grouping], none = /^GRANDE has not recorded/.test(report?.refused), bad = unread() || report?.refused && !none && unread(report.refused);
  if (bad) return bad;
  if (!day.last_order_at || none || report && !report.groups.length) return activity(h`<p>No result yet</p><p class="small">It comes with the first sale.</p>${told.money?.held?.map(heldRow)}`);
  const any = report || Object.values(reports).find(({ totals }) => totals);  // Another grouping has the same sums, which stay while this one comes.
  if (!any) return activity(LOADING);
  const { totals, notes } = any, compared = totals.qqq_pnl != null, first = notes.join().match(/covered: (\S+)/)?.[1], long = now() - Date.parse(first) > 330 * 1440 * MINUTE;
  const month = (day, parts) => stamp(Date.parse(`${day.slice(0, 7)}-15`), "UTC", { ...parts, year: long ? "numeric" : undefined }), mark = who => h`<i class="mark-${who}"></i>`;
  return activity(h`<p class="small">${first ? `Since ${month(first, { month: "long" })}, after costs` : "After costs"}</p><p class="hero">${usd(totals.realized_pnl, true)}</p>
    ${facts([[h`${mark("GRANDE")}GRANDE`, usd(totals.realized_pnl, true)], [h`${mark("QQQ")}Same money in QQQ`, compared && usd(totals.qqq_pnl, true)]])}${notes.some(text => /too few to judge/.test(text)) && h`<p>Too few trades to judge.</p>`}
    ${!compared && h`${acts(button("compare", busy === "compare" ? "Loading" : "Compare with QQQ", "outlined"))}<p class="small">Loads daily prices from Yahoo. Your trades are not sent.</p>${noted("compare")}`}
    ${seg("grouping", "Results by", [["month", "Month"], ["symbol", "Fund"], ["year", "Year"]], grouping)}
    ${!report ? LOADING : bars([...report.groups].reverse().map(line => ({ ...line, name: grouping === "month" ? month(line.group, { month: "short" }) : line.group })), { ...totals, name: "All" })}
    ${more("notes", "How to read this", [`GRANDE's own orders on this phone.${compared ? " QQQ: the same money on the same days, by closing prices." : ""}`, ...notes].map(text => h`<p>${text}</p>`))}`);
};

Object.assign(DO, {
  earlier: () => run("earlier", async () => {
    const { orders } = earlier, next = await ask("app_orders", { before: orders[orders.length - 1].at });
    earlier = { ...earlier, more: next.more, orders: [...orders, ...next.orders] };
  }),
  grouping(by) { grouping = by; draw(); refresh(true); },
  compare: () => run("compare", async () => { reports = { [grouping]: await ask("app_trade_report", { by: grouping, download: true }) }; }),
});
