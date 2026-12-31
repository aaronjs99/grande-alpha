/* The made-up engine of the browser demo, in the place of Android's GrandeHost. The app is built without this file.
   Prices are random steps without any drift and every order pays a cost, so a loss is at least as likely as a gain.
   Answers follow interfaces/phone.py and execution/session_worker.py, with their words; test/judge.py compares what is said about them.
   ?scene=NAME opens a situation; with &seed=NUMBER it is the same each time and its clock stands still; &text=2 doubles the text. */
(() => {
  const ENGINE = {{engine}};
  const query = new URLSearchParams(location.search), still = query.has("seed"), scene = query.get("scene");
  const chance = seed => () => {
    seed = seed + 0x6D2B79F5 >>> 0;
    let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 2 ** 32;
  };
  const random = chance((Number(query.get("seed")) || Math.random() * 2 ** 32) >>> 0);
  const bell = (draw = random) => Math.sqrt(-2 * Math.log(1 - draw())) * Math.cos(2 * Math.PI * draw());
  const MIN = 6e4, STEP = 3e4, GAP = 7 * MIN, DAY = 1440 * MIN, ACCOUNT = "5550004821", MASKED = "••••4821", CASH = 1281;
  const iso = at => new Date(at).toISOString(), no = text => { throw Error(text); }, copy = value => JSON.parse(JSON.stringify(value));

  // ---------- The calendar, as domain/policy.py cuts it: made-up days around Monday, January 11, 2027, with a holiday on the 18th ----------
  const FIRST = Date.parse("2027-01-11T14:30Z"), HOLIDAY = FIRST + 7 * DAY;
  /** The opening on the trading date of a moment. That date turns at midnight in New York, and where the night is traded at 8 PM. */
  const openingOf = (at, night) => FIRST + Math.floor((at - FIRST + (night ? 810 : 570) * MIN) / DAY) * DAY;
  const trades = opening => new Date(opening).getUTCDay() % 6 > 0 && opening !== HOLIDAY;
  /** The part of the market that a moment lies in, and the next one in which it is open. The night belongs to an approval; it lasts from 8 PM to
      the opening and from the close to 8 PM, and two of them without a pause between them are one. */
  function marketAt(at, night) {
    const parts = [];
    for (let days = -5; days < 7; days++) {
      const opening = openingOf(at, true) + days * DAY;
      if (trades(opening)) for (const [kind, from, to] of [...night ? [["night", -810, 0]] : [], ["day", 0, 390], ...night ? [["night", 390, 630]] : []]) {
        const starts = opening + from * MIN, ends = opening + to * MIN, last = parts[parts.length - 1];
        if (last && last.kind === kind && last.ends === starts) last.ends = ends; else parts.push({ kind, starts, ends });
      }
    }
    const next = parts.findIndex(({ starts }) => at < starts), last = parts[next - 1];
    return [at < last.ends ? last : { kind: "closed", starts: last.ends, ends: parts[next].starts }, parts[next]];
  }
  const nextOpening = at => marketAt(at, false)[1].starts;
  const minuteOf = at => (at - origin) / MIN;  // Counted from the opening of the day on which a situation begins.

  // ---------- What runs, and what is recorded ----------
  const device = { version: ENGINE.version, battery_unrestricted: true, battery_restricted: false, notifications_allowed: true, font_scale: Number(query.get("text")) || 1, dark: null };
  /** `life` is "none" before its process runs, "alive", or "mute" when it does not answer. `recorded`: its records exist; `running` is what stands in them. */
  const engine = { life: "none", recorded: false, running: false, connected: false, signed: false, reviewed: false, traded: false, ending: false, generation: 0, phase: "Idle", error: "", account: "", scope: "", approved: "",
    stopped: null, cancelled: false, coverage: {}, cycle: {}, outlook: {}, money: {}, began: 0, blind: 0 };  // Since when it collects prices, and since when the rule gives no signal.
  let origin = FIRST, now = FIRST - 12 * MIN, rough = 1, push = () => 0, trouble = () => "", taken = () => random() < .5;  // The last three are for the situations.
  let level = 1, price = { TQQQ: 60 + 30 * random(), SQQQ: 14 + 8 * random() }, path = [];
  let held, cash = 0, loss;  // One holding, all that the fills have brought, and the last loss.
  let last = {}, seen = null, unconfirmed = false;  // The engine's last answer, when it came, and a STOP that it has not confirmed.
  const orders = [], checks = [], quotes = [], marks = [], lots = [];  // Of all days, the oldest first: also the result of each day, and each sale.
  let elsewhere = {};  // What is left in another account.
  let setup = copy(ENGINE.template), poll = 5, wish = true;  // `wish`: the owner wants the night, also while his rule cannot trade it.
  setup.scope.starts_at = iso(now);
  const example = () => ({ ...copy(ENGINE.example), scope: { ...ENGINE.example.scope, starts_at: iso(now) } });

  const RULES = ENGINE.rules, ruleOf = name => RULES.find(rule => rule.profile.name === name), DEFAULT = ENGINE.template.strategy;
  const changed = ({ name, parameters }) => JSON.stringify(parameters) !== JSON.stringify(ruleOf(name).profile.parameters);
  const labelOf = profile => `${ruleOf(profile.name).label}${changed(profile) ? ", changed" : ""} v${profile.version}, ${profile.interval_seconds ? `${profile.interval_seconds / 60} min bars` : "quotes"}`;
  const outdated = ({ name, version }) => ruleOf(name)?.profile.version !== version;
  const known = profile => {
    if (outdated(profile)) no(ENGINE.outdated);
    for (const [key, [name]] of Object.entries(ruleOf(profile.name).settings)) if (!(profile.parameters[key] > 0)) no(`${name}: enter more than 0`);
  };
  /** Python's own refusal, if the value is above the limit that stands in it. */
  const within = (value, refusal) => value > /at most (\d+)/.exec(refusal)?.[1] && no(refusal);

  const nightOn = () => !!engine.account && setup.scope.night, limitsOf = scope => Object.fromEntries(Object.entries(scope).filter(([key]) => key.startsWith("max_")));
  const worth = () => held ? held.quantity * price[held.symbol] : 0, total = () => cash + worth();
  const nightOrder = () => orders.find(order => order.night && order.state === "open"), latest = () => orders[orders.length - 1];
  /** What counts toward the limits since 8 PM: every order, but one of the night that has ended only with what it filled. */
  const counted = () => orders.filter(({ at, night, state }) => at >= openingOf(now, true) - 810 * MIN && !(night && state === "ended"));
  const traded = () => counted().reduce((sum, order) => sum + order.dollars, 0);
  const lossDay = () => !!loss && openingOf(loss.at, true) === openingOf(now, true);

  // ---------- Half a minute of the market and, while a session runs, of its checks ----------
  const waves = at => { const seconds = (at - FIRST) / 1e3; return Math.sin(seconds / 2900 + 4) * 45e-5 + Math.sin(seconds / 1100) * 3e-4 + Math.sin(seconds / 410) * 12e-5; };
  function step() {
    now += STEP;
    const { kind } = marketAt(now, true)[0], alive = engine.life === "alive";
    if (kind !== "closed") {
      const move = (bell() * .00035 * rough + waves(now) - waves(now - STEP)) * (kind === "night" ? .15 : 1) + push(minuteOf(now));
      price.TQQQ *= 1 + 3 * move;
      price.SQQQ *= 1 - 3 * move;
      path.push([now, level *= 1 + move]);
      if (path.length > 1500) path = path.slice(-1000);  // The rules look back over one day at most.
    }
    if (engine.ending && alive) endNight();
    if (engine.running && alive) check();
  }
  function check() {
    const { expires_at, starts_at, allowed_symbols, ...limits } = setup.scope, { kind } = marketAt(now, limits.night)[0], what = trouble(minuteOf(now));
    if (expires_at && now >= Date.parse(expires_at)) return halt("Error", "The approved time window has ended");
    if (kind === "closed" || what === "silent") return;
    const unread = what[0] === "READ_UNAVAILABLE", blind = what === "blind", slow = what === "slow", stale = slow || what === "stale", night = kind === "night";
    if (!stale && !unread) quote();
    if (!blind && !unread) mark();
    const sent = latest();
    if (sent && !Array.isArray(what)) {
      if (sent.state === "unknown") sent.state = "open";  // It was found.
      if (sent.state === "open") if (sent.night) return waitForNight(sent, night); else fill(sent);
    }
    const state = judge(blind || stale, slow);
    const lacks = { ...blind && held && { [held.symbol]: "QUOTE_NOT_EXECUTABLE" }, ...!/^(ready|later)$/.test(state) && { signal: "" }, ...state === "no_prices" && { QQQ: "" } };
    const tell = (status, reasons, text) => record(status, reasons, text, lacks);
    const size = Math.min(limits.max_order_usd, limits.max_exposure_usd * setup.allocation_policy.max_etf_fraction - worth());
    /** Why a fund could not be bought now, had the rule asked for it. */
    const barred = symbol => lossDay() || loss?.paused ? "DAILY_LOSS_STOP" : night && size < price[symbol] * 1.0002 ? "ONE_SHARE_OVER_LIMIT" : counted().length >= limits.max_orders || traded() + size > limits.max_daily_notional_usd ? "ORDER_OR_DAILY_CAP"
      : latest() && now - latest().at < MIN ? "ORDER_RATE_LIMIT" : night ? nightPause() : "";
    const looking = /^(SETTLING|WAITING_FOR_YES)$/.test(what[0]);
    engine.outlook = blind || looking ? {} : { barred: held ? {} : Object.fromEntries(["SQQQ", "TQQQ"].filter(symbol => allowed_symbols.includes(symbol)).map(symbol => [symbol, barred(symbol)])), again_at: night && nextTry() ? iso(nextTry()) : null, due: [],
      blind_until: held && !night && engine.blind ? { [held.symbol]: iso(engine.blind + keeps(state) * MIN) } : {} };
    if (!looking) engine.outlook.held_until = held ? { [held.symbol]: iso(held.since + setup.allocation_policy.max_etf_holding_days * DAY) } : {};
    if (now < Date.parse(starts_at)) return tell("NO_TICKET", ["Authorization scope expired or not started"]);
    if (Array.isArray(what)) return tell(...what);
    if (blind && held) return tell("WAITING_ON_DATA", [`${held.symbol}: no usable quote`]);
    if (night && held && !held.at_night) return tell("NO_TICKET", [`${held.symbol}: BOUGHT_IN_THE_DAY`]);
    if (!lossDay() && marks[marks.length - 1].peak - total() >= limits.max_daily_loss_usd) loss = { at: now, paused: true };
    const send = (side, symbol, dollars, reason) => {
      const names = side === "sell" ? `${symbol}: ` : "", refused = night && nightPause() || latest() && now - latest().at < MIN && "ORDER_RATE_LIMIT";
      if (refused) return tell("RISK_BLOCKED", [names + refused]);
      const order = { at: now, side, symbol, dollars, quantity: null, price: null, state: "open", result: null, night, reasons: reason ? [reason] : [] };
      if (night) {
        order.limit = (side === "buy" ? Math.ceil(price[symbol] * 100.02) : Math.floor(price[symbol] * 99.98)) / 100;
        order.shares = Math.floor((side === "buy" ? dollars : Math.min(dollars, held.quantity * order.limit)) / order.limit + 1e-9);
        if (!order.shares) return tell("RISK_BLOCKED", [`${symbol}: ${side === "buy" ? "ONE_SHARE_OVER_LIMIT" : "LESS_THAN_ONE_SHARE"}`]);
        order.dollars = order.shares * order.limit;
      }
      orders.push(order);
      tell("RESPONSE_RECORDED", order.reasons, `${side} ${symbol}, about $${order.dollars.toFixed(2)}`);
    };
    const sell = reason => { engine.outlook.due = [held.symbol]; send("sell", held.symbol, limits.max_order_usd, reason); };
    if (!night && held?.at_night) return sell("BOUGHT_AT_NIGHT");
    if (held && now >= Date.parse(engine.outlook.held_until[held.symbol])) return sell("HOLDING_HORIZON_REACHED");
    if (state !== "ready" && state !== "later") return !held ? tell("NO_TICKET") : night ? tell("HOLDING_WITHOUT_DATA", [held.symbol]) : unseen() < keeps(state) ? tell("HOLDING_WITHOUT_DATA", [`${held.symbol}: ${unseen()} of ${keeps(state)} minutes`]) : sell("DATA_UNAVAILABLE");
    const { value, turns = {}, over } = engine.coverage.figures.gauge || {}, want = value > turns.TQQQ ? "TQQQ" : value < turns.SQQQ ? "SQQQ" : "";
    if (held && want !== held.symbol) return sell(want || !setup.strategy.interval_seconds ? "MOVE_TURNED_AROUND" : "RULE_WANTS_CASH");
    if (!over || !allowed_symbols.includes(want) || size < (night && held ? price[want] : 2)) return tell("NO_TICKET");
    if (lossDay() || loss?.paused) return tell("RISK_BLOCKED", ["DAILY_LOSS_STOP"]);
    if (counted().length >= limits.max_orders || traded() + size > limits.max_daily_notional_usd) return tell("RISK_BLOCKED", ["ORDER_OR_DAILY_CAP"]);
    send("buy", want, size);
  }
  /** What the real rule says of itself on such a day: its state, and the reason. */
  function judge(stale, slow) {
    const { name, interval_seconds, parameters: { opening_range_minutes: range } } = setup.strategy, { early, late, kept, warmup } = ruleOf(name);
    const later = range ? range - 31 + interval_seconds / 60 : 0, opened = openingOf(now), minute = (now - opened) / MIN, ready = readyAt(), collecting = now < ready;
    let [state, note] = stale ? ENGINE.stale : ready > opened + 31 * MIN || minute < 0 ? collecting && late[0] !== "not_today" ? early[0].slice(1) : late
      : early.filter(([from]) => from <= (collecting ? minute : Math.max(30, minute - later))).pop().slice(1);
    engine.blind = state === "ready" || state === "later" ? 0 : engine.blind || now;
    const left = keeps(state) - unseen();
    if (held && state === "not_today") note = kept.replace(/\S+ will be sold .*/, `${held.symbol} will be sold ${left > 0 ? `within ${left} minute${left > 1 ? "s" : ""} without a signal` : "now"}`);
    engine.coverage = { market_history_ready: state === "ready", rule_state: state, rule_note: note, warmup_minutes: warmup + later, strategy: labelOf(setup.strategy), collecting_prices: true, clock_slow: slow, missing: [], figures: figures(state) };
    return state;
  }
  /** The rule needs prices of half an hour. Each day and each night has its own. */
  const beganAt = () => Math.max(engine.began, marketAt(now, nightOn())[0].starts), readyAt = () => beganAt() + 30 * MIN;
  /** Minutes without a signal, and how many the engine keeps a fund without one. */
  const unseen = () => Math.floor((now - engine.blind) / MIN), keeps = state => ENGINE.blind[now < readyAt() && state !== "no_prices" ? 1 : 0];
  /** What the rule looks at, for the screens. */
  function figures(state) {
    const { name, interval_seconds, parameters: { opening_range_minutes: range = 0 } } = setup.strategy, { starts, ends } = marketAt(now, nightOn())[0], step = interval_seconds / 60, last = quotes[quotes.length - 1];
    const only_at_close = ruleOf(name).early.some(([, state]) => state === "later"), judges = starts + (step && (range || (name === "first_half_hour_momentum" ? 30 : 0)) + step) * MIN, known = state !== "not_today";
    return { rule: name, only_at_close, judges_from: known ? iso(judges) : null, buys_from: known ? iso(only_at_close ? ends - (30 - step) * MIN : judges) : null, trades: setup.scope.allowed_symbols.filter(symbol => symbol !== "QQQ").sort(),
      first_at: iso(beganAt()), needed: 30, done: Math.min(30, Math.max(0, now - beganAt()) / MIN), qqq: last ? [last[1], iso(last[0])] : null, gauge: state === "ready" ? gauge() : null };
  }
  /** Where the rule sees QQQ, and from where on it buys and sells each fund: by the move of up to two hours, by the one since the opening, or by the range
      after it. The rule of the first half hour never gets here: it lacks the last close. */
  function gauge() {
    const { breakout_buffer_bps: edge, opening_range_minutes: range, close_momentum_bps: least, lookback_minutes: back, entry_bps: entry } = setup.strategy.parameters, sure = setup.allocation_policy.min_regime_confidence, opened = openingOf(now);
    const allowed = sides => Object.fromEntries(Object.entries(sides).filter(([symbol]) => setup.scope.allowed_symbols.includes(symbol)));
    const seen = (value, buys, turns, rest) => ({ unit: "move", value, price: priceAt(level), settled: false, at: iso(now), first: null, first_at: null, range: null, buys: buys = allowed(buys), turns: allowed(turns), over: value >= buys.TQQQ ? "TQQQ" : value <= buys.SQQQ ? "SQQQ" : null, ...rest });
    const move = (from, to, turn, enough, first_at = null) => seen(to / from - 1, { SQQQ: -enough, TQQQ: enough }, { SQQQ: -turn, TQQQ: turn }, { price: priceAt(to), first: priceAt(from), first_at });
    if (back) {
      const begins = Math.max(now - back * MIN, beganAt()), [at, from] = path.find(([at]) => at >= begins);  // Once for all prices, else a night takes seconds to open.
      return move(from, level, 0, Math.max(entry / 1e4, sure * .005), iso(at));
    }
    const today = path.filter(([at]) => at >= opened), first = today.filter(([at]) => at <= opened + (range || 30) * MIN).map(([, level]) => level), enough = 4 * sure * (least || edge) / 1e4;
    if (least) return move(today[0][1], level, least / 1e4, enough);
    if (!range) return null;
    const [low, high] = [Math.min(...first) * 610, Math.max(...first) * 610], turns = { SQQQ: low * (1 - edge / 1e4), TQQQ: high * (1 + edge / 1e4) };
    return seen(level * 610, { SQQQ: turns.SQQQ / (1 + enough), TQQQ: turns.TQQQ * (1 + enough) }, turns, { unit: "price", range: [low, high] });
  }
  /** Whether the rule can still buy before the approval ends: the engine lets it run ahead to know that. */
  function canBuy(end) {
    const { profile: { name }, early, late } = ruleOf(setup.strategy.name), { max_orders, max_daily_notional_usd, night } = setup.scope, [current, next] = marketAt(now, night), opened = openingOf(now);
    const over = loss?.paused || lossDay() || counted().length >= max_orders || traded() + ENGINE.residue > max_daily_notional_usd;
    return name !== "cash" && (end > nextOpening(Math.max(now, opened)) || !over && (night ? end > (current.kind === "closed" ? next.starts : now) + 30 * MIN : now > opened + MIN ? late[0] === "ready" && end > now + 30 * MIN : early.some(([from, state]) => state === "ready" && opened + from * MIN < end)));
  }

  /** An order of the night waits for a minute. Then GRANDE asks for its end, and until that has come nothing else is sent. */
  function waitForNight(order, night) {
    if (!order.asked && now - order.at < MIN) { if (taken()) fill(order); }
    else if (!order.asked) order.asked = now;
    else endNight();
    if (order.state !== "open") return record("NO_TICKET");
    record("WAITING_ON_ORDER", [...night ? [] : ["NIGHT_ORDER_STAYS_OPEN"], `${order.symbol} ${order.side} is queued`]);
  }
  /** Robinhood ends the night order that was cancelled, unless a situation keeps it open. After a STOP nobody waits for longer than that. */
  function endNight() {
    const order = nightOrder();
    if (order && !order.stays) Object.assign(order, { state: "ended", ended: now });
    if (!engine.ending) return;
    Object.assign(engine, { ending: false, cancelled: !!order && !order.stays, stopped: engine.phase === "Stopped" ? iso(now) : null });
  }
  /** Until when nothing is tried after orders of this night that nobody took. */
  function nextTry() {
    const vain = orders.filter(order => order.at >= marketAt(now, true)[0].starts && order.state === "ended").length;
    return vain && latest().ended + [5, 15, 60][Math.min(vain, 3) - 1] * MIN;
  }
  /** Around 8 PM, around 4 AM and at the end of the night no order goes out. */
  const nearChange = (at, end = Infinity) => [Math.min(marketAt(at, true)[0].ends, end), ...[-810, -330, 630].map(minute => openingOf(at, true) + minute * MIN)].find(change => Math.abs(at - change) < 5 * MIN);
  /** The first moment from this one on at which one may, or 0 if the night or the approval ends before. */
  function nightOrderFrom(at, end = Infinity) {
    for (let change; (change = nearChange(at, end));) at = change + 5 * MIN;
    return at < end && marketAt(at, true)[0].kind === "night" ? at : 0;
  }
  /** Why no order of the night goes out now. */
  const nightPause = () => nearChange(now) ? "NIGHT_PAUSE" : now < nextTry() ? "NIGHT_ORDER_WAS_NOT_TAKEN" : "";

  function fill(order) {
    const { side, symbol, night } = order, buys = side === "buy", { max_order_usd } = setup.scope;
    order.price = night ? order.limit : price[symbol] * (buys ? 1.0006 : .9994);
    order.quantity = night ? order.shares : buys ? order.dollars / order.price : Math.min(held.quantity, max_order_usd / order.price);
    order.dollars = order.quantity * order.price;
    order.state = "filled";
    cash += (buys ? -1 : 1) * order.dollars;
    held = held || { symbol, quantity: 0, cost: 0, at_night: night, since: now, level };
    const paid = held.cost * order.quantity / (held.quantity || 1);
    if (!buys) {
      order.result = order.dollars - paid;
      lots.push({ at: iso(now).slice(0, 10), symbol, pnl: order.result, qqq: paid * (level / held.level - 1) });
    }
    held.cost += buys ? order.dollars : -paid;
    held.quantity += (buys ? 1 : -1) * order.quantity;
    if (held.quantity < 1e-6) held = undefined;
    mark();
  }
  /** Keep the account's value and the prices for the screens, and the day's result with its highest point for the loss stop. A new day goes on from the last one. */
  function mark(counts = true) {
    const at = iso(now), day = openingOf(now, true), before = marks[marks.length - 1];
    engine.money = { account: ACCOUNT, prices: { TQQQ: [price.TQQQ, at], SQQQ: [price.SQQQ, at] }, value: CASH + total(), value_at: at, ...counts && { marked_at: at } };
    if (!counts) return;
    if (before?.day !== day) marks.push({ day, peak: before ? before.last : 0 });
    const today = marks[marks.length - 1];
    Object.assign(today, { last: total(), peak: Math.max(today.peak, total()) });
  }
  const priceAt = level => Math.round(61e3 * level) / 100;
  /** QQQ as the engine reads it. */
  function quote() {
    if (!(now - quotes[quotes.length - 1]?.[0] <= 15 * MIN)) engine.began = now;  // After a longer gap it collects prices anew.
    quotes.push([now, priceAt(level)]);
    if (quotes.length > 12e3) quotes.splice(0, 4e3);  // The close before a long weekend stays.
  }
  /** What a check came to, as session_runtime.py keeps it for the status and the phone for the line of the day. */
  function record(status, reasons = [], text = "", lacks = {}) {
    const line = checks[checks.length - 1], number = marketAt(now, nightOn())[0].kind === "night" ? 1 : Math.max(1, Math.round(STEP / 1e3 / poll)), at = iso(now);
    if (line?.status === status && `${line.reasons}` === `${reasons}` && now - line.to <= GAP) { line.to = now; line.count += number; }
    else checks.push({ from: now, to: now, count: number, status, reasons });
    const { without = {}, unread_since, order = null } = engine.cycle, unread = status === "READ_UNAVAILABLE";
    engine.cycle = { status, submitted: !!text, reasons, at, outlook: engine.outlook, order: text ? { text, at } : order, holdings: held ? { [held.symbol]: held.quantity } : {}, unread_since: unread ? unread_since || at : null,
      without: unread ? without : Object.fromEntries(Object.entries(lacks).map(([name, cause]) => [name, [without[name]?.[0] || at, cause]])) };
  }
  /** The end of a session. An order of the day has long been filled then; one of the night is cancelled first. */
  function halt(phase, error = "") {
    Object.assign(engine, { running: false, phase, error, generation: engine.generation + 1, cancelled: false, stopped: phase === "Stopped" ? iso(now) : null });
    for (const order of orders) if (order.state === "open" && !order.night) fill(order);
    const order = nightOrder();
    if (!order) return;
    order.asked = now;
    Object.assign(engine, { ending: true, stopped: null });
  }

  // ---------- The page Strategy: what the real rules did on made-up days, for every step of their sliders. Python worked it out when this page was built ----------
  const learned = new Response(new Blob([Uint8Array.from(atob(ENGINE.answers), letter => letter.charCodeAt(0))]).stream().pipeThrough(new DecompressionStream("gzip"))).json();
  const same = (one, other) => JSON.stringify(one) === JSON.stringify(other), dayToday = () => ({ id: "today", short: "Today", name: "Today", opened: openingOf(now, true), seconds: 23400, now: Math.min(23400, Math.max(0, Math.round((now - openingOf(now, true)) / 1e3))) });
  /** Where the sliders stand for a rule as it was saved. */
  const valuesOf = async (mode, profile) => Object.values((await learned).rules[`${mode} ${profile.name} example`]).find(position => same(position.profile.parameters, profile.parameters))?.values;
  /** What GRANDE did today, from the orders of this demo. Those of the night stand beside the picture. */
  function doneToday(position) {
    const opened = openingOf(now, true), second = at => Math.round((at - opened) / 1e3), prices = path.filter(([at], i) => at >= opened && at < opened + 390 * MIN && i % 2 === 0).map(([at, level]) => [second(at), priceAt(level)]);
    const nearest = at => prices.reduce((best, point) => Math.abs(point[0] - at) < Math.abs(best[0] - at) ? point : best, prices[0])?.[1] ?? null;
    const done = grouped(orders.map(order => ({ ...order, at: iso(order.at) }))).reverse().filter(({ at, state }) => state === "filled" && at >= opened - 810 * MIN).map(({ at, side, symbol, dollars }) => ({ at: second(at), price: nearest(second(at)), buys: side === "buy", fund: symbol, why: usd(dollars) }));
    const others = done.filter(({ at }) => at < 0 || at >= 23400), counted = [[true, "buy"], [false, "sale"]].map(([buys, noun]) => [others.filter(mark => mark.buys === buys).length, noun]).filter(([number]) => number).map(([number, noun]) => count(number, noun));
    return { prices, position: { ...position, first: 0, closing: null, waits: "", later: "", from: "", near: null, lines: [], curves: [], stops: null, limit: "", real: true, marks: done.filter(mark => !others.includes(mark)), others, night: counted.length ? `${counted.join(" and ")} at night` : "" } };
  }
  /** Whether these limits are those of the tests of past years, and what an approval of this rule says then. */
  const asTested = ({ scope, allocation_policy }) => scope.allowed_symbols.length !== 1 && same(allocation_policy, example().allocation_policy);
  async function evidenceOf(strategy, night) {
    const { evidence, untried } = ruleOf(strategy.name), tested = asTested(setup), found = Object.values((await learned).rules[`f ${strategy.name} example`]).find(position => same(position.profile.parameters, strategy.parameters));
    return (tested && !changed(strategy) ? evidence : ENGINE.changed[(tested && found?.past || untried).line])[night ? 1 : 0];
  }
  /** After how many purchases the limits may stop the next one, as strategy_look.py counts. */
  function stopsAfter(marks, { scope, allocation_policy }) {
    const { max_orders, max_order_usd: least, max_daily_notional_usd: most } = scope, share = Math.min(scope.max_exposure_usd, allocation_policy.max_etf_fraction * engine.money?.value);
    if (!(share > 0 && max_orders > 0 && most > 0 && least > 0 && least <= Math.min(scope.max_exposure_usd, most))) return null;
    let sent = 0, traded = 0, holds = 0, bought = 0;
    for (const { buys } of marks) {
      if (buys && (sent >= max_orders || traded + ENGINE.residue > most)) return bought;
      if (buys) [holds, bought] = [Math.min(share, most - traded, (max_orders - sent) * least), bought + 1];
      traded += holds;
      sent += Math.ceil(holds / least - 1e-9);
    }
    return null;
  }
  /** What a choice costs, with Python's words. */
  function costOf({ profile: { name }, night, misses }, wanted) {
    const on = setup.scope.max_order_usd ? setup.scope.night : wanted, opened = openingOf(now), next = nextOpening(now), open = marketAt(now, false)[0].kind === "day", late = open && now > opened + misses * MIN;
    const day = new Date(next).toLocaleDateString("en-US", { weekday: "long", timeZone: "UTC" }), latest = new Date((open ? opened : next) + misses * MIN).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
    return [on && !(night && wanted) && (night || name === "cash" ? "Turns off night trading." : "Day only. Turns off night trading."), night && wanted && !on && "Turns on night trading.",
      misses !== null && (late ? `Buys from ${next - opened === DAY ? "tomorrow" : day}.` : `Start before ${latest}.`)].filter(Boolean);
  }
  async function lookAt({ name, day, mode, positions, prices, rule, night, form }) {
    if (scene === "computing") await (still ? new Promise(() => {}) : wait(3));
    const { shown, rules } = await learned, today = day === "today", steps = rules[`${mode} ${name} ${today ? "example" : day}`], { sliders, profile, night: nightly, untried } = ruleOf(name);
    const finer = rule && (rule.interval_seconds !== profile.interval_seconds || Object.entries(rule.parameters).some(([key, value]) => value !== profile.parameters[key] && !sliders.some(slider => slider.key === key)));
    const used = !engine.running && form || setup, funds = used.scope.allowed_symbols, one = mode === "f" && funds.length === 1;
    if (mode === "f" && used.allocation_policy.min_regime_confidence !== example().allocation_policy.min_regime_confidence) no("The demo knows only the preset confidence");
    const answer = positions.map(values => {
      const found = steps[JSON.stringify(values)];
      if (!found || finer) no("The demo knows only the steps of the sliders");
      if (today) return same(found.profile, setup.strategy) ? doneToday(found).position : no("The demo knows this only for the days before");
      if (mode !== "f") return found;
      const marks = one ? found.marks.filter(({ fund }) => funds.includes(fund)) : found.marks, stops = stopsAfter(marks, used);
      return { ...found, marks, near: one ? null : found.near, past: asTested(used) ? found.past : untried, stops, cost: costOf(ruleOf(name), night ?? wish),
        limit: stops === null ? "" : `Limits may stop after ${count(stops, "buy")}${(night ?? setup.scope.night) && nightly ? ", sooner after night trades" : ""}.` };
    });
    return { day: today ? dayToday() : shown[day].day, prices: !prices ? null : today ? doneToday().prices : shown[day].prices, positions: answer };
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
  const research = () => ({ enabled: false, running: !!run?.active, phase: run?.phase || "Off", bridge_path: null, orders_available: false, error: "", ...run && { desk: { cycle: run.history.length } }, paper: !run ? null : { ...ofRule(), source: "demo", active: run.active, initial_cash: `${run.start}`, trade_cash: `${run.trade}`, cash: `${run.cash}`,
    equity: `${run.equity}`, total_pnl: `${run.equity - run.start}`, fill_count: run.fills.length, closed_trades: run.wins + run.losses, wins: run.wins, losses: run.losses, equity_history: run.history } });

  // ---------- Past results, made up ----------
  let compared = false;
  function pastTrades() {
    const random = chance(3);
    for (const month of ["08", "09", "10", "11", "12"]) for (const day of ["04", "09", "14", "18", "22"]) {
      const some = Date.parse(`2026-${month}-${day}`), at = iso(some + [1, 0, 0, 0, 0, 0, 2][new Date(some).getUTCDay()] * DAY).slice(0, 10);  // Monday for a weekend.
      const cost = 10 + 20 * random(), trend = bell(random) * .012, symbol = random() < .55 ? "TQQQ" : "SQQQ", pnl = cost * (trend * 2 + bell(random) * .02 - .0012), paid = 40 + 30 * random(), quantity = cost / paid;
      lots.push({ at, symbol, pnl, qqq: cost * trend });
      const order = { symbol, quantity, state: "filled", night: false };
      orders.push({ ...order, at: Date.parse(`${at}T15:23Z`), side: "buy", dollars: cost, price: paid, result: null, reasons: [] }, { ...order, at: Date.parse(`${at}T18:41Z`), side: "sell", dollars: cost + pnl, price: (cost + pnl) / quantity, result: pnl, reasons: ["MOVE_TURNED_AROUND"] });
    }
  }
  function report(by) {
    const cents = value => Math.round(value * 100) / 100, groups = {}, days = list => new Set(list.map(lot => lot.at)).size, size = { month: 7, year: 4 }[by];
    const totals = (group, list) => {
      const mine = cents(list.reduce((sum, lot) => sum + lot.pnl, 0)), index = cents(list.reduce((sum, lot) => sum + lot.qqq, 0));
      return { group, sale_days: days(list), realized_pnl: mine, ...compared && { qqq_pnl: index, difference: cents(mine - index) } };
    };
    for (const lot of lots) { const group = size ? lot.at.slice(0, size) : lot.symbol; groups[group] = [...groups[group] || [], lot]; }
    return { totals: totals("Total", lots), groups: Object.entries(groups).map(([group, list]) => totals(group, list)), notes: [
      ...lots.length ? [`Dates covered: ${lots[0].at} to ${lots[lots.length - 1].at}.`] : [], `${days(lots)} sale day${days(lots) === 1 ? "" : "s"}: too few to judge an edge.`,
      "These are the fills that GRANDE recorded for its own live orders. It records neither share splits nor trades you make yourself, so after either of them these results can differ from what you really made or lost.",
      "Past results do not authorize or size any order."] };
  }

  // ---------- What Python answers to app_now: the status or what is saved, and the day ----------
  /** Robinhood ends an order of the night with its trading day, at 8 PM. */
  const endOf = order => openingOf(order.at, true) + 630 * MIN;
  /** What the records call open or held at Robinhood although no session answers for it. A running one tells its own part in its last check. */
  function left(running) {
    const open = running ? [] : orders.filter(({ state }) => state === "open" || state === "unknown"), sure = open.length > 0 && open.every(({ state }) => state === "open"), order = !running && nightOrder(), waits = order && endOf(order) > now;
    const sums = { ...elsewhere };
    if (held && !running) sums[held.symbol] = (sums[held.symbol] || 0) + held.quantity;
    return { order_unresolved: open.length > 0, ...engine.traded && { order_side: open.length && open.every(({ side }) => side === open[0].side) ? open[0].side : null,
      night_order: waits ? { text: `${order.side} ${order.shares} ${order.symbol} at $${order.limit.toFixed(2)}`, until: iso(endOf(order)) } : null, order_open: sure, order_over: sure && !waits && open.every(({ night }) => night), order_unclear: open.some(({ unclear }) => unclear) },
    held: Object.entries(sums).map(([symbol, quantity]) => `${quantity.toFixed(6)} ${symbol}`) };
  }
  const part = ({ kind, starts, ends }) => ({ kind, starts_at: iso(starts), ends_at: iso(ends) });
  function status() {
    const { running, connected, ending, generation, error, account, scope, stopped, cancelled, coverage, cycle, money } = engine, night = running && nightOn(), [current, next] = marketAt(now, night);
    const phase = /^(Error|Reviewed|Authorized|Stopped)$/.test(engine.phase) ? engine.phase : running ? current.kind === "closed" ? "Waiting for market" : "Running" : ending ? "Cancelling the night order" : connected ? "Connected" : "Idle";
    return { version: ENGINE.version, running, phase, account_masked: engine.reviewed ? MASKED : "", account, scope_digest: scope, connected, approvals_required: false, broker_context_seen: engine.signed, data_coverage: coverage, last_data_at: coverage.rule_state ? cycle.unread_since || cycle.at || null : null, last_cycle: cycle, money,
      market: { ...part(current), next: part(next), night }, research: research(), error, generation, ...left(running), ending_order: ending, order_look: "", stopping: ending, stopped_at: stopped, orders_cancelled: cancelled };
  }
  const listen = () => { last = copy(status()); seen = iso(now); unconfirmed = false; };
  /** What is on record while the engine does not answer. */
  function saved() {
    const { recorded, running, generation, life } = engine, behind = left(), answer = ENGINE.silent[recorded ? `${life === "none" ? "absent" : "mute"}, ${running ? "running" : "stopped"}` : "missing"];
    return recorded ? { ...answer, ...behind, generation, idle: answer.idle && !behind.order_unresolved } : answer;
  }

  const tell = order => {
    const { at, side, symbol, dollars, quantity, price, state, result, night, reasons, shares = side === "sell" ? quantity : null, limit = null } = order;
    return { at: iso(at), side, symbol, asked: shares, limit, dollars, quantity, price, state: state === "open" && night && endOf(order) <= now ? "over" : state, result, night, reasons: why(reasons) };
  };
  /** When the rule sells a fund even if QQQ does not turn: at the opening after the night that bought it, or after two days. */
  function sellsBy({ since, at_night }) {
    const due = since + 2 * DAY;
    return iso(!at_night && marketAt(due, false)[0].kind === "day" ? due : nextOpening(at_night ? since : due));
  }
  function day() {
    const { account } = engine, night = nightOn(), [current] = marketAt(now, night), opening = openingOf(now, night), open = trades(opening), began = opening - 810 * MIN;
    const [starts, ends] = current.kind === "night" ? [current.starts, current.ends] : open ? [opening, opening + 390 * MIN] : [], since = starts ? Math.min(began, starts) : began, prices = [], order = nightOrder();
    if (starts) for (const [at, price] of quotes) if (at >= starts && at < ends) {
      const seconds = (at - starts) / 1e3, newest = prices[prices.length - 1];
      if (newest && Math.floor(newest[0] / 180) === Math.floor(seconds / 180)) prices.pop();
      prices.push([seconds, price]);
    }
    const before = starts && marketAt(starts - 1, false)[0], closing = before && (before.kind === "day" ? before.ends : before.starts), [, base = null] = starts && quotes.filter(([at]) => at >= closing - 10 * MIN && at < closing).pop() || [];
    // A day's result counts from the last mark before it. The very first one began at nothing, unless there are older fills.
    const row = marks.findIndex(({ day }) => day === openingOf(now, true)), today = marks[row], earlier = marks[row - 1], known = today && (earlier || !orders.some(({ at }) => at < began));
    const carried = !!held && held.since < began, usd = known && today.last - (earlier ? earlier.last : 0);
    return { now: iso(now), began_at: iso(began), opens_at: open ? iso(opening) : null, closes_at: open ? iso(opening + 390 * MIN) : null, starts_at: starts ? iso(starts) : null, ends_at: ends ? iso(ends) : null, next_opens_at: iso(nextOpening(now)),
      checks: account ? checks.filter(({ to }) => to >= since).map(check => ({ ...check, from: iso(check.from), to: iso(check.to), said: said(check) })) : [], prices, base,
      orders: account ? orders.filter(({ at }) => at >= since).map(tell) : [], held: account && held ? [{ symbol: held.symbol, quantity: held.quantity, cost: held.cost, at_night: held.at_night, sells_by: sellsBy(held) }] : [], last_order_at: account && orders.length ? iso(latest().at) : null,
      night_order: account && order ? { side: order.side, symbol: order.symbol, shares: order.shares, price: order.limit, at: iso(order.at), asked: order.asked ? iso(order.asked) : null, waits_until: iso(order.at + MIN), until: iso(endOf(order)) } : null,
      limits: account ? limitsOf(setup.scope) : null, used: account && engine.traded ? { orders: counted().length, traded: traded() } : null, approval: account ? { starts_at: setup.scope.starts_at, expires_at: setup.scope.expires_at, night } : null, poll_seconds: account ? poll : null, account: account || null,
      loss: loss?.paused || lossDay() ? { at: iso(loss.at), today: lossDay(), paused: loss.paused, until: null } : null, lost: today ? today.peak - today.last : null,
      today: known ? { usd, since: carried && nextOpening(earlier ? earlier.day : held.since) < today.day ? iso(earlier ? earlier.day : held.since).slice(0, 10) : null, unsure: carried && !usd } : null, unread: "" };
  }

  // ---------- What it means, said as execution/situation.py and interfaces/phone_view.py say it. Only what cannot happen here is left out ----------
  const plainly = text => text.replace(/Robinhood [a-z]+_\w+ timed out after (\d+)s/g, "no answer within $1 seconds").replace(/Robinhood [a-z]+_\w+ /g, "the connection ").replace("the remote outcome is unknown", "nobody knows what became of the order");
  const why = reasons => plainly(reasons.join("; ")).replace(/\b([A-Z.]+ (?:buy|sell) is) (\w+)(?=;|$)/g, (all, order, state) => `${order} ${ENGINE.order_states[state] || "not filled yet"}`)
    .replace(/(\S+): \d+ of (\d+) minutes/g, "$1 is sold after $2 minutes without one").replace(/[A-Z]+(_[A-Z]+)+/g, code => ENGINE.reasons[code] || `safety check: ${code.toLowerCase().replace(/_/g, " ")}`);
  const said = ({ status, reasons }) => status ? `${ENGINE.checks[status]}${reasons.length ? `: ${why(reasons)}` : ""}` : "";
  const cents = value => value == null ? null : Number(value.toFixed(2)) + 0;
  const amount = value => value.toLocaleString("en-US", { maximumFractionDigits: value < 5e-5 ? 6 : 4 });
  const lasting = time => time >= 120 * MIN ? count(Math.floor(time / 60 / MIN), "hour") : count(Math.floor(time / MIN), "minute");
  const joined = (words, line) => `${words}${line && (/^[a-z]/.test(line) ? " " : ". ")}${line}.`;
  const sharesOf = held => Object.entries(held).map(([symbol, quantity]) => `${amount(quantity)} ${symbol}`).join(", ").replace(/, (?=[^,]*$)/, " and ");
  const fundsOf = symbols => symbols.length === 1 ? symbols[0] : `${symbols.length} funds`;
  const listed = texts => Object.fromEntries(texts.map(text => text.split(" ")).map(([quantity, symbol]) => [symbol, Number(quantity)]));
  const UNKNOWN = ["silent", "saved"], UNATTENDED = ["interrupted", "left", "ended", "differs", "stray", "order", "unsettled", "remains", "night"], BLIND = ["approve", "cancel", "sell", "broker", "checks", "prices", "quotes", "judging", "clock"], OVER = /^(No buying today|Buying no fund)$/;

  function view(status, last, day, device, { now, stopped, seen }) {
    const at = ms(now), { phase, error, ending_order: ending = false } = status, live = status.running === true, silent = status.worker_reachable === false, absent = status.absent === true;
    const cycle = status.last_cycle || {}, code = cycle.status, reasons = (cycle.reasons || []).join(" "), coverage = status.data_coverage || {}, { limits, used, loss } = day;
    const begins = ms(day.approval?.starts_at || 0), expires = ms(day.approval?.expires_at || null) || Infinity, early = begins > at;
    const nights = live ? status.market.night : !!day.approval?.night, [current, next] = marketAt(at, nights), trading = current.kind !== "closed", opens = nextOpening(at);
    const kept = day.held = day.held.filter(({ cost }) => cost > ENGINE.residue), fundsHeld = Object.fromEntries(kept.map(({ symbol, quantity }) => [symbol, quantity]));
    const held = live ? cycle.holdings || fundsHeld : listed(status.held), symbols = Object.keys(held), holds = symbols.length > 0, naming = sharesOf(held);
    const doubt = status.order_unresolved && !live && !ending, unsure = doubt && !holds;  // An order that nobody answers for may have changed what is held.

    /** Such as "10:31 AM" today, "Sun 5:00 PM", or "Jan 11, 9:30 AM" where the weekday alone could mean two days; `coming` calls the next day tomorrow. */
    const midnight = time => Date.parse(date(time, undefined, { year: "numeric" })), daysTo = time => Math.round((midnight(time) - midnight(at)) / DAY);
    const moment = time => `${!daysTo(time) ? "" : Math.abs(daysTo(time)) < 7 ? `${stamp(time, undefined, { weekday: "short" })} ` : `${stamp(time, undefined, { month: "short", day: "numeric" })}, `}${clock(time)}`;
    const coming = time => daysTo(time) === 1 ? `tomorrow ${clock(time)}` : moment(time);
    const minutes = Math.ceil((next.starts - at) / MIN), market = trading ? ["Ready", `Market open ${current.kind === "night" ? "at night " : ""}until ${clock(current.ends)}`]
      : minutes < 60 ? [`${minutes}`, `minute${minutes > 1 ? "s" : ""} until the market opens`] : ["Market closed", `Opens ${coming(next.starts)}`];

    // The figures: a value that is older than the last check has its time beside it.
    const source = status.money ? status : last, account = status.account || day.account, found = source.money || {}, purse = !account || found.account === account ? found : { prices: found.prices };
    const old = time => !!time && Math.abs(at - ms(time)) > MIN + (live ? 1e3 * day.poll_seconds : 0), { marked_at: marked = null, value_at = null, prices = {} } = purse;
    const result = day.today && !(day.today.unsure && !(marked >= day.began_at)) ? day.today : null, moves = kept.length > 0 || !!marked && (day.last_order_at || "") >= marked;
    const money = { value: cents(purse.value), value_at, value_old: old(value_at), today: cents(result?.usd), today_at: result && marked, today_old: !!result && (unsure || moves && (!marked || old(marked))), today_since: result?.since || null,
      held: !unsure && symbols.every(symbol => symbol in fundsHeld) ? kept.map(({ symbol, quantity, cost }) => {
        const [price, time = null] = prices[symbol] || [], paid = cents(cost), worth = price ? cents(quantity * price) : null;
        return { symbol, shares: quantity, paid, worth, gain: worth === null ? null : cents(worth - paid), at: time, old: old(time) };
      }) : null };
    const worths = money.held && money.held.map(item => item.old ? null : item.worth), done = used || { orders: 0, traded: 0 };
    const meters = limits && { exposure: [!worths || worths.includes(null) ? null : cents(worths.reduce((sum, worth) => sum + worth, 0)), limits.max_exposure_usd], traded: [cents(done.traded), limits.max_daily_notional_usd],
      orders: [done.orders, limits.max_orders], loss: [cents(day.lost), limits.max_daily_loss_usd] };

    // What rests until the opening, and the order of the night.
    const rests = live && nights && current.kind !== "day" ? Object.fromEntries(kept.filter(item => !item.at_night).map(({ symbol }) => [symbol, iso(opens)])) : {}, sellable = symbols.filter(symbol => !rests[symbol]);
    const sleeper = `${fundsOf(symbols)} rest${symbols.length === 1 ? "s" : ""}`, resting = holds && !sellable.length && (expires <= opens ? [sleeper, `Approval ends ${coming(expires)}`, `The approval ends ${coming(expires)}, before any sale`]
      : [sleeper, `Until ${coming(opens)}`, `${sleeper} until ${coming(opens)}`]);
    const order = day.night_order && (live || ending || ms(day.night_order.until) > at) ? day.night_order : null, state = order && (!live && !ending ? "left" : !ending && !order.asked && at < ms(order.waits_until) ? "waiting" : "cancelling");
    const night_order = order && { side: order.side, symbol: order.symbol, shares: order.shares, price: order.price, until: state === "waiting" ? order.waits_until : order.until, state };

    // What the rule does while it cannot buy: its words, its quiet line, and why.
    const checkedNow = trading && !!cycle.at && ms(cycle.at) >= current.starts, due = (symbol, minutes, sale) => expires <= at + minutes * MIN ? `The approval may end before ${symbol} is sold` : sale;
    const { rule_state: rule, warmup_minutes = 0 } = coverage, figures = coverage.figures || {}, first = ms(figures[{ later: "buys_from", warming: "judges_from" }[rule]]);
    /** When all prices are there, and when the rule can judge again what is held: 0 when that is no time. */
    const collected = rule === "collecting" ? Math.max(at, Math.ceil((ms(figures.first_at) || at) / 1e3 + figures.needed * 60) * 1e3) : at, judges = /^(collecting|warming)$/.test(rule) && ms(figures.judges_from), again = judges && Math.max(collected, judges) > at ? Math.max(collected, judges) : 0;
    /** What a rule that looks at QQQ only once has decided for today: the fund that it buys at its hour, or why it buys none. */
    const [chosen = null, few = ""] = (() => {
      const { settled, value, buys = {} } = figures.gauge || {}, fund = settled && Object.keys(buys).find(side => side === "TQQQ" ? value >= buys[side] : value <= buys[side]), hundredths = Math.trunc(Number((value * 1e4).toFixed(6)));
      if (!settled || fund || !/^(later|ready)$/.test(rule)) return [fund || undefined];
      return [null, `QQQ moved ${Math.abs(value) < Math.max(...Object.values(buys).map(Math.abs)) ? "only " : ""}${hundredths < 0 ? "−" : "+"}${Math.abs(hundredths / 100).toFixed(2)}% by ${clock(current.starts + 30 * MIN)}`];
    })();
    const [waits, waiting, cause] = (() => {
      if (!live || !checkedNow) return ["", "", ""];
      const over = few && !holds;
      let why = (coverage.rule_note || "").replace("10:00", clock(current.starts + 30 * MIN));
      if (!holds) why = why.replace(/\S+ will be sold .*/, ENGINE.waits);
      why = why.replace(/(\S+) will be sold within (\d+) .*/, (sale, symbol, minutes) => due(symbol, minutes, sale));
      if (over) why = `${few}. ${ENGINE.waits}`;
      if (expires <= opens) why = why.replace(ENGINE.waits, "It buys nothing before the approval ends");
      const later = at < first ? `Waiting for ${clock(first)}` : "Waiting for more prices";
      if (rule === "ready" && !holds && /^Cash /.test(coverage.strategy)) return ["Buying no fund", "The rule is Cash", ""];
      if (rule === "later" && !over) return holds ? ["", "", ""] : [later, "", why];
      if (rule === "not_today" || over) return ["No buying today", why.split(". ")[0], why];
      const words = { collecting: "Collecting prices", no_prices: /wide/.test(why) ? "QQQ quote too wide" : "No QQQ prices", warming: later }[rule] || "";
      return [words, words && "No buying yet", why];
    })();
    /** What is missing, or has been for so long: a way to sell a holding, a price of QQQ, a signal of the rule. */
    const lacking = least => Object.entries(cycle.without || {}).filter(([, [since]]) => ms(/^(WAITING_ON_ORDER|SETTLING|WAITING_FOR_YES)$/.test(code) && cycle.order ? cycle.order.at : cycle.at) - ms(since) >= least).map(([name]) => name);
    const slowed = code === "RISK_BLOCKED" && /(\S+: )ORDER_RATE_LIMIT|^ORDER_RATE_LIMIT$/.exec(reasons), most = limits ? limits.max_orders_per_minute : 1, slowly = `${most === 1 ? "one order" : `${most} orders`} a minute`, pace = slowed ? `${slowed[1] ? "Selling" : "Buying"}, ${slowly}` : "";
    /** When the engine sells what it cannot judge, where the market and the approval last until then and the rule cannot judge it before. */
    const blind = Object.fromEntries(Object.entries(cycle.outlook?.blind_until || {}).map(([symbol, time]) => [symbol, ms(time)]).filter(([, time]) => time < Math.min(current.ends, expires, again || Infinity)));
    const onItsWay = code === "RESPONSE_RECORDED" || code === "WAITING_ON_ORDER", spent = !!used && !!limits && (used.orders >= limits.max_orders || used.traded + ENGINE.residue > limits.max_daily_notional_usd);

    // Everything that is wrong, the worst first. `told` names it beside a worse one, and `bar` are its lines beside STOP.
    const troubles = [], add = (key, words, line, { text = "", told = words, bar } = {}) => troubles.push({ key, words, line, told, text: `${joined(words, line).slice(words.length)} ${text}`.trimEnd(), bar });
    const lost = status.order_unclear ? ENGINE.unresolved : status.order_over ? ENGINE.run_out : status.order_open ? ENGINE.left_open : ENGINE.unsettled;
    /** The same in few words, for a line that has more to tell. */
    const orderTold = status.night_order ? `An order may still be open until ${coming(ms(status.night_order.until))}` : status.order_unresolved ? lost[0] : "";
    const orderLeft = () => {
      if (status.night_order && !status.order_unclear) add("night", "An order may still be open", `Until ${coming(ms(status.night_order.until))}. Cancel it in the Robinhood app`,
        { text: `It is the night order to ${status.night_order.text}. Until then it can fill, and what the night bought is not sold before its end is known. After that Robinhood ends it by itself.` });
      else if (status.order_unresolved) add(status.order_unclear ? "order" : status.order_open ? "remains" : "unsettled", lost[0], lost[1], { text: lost[3] });
    };
    const nobody = `Nobody manages ${naming}${{ buy: ", maybe more", sell: ", maybe less" }[status.order_side] || ""}`, leftHere = () => {
      const here = symbols.filter(symbol => symbol in fundsHeld).length, away = here === symbols.length ? "" : here ? ", partly in another account" : ", in another account";
      add("left", "Nobody is watching", `${naming} still held${away}. GRANDE does not sell ${symbols.length === 1 ? "it" : "them"} now`, { told: nobody, text: `A new approval ${away && "of that account "}manages it again. ${ENGINE.sold_by_hand}` });
    };
    const unwatched = live && phase === "Running" && trading && cycle.at ? at - Math.max(ms(cycle.at), current.starts) : 0, checked = cycle.at ? `Checked ${moment(ms(cycle.at))}` : "No check yet";
    const silentFor = live && phase === "Running" && cycle.unread_since ? Math.max(current.starts, ms(cycle.unread_since)) : 0;
    const slow = coverage.clock_slow === true, looks = live && phase === "Running" && !slow && checkedNow, lacks = looks ? lacking(0) : [], lasts = looks && begins <= ms(cycle.at) - 5 * MIN ? lacking(5 * MIN) : [];
    const liveTroubles = () => {
      const closed = phase === "Waiting for market", quiet = silentFor && ms(cycle.at) - silentFor > 5 * MIN, stuck = sellable.filter(symbol => lasts.includes(symbol)), sent = order?.at || cycle.order?.at, hangs = code === "WAITING_ON_ORDER";
      if (code === "WAITING_FOR_YES") add("approve", "Robinhood wants your yes", `Answer in the Robinhood app${holds ? `. Until then ${naming} cannot be sold` : ""}`,
        { text: `Until then no other order is sent, not even a sale to limit a loss. ${ENGINE.alone}`, bar: ["Live, needs your yes", "In the Robinhood app"] });
      if (hangs && /NIGHT_ORDER_STAYS_OPEN/.test(reasons) || order?.asked && at - ms(order.asked) >= 5 * MIN && (closed || hangs)) add("cancel", "Night order still open", "Cancel it in the Robinhood app",
        { text: "GRANDE asks Robinhood again and again to cancel it. Until it ends, no other order is sent, not even a sale of what the night bought.", bar: ["Live, order open", sent ? `Since ${moment(ms(sent))}` : ""] });
      if (stuck.length) {
        const what = sharesOf(Object.fromEntries(stuck.map(symbol => [symbol, held[symbol]])));
        add("sell", "Cannot sell", `No usable price for ${what}`, { told: `Cannot sell ${what}`, text: "The loss can grow. If this lasts, use the Robinhood app.", bar: ["Live, cannot sell", `${fundsOf(stuck)}, no price`] });
      }
      if (loss) {
        const blocked = quiet || slow || early || lacks.some(name => sellable.includes(name)) || unwatched >= GAP || /^(READ_UNAVAILABLE|WAITING_ON_ORDER|SETTLING|WAITING_FOR_YES)$/.test(code), sales = closed ? "Market closed" : resting ? resting[2] : blocked ? "" : "It still sells";
        add("loss", loss.words, [loss.today ? "No more buys today" : "After the loss limit", sales].filter(Boolean).join(". "), { text: loss.text, bar: ["Live, only selling", loss.words] });
      }
      if (unwatched >= GAP) add("checks", "No checks", `for ${lasting(unwatched)}. Nothing is sold meanwhile`, { told: `No checks for ${lasting(unwatched)}`, text: "The loss can grow. If this lasts, use the Robinhood app.", bar: ["Live, no checks", `Since ${moment(at - unwatched)}`] });
      if (quiet) add("broker", "Robinhood is silent", `for ${lasting(at - silentFor)}. Nothing is sold meanwhile`, { told: `Robinhood silent for ${lasting(at - silentFor)}`, text: `${reasons && `${capital(plainly(reasons))}. `}${ENGINE.asking}`, bar: ["Live, no answer", `Since ${moment(silentFor)}`] });
      if (lasts.includes("signal") && sellable.length > stuck.length && !onItsWay && !pace && waits) judging();
      else if (!holds && lasts.includes("QQQ") && waits) add("quotes", waits, "No buying yet", { bar: ["Live, no prices", ""] });
      if (slow) add("clock", "Phone clock is slow", "Set it in Android's settings. Until then nothing trades", { bar: ["Live, clock is slow", "Nothing trades"] });
      if (code === "RISK_BLOCKED" && /: The broker/.test(reasons)) add("refused", "Order refused", "by Robinhood. GRANDE asks again", { told: "Robinhood refused an order", text: `${cycle.reasons.filter(reason => /: The broker/.test(reason)).join("; ")}. If this lasts, open the Robinhood app.`, bar: closed ? undefined : ["Live, order refused", "Asks again"] });
      const there = status.held.length && `${sharesOf(listed(status.held))} still held`;
      if (there || orderTold) add("elsewhere", "Left in another account", [there, orderTold].filter(Boolean).join(". "),
        { text: `GRANDE does not manage it there. Press STOP here and approve that account again, or cancel an open order in the Robinhood app.${there ? ` ${ENGINE.sold_by_hand}` : ""}` });
    };
    /** The rule has given no signal for a while, though its fund is held. Later comes the sale, unless the market or the approval ends before. */
    const judging = () => {
      const [, lasted, limit] = /\S+: (\d+) of (\d+) minutes/.exec(reasons) || [], [, within] = /will be sold within (\d+) minute/.exec(cause) || [], [soonest] = sellable.map(symbol => blind[symbol]).filter(Boolean).sort();
      const bar = soonest ? [`Live, holds ${fundsOf(symbols)}`, `Sells by ${coming(soonest)}`] : undefined, sale = limit ? ` ${due(symbols[0], limit - lasted, `GRANDE sells after ${limit} minutes without a signal`)}.` : "", text = `Nothing is bought meanwhile.${sale}`;
      if (rule === "not_today") add("judging", within && at + within * MIN < current.ends ? `Sale within ${lasting(within * MIN)}` : waits, waiting, { text: cause.includes(". ") ? `Nothing is bought meanwhile. ${cause.split(". ").slice(1).join(". ")}.` : text, bar });
      else if (lasts.includes("QQQ")) add("prices", waits, "No buying yet", { text: rule === "warming" ? `${cause}. ${text}` : text, bar: ["Live, no prices", ""] });
      else add("judging", waits, "The rule cannot judge yet", { text: rule === "warming" ? `${cause}. ${text}` : text, bar });
    };
    const mayTrade = silent ? !status.local_stop_recorded && (last.running === true || status.recorded_running === true) : live, since = seen ? moment(ms(seen)) : "", lookedAt = ms(last.last_cycle?.at || (day.checks[day.checks.length - 1] || {}).to);
    const silentTroubles = () => {
      if (mayTrade && !absent) add("silent", "May still trade", withHeld(since ? `No answer since ${since}` : "GRANDE does not answer", ""), { text: "Nobody knows what it does now. Look at the Robinhood app. STOP blocks new orders also without an answer.", bar: ["May still trade", since ? `No answer since ${since}` : "No answer"] });
      else if (status.local_stop_recorded && (stopped || !absent)) add("saved", "STOP not confirmed", "It may still trade", { told: "STOP is not confirmed", text: "STOP is saved and blocks new orders, but orders that were sent can still fill. Look at the Robinhood app.", bar: ["STOP not confirmed", "Press again"] });
      if (mayTrade && absent) add("interrupted", "Nobody is watching", holds ? `${naming} still held` : "Live was interrupted", { told: holds ? nobody : "Live was interrupted", text: "GRANDE was ended while it traded. Nothing is checked, bought or sold, and open orders stay at Robinhood.",
        bar: ["Live, interrupted", lookedAt ? `Last check ${moment(lookedAt)}` : "Nobody is watching"] });
      orderLeft();
      if (holds && status.local_stop_recorded) leftHere();
    };
    const ended = () => {
      const [, there, symbol, here] = /reports (\S+) (\w+) but GRANDE recorded (\d[\d.e-]*\d|\d)/.exec(error) || [];
      if (symbol) return add("differs", "Holdings differ", `Robinhood has ${amount(Number(there))} ${symbol}, GRANDE recorded ${amount(Number(here))}`, { text: `${error.split(". ").slice(1).join(". ") || error}.` });
      const [, stray] = /an open order that is not in GRANDE's records \((.+?)\)/.exec(error) || [];
      if (stray) return add("stray", "Ended by another order", [`Not from GRANDE: ${stray}`, holds && nobody].filter(Boolean).join(". "),
        { told: "Another order ended trading", text: "Let it finish or cancel it in the Robinhood app, then approve again. Holdings and open orders stay at Robinhood." });
      const words = /^The approved time window has ended/.test(error) ? "Approved time is over" : "Ended by itself";
      add("ended", words, [holds && nobody, orderTold].filter(Boolean).join(". ") || "Nothing is bought or sold now", { told: holds ? `${words}. ${nobody}` : words === "Ended by itself" ? "Trading ended by itself" : words,
        text: `${capital(plainly(error))}. Holdings and open orders stay at Robinhood.${orderTold && " You can cancel an open order in its app."}` });
    };
    /** The quiet line, and what is held of which neither it nor the large words speak. */
    const withHeld = (line, words) => {
      const told = `${words} ${line}`.replace(/\d+:\d\d\s[AP]M/g, "").match(/[\w.,]*\w/g) || [], rest = symbols.filter(symbol => !told.includes(symbol) || !told.includes(amount(held[symbol])));
      return [line, rest.length && `${sharesOf(Object.fromEntries(rest.map(symbol => [symbol, held[symbol]])))} ${rest.length < symbols.length ? "also " : ""}held`].filter(Boolean).join(". ");
    };
    if (loss) {
      const reached = `Reached ${daysTo(ms(loss.at)) ? `on ${date(ms(loss.at), undefined, { year: undefined })}` : `at ${clock(ms(loss.at))}`}.`;
      Object.assign(loss, { words: loss.today ? "Loss limit reached" : "Buying is paused", text: `${reached}${loss.paused ? ` ${loss.today ? "After today, buying" : "Buying"} stays off until you clear the pause.` : ""}` });
    }
    if (silent) silentTroubles(); else if (live) liveTroubles(); else if (!ending) { orderLeft(); if (phase === "Error" && error) ended(); else if (holds) leftHere(); }
    const own = troubles.length;
    if (device.battery_restricted) add("restricted", "Battery restricted", "Android may stop GRANDE", { text: "Allow GRANDE to use the battery in the background." });
    else if (device.battery_unrestricted === false) add("battery", "Android may stop checks", "", { text: "It does so while the screen is off. Then nothing is sold, and a loss can grow." });
    if (device.notifications_allowed === false) add("alarms", "Alarms are off", "", { text: "You would not hear that trading ended. Allow both kinds, Session and Alerts, with sound." });
    const android = troubles.slice(own);
    if (!live) troubles.length = own;

    // The day: when somebody looked, when nobody did, and when something was held, in the part of the market that is drawn.
    const parts = [];
    for (const symbol of [...new Set([...day.orders, ...day.held].map(item => item.symbol))].sort()) {
      const fills = day.orders.filter(item => item.symbol === symbol && item.quantity).map(({ at, side, quantity }) => [ms(at), side === "buy" ? quantity : -quantity]);
      let sum = (fundsHeld[symbol] || 0) - fills.reduce((sum, [, quantity]) => sum + quantity, 0), began = sum > 5e-5 ? 0 : null;
      for (const [time, quantity] of fills) {
        sum += quantity;
        if (began === null && sum > 5e-5) began = time; else if (began !== null && sum <= 5e-5) { parts.push([began, time]); began = null; }
      }
      if (began !== null) parts.push([began, null]);
    }
    const [open] = parts.filter(([, until]) => until === null), heldSince = open && open[0] || null, starts = ms(day.starts_at), end = Math.min(at, ms(day.ends_at));
    Object.assign(day, { seen: [], gaps: [], spans: [], since: starts && heldSince && iso(heldSince) });
    if (starts) {
      const looked = [], spans = list => list.map(ends => ends.map(time => iso(time)));
      for (const check of day.checks) { const before = looked[looked.length - 1], [from, to] = [ms(check.from), ms(check.to)]; if (before && from - before[1] <= GAP) before[1] = Math.max(to, before[1]); else looked.push([from, to]); }
      const newest = looked[looked.length - 1];
      if (newest && live && at - newest[1] <= GAP) newest[1] = at;
      const seen = looked.filter(([from, to]) => from <= end && to >= starts).map(([from, to]) => [Math.max(from, starts), Math.min(to, end)]), edges = [starts, ...seen.flat(), end], gaps = [];
      for (let i = 0; i < edges.length; i += 2) if (edges[i + 1] - edges[i] > GAP && looked.some(([from]) => from <= end)) gaps.push([iso(edges[i]), edges[i + 1] === end ? null : iso(edges[i + 1])]);
      Object.assign(day, { seen: spans(seen), gaps, spans: spans(parts.map(([from, to]) => [Math.max(from, starts), Math.min(to || end, end)]).filter(([from, to]) => from < to).sort(([a], [b]) => a - b)) });
    }

    // The one large thing.
    const paper = status.research?.paper, playing = !!paper?.active, digits = (status.account_masked || last.account_masked || day.account || (status.money || last.money)?.account || "").slice(-4), worst = troubles[0], has = keys => troubles.some(({ key }) => keys.includes(key));
    const mark = `${mayTrade ? `Live ${digits}` : digits ? `Account ${digits}` : "GRANDE Alpha"}${mayTrade && has(["interrupted"]) ? ", interrupted" : ""}`;
    const unsettled = (live ? /^(SETTLING|WAITING_FOR_YES)$/.test(code) : status.order_unresolved) || day.orders.some(({ state }) => /^(open|unknown|over)$/.test(state)), holding = holds ? `${naming} held` : unsure ? "Holdings not known" : unsettled ? "One order is still open" : "Nothing held", also = (line, word = holding) => holds ? `${line}. ${word}` : line;
    const calm = () => {
      if (!live) return playing ? ["paper", "No real money trades", "", "Play money"] : status.connected ? ["connected", phase === "Stopped" ? "Stopped" : "Connected", "Not trading"] : ["ready", ...market];
      if (code === "SETTLING") return ["settling", "Checking the last order", holds ? holding : "Nothing else is sent meanwhile"];
      if (phase === "Waiting for market" && !trading) return ["closed", market[0], also(market[1])];
      if (code === "READ_UNAVAILABLE") return ["asking", "Asking again", also("Robinhood did not answer")];
      if (!code) return ["starting", "Starting", also("The first check is running")];
      if (early) return ["begins", `Begins ${coming(begins)}`, also(holds ? "Nothing is sold before" : "Nothing is bought before")];
      if (onItsWay) return ["sent", "Order sent", also("Not filled yet")];
      const missing = begins > ms(cycle.at) ? [] : lacking(0), stuck = sellable.filter(symbol => missing.includes(symbol)).sort().join(" and ");
      const note = stuck ? `Cannot sell ${stuck} right now` : /^Selling/.test(pace) ? pace : resting ? resting[2] : holds && missing.includes("signal") ? waits : spent ? "No more buys today" : /ONE_SHARE_OVER_LIMIT/.test(reasons) ? "One share costs more than your limit" : pace || (code === "RISK_BLOCKED" ? "An order was held back" : waits || (code === "WAITING_ON_DATA" ? "Waiting for newer prices" : ""));
      if (!holds) return waits && note === waits ? ["watching", waits, !unsettled && waiting || holding] : ["watching", "Watching", note || holding];
      return ["holding", usd(kept.reduce((sum, { cost }) => sum + cost, 0)), `put into ${naming}${note ? `. ${note}` : heldSince ? ` at ${clock(heldSince)}` : ""}`];
    };
    let [key, words, line, name = mark] = worst ? [worst.key, worst.words, withHeld(troubles.length > 1 ? `${troubles[1].told}${troubles.length > 2 ? `, and ${troubles.length - 2} more` : ""}` : worst.line, worst.words)] : calm();
    if (ending) [key, words, line] = ["stopping", "Stopping", also("Cancelling the night order")];
    const light = has(UNKNOWN) ? "unknown" : has(UNATTENDED) && (holds || status.order_unresolved) ? "gone" : has(BLIND) || key === "starting" || key === "stopping" ? "veiled" : !live || !trading ? "none" : holds ? "warm" : "point";

    /** The two lines beside STOP: first a trouble, else what runs, and its next time or its last check. */
    const bar = () => {
      const show = (icon, line1, line2, play = false) => ({ icon, line1, line2: line2 || checked, play }), calm = ["loss", "judging"], alarm = troubles.find(({ key, bar }) => bar && !calm.includes(key));
      if (ending) return show("ring", "Stopping", "Ending the night order");
      if (alarm) return show(UNKNOWN.includes(alarm.key) ? "question" : "triangle", ...alarm.bar);
      if (!live) return playing ? show("flask", "Play money", paper.strategy_label ? `Day ${paper.equity_history.length > 30 ? 2 : 1} of 2` : `${30 - Math.floor(status.research.desk.cycle / 2)} min left`, true)
        : status.stopped_at && at - ms(status.stopped_at) < 1e4 ? show("square", "Stopped", status.order_unresolved ? "An order may be open" : holds ? `${symbols.length === 1 ? naming : fundsOf(symbols)} still held` : "Nothing held") : null;
      const icon = current.kind === "night" ? "moon" : holds ? "sun" : "half", sent = cycle.order, quiet = troubles.find(({ key, bar }) => bar && key === "judging") || troubles.find(({ key, bar }) => bar && key === "loss");
      const shut = phase === "Waiting for market" && !trading;
      if (code === "SETTLING") return show("ring", "Live, checking an order", `Sent ${moment(ms(sent.at))}`);
      if ((code || shut) && night_order && !(state === "cancelling" && !shut && code === "READ_UNAVAILABLE")) return show("moon", `Live, ${order.side}ing ${order.symbol}`, state === "waiting" ? `Order waits until ${coming(ms(night_order.until))}` : "Order is being cancelled");
      if (shut) return show("clock", "Live, market closed", `Opens ${coming(next.starts)}`);
      if (!code) return show("ring", "Live, starting", "Takes up to 3 minutes");
      if (early) return show("clock", "Live, waiting", `Until ${coming(begins)}`);
      if (onItsWay) return show("ring", `Live, ${sent.text.split(",")[0].replace(" ", "ing ")}`, `Sent ${moment(ms(sent.at))}`);
      if (code === "READ_UNAVAILABLE") return show("clock", "Live, waiting", "For Robinhood");
      if (resting) return show("moon", `Live, ${resting[0]}`, resting[1]);
      if (quiet) return show(icon, ...quiet.bar);
      if (holds || spent || !waits) return show(icon, holds ? spent ? "Live, only selling" : `Live, holds ${fundsOf(symbols)}` : spent ? "Live, no more buys" : "Live, watching");
      if (OVER.test(waits)) return show(icon, "Live, not buying");
      return at < first ? show("clock", "Live, waiting", `Until ${coming(first)}`) : show(icon, `Live, ${rule === "no_prices" ? "no prices" : "collecting prices"}`);
    };
    /** How far the next purchase or sale is, while nothing else is the question. */
    const watch = () => {
      const { outlook = {} } = cycle, fund = ["SQQQ", "TQQQ"].find(symbol => symbols.includes(symbol)) || null, night = current.kind === "night", unplanned = /^(WAITING_ON_DATA|BELOW_MINIMUM)$/.test(code);
      if (!live || stopped || !checkedNow || !coverage.figures || begins > ms(cycle.at) || /^(READ_UNAVAILABLE|SETTLING)$/.test(code) || has([...UNKNOWN, ...UNATTENDED, ...BLIND].filter(key => !/^(judging|quotes)$/.test(key))) || rests[fund]
        || !fund && (/^(RESPONSE_RECORDED|WAITING_ON_POSITION|WAITING_ON_ORDER)$/.test(code) || !outlook.barred && !unplanned)) return null;
      const gauge = rule === "ready" ? figures.gauge : null, { trades, needed } = figures, shown = sides => { const { unit, value, price, at, first, first_at, range } = gauge; return { unit, value, price, at, first, first_at, range, buys: null, turn: null, ...sides }; };
      const poll = day.poll_seconds, unsold = kept.some(item => item.at_night), time = at => at ? iso(at) : null, worded = reasons => why([[...new Set(reasons)].sort()].flat()), BRIEF = ["ORDER_RATE_LIMIT", "WAITING_ON_POSITION"];
      const found = { kind: "holding", why: "", line: "", fund, since: null, until: null, done: null, needed: null, gauge: null, barred: {}, sells_by: null, blind_by: null, ends: null, rule: figures.rule, trades, qqq: figures.qqq,
        every: night ? Math.max(poll, 30) : unsold ? Math.min(poll, 30) : poll };
      /** Why the last check did not send the order for this fund that was due. */
      const tried = fund => code !== "RISK_BLOCKED" && !unplanned ? "" : has(["refused"]) ? "Order refused" : cycle.reasons.filter(reason => !/: /.test(reason) || reason.startsWith(`${fund}: `)).map(reason => reason.replace(`${fund}: `, "")).filter(reason => !BRIEF.includes(reason)).join("; ");
      if (fund) {
        const nightly = kept.some(item => item.symbol === fund && item.at_night), latest = () => {
          let sale = ms(outlook.held_until?.[fund]), [part, after] = marketAt(sale, nightly && nights);
          if (!sale) return 0;
          if (part.kind === "closed") [sale, part] = [after.starts, after];
          if (part.kind === "night") sale = nightOrderFrom(sale) || nextOpening(sale);
          if (nightly) sale = Math.min(sale, night ? opens : current.starts);
          const judged = rule === "later" ? at : again;
          if (figures.only_at_close) sale = Math.min(sale, judged && judged < current.ends - 30 * MIN ? judged : opens + warmup_minutes * MIN);
          return rule === "not_today" ? Math.min(sale, blind[fund] || Infinity) : sale;
        }, sale = latest(), turn = gauge?.turns[fund] ?? null;
        if (outlook.due?.includes(fund) || turn !== null && (fund === "TQQQ" ? gauge.value < turn : gauge.value > turn) || !outlook.due && sale && sale <= ms(cycle.at)) {
          const refused = worded([tried(fund)]);
          return { ...found, kind: "selling", why: refused && capital(refused), line: refused ? "" : capital(slowly) };
        }
        const ends = expires < Infinity && (!sale || expires <= sale), lacks = waits && rule !== "not_today";
        return { ...found, until: time(again), line: pace, sells_by: ends ? null : time(sale), ends: ends ? iso(expires) : null, why: lacks ? waits : "", blind_by: lacks ? time(blind[fund]) : null,
          gauge: gauge && !gauge.settled && !(sale && sale <= at) ? shown({ turn: gauge.range || turn === null ? turn : gauge.first * (1 + turn) }) : null };
      }
      const lasts = reasons => reasons.split("; ").some(code => ENGINE.lasting.includes(code)), each = barred => Object.fromEntries(Object.entries(barred).map(([side, reasons]) => [side, worded([reasons])]));
      const blocked = (why, until = 0, barred = {}, line = "") => ({ ...found, kind: "blocked", why: capital(why), line, until: until > at ? iso(until) : null, barred: each(barred) });
      const possible = (time, part = current) => time >= part.ends ? 0 : part.kind === "night" ? nightOrderFrom(time, expires) : time < expires ? time : 0;
      /** The day that follows this night collects its own prices. */
      const byDay = time => possible(time) || (night && next.kind === "day" ? possible(next.starts + needed * MIN, next) : 0);
      let barred = { ...outlook.barred };
      if (!Object.keys(barred).length) barred = Object.fromEntries(["SQQQ", "TQQQ"].filter(side => trades.includes(side)).map(side => [side, ENGINE.checks[code]]));
      else {
        const quiet = night && nearChange(at, expires), gone = [...BRIEF, ...quiet ? [] : ["NIGHT_PAUSE"], ...ms(outlook.again_at) > at ? [] : ["NIGHT_ORDER_WAS_NOT_TAKEN"]], over = gauge?.over;
        if (over && !barred[over]) barred[over] = tried(over);
        for (const side in barred) {
          barred[side] = barred[side].split("; ").filter(reason => !gone.includes(reason)).join("; ");
          if (quiet && !lasts(barred[side])) barred[side] = "NIGHT_PAUSE";
        }
      }
      if (loss) return blocked(loss.words);
      if (chosen) barred = { [chosen]: barred[chosen] || "" };
      const all = Object.values(barred), prices = rule === "collecting" ? { since: figures.first_at, done: figures.done, needed } : {};
      if (rule !== "ready" && all.every(lasts)) return blocked(worded(all), 0, barred);
      if (OVER.test(waits)) return blocked(waits, 0, {}, waiting);
      const clocked = until => ({ ...found, kind: "time", since: iso(current.starts), fund: chosen, until: iso(until) });
      if (/^(collecting|later|warming)$/.test(rule)) {
        const from = ms(figures.buys_from);
        if (!from && rule === "collecting") return { ...found, ...prices, kind: "collecting" };
        if (!from || rule === "warming" && from <= at) return blocked(waits);
        const until = byDay(Math.max(collected, from));
        if (!until) return blocked(`No buy before the ${expires < (night && next.kind === "day" ? next : current).ends ? "approval ends" : "market closes"}`);
        return rule === "collecting" && from <= collected && until < current.ends ? { ...found, ...prices, kind: "collecting", until: iso(until) } : clocked(until);
      }
      if (!gauge) return blocked(waits || "Waiting for more prices");
      const buys = Object.fromEntries(["SQQQ", "TQQQ"].map(side => [side, barred[side] ? null : gauge.buys[side] ?? null]));
      if (!buys.SQQQ && !buys.TQQQ) {
        const ending = all.filter(reason => /^NIGHT_(PAUSE|ORDER_WAS_NOT_TAKEN)$/.test(reason)), until = ending.length && byDay(Math.max(at, ms(outlook.again_at)));
        return until >= current.ends ? clocked(until) : blocked(worded(ending.length ? ending : all), until, barred);
      }
      return buys[gauge.over] || gauge.settled ? null : { ...found, kind: "judging", barred: each(Object.fromEntries(Object.entries(barred).filter(([, reasons]) => reasons))), gauge: shown({ buys }) };
    };
    const plain = list => list.map(({ key, words, told, line, text }) => ({ key, words, told, line: line && `${capital(line)}.`, text }));
    const stretch = { kind: current.kind, starts_at: iso(current.starts), ends_at: iso(current.ends), next: { kind: next.kind, starts_at: iso(next.starts) }, night: nights };
    return { status, day, android: plain(android), told: { key, mark: name, words, lines: line ? line.split(". ") : [], troubles: plain(troubles), light, live, free: silent ? status.control_record === "missing" || status.local_stop_recorded : !live, held: unsure ? null : naming, holding, check: said(cycle),
      money, meters, share_prices: found.prices || {}, bar: bar(), stretch, night_order, rests, watch: watch(), signal: has(["prices", "quotes", "judging"]) ? "" : cause,
      market: (trading ? market[1] : joined(...market).slice(0, -1)).replace(/^Market /, "").replace("the market", "it") } };
  }

  // ---------- The operations ----------
  const alive = () => engine.life === "alive" || no("The local worker did not answer");
  const idle = text => engine.running && no(text);
  const hindered = () => device.battery_restricted ? no("Android's battery setting for GRANDE Alpha is Restricted, so Android would stop its checks. Choose another one first.")
    : device.notifications_allowed || no("GRANDE's notifications are off or its alerts are silent, so you would not hear its alarms. Change that in Android's settings first.");
  const launch = () => {
    if (engine.life === "none" && engine.running) no("A saved live session is still marked running, so nothing was started. End it with STOP, or resume it on Home");
    Object.assign(engine, { life: "alive", recorded: true });
  };
  const seconds = still ? 0 : 1e3, wait = time => new Promise(done => setTimeout(done, time * seconds));
  const connect = () => { launch(); Object.assign(engine, { connected: true, signed: true, phase: "Connected" }); mark(false); return { connected: true, accounts: [{ masked: MASKED, agentic_allowed: true }] }; };
  /** The same setup has the same digest. */
  const digest = () => { const draw = chance([...JSON.stringify(setup)].reduce((sum, letter) => Math.imul(sum, 31) + letter.codePointAt(0) >>> 0, 0)); return Array.from({ length: 64 }, () => (draw() * 16 | 0).toString(16)).join(""); };
  const reviewed = () => Object.assign(engine, { reviewed: true, account: ACCOUNT, scope: digest(), phase: "Reviewed", generation: engine.generation + 1, cycle: {} });

  const OPERATIONS = {
    app_device: () => device,
    app_battery_settings() { Object.assign(device, { battery_unrestricted: true, battery_restricted: false }); return {}; },
    app_notification_settings() { device.notifications_allowed = true; return {}; },
    app_bars: () => ({}),
    app_licences: () => ({ text: "The app shows the licence texts of its packages here." }),
    app_send_link: () => ({}),
    app_robinhood: () => ({ opened: true }),
    app_now({ device }) {
      if (engine.life === "alive") listen();
      GrandeHost.asked = JSON.stringify([engine.life === "alive" ? last : saved(), last, day(), device, { now: iso(now), stopped: unconfirmed && engine.life !== "none", seen }]);
      return { ...view(...JSON.parse(GrandeHost.asked)), sign_in: engine.link || "" };
    },
    app_orders({ before }) {
      const list = orders.filter(({ at }) => at < Date.parse(before)).reverse();
      return { orders: list.slice(0, 50).map(tell), more: list.length > 50 };
    },
    app_signed_in({ address }) {
      const [, given] = /callback\s*\?(.*)/.exec(address) || [], { code, error, state } = Object.fromEntries(new URLSearchParams(given));
      if (!engine.link) no("This sign-in is over; connect again");
      if (!state || !(code || error)) no("That is not the whole address");
      engine.link = "";
      const answer = connect();
      engine.signedIn(answer);
      return answer;
    },
    app_stop_fallback() {
      if (engine.deaf) no("The phone's own record cannot be written");
      if (!engine.recorded) no("Nothing was running, because no worker was ever started here");
      Object.assign(engine, { running: false, generation: engine.generation + 1 });
      unconfirmed = true;
      return { ...saved(), status_source: "durable_local_stop", stopped: true };
    },
    app_resume() {
      if (!engine.running) no("No saved session is marked running; review and start a new one");
      hindered();
      Object.assign(engine, { life: "alive", connected: true, phase: "Running", cycle: {} });
      return status();
    },
    app_sign_out() { const removed = engine.signed; engine.signed = false; return { stored_sign_in_removed: removed, provider_access_revoked: false, orders_cancelled: false }; },
    app_strategy_days: async () => ({ days: [...engine.running && trades(openingOf(now, true)) ? [dayToday()] : [], ...scene === "norecord" ? [] : (await learned).days] }),
    app_strategy_look: lookAt,
    app_setup_read: async () => ({ document: setup, poll_seconds: poll, night: wish, order: ENGINE.order, ready: !!setup.scope.max_order_usd && !outdated(setup.strategy) && ruleOf(setup.strategy.name).live, damaged: false,
      strategies: await Promise.all(RULES.map(async rule => rule.live && same(rule.profile.name, setup.strategy.name) ? { ...rule, values: await valuesOf("f", setup.strategy) || rule.values } : rule)), example: example(), amount_presets: ENGINE.presets,
      candidate_path: "demo", authorization_path: "demo", earnings_database: "demo" }),
    app_setup_save({ document, poll_seconds, night }) {
      idle("Not saved. A session still uses these limits, press STOP first");
      const { scope, strategy, allocation_policy: policy } = document, names = Object.fromEntries(ENGINE.fields), times = ([, , kind]) => kind === "time";
      for (const [key, label, kind] of [...ENGINE.fields.filter(field => !times(field)), ...ENGINE.fields.filter(times)]) {
        const value = scope[key], whole = kind === "integer";
        if (whole || kind === "number") { if (!(value > 0 && (!whole || Number.isInteger(value)))) no(`${label}: enter a positive ${whole ? "whole " : ""}number`); }
        else if (key !== "expires_at" && !(value || "").length) no(`${label}: fill in this field`);
      }
      if (!(poll_seconds >= .25 && poll_seconds <= 360)) no("Seconds between checks: enter 0.25 to 360");
      if (scope.account_number.length < 5) no(`${names.account_number}: enter the whole number`);
      for (const [group, name] of [[scope, key => names[key] || key], [policy, key => key], [document.earnings_thresholds, key => `earnings ${key}`]]) for (const [key, value] of Object.entries(group)) {
        const [least, most] = ENGINE.bounds[key] || ENGINE.bounds[/_usd$/.test(key) ? "usd" : "other"];
        if (typeof value === "number" && !(value >= least && value <= most)) no(`${name(key)}: enter at ${value < least ? `least ${least.toLocaleString("en-US")}` : `most ${most.toLocaleString("en-US")}`}`);
      }
      if (scope.loss_recovery_unit !== "manual" && !(scope.loss_recovery_delay > 0 && Number.isInteger(scope.loss_recovery_delay))) no("Timed loss recovery requires a positive integer delay");
      if (scope.expires_at && scope.expires_at <= scope.starts_at) no("Expiry must be after the start");
      if (scope.max_order_usd > Math.min(scope.max_exposure_usd, scope.max_daily_notional_usd)) no("Per-order limit cannot exceed exposure or daily traded amount");
      for (const [key, value] of Object.entries(policy)) if (!(value > 0)) no(`${key}: finite number required`);
      known(strategy);
      const { refusal, range, poll: slowest, day_only } = ruleOf(strategy.name);
      if (refusal || scope.night && day_only) no(refusal || day_only);
      within(strategy.parameters.opening_range_minutes, range[strategy.interval_seconds]);
      within(poll_seconds, slowest[strategy.interval_seconds]);
      [setup, poll, wish] = [document, poll_seconds, night];
      return { ready: true, damaged: false, poll_seconds, candidate_path: "demo", authorization_path: "demo", earnings_database: "demo" };
    },
    app_paper_journal: async () => ({ values: run?.strategy && await valuesOf("paper", run.strategy), session: run ? { ...ofRule(), strategy_profile: run.strategy, source: "demo", created_at: run.began, observed_at: iso(run.at), initial_cash: run.start, cash: run.cash, trade_cash: run.trade, realized_pnl: 0, fill_count: run.fills.length, equity: run.equity } : null,
      fills: run ? [...run.fills].reverse().slice(0, 100) : [], fill_count: run ? run.fills.length : 0 }),
    async app_trade_report({ by, download }) {
      if (!orders.length) no("GRANDE has not recorded a live trade here");
      if (download) { await wait(1); compared = true; }
      return report(by);
    },

    status: () => alive() && status(),
    async connect() {
      launch();
      await wait(1.5);
      return engine.refused ? new Promise(done => Object.assign(engine, { link: "https://robinhood.com/oauth?demo", signedIn: done })) : connect();  // As on a phone: a link for a PC comes first.
    },
    async review() {
      alive();
      idle("Stop trading before reviewing another candidate");
      const { strategy, scope, scope: { starts_at, expires_at, night, allowed_symbols, loss_recovery_unit: unit, loss_recovery_delay: delay } } = setup;
      if (expires_at && Date.parse(expires_at) <= now) no("The time window of this setup has ended; set a later end");
      await wait(.7);
      if (scope.account_number !== ACCOUNT) no("Robinhood account number: none of your accounts that allow Agentic trading has this number; check it");
      paperEnd();
      reviewed();
      return { account: ACCOUNT, account_masked: MASKED, scope_digest: engine.scope, allowed_symbols, limits: limitsOf(scope), allocation_policy: setup.allocation_policy, earnings_thresholds: setup.earnings_thresholds, loss_recovery: { unit, delay }, starts_at, expires_at,
        replaces_approval: !!engine.approved && engine.approved !== engine.scope, can_buy: canBuy(expires_at ? Date.parse(expires_at) : Infinity), night, evidence: await evidenceOf(strategy, night), strategy, strategy_label: labelOf(strategy), strategy_values: await valuesOf("f", strategy),
        orders_submitted: false, generation: engine.generation };
    },
    authorize({ phrase }) {
      hindered();
      alive();
      if (engine.running || !engine.scope) no("Review a stopped session before authorizing");
      if (phrase !== `AUTHORIZE ${engine.scope}`) no("Exact-scope authorization was declined");
      const already_approved = engine.approved === engine.scope;
      Object.assign(engine, { approved: engine.scope, phase: "Authorized" });
      return { authorized: true, scope_digest: engine.scope, already_approved, generation: engine.generation };
    },
    start({ scope_digest, expected_generation }) {
      hindered();
      alive();
      if (engine.ending) no("The last session is still ending, so nothing was started. Try again in a minute");
      if (scope_digest !== engine.scope) no("Start scope differs from the reviewed scope");
      if (expected_generation !== engine.generation) no("Worker control changed since review; review and approve again");
      if (engine.approved !== engine.scope) no("No saved approval was found; review and authorize this session first");
      Object.assign(engine, { running: true, traded: true, phase: "Running", error: "", generation: engine.generation + 1, blind: 0, cycle: {} });
      return status();
    },
    stop() {
      alive();
      paperEnd();
      if (engine.running) halt("Stopped"); else Object.assign(engine, { phase: "Stopped", generation: engine.generation + 1 });
      return status();
    },
    revoke({ phrase }) {
      launch();
      if (phrase !== `REVOKE ${engine.account}`) no("Exact-account revocation was declined");
      OPERATIONS.stop();
      if (engine.ending) endNight();  // The engine answers when it knows.
      engine.approved = "";
      return { revoked: true, orders_cancelled: engine.cancelled };
    },
    recovery_ack() { launch(); const cleared = !!loss?.paused; if (loss) loss.paused = false; return { recovery_pause_cleared: cleared, daily_loss_reset: false }; },
    resolve_order({ ref, phrase, order_id }) {
      launch();
      const lost = orders.filter(({ state }) => state === "unknown");
      if (!ref) return { unresolved: lost.map(({ at, symbol, side, dollars }) => ({ ref: "7b0f4c52-demo", state: "unknown", order_id: null, submitted_at: iso(at), symbol, side, dollar_amount: dollars, quantity: null, created_at: iso(at), market_hours: "regular_hours" })) };
      idle("Stop trading before resolving an order");
      if (phrase && phrase !== `${order_id ? "TAKE" : "RESOLVE"} ${ref}`) no("Order resolution was declined");
      if (!engine.connected) no("Connect the broker before resolving an order");
      const [order] = lost, { at, side, symbol, dollars } = order;
      if (!phrase) return { resolved: false, ref, reasons: ["TQQQ holdings differ from the recorded fills"], offer: { order_id: "demo-order", symbol, side, state: "filled", dollar_amount: dollars, quantity: dollars / price[symbol], created_at: iso(at) } };
      if (order_id) fill(order); else order.state = "absent";
      return { resolved: true, ref, state: order_id ? "taken_over" : "resolved_absent", doubt: "", counts_toward_daily_limits: true };
    },
    research_paper_start({ initial_cash, trade_cash, strategy }) {
      launch();
      idle("Paper research cannot run alongside the live trading session");
      const cash = Number(initial_cash || NaN), trade = Number(trade_cash || NaN);
      if (strategy) known(strategy);
      if (Number.isNaN(cash + trade)) no("Use a finite virtual dollar amount");
      if (!(cash >= 1 && cash <= 1e6 && trade >= 1 && trade <= cash)) no("Virtual cash must be $1–$1,000,000; each buy must be $1 up to virtual cash");
      if (strategy && trade > .4 * cash) no("Each buy can use at most 40% of the starting cash");
      paperStart(cash, trade, strategy);
      return research();
    },
    research_paper_stop() { paperEnd(); return research(); },
    shutdown() {
      alive();
      OPERATIONS.stop();
      if (engine.ending) endNight();
      const { account, connected, cancelled } = engine, open = orders.filter(({ state }) => state === "open").map(() => "demo-order"), positions = held ? [{ symbol: held.symbol, quantity: held.quantity }] : [];
      Object.assign(engine, { life: "none", connected: false });
      last = {};
      return { stopped: true, process_exiting: true, broker_verified: connected && !!account, orders_cancelled: cancelled, open_order_ids: open, positions, warning: !account ? "" : open.length + positions.length ? "Open orders or holdings remain at the broker" : "No open orders or holdings were observed at the broker" };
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
  const setUp = (scope = {}, minutes = 390, strategy = DEFAULT) => {
    connect();
    setup = { ...example(), strategy, scope: { ...example().scope, account_number: ACCOUNT, allowed_symbols: ["TQQQ", "SQQQ"], starts_at: iso(origin), expires_at: iso(origin + minutes * MIN), night: ruleOf(strategy.name).night, ...scope } };
  };
  /** Let a session run until so many minutes after the opening of the market, from there or from a later minute. */
  const trade = (minutes, scope, ends, rule, begins = 0) => {
    rough = .2;
    now = origin;
    quotes.push([marketAt(now - 1, false)[0].starts - MIN, 608.9]);  // Of the last close.
    setUp(scope, ends, rule);
    pass(begins);
    reviewed();
    engine.approved = engine.scope;
    OPERATIONS.start({ scope_digest: engine.scope, expected_generation: engine.generation });
    pass(minutes);
  };
  const pass = minute => { while (minuteOf(now) < minute) step(); };
  const rise = (from, to, speed = .00008) => minute => minute > from && minute < to ? speed : 0;
  /** The answer to a purchase does not say what became of it, and for some minutes the checks say this of it. */
  const lose = (minute, status, lasts) => {
    trade(minute);
    orders.push({ at: now, side: "buy", symbol: "TQQQ", dollars: 10, quantity: null, price: null, state: "unknown", result: null, night: false, reasons: [] });
    engine.cycle.order = { text: "buy TQQQ, about $10.00", at: iso(now) };
    trouble = at => at < minute + lasts ? [status, ["TQQQ buy"]] : "";
    pass(minute + 2);
  };
  /** The night, until so many minutes after the close. It begins just before that, so that the day has bought nothing. */
  const night = (minutes, scope, begins = 385) => trade(390 + minutes, { expires_at: null, max_order_usd: 100, max_exposure_usd: 500, max_daily_notional_usd: 1000, ...scope }, undefined, undefined, begins);
  /** At night QQQ falls, so GRANDE wants the other fund. Nobody takes the order. */
  const nightBuy = (after = 0) => {
    push = rise(890, 960, -.0001);
    taken = () => false;
    night(490);
    while (!nightOrder()) step();
    for (let n = 0; n < after; n++) step();
  };
  const press = async id => {
    let button;
    while (!(button = document.getElementById(id)) || button.getAttribute("aria-disabled")) await new Promise(done => setTimeout(done, 30));
    button.click();
  };
  const page = (name, ...buttons) => async () => { location.hash = name; for (const id of buttons) await press(id); };
  const typeWord = async (id, word) => { await press(id); document.getElementById(id).value = word; document.getElementById(id).dispatchEvent(new Event("input", { bubbles: true })); };
  const bought = () => { push = rise(35, 110); };
  const breakout = (parameters = {}) => { const { profile } = ruleOf("opening_breakout"); return { ...profile, parameters: { ...profile.parameters, ...parameters } }; };
  const choose = (place, name) => page(`${place}/rule`, `rule-${name}`);
  const SITUATIONS = {
    first: ["First opening", () => {}],
    paper: ["Play money", () => { launch(); paperStart(1000, 100); for (let n = 0; n < 38; n++) paperStep(); }, page("practice")],
    paperrule: ["Play money with a fund strategy", () => { launch(); paperStart(1000, 100, ruleOf("opening_breakout").profile); for (let n = 0; n < 38; n++) paperStep(); }, page("practice")],
    paperend: ["Play money has ended", () => { launch(); paperStart(1000, 100); while (run.active) paperStep(); }, page("practice")],
    setup: ["Set limits", () => { connect(); setup.scope.account_number = ACCOUNT; }, page("limits")],
    strategy: ["Choose a strategy", () => { connect(); setup.scope.account_number = ACCOUNT; }, page("limits/rule")],
    savedrule: ["The saved strategy", () => { now = origin + 12 * MIN; setUp(); }, page("limits/rule")],
    ownvalues: ["A strategy with values of your own", () => { now = origin + 12 * MIN; setUp({}, 390, { ...DEFAULT, parameters: { ...DEFAULT.parameters, lookback_minutes: 100, entry_bps: 50 } }); }, page("limits/rule")],
    breakout: ["Another strategy", () => { now = origin + 12 * MIN; setUp(); }, choose("limits", "opening_breakout")],
    speed: ["First derivative", () => {}, page("practice/rule")],
    bend: ["Second derivative", () => {}, choose("practice", "bend")],
    norecord: ["No day recorded yet", () => connect(), page("limits/rule")],
    computing: ["The strategy is computing", () => connect(), page("limits/rule")],
    liverule: ["What GRANDE did today", () => { push = minute => rise(50, 120)(minute) - rise(170, 230)(minute); trade(262, { allowed_symbols: ["TQQQ"], max_orders: 8 }); }, page("limits/rule")],
    outdated: ["Strategy has changed", () => { now = origin + 12 * MIN; setUp(); setup.strategy = { ...DEFAULT, version: 0 }; }, page("limits")],
    paperonly: ["Strategy is only for play money", () => { now = origin + 12 * MIN; setUp({}, 390, ruleOf("ema_momentum").profile); }, page("limits")],
    review: ["Review", () => { now = origin + 12 * MIN; setUp(); }, page("limits")],
    approve: ["Approve and start", () => { now = origin + 12 * MIN; setUp(); }, page("limits", "do-review")],
    collecting: ["Collecting prices", () => trade(17)],
    range: ["Between the edges of the opening range", () => { push = minute => rise(4, 14)(minute) - rise(14, 24)(minute); trade(118, {}, 390, breakout()); }],
    lastmove: ["In the last half hour", () => trade(374, {}, 390, ruleOf("close_momentum").profile)],
    onefund: ["Only one fund can be bought", () => night(380, { max_order_usd: 40 })],
    waiting: ["Waiting for the first signal", () => trade(45, {}, 390, breakout({ opening_range_minutes: 60 }))],
    lasthour: ["Rule for the last half hour", () => trade(130, {}, 390, ruleOf("close_momentum").profile)],
    nottoday: ["Began too late for the rule", () => trade(64, {}, 390, breakout(), 52)],
    noprices: ["No price of QQQ", () => { trouble = minute => minute > 100 ? "stale" : ""; trade(108); }],
    kept: ["Began too late, still holding", () => {
      origin += DAY;
      const at = origin - DAY + 250 * MIN, quantity = 10 / price.TQQQ, order = { side: "buy", symbol: "TQQQ", dollars: 10, quantity, price: price.TQQQ, state: "filled", result: null, night: false, reasons: [] };
      orders.push({ at, ...order });
      held = { symbol: "TQQQ", quantity, cost: 10, at_night: false, since: at, level };
      marks.push({ day: origin - DAY, last: 0, peak: 0 });
      cash = -10;
      trade(64, {}, 390, breakout(), 52);
    }],
    watching: ["Watching", () => trade(130)],
    holding: ["Holding", () => { bought(); trade(200); }],
    turned: ["QQQ has turned", () => { push = minute => rise(50, 120)(minute) - rise(170, 230)(minute); trade(170, { max_order_usd: 4, max_orders: 8 }); while (!engine.outlook.due.length || latest().side === "buy") step(); }],
    sold: ["Bought and sold", () => { push = minute => rise(50, 120)(minute) - rise(170, 230)(minute); trade(262, { allowed_symbols: ["TQQQ"], max_orders: 8 }); }],
    cash: ["Sold because the rule asks for cash", () => { push = minute => rise(35, 90)(minute) - rise(110, 390)(minute); trade(110, {}, 390, breakout()); while (held) step(); }],
    limit: ["Orders of the day used up", () => { push = minute => rise(50, 120)(minute) - rise(170, 300)(minute); trade(300, { max_order_usd: 4, allowed_symbols: ["TQQQ"] }); }],
    loss: ["Daily loss limit", () => { push = minute => rise(40, 90)(minute) - rise(100, 112, .0009)(minute); trade(140, { max_order_usd: 100, max_exposure_usd: 1200, max_daily_notional_usd: 800, max_daily_loss_usd: 4 }); }],
    paused: ["Loss pause of an earlier day", () => { loss = { at: origin - 4120 * MIN, paused: true }; trade(70); }],
    gap: ["Phone was asleep", () => { push = minute => rise(35, 110)(minute) + rise(180, 225, .00003)(minute); trouble = minute => minute > 142 && minute < 180 ? "silent" : ""; trade(225); }],
    refused: ["Robinhood refuses an order", () => { bought(); trouble = minute => minute > 95 ? ["RISK_BLOCKED", ["TQQQ: The broker refused to check this order"]] : ""; trade(104); }],
    unreachable: ["Robinhood does not answer", () => { bought(); trouble = minute => minute > 200 ? ["READ_UNAVAILABLE"] : ""; trade(209); }],
    blind: ["Nothing can be sold", () => { bought(); trouble = minute => minute > 200 ? "blind" : ""; trade(209); }],
    clock: ["Phone's clock is slow", () => { trouble = minute => minute > 50 ? "slow" : ""; trade(55); }],
    battery: ["Android may stop the app", () => { Object.assign(device, { battery_unrestricted: false, notifications_allowed: true }); bought(); trade(160); device.notifications_allowed = false; }],
    restricted: ["Android prevents a session", () => { now = origin + 12 * MIN; Object.assign(device, { battery_unrestricted: false, battery_restricted: true }); setUp(); }, page("limits", "do-review")],
    stalled: ["GRANDE has stopped checking", () => { bought(); trouble = minute => minute > 170 ? "silent" : ""; trade(190); }],
    noanswer: ["Engine does not answer", () => { bought(); trade(190); listen(); engine.life = "mute"; }],
    interrupted: ["Android ended the app", () => { bought(); trade(190); listen(); engine.life = "none"; now += 26 * MIN; }],
    uncertain: ["Order without an answer", () => lose(84, "SETTLING", 8)],
    asked: ["Robinhood asks you first", () => lose(84, "WAITING_FOR_YES", 1e3)],
    unclear: ["Only you can tell", () => { lose(84, "SETTLING", 8); latest().unclear = true; halt("Error", "Order to buy TQQQ, about $10.00: TQQQ holdings differ from the recorded fills. Choose Resolve the order"); now += 3 * MIN; }],
    over: ["Approved time is over", () => { bought(); trade(200, {}, 180); }],
    stopped: ["Stopped while holding", () => { bought(); trade(180); halt("Stopped"); now += 4 * MIN; }],
    held: ["Opened again, still holding", () => { bought(); trade(180); halt("Stopped"); engine.life = "none"; now += 70 * MIN; }],
    elsewhere: ["Left in another account", () => { elsewhere = { TQQQ: .3282 }; trade(130); }],
    differs: ["Sold by the owner himself", () => { bought(); trade(180); halt("Error", `The broker reports 0.0 TQQQ but GRANDE recorded ${held.quantity.toFixed(6)}. It cannot trade this account until they match`); }],
    after: ["After the close", () => { bought(); trade(430, { expires_at: iso(origin + DAY + 390 * MIN), night: false }); }],
    closed: ["Exchange closed", () => { origin = HOLIDAY; now = origin + 95 * MIN; }],
    firstbuy: ["Bought, nothing sold yet", () => { bought(); trade(150); }, page("activity/results")],
    results: ["Results", () => { pastTrades(); setUp(); Object.assign(engine, { account: ACCOUNT, traded: true }); }, page("activity/results", "do-compare")],
    starting: ["Live has just started", () => { trade(3); engine.cycle = {}; checks.length = 0; }],
    night: ["Night market", () => night(380)],
    rests: ["What was bought in the day rests", () => { push = rise(290, 380); night(380, {}, 0); }],
    nightorder: ["An order waits at night", () => nightBuy()],
    nightcancel: ["The night order is withdrawn", () => nightBuy(2)],
    nightstays: ["The night order does not end", () => { nightBuy(); nightOrder().stays = true; for (let n = 0; n < 14; n++) step(); }],
    nightsmall: ["One share costs more than an order", () => { push = rise(720, 800); night(380, { max_order_usd: 10 }); }],
    nightheld: ["Bought at night", () => { taken = () => true; push = rise(890, 960, -.0001); night(560); }],
    nightopen: ["Cut off with an order at night", () => { nightBuy(); nightOrder().stays = true; halt("Error", ENGINE.connection_lost); step(); now += 9 * MIN; }],
    stopping: ["Stopping", () => { nightBuy(1); halt("Stopped"); }],
    stopfailed: ["STOP has failed", () => { bought(); trade(190); listen(); engine.life = "mute"; engine.deaf = true; }, () => press("stop")],
    weekend: ["Weekend", () => { origin += 4 * DAY; push = rise(290, 380); trade(1535, { expires_at: null }); }],
    connected: ["Connected, nothing set", () => { now = origin + 12 * MIN; connect(); now += 9 * MIN; }],
    approved: ["Just approved", () => { now = origin + 12 * MIN; setUp(); }, async () => { await page("limits", "do-review")(); await typeWord("word-approve", "AUTHORIZE"); await press("do-approve"); }],
    running: ["Limits while it trades", () => { bought(); trade(200); }, page("limits")],
    signin: ["Sign in on a PC", () => { engine.refused = true; }, page("limits/connect", "do-connect")],
  };
  const [, prepare, turnTo] = SITUATIONS[scene] || SITUATIONS.first;
  prepare();
  const { hash } = location;  // An address that was asked for comes after the scene's own page.
  if (turnTo) addEventListener("load", () => setTimeout(async () => { await turnTo(); if (hash) location.hash = hash; }));  // While it loads, Back would leave the page.
  if (!still) setInterval(() => {
    step(), step();
    if (run?.active) paperStep(), paperStep();
  }, 1e3);

  // ---------- What tells the demo from the app: the word "Demo" on every page, which opens the list of situations ----------
  document.head.insertAdjacentHTML("beforeend", `<style>#demo{position:fixed;top:calc(8px + var(--top));right:calc(60px + var(--right));z-index:2;min-height:48px;padding:0 8px;font-size:min(1rem,24px);font-weight:650;color:var(--primary)}
    .sub #demo{right:calc(16px + var(--right))}
    .sub h1{margin-right:56px}
    .big #demo{display:none}
    @media (max-height:699px){#demo{top:var(--top)}}
    @media (min-width:600px){#demo{right:calc(16px + var(--right))}}</style>`);
  document.body.insertAdjacentHTML("beforeend", `<button id="demo" aria-label="Demo: show situations">Demo</button>`);
  document.getElementById("demo").onclick = () => go(`${placeOf(shown)}/demo`);
  addEventListener("DOMContentLoaded", () => {
    for (const place of [...Object.keys(PLACES), "settings"]) SHEETS[`${place}/demo`] = () => ({ title: "Demo", body: h`<p>Everything is made up. One second is one minute.</p>${Object.entries(SITUATIONS).map(([name, [title]]) => h`<a class="row" href="?scene=${name}"><b>${title}</b></a>`)}` });
  });
})();
