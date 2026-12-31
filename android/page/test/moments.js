// Moments of the made-up engine that no situation of the demo shows by itself: imagine() runs in the browser and answers with [name, what phone_view.view is asked, what the demo's judge says].
const NOTES = {  // What _rule_state in live_data.py can say of a rule, with the notes that come with it.
  collecting: ["Collecting 30 minutes of prices"], warming: ["Building the opening range"], later: ["This rule only buys in the last half hour"], ready: [""], no_prices: ["No fresh QQQ price", "The QQQ quote is too wide"],
  not_today: ["Missed the opening price. This rule waits for the next trading day", "Missed the opening price. TQQQ will be sold within 12 minutes without a signal", "Missed the opening price. TQQQ will be sold now"],
};

/** Everything a rule can say, now or for ten minutes, and `number` moments in which several things come together by chance. */
function imagine([scene, NOTES, number, seed]) {
  const found = [], start = GrandeHost.asked;
  const judge = (name, change) => {
    const asked = JSON.parse(start);
    change(...asked);
    const { told, day, android } = GrandeHost.view(...JSON.parse(JSON.stringify(asked)));
    found.push([`${scene}: ${name}`, asked, { told, day, android }]);
  };
  const mine = cycle => Object.keys(cycle?.holdings || {})[0] || "TQQQ";
  const notes = Object.entries(NOTES).flatMap(([state, notes]) => notes.map(note => [state, note.replace("TQQQ", mine(JSON.parse(start)[0].last_cycle))])), since = (cycle, minutes) => ago(cycle.at, minutes);
  /** What a rule in this state has no price or signal of, and which holdings nobody can sell. */
  const lack = (status, state, note, minutes, unsold, warmup = 31) => {
    const cycle = status.last_cycle, lacks = state === "ready" || state === "later" ? [] : state === "no_prices" ? ["signal", "QQQ"] : ["signal"];
    Object.assign(status.data_coverage, { rule_state: state, rule_note: note, warmup_minutes: warmup });
    cycle.without = Object.fromEntries([...unsold.map(name => [name, "QUOTE_NOT_EXECUTABLE"]), ...lacks.map(name => [name, ""])].map(([name, cause]) => [name, [since(cycle, minutes), cause]]));
  };
  const without = ({ last_cycle: cycle }) => Object.assign(cycle, { status: "HOLDING_WITHOUT_DATA", reasons: [`${mine(cycle)}: 3 of 45 minutes`] }), approve = ({ approval, now }, from, until) => Object.assign(approval, { starts_at: ago(now, -from), expires_at: until === null ? null : ago(now, -until) });
  if (JSON.parse(start)[0].data_coverage && !JSON.parse(start)[2].night_order) for (const [state, note] of notes) for (const minutes of [0, 10]) for (const unsold of [[], [mine(JSON.parse(start)[0].last_cycle)]]) {
    const name = `${state} "${note}" for ${minutes} minutes, ${unsold} unsold`, change = status => { without(status); lack(status, state, note, minutes, unsold); };
    judge(name, change);
    // An approval that ends before the sale, and one that has not begun or has only just begun.
    if (/12 min|No fresh/.test(note)) for (const [from, until, checked = 0] of [[-60, 11], [30, 60], [-4, 60], [-5.8, 60, 5.9], [1500, 60]])
      judge(`${name}, approved from ${from} to ${until}, checked ${checked} minutes ago`, (status, last, day) => { if (checked) status.last_cycle.at = ago(day.now, checked); change(status); approve(day, from, until); });
  }

  const draw = () => { seed = seed + 0x6D2B79F5 >>> 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 2 ** 32; };
  const pick = list => list[Math.floor(draw() * list.length)], some = chance => draw() < chance;
  /** What a check can come to, with its reasons; they name the fund that is held. */
  const CYCLES = symbol => [["HOLDING_WITHOUT_DATA", [`${symbol}: 3 of 45 minutes`]], ["HOLDING_WITHOUT_DATA", [`${symbol}: 43 of 90 minutes`]], ["RISK_BLOCKED", [`${symbol}: ORDER_RATE_LIMIT`]], ["RISK_BLOCKED", ["ORDER_RATE_LIMIT"]], ["RISK_BLOCKED", [`${symbol}: QUOTE_NOT_EXECUTABLE`]], ["RISK_BLOCKED", [`${symbol}: The broker refused to check this order`]],
    ["RISK_BLOCKED", ["NIGHT_ORDER_WAS_NOT_TAKEN"]], ["RISK_BLOCKED", ["NIGHT_PAUSE"]], ["RISK_BLOCKED", ["ORDER_OR_DAILY_CAP"]], ["RISK_BLOCKED", ["ONE_SHARE_OVER_LIMIT"]], ["NO_TICKET", [`${symbol}: BOUGHT_IN_THE_DAY`]], ["READ_UNAVAILABLE", []], ["READ_UNAVAILABLE", ["Robinhood get_equity_quotes timed out after 20s; it is safe to try again"]], ["WAITING_ON_DATA", []], ["RESPONSE_RECORDED", []], ["BUSY", []], ["BELOW_MINIMUM", []]];
  /** An open order ends every check before the engine looks at a price. */
  const WAITING = [["WAITING_ON_ORDER", ["TQQQ buy is queued"]], ["WAITING_ON_ORDER", ["TQQQ buy is partially_filled"]], ["WAITING_ON_ORDER", ["NIGHT_ORDER_STAYS_OPEN", "TQQQ buy is queued"]], ["READ_UNAVAILABLE", []], ["RESPONSE_RECORDED", []], ["BUSY", []]];
  /** Each with its chance and with what has to be there. */
  const CHANGES = [
    ["another state of the rule", .6, ({ data_coverage, last_cycle }) => data_coverage && last_cycle?.at, status => lack(status, ...pick(notes), pick([0, 3, 4.9, 10]), Object.keys(status.last_cycle.holdings || {}).filter(() => some(.2)), pick([30, 31, 61]))],
    ["another check", .6, ({ running, last_cycle }, last, { orders }) => last_cycle?.at && !(running && orders.some(({ state }) => /open|unknown|over/.test(state))), ({ last_cycle: cycle }, last, day) => {
      [cycle.status, cycle.reasons] = pick(day.night_order ? WAITING : CYCLES(mine(cycle)));
      if (cycle.status === "READ_UNAVAILABLE") cycle.unread_since = since(cycle, pick([0, 3, 8]));
      if (/ORDER$|RECORDED/.test(cycle.status)) cycle.order = { text: "buy TQQQ, about $20.00", at: since(cycle, pick([0, 1, 4, 6])) };
    }],
    ["another approval", .4, (status, last, day) => day.approval, (status, last, day) => approve(day, pick([-60, 30, -4, -5.8, 1500]), pick([null, 11, 60, 400, 1400, 9000]))],
    ["a slow clock", .15, status => status.data_coverage, status => { status.data_coverage.clock_slow = true; }],
    ["all orders used", .15, (status, last, day) => day.used, (status, last, day) => { day.used.orders = 99; }],
    ["a loss limit", .15, () => true, (status, last, day) => { const today = some(.5); day.loss = { at: ago(day.now, today ? 30 : 4300), today, paused: !today || some(.6), until: null }; }],
    ["a later moment", .15, () => true, (status, last, day, device, known) => { known.now = day.now = ago(known.now, -pick([2, 6.5, 8, 150])); }],
    ["a limited battery", .1, () => true, (status, last, day, device) => Object.assign(device, { battery_unrestricted: false, battery_restricted: some(.5) })],
    ["no alarms", .1, () => true, (status, last, day, device) => { device.notifications_allowed = false; }],
    ["no answer yet", .1, () => true, (status, last, day, device, known) => { known.seen = null; }],
    ["a STOP nobody confirmed", .1, () => true, (status, last, day, device, known) => { known.stopped = true; }],
    ["a holding in another account", .1, () => true, status => { status.held = [...status.held || [], pick(["0.328200 TQQQ", "2.000000 SQQQ"])]; }],
    ["an order left behind", .1, () => true, (status, last, day) => Object.assign(status, { order_unresolved: true, order_side: pick(["buy", "sell", null]), held: some(.5) ? [] : status.held || [], order_open: some(.5), order_over: false, night_order: some(.4) ? { text: "buy 1 TQQQ at $84.35", until: ago(day.now, -300) } : null })],
    ["an end by itself", .2, ({ running, stopping, worker_reachable }) => running === false && !stopping && worker_reachable !== false, status => Object.assign(status, { phase: "Error", error: pick([
      "Robinhood lists an open order that is not in GRANDE's records (TQQQ buy). Let it finish or cancel it in the Robinhood app, then start again", "Robinhood place_equity_order timed out after 20s; the remote outcome is unknown"]) })],
    ["just stopped", .1, () => true, (status, last, day) => { status.stopped_at = ago(day.now, .1); }],
    ["a night order at another point", .4, (status, last, day) => day.night_order, (status, last, day) => Object.assign(day.night_order, { asked: some(.5) ? ago(day.now, pick([1, 6])) : null, waits_until: ago(day.now, pick([-1, 1])) })],
    ["a result of several days", .1, (status, last, day) => day.today, (status, last, day) => { day.today = { usd: 1.234, since: some(.5) ? "2027-01-08" : null, unsure: some(.7) }; }],
    ["no prices of the funds", .1, status => status.money, status => { status.money.prices = {}; }],
    ["figures of another account", .1, status => status.money, status => { status.money.account = "999"; }],
  ];
  for (let n = 0; n < number; n++) {
    const now = CHANGES.filter(([, chance, able]) => some(chance) && able(...JSON.parse(start)));
    judge(now.map(([name]) => name).join(" and "), (...asked) => { for (const [, , , change] of now) change(...asked); });
  }
  return found;
}

module.exports = { NOTES, imagine };
