/* The made-up engine of the browser demo, in the place of Android's GrandeHost. The app is built without this file.
   Prices are random steps without any drift and every order pays a cost, so a loss is at least as likely as a gain.
   Answers follow interfaces/phone.py and execution/session_worker.py, with their words; test/judge.py compares what is said about them.
   ?scene=NAME opens a situation; with &seed=NUMBER it is the same each time and its clock stands still; &text=2 doubles the text. */
(() => {
  const query = new URLSearchParams(location.search), still = query.has("seed"), scene = query.get("scene");
  const chance = seed => () => {
    seed = seed + 0x6D2B79F5 >>> 0;
    let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 2 ** 32;
  };
  const random = chance((Number(query.get("seed")) || Math.random() * 2 ** 32) >>> 0);
  const bell = (draw = random) => Math.sqrt(-2 * Math.log(1 - draw())) * Math.cos(2 * Math.PI * draw());
  const MIN = 6e4, STEP = 3e4, GAP = 7 * MIN, ACCOUNT = "5550004821", MASKED = "••••4821", LOST = ": TQQQ holdings differ from the recorded fills. Choose Resolve the order on the Today page";
  const iso = at => new Date(at).toISOString(), no = text => { throw Error(text); };
  const hex = () => Array.from({ length: 64 }, () => (random() * 16 | 0).toString(16)).join("");

  // ---------- One made-up trading day, Monday, January 11, 2027 ----------
  let open = Date.parse("2027-01-11T14:30Z"), next = open + 1440 * MIN, closed = false, rough = 1, push = () => 0, trouble = () => "";
  let now = open - 12 * MIN, level = 1, held, price = { TQQQ: 60 + 30 * random(), SQQQ: 14 + 8 * random() };
  const path = [], quotes = [], close = () => open + 390 * MIN;
  const engine = { life: "none", recorded: "missing", saved: false, running: false, connected: false, generation: 0, phase: "Idle", error: "", account: "", scope: "", approved: "" };
  const ENGINE = {{engine}}, device = { version: ENGINE.version, battery_unrestricted: true, battery_restricted: false, notifications_allowed: true, font_scale: Number(query.get("text")) || 1, dark: null };
  const checks = [], orders = [];
  let last = {}, seen, unconfirmed = false;  // The engine's last answer, when it came, and a STOP that it has not confirmed.
  let cycle = {}, lacks = [], ready = 0, best = 0, cash = 0, loss, poll = 5, terms;
  const RULES = ENGINE.rules, ruleOf = name => RULES.find(rule => rule.profile.name === name), DEFAULT = ruleOf("qqq_momentum").profile;
  const changed = ({ name, parameters }) => JSON.stringify(parameters) !== JSON.stringify(ruleOf(name).profile.parameters);
  const labelOf = profile => `${ruleOf(profile.name).label}${changed(profile) ? ", changed" : ""} v${profile.version}, ${profile.interval_seconds ? `${profile.interval_seconds / 60} min bars` : "quotes"}`;
  const outdated = ({ name, version }) => ruleOf(name)?.profile.version !== version;
  const known = profile => {
    if (outdated(profile)) no(ENGINE.outdated);
    for (const [key, name] of Object.entries(ruleOf(profile.name).settings)) if (!(profile.parameters[key] > 0)) no(`${name}: enter more than 0`);
  };
  /** Python's own refusal, if the value is above the limit that stands in it. */
  const within = (value, refusal) => value > /at most (\d+)/.exec(refusal)?.[1] && no(refusal);
  let setup = {
    schema_version: 2, strategy: DEFAULT,
    scope: { account_number: ACCOUNT, allowed_symbols: [], starts_at: null, expires_at: null, max_order_usd: null, max_exposure_usd: null, max_daily_notional_usd: null, max_daily_loss_usd: null,
      max_orders: null, max_orders_per_minute: null, max_spread_bps: null, max_quote_age_seconds: null, loss_recovery_delay: null, loss_recovery_unit: "manual" },
    allocation_policy: { max_invested_fraction: .8, max_stock_fraction: .6, max_etf_fraction: .2, max_single_stock_fraction: .2, max_sector_fraction: .4, max_gross_leverage_proxy: 1, volatility_floor: .01, max_daily_volatility: .1, min_regime_confidence: .6,
      max_spread_bps: 20, max_signal_age_seconds: 30, max_risk_age_days: 3, max_stock_holding_days: 20, max_etf_holding_days: 2, rebalance_band_fraction: .03 },
    earnings_thresholds: { max_event_age_days: null, max_quote_age_seconds: null, max_spread_bps: null, min_momentum_bps: null, min_surprise_bps: null },
  };
  const example = () => ({ ...setup, strategy: DEFAULT,
    scope: { ...setup.scope, account_number: null, allowed_symbols: [], starts_at: iso(now), expires_at: iso(now + 60 * MIN), max_order_usd: 10, max_exposure_usd: 100, max_daily_notional_usd: 200, max_daily_loss_usd: 5, max_orders: 5, max_orders_per_minute: 1, max_spread_bps: 20, max_quote_age_seconds: 8 },
    earnings_thresholds: { max_event_age_days: 3, max_quote_age_seconds: 8, max_spread_bps: 20, min_momentum_bps: 20, min_surprise_bps: 100 } });
  const worth = () => held ? held.quantity * price[held.symbol] : 0;

  /** Half a minute of the market and, while a session runs, of its checks. */
  function step() {
    now += STEP;
    if (closed || now <= open || now > close()) return;
    const move = bell() * .00035 * rough + push((now - open) / MIN);
    price.TQQQ *= 1 + 3 * move;
    price.SQQQ *= 1 - 3 * move;
    path.push([now, level *= 1 + move]);
    if (engine.running && engine.life === "alive") check();
  }

  function check() {
    const { limits, expires_at, allowed_symbols } = terms;
    if (expires_at && now >= Date.parse(expires_at)) return halt("Error", "The approved time window has ended; review and start a setup that expires later");
    const what = trouble((now - open) / MIN);
    if (what === "silent") return;
    if (what !== "stale" && what?.[0] !== "READ_UNAVAILABLE") quote();
    if (now < Date.parse(terms.starts_at)) return record("NO_TICKET", "Authorization scope expired or not started");
    const sent = orders[orders.length - 1], blind = what === "blind";
    if (/open|unknown/.test(sent?.state) && !Array.isArray(what)) fill(sent);
    const state = judge(blind || what === "stale");
    lacks = [...blind && held ? [[held.symbol, "QUOTE_NOT_EXECUTABLE"]] : [], ...state === "ready" || state === "later" ? [] : [["signal", ""]], ...state === "no_prices" ? [["QQQ", ""]] : []];
    if (Array.isArray(what)) return record(...what);
    if (blind && held) return record("WAITING_ON_DATA", `${held.symbol}: no usable quote`);
    best = Math.max(best, cash + worth());
    if (!lossDay() && best - cash - worth() >= limits.max_daily_loss_usd) loss = { at: now, paused: true };
    const sell = reason => order("sell", held.symbol, Math.min(limits.max_order_usd, worth()), reason);
    if (state !== "ready" && state !== "later") return !held ? record("NO_TICKET") : unseen() < keeps(state) ? record("HOLDING_WITHOUT_DATA", `${held.symbol}: ${unseen()} of ${keeps(state)} minutes`) : sell("DATA_UNAVAILABLE");
    const [move, enough] = state === "later" ? [0] : moved(), want = move > 0 ? "TQQQ" : "SQQQ", size = Math.min(limits.max_order_usd, limits.max_exposure_usd * setup.allocation_policy.max_etf_fraction - worth());
    if (held && (!move || want !== held.symbol)) return sell(move || !setup.strategy.interval_seconds ? "MOVE_TURNED_AROUND" : "RULE_WANTS_CASH");
    if (!move || Math.abs(move) < enough || !allowed_symbols.includes(want) || size < 2) return record("NO_TICKET");
    if (lossDay() || loss?.paused) return record("RISK_BLOCKED", "DAILY_LOSS_STOP");
    if (orders.length >= limits.max_orders || traded() + size > limits.max_daily_notional_usd) return record("RISK_BLOCKED", "ORDER_OR_DAILY_CAP");
    order("buy", want, size);
  }
  /** What the real rule says of itself on such a day: its state, and the reason. */
  function judge(stale) {
    const { name, interval_seconds, parameters: { opening_range_minutes: range } } = setup.strategy, { early, late, kept, warmup } = ruleOf(name);
    const later = range ? range - 31 + interval_seconds / 60 : 0, minute = (now - open) / MIN, collecting = now < ready;
    let [state, note] = stale ? ENGINE.stale : ready > open + 31 * MIN ? collecting && late[0] !== "not_today" ? early[0].slice(1) : late
      : early.filter(([from]) => from <= (collecting ? minute : Math.max(30, minute - later))).pop().slice(1);
    engine.blind = state === "ready" || state === "later" ? 0 : engine.blind || now;
    const left = keeps(state) - unseen();
    if (held && state === "not_today") note = kept.replace(/\S+ will be sold .*/, `${held.symbol} will be sold ${left > 0 ? `within ${left} minute${left > 1 ? "s" : ""} without a signal` : "now"}`);
    engine.coverage = { rule_state: state, rule_note: note, warmup_minutes: warmup + later, strategy: labelOf(setup.strategy) };
    return state;
  }
  /** Whether the rule can still buy before the approval ends: the engine lets it run ahead to know that. */
  const canBuy = end => { const { profile: { name }, early, late } = ruleOf(setup.strategy.name), { scope } = setup, over = loss?.paused || lossDay() || orders.length >= scope.max_orders || traded() + .01 > scope.max_daily_notional_usd; return name !== "cash" && (end > next || !over && (now > open + MIN ? late[0] === "ready" && end > now + 30 * MIN : early.some(([from, state]) => state === "ready" && open + from * MIN < end))); };
  /** Minutes without a signal, and how many the engine keeps a fund without one. */
  const unseen = () => Math.floor((now - engine.blind) / MIN), keeps = state => ENGINE.blind[now < ready && state !== "no_prices" ? 1 : 0];
  /** How far QQQ is from where the rule looks, and from how far it buys: two hours ago, the range after the opening, or the opening. */
  function moved() {
    const { breakout_buffer_bps: edge, opening_range_minutes: range, close_momentum_bps: least, lookback_minutes: back } = setup.strategy.parameters, sure = setup.allocation_policy.min_regime_confidence;
    if (back) return [level / path.find(([at]) => at >= now - back * MIN)[1] - 1, sure * .005];
    if (least) return [Math.abs(level - 1) < least / 1e4 ? 0 : level - 1, 4 * sure * least / 1e4];
    if (!range) return [0];
    const first = path.filter(([at]) => at <= open + range * MIN).map(([, level]) => level), high = Math.max(...first) * (1 + edge / 1e4), low = Math.min(...first) * (1 - edge / 1e4);
    return [level > high ? level / high - 1 : level < low ? level / low - 1 : 0, 4 * sure * edge / 1e4];
  }
  /** QQQ as the engine keeps it for the day: the last price of every three minutes. */
  function quote() {
    const seconds = (now - open) / 1e3, newest = quotes[quotes.length - 1], waves = Math.sin(seconds / 2900 + 4) * 9e-4 + Math.sin(seconds / 1100) * 6e-4 + Math.sin(seconds / 410) * 25e-5;
    const point = [seconds, Math.round(61e3 * level * (1 + waves)) / 100];
    if (newest && newest[0] / 180 >> 0 === seconds / 180 >> 0) quotes[quotes.length - 1] = point; else quotes.push(point);
  }
  const lossDay = () => !!loss && iso(loss.at).slice(0, 10) === iso(now).slice(0, 10);
  const traded = () => orders.reduce((sum, item) => sum + item.dollars, 0);

  function order(side, symbol, dollars, reason) {
    if (now - (orders[orders.length - 1]?.at || 0) < MIN) return record("RISK_BLOCKED", `${side === "sell" ? `${symbol}: ` : ""}ORDER_RATE_LIMIT`);
    orders.push({ at: now, side, symbol, dollars, quantity: null, price: null, state: "open", reasons: reason ? [reason] : [] });
    record("RESPONSE_RECORDED", reason, `${side} ${symbol}, about $${dollars.toFixed(2)}`);
  }
  function fill(item) {
    const buys = item.side === "buy";
    item.price = price[item.symbol] * (buys ? 1.0006 : .9994);
    item.quantity = buys || worth() - item.dollars > 1 ? item.dollars / item.price : held.quantity;
    item.state = "filled";
    cash += (buys ? -1 : 1) * item.quantity * item.price;
    held ||= { symbol: item.symbol, quantity: 0, cost: 0, level };
    const paid = held.cost * item.quantity / held.quantity;
    if (!buys) lots.push({ at: iso(now).slice(0, 10), symbol: item.symbol, pnl: item.quantity * item.price - paid, qqq: paid * (level / held.level - 1) });
    held.cost = buys ? held.cost + item.quantity * item.price : held.cost * (1 - item.quantity / held.quantity);
    held.quantity += (buys ? 1 : -1) * item.quantity;
    if (held.quantity < 1e-6) held = undefined;
  }
  function record(status, reason, text) {
    const reasons = reason ? [reason] : [], line = checks[checks.length - 1], number = Math.max(1, Math.round(STEP / 1e3 / poll));
    if (line?.status === status && `${line.reasons}` === `${reasons}` && now - line.to <= GAP) { line.to = now; line.count += number; }
    else checks.push({ from: now, to: now, count: number, status, reasons });
    const since = cycle.without || {}, unread = status === "READ_UNAVAILABLE";
    cycle = { status, submitted: !!text, reasons, at: iso(now), order: text ? { text, at: iso(now) } : cycle.order || null, unread_since: unread ? cycle.unread_since || iso(now) : null,
      without: unread ? since : Object.fromEntries(lacks.map(([name, cause]) => [name, [since[name]?.[0] || iso(now), cause]])) };
  }
  function halt(phase, error = "") {
    Object.assign(engine, { running: false, phase, error, generation: engine.generation + 1, saved: false });
    for (const item of orders) if (item.state === "open") item.state = "ended";
  }

  // ---------- The paper run, on a clock and with random numbers of its own: the same in every run, as in the app. This one is typical: it loses 87 cents ----------
  let run;
  function paperBuy(symbol, quote) {
    if (run.cash < run.trade) return;
    const price = quote * 1.0005;
    run.held = { symbol, quantity: run.trade / price };
    run.cash -= run.trade;
    paperFill("buy", price, 0);
  }
  function paperSell(quote) {
    const price = quote * .9995, got = run.held.quantity * price;
    run.cash += got;
    run[got > run.trade ? "wins" : "losses"]++;
    paperFill("sell", price, got - run.trade);
    run.held = null;
  }
  const paperFill = (side, price, gain) => run.fills.push({ number: run.fills.length + 1, key: `equity:${run.held.symbol}`, side, quantity: run.held.quantity, price, realized_pnl: gain, filled_at: iso(run.at) });
  /** A fund rule runs through the prices of the app's own demo, two days in 60 parts, and points where the real rule does. */
  function fundStep() {
    const part = run.part++, sign = ruleOf(run.strategy.name).points[part], fund = { T: "TQQQ", S: "SQQQ" }, prices = ENGINE.prices, price = symbol => prices[symbol][part];
    run.at = Date.parse("2026-09-23T13:43Z") + (part % 30 * 13 + (part < 30 ? 0 : 1440)) * MIN;
    if (run.held && run.held.symbol !== fund[sign.toUpperCase()]) paperSell(price(run.held.symbol));
    if (!run.held && fund[sign]) paperBuy(fund[sign], price(fund[sign]));
    return run.held && price(run.held.symbol);
  }
  function stockStep() {
    const move = bell(run.chance) * .0016;
    run.quote *= 1 + move;
    run.at += STEP;
    if (!run.held && move > .0008) paperBuy("DEMO-STOCK", run.quote); else if (run.held && move < -.0008) paperSell(run.quote);
    return run.quote;
  }
  function paperStep() {
    const price = run.strategy ? fundStep() : stockStep();
    run.equity = run.cash + (run.held ? run.held.quantity * price : 0);
    run.history.push({ at: iso(run.at), equity: `${run.equity}` });
    if (run.history.length > (run.strategy ? 59 : 60)) Object.assign(run, { active: false, phase: "Demo complete" });
  }
  function paperStart(cash, trade, strategy) {
    const at = Date.parse("2027-01-11T15:00:30Z");
    run = { chance: chance(5), active: true, phase: "Working", start: cash, cash, equity: cash, trade, wins: 0, losses: 0, held: null, quote: 100, at, began: iso(at), fills: [], history: [{ at: iso(at), equity: `${cash}` }], number: (run?.number || 0) + 1 };
    if (strategy) Object.assign(run, { strategy, part: 0, history: [] });
    if (strategy) paperStep();
  }
  const paperEnd = () => { if (run?.active) Object.assign(run, { active: false, phase: "Stopped" }); };
  const ofRule = () => ({ session_id: `demo ${run.number}`, ...run.strategy && { strategy_label: labelOf(run.strategy) } });
  const research = () => ({ running: !!run?.active, phase: run?.phase || "Off", error: "", paper: !run ? null : { ...ofRule(), source: "demo", active: run.active, initial_cash: `${run.start}`, trade_cash: `${run.trade}`, cash: `${run.cash}`,
    equity: `${run.equity}`, total_pnl: `${run.equity - run.start}`, fill_count: run.fills.length, closed_trades: run.wins + run.losses, wins: run.wins, losses: run.losses, equity_history: run.history } });

  // ---------- Past results, made up ----------
  const lots = [];
  let compared = false;
  function pastTrades() {
    for (const month of ["08", "09", "10", "11", "12"]) for (const day of ["04", "09", "14", "18", "22"]) {
      const cost = 10 + 20 * random(), trend = bell() * .012;
      lots.push({ at: `2026-${month}-${day}`, symbol: random() < .55 ? "TQQQ" : "SQQQ", pnl: cost * (trend * 2 + bell() * .02 - .0012), qqq: cost * trend });
    }
  }
  function report(by) {
    const cents = value => Math.round(value * 100) / 100, groups = {}, days = list => new Set(list.map(lot => lot.at)).size, size = { month: 7, year: 4 }[by];
    const total = (group, list) => {
      const mine = cents(list.reduce((sum, lot) => sum + lot.pnl, 0)), index = cents(list.reduce((sum, lot) => sum + lot.qqq, 0));
      return { group, sale_days: days(list), realized_pnl: mine, ...compared && { qqq_pnl: index, difference: cents(mine - index) } };
    };
    for (const lot of lots) (groups[size ? lot.at.slice(0, size) : lot.symbol] ||= []).push(lot);
    return { totals: total("Total", lots), groups: Object.entries(groups).map(([group, list]) => total(group, list)), notes: [
      ...lots.length ? [`Dates covered: ${lots[0].at} to ${lots[lots.length - 1].at}.`] : [], `${days(lots)} sale day${days(lots) === 1 ? "" : "s"}: too few to judge an edge.`,
      "These are the fills that GRANDE recorded for its own live orders. It records neither share splits nor trades you make yourself, so after either of them these results can differ from what you really made or lost.",
      "Past results do not authorize or size any order."] };
  }

  // ---------- The operations ----------
  const alive = () => engine.life === "alive" || no("The local worker did not answer");
  const idle = text => engine.running && no(text);
  const hindered = () => device.battery_restricted ? no("Android's battery setting for GRANDE Alpha is Restricted, so Android would stop its checks. Choose another one first.")
    : device.notifications_allowed || no("GRANDE's notifications are off or its alerts are silent, so you would not hear its alarms. Change that in Android's settings first.");
  const launch = () => {
    if (engine.life === "none" && engine.saved) no("A saved live session is still marked running, so nothing was started. End it with STOP, or resume it on the Today page");
    engine.life = "alive";
    engine.recorded = "available";
  };
  const seconds = still ? 0 : 1e3, wait = time => new Promise(done => setTimeout(done, time * seconds));
  const limitsOf = scope => Object.fromEntries(Object.entries(scope).filter(([key]) => key.startsWith("max_")));
  const left = () => ({ order_unresolved: orders.some(item => /open|unknown/.test(item.state)), order_unclear: orders.some(item => item.state === "unknown"), held: held ? [`${held.quantity.toFixed(6)} ${held.symbol}`] : [] });
  const status = () => ({
    version: device.version, running: engine.running, phase: engine.running && (closed || now < open || now >= close()) ? "Waiting for market" : engine.phase, account: engine.account, account_masked: engine.account && MASKED, scope_digest: engine.scope,
    connected: engine.connected, generation: engine.generation, error: engine.error, data_coverage: engine.running ? { ...engine.coverage, clock_slow: engine.clockSlow } : {}, last_cycle: engine.account ? cycle : {}, research: research(),
    ...engine.running ? { order_unresolved: false, held: [] } : left(),
  });
  const listen = () => { last = status(); seen = iso(now); unconfirmed = false; };
  /** What is on record while the engine does not answer. */
  const saved = () => {
    const missing = engine.recorded === "missing", { order_unresolved, order_unclear, held } = left(), absent = engine.life === "none";
    return { worker_reachable: false, absent, connected: null, running: null, phase: "", control_record: engine.recorded, recorded_running: missing ? null : engine.saved, generation: missing ? null : engine.generation, local_stop_recorded: !missing && !engine.saved,
      order_unresolved, order_unclear, held, idle: missing || !engine.saved && absent && !order_unresolved, guidance: "", control_error: "", broker_verified: false, orders_cancelled: false };
  };
  const day = () => ({ now: iso(now), opens_at: closed ? null : iso(open), closes_at: closed ? null : iso(close()), next_opens_at: iso(!closed && now < open ? open : next), poll_seconds: null, approval: null, limits: null, prices: quotes, held: [], used: null, unread: "",
    last_order_at: orders.length ? iso(orders[orders.length - 1].at) : lots.length ? "2026-12-22T19:00:00Z" : engine.bought || null, account: engine.account || null, loss: loss?.paused || lossDay() ? { at: iso(loss.at), today: lossDay(), paused: loss.paused, until: null } : null,
    checks: checks.map(check => ({ ...check, from: iso(check.from), to: iso(check.to), said: said(check) })), orders: orders.map(item => ({ ...item, at: iso(item.at), reasons: why(item.reasons) })),
    ...terms && { poll_seconds: poll, approval: { starts_at: terms.starts_at, expires_at: terms.expires_at }, limits: terms.limits, held: held ? [held] : [], used: { orders: orders.length, traded: traded() } } });

  // ---------- What it means, said as execution/situation.py and interfaces/phone_view.py say it, for the situations below ----------
  const why = reasons => (reasons || []).join("; ").replace(/[A-Z]+(_[A-Z]+)+/g, code => ENGINE.reasons[code]);
  const said = ({ status, reasons }) => status ? `${ENGINE.checks[status]}${reasons.length ? `: ${why(reasons)}` : ""}` : "";
  const amount = value => Number(value).toLocaleString("en-US", { maximumFractionDigits: 4 });
  const lasting = time => time >= 120 * MIN ? count(Math.floor(time / 60 / MIN), "hour") : count(Math.floor(time / MIN), "minute");

  function view(status, last, day, device, { now, stopped, seen }) {
    const troubles = [], at = ms(now), cycle = status.last_cycle || {}, live = status.running === true, silent = status.worker_reachable === false, { absent, phase, error = "" } = status, isOpen = day.opens_at && at >= ms(day.opens_at) && at < ms(day.closes_at);
    const add = (key, words, line, text = "", beside = words) => troubles.push({ key, words, line, told: beside, text: `${/^[a-z]/.test(line) ? " " : ". "}${line}.${text && ` ${text}`}` });
    const mine = live ? day.held.map(item => [item.quantity, item.symbol]) : status.held.map(text => text.split(" ")), held = mine.map(([quantity, symbol]) => `${amount(quantity)} ${symbol}`).join(" and ");
    const seconds = ends => ends.map(end => iso(end));

    // The day: when somebody looked, when not, and when something was held.
    const spans = [], watched = [], filled = day.orders.filter(order => order.quantity), signed = order => order.side === "buy" ? order.quantity : -order.quantity;
    let quantity = filled.reduce((rest, order) => rest - signed(order), day.held[0]?.quantity || 0), from = quantity > 1e-6 ? day.opens_at : null, since = null;
    for (const order of filled) {
      quantity += signed(order);
      if (quantity <= 1e-6) { spans.push([from, order.at]); from = since = null; } else if (!from) from = since = order.at;
    }
    if (from) spans.push([from, now]);
    for (const { from, to } of day.opens_at ? day.checks : []) {
      const before = watched[watched.length - 1];
      if (before && ms(from) - before[1] <= GAP) before[1] = ms(to); else watched.push([ms(from), ms(to)]);
    }
    const newest = watched[watched.length - 1], end = Math.min(at, ms(day.closes_at)), gaps = [];
    if (newest && live && at - newest[1] <= GAP) newest[1] = at;
    if (newest) [ms(day.opens_at), ...watched.flat(), end].forEach((from, i, ends) => { if (!(i % 2) && ends[i + 1] - from > GAP) gaps.push([iso(from), ends[i + 1] === end ? null : iso(ends[i + 1])]); });
    Object.assign(day, { seen: watched.map(seconds), gaps, since, spans: !day.opens_at ? [] : spans.map(([from, to]) => [from, iso(Math.min(ms(to), end))]) });

    if (day.loss) {
      const { today, paused } = day.loss, reached = today ? `at ${clock(ms(day.loss.at))}` : `on ${date(ms(day.loss.at), undefined, { year: undefined })}`;
      Object.assign(day.loss, { words: today ? "Loss stop reached" : "Buying is paused", text: `Reached ${reached}.${paused ? ` ${today ? "After today, buying" : "Buying"} stays off until you clear the pause.` : ""}` });
    }
    // What a rule does that cannot buy now, its quiet line, and why.
    const { rule_state: state, rule_note = "", strategy = "", warmup_minutes, clock_slow: slow } = live ? status.data_coverage : {}, half = 30 * MIN, opened = ms(day.opens_at), until = time => at < time ? `Waiting for ${clock(time)}` : "Waiting for more prices";
    const begins = ms(day.approval?.starts_at || 0), ends = ms(day.approval?.expires_at || 1 / 0), due = (symbol, minutes, sale) => ends <= at + minutes * MIN ? `The approval may end before ${symbol} is sold` : sale;
    const tomorrow = "This rule waits for the next trading day", why = rule_note.replace("10:00", clock(opened + half)).replace(held ? /$/ : /\S+ will be sold .*/, held ? "" : tomorrow).replace(/(\S+) will be sold within (\d+) .*/, (sale, symbol, minutes) => due(symbol, minutes, sale))
      .replace(tomorrow, ends <= ms(day.next_opens_at) ? "It buys nothing before the approval ends" : tomorrow), doing = { collecting: "Collecting prices", no_prices: /wide/.test(why) ? "QQQ quote too wide" : "No QQQ prices", warming: until(opened + warmup_minutes * MIN) }[state] || "";
    const [waits, waiting, cause] = state === "ready" && !held && /^Cash /.test(strategy) ? ["Buying no fund", "The rule is Cash", ""] : state === "later" ? held ? ["", "", ""] : [until(ms(day.closes_at) - half), "", why]
      : state === "not_today" ? ["No buying today", why.split(". ")[0], why] : [doing, doing && "No buying yet", why];
    // What has been missing, now and for five minutes: a price to sell at, a price of QQQ, a signal.
    const lacking = least => held && isOpen && !slow ? Object.keys(cycle.without || {}).filter(name => ms(cycle.at) - ms(cycle.without[name][0]) >= least) : [], lacks = lacking(0), early = begins > ms(cycle.at), lasts = begins > ms(cycle.at) - 5 * MIN ? [] : lacking(5 * MIN);
    const [stuckNow, stuck] = [lacks, lasts].map(names => mine.map(([, symbol]) => symbol).filter(symbol => names.includes(symbol)));
    const slowed = cycle.status === "RISK_BLOCKED" && /^(\S+: )?ORDER_RATE_LIMIT$/.exec(cycle.reasons), most = day.limits?.max_orders_per_minute, pace = slowed ? `${slowed[1] ? "Selling" : "Buying"}, ${most > 1 ? `${most} orders` : "one order"} a minute` : "";
    if (live) {
      const quiet = isOpen && cycle.unread_since ? at - ms(cycle.unread_since) : 0, blind = quiet > 5 * MIN;
      const unchecked = isOpen && cycle.at ? at - ms(cycle.at) : 0, refused = (cycle.reasons || []).filter(reason => /: The broker/.test(reason)).join("; ");
      if (cycle.status === "WAITING_FOR_YES") add("approve", "Robinhood wants your yes", `Answer in the Robinhood app${held ? `. Until then ${held} cannot be sold` : ""}`, `Until then no other order is sent, not even a sale to limit a loss. ${ENGINE.alone}`);
      if (stuck.length) add("sell", "Cannot sell", `No usable price for ${held}`, "Not even to limit a loss. If this lasts, use the Robinhood app.", `Cannot sell ${held}`);
      if (day.loss) add("loss", day.loss.words, `${day.loss.today ? "No more buys today" : "since the loss stop"}${phase === "Waiting for market" ? ". Market closed" : blind || slow || begins > at || stuckNow.length || unchecked >= GAP || cycle.status === "READ_UNAVAILABLE" ? "" : day.loss.today ? ", sales still run" : ". Sales still run"}`, day.loss.text);
      if (unchecked >= GAP) add("checks", "No checks", `for ${lasting(unchecked)}. Nothing is sold meanwhile`, "Not even to limit a loss. If this lasts, use the Robinhood app.", `No checks for ${lasting(unchecked)}`);
      if (blind) add("broker", "Robinhood is silent", `for ${lasting(quiet)}. Nothing is sold meanwhile`, ENGINE.asking, `Robinhood silent for ${lasting(quiet)}`);
      if (lasts.includes("signal") && waits && !stuck.length && cycle.status !== "RESPONSE_RECORDED" && !pace) {
        const [, left] = /within (\d+) minute/.exec(why) || [], [, symbol, gone, limit] = /(\S+): (\d+) of (\d+) minutes/.exec(cycle.reasons) || [];
        if (state === "not_today") add("judging", left && at + left * MIN < ms(day.closes_at) ? `Sale within ${lasting(left * MIN)}` : waits, waiting, `Nothing is bought meanwhile. ${why.split(". ")[1]}.`);
        else add(lasts.includes("QQQ") ? "prices" : "judging", waits, "The rule cannot judge yet", `${state === "warming" ? `${why}. ` : ""}Nothing is bought meanwhile.${limit ? ` ${due(symbol, limit - gone, `GRANDE sells after ${limit} minutes without a signal`)}.` : ""}`);
      }
      if (slow) add("clock", "Phone clock is slow", "Set it in Android's settings. Until then nothing trades");
      if (refused) add("refused", "Order refused", "by Robinhood. GRANDE asks again", `${refused}. If this lasts, open the Robinhood app.`, "Robinhood refused an order");
    } else {
      const { recorded_running: open, order_unresolved: lost } = status, [, there, symbol, here] = /reports (\S+) (\w+) but GRANDE recorded ([\d.]+\d)/.exec(error) || [];
      if (silent && open && !absent) add("silent", "May still trade", `No answer since ${clock(ms(seen))}`, "Nobody knows what it does now. Look at the Robinhood app. STOP blocks new orders also without an answer.");
      if (silent && status.local_stop_recorded && (stopped || !absent)) add("saved", "STOP not confirmed", "but saved. Look at the Robinhood app", "No new order goes out. Sent orders can still fill.", "STOP is not confirmed");
      if (lost) { const [words, line, , text] = ENGINE.unresolved; add("order", words, line, text); }
      if (silent && open && absent) add("interrupted", "Nobody is watching", held ? `${held} still held` : "Live was interrupted", "GRANDE was ended while it traded. Nothing is checked, bought or sold, and open orders stay at Robinhood.", held ? `Nobody manages ${held}` : "Live was interrupted");
      else if (symbol && /^(Error|Recovery blocked)$/.test(phase)) add("differs", "Holdings differ", `Robinhood has ${amount(there)} ${symbol}. GRANDE recorded ${amount(here)}`, `${error.split(". ")[1]}.`);
      else if (!silent && /^(Error|Recovery blocked)$/.test(phase)) {
        const words = /^The approved time window has ended/.test(error) ? "Approved time is over" : "Ended by itself";
        add("ended", words, held ? `Nobody manages ${held}` : "Nothing is bought or sold now", `${error}. Holdings and open orders stay at Robinhood.`, held ? `${words}. Nobody manages ${held}` : words === "Ended by itself" ? "Trading ended by itself" : words);
      } else if (held && !(silent && open)) add("left", "Nobody is watching", `${held} still held`, "A new approval manages it again. If you sell it yourself, GRANDE cannot trade that account until Robinhood holds the recorded number again.", `Nobody manages ${held}`);
    }
    const own = [], all = troubles.splice(0);
    if (device.battery_restricted) add("restricted", "Battery restricted", "Android may stop the checks", "Allow GRANDE to use the battery in the background.");
    else if (device.battery_unrestricted === false) add("battery", "Android may stop checks", "while the screen is off", "Then nothing is sold, not even to limit a loss.");
    if (device.notifications_allowed === false) add("alarms", "Alarms are off", "You would not hear that trading ended", "Allow both kinds, Session and Alerts, with sound.");
    own.push(...troubles);
    if (live) all.push(...own);

    // The one large thing.
    const opens = ms(day.next_opens_at), minutes = Math.ceil((opens - at) / MIN), midnight = time => Date.parse(date(time, undefined, { year: "numeric" }));
    const coming = time => { const days = Math.round((midnight(time) - midnight(at)) / 1440 / MIN); return `${days ? days === 1 ? "tomorrow " : `${stamp(time, undefined, { weekday: "long" })} ` : ""}${clock(time)}`; };
    const market = isOpen ? ["Ready", `Market open until ${clock(ms(day.closes_at))}`] : minutes < 60 ? [`${minutes}`, `minute${minutes > 1 ? "s" : ""} until the market opens`]
      : ["Market closed", `Opens ${coming(opens)}`];
    const trades = live || silent && status.recorded_running && !status.local_stop_recorded, digits = (status.account_masked || last.account_masked || day.account || "").slice(-4);
    const [worst, second, ...more] = all, holds = held ? `${held} held` : "Nothing held", run = status.research?.paper;
    const mark = `${trades ? `Live ${digits}` : digits && worst ? `Account ${digits}` : "GRANDE Alpha"}${all.some(({ key }) => key === "interrupted") && trades ? ", interrupted" : ""}`;
    const calm = () => {
      if (!live) return run?.active ? ["paper", "No real money trades", "", "Demo"] : status.connected ? ["connected", phase === "Stopped" ? "Stopped" : "Connected", "Not trading"] : ["ready", ...market];
      const { status: code, reasons } = cycle, { used, limits } = day, spent = used.orders >= limits.max_orders || used.traded + limits.max_order_usd > limits.max_daily_notional_usd;
      if (code === "SETTLING") return ["settling", "Checking the last order", held ? holds : "Nothing else is sent meanwhile"];
      if (!isOpen) return ["closed", market[0], held ? `${market[1]}. ${holds}` : market[1]];
      if (!code) return ["starting", "Starting", `The first check is running${held ? `. ${holds}` : ""}`];
      if (code === "READ_UNAVAILABLE") return ["asking", "Asking again", `Robinhood did not answer${held ? `. ${holds}` : ""}`];
      if (begins > at) return ["begins", `Begins ${coming(begins)}`, held ? `Nothing is sold before. ${holds}` : "Nothing is bought before"];
      if (code === "RESPONSE_RECORDED") return ["sent", "Order sent", `Not filled yet${held ? `. ${holds}` : ""}`];
      const note = stuckNow.length && !early ? `Cannot sell ${stuckNow.join(" and ")} right now` : /^S/.test(pace) ? pace : held && lacks.includes("signal") && !early ? waits : spent ? "No more buys today" : code === "RISK_BLOCKED" ? pace || "An order was held back" : waits;
      return held ? ["holding", usd(day.held[0].cost), `put into ${held}${note ? `. ${note}` : since ? ` at ${clock(ms(since))}` : ""}`] : waits && note === waits ? ["watching", waits, waiting || holds] : ["watching", "Watching", note || holds];
    };
    let [key, words, line, kind = mark] = worst ? [worst.key, worst.words, second ? `${second.told}${more.length ? `, and ${more.length} more` : ""}` : worst.line] : calm();
    if (worst && !mine.every(([quantity, symbol]) => `${words}${line}`.includes(symbol) && `${words}${line}`.includes(amount(quantity)))) line += `. ${holds}`;
    const has = keys => all.some(trouble => keys.includes(trouble.key)), light = has(["silent", "saved"]) ? "unknown" : has(["order", "interrupted", "left", "ended", "differs"]) && (held || status.order_unresolved) ? "gone"
      : has(["sell", "broker", "checks", "prices", "judging", "clock"]) || key === "starting" ? "veiled" : !live || !isOpen ? "none" : held ? "warm" : "point";
    const plain = list => list.map(({ line, ...rest }) => rest);
    return { status, day, android: plain(own), told: { key, mark: kind, words, lines: line ? line.split(". ") : [], troubles: plain(all), light, live, free: !live && (!silent || status.control_record === "missing" || status.local_stop_recorded), held, check: said(cycle), signal: isOpen && cause && !has(["prices", "judging"]) ? cause : "",
      market: (isOpen ? market[1] : /^\d/.test(market[0]) ? market.join(" ") : market.join(". ")).replace(/^Market /, "").replace("the market", "it") } };
  }

  const FIELDS = [["account_number", "Robinhood account number"], ["allowed_symbols", "Allowed stock / ETF symbols"], ["starts_at", "Starts at (with time zone)"], ["max_order_usd", "Dollars per order"], ["max_exposure_usd", "Total exposure ($)"],
    ["max_daily_notional_usd", "Daily traded amount ($), then only sales"], ["max_daily_loss_usd", "Daily loss stop ($)"], ["max_orders", "Orders per day, then only sales", 1], ["max_orders_per_minute", "Orders per minute", 1],
    ["max_spread_bps", "Maximum spread (basis points)"], ["max_quote_age_seconds", "Maximum quote age (seconds)"]];

  const OPERATIONS = {
    app_device: () => device,
    app_battery_settings() { Object.assign(device, { battery_unrestricted: true, battery_restricted: false }); return {}; },
    app_notification_settings() { device.notifications_allowed = true; return {}; },
    app_bars: () => ({}),
    app_licences: () => ({ text: "The app shows the licence texts of its packages here." }),
    app_now({ device }) {
      if (engine.life === "alive") listen();
      const asked = [engine.life === "alive" ? last : saved(), last, day(), device, { now: iso(now), stopped: unconfirmed && engine.life !== "none", seen }];
      GrandeHost.asked = JSON.stringify(asked);
      return view(...JSON.parse(GrandeHost.asked));
    },
    app_stop_fallback() {
      if (engine.recorded === "missing") no("Nothing was running, because no worker was ever started here");
      Object.assign(engine, { saved: false, running: false, generation: engine.generation + 1 });
      unconfirmed = true;
      return { ...saved(), stopped: true };
    },
    app_resume() {
      if (!engine.saved) no("No saved session is marked running; review and start a new one");
      hindered();
      Object.assign(engine, { life: "alive", connected: true, running: true, phase: "Running" });
      cycle = {};
      return status();
    },
    app_sign_out() { const removed = !!engine.signed; engine.signed = false; return { stored_sign_in_removed: removed, provider_access_revoked: false, orders_cancelled: false }; },
    app_setup_read: () => ({ document: setup, poll_seconds: poll, ready: !!setup.scope.max_order_usd && !outdated(setup.strategy) && ruleOf(setup.strategy.name).live, strategies: RULES, example: example(), candidate_path: "demo", authorization_path: "demo", earnings_database: "demo" }),
    app_setup_save({ document, poll_seconds }) {
      const { scope } = document;
      if (scope.account_number?.length < 5) no("Robinhood account number: enter the whole number");
      for (const [key, label, whole] of FIELDS) {
        if (key.startsWith("max_") && !(scope[key] > 0 && (!whole || Number.isInteger(scope[key])))) no(`${label}: enter a positive ${whole ? "whole " : ""}number`);
        if (!scope[key]?.toString()) no(`${label}: fill in this field`);
      }
      if (!(poll_seconds >= .25 && poll_seconds <= 360)) no("Seconds between checks: enter 0.25 to 360");
      for (const [group, name] of [[scope, key => FIELDS.find(([field]) => field === key)?.[1] || key], [document.allocation_policy, key => key], [document.earnings_thresholds, key => `earnings ${key}`]]) for (const [key, value] of Object.entries(group)) {
        const [least, most] = ENGINE.bounds[key] || ENGINE.bounds[/_usd$/.test(key) ? "usd" : "other"];
        if (typeof value === "number" && !(value >= least && value <= most)) no(`${name(key)}: enter at ${value < least ? `least ${least.toLocaleString("en-US")}` : `most ${most.toLocaleString("en-US")}`}`);
      }
      if (scope.loss_recovery_unit !== "manual" && !(scope.loss_recovery_delay > 0 && Number.isInteger(scope.loss_recovery_delay))) no("Timed loss recovery requires a positive integer delay");
      if (scope.expires_at && scope.expires_at <= scope.starts_at) no("Expiry must be after the start");
      if (scope.max_order_usd > Math.min(scope.max_exposure_usd, scope.max_daily_notional_usd)) no("Per-order limit cannot exceed exposure or daily traded amount");
      for (const [key, value] of Object.entries(document.allocation_policy)) if (!(value > 0)) no(`${key}: finite number required`);
      const { strategy } = document, { refusal, range, poll: slowest } = ruleOf(strategy.name) || {};
      known(strategy);
      if (refusal) no(refusal);
      within(strategy.parameters.opening_range_minutes, range[strategy.interval_seconds]);
      within(poll_seconds, slowest[strategy.interval_seconds]);
      setup = document;
      poll = poll_seconds;
      return { ready: true, poll_seconds };
    },
    app_paper_journal: () => ({ session: run ? { ...ofRule(), strategy_profile: run.strategy, source: "demo", created_at: run.began, observed_at: iso(run.at), initial_cash: run.start, cash: run.cash, trade_cash: run.trade, realized_pnl: 0, fill_count: run.fills.length, equity: run.equity } : null,
      fills: [...run?.fills || []].reverse().slice(0, 100), fill_count: run?.fills.length || 0 }),
    async app_trade_report({ by, download }) {
      if (!lots.length && !orders.length) no("GRANDE has not recorded a live trade here");
      if (download) { await wait(1); compared = true; }
      return report(by);
    },

    status: () => alive() && status(),
    async connect() {
      idle("Stop trading before connecting again");
      launch();
      paperEnd();
      await wait(1.5);
      Object.assign(engine, { connected: true, signed: true, phase: "Connected" });
      return { connected: true, accounts: [{ masked: MASKED, agentic_allowed: true }] };
    },
    async review() {
      alive();
      idle("Stop trading before reviewing another candidate");
      const { scope } = setup;
      if (scope.expires_at && Date.parse(scope.expires_at) <= now) no("The time window of this setup has ended; set a later end");
      await wait(.7);
      if (scope.account_number !== ACCOUNT) no("Robinhood account number: none of your accounts that allow Agentic trading has this number; check it");
      paperEnd();
      Object.assign(engine, { account: ACCOUNT, scope: hex(), phase: "Reviewed", generation: engine.generation + 1 });
      return { account: ACCOUNT, account_masked: MASKED, scope_digest: engine.scope, allowed_symbols: scope.allowed_symbols, limits: limitsOf(scope), allocation_policy: setup.allocation_policy, earnings_thresholds: setup.earnings_thresholds,
        can_buy: canBuy(scope.expires_at ? Date.parse(scope.expires_at) : Infinity), loss_recovery: { unit: scope.loss_recovery_unit, delay: scope.loss_recovery_delay }, starts_at: scope.starts_at, expires_at: scope.expires_at, replaces_approval: !!engine.approved, orders_submitted: false, generation: engine.generation,
        strategy: setup.strategy, strategy_label: labelOf(setup.strategy),
        evidence: changed(setup.strategy) ? ENGINE.untested : ruleOf(setup.strategy.name).evidence };
    },
    authorize({ phrase }) {
      hindered();
      alive();
      if (phrase !== `AUTHORIZE ${engine.scope}`) no("Exact-scope authorization was declined");
      Object.assign(engine, { approved: engine.scope, phase: "Authorized" });
      return { authorized: true, scope_digest: engine.scope, already_approved: false, generation: engine.generation };
    },
    start({ scope_digest, expected_generation }) {
      alive();
      if (scope_digest !== engine.approved) no("Start scope differs from the reviewed scope");
      if (expected_generation !== engine.generation) no("Worker control changed since review; review and approve again");
      const { scope } = setup;
      terms = { ...scope, limits: limitsOf(scope) };
      ready = Math.max(now, open) + 30 * MIN;
      Object.assign(engine, { running: true, saved: true, phase: "Running", error: "", generation: engine.generation + 1 });
      cycle = {};
      best = cash + worth();
      return status();
    },
    stop() { alive(); paperEnd(); if (engine.running) halt("Stopped"); else engine.phase = "Stopped"; return status(); },
    revoke({ phrase }) {
      launch();
      if (phrase !== `REVOKE ${ACCOUNT}`) no("Exact-scope revocation was declined");
      OPERATIONS.stop();
      engine.approved = "";
      return { revoked: true, orders_cancelled: false };
    },
    recovery_ack() { launch(); const cleared = !!loss?.paused; if (loss) loss.paused = false; return { recovery_pause_cleared: cleared, daily_loss_reset: false }; },
    resolve_order({ ref, phrase, order_id }) {
      launch();
      const lost = orders.filter(item => item.state === "unknown");
      if (!ref) return { unresolved: lost.map(item => ({ ref: "7b0f4c52-demo", state: "unknown", order_id: null, submitted_at: iso(item.at), created_at: iso(item.at), symbol: item.symbol, side: item.side, dollar_amount: item.dollars, quantity: null })) };
      if (!engine.connected) no("Connect the broker before resolving an order");
      idle("Stop trading before resolving an order");
      const [{ at, symbol, side, dollars }] = lost, offer = { order_id: "order-demo", symbol, side, state: "filled", dollar_amount: dollars, quantity: dollars / price[symbol], created_at: iso(at) };
      if (!phrase) return { resolved: false, ref, reasons: ["TQQQ holdings differ from the recorded fills"], offer };
      if (phrase !== `${order_id ? "TAKE" : "RESOLVE"} ${ref}`) no("Exact resolution was declined");
      if (order_id) fill(lost[0]); else lost[0].state = "absent";
      return { resolved: true, ref, state: order_id ? "taken_over" : "resolved_absent", doubt: "", counts_toward_daily_limits: true };
    },
    research_paper_start({ initial_cash, trade_cash, strategy }) {
      idle("Paper research cannot run alongside the live trading session");
      const cash = Number(initial_cash || NaN), trade = Number(trade_cash || NaN);
      if (Number.isNaN(cash + trade)) no("Use a finite virtual dollar amount");
      if (!(cash >= 1 && cash <= 1e6 && trade >= 1 && trade <= cash)) no("Virtual cash must be $1–$1,000,000; each buy must be $1 up to virtual cash");
      if (strategy) known(strategy);
      if (strategy && trade > .4 * cash) no("Each buy can use at most 40% of the starting cash");
      launch();
      paperStart(cash, trade, strategy);
      return research();
    },
    research_paper_stop() { paperEnd(); return research(); },
    shutdown() {
      alive();
      OPERATIONS.stop();
      Object.assign(engine, { life: "none", connected: false });
      last = {};
      return { stopped: true, process_exiting: true, warning: held ? "Open orders or holdings remain at the broker" : engine.account ? "No open orders or holdings were observed at the broker" : "" };
    },
  };

  window.GrandeHost = {
    view,
    async postMessage(text) {
      const { id, operation, payload } = JSON.parse(text);
      let answer;
      try { answer = { id, ok: true, result: await OPERATIONS[operation](payload) }; } catch (error) { answer = { id, ok: false, error: error.message }; }
      setTimeout(() => GrandeHost.onmessage({ data: JSON.stringify(answer) }), 20);
    },
  };

  // ---------- Situations ----------
  const connect = () => { launch(); Object.assign(engine, { connected: true, signed: true, phase: "Connected" }); };
  const setUp = (scope = {}, minutes = 390, strategy = DEFAULT) => {
    connect();
    setup = { ...example(), strategy, scope: { ...example().scope, account_number: ACCOUNT, allowed_symbols: ["TQQQ", "SQQQ"], starts_at: iso(open), expires_at: iso(open + minutes * MIN), ...scope } };
  };
  /** Let a session run until so many minutes after the opening of the market, from there or from a later minute. */
  const trade = (minutes, scope, ends, rule, begins = 0) => {
    rough = .2;
    setUp(scope, ends, rule);
    Object.assign(engine, { account: ACCOUNT, scope: hex(), generation: 1 });
    engine.approved = engine.scope;
    now = open;
    pass(begins);
    OPERATIONS.start({ scope_digest: engine.scope, expected_generation: 1 });
    pass(minutes);
  };
  const pass = until => { while (now < open + until * MIN) step(); };
  const rise = (from, to, speed = .00008) => minute => minute > from && minute < to ? speed : 0;
  /** The answer to a purchase does not say what became of it, and for some minutes the checks say this of it. */
  const lose = (minute, status, lasts) => {
    trade(minute);
    orders.push({ at: now, side: "buy", symbol: "TQQQ", dollars: 10, quantity: null, price: null, state: "unknown", reasons: [] });
    trouble = at => at < minute + lasts ? [status, "TQQQ buy"] : "";
    pass(minute + 2);
  };
  const page = (name, ...buttons) => async () => {
    location.hash = name;
    for (const id of buttons) {
      while (!document.getElementById(id) || document.getElementById(id).disabled) await new Promise(done => setTimeout(done, 30));
      document.getElementById(id).click();
    }
  };
  const bought = () => { push = rise(35, 110); };
  const breakout = (parameters = {}) => { const { profile } = ruleOf("opening_breakout"); return { ...profile, parameters: { ...profile.parameters, ...parameters } }; };
  const SITUATIONS = {
    first: ["First opening", () => {}],
    paper: ["Play money", () => { launch(); paperStart(1000, 100); for (let n = 0; n < 38; n++) paperStep(); }, page("paper")],
    paperrule: ["Play money with a fund rule", () => { launch(); paperStart(1000, 100, ruleOf("opening_breakout").profile); for (let n = 0; n < 38; n++) paperStep(); }, page("paper")],
    paperend: ["Play money has ended", () => { launch(); paperStart(1000, 100); while (run.active) paperStep(); }, page("paper")],
    setup: ["Set limits", connect, page("live")],
    outdated: ["Rule has changed", () => { now = open + 12 * MIN; setUp(); setup.strategy = { ...DEFAULT, version: 0 }; }, page("live")],
    paperonly: ["Rule is for paper only", () => { now = open + 12 * MIN; setUp({}, 390, ruleOf("ema_momentum").profile); }, page("live")],
    review: ["Review", () => { now = open + 12 * MIN; setUp(); }, page("live")],
    approve: ["Approve and start", () => { now = open + 12 * MIN; setUp(); }, page("live", "do-review")],
    collecting: ["Collecting prices", () => trade(17)],
    waiting: ["Waiting for the first signal", () => trade(45, {}, 390, breakout({ opening_range_minutes: 60 }))],
    lasthour: ["Rule for the last half hour", () => trade(130, {}, 390, ruleOf("close_momentum").profile)],
    nottoday: ["Began too late for the rule", () => trade(64, {}, 390, breakout(), 52)],
    noprices: ["No price of QQQ", () => { trouble = minute => minute > 100 ? "stale" : ""; trade(104); }],
    kept: ["Began too late, still holding", () => { held = { symbol: "TQQQ", quantity: 10 / price.TQQQ, cost: 10 }; engine.bought = iso(open - 1190 * MIN); trade(64, {}, 390, breakout(), 52); }],
    watching: ["Watching", () => trade(130)],
    holding: ["Holding", () => { bought(); trade(200); }],
    sold: ["Bought and sold", () => { push = minute => rise(50, 120)(minute) - rise(170, 230)(minute); trade(262, { allowed_symbols: ["TQQQ"] }); }],
    cash: ["Sold because the rule asks for cash", () => { push = minute => rise(35, 90)(minute) - rise(110, 165)(minute); trade(180, {}, 390, breakout()); }],
    limit: ["Orders of the day used up", () => { push = minute => rise(50, 120)(minute) - rise(170, 300)(minute); trade(300, { max_order_usd: 4, allowed_symbols: ["TQQQ"] }); }],
    loss: ["Daily loss stop", () => { push = minute => rise(40, 90)(minute) - rise(100, 112, .0009)(minute); trade(140, { max_order_usd: 100, max_exposure_usd: 1200, max_daily_notional_usd: 800, max_daily_loss_usd: 4 }); }],
    paused: ["Loss pause of an earlier day", () => { loss = { at: open - 4120 * MIN, paused: true }; trade(70); }],
    gap: ["Phone was asleep", () => { bought(); trouble = minute => minute > 142 && minute < 180 ? "silent" : ""; trade(205); }],
    refused: ["Robinhood refuses an order", () => { bought(); trouble = minute => minute > 95 ? ["RISK_BLOCKED", "TQQQ: The broker refused to check this order"] : ""; trade(104); }],
    unreachable: ["Robinhood does not answer", () => { bought(); trouble = minute => minute > 200 ? ["READ_UNAVAILABLE"] : ""; trade(209); }],
    blind: ["Nothing can be sold", () => { bought(); trouble = minute => minute > 200 ? "blind" : ""; trade(209); }],
    clock: ["Phone's clock is slow", () => { trade(50); engine.clockSlow = true; }],
    battery: ["Android may stop the app", () => { Object.assign(device, { battery_unrestricted: false, notifications_allowed: false }); bought(); trade(160); }],
    restricted: ["Android prevents a session", () => { now = open + 12 * MIN; Object.assign(device, { battery_unrestricted: false, battery_restricted: true }); setUp(); }, page("live", "do-review")],
    stalled: ["GRANDE has stopped checking", () => { bought(); trouble = minute => minute > 170 ? "silent" : ""; trade(190); }],
    noanswer: ["Engine does not answer", () => { bought(); trade(190); listen(); engine.life = "mute"; }],
    interrupted: ["Android ended the app", () => { bought(); trade(190); engine.life = "none"; now += 26 * MIN; }],
    uncertain: ["Order without an answer", () => lose(84, "SETTLING", 8)],
    asked: ["Robinhood asks you first", () => lose(84, "WAITING_FOR_YES", 1e3)],
    unclear: ["Only you can tell", () => { lose(84, "SETTLING", 8); halt("Error", `Order to buy TQQQ${LOST}`); now += 3 * MIN; }],
    over: ["Approved time is over", () => { bought(); trade(200, {}, 180); }],
    stopped: ["Stopped while holding", () => { bought(); trade(180); halt("Stopped"); now += 4 * MIN; }],
    held: ["Opened again, still holding", () => { bought(); trade(180); halt("Stopped"); engine.life = "none"; now += 70 * MIN; }],
    differs: ["Sold by the owner himself", () => { bought(); trade(180); halt("Error", `The broker reports 0.0 TQQQ but GRANDE recorded ${held.quantity.toFixed(6)}. It cannot trade this account until they match`); }],
    after: ["After the close", () => { bought(); trade(430, { expires_at: iso(next + 390 * MIN) }); }],
    closed: ["Exchange closed", () => { closed = true; open += 7 * 1440 * MIN; next = open + 1440 * MIN; now = open + 95 * MIN; }],
    firstbuy: ["Bought, nothing sold yet", () => { bought(); trade(150); }, page("trades")],
    results: ["Results", pastTrades, page("trades", "do-compare")],
  };
  const [, prepare, turnTo] = SITUATIONS[scene] || SITUATIONS.first;
  prepare();
  if (turnTo) addEventListener("load", turnTo);
  if (!still) setInterval(() => {
    step(), step();
    if (run?.active) paperStep(), paperStep();
  }, 1e3);

  // ---------- What tells the demo from the app: the word "Demo" on every page, which opens the list of situations ----------
  document.head.insertAdjacentHTML("beforeend", `<style>#demo{min-height:48px;margin-right:14px;font-size:min(1.1875rem,27px);font-weight:700;text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:6px}
    #strip{flex:1}#strip:not(.live)>b{display:none}</style>`);
  document.querySelector("header").insertAdjacentHTML("afterbegin", `<button id="demo" aria-label="Demo: show situations">Demo</button>`);
  document.getElementById("demo").onclick = () => go(`${shown}/demo`);
  addEventListener("DOMContentLoaded", () => {
    for (const page in SHEETS) SHEETS[page].demo = () => ["Demo", h`<p>Everything is made up. One second is one minute.</p><ul class="rows">${Object.entries(SITUATIONS).map(([name, [title]]) => h`<li><a href="?scene=${name}">${title}</a></li>`)}</ul>`];
  });
})();
