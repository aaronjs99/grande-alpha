// ---------- State ----------
let status, device = {}, day, setup, journal, report, licences;
let accounts = [], review, step3read, editing, unresolved, busy, message;
const typed = {}, form = {};  // By the id of their field.
let fault;  // The field that was refused: { id, text }.

const reachable = () => !!status && status.worker_reachable !== false;
/** In the phase "Error" the session has ended, whatever the records still say. */
const live = () => reachable() && status.running && status.phase !== "Error";
/** A saved session that no worker reports on: it may still trade, or the app was ended. */
const interrupted = () => !status || !reachable() && !status.local_stop_recorded && status.control_record !== "missing";
const ended = () => interrupted() && !!status?.recorded_running && !status.working;
const paper = () => status?.research?.paper;
const paperOn = () => !!paper()?.active;
/** The same condition as on the desktop. */
const canConnect = () => !live() && !interrupted();
/** An order of any day whose end GRANDE does not know. While a session runs, the session itself waits for it. */
const uncertain = () => canConnect() && status.order_unresolved;
const names = list => list.map(([quantity, symbol]) => `${shares(quantity)} ${symbol}`).join(" and ");
/** What is held in the account that was reviewed last. A remainder worth less than a cent counts nowhere. */
const holdings = () => (day?.held || []).filter(item => item.cost >= .01);
const heldHere = () => names(holdings().map(item => [item.quantity, item.symbol]));
/** Without a session, status.held names what is held in every account that GRANDE traded. */
const heldText = () => names((status?.held || []).map(text => text.split(" "))) || heldHere();
const heldElsewhere = () => !!day && !live() && status?.held.length > holdings().length;
const paid = () => usd(day.held.reduce((sum, item) => sum + item.cost, 0));
/** Robinhood and GRANDE's records name different quantities, so no approval helps. */
const mismatch = () => status.phase === "Error" && /GRANDE recorded/.test(status.error);
/** What GRANDE holds waits for its owner's choice: a new approval, or his own sale. */
const unmanaged = () => !!heldText() && canConnect() && !paperOn() && !uncertain() && !mismatch();

/** What a loss stop holds back. */
function lossText() {
  const { at, today, paused, until } = day.loss, end = until ? `until ${when(ms(until))}` : "until you clear the pause";
  if (!today) return `Buying is paused after the loss stop of ${date(ms(at))}, ${end}.`;
  const later = paused && (!until || date(ms(until)) !== date(ms(day.now)));
  return `The daily loss stop was reached at ${time(ms(at))}. Nothing is bought for the rest of the day${later ? `, and after that not ${end}` : ""}.`;
}

/** What is true now: the strip on every page, and the headline and explanation of Today. */
function situation() {
  const state = (kind, strip, title, text, alarm) => ({ kind, strip, title, text, alarm });
  const held = heldText(), stays = held && `GRANDE's records still show ${held} as held${heldElsewhere() ? `, ${heldHere() && "partly "}in another account than the one you reviewed last` : ""}. No session manages it, so GRANDE does not sell it.`;
  const lost = uncertain() ? "An order was open, or its outcome unknown, when live trading ended. Until that is clear, GRANDE sends no other order in the same account." : "";
  if (interrupted()) {
    if (ended()) return state("warn", "Not trading – session interrupted", "Your live session was interrupted", `The app was ended during the session. Nothing is checked, bought or sold now${held ? `, and nobody manages ${held}` : ""}. ${ROBINHOOD}`, true);
    const strip = "No answer – may still trade";
    if (!status) return state("warn", strip, "GRANDE does not answer", `This page has no contact with GRANDE's engine. ${ROBINHOOD}`, true);
    if (status.recorded_running === null) return state("warn", strip, "GRANDE's records cannot be read", `${status.control_error}. ${ROBINHOOD}`, true);
    return state("warn", strip, "GRANDE's engine does not answer", `Nobody can tell what your live session does now. ${ROBINHOOD}`, true);
  }
  if (!reachable()) {
    if (lost) return state("warn", "Not trading – an order is unresolved", "An order has no answer yet", `${lost} ${stays} ${ROBINHOOD}`, true);
    if (!status.idle) return state("warn", "No answer – stop saved", "Stop saved, not confirmed", `Trading was stopped on this phone, but GRANDE's engine does not answer, so what it does is not verified. ${ROBINHOOD}`, true);
    return held ? state("warn", "Not trading – a holding is not managed", "Nothing is running", stays, true)
      : state("none", day?.account ? "Not trading" : "Not started", "Nothing is running", "Opening the app starts nothing.");
  }
  if (live()) return { ...session(held), kind: "live", strip: `real money – account ${status.account_masked || "not confirmed yet"}` };
  if (paperOn()) return state("paper", "virtual money", "No real money is trading", `A paper run with virtual money is going on. ${lost} ${stays}`, !!(lost || held));
  const [kind, strip] = lost ? ["warn", "Not trading – an order is unresolved"] : held && !mismatch() ? ["warn", "Not trading – a holding is not managed"] : ["off", "Not trading"];
  if (/^(Error|Recovery blocked)$/.test(status.phase)) {  // The error itself stays on record after a later connection or STOP.
    const over = ms(day?.approval?.expires_at) && ms(day.approval.expires_at) <= ms(day.now);
    return state(kind, strip, over ? "Your approved time is over" : status.phase === "Recovery blocked" ? "The saved session could not go on" : "Trading ended by itself",
      `${sentence(status.error)} ${mismatch() ? "" : `${lost} ${stays}`.trim() || "Any open orders stay at Robinhood and are no longer managed."} ${ROBINHOOD}`, true);
  }
  if (lost) return state(kind, strip, "An order has no answer yet", `${lost} ${stays} ${ROBINHOOD}`, true);
  if (status.phase === "Stopped" && day?.account) return state(kind, strip, "Stopped", `New orders are blocked. ${stays}`, !!held);
  if (status.connected) return state(kind, strip, "Connected, not trading", stays || "Set your limits, then review and approve them to start.", !!held);
  return state(kind, strip, "Nothing is running", stays || "No order is sent without your approval.", !!held);
}

/** How long a session has not checked while the market is open. */
const unseen = () => status.phase === "Running" && status.last_cycle?.at && day ? ms(day.now) - Math.max(ms(status.last_cycle.at), ms(day.opens_at)) : 0;

/** Headline and explanation while real money is traded. */
function session(held) {
  const cycle = status.last_cycle || {}, silent = ms(cycle.at) - Math.max(ms(cycle.unread_since), ms(day?.opens_at));
  const holding = held && `GRANDE holds ${held}.`, loss = day?.loss ? lossText() : "";
  if (status.phase === "Waiting for market") return { title: "Waiting for the market", text: `While the market is closed, nothing is checked, bought or sold. ${loss} ${holding}`, alarm: !!loss };
  const refused = (cycle.reasons || []).filter(reason => reason.includes(": The broker"));
  if (refused.length) return { title: "Robinhood refuses an order", text: `${sentence(refused.join("; "))} GRANDE asks again at every check. If this lasts, look at the account in the Robinhood app. ${holding}`, alarm: true };
  if (cycle.unread_since && silent > 5 * MINUTE) return { title: "Robinhood cannot be reached", text: `No answer for ${span(silent)}. Nothing can be bought or sold until it answers. ${holding}`, alarm: true };
  if (unseen() > GAP) return { title: "GRANDE has stopped checking", text: `There was no check for ${span(unseen())}. Nothing is bought or sold meanwhile, not even to limit a loss. If this lasts, use the Robinhood app. ${holding}`, alarm: true };
  if (status.data_coverage?.clock_slow) return { title: "This phone's clock is slow", text: `Current quotes cannot be used. Set the clock now. ${holding}`, alarm: true };
  if (status.phase === "Waiting for Robinhood") return { title: "Waiting for Robinhood", text: `It cannot be reached, so nothing is checked, bought or sold. GRANDE tries again until it answers or the approved time ends. ${loss} ${holding}`, alarm: true };
  if (status.phase !== "Running") return { title: "Starting", text: `GRANDE checks the account and its own records. ${loss} ${holding}`, alarm: !!loss };
  if (loss) return { title: day.loss.today ? "Loss stop reached" : "Buying is paused", text: `${loss} ${holding} ${held && !cycle.unread_since ? "It can still sell it." : ""}`, alarm: true };
  if (held) return { title: `Holding ${held}`, text: `Paid ${paid()}. See what it is worth now in the Robinhood app.` };
  if (status.data_coverage?.collecting_prices) return { title: "Collecting prices", text: "No TQQQ or SQQQ is bought before 30 minutes of QQQ prices are in." };
  return { title: "Watching, nothing held", text: "GRANDE buys only when its rule and every limit allow it." };
}

// ---------- Reading ----------
let reading, missed;
/** One round at a time. After an action, wait for the running round and ask again. */
async function refresh(again) {
  if (again && reading) await reading;
  return reading ||= read().finally(() => { reading = null; });
}

async function read() {
  let next;
  try {
    next = await ask("status");
    missed = false;
  } catch {
    if (reachable() && !missed) { missed = true; return draw(); }  // One late answer is no alarm.
    next = await ask("app_saved_status").catch(() => null);
  }
  if (status?.generation !== next?.generation) unresolved = undefined;  // Looked up before a review, a start or a STOP.
  status = next;
  if (review && (!reachable() || status.generation !== review.generation)) {
    forgetReview();
    if (!live() && !busy) say("Something changed since the review. Review again.", true);
  }
  try {
    [device, day] = await Promise.all([ask("app_device"), ask("app_day")]);
    for (const check of day.checks) Object.assign(check, { from: ms(check.from), to: ms(check.to) });
    setup ||= await ask("app_setup_read");
    if (shown === "paper") journal = await ask("app_paper_journal");
    if (shown === "trades" && day.last_order_at && !report) {
      const asked = by, found = await ask("app_trade_report", { by, download: false }).catch(error => ({ refused: error.message }));
      if (by === asked) report = found;  // Another grouping was chosen meanwhile; the next round reads it.
    }
  } catch (error) { message ||= { text: sentence(error.message), alarm: true }; }
  draw();
}

const forgetReview = () => {
  review = step3read = undefined;
  for (const id in typed) delete typed[id];
};

/** One message at a time, on every page, until it is closed, the page changes or something else is done. */
const say = (text, alarm) => { message = text && { text, alarm }; };
