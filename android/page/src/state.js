// ---------- State: what Python has judged, ready to show, and the little that only the page can know ----------
let known, told;  // What Python says of this moment (interfaces/phone_view.py); `told` with what only the page knows.
let status = {}, day, android = [], device = {}, setup, journal, licences;
let signIn = "", sentLink;  // The link that waits for a PC, because Robinhood refuses its sign-in page on a phone, and the one that was sent.
let accounts = [], review, editing, unresolved, busy, message;
let reports = {};  // Of the trades, by month, symbol and year. Another page and another trade make them old.
let failed;  // Why STOP could not be confirmed.
let underway;  // "stopping" until STOP is answered. Then "stopped", and "started" after an accepted start, until a newer answer tells of it.
const typed = {}, form = {};  // By the id of their field.
let fault;  // The field that was refused: { id, text }.

const live = () => told.live;
/** A session may still trade unseen, or was interrupted. It must end or go on before anything new. */
const stuck = () => !told.live && !told.free;
const wrong = key => told.troubles.find(trouble => trouble.key === key);
/** Whether STOP may stop real money: also before the first answer, during a start, and while nobody has confirmed the last STOP. */
const atWork = () => !told?.free || busy === "approve" || status.worker_reachable === false && !status.idle;
const paper = () => status.research?.paper;
const paperOn = () => !!paper()?.active;
const paid = () => usd(day.held.reduce((sum, item) => sum + item.cost, 0));
/** What is held, unless the strip says so already. */
const holding = () => told.held && !flat(mark()[1]).includes(told.held) && `${told.held} ${live() ? "" : "still "}held`;
const now = () => ms(day?.now) || Date.now();
/** "today 4:00 PM", or with its date. */
const until = at => date(at) === date(now()) ? `today ${time(at)}` : when(at);

/** Only the page can know that Python does not answer at all, that STOP is on its way or has failed, and that a start was accepted. What was held at last is still named. */
function judge(next) {
  const silent = "No contact", held = (next || told)?.held, line = held && `${held} held`;
  known = next || { key: "silent", mark: "May still trade", words: silent, lines: ["GRANDE does not answer", line], light: "unknown", live: false, free: false, held,
    troubles: [{ key: "silent", words: silent, told: silent, text: `. GRANDE does not answer. Nobody knows what it does now. ${ROBINHOOD}` }] };
  const worst = (key, words, first, text) => ({ ...known, key, words, lines: [first, line], light: key === "stop" ? "unknown" : "veiled", troubles: [{ key, words, told: words, text }, ...known.troubles] });
  told = failed ? worst("stop", "STOP failed", "Stop your orders in the Robinhood app now", `. ${failed}`)
    : /^stop/.test(underway) ? { ...worst("stopping", "Stopping", "", ". GRANDE has not confirmed it yet."), light: known.free ? known.light : "veiled", mark: next ? known.mark.replace("Live", "Account") : "GRANDE Alpha", live: false }
      : underway ? { ...worst("started", "Starting", "The first check is running"), mark: known.mark.replace(/,.*/, ""), live: false, free: false, troubles: [] } : known;
}

/** What kind of moment this is, on every page: a kind for the eye and few words. */
function mark() {
  const [worst] = told.troubles, [first, ...rest] = told.mark.split(" ");
  if (worst && (failed || !live()) && shown !== "today") return ["warn", worst.told];
  if (live()) return ["live", h`<b>${first}</b> ${rest.join(" ")}`];
  if (shown === "paper" || shown === "today" && told.key === "paper") return ["", h`<b>${paperRun()?.source === "broker_quotes" ? "Paper" : "Demo"}</b>`];
  if (shown === "trades") return ["", "Real money"];
  if (shown === "live" && told.free && setup && day && step() > 2) return ["", !review && "Not trading yet"];  // The note names its account itself.
  return worst || shown === "today" ? [worst ? "warn" : "", told.mark] : ["", "GRANDE Alpha"];
}

/** What the owner can do about it: about the worst trouble that leaves something to do, else in this calm moment. */
const again = () => !paperOn() && [link("live", "Approve again", "slip")], nothing = () => [];
const ACTS = {
  stop: nothing, stopping: nothing, silent: nothing, saved: nothing, records: nothing, differs: nothing,
  order: () => !stuck() && [button("lookUp", "Resolve the order", { kind: "slip" })],
  unsettled: () => !stuck() && again(),
  approvals: () => !live() && ACTS.connected(),
  interrupted: () => setup?.ready && !over() && [link("today/resume", "Resume", "slip warm")],  // Else the engine would refuse.
  ended: again, left: again,
  loss: () => day?.loss?.paused && !day.loss.today && [clearPause()],
  restricted: () => [button("battery", "Change", { kind: "slip" })],
  battery: () => [button("battery", "Allow", { kind: "slip" })],
  alarms: () => [button("notifications", "Allow", { kind: "slip" })],
  paper: () => [link("paper", "Show play money", "slip")],
  connected: () => [link("live", setup?.ready ? "Go live" : "Set limits", "slip")],
  ready: () => (day?.limits ? [["live", "Go live"], ["paper", "Try play money"]] : [["paper", "Try play money"], ["live", "Go live"]]).map(([page, text], i) => link(page, text, i ? "link" : "slip")),
};
function acts() {
  for (const { key } of [...told.troubles, told]) {
    const found = ACTS[key]?.();
    if (found) return found;
  }
}

// ---------- Reading ----------
let reading, missed, files;
/** One round at a time. After an action, wait for the running round and ask again. */
async function refresh(again) {
  if (again && reading) await reading;
  return reading = reading || read().finally(() => { reading = null; });
}

async function read() {
  const before = status.generation, turn = turns, earlierLink = signIn, traded = () => JSON.stringify([day?.last_order_at, day?.held]), earlier = traded(), past = underway, over = () => { if (past === underway && past !== "stopping") underway = ""; };
  try {
    device = await ask("app_device");
    for (const kept in formats) delete formats[kept];  // The time zone may be another one.
    const next = await ask("app_now", { device });
    missed = false;
    ({ status, android, day } = next);
    if (turn === turns) signIn = next.sign_in;  // Else it may be the link before the one that is being made.
    if (traded() !== earlier) reports = {};
    if (status.worker_reachable === false ? status.idle : !next.told.live) failed = "";
    over();
    judge(next.told);
  } catch (error) {
    if (!known && device.starting && /in time$/.test(error.message)) return;  // Nothing of GRANDE runs yet.
    if (known && !missed) { missed = true; return draw(); }  // One late answer is no alarm.
    status = {};
    over();
    judge();
    if (!message && !failed && !/in time$/.test(error.message)) say(error.message);
  }
  if (status.generation !== before) unresolved = undefined;  // Looked up before a review, a start or a STOP.
  if (review && (status.worker_reachable === false || status.generation !== review.generation)) {
    forgetReview();
    if (!live() && !busy) say(CHANGED);
  }
  if (lifted === "address" && !signIn && busy !== "signedIn") signInOver();  // The phone's own browser may have opened the address.
  draw();
  if (signIn && !earlierLink && shown === "live" && !lifted) next();  // The button that had the focus is gone.
  readFiles();
}

/** What lies in the phone's files. It may take long, so nothing that is told of this moment waits for it. */
function readFiles() {
  files = files || (async () => {
    setup = setup || await ask("app_setup_read");
    if (shown === "paper") journal = await ask("app_paper_journal");
  })().catch(error => { if (!message && !failed) say(error.message); }).finally(() => { files = null; draw(); });
  if (shown === "trades" && day?.last_order_at) for (const by of ["month", grouping]) {  // The picture always shows the months.
    const mine = reports;
    if (by in mine && !mine[by]?.old) continue;
    mine[by] = mine[by] && { refused: mine[by].refused };  // It stands until the next answer.
    ask("app_trade_report", { by, download: false }).catch(error => ({ refused: error.message })).then(report => {
      mine[by] = report;
      if (report.refused) setTimeout(() => { report.old = true; }, 3e4);  // Asked again.
      draw();
    });
  }
}

const forgetReview = () => {
  review = undefined;
  for (const id in typed) delete typed[id];
};

/** One message at a time, on every page, until it is closed, a link is followed or something else is done. A refusal stays also then. */
const say = (text, few = text && brief(text), stays) => { message = text && { text, few, stays }; };
