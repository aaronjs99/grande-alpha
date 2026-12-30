// ---------- One frame for every page: the words, the picture's place, and what can be done ----------
const scales = document.createElement("canvas").getContext("2d");
/** How wide a title is, in its own size. */
const wide = text => { scales.font = "280 100px Office"; return scales.measureText(text).width / 100 - text.length * .026; };
/** Numbers stay with what they count. */
const joined = line => typeof line === "string" ? line.replace(/(\d) (?=[A-Z]{2})/g, "$1\u00a0") : line;

/** `plain` is the title without its markup: it stands in one line if it can be large there, else its longest word decides its size. */
function screen({ title, plain = title, lines = [], acts = [], foot, picture, details = "Details" }) {
  const flat = !/[gjpqy]/.test(plain), size = plain.length < 3 ? 8.5 : /^[−+$\d]/.test(plain) ? 5.25 : plain.length < 11 ? 4.5 : plain.length < 19 ? 3.75 : 3.125;
  const whole = wide(plain), room = (innerWidth - 48) / (device.font_scale || 1), n = whole * 45 < room ? whole : Math.max(...plain.split(" ").map(wide));
  return h`<div class="say"><h1 tabindex="-1" class="${flat && "flat"}" style="--size:min(${size}rem,${size * 19}px);--n:${n.toFixed(2)}">${title}</h1>${lines.filter(Boolean).map(line => h`<p>${joined(line)}</p>`)}</div>
    <p class="sr">${picture}</p>
    <div class="foot">${foot}<div class="acts">${acts}${details && link(`${shown}/details`, details)}</div></div>`;
}

// ---------- Today: real money only ----------
const today = () => screen({ title: told.words, lines: told.lines, acts: acts(), foot: scale(), picture: spoken() });

/** The two ends of the arc and what the near mountain is, wherever one of them is drawn. */
function scale() {
  const end = ms(day?.approval?.expires_at), closes = ms(day?.closes_at), short = at => clock(at).replace(/\s[AP]M/, ""), near = !paperOn() && day?.prices?.length > 1;
  const middle = [live() && end > now() && end < closes && `Approval ends ${clock(end)}`, near && "QQQ"];
  return closes && (near || !told.free) && h`<div class="scale"><span>${short(ms(day.opens_at))}</span><span>${middle.filter(Boolean).join(", ")}</span><span>${short(closes)}</span></div>`;
}

const clearPause = () => button("clearPause", "Clear pause", { kind: "slip" });
/** Each trouble as Python has written it, and what can be done about it. */
const spelled = (troubles, act = () => "", title) => troubles.map(({ key, words, text }) => h`<div class="trouble"><p>${words === title ? sentence(text.replace(/^[. ]+/, "")) : h`<b>${words}</b>${text}`}</p>${row(act(key))}</div>`);
/** What Android must allow before a session can start: said where one is approved or resumed, and in Details. */
const permissions = () => spelled(android, key => ACTS[key]());
const hindered = () => android.find(({ key }) => key !== "battery");

/** Android ended the app during a session. The owner types the word; the engine checks everything again. */
const resumeSheet = () => ["Resume", h`
  ${lines([["Real money", day?.account && `account ${day.account.slice(-4)}`], ["Rule", ruleNow()], agreed(null, day?.approval)[0]])}<p>${plainly(day?.limits)}</p>
  <p>GRANDE checks everything again first. ${ONE_DEVICE}</p>
  ${permissions()}${wordField("resume", "RESUME", "Resume", { off: !wrong("interrupted") })}`];

/** An order without an answer: first the look at Robinhood, then the owner's word that it is not there. */
function orderSheet() {
  const name = order => `${capital(order.side)} ${order.symbol}, ${order.dollar_amount ? usd(order.dollar_amount) : `${shares(order.quantity)} shares`}`, one = unresolved?.length === 1;
  return [one ? name(unresolved[0]) : "Order without an answer", stuck() || live() ? h`<p>Stop live trading first.</p>` : h`${unresolved ? !unresolved.length && h`<p>${wrong("order") ? "It is in another account. Review that account again." : "There is none."}</p>`
      : h`<p>Nothing trades until it is clear.</p>${row(button("lookUp", "Look it up", { kind: "slip" }))}`}
    ${unresolved?.map(order => h`<div class="trouble" data-k="${order.ref}"><p>${!one && h`<b>${name(order)}</b>, `}${when(ms(order.submitted_at || order.created_at))}</p>
      <p><b>Look into Robinhood's order history first.</b></p>${rows([["live", "It is there", "Approve again"]])}<p>It is not there</p>${wordField("resolve", "RESOLVE", "Record as absent", { extra: order.ref, off: !status.connected })}${!status.connected && h`<p>Connect Robinhood first.</p>`}<small>It still counts for its day.</small>
      ${more(`full-${order.ref}`, "In full", h`<p>After a new approval GRANDE looks for it. It is not recorded as absent if an order or holding there could be this one.</p><p>Reference: ${order.ref}</p>`)}</div>`)}`];
}

/** How much of a limit is used up. Sales go on above it. */
const spent = (used, most, said, what = "") => used > most ? `${said(used)}${what}, only sales after ${said(most)}` : `${said(used)} of ${said(most)}${what}`;
/** The limits as short lines. Without a readable setup there are none. */
const agreed = (limits, approval) => [
  ["Until", approval && (approval.expires_at ? until(ms(approval.expires_at)) : "you press STOP")],
  ...limits ? [["Per order", cap(limits.max_order_usd)], ["Buys up to", ruleNow() !== "Cash" && approval?.can_buy !== false && cap(limits.max_exposure_usd)], ["Per day", `${cap(limits.max_daily_notional_usd)}, ${count(limits.max_orders, "order")}, then only sales`],
    ["No buys after", `${cap(limits.max_daily_loss_usd)} loss`]] : []];

function todaySheet() {
  const { used, limits: most } = day || {}, at = ms(status.last_cycle?.at), working = live() && status.phase === "Running", mine = day?.held.length > 0, [worst] = told.troubles;
  const ends = live() ? agreed(null, day?.approval) : [], together = live() && day?.approval && day.approval.expires_at === day.closes_at && /^open/.test(told.market);
  return [worst?.words || told.held || "Today", h`${spelled(told.troubles, key => ACTS[key]?.(), worst?.words)}
    ${status.control_record === "missing" && h`<p>GRANDE trades TQQQ and SQQQ by itself in your own Robinhood account, within limits that you approve.</p><p>${EDGE}</p><p>${ONE_DEVICE}</p>`}
    ${day && lines([
      ["Held", worst && !told.troubles.some(({ text }) => text.includes(told.held)) && told.held], ["Bought", mine && `${day.since ? time(ms(day.since)) : "on an earlier day"}, for ${paid()}`], ["Worth now", told.held && "see Robinhood"],
      [at ? `Checked ${clock(at)}` : "Last check", working && (at ? told.check : "none yet")], ["Rule", live() && ruleNow()],
      ["Robinhood said", status.last_cycle?.failed?.said], ["Signal", working && told.signal], together ? ["Until", `${time(ms(day.closes_at))}, market close`] : ["Market", told.market], ...together ? [] : ends, ["Time", elsewhere(now()) && time(now())],
      ["Used today", used?.orders > 0 && (most ? `${spent(used.orders, most.max_orders, String, " orders")}; ${spent(used.traded, most.max_daily_notional_usd, cap)}` : `${count(used.orders, "order")}, ${cap(used.traded)}`)],
    ])}
    ${day && events()}
    ${live() && most && more("limits", "Limits", h`${lines([...agreed(most), ["Checks", day.poll_seconds && `every ${count(day.poll_seconds, "second")}`]])}<p>Limits stop buys, not sales. Holdings stay overnight and after the approval ends. Only Robinhood shows real fills.</p>`)}
    ${!live() && permissions()}
    ${day?.checks.length > 0 && more("checks", day.checks.length > 200 ? "Latest 200 checks" : "All checks", table(["Time", "Result", "Checks"],
      day.checks.slice(-200).reverse().map(check => [`${clock(ms(check.from))} to ${clock(ms(check.to))}`, check.said, check.count])))}`];
}

/** What was held, bought and sold today, and when nobody checked; in order of time. */
function events() {
  const list = [...grouped(day.orders).map(order => [order.at, bought(order)]), ...day.gaps.map(([from, to]) => [ms(from), `No checks until ${to ? clock(ms(to)) : "now"}`]),
    ...interruptions().map(({ from, to, said }) => [ms(from), `${said}, until ${clock(ms(to))}`])];
  return list.length > 0 && lines(list.sort(([a], [b]) => a - b).map(([at, text]) => [clock(at), text]));
}

/** Orders of one kind that follow each other within ten minutes make one. */
function grouped(orders) {
  const groups = [];
  for (const order of orders) {
    const at = ms(order.at), dollars = order.state === "filled" ? order.quantity * order.price : order.dollars, last = groups[groups.length - 1];
    if (last && ["symbol", "side", "state"].every(name => last[name] === order[name]) && at - last.to <= 10 * MINUTE)
      Object.assign(last, { to: at, number: last.number + 1, quantity: last.quantity + order.quantity, dollars: last.dollars + dollars });
    else groups.push({ ...order, at, to: at, dollars, number: 1 });
  }
  return groups;
}
function bought({ side, symbol, state, quantity, dollars, number, reasons }) {
  return state === "filled" ? `${side === "buy" ? "Bought" : "Sold"} ${shares(quantity)} ${symbol}, ${usd(dollars)} at ${usd(dollars / quantity)}${number > 1 ? ` in ${number} orders` : ""}${reasons && `: ${reasons}`}`
    : `${capital(side)} ${symbol}, about ${usd(dollars)}: ${{ open: quantity ? `${shares(quantity)} filled, the rest open` : "sent, no fill yet", ended: "unfilled", absent: "absent, still counted", unknown: "no answer; Robinhood may have it" }[state]}`;
}

/** Each kind of interruption of four minutes or more, at its first time. */
function interruptions() {
  const kinds = {};
  for (const check of day.checks) if (/BLOCKED|UNAVAILABLE|WAITING|WITHOUT|NOT_VALID/.test(check.status) && ms(check.to) - ms(check.from) >= 4 * MINUTE) (kinds[check.said] = kinds[check.said] || { ...check }).to = check.to;
  return Object.values(kinds);
}

/** The picture for those who cannot see it. */
function spoken() {
  if (!day || paperOn()) return "";
  const say = (what, spans) => spans.map(([from, to]) => `${what} from ${clock(ms(from))} to ${to ? clock(ms(to)) : "now"}. `);
  return h`${told.market && `Market ${told.market}. `}${say("Held", day.spans)}${say("No checks", day.gaps)}${day.prices?.length > 1 && `QQQ, as GRANDE read it today, from ${usd(day.prices[0][1])} to ${usd(day.prices[day.prices.length - 1][1])}.`}`;
}
