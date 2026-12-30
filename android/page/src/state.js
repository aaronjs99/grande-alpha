// ---------- State: what Python has judged, ready to show, and the little that only the page can know ----------
let known, told;  // What Python says of this moment (interfaces/phone_view.py); `told` with what only the page knows.
let status = {}, day, android = [], device = {}, setup, journal, licences;
let signIn = "", sentLink;  // The link that waits for a PC, because Robinhood refuses its sign-in page on a phone, and the one that was sent.
let accounts = [], review, unresolved, busy;
let reports = {};  // Of the trades, by month, symbol and year. Another page and another trade make them old.
let failed;  // Why STOP could not be confirmed.
let underway;  // "stopping" until STOP is answered. Then "stopped", and "started" after an accepted start, until a newer answer tells of it.
const typed = {}, form = {};  // By the id of their field.
let fault;  // The field that was refused: { id, text }.
let refused;  // What else was refused: { text, few, action, page }, a note at the button of that action on that page.
let snack;  // What has just been done, for a few seconds.

const live = () => told.live;
/** A session may still trade unseen, or was interrupted. It must end or go on before anything new. */
const stuck = () => !told.live && !told.free;
const wrong = key => told.troubles.find(trouble => trouble.key === key);
/** Whether STOP may stop real money: also before the first answer, during a start, while a session ends, and while nobody has confirmed the last STOP. */
const atWork = () => !told?.free || known.key === "stopping" || busy === "approve" || status.worker_reachable === false && !status.idle;
const paper = () => status.research?.paper;
const paperOn = () => !!paper()?.active;
const now = () => ms(day?.now) || Date.now();
/** The time, with its date when that is not today. */
const until = at => date(at) === date(now()) ? time(at) : when(at);
/** A time on the first level, in the phone's own time alone: "6:30 AM", "tomorrow 6:30 AM", "Sun 5:00 PM", "Fri, Jan 29, 5:00 PM". */
const coming = at => {
  const days = Math.round((Date.parse(date(at)) - Date.parse(date(now()))) / 1440 / MINUTE);
  return `${!days ? "" : days === 1 ? "tomorrow " : days > -7 && days < 7 ? `${stamp(at, undefined, { weekday: "short" })} ` : `${date(at)}, `}${clock(at)}`;
};

/** Whether the time of the saved setup has passed. */
const over = () => !!setup.document.scope.expires_at && ms(setup.document.scope.expires_at) <= now();

/** Only the page can know that Python does not answer at all, that STOP is on its way or has failed, and that a start was accepted. What was known at last stays, as old. */
function judge(next) {
  const { money, held } = known || {}, since = day ? `No answer since ${clock(now())}` : "GRANDE does not answer";
  known = next || { mark: "GRANDE Alpha", held: null, lines: [], check: "", signal: "", market: "", stretch: null, night_order: null, rests: {}, watch: null, meters: null, share_prices: {}, ...known,
    key: "silent", words: "May still trade", light: "unknown", live: false, free: false, bar: { icon: "question", line1: "May still trade", line2: since, play: false },
    money: money ? { ...money, value_old: true, held: money.held?.map(item => ({ ...item, old: true })) } : null,
    troubles: [{ key: "silent", words: "May still trade", told: "May still trade", line: `${since}.${held ? ` ${held} held.` : ""}`, text: `. ${since}. Nobody knows what it does now. ${ROBINHOOD}` }] };
  told = failed ? { ...known, key: "stop", light: "unknown", troubles: [{ key: "stop", words: "STOP failed", told: "STOP failed", line: "It may still trade.", text: `. It may still trade. ${failed}` }, ...known.troubles.filter(({ key }) => !/^(silent|saved)$/.test(key))] }
    : /^stop/.test(underway) ? { ...known, key: "stopping", mark: known.mark.replace("Live", "Account"), light: known.free ? known.light : "veiled", live: false }
      : underway ? { ...known, key: "started", light: "veiled", live: false, free: false, troubles: [] } : known;
}

/** The session bar: Python's lines, except for what only the page can know. Nothing only when certainly nothing runs. */
function bar() {
  const line = (icon, line1, line2) => ({ icon, line1, line2 });
  if (failed) return line("triangle", "STOP failed", "Press again");
  if (/^stop/.test(underway)) return line("ring", "Stopping", "Orders can still fill");
  if (underway === "started" || busy === "approve") return line("ring", "Live, starting", "Takes up to 3 minutes");
  if (busy === "paperStart") return { ...line("ring", "Play money", "Starting"), play: true };
  return known.bar || !known.free && line("question", "May still trade", "");
}

/** What the owner can do about a trouble: one button, or nothing. */
const REMEDIES = {
  stop: () => button("stop", "STOP again", "stop"), saved: () => REMEDIES.stop(),
  interrupted: kind => setup?.ready && !over() ? link("home/resume", "Resume", kind) : REMEDIES.left(kind),  // Else the engine would refuse.
  left: kind => link("limits", "Approve again", kind), ended: kind => REMEDIES.left(kind), unsettled: kind => REMEDIES.left(kind),
  order: kind => link("home/resolve", "Resolve the order", kind),
  loss: kind => day?.loss?.paused && !day.loss.today && button("clearPause", "Clear pause", kind),
  restricted: kind => button("battery", "Change", kind), battery: kind => button("battery", "Allow checks", kind),
  alarms: kind => button("notifications", "Turn on alarms", kind),
};
for (const key of ["open", "approve", "approvals", "failing", "sell", "remains", "differs", "night", "cancel", "elsewhere"]) REMEDIES[key] = kind => button("robinhood", "Open Robinhood", kind);
const remedy = (key, kind = "filled") => REMEDIES[key]?.(kind);
/** The text of a trouble goes on after its words; this is that part as sentences of its own, the first `n` of them. */
const why = ({ text }, n = Infinity) => sentence(text.replace(/^[. ]+/, "").split(/(?<=[\w)]\.) /).slice(0, n).join(" "));

// ---------- What more than one place shows ----------
/** What Android must allow before real trading can begin or go on: this card then stands in the place of the word to type. */
function hindrance() {
  const found = android.find(({ key }) => key !== "battery");
  return found && card({ title: found.words, text: why(found), act: remedy(found.key) });
}
/** When the market in which a holding can be sold opens, and the end of the approval if that comes first. Nothing while it is open. */
const nextSale = symbol => {
  const opens = told.rests[symbol] || told.live && !isOpen() && told.stretch.next.starts_at, ends = day?.approval?.expires_at;
  return opens && { opens: coming(opens), ends: ends && ms(ends) <= ms(opens) && coming(ends) };
};
/** What is held of one fund. When it rests or will be sold soon, that stands in the place of its shares. Without a figure of the last check it says what
    was paid, and the page behind it the last figure with its time. With play money there is no more to tell than this row. */
const heldRow = ({ symbol, shares: number, paid, worth, gain, old, play }) => {
  const known = worth != null && !old, rests = !play && told.rests[symbol] && nextSale(symbol), sale = !play && !told.watch && wrong("judging"), small = rests ? rests.ends ? `Approval ends ${rests.ends}` : `Rests until ${rests.opens}` : /^Sale within/.test(sale?.words) && sale.text.includes(symbol) ? sale.words.replace("Sale", "Sells") : `${shares(number)} shares`;
  return row({ to: !play && `home/hold/${symbol}`, icon: symbol === "SQQQ" ? "down" : "up", look: "held", title: symbol, small, value: known ? usd(worth) : `paid ${usd(paid)}`, below: known && change(gain),
    spoken: `${symbol}, ${small}, ${known ? `worth ${spelled(worth)}, ${gain < 0 ? "down" : "up"} ${spelled(gain)}` : `paid ${spelled(paid)}`}` });
};
/** What an approval allows, in the same words and order wherever it stands: its five limits, the rule and the time. An end of null is STOP, without one
    nobody knows it. */
const allowed = (most, rule, starts, ends) => [...most ? [["Buys up to", cap(most.max_exposure_usd)], ["Per order", cap(most.max_order_usd)], ["Traded a day", cap(most.max_daily_notional_usd)], ["Orders a day", `${most.max_orders}`], ["Loss limit", cap(most.max_daily_loss_usd)]] : [],
  ["Strategy", rule], ["Starts", starts], ["Ends", ends ? until(ends) : ends === null && "When I press STOP"]];
/** How much of the limits is used today. */
const meters = () => told.meters && h`${facts([["Holds", "exposure", cap], ["Traded", "traded", cap], ["Orders", "orders", String], ["Loss", "loss", cap]].map(([name, key, said]) => {
  const [used, limit] = told.meters[key];
  return used != null && [name, `${said(used)} of ${said(limit)}`, used / limit];
}))}<p class="small">Used since 8 PM New York.</p>`;

/** The orders as the owner sees them, the latest first: those of one kind that follow each other within ten minutes are one. `n` is their address. */
function grouped(orders) {
  const groups = [];
  for (const order of [...orders].sort((a, b) => ms(a.at) - ms(b.at))) {
    const at = ms(order.at), last = groups[0];
    if (last && ["symbol", "side", "state"].every(name => last[name] === order[name]) && at - last.to <= 10 * MINUTE)
      Object.assign(last, { to: at, number: last.number + 1, quantity: last.quantity + order.quantity, dollars: last.dollars + order.dollars, result: order.result == null ? last.result : last.result + order.result });
    else groups.unshift({ ...order, n: `${at / 1e3 | 0}`, at, to: at, number: 1 });
  }
  return groups;
}
const orderName = ({ side, symbol, state }) => `${(side === "buy" ? { filled: "Bought", open: "Buying" } : { filled: "Sold", open: "Selling" })[state] || capital(side)} ${symbol}`;
const STATES = { filled: "Filled", open: "Sent, not filled yet", ended: "Not filled", absent: "Absent, still counted", unknown: "No answer" };
/** An order of the night waits for one minute at its price, then GRANDE cancels it: [state, until, shares, price] of the one that waits. */
const nightOrder = ({ night, state }) => night && state === "open" && told.night_order || {};
/** `said` is the small line below the name; without it the time. */
const orderRow = (order, said = clock(order.at)) => {
  const { state, until: end, shares: number } = nightOrder(order);
  return row({ to: order.n && `activity/order/${order.n}`, icon: order.side, badge: order.night && "moon", title: state ? orderName(order).replace(" ", ` ${shares(number)} `) : orderName(order), value: usd(order.dollars),
    small: !state ? said : state === "cancelling" ? "Being cancelled" : `${state === "left" ? "Can fill" : "Waits"} until ${coming(end)}`,
    below: order.result != null ? change(order.result) : order.state === "filled" ? `${shares(order.quantity)} shares` : !state && STATES[order.state] });
};

// ---------- Reading ----------
let reading, missed, files;
/** One round at a time. After an action, wait for the running round and ask again. */
async function refresh(again) {
  if (again && reading) await reading;
  return reading = reading || read().finally(() => { reading = null; });
}

async function read() {
  const before = status.generation, turn = turns, traded = () => JSON.stringify([day?.last_order_at, day?.held]), earlier = traded(), past = underway, settled = () => { if (past === underway && past !== "stopping") underway = ""; };
  try {
    device = await ask("app_device");
    for (const kept in formats) delete formats[kept];  // The time zone may be another one.
    const next = await ask("app_now", { device });
    missed = false;
    ({ status, android, day } = next);
    if (turn === turns) signIn = next.sign_in;  // Else it may be the link before the one that is being made.
    if (traded() !== earlier) reports = {};
    if (status.worker_reachable === false ? status.idle : !next.told.live) failed = "";
    settled();
    if (refused?.action === "read") refused = undefined;
    judge(next.told);
  } catch (error) {
    if (!known && device.starting && /in time$/.test(error.message)) return;  // Nothing of GRANDE runs yet.
    if (known && !missed) { missed = true; return draw(); }  // One late answer is no alarm.
    status = {};
    settled();
    judge();
    if (!refused && !failed && !/in time$/.test(error.message)) refuse(error.message, "", "", "read");
  }
  if (status.generation !== before) unresolved = undefined;  // Looked up before a review, a start or a STOP.
  if (review && (status.worker_reachable === false || status.generation !== review.generation)) {
    forgetReview();
    if (!live() && !busy) refuse(CHANGED, "", "", "review");
  }
  draw();
  readFiles();
}

/** What lies in the phone's files: the setup, and what the place that is shown reads. It may take long, so nothing that is told of this moment waits for it. */
function readFiles() {
  files = files || (async () => {
    if (!setup || setup.document.schema_version < 3 && told.free) setup = await ask("app_setup_read");  // One from before the night comes unchanged while a session uses it, and for the form with the night.
    await READS[shown.split("/")[0]]?.();
    if (refused?.action === "files") refused = undefined;
  })().catch(error => { if (!refused && !failed) refuse(error.message, "", "", "files"); }).finally(() => { files = null; draw(); });
}

const forgetReview = () => {
  review = undefined;
  for (const id in typed) delete typed[id];
};

/** What has just been done, in one line above the bar, for 4 seconds, or for 10 when it needs two. */
function say(text) {
  snack = text;
  draw();
  clearTimeout(say.over);
  say.over = text && setTimeout(() => say(""), $("snack").offsetHeight > 60 ? 1e4 : 4e3);
}
