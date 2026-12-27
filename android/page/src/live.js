// ---------- Live: connect, set limits, review, approve ----------
const NUMBERS = {  // Names as in SESSION_FIELDS of candidate_profile.py, because refusals begin with them.
  max_order_usd: ["Dollars per order"],
  max_exposure_usd: ["Total exposure ($)", "It buys no more once it holds this. The value can still grow"],
  max_daily_notional_usd: ["Daily traded amount ($), then only sales"],
  max_orders: ["Orders per day, then only sales"],
  max_daily_loss_usd: ["Daily loss stop ($)", "Blocks buying and sells nothing, so you can lose more"],
  max_spread_bps: ["Maximum spread (basis points)", "100 are 1 %"],
  max_quote_age_seconds: ["Maximum quote age (seconds)"],
  max_orders_per_minute: ["Orders per minute"],
};
const NAMES = { account_number: "Robinhood account number", allowed_symbols: "Allowed stock / ETF symbols", starts_at: "Starts at", expires_at: "Expires at (optional)", poll_seconds: "Seconds between checks" };
const POLICY = {  // The desktop's names, POLICY_LABELS of candidate_editor.py.
  max_invested_fraction: "Maximum invested fraction", max_stock_fraction: "Maximum stock fraction", max_etf_fraction: "Maximum ETF fraction", max_single_stock_fraction: "Maximum single-stock fraction",
  max_sector_fraction: "Maximum sector fraction", max_gross_leverage_proxy: "Maximum leverage proxy", volatility_floor: "Volatility floor", max_daily_volatility: "Maximum daily volatility (funds: of QQQ)",
  min_regime_confidence: "Minimum regime confidence", max_spread_bps: "Maximum strategy spread (basis points)", max_signal_age_seconds: "Maximum signal age (seconds)", max_risk_age_days: "Maximum risk-data age (days)",
  max_stock_holding_days: "Maximum stock holding (days)", max_etf_holding_days: "Maximum ETF holding (days)", rebalance_band_fraction: "Rebalance band fraction",
};
const FUNDS = { TQQQ: "aims for 3 times the daily move of QQQ", SQQQ: "aims for 3 times the opposite of that move" };
const RECOVERY = ["manual", "minutes", "hours", "days", "weeks", "months", "years"];

const over = () => !!setup.document.scope.expires_at && ms(setup.document.scope.expires_at) <= ms(day.now);
const lossNote = () => day?.loss && h`<div class="note"><p>${lossText()} Sales can still run.</p>${day.loss.paused && row(clearPause())}</div>`;
const step = () => !status.connected ? 1 : editing || !setup.ready || over() ? 2 : review && step3read ? 4 : 3;

function livePage() {
  const now = status && setup && day && canConnect() && step();
  return h`<h1 tabindex="-1">Live trading</h1>${!(now > 2) && lossNote()}${live() ? running() : interrupted()
      ? h`<p class="note">A live session was interrupted. Continue it or press STOP before you set up another one.</p>${row(link("today", "Go to Today"))}`
      : h`<p>Real money through your own Robinhood cash account. Nothing trades before you type your approval in step 4.</p>
        ${paperOn() && h`<p>A paper run with virtual money is going on. Connecting or reviewing ends it.</p>`}
        ${now && h`<ol class="line" id="steps">${["Connect", "Set limits", "Review", "Approve and start"].map((name, i) => stepRow(name, i + 1, now))}</ol>`}`}
    ${!interrupted() && day?.account && h`<h2>Orders and approval</h2>${below()}`}`;
}

const stepRow = (name, n, now) => h`<li data-k="step ${n}" class="${n === now ? "now" : n > now && "todo"}"><div class="sp"><span class="dot">${n < now ? "✓" : n}</span></div>
  <div class="tx"><h2 id="step-${n}" tabindex="-1">${name}<span class="sr">${n < now ? ", done" : n > now && ", later"}</span></h2>${n === now ? [connecting, limitsForm, reviewing, approval][n - 1]() : n < now && [connected, chosen, () => h`<p>Reviewed. No order was sent.</p>${row(button("reread", "Read the terms again"))}`][n - 1]()}</div></li>`;

const running = () => h`<p>A session is running under the terms you approved. STOP blocks new orders.</p>
  ${day?.limits && h`${terms([["Account", status.account_masked], ["Expires", day.approval.expires_at ? when(ms(day.approval.expires_at)) : "No expiry"], ...numbers(day.limits)])}`}`;

// Step 1
const connecting = () => h`<p>${busy === "connect" ? "Connecting… Your browser may open a Robinhood page. Finish signing in there within five minutes, then return here."
    : "You sign in on Robinhood's own page in this phone's browser; GRANDE never sees your password. It can then read data of all your Robinhood accounts, and trades only in the one you choose: an active cash account that allows Agentic trading and that only GRANDE trades."}</p>
  <p>${ONE_DEVICE}</p>${row(button("connect", busy === "connect" ? "Connecting…" : "Connect Robinhood", { kind: "go" }))}`;
const connected = () => h`<p>Connected${status.account_masked && ` to ${status.account_masked}`}.</p>`;

// Step 2
const local = at => new Date(at - new Date(at).getTimezoneOffset() * MINUTE).toISOString().slice(0, 16);
/** What a field shows: what the owner entered, else what is saved. */
function entry(key) {
  const entered = form[`f-${key}`];
  if (entered !== undefined) return entered;
  const { scope, allocation_policy } = setup.document;
  if (key in FUNDS) return scope.allowed_symbols.includes(key);
  if (key === "poll_seconds") return setup.poll_seconds;
  const value = key.startsWith("policy-") ? allocation_policy[key.slice(7)] : scope[key];
  return value === null ? "" : /_at$/.test(key) ? local(ms(value)) : value;
}
const entries = keys => h`<div class="two">${keys.map(key => input(`f-${key}`, NUMBERS[key][0], entry(key), NUMBERS[key][1]))}</div>`;
const chosenFunds = () => Object.keys(FUNDS).filter(entry);

function limitsForm() {
  const masked = accounts.map(account => account.masked).join(", "), ends = entry("expires_at"), close = ms(day.closes_at);
  const moment = key => entry(key) && elsewhere(Date.parse(entry(key))) ? `This phone's time. In New York: ${date(Date.parse(entry(key)))}, ${clock(Date.parse(entry(key)), NEW_YORK)}` : "";
  return h`${over() && !fault && h`<p><b>Setup expired. Choose a later end.</b></p>`}${row(button("example", "Fill example"))}
    <h3>Account and symbols</h3>
    ${input("f-account_number", NAMES.account_number, entry("account_number"), masked && `Connected: ${masked}. Enter the full number`, h`inputmode="text" spellcheck="false"`)}
    <fieldset class="f"><legend>What it may trade</legend>${Object.entries(FUNDS).map(([symbol, aim]) =>
      h`<label class="tick-box"><input type="checkbox" id="f-${symbol}" ${entry(symbol) && "checked"} ${fault?.id === "f-TQQQ" && h`aria-invalid="true" aria-describedby="f-TQQQ-fault"`}><span><b>${symbol}</b> ${aim}</span></label>`)}
      ${fault?.id === "f-TQQQ" && h`<p class="fault" id="f-TQQQ-fault">${fault.text}</p>`}<small>Only selected funds can trade. Total loss is possible.</small></fieldset>
    ${ruleEditor("f")}
    <h3>Limits</h3>${entries(["max_order_usd", "max_exposure_usd", "max_daily_notional_usd", "max_orders", "max_daily_loss_usd"])}
    <h3>Time</h3>
    ${input("f-starts_at", NAMES.starts_at, entry("starts_at"), moment("starts_at"), h`type="datetime-local"`)}
    ${input("f-expires_at", NAMES.expires_at, ends, ends ? moment("expires_at") : "Without an end, it trades until you press STOP.", h`type="datetime-local"`)}
    ${row(button("ends", "1 hour", { extra: "hour" }), close > ms(day.now) && button("ends", "Market close", { extra: "close" }), button("ends", "No end", { extra: "never" }))}
    <h3>After a loss stop</h3>
    ${select("f-loss_recovery_unit", "Loss recovery", RECOVERY.map(unit => [unit]), entry("loss_recovery_unit"), "Manual recovery keeps buying paused until you clear it.")}
    ${entry("loss_recovery_unit") !== "manual" && input("f-loss_recovery_delay", "Recovery delay", entry("loss_recovery_delay"))}
    <h3>Quotes and pace</h3>${entries(["max_spread_bps", "max_quote_age_seconds", "max_orders_per_minute"])}
    ${input("f-poll_seconds", NAMES.poll_seconds, entry("poll_seconds"), "0.25 to 360. Longer saves battery, and it reacts later")}
    ${more("policy", "Allocation limits", h`<p>Research starting points, not optimized settings.</p><div class="two">${Object.entries(POLICY).map(([name, label]) => input(`f-policy-${name}`, label, entry(`policy-${name}`)))}</div>`)}
    <p class="plainly">${plainly()}</p>${row(button("save", "Save limits", { kind: "go" }))}`;
}

/** The entries in one sentence, only while they do not contradict each other. */
function plainly() {
  const [order, exposure, traded, orders, loss] = ["max_order_usd", "max_exposure_usd", "max_daily_notional_usd", "max_orders", "max_daily_loss_usd"].map(key => amount(entry(key)));
  if (!chosenFunds().length || ![order, exposure, traded, orders, loss].every(value => value > 0) || order > Math.min(exposure, traded)) return null;
  return `GRANDE may trade ${chosenFunds().join(" and ")}: at most ${cap(order)} per order and ${cap(traded)} traded a day, in ${count(orders, "order")}; then it only sells. It buys no more once it holds ${cap(exposure)} or has lost ${cap(loss)} in a day. It sells nothing for that, so you can lose more.`;
}

/** "$1,000" is a number; "0,5" and "0,500" are none. */
function amount(text) {
  const plain = String(text).replace(/[$\s]/g, "");
  if (!/\d/.test(plain)) return null;
  return Number(/^[1-9]\d{0,2}(,\d{3})+(\.\d*)?$/.test(plain) ? plain.replace(/,/g, "") : plain);
}

/** The document for Python, which alone decides whether it is valid; text that is no number goes as null. */
function documentFromForm() {
  const { scope, earnings_thresholds, schema_version } = setup.document;
  const number = key => { const value = amount(entry(key)); return Number.isFinite(value) ? value : null; };
  const instant = key => entry(key) ? new Date(entry(key)).toISOString() : null;
  const unit = entry("loss_recovery_unit");
  const strategy = ruleEditor("f", true);
  return {
    ...(strategy ? { schema_version: 2, strategy } : { schema_version }),
    scope: {
      ...scope, ...Object.fromEntries(Object.keys(NUMBERS).map(key => [key, number(key)])),
      account_number: String(entry("account_number")).trim() || null, allowed_symbols: chosenFunds(),
      starts_at: instant("starts_at"), expires_at: instant("expires_at"),
      loss_recovery_unit: unit, loss_recovery_delay: unit === "manual" ? null : number("loss_recovery_delay"),
    },
    allocation_policy: Object.fromEntries(Object.keys(POLICY).map(name => [name, number(`policy-${name}`)])),
    // They only count for single stocks, whose earnings reports cannot be entered on a phone.
    earnings_thresholds: Object.fromEntries(Object.entries(earnings_thresholds).map(([name, value]) => [name, value ?? setup.example.earnings_thresholds[name]])),
  };
}

const PLACES = [[/^Per-order limit/, "max_order_usd"], [/^Expiry/, "expires_at"], [/symbols|QQQ/, "TQQQ"], [/loss recovery/i, "loss_recovery_delay"], [/^Rebalance band/, "policy-rebalance_band_fraction"], [/^Volatility floor/, "policy-volatility_floor"]];
/** The field that a refusal of app_setup_save is about. */
function refuseSetup(text) {
  const names = { ...Object.fromEntries(Object.entries(NUMBERS).map(([key, [name]]) => [key, name])), ...NAMES };
  let key = Object.keys(names).find(key => text.startsWith(names[key]));
  if (key) text = text.slice(text.indexOf(": ") + 2);
  if (key === "allowed_symbols") [key, text] = ["TQQQ", "Choose at least one"];
  key ||= PLACES.find(([pattern]) => pattern.test(text))?.[1];
  const policy = Object.keys(POLICY).find(name => text.startsWith(name));
  if (!key && policy) [key, text] = [`policy-${policy}`, text.slice(policy.length).replace(/^:? /, "")];
  refuse(text, key && `f-${key}`);
}

function chosen() {
  const { scope } = setup.document;
  return h`<p>${scope.allowed_symbols.join(", ")}: ${cap(scope.max_order_usd)} per order, buys until it holds ${cap(scope.max_exposure_usd)}, loss stop ${cap(scope.max_daily_loss_usd)}.</p>${row(button("edit", "Edit setup"))}`;
}

// Step 3
const numbers = limits => Object.keys(NUMBERS).map(key => [NUMBERS[key][0], limits[key]]);
const allowed = () => h`<p class="big">In account ${review.account_masked}, GRANDE may trade <b>${review.allowed_symbols.join(" and ")}</b> <b>${
  review.expires_at ? `until ${when(ms(review.expires_at))}` : "without an end"}</b>, with at most <b>${cap(review.limits.max_order_usd)} per order</b>. It buys no more once it holds <b>${cap(review.limits.max_exposure_usd)}</b>.</p>`;
const evidence = () => h`<p><b>What past prices showed.</b> ${review.evidence}</p>
  <p><b>What you risk.</b> TQQQ and SQQQ can lose all the money you put in. The daily loss stop blocks buying. It does not sell what GRANDE holds, so the loss can grow past it.</p>`;

const reviewing = () => review ? h`${allowed()}${lossNote()}
    ${review.strategy && h`<h3>${review.strategy_label || review.strategy.name}</h3>
      ${terms(Object.entries({ ...review.strategy.parameters, ...review.strategy.components }).map(([key, n]) => [key.replace(/_/g, " "), n]))}`}
    ${terms([["Starts", when(ms(review.starts_at))], ["Expires", review.expires_at ? when(ms(review.expires_at)) : "No expiry"], ...numbers(review.limits), ["Loss recovery", review.loss_recovery.unit === "manual" ? "Manual acknowledgement" : `After ${review.loss_recovery.delay} ${review.loss_recovery.unit}`]])}
    ${more("strategy", "Allocation limits", h`${terms(Object.entries(POLICY).map(([name, label]) => [label, review.allocation_policy[name]]))}`)}
    <div class="note">${evidence()}</div>${row(button("read", "Go to approval", { kind: "go" }))}`
  : h`<p>Account check only · No orders</p>${lossNote()}${row(button("review", busy === "review" ? "Checking…" : "Review exact session", { kind: "go" }))}`;

// Step 4
const approval = () => h`${allowed()}
  ${review.strategy_label && h`<p>ETF rule · ${review.strategy_label}</p>`}
  <div class="note"><p><b>This is the final step before real-money automation.</b></p>${evidence()}
    <p><b>What STOP does.</b> It blocks new orders. An order already sent can still fill. Neither STOP nor the end of the approval sells anything.</p><p>${ONE_DEVICE}</p></div>
  ${lossNote()}${permissions(true)}
  ${review.replaces_approval && h`<p>Approving also withdraws your earlier approval, which was for other dates or limits.</p>`}
  ${wordField("approve", "AUTHORIZE", h`The page adds the 64 characters that stand for exactly these terms. <span class="digest" aria-hidden="true">${review.scope_digest.match(/.{8}/g).join(" ")}</span>`,
    busy === "approve" ? "Starting…" : "Approve and start", { kind: "go" })}`;

// ---------- Below the steps ----------
const below = () => [
  more("orders", "An order has no answer", h`<p>When the reply to an order was lost, trading stays blocked until Robinhood's records show it. Look into the order history in the Robinhood app first. If the order is there, review and start again; GRANDE then finds it.</p>
    ${row(button("lookUp", "Look for orders without an answer", { off: live() }))}
    ${unresolved && !unresolved.length && h`<p>${uncertain() ? "The order without an answer belongs to another account. Review that account again, then look here." : "No order is waiting for an answer."}</p>`}
    ${unresolved?.map(order => h`<div data-k="${order.ref}"><p><b>${capital(order.side)} ${order.symbol}, ${order.dollar_amount ? usd(order.dollar_amount) : `${shares(order.quantity)} shares`}</b>, ${when(ms(order.submitted_at || order.created_at))}</p>
      <p>Only if Robinhood does not have it: record it as absent, so that trading can start again. This is refused if an order or holding there could be this one. It still counts toward the limits of its day.</p>
      ${wordField("resolve", "RESOLVE", `The page adds the order's reference: ${order.ref}`, "Record as absent", { extra: order.ref, off: !status.connected })}${!status.connected && h`<p>Connect Robinhood first.</p>`}</div>`)}`),
  more("withdraw", "Withdraw the approval", h`<p>This stops trading and withdraws the stored approval. No order is cancelled and nothing is sold.</p>
    ${wordField("revoke", "REVOKE", `The page adds the number of account ••••${day.account.slice(-4)}.`, "Withdraw approval")}`),
];
