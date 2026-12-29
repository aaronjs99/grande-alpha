// ---------- Live: connect, set limits, review, approve ----------
const NUMBERS = {  // How the engine's names begin in SESSION_FIELDS of candidate_profile.py, because refusals begin with them; then the page's.
  max_order_usd: ["Dollars per order", "Per order ($)"],
  max_exposure_usd: ["Total exposure", "Buys up to ($)", "The value can grow past it"],
  max_daily_notional_usd: ["Daily traded amount", "Traded a day ($)", "Then only sales"],
  max_orders: ["Orders per day", "Orders a day", "Then only sales"],
  max_daily_loss_usd: ["Daily loss stop", "No buys after a loss of ($)", "It does not sell, so you can lose more"],
  max_spread_bps: ["Maximum spread", "Largest spread (0.01%)"],
  max_quote_age_seconds: ["Maximum quote age", "Oldest price (s)"],
  max_orders_per_minute: ["Orders per minute", "Orders a minute"],
};
const AMOUNTS = ["max_order_usd", "max_exposure_usd", "max_daily_notional_usd", "max_orders", "max_daily_loss_usd"];
const NAMES = { account_number: "Robinhood account number", loss_recovery_delay: "loss_recovery_delay", starts_at: "Starts at", expires_at: "Expires at", poll_seconds: "Seconds between checks" };
const POLICY = {
  max_invested_fraction: "Invested", max_stock_fraction: "Stocks", max_etf_fraction: "Funds", max_single_stock_fraction: "One stock", max_sector_fraction: "Sector", max_gross_leverage_proxy: "Leverage",
  volatility_floor: "Volatility from", max_daily_volatility: "Volatility to", min_regime_confidence: "Confidence", max_spread_bps: "Rule's spread", max_signal_age_seconds: "Signal age (s)", max_risk_age_days: "Risk age (days)",
  max_stock_holding_days: "Stock days", max_etf_holding_days: "Fund days", rebalance_band_fraction: "Band",
};
/** Without them nothing can be saved, though the first sheet does not ask for them. They follow the example as soon as an amount is typed. */
const PACE = ["max_spread_bps", "max_quote_age_seconds", "max_orders_per_minute"];
const FUNDS = { TQQQ: "3 times the daily move of QQQ", SQQQ: "3 times against that move" };
const RECOVERY = ["manual", "minutes", "hours", "days", "weeks", "months", "years"];
/** The sheet in which a field stands. */
const sheetOf = key => `live/${/^rule/.test(key) ? "rule" : key === "account_number" ? "account" : AMOUNTS.includes(key) ? "amounts" : /_at$/.test(key) ? "time" : "more"}`;

const over = () => !!setup.document.scope.expires_at && ms(setup.document.scope.expires_at) <= ms(day.now);
const step = () => !status.connected ? 1 : editing || !setup.ready || over() ? 2 : review ? 4 : 3;

function livePage() {
  const note = holding();
  if (stuck()) {  // The strip names the trouble.
    const acts = wrong("interrupted") && ACTS.interrupted();
    return screen({ title: !told.troubles.length ? told.words : underway ? "Live" : acts ? "Resume or STOP" : "Press STOP first", lines: [note], acts });
  }
  if (live()) return screen({ ...terms(day?.limits, ruleNow(), note), foot: h`${lossLine()}${day?.limits && facts({ ...day.approval, limits: day.limits }, ["STOP does not sell."])}` });
  if (!setup || !day) return screen({ title: "Live", lines: [note] });
  return [connecting, limiting, reviewing, approving][step() - 1](note);
}

/** The large thing of every note: up to which amount GRANDE buys. It never says "at most", because the value can grow past it. What is
    approved names its account here, for the strip may tell of a trouble. `late`: the rule has no time left to buy. */
function terms(limits, rule, note, account, late) {
  if (!limits) return { title: "Live", lines: ["Limits unreadable", note] };
  const plain = late || rule === "Cash" ? "nothing" : cap(limits.max_exposure_usd);
  return { title: h`<small>${account ? `Account ${account.slice(-4)} buys` : "Buys"}${plain !== "nothing" && " up to"}</small> ${plain}`, plain, lines: [late ? "before it ends" : plain !== "nothing" && `${cap(limits.max_order_usd)} per order`, rule && `Rule: ${rule}`, note] };
}
/** The rule of the running session as it names it, nothing before its first check; else that of the saved setup. */
const ruleNow = () => live() ? plainRule(status.data_coverage?.strategy) : setup && (ruleOf(savedRule("f").name)?.label || savedRule("f").name);
const lossLine = () => day?.loss && h`<div class="loss"><span>${day.loss.words}</span>${day.loss.paused && button("clearPause", "Clear pause")}</div>`;
const facts = ({ allowed_symbols, starts_at, expires_at, limits }, risks) => {
  const [end, ...time] = `until ${expires_at ? until(ms(expires_at)).replace("today ", "") : "you press STOP"}`.split(/ (?=\d+:|press)/);
  return h`<div class="facts">${allowed_symbols && h`<span>${allowed_symbols.map(symbol => h`${symbol}<br>`)}</span>`}<span>${end}<br>${time.join(" ")}</span>
    <span>${cap(limits.max_daily_notional_usd)} daily<br>${count(limits.max_orders, "order")}</span></div>
    <p>${[...risks, `No buys after ${cap(limits.max_daily_loss_usd)} loss.`, ms(starts_at) > now() && `Starts ${until(ms(starts_at))}.`].map(text => text && h`<span class="${text === LOSE && "most"}">${text}</span> `)}</p>`;
};
const endsPaper = () => paperOn() && h`<p>This ends the play money run</p>`;

// ---------- 1: the night before ----------
const connecting = note => signIn ? signingIn(note) : screen({ title: "Real money", lines: ["Nothing trades yet", note],
  foot: h`${lossLine()}${endsPaper()}<p>A new sign-in needs a PC. GRANDE can read all your accounts</p>`, acts: [button("connect", busy === "connect" ? "Connecting" : "Connect Robinhood", { kind: "slip" })] });
/** Robinhood refuses the page of the sign-in on a phone. So its link goes to a PC, and the address at which that ends comes back. */
const signingIn = note => {
  const sent = signIn === sentLink, send = button("sendLink", sent ? "Send again" : "Send link", { kind: sent ? "link" : "slip" }), paste = link("live/address", "Paste", sent ? "slip" : "link");
  return screen({ title: "Sign in on a PC", lines: ["Robinhood refuses phones", note], foot: h`<p>${sent ? "The last page cannot open. Bring back its whole address" : "Open the link there and sign in"}</p>`, acts: sent ? [paste, send] : [send, paste] });
};
const addressSheet = () => ["Address", h`${input("address", "Of the last page on the PC", form.address || "", "It begins with localhost:37654", h`inputmode="url" autocapitalize="none" spellcheck="false" enterkeyhint="done"`)}
  ${row(button("signedIn", busy === "signedIn" ? "Connecting" : "Finish", { kind: "slip", off: !form.address }))}`];

// ---------- 2: the note grows while limits are filled in ----------
const local = at => new Date(at - new Date(at).getTimezoneOffset() * MINUTE).toISOString().slice(0, 16);
const unfinished = new Set();  // Date fields that hold a part of a date.
/** What a field shows: what the owner entered, else what is saved. */
function entry(key) {
  const entered = form[`f-${key}`];
  if (entered !== undefined) return entered;
  const { scope, allocation_policy } = setup.document;
  if (key in FUNDS) return scope.allowed_symbols.includes(key);
  if (key === "poll_seconds") return setup.poll_seconds;
  const value = key.startsWith("policy-") ? allocation_policy[key.slice(7)] : scope[key] ?? (PACE.includes(key) && begun() ? setup.example.scope[key] : null);
  return value === null ? "" : /_at$/.test(key) ? local(ms(value)) : value;
}
const begun = () => AMOUNTS.some(key => entry(key) !== "");
const chosenFunds = () => Object.keys(FUNDS).filter(entry);
/** The five amounts, only while they do not contradict each other. */
function amounts() {
  const values = Object.fromEntries(AMOUNTS.map(key => [key, amount(entry(key))]));
  return AMOUNTS.every(key => values[key] > 0) && values.max_order_usd <= Math.min(values.max_exposure_usd, values.max_daily_notional_usd) ? values : null;
}

function limiting(note) {
  const was = ruleOf(savedRule("f").name);
  if (!chosen("f")) return screen({ title: "Choose a rule", lines: [was && !was.live ? `${was.label} is for paper only` : "Yours has changed", note], foot: lossLine(), acts: [link("live/rule", "Choose", "slip")] });
  const most = amounts(), ends = entry("expires_at") && Date.parse(entry("expires_at")), passed = ends && ends <= ms(day.now), given = keys => keys.every(key => String(entry(key)).trim()), every = amount(entry("poll_seconds")), check = h`<i>Check</i>`;
  const items = [
    ["account", "Account", String(entry("account_number")).trim().slice(-4), "Enter the account"], ["funds", "Funds", chosenFunds().join(" "), "Choose funds"], ["rule", "Rule", chosen("f").label],
    ["amounts", "Amounts", most ? `${cap(most.max_order_usd)} per order` : given(AMOUNTS) && check, "Set amounts"],
    ["time", "Time", passed ? h`<i>Over</i>` : entry("starts_at") && `until ${ends ? until(ends) : "you press STOP"}`, "Set the time"], ["more", "More", given([...PACE, "poll_seconds"]) && (every > 0 ? `every ${count(every, "second")}` : check), "Set the rest"],
  ], [next, , , open] = items.find(([id, , value]) => !value || id === "time" && passed) || [];
  return screen({ ...most ? { ...terms(most, chosen("f").label), lines: [] } : { title: setup.damaged ? "Setup unreadable" : "Your limits" }, ...note && { lines: [note] }, foot: h`${lossLine()}${rows(items.map(([id, ...rest]) => [`live/${id}`, ...rest]), "Choose")}`,
    // The one large button leads to what is missing. Amounts that cannot be read or contradict each other go to Python, which says why at their field.
    acts: [next ? link(`live/${next}`, open, "slip") : button("save", most ? "Save" : "Check amounts", { kind: "slip" })] });
}

const entries = keys => h`<div class="two">${keys.map(key => input(`f-${key}`, NUMBERS[key][1], entry(key), NUMBERS[key][2]))}</div>`;
const inNewYork = key => entry(key) && elsewhere(Date.parse(entry(key))) ? `This phone's time. New York: ${date(Date.parse(entry(key)))}, ${clock(Date.parse(entry(key)), NEW_YORK)}` : "";
const FORMS = {
  account: ["Account", () => input("f-account_number", "Account number", entry("account_number"), `The full number${accounts.length ? `, ends ${accounts.map(account => account.masked.slice(-4)).join(" or ")}` : ""}`, h`inputmode="text" spellcheck="false"`)],
  funds: ["Funds", () => h`<fieldset class="f"><legend class="sr">What it may trade</legend>${Object.entries(FUNDS).map(([symbol, aim]) =>
      h`<label class="tick"><input type="checkbox" id="f-${symbol}" ${entry(symbol) && "checked"}><span><b>${symbol}</b><small>${aim}</small></span></label>`)}</fieldset><p>This choice turns the live rule on. ${LOSE}</p>`],
  rule: ["Rule", () => ruleSheet("f")],
  amounts: ["Amounts", () => h`${entries(AMOUNTS)}<p class="plainly">${plainly(amounts())}</p>${!begun() && row(button("example", "Fill in example"))}`],
  time: ["Time", () => h`${pick("ends", "Trade for", [["hour", "1 hour"], ms(day.closes_at) > ms(day.now) && ["close", "Until close"], ["never", "Until STOP"]],
      entry("expires_at") ? entry("expires_at") === local(ms(day.closes_at)) ? "close" : Date.parse(entry("expires_at")) - Date.parse(entry("starts_at")) === 60 * MINUTE && "hour" : entry("starts_at") && "never")}
    ${input("f-starts_at", "Starts", entry("starts_at"), inNewYork("starts_at"), h`type="datetime-local"`)}
    ${input("f-expires_at", "Ends", entry("expires_at"), entry("expires_at") ? inNewYork("expires_at") : "Without an end, it trades until you press STOP", h`type="datetime-local"`)}`],
  more: ["More", () => h`<h3>After a loss stop</h3>${select("f-loss_recovery_unit", "Buy again", RECOVERY.map(unit => [unit, unit === "manual" ? "when I clear it" : `after ${unit}`]), entry("loss_recovery_unit"))}
    ${entry("loss_recovery_unit") !== "manual" && input("f-loss_recovery_delay", `How many ${entry("loss_recovery_unit")}`, entry("loss_recovery_delay"))}
    <h3>Quotes and pace</h3>${entries(PACE)}
    ${input("f-poll_seconds", "Seconds between checks", entry("poll_seconds"), `0.25 to ${ruleProfile("f")?.interval_seconds / 2 || 360}. Longer saves battery`)}
    ${more("policy", "Allocation limits", h`<p>Starting points, not optimized.</p><div class="two">${Object.entries(POLICY).map(([name, label]) => input(`f-policy-${name}`, label, entry(`policy-${name}`)))}</div>`)}`],
};

/** The amounts in one sentence; nothing while they contradict each other. */
const plainly = most => most && `${cap(most.max_order_usd)} per order, ${cap(most.max_daily_notional_usd)} and ${count(most.max_orders, "order")} a day, ${chosen("f")?.label !== "Cash" && `buys up to ${cap(most.max_exposure_usd)}, ` || ""}no buys after ${cap(most.max_daily_loss_usd)} loss. Then it only sells.`;

/** "$1,000" is a number; "0,5" and "0,500" are none. */
function amount(text) {
  const plain = String(text).replace(/[$\s]/g, "");
  if (!/\d/.test(plain)) return null;
  return Number(/^[1-9]\d{0,2}(,\d{3})+(\.\d*)?$/.test(plain) ? plain.replace(/,/g, "") : plain);
}

/** The document for Python, which alone decides whether it is valid; text that is no number goes as null. */
function documentFromForm() {
  const { scope, earnings_thresholds } = setup.document, strategy = ruleProfile("f");
  const number = key => { const value = amount(entry(key)); return Number.isFinite(value) ? value : null; };
  const instant = key => entry(key) ? new Date(entry(key)).toISOString() : null;
  const unit = entry("loss_recovery_unit");
  return {
    ...setup.document, ...strategy && { schema_version: 2, strategy },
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

const PLACES = [[/^Per-order limit/, "max_order_usd", "Not more than Buys up to or Traded a day"], [/^Expiry|^The time window of this setup/, "expires_at"], [/loss recovery/i, "loss_recovery_delay"], [/^Rebalance band/, "policy-rebalance_band_fraction"], [/^Volatility floor/, "policy-volatility_floor"]];
/** The field that a refusal is about: it opens that field's sheet. */
function refuseSetup(text) {
  const names = { ...Object.fromEntries(Object.entries(NUMBERS).map(([key, [name]]) => [key, name])), ...NAMES };
  let key = Object.keys(names).find(key => text.startsWith(names[key]));
  if (key) text = text.slice(text.indexOf(": ") + 2);
  if (!key && refusedRule("f", text)) [key, text] = refusedRule("f", text);
  if (!key) [, key, text = text] = PLACES.find(([pattern]) => pattern.test(text)) || [];
  const policy = Object.keys(POLICY).find(name => text.startsWith(name));
  if (!key && policy) [key, text] = [`policy-${policy}`, text.slice(policy.length).replace(/^:? /, "")];
  if (key) editing = true;
  refuse(text, key && `f-${key}`, key && sheetOf(key));
}

/** A review can refuse the account number or the end; everything else is said on top. */
const refuseReview = text => /^Robinhood account number: |^The time window of this setup/.test(text) ? refuseSetup(text) : refuse(text);

// ---------- 3 and 4: the note, and the owner's word on it ----------
const reviewing = note => screen({ ...terms(setup.document.scope, ruleNow(), note, setup.document.scope.account_number), foot: h`${lossLine()}${endsPaper()}`,
  acts: [button("review", busy === "review" ? "Checking" : "Review", { kind: "slip" }), button("edit", "Edit")] });
const approving = note => screen({ ...terms(review.limits, plainRule(review.strategy_label), note, review.account_masked, !review.can_buy),
  foot: h`${lossLine()}${facts(review, [LOSE, ...hindered() ? [] : ["No proven edge.", "STOP does not sell.", "One device only."]])}${hindered() ? h`<div class="loss"><span>${hindered().words}</span>${ACTS[hindered().key]()}</div>` : wordField("approve", "AUTHORIZE", busy === "approve" ? "Starting" : "Approve")}`, details: "Terms" });

/** All that an approval binds: what counts every day in short lines, the rest and the whole sentences under "In full". */
function liveSheet() {
  const scope = setup?.document.scope, given = live() ? day?.limits && { limits: day.limits, ...day.approval } : review || setup?.ready && { ...scope, limits: scope, loss_recovery: { unit: scope.loss_recovery_unit, delay: scope.loss_recovery_delay } };
  const recovery = given?.loss_recovery, policy = !live() && (review || setup?.document)?.allocation_policy, rule = setup && (review?.strategy || savedRule("f")), poll = (live() ? day : setup)?.poll_seconds;
  if (signIn && !status.connected) return ["Sign in on a PC", h`<p>Open the link in your PC's browser and sign in. Decline margin if Robinhood offers it: GRANDE needs a cash account.</p>
    <p>The last page cannot open. Send its whole address to this phone and paste it. You have 15 minutes in all.</p><p>The address works once, and only here. Then GRANDE runs without the PC.</p>${row(button("connect", "New link"))}`];
  return [given ? "Terms" : "Real money", h`${spelled(day?.loss ? [{ ...day.loss, key: "loss", text: `. ${day.loss.text}` }] : [], () => day.loss.paused && clearPause())}
    ${lines(given ? [["Account", (review?.account_masked || status.account_masked || scope?.account_number)?.slice(-4)], ["Funds", given.allowed_symbols?.join(" and ")], ["Rule", plainRule(review?.strategy_label) || ruleNow()],
      ["Starts", given.starts_at && until(ms(given.starts_at))], ...agreed(given.limits, given), ["Buys again", recovery && (recovery.unit === "manual" ? "when you clear the pause" : `after ${recovery.delay} ${recovery.unit}`)], ["Checks", poll && `every ${count(poll, "second")}`],
      ["Replaces", review?.replaces_approval && "your earlier approval"]]
      : [["Risk", "you can lose all of it"], ["Proven edge", "none"], ["Orders", "only after your approval"], ["STOP", "blocks orders, does not sell"], ["Loss stop", "blocks buys only"],
        ["Password", "stays with Robinhood"], ["GRANDE reads", "all your accounts"], ["Trades in", "one of them"]])}
    ${review && h`<p>${review.evidence}</p>`}${!live() && permissions()}${review && row(button("edit", "Edit"))}
    ${given && h`${rule && more("strategy", "Settings of the rule", ruleLines(rule))}
      ${policy && more("policy", "Allocation limits", lines(Object.entries(POLICY).map(([name, label]) => [label, `${policy[name]}`])))}`}
    ${more("full", "In full", h`${given && lines([["Spread", `up to ${given.limits.max_spread_bps / 100}%`], ["Quote age", `up to ${count(given.limits.max_quote_age_seconds, "second")}`], ["Orders a minute", `${given.limits.max_orders_per_minute}`]])}
      ${!given && h`<p>GRANDE needs an active cash account that allows Agentic trading and that nobody else uses.</p>`}
      ${!live() && !review && h`<p>The review asks Robinhood and shows every limit; it sends no order.</p>`}
      <p>${RISK}</p><p>STOP blocks new orders. Sent orders can still fill. Neither STOP nor the end of the approval sells anything.</p><p>${ONE_DEVICE}</p>
      ${review && h`<p>Code of these terms, which the page adds to your word:</p><p class="code">${review.scope_digest.match(/.{8}/g).join(" ")}</p>`}`)}
    ${!stuck() && day?.account && h`${more("withdraw", "Withdraw the approval", h`<p>This stops trading. ${KEEPS} Account ${day.account.slice(-4)}.</p>${wordField("revoke", "REVOKE", "Withdraw")}`)}
      ${!live() && rows([["today/order", "Order without an answer"]])}`}`];
}
