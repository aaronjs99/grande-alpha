/* The made-up engine of the browser demo, in the place of Android's GrandeHost. The app is built without this file.
   Prices are random steps without any drift and every order pays a cost, so a loss is at least as likely as a gain.
   Answers follow interfaces/phone.py and execution/session_worker.py, with their words.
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
  const MIN = 6e4, STEP = 3e4, ACCOUNT = "5550004821", MASKED = "••••4821", LOST = ": the reply was lost (TimeoutError), so it may be at the broker";
  const iso = at => new Date(at).toISOString(), no = text => { throw Error(text); };
  const hex = () => Array.from({ length: 64 }, () => (random() * 16 | 0).toString(16)).join("");

  // ---------- One made-up trading day, Monday, January 11, 2027 ----------
  let open = Date.parse("2027-01-11T14:30Z"), next = open + 1440 * MIN, closed = false, rough = 1, push = () => 0, trouble = () => "";
  let now = open - 12 * MIN, level = 1, held, price = { TQQQ: 60 + 30 * random(), SQQQ: 14 + 8 * random() };
  const path = [], close = () => open + 390 * MIN;
  const engine = { life: "none", recorded: "missing", saved: false, running: false, connected: false, generation: 0, phase: "Idle", error: "", account: "", scope: "", approved: "" };
  const device = { version: "0.29.0", battery_unrestricted: true, battery_restricted: false, notifications_allowed: true, font_scale: Number(query.get("text")) || 1, dark: null };
  const checks = [], orders = [];
  let cycle = {}, ready = 0, best = 0, cash = 0, loss, poll = 5, terms;
  let setup = {
    schema_version: 1,
    scope: { account_number: ACCOUNT, allowed_symbols: [], starts_at: null, expires_at: null, max_order_usd: null, max_exposure_usd: null, max_daily_notional_usd: null, max_daily_loss_usd: null,
      max_orders: null, max_orders_per_minute: null, max_spread_bps: null, max_quote_age_seconds: null, loss_recovery_delay: null, loss_recovery_unit: "manual" },
    allocation_policy: { max_invested_fraction: .8, max_stock_fraction: .6, max_etf_fraction: .2, max_single_stock_fraction: .2, max_sector_fraction: .4, max_gross_leverage_proxy: 1, volatility_floor: .01, max_daily_volatility: .1, min_regime_confidence: .6,
      max_spread_bps: 20, max_signal_age_seconds: 30, max_risk_age_days: 3, max_stock_holding_days: 20, max_etf_holding_days: 2, rebalance_band_fraction: .03 },
    earnings_thresholds: { max_event_age_days: null, max_quote_age_seconds: null, max_spread_bps: null, min_momentum_bps: null, min_surprise_bps: null },
  };
  const example = () => ({ ...setup,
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
    if (what) return record(...what);
    const last = orders[orders.length - 1];
    if (last?.state === "open") fill(last);
    best = Math.max(best, cash + worth());
    if (!lossDay() && best - cash - worth() >= limits.max_daily_loss_usd) loss = { at: now, paused: true };
    if (now < ready) return record("NO_TICKET");
    const past = path.find(([at]) => at >= now - 120 * MIN)[1], trend = level / past - 1;
    if (held && (trend > 0) !== (held.symbol === "TQQQ")) return order("sell", held.symbol, Math.min(limits.max_order_usd, worth()), "MOVE_TURNED_AROUND");
    const want = trend > 0 ? "TQQQ" : "SQQQ", size = Math.min(limits.max_order_usd, limits.max_exposure_usd * setup.allocation_policy.max_etf_fraction - worth());
    if (Math.abs(trend) < .003 || !allowed_symbols.includes(want) || size < 2) return record("NO_TICKET");
    if (lossDay() || loss?.paused) return record("RISK_BLOCKED", "DAILY_LOSS_STOP");
    if (orders.length >= limits.max_orders || traded() + size > limits.max_daily_notional_usd) return record("RISK_BLOCKED", "ORDER_OR_DAILY_CAP");
    order("buy", want, size);
  }
  const lossDay = () => !!loss && iso(loss.at).slice(0, 10) === iso(now).slice(0, 10);
  const traded = () => orders.reduce((sum, item) => sum + item.dollars, 0);

  function order(side, symbol, dollars, reason) {
    if (now - (orders[orders.length - 1]?.at || 0) < MIN) return record("RISK_BLOCKED", "ORDER_RATE_LIMIT");
    orders.push({ at: now, side, symbol, dollars, quantity: null, price: null, state: "open", reasons: reason ? [reason] : [] });
    record("RESPONSE_RECORDED", reason, `${side} ${symbol}, about $${dollars.toFixed(2)}`);
  }
  function fill(item) {
    const buys = item.side === "buy";
    item.price = price[item.symbol] * (buys ? 1.0006 : .9994);
    item.quantity = buys || worth() - item.dollars > 1 ? item.dollars / item.price : held.quantity;
    item.state = "filled";
    cash += (buys ? -1 : 1) * item.quantity * item.price;
    held ||= { symbol: item.symbol, quantity: 0, cost: 0 };
    held.cost = buys ? held.cost + item.quantity * item.price : held.cost * (1 - item.quantity / held.quantity);
    held.quantity += (buys ? 1 : -1) * item.quantity;
    if (held.quantity < 1e-6) held = undefined;
  }
  function record(status, reason, text) {
    const reasons = reason ? [reason] : [], last = checks[checks.length - 1], number = Math.max(1, Math.round(STEP / 1e3 / poll));
    if (last?.status === status && `${last.reasons}` === `${reasons}` && now - last.to <= 7 * MIN) { last.to = now; last.count += number; }
    else checks.push({ from: now, to: now, count: number, status, reasons });
    cycle = { status, submitted: !!text, reasons, at: iso(now), order: text ? { text, at: iso(now) } : cycle.order || null, unread_since: status === "READ_UNAVAILABLE" ? cycle.unread_since || iso(now) : null };
  }
  function halt(phase, error = "") {
    Object.assign(engine, { running: false, phase, error, generation: engine.generation + 1, saved: false });
    for (const item of orders) if (item.state === "open") item.state = "ended";
  }

  // ---------- The paper run, on a clock and with random numbers of its own: the same in every run, as in the app. This one is typical: it loses 87 cents ----------
  let run;
  function paperStep() {
    const last = run.quote, quote = run.quote *= 1 + bell(run.chance) * .0016, move = quote / last - 1;
    const add = (side, price, quantity, gain) => run.fills.push({ number: run.fills.length + 1, key: "equity:DEMO-STOCK", side, quantity, price, realized_pnl: gain, filled_at: iso(run.at) });
    run.at += STEP;
    if (!run.held && move > .0008 && run.cash >= run.trade) {
      run.held = run.trade / quote / 1.0005;
      run.cash -= run.trade;
      add("buy", quote * 1.0005, run.held, 0);
    } else if (run.held && move < -.0008) {
      const got = run.held * quote * .9995;
      run.cash += got;
      run[got > run.trade ? "wins" : "losses"]++;
      add("sell", quote * .9995, run.held, got - run.trade);
      run.held = 0;
    }
    run.equity = run.cash + run.held * quote;
    run.history.push({ at: iso(run.at), equity: `${run.equity}` });
    if (run.history.length > 60) Object.assign(run, { active: false, phase: "Demo complete" });
  }
  function paperStart(cash, trade) {
    const at = Date.parse("2027-01-11T15:00:30Z");
    run = { chance: chance(5), active: true, phase: "Working", start: cash, cash, equity: cash, trade, wins: 0, losses: 0, held: 0, quote: 100, at, began: iso(at), fills: [], history: [{ at: iso(at), equity: `${cash}` }] };
  }
  const paperEnd = () => { if (run?.active) Object.assign(run, { active: false, phase: "Stopped" }); };
  const research = () => ({ running: !!run?.active, phase: run?.phase || "Off", error: "", paper: !run ? null : { source: "demo", active: run.active, initial_cash: `${run.start}`, trade_cash: `${run.trade}`, cash: `${run.cash}`,
    equity: `${run.equity}`, total_pnl: `${run.equity - run.start}`, fill_count: run.fills.length, closed_trades: run.wins + run.losses, wins: run.wins, losses: run.losses, equity_history: run.history } });

  // ---------- Past results, made up ----------
  const lots = [];
  let compared = false;
  function pastTrades() {
    for (let month = 8; month <= 12; month++) for (let n = 0; n < 5; n++) {
      const cost = 10 + 20 * random(), trend = bell() * .012;
      lots.push({ month: `2026-${String(month).padStart(2, "0")}`, symbol: random() < .55 ? "TQQQ" : "SQQQ", year: "2026", pnl: cost * (trend * 2 + bell() * .02 - .0012), qqq: cost * trend });
    }
  }
  function report(by) {
    const cents = value => Math.round(value * 100) / 100, groups = {};
    const total = (group, list) => {
      const mine = cents(list.reduce((sum, lot) => sum + lot.pnl, 0)), index = cents(list.reduce((sum, lot) => sum + lot.qqq, 0));
      return { group, sale_days: list.length, realized_pnl: mine, ...compared && { qqq_pnl: index, difference: cents(mine - index) } };
    };
    for (const lot of lots) (groups[lot[by]] ||= []).push(lot);
    return { totals: total("Total", lots), groups: Object.entries(groups).map(([group, list]) => total(group, list)), notes: [
      "Dates covered: 2026-08-04 to 2026-12-22.", `${lots.length} sale days: too few to judge an edge.`,
      "These are the fills that GRANDE recorded for its own live orders. It records neither share splits nor trades you make yourself, so after either of them these results can differ from what you really made or lost.",
      "Past results do not authorize or size any order."] };
  }

  // ---------- The operations ----------
  const alive = () => engine.life === "alive" || no("The local worker did not answer");
  const idle = text => engine.running && no(text);
  const hindered = () => device.battery_restricted ? no("Android's battery setting for GRANDE Alpha is Restricted, so Android would stop its checks. Choose another one first.")
    : device.notifications_allowed || no("GRANDE's notifications are off or its alerts are silent, so you would not hear its alarms. Change that in Android's settings first.");
  const launch = () => {
    if (engine.life === "none" && engine.saved) no("A saved live session is still marked running, so nothing was started. End it with STOP, or continue it");
    engine.life = "alive";
    engine.recorded = "available";
  };
  const seconds = still ? 0 : 1e3, wait = time => new Promise(done => setTimeout(done, time * seconds));
  const limitsOf = scope => Object.fromEntries(Object.entries(scope).filter(([key]) => key.startsWith("max_")));
  const left = () => ({ order_unresolved: orders.some(item => /open|unknown/.test(item.state)), held: held ? [`${held.quantity.toFixed(6)} ${held.symbol}`] : [] });
  const status = () => ({
    version: device.version, running: engine.running, phase: engine.running && (closed || now < open || now >= close()) ? "Waiting for market" : engine.phase, account: engine.account, account_masked: engine.account && MASKED, scope_digest: engine.scope,
    connected: engine.connected, generation: engine.generation, error: engine.error, data_coverage: { collecting_prices: engine.running && now < ready, clock_slow: engine.clockSlow }, last_cycle: engine.account ? cycle : {}, research: research(),
    ...engine.running ? { order_unresolved: false, held: [] } : left(),
  });
  const FIELDS = [["account_number", "Robinhood account number"], ["allowed_symbols", "Allowed stock / ETF symbols"], ["starts_at", "Starts at (with time zone)"], ["max_order_usd", "Dollars per order"], ["max_exposure_usd", "Total exposure ($)"],
    ["max_daily_notional_usd", "Daily traded amount ($), then only sales"], ["max_daily_loss_usd", "Daily loss stop ($)"], ["max_orders", "Orders per day, then only sales", 1], ["max_orders_per_minute", "Orders per minute", 1],
    ["max_spread_bps", "Maximum spread (basis points)"], ["max_quote_age_seconds", "Maximum quote age (seconds)"]];

  const OPERATIONS = {
    app_device: () => device,
    app_battery_settings() { Object.assign(device, { battery_unrestricted: true, battery_restricted: false }); return {}; },
    app_notification_settings() { device.notifications_allowed = true; return {}; },
    app_licences: () => ({ text: "The app shows the licence texts of its packages here." }),
    app_saved_status() {
      const missing = engine.recorded === "missing", { order_unresolved, held } = left();
      return { worker_reachable: false, connected: null, running: null, phase: "", control_record: engine.recorded, recorded_running: missing ? null : engine.saved, generation: missing ? null : engine.generation, local_stop_recorded: !missing && !engine.saved,
        working: engine.life !== "none", order_unresolved, held, idle: missing || !engine.saved && engine.life === "none" && !order_unresolved, guidance: "", control_error: "", broker_verified: false, orders_cancelled: false };
    },
    app_stop_fallback() {
      if (engine.recorded === "missing") no("Local stop fence could not be recorded: [Errno 2] No such file or directory");
      Object.assign(engine, { saved: false, running: false, generation: engine.generation + 1 });
      return { ...OPERATIONS.app_saved_status(), stopped: true };
    },
    app_resume() {
      if (!engine.saved) no("No saved session is marked running; review and start a new one");
      hindered();
      Object.assign(engine, { life: "alive", connected: true, running: true, phase: "Running" });
      return status();
    },
    app_sign_out() { const removed = !!engine.signed; engine.signed = false; return { stored_sign_in_removed: removed, provider_access_revoked: false, orders_cancelled: false }; },
    app_setup_read: () => ({ document: setup, poll_seconds: poll, ready: !!setup.scope.max_order_usd, example: example(), candidate_path: "demo", authorization_path: "demo", earnings_database: "demo" }),
    app_setup_save({ document, poll_seconds }) {
      const { scope } = document;
      for (const [key, label, whole] of FIELDS) {
        if (key.startsWith("max_") && !(scope[key] > 0 && (!whole || Number.isInteger(scope[key])))) no(`${label}: enter a positive ${whole ? "whole " : ""}number`);
        if (!scope[key]?.toString()) no(`${label}: fill in this field`);
      }
      if (!(poll_seconds >= .25 && poll_seconds <= 360)) no("Seconds between checks: enter 0.25 to 360");
      if (scope.loss_recovery_unit !== "manual" && !(scope.loss_recovery_delay > 0 && Number.isInteger(scope.loss_recovery_delay))) no("Timed loss recovery requires a positive integer delay");
      if (scope.expires_at && scope.expires_at <= scope.starts_at) no("Expiry must be after the start");
      if (scope.max_order_usd > Math.min(scope.max_exposure_usd, scope.max_daily_notional_usd)) no("Per-order limit cannot exceed exposure or daily traded amount");
      for (const [key, value] of Object.entries(document.allocation_policy)) if (!(value > 0)) no(`${key}: finite number required`);
      setup = document;
      poll = poll_seconds;
      return { ready: true, poll_seconds };
    },
    app_day() {
      const day = { now: iso(now), opens_at: closed ? null : iso(open), closes_at: closed ? null : iso(close()), next_opens_at: iso(!closed && now < open ? open : next), poll_seconds: null, approval: null, limits: null, held: [], used: null, last_order_at: null, account: engine.account || null, loss: null,
        checks: checks.map(check => ({ ...check, from: iso(check.from), to: iso(check.to) })), orders: orders.map(item => ({ ...item, at: iso(item.at) })) };
      if (loss?.paused || lossDay()) day.loss = { at: iso(loss.at), today: lossDay(), paused: loss.paused, until: null };
      if (terms) Object.assign(day, { poll_seconds: poll, approval: { starts_at: terms.starts_at, expires_at: terms.expires_at }, limits: terms.limits, held: held ? [held] : [], used: { orders: orders.length, traded: traded() } });
      day.last_order_at = orders.length ? iso(orders[orders.length - 1].at) : lots.length ? "2026-12-22T19:00:00Z" : null;
      return day;
    },
    app_paper_journal: () => ({ session: run ? { session_id: "demo", source: "demo", created_at: run.began, observed_at: iso(run.at), initial_cash: run.start, cash: run.cash, trade_cash: run.trade, realized_pnl: 0, fill_count: run.fills.length, equity: run.equity } : null,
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
      if (scope.expires_at && Date.parse(scope.expires_at) <= now) no("The time window of this setup has ended; choose Edit setup and set a later end");
      await wait(.7);
      if (scope.account_number !== ACCOUNT) no("This account number is not among your Robinhood accounts that allow Agentic trading; check the number");
      paperEnd();
      Object.assign(engine, { account: ACCOUNT, scope: hex(), phase: "Reviewed", generation: engine.generation + 1 });
      return { account: ACCOUNT, account_masked: MASKED, scope_digest: engine.scope, allowed_symbols: scope.allowed_symbols, limits: limitsOf(scope), allocation_policy: setup.allocation_policy, earnings_thresholds: setup.earnings_thresholds,
        loss_recovery: { unit: scope.loss_recovery_unit, delay: scope.loss_recovery_delay }, starts_at: scope.starts_at, expires_at: scope.expires_at, replaces_approval: !!engine.approved, orders_submitted: false, generation: engine.generation,
        evidence: "Ten years of prices showed no clear advantage of the TQQQ/SQQQ rule over a steady holding of the same average size. Every order costs money. Use only money you can afford to lose." };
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
    resolve_order({ ref, phrase }) {
      launch();
      const lost = orders.filter(item => item.state === "unknown");
      if (!ref) return { unresolved: lost.map(item => ({ ref: "7b0f4c52-demo", state: "unknown", order_id: null, submitted_at: iso(item.at), created_at: iso(item.at), symbol: item.symbol, side: item.side, dollar_amount: item.dollars, quantity: null })) };
      if (!engine.connected) no("Connect the broker before resolving an order");
      idle("Stop trading before resolving an order");
      if (phrase !== `RESOLVE ${ref}`) no("Exact resolution was declined");
      for (const item of lost) item.state = "absent";
      return { resolved: true, ref, state: "resolved_absent", counts_toward_daily_limits: true };
    },
    research_paper_start({ initial_cash, trade_cash }) {
      idle("Paper research cannot run alongside the live trading session");
      const cash = Number(initial_cash || NaN), trade = Number(trade_cash || NaN);
      if (Number.isNaN(cash + trade)) no("Use a finite virtual dollar amount");
      if (!(cash >= 1 && cash <= 1e6 && trade >= 1 && trade <= cash)) no("Virtual cash must be $1–$1,000,000; each buy must be $1 up to virtual cash");
      launch();
      paperStart(cash, trade);
      return research();
    },
    research_paper_stop() { paperEnd(); return research(); },
    shutdown() {
      alive();
      OPERATIONS.stop();
      Object.assign(engine, { life: "none", connected: false });
      return { stopped: true, process_exiting: true, warning: held ? "Open orders or holdings remain at the broker" : engine.account ? "No open orders or holdings were observed at the broker" : "" };
    },
  };

  window.GrandeHost = {
    async postMessage(text) {
      const { id, operation, payload } = JSON.parse(text);
      let answer;
      try { answer = { id, ok: true, result: await OPERATIONS[operation](payload) }; } catch (error) { answer = { id, ok: false, error: error.message }; }
      setTimeout(() => GrandeHost.onmessage({ data: JSON.stringify(answer) }), 20);
    },
  };

  // ---------- Situations ----------
  const connect = () => { launch(); Object.assign(engine, { connected: true, signed: true, phase: "Connected" }); };
  const setUp = (scope = {}, minutes = 390) => {
    connect();
    setup = { ...example(), scope: { ...example().scope, account_number: ACCOUNT, allowed_symbols: ["TQQQ", "SQQQ"], starts_at: iso(open), expires_at: iso(open + minutes * MIN), ...scope } };
  };
  /** Let a session run from the opening of the market until so many minutes later. */
  const trade = (minutes, scope, ends) => {
    rough = .2;
    setUp(scope, ends);
    Object.assign(engine, { account: ACCOUNT, scope: hex(), generation: 1 });
    engine.approved = engine.scope;
    now = open;
    OPERATIONS.start({ scope_digest: engine.scope, expected_generation: 1 });
    pass(minutes);
  };
  const pass = until => { while (now < open + until * MIN) step(); };
  const rise = (from, to, speed = .00008) => minute => minute > from && minute < to ? speed : 0;
  const lose = () => {
    const item = { at: now, side: "buy", symbol: "TQQQ", dollars: 10, quantity: null, price: null, state: "unknown", reasons: [] };
    orders.push(item);
    halt("Error", `Order to buy TQQQ, about $10.00${LOST}`);
  };
  const page = (name, ...buttons) => async () => {
    location.hash = name;
    for (const id of buttons) {
      while (!document.getElementById(id) || document.getElementById(id).disabled) await new Promise(done => setTimeout(done, 30));
      document.getElementById(id).click();
    }
  };
  const bought = () => { push = rise(35, 110); };
  const SITUATIONS = {
    first: ["First opening", () => {}],
    paper: ["Paper run", () => { launch(); paperStart(1000, 100); for (let n = 0; n < 38; n++) paperStep(); }, page("paper")],
    paperend: ["Paper run has ended", () => { launch(); paperStart(1000, 100); while (run.active) paperStep(); }, page("paper")],
    setup: ["Set limits", connect, page("live")],
    review: ["Review", () => { now = open + 12 * MIN; setUp(); }, page("live", "do-review")],
    approve: ["Approve and start", () => { now = open + 12 * MIN; setUp(); }, page("live", "do-review", "do-read")],
    collecting: ["Collecting prices", () => trade(17)],
    watching: ["Watching", () => trade(130)],
    holding: ["Holding", () => { bought(); trade(200); }],
    sold: ["Bought and sold", () => { push = minute => rise(50, 120)(minute) - rise(170, 230)(minute); trade(262, { allowed_symbols: ["TQQQ"] }); }],
    limit: ["Orders of the day used up", () => { push = minute => rise(50, 120)(minute) - rise(170, 300)(minute); trade(300, { max_order_usd: 4, allowed_symbols: ["TQQQ"] }); }],
    loss: ["Daily loss stop", () => { push = minute => rise(40, 90)(minute) - rise(100, 112, .0009)(minute); trade(140, { max_order_usd: 100, max_exposure_usd: 1200, max_daily_notional_usd: 800, max_daily_loss_usd: 4 }); }],
    paused: ["Loss pause of an earlier day", () => { loss = { at: open - 4120 * MIN, paused: true }; trade(70); }],
    gap: ["Phone was asleep", () => { bought(); trouble = minute => minute > 142 && minute < 180 ? "silent" : ""; trade(205); }],
    refused: ["Robinhood refuses an order", () => { bought(); trouble = minute => minute > 95 ? ["RISK_BLOCKED", "TQQQ: The broker refused to check this order"] : ""; trade(104); }],
    unreachable: ["Robinhood does not answer", () => { bought(); trouble = minute => minute > 200 ? ["READ_UNAVAILABLE"] : ""; trade(209); }],
    clock: ["Phone's clock is slow", () => { trade(50); engine.clockSlow = true; }],
    battery: ["Android may stop the app", () => { Object.assign(device, { battery_unrestricted: false, notifications_allowed: false }); bought(); trade(160); }],
    restricted: ["Android prevents a session", () => { now = open + 12 * MIN; Object.assign(device, { battery_unrestricted: false, battery_restricted: true }); setUp(); }, page("live", "do-review", "do-read")],
    stalled: ["GRANDE has stopped checking", () => { bought(); trouble = minute => minute > 170 ? "silent" : ""; trade(190); }],
    noanswer: ["Engine does not answer", () => { bought(); trade(190); engine.life = "mute"; }],
    interrupted: ["Android ended the app", () => { bought(); trade(190); engine.life = "none"; now += 26 * MIN; }],
    uncertain: ["Order without an answer", () => { trade(84); lose(); now += 3 * MIN; }],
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

  // ---------- What tells the demo from the app, on every page ----------
  const add = (parent, where, html) => parent.insertAdjacentHTML(where, html);
  add(document.head, "beforeend", `<style>
    #demo{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:0;padding:0 8px 0 var(--gut);background:var(--warn-bg);color:var(--warn);font-size:.875rem;font-weight:600;line-height:1.2}
    #demo button,#situations button{min-height:44px;padding:4px 8px;border:0;background:none;color:inherit;font:inherit;text-decoration:underline;cursor:pointer}
    #situations{margin:auto;width:min(92vw,520px);max-height:84vh;padding:16px;border:1px solid var(--idle);border-radius:14px;background:var(--face);color:var(--ink)}
    #situations::backdrop{background:#0008}
    #situations h2{margin:0}
    #situations ul{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,13rem),1fr));gap:0 16px;margin:10px 0}
    #situations li a{display:flex;align-items:center;min-height:44px;color:inherit}</style>`);
  add(document.getElementById("top"), "afterbegin", `<p id="demo">Demo: everything is made up <button>Try situations</button></p>`);
  add(document.body, "beforeend", `<dialog id="situations" aria-labelledby="situations-title"><h2 id="situations-title">Situations</h2><p>One second is one minute. Prices, orders and results are made up; nothing reaches Robinhood.</p>
    <ul>${Object.entries(SITUATIONS).map(([name, [title]]) => `<li><a href="?scene=${name}">${title}</a></li>`).join("")}</ul><button>Close</button></dialog>`);
  const dialog = document.getElementById("situations");
  document.querySelector("#demo button").onclick = () => dialog.showModal();
  dialog.querySelector("button").onclick = () => dialog.close();
})();
