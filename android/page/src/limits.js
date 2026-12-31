// ---------- Limits: connect, set up in five steps, approve, and what is in force ----------
const NUMBERS = {  // How the engine's names begin in SESSION_FIELDS of candidate_profile.py, because refusals begin with them; then the page's, and the unit.
  max_exposure_usd: ["Total exposure", "Buys up to"], max_order_usd: ["Dollars per order", "Per order"], max_daily_notional_usd: ["Daily traded amount", "Traded a day"],
  max_orders: ["Orders per day", "Orders a day"], max_daily_loss_usd: ["Daily loss limit", "Loss limit"],
  max_spread_bps: ["Maximum spread", "Largest spread", "× 0.01%"], max_quote_age_seconds: ["Maximum quote age", "Oldest price", "s"], max_orders_per_minute: ["Orders per minute", "Orders a minute"],
};
const [AMOUNTS, PACE] = [Object.keys(NUMBERS).slice(0, 5), Object.keys(NUMBERS).slice(5)];
const NAMES = { account_number: "Robinhood account number", loss_recovery_delay: "loss_recovery_delay", starts_at: "Starts at", expires_at: "Expires at", poll_seconds: "Seconds between checks" };
const POLICY = {
  max_invested_fraction: "Invested", max_stock_fraction: "Stocks", max_etf_fraction: "Funds", max_single_stock_fraction: "One stock", max_sector_fraction: "Sector", max_gross_leverage_proxy: "Leverage",
  volatility_floor: "Volatility from", max_daily_volatility: "Volatility to", min_regime_confidence: "Confidence", max_spread_bps: "Rule's spread", max_signal_age_seconds: "Signal age (s)", max_risk_age_days: "Risk age (days)",
  max_stock_holding_days: "Stock days", max_etf_holding_days: "Fund days", rebalance_band_fraction: "Band",
};
const FUNDS = { TQQQ: "3 times the daily move of QQQ", SQQQ: "3 times against that move" };

const FINE = [...PACE, "poll_seconds", "loss_recovery_unit", ...Object.keys(POLICY).map(name => `policy-${name}`)];

// ---------- What stands in the fields ----------
const local = at => new Date(at - new Date(at).getTimezoneOffset() * MINUTE).toISOString().slice(0, 16);
const savedIn = (key, { scope, allocation_policy }) => key.startsWith("policy-") ? allocation_policy[key.slice(7)] : scope[key];
/** What everybody starts with. */
const preset = key => key === "poll_seconds" ? 5 : savedIn(key, setup.example);
/** What a field shows: what the owner entered, else what is saved. */
function entry(key) {
  const entered = form[`f-${key}`], { scope } = setup.document, rule = chosen("f");
  if (key === "night") return !!rule?.night && ownNight();
  if (entered !== undefined) return entered;
  if (key in FUNDS) return scope.allowed_symbols.includes(key);
  if (key === "poll_seconds") return setup.poll_seconds;
  const value = savedIn(key, setup.document) ?? (PACE.includes(key) ? preset(key) : null);
  return value === null ? "" : /_at$/.test(key) ? local(ms(value)) : value;
}
/** The owner's own choice of the night. A rule that cannot trade then is saved with the night off, which was no choice of his. */
const ownNight = () => form["f-night"] ?? setup.night;
const number = () => String(entry("account_number")).trim();
/** The last four digits of each account that allows agents, as far as Connect has told them. */
const endings = () => accounts.map(({ masked }) => masked.slice(-4));
/** Only a review finds out whether it is a cash account. */
const named = ending => `${ending}${status.account_masked?.endsWith(ending) ? ", cash account" : ""}`;
const chosenFunds = () => Object.keys(FUNDS).filter(entry);
/** A rule is saved that could be approved again, also while the night that a newer version adds still has to be saved. Only a saved
    setup has amounts. Where the saved rule has to be replaced anyway, the choice of another one is kept as before the first save. */
const stored = () => setup.ready || !!setup.document.scope.max_order_usd && !!current("f");
/** The five amounts, only while they do not contradict each other. */
function amounts() {
  const values = Object.fromEntries(AMOUNTS.map(key => [key, amount(entry(key))]));
  return AMOUNTS.every(key => values[key] > 0) && values.max_order_usd <= Math.min(values.max_exposure_usd, values.max_daily_notional_usd) ? values : null;
}
/** At night only whole shares are traded: whether one share costs more than one order may buy. When all do, the cheapest says it. */
function tooSmall({ max_order_usd }, funds) {
  const dear = Object.entries(told.share_prices).filter(([symbol, [price]]) => funds.includes(symbol) && price > max_order_usd).sort((a, b) => a[1][0] - b[1][0]);
  if (!dear.length) return;
  const [symbol, [price, at]] = dear[0];
  return `At night one ${symbol} costs ${cap(price)} (${coming(at)}). ${cap(max_order_usd)} per order buys ${dear.length < funds.length ? `no ${symbol}` : "nothing"} then.`;
}

// ---------- The list and its five steps ----------
const STEPS = [["account", "Account", "Enter the account"], ["funds", "Funds", "Choose funds"], ["rule", "Strategy", "Choose a strategy"], ["amounts", "Amounts", "Set amounts"], ["time", "Time", "Set the time"]];
/** The small lines of the five rows, for what is in the form as for what is approved. A line is empty while its value is missing. */
const summary = (account, funds, rule, most, ends, night) => [account && named(account.slice(-4)), funds.join(" and "), rule, most && `Up to ${cap(most.max_exposure_usd)}, ${cap(most.max_order_usd)} per order`,
  `${ends ? `Until ${coming(ends)}` : "Until I press STOP"}${rule ? night ? ", day and night" : ", only in the day" : ""}`];
let refusal;  // What the engine refused last: { step, text, typed }. It marks the row until something is changed or sent again.
const typedNow = () => JSON.stringify(form);

/** What is wrong with each step, though something is saved or entered. */
function mistakes() {
  const was = ruleOf(savedRule("f").name), ends = Date.parse(entry("expires_at")), known = refusal?.typed === typedNow() && refusal;
  return { rule: !chosen("f") && (was && !was.live ? `${was.label} is only for play money` : "Yours has changed"), amounts: !amounts() && AMOUNTS.every(key => String(entry(key)).trim()) && "Check them", time: ends <= now() && "Time is over", [known.step]: known.text };
}
const steps = () => {
  const wrong = mistakes(), rule = chosen("f"), lines = summary(number(), chosenFunds(), rule && inWords(rule, rule.now), amounts(), Date.parse(entry("expires_at")), entry("night"));
  return STEPS.map(([id, title, verb], i) => ({ id, title, verb, bad: wrong[id], small: lines[i], set: !wrong[id] && !!lines[i] }));
};
const changed = () => Object.keys(form).some(id => id.startsWith("f-"));

PAGES.limits = () => {
  if (live() || stuck()) return inForce();
  if (!status.connected) return PAGES["limits/connect"]();
  if (!setup) return { title: "Limits", body: LOADING };
  const { fine } = mistakes(), all = steps(), next = all.find(({ set }) => !set);
  return { title: "Limits", body: h`${pause()}${setup.damaged && note("Setup unreadable. Set your limits again.")}${all.map((step, i) => row({ to: `limits/${step.id}`, title: step.title, small: step.bad || step.small || "Choose", icon: step.bad ? "triangle" : step.set ? "check" : i + 1, look: step.bad ? "wrong" : step.set ? "done" : step === next ? "next" : "later" }))}
      ${row({ to: "limits/fine", icon: fine ? "triangle" : "limits", look: fine && "wrong", title: "Fine limits", small: fine || (FINE.every(isPreset) ? "Preset" : "Changed") })}`,
    foot: next ? link(`limits/${next.id}`, next.verb, "filled") : h`${paperOn() && note(ENDS_PLAY)}<p class="small">Sends no order.</p>${reviewIt()}` };
};
const reviewIt = () => button("review", busy === "review" ? "Checking" : "Review", "filled");
/** Fills several fields at once. */
function fill(keys, value) {
  for (const key of keys) form[`f-${key}`] = value(key);
  fault = undefined;
  draw();
}
const isPreset = key => String(entry(key)) === String(preset(key));
const pause = () => day?.loss?.paused && card({ title: day.loss.words, text: day.loss.text, act: remedy("loss") });

/** What is approved while it runs or was interrupted. Nothing of it can be changed without STOP. */
function inForce() {
  const { limits, approval, account } = day || {}, scope = setup?.document.scope, ends = ms(approval?.expires_at), cut = wrong("interrupted");
  return { title: "Limits", body: h`${pause()}${approval && h`<p class="small">${ends && ends <= now() ? `Approval ended ${coming(ends)}` : `Approved until ${ends ? coming(ends) : "I press STOP"}`}</p>`}
    ${setup?.document.schema_version < 3 && note("Trades by day only. Approve again for the night.", "", "moon")}${stuck() && !underway && (!cut || resumable()) && note(cut ? "Resume or STOP first." : "Press STOP first.")}${meters()}
    ${acts(live() ? link("limits?change", "Change limits", "outlined") : cut && remedy("interrupted", "outlined"), link("limits/terms", "All terms"))}
    ${approval && scope && summary(account, scope.allowed_symbols, wholeRule(), limits, ends, approval.night).map((small, i) => small && row({ to: STEPS[i][0] === "rule" && "limits/rule", icon: "check", look: "done", title: STEPS[i][1], small }))}` };
}
DIALOGS.change = () => ({ title: "Change limits?", text: `This stops trading.${told.held ? ` ${told.held} stays held, and nobody manages it until you approve again.` : ""}`, safe: "Keep running", act: button("change", "Stop and change", "filled") });

/** What frames a step. When everything was saved once, each change is saved by itself; until then it leads to the next step. `need` holds it up. */
function stepOf(id, need) {
  const at = STEPS.findIndex(([name]) => name === id), next = at >= 0 && STEPS[at + 1];
  const saves = setup.ready || id === "rule" && stored();  // The rule is only tried until it is saved, so its own button has to save it.
  return { title: at < 0 ? "Fine limits" : STEPS[at][1], step: at >= 0 && !saves && [at + 1, STEPS.length],
    foot: saves || need ? button("save", saves ? "Save" : "Next", "filled", { need }) : next ? link(`limits/${next[0]}`, "Next", "filled") : link("limits", "Done", "filled") };
}
const stepPage = (id, body) => () => live() || stuck() || !setup ? PAGES.limits() : { ...stepOf(id), beside: "limits", loose: /^(funds|amounts)$/.test(id), body: body() };
const plain = value => typeof value === "number" ? value.toLocaleString("en-US", { maximumFractionDigits: 8 }) : value;  // Not what is being typed.
const numbers = keys => keys.map(key => input(`f-${key}`, NUMBERS[key][1], plain(entry(key)), { money: /_usd$/.test(key), unit: NUMBERS[key][2], help: { max_daily_notional_usd: "Then only sales", max_orders: "Then only sales", max_daily_loss_usd: "Stops buying. It does not sell." }[key] }));
Object.assign(PAGES, {
  "limits/account": stepPage("account", () => {
    const all = endings(), ending = number().slice(-4), one = all.includes(ending) ? ending : form.account || all.length === 1 && all[0], id = "f-account_number";
    return h`${radios("account", "Account", all.map(ending => [ending, `Account ${named(ending)}`]), one)}
      ${(one !== ending || !all.length || form[id] !== undefined || fault?.id === id || mistakes().account) && input(id, "Account number", entry("account_number"), { kind: h`inputmode="text" spellcheck="false"`, help: all.length > 0 && `Ends ${one || all.join(" or ")}` })}
      <p class="small apart">Leave it to GRANDE. Own trades there end it.</p>`;
  }),
  "limits/funds": stepPage("funds", () => h`${Object.entries(FUNDS).map(([symbol, aim]) => check(`f-${symbol}`, symbol, aim, entry(symbol)))}<p class="apart">${LOSE}</p>`),
  "limits/amounts": stepPage("amounts", () => {
    const most = amounts(), value = told.money?.value, small = most && entry("night") && tooSmall(most, chosenFunds()), sets = setup.amount_presets || [];
    const share = Math.min(Math.floor(value * (amount(entry("policy-max_etf_fraction")) || .2)), amount(entry("max_exposure_usd")) || Infinity);  // The rule puts only a part of the account into one fund.
    return h`${chips("preset", "All five amounts", sets.map(({ max_exposure_usd: most }) => [`${most}`, cap(most)]), sets.filter(set => AMOUNTS.every(key => set[key] === amount(entry(key)))).map(set => `${set.max_exposure_usd}`)[0])}<p class="small">Sets all five. Change any.</p>
      ${input("f-max_exposure_usd", "Buys up to", plain(entry("max_exposure_usd")), { money: true, help: value != null && `At most ${cap(share)} in one fund` })}<div class="two">${numbers(AMOUNTS.slice(1))}</div>${small && note(small, "", "moon")}`;
  }),
  "limits/time": stepPage("time", () => {
    const starts = entry("starts_at"), ends = entry("expires_at"), close = day?.closes_at && ms(day.closes_at) > now() && local(ms(day.closes_at)), able = !!chosen("f")?.night;
    const way = !ends ? "never" : ends === close ? "close" : ends === form.hour && "hour", there = at => at && elsewhere(Date.parse(at)) && `New York: ${clock(Date.parse(at), NEW_YORK)}`, kind = h`type="datetime-local"`;
    return h`${seg("ends", "How long", [["never", "Until I stop"], close && ["close", "Until close"], ["hour", "1 hour"]], way)}
      ${more("other", way ? "Other time" : `Until ${coming(Date.parse(ends))}`, h`${input("f-starts_at", "Starts", starts, { kind, help: starts ? there(starts) : "Now" })}${input("f-expires_at", "Ends", ends, { kind, help: ends ? there(ends) : "When I press STOP" })}`)}
      ${toggle("f-night", "Trade at night", able ? nightHours() : `Only with ${offered("f").filter(({ night }) => night).map(({ label }) => label).join(" or ")}`, entry("night"), { sign: "moon", off: !able })}<p>Whole shares at a fixed price. Day and night share your limits. Past prices showed no extra gain at night.</p>`;
  }),
  "limits/fine": stepPage("fine", () => {
    const unit = entry("loss_recovery_unit"), manual = unit === "manual";
    return h`${group("Buy again after the loss limit")}${seg("recovery", "Buy again after the loss limit", [["manual", "When I clear it"], ["days", "After a time"]], manual ? "manual" : "days")}
      <div class="two">${!manual && [input("f-loss_recovery_delay", "How many", entry("loss_recovery_delay")), select("f-loss_recovery_unit", "Unit", ["minutes", "hours", "days", "weeks", "months", "years"].map(unit => [unit, capital(unit)]), unit)]}${numbers(PACE.slice(0, 2))}</div>${numbers(PACE.slice(2))}
      ${input("f-poll_seconds", "Seconds between checks", entry("poll_seconds"), { help: `0.25 to ${chosen("f")?.profile.interval_seconds / 2 || 360}. Longer saves battery.` })}
      ${more("policy", "Allocation limits", h`<p>Starting points, not optimized.</p><div class="two">${Object.entries(POLICY).map(([name, label]) => input(`f-policy-${name}`, label, entry(`policy-${name}`)))}</div>`)}${!FINE.every(isPreset) && acts(button("fine", "Back to preset"))}`;
  }),
});
/** From the close to the opening in New York, in the phone's own time. */
const nightHours = () => { const { closes_at, opens_at } = day || {}; return closes_at && opens_at ? `${clock(closes_at)} to ${clock(opens_at)}` : "Between the close and the opening"; };

/** The document for Python, which alone decides whether it is valid; text that is no number goes as null. */
function documentFromForm() {
  const { scope, earnings_thresholds } = setup.document, unit = entry("loss_recovery_unit");
  const numeral = key => { const value = amount(entry(key)); return Number.isFinite(value) ? value : null; }, instant = key => entry(key) ? new Date(entry(key)).toISOString() : null;
  return {
    ...setup.document,
    scope: {
      ...scope, ...Object.fromEntries(Object.keys(NUMBERS).map(key => [key, numeral(key)])), account_number: number() || null, allowed_symbols: chosenFunds(),
      starts_at: instant("starts_at") || new Date(now()).toISOString(), expires_at: instant("expires_at"), ..."night" in scope && { night: entry("night") }, loss_recovery_unit: unit, loss_recovery_delay: unit === "manual" ? null : numeral("loss_recovery_delay"),
    },
    allocation_policy: Object.fromEntries(Object.keys(POLICY).map(name => [name, numeral(`policy-${name}`)])),
    // They only count for single stocks, whose earnings reports cannot be entered on a phone.
    earnings_thresholds: Object.fromEntries(Object.entries(earnings_thresholds).map(([name, value]) => [name, value ?? setup.example.earnings_thresholds[name]])),
  };
}
async function save() {
  refusal = undefined;
  for (const id of unfinished) throw Error(`${NAMES[id.slice(2)]}: enter a complete date and time`);
  if (number() && accounts.length && !endings().includes(number().slice(-4))) throw Error(`${NAMES.account_number}: this is not the connected account, which ends ${endings().join(" or ")}`);
  if (!chosenFunds().length) throw Error("Choose funds");
  const sent = { ...form }, document = documentFromForm(), rest = { poll_seconds: amount(entry("poll_seconds")), night: ownNight() }, strategy = await checkedRule("f");  // First everything as it stands now.
  await ask("app_setup_save", { document: { ...document, ...strategy && { strategy } }, ...rest });
  setup = await ask("app_setup_read");  // With the sliders as this setup has them now.
  for (const id in sent) if (id.startsWith("f-") && form[id] === sent[id]) delete form[id];  // What was entered meanwhile is not saved yet.
  forgetReview();
}

/** Refusals that do not begin with the name of their field. */
const NAMELESS = [[/^Per-order limit/, "max_order_usd", "Not more than Buys up to or Traded a day"], [/^Expiry|^The time window of this setup/, "expires_at"], [/loss recovery/i, "loss_recovery_delay"], [/^Rebalance band/, "policy-rebalance_band_fraction"], [/^Volatility floor/, "policy-volatility_floor"]];
/** The field that a refusal is about, and the page on which it stands. */
function refuseSetup(text) {
  const names = [...Object.entries(NUMBERS).map(([key, [name]]) => [name, key]), ...Object.entries(NAMES).map(([key, name]) => [name, key]), ...Object.keys(POLICY).map(name => [name, `policy-${name}`])], named = names.find(([name]) => text.startsWith(name));
  const [key, need = text] = named ? [named[1], text.slice(text.indexOf(": ") + 2)] : NAMELESS.find(([pattern]) => pattern.test(text))?.slice(1) || [];
  if (!key) return refuse(text);
  const step = key === "account_number" ? "account" : AMOUNTS.includes(key) ? "amounts" : /_at$/.test(key) ? "time" : "fine";
  refusal = { step, text: sentence(need), typed: typedNow() };
  refuse(need, `f-${key}`, `limits/${step}`);
}

// ---------- Connect. Robinhood refuses the page of the sign-in on a phone: its link goes to a PC, and the address at which that ends comes back ----------
let links = 0, sending, tried;
PAGES["limits/connect"] = () => {
  if (status.connected || live() || stuck()) return PAGES.limits();
  const sent = busy === "signedIn" || signIn && signIn === sentLink, known = !signIn && setup?.document.scope.account_number;  // Who has set up an account may still be signed in, and then no link is needed.
  const step = (sign, look, title, small, inside) => h`${row({ icon: sign, look, title, small })}${inside && h`<div class="under">${inside}</div>`}`;
  return { title: "Connect Robinhood", body: h`${!known && h`${sent ? step("check", "done", "Send a link to your PC") : h`<p class="small">GRANDE needs its own Agentic cash account.</p>${step(1, "next", "Send a link to your PC", "Phones cannot sign in.")}`}
    ${step(2, sent ? "next" : "later", "Sign in there", sent && "Decline margin. The link works once, for 15 minutes.", sent && button("connect", "New link"))}
    ${step(3, "later", "Paste the last address", sent && "An error page there is right.", sent && input("address", "The whole address", form.address || "", { kind: h`inputmode="url" autocapitalize="none" spellcheck="false" enterkeyhint="done"`, help: "Like localhost:37654/callback?…" }))}`}
    <p class="small apart">GRANDE then reads all your accounts. Nothing trades yet.</p>${paperOn() && note(ENDS_PLAY)}${acts(link("limits/may", "What it may do"))}`,
    foot: sent ? button("signedIn", busy === "signedIn" ? "Connecting" : "Finish", "filled", { need: !form.address && ["Paste the last address", "address"] })
      : signIn ? h`${noted("sendLink")}${button("sendLink", "Send link", "filled")}` : button("connect", busy === "connect" ? "Connecting" : known ? "Connect" : "Send link", "filled") };
};
/** Robinhood's link takes a moment. As soon as it is there it is sent, once by itself. Once connected, the list takes the place of the sign-in, or the
    order that needed the connection does. */
READS.limits = async () => {
  if (status.connected && shown === "limits/connect") {
    if (from[shown] !== "home/resolve") return location.replace("#limits");
    history.back();
    return new Promise(done => addEventListener("hashchange", done, { once: true }));  // Until then nothing is read again, so it goes back only once.
  }
  if (busy !== "connect" || !signIn || tried === signIn) return;
  tried = signIn;
  await DO.sendLink();
};
SHEETS["limits/may"] = () => ({ title: "What it may do", body: facts([["Password", "Stays with Robinhood"], ["GRANDE reads", "All your accounts"], ["Trades in", "One of them"], ["Orders", "Only after your approval"]]) });

/** Only a wrong address can be corrected. Else what was pasted is of no more use. */
function signInOver(text) {
  if (/address/.test(text)) return refuse(text, "address", placeOf(shown) === "limits" ? "" : "limits/connect");
  signIn = form.address = "";
  if (text) refuse(/^(timed out|Request deadline)/.test(text) ? "Sign-in took too long" : text, "", "", "connect");
}
function connected(answer) {
  accounts = answer.accounts.filter(account => account.agentic_allowed);
  if (!accounts.length) throw Error("No account allows Agentic trading");
}

// ---------- The approval, and all its terms ----------
PAGES["limits/approve"] = () => {
  const title = "Approve real money";
  if (!review) return { title, body: !refused && h`<p>Review first.</p>`, foot: reviewIt() };
  const { limits, allowed_symbols, starts_at, expires_at, night } = review, small = night && tooSmall(limits, allowed_symbols), begins = ms(starts_at);
  return { title, body: h`${row({ title: `Account ${review.account_masked.slice(-4)}`, value: allowed_symbols.join(", ") })}
    ${facts(allowed(limits, inWords(ruleOf(review.strategy.name), review.strategy_values), begins > now() ? until(begins) : "Now", expires_at), "two")}
    ${risks(`${LOSE} No proven edge.`, h`<b>STOP does not sell.</b>`, "The loss limit only stops buying. No daily limit stops a sale.", night ? "Day and night. At night whole shares at a fixed price; past prices showed no extra gain." : "Only in the day.", small,
      night && "If GRANDE is cut off, a night order can stay open until 8 PM New York.", "Only this device may trade.", review.approvals_required && `Robinhood asks you about each order${night ? ", by night too" : ""}.`, !review.can_buy && `It buys nothing${expires_at ? " before it ends" : ""}.`, review.replaces_approval && "Replaces your earlier approval.")}
    ${hindrance() || wordField("approve", "AUTHORIZE", busy === "approve" ? "Starting" : "Approve")}${acts(link("limits/terms", "All terms"), small && link("limits/amounts", "Change amounts"))}` };
};

PAGES["limits/terms"] = () => {
  const { scope, allocation_policy } = setup?.document || {}, going = live() || stuck(), { limits, starts_at, expires_at, night } = going ? { ...day?.approval, limits: day?.limits } : review || (setup?.ready ? { ...scope, limits: scope } : {});
  const rule = review?.strategy || setup && savedRule("f"), unit = scope?.loss_recovery_unit, poll = (going ? day : setup)?.poll_seconds;  // While something is approved its setup cannot be changed.
  return { title: "All terms", body: h`${limits && scope ? facts([["Account", (status.account_masked || scope.account_number)?.slice(-4)], ["Funds", scope.allowed_symbols.join(" and ")],
      ...allowed(limits, review ? inWords(ruleOf(review.strategy.name), review.strategy_values) : wholeRule(), starts_at && until(starts_at), expires_at), ["Night", night ? "Yes" : "No"],
      ["Buys again", unit === "manual" ? "When I clear the pause" : `After ${scope.loss_recovery_delay} ${unit}`], ["Largest spread", `${limits.max_spread_bps / 100}%`], ["Oldest price", count(limits.max_quote_age_seconds, "second")], ["Orders a minute", `${limits.max_orders_per_minute}`],
      ["Checks", poll && `Every ${count(poll, "second")}`], ["Replaces", review?.replaces_approval && "Your earlier approval"]]) : h`<p>${going ? "Limits unreadable" : "Nothing is approved yet"}.</p>`}
    ${review && h`<p class="apart">${review.evidence}</p>`}<p class="apart">${RISK}</p><p>${EDGE}</p><p>STOP blocks new orders and, while GRANDE runs, cancels an open night order. Other sent orders can still fill. Neither STOP nor the end of the approval sells anything.</p><p>Only one device may trade an account, and GRANDE cannot check this. Stop your PC first.</p>
    ${rule && more("strategy", "Settings of the strategy", ruleFacts(rule, review ? review.strategy_values : current("f")?.values))}${allocation_policy && more("policy", "Allocation limits", facts(Object.entries(POLICY).map(([name, label]) => [label, `${allocation_policy[name]}`])))}
    ${review && more("full", "In full", h`<p>Code of these terms, added to your word:</p><p>${review.scope_digest.match(/.{8}/g).join(" ")}</p>`)}
    ${!stuck() && day?.account && acts(link("limits/terms?withdraw", "Withdraw the approval", "outlined"))}` };
};
DIALOGS.withdraw = () => ({ title: "Withdraw the approval?", text: ending(), safe: "Keep", act: button("revoke", "Withdraw", "filled") });

Object.assign(DO, {
  connect: () => run("connect", async () => {
    const mine = ++links;
    signIn = form.address = "";
    try { connected(await ask("connect")); } catch (error) { if (mine === links) signInOver(error.message); }
  }),
  async sendLink() {
    if (sending) return;
    const link = sending = signIn;
    try {
      await ask("app_send_link", { link });
      await new Promise(done => setTimeout(done, 600));  // "Finish" takes this button's place, but not under a double tap.
      sentLink = link;
    } catch (error) { refuse(error.message, "", "", "sendLink"); }
    sending = "";
    draw();
  },
  signedIn: () => run("signedIn", async () => {
    connected(await ask("app_signed_in", { address: form.address }));
    await refresh(true);
    signInOver();
  }, signInOver),
  /** The number of another account is not known until it is typed. */
  account(ending) {
    form.account = ending;
    form["f-account_number"] = "";
    if (setup.document.scope.account_number?.endsWith(ending)) delete form["f-account_number"];
    draw();
  },
  preset(value) {
    const set = setup.amount_presets.find(({ max_exposure_usd }) => `${max_exposure_usd}` === value);
    fill(AMOUNTS, key => set[key]);
  },
  fine() { fill(FINE, preset); },
  recovery(unit) { form["f-loss_recovery_unit"] = unit; draw(); },
  ends(until) {
    form.hour = until === "hour" && local(now() + 60 * MINUTE);
    form["f-expires_at"] = until === "never" ? "" : form.hour || local(ms(day.closes_at));
    unfinished.clear();
    draw();
  },
  save: () => run("save", async () => {
    await save();
    if (changed()) return;
    if (from[shown] === "limits") history.back(); else location.replace("#limits");
    return "Saved";
  }, refuseSetup),
  review: () => run("review", async () => {
    if (changed() || !setup.ready) await save();
    if (changed()) return;
    const { candidate_path, authorization_path, earnings_database, poll_seconds } = setup;
    review = await ask("review", { candidate_path, authorization_path, earnings_database, poll_seconds });
    go("limits/approve");
  }, refuseSetup),
  approve: () => run("approve", async () => {
    const { scope_digest, generation, replaces_approval } = review, before = stops;
    await ask("authorize", { phrase: `${word("approve")} ${scope_digest}`, withdraw_earlier: replaces_approval === true });
    if (stops > before) return;  // STOP wins over a start that is still on its way.
    await ask("start", { scope_digest, expected_generation: generation });
    if (stops > before) return void await ask("stop");
    forgetReview();
    started();
    location.replace("#home");
  }, text => {
    if (brief(text) === CHANGED) forgetReview();
    refuse(text, "", "", brief(text) === CHANGED ? "review" : "approve");
  }),
  async change() {
    await DO.stop();
    if (told.free) go("limits");
  },
  revoke: () => run("revoke", async () => {
    const open = told.night_order || status.order_unresolved, { orders_cancelled } = await ask("revoke", { phrase: `REVOKE ${day.account}` });
    forgetReview();
    return `Approval withdrawn${orders_cancelled ? ". Night order cancelled." : open ? ". An order may still be open." : ""}`;
  }),
});
