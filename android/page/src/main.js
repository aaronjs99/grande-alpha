// ---------- Actions ----------
const NEVER_WAITS = new Set(["close", "shutdown"]);
let stops = 0;
const go = page => { location.hash = page; };

/** Only one at a time, except STOP and exit, which never wait. The job may return a sentence for the owner. */
async function run(name, job, refused = refuse) {
  if (busy) return;
  busy = name;
  fault = undefined;
  say("");
  draw();
  try {
    const told = await job();
    if (told) say(told);
  } catch (error) { refused(error.message); }
  busy = "";
  draw();
  await refresh(true);
}

/** Bring a step of the setup, or its form, into view and tell a screen reader. */
function show(id) {
  draw();
  $(id)?.scrollIntoView({ block: "start" });
  $(id)?.focus({ preventScroll: true });
}

const DO = {
  battery: () => run("battery", async () => { await ask("app_battery_settings"); }),
  notifications: () => run("notifications", async () => { await ask("app_notification_settings"); }),
  close: () => { say(""); draw(); },

  paperStart: () => run("paperStart", async () => {
    const amounts = Object.fromEntries(Object.keys(PAPER_FIELDS).map(name => [name, String(form[`paper-${name}`] ?? PAPER_FIELDS[name]).trim()]));
    const strategy = ruleEditor("paper", true);
    await ask("research_paper_start", { ...amounts, ...(strategy && { strategy }), loop_demo: false, news_enabled: false, social_enabled: false, local_ai_enabled: false, local_ai_model: "" });
    delete form.moment;
    scrollTo(0, 0);
    document.querySelector("#page h1").focus({ preventScroll: true });
  }, text => refuse(text, /virtual/i.test(text) && (amount(form["paper-initial_cash"] ?? "1000") >= 1 ? "paper-trade_cash" : "paper-initial_cash"))),

  connect: () => run("connect", async () => {
    accounts = (await ask("connect")).accounts.filter(account => account.agentic_allowed);
    if (!accounts.length) throw Error("Connected, but Robinhood reported no account that allows Agentic trading");
  }, text => refuse(text === "timed out" ? "The sign-in was not finished within five minutes" : text)),
  async example() {
    const { example } = await ask("app_setup_read");
    for (const [key, value] of Object.entries(example.scope)) if (value !== null && key !== "allowed_symbols") form[`f-${key}`] = /_at$/.test(key) ? local(ms(value)) : String(value);
    draw();
  },
  ends(until) {
    form["f-expires_at"] = until === "never" ? "" : local(until === "hour" ? ms(day.now) + 60 * MINUTE : ms(day.closes_at));
    draw();
  },
  save: () => run("save", async () => {
    for (const key of ["starts_at", "expires_at"]) if ($(`f-${key}`).validity.badInput) throw Error(`${NAMES[key]}: enter a complete date and time`);
    const number = String(entry("account_number")).trim(), masks = accounts.map(account => account.masked);
    if (number && masks.length && !masks.some(mask => mask.endsWith(number.slice(-4)))) throw Error(`${NAMES.account_number}: this is not the connected account ${masks.join(" or ")}`);
    const document = documentFromForm();
    setup = { ...setup, document, ...await ask("app_setup_save", { document, poll_seconds: amount(entry("poll_seconds")) }) };
    for (const id in form) if (id.startsWith("f-")) delete form[id];
    editing = false;
    forgetReview();
  }, refuseSetup).then(() => fault || show("step-3")),
  edit() { editing = true; forgetReview(); show("step-2"); },
  review: () => run("review", async () => {
    const { candidate_path, authorization_path, earnings_database, poll_seconds } = setup;
    review = await ask("review", { candidate_path, authorization_path, earnings_database, poll_seconds });
  }, text => {
    editing ||= text.startsWith("This account number");
    refuse(text, editing && "f-account_number");
  }).then(() => review && show("step-3")),
  read() { step3read = true; show("step-4"); },
  reread() { step3read = false; show("step-3"); },
  approve: () => run("approve", async () => {
    const { scope_digest, generation, replaces_approval } = review, before = stops;
    await ask("authorize", { phrase: `${typed["word-approve"].trim()} ${scope_digest}`, withdraw_earlier: replaces_approval === true });
    if (stops > before) return;  // STOP wins over a start that is still on its way.
    await ask("start", { scope_digest, expected_generation: generation });
    if (stops > before) await ask("stop"); else go("today");
  }),
  resume: () => run("resume", async () => {
    await ask("app_resume");
    forgetReview();
    scrollTo(0, 0);
  }),

  lookUp: () => run("lookUp", async () => {
    unresolved = (await ask("resolve_order")).unresolved;
    go("live");
  }).then(() => { const box = $("orders"); if (box) { box.open = true; box.scrollIntoView(); } }),
  resolve: ref => run("resolve", async () => {
    const result = await ask("resolve_order", { ref, phrase: `${typed[`word-resolve-${ref}`].trim()} ${ref}` });
    if (!result.resolved) throw Error(result.reasons.join(". "));
    unresolved = undefined;
    return "Recorded as absent. It still counts toward the limits of its day.";
  }),
  clearPause: () => run("clearPause", async () => (await ask("recovery_ack")).recovery_pause_cleared
    ? "The loss pause is cleared. The loss of today still counts." : "There was no loss pause to clear."),
  revoke: () => run("revoke", async () => {
    await ask("revoke", { phrase: `${typed["word-revoke"].trim()} ${day.account}` });
    forgetReview();
    return "The approval is withdrawn and trading is stopped. No order was cancelled.";
  }),

  group(id) { by = id; report = undefined; refresh(true); },
  compare: () => run("compare", async () => {
    const asked = by, found = await ask("app_trade_report", { by, download: true });
    report = by === asked ? found : undefined;
  }),
  licences: () => run("licences", async () => { licences = h`${(await ask("app_licences")).text}`; }),
  signOut: () => run("signOut", async () => {
    await ask("shutdown").catch(() => {});  // Without a worker there is nothing to close.
    const { stored_sign_in_removed } = await ask("app_sign_out");
    missed = true;
    forgetReview();
    return stored_sign_in_removed ? "Signed out. The stored sign-in was removed from this phone." : "There was no stored sign-in.";
  }),
  shutdown: () => end("shutdown", ({ warning }) => `Trading is stopped and GRANDE's engine is closed. ${warning ? `${warning}.` : ""} You can close the app.`),
};

/** STOP or exit, whatever else is going on. Without an answer the phone's own record blocks new orders. */
async function end(operation, told) {
  const nothing = !busy && status?.control_record === "missing";
  let text, alarm = false;
  stops++;
  forgetReview();
  try {
    text = told(await ask(operation));
  } catch {
    try {
      await ask("app_stop_fallback");
      missed = true;
      await refresh(true);
      alarm = !status?.idle && !reachable();
      text = alarm ? `STOP is saved on this phone, but GRANDE's engine did not confirm it. ${ROBINHOOD}` : `Stopped. ${ROBINHOOD}`;
    } catch (fallback) {
      alarm = !nothing;
      text = nothing ? "Nothing was running." : `STOP could not be confirmed. ${sentence(fallback.message)} Use the Robinhood app now.`;
    }
  }
  missed = true;
  say(text, alarm);
  draw();
  await refresh(true);
}

function stop() {
  const real = live() || interrupted(), virtual = paperOn();
  if (!virtual) go("today");
  scrollTo(0, 0);
  return end("stop", () => real ? `Stopped at ${time(ms(day?.now) || Date.now())}. An order already sent can still fill, and nothing is sold.`
    : virtual ? "The paper run is stopped and saved." : "Nothing was running. New orders stay blocked until you approve a session.");
}

// ---------- Drawing ----------
const PAGES = { today, paper: paperPage, trades: tradesPage, live: livePage, settings: settingsPage };
const LABELS = { live: "LIVE", paper: "PAPER" };
let shown;

function draw() {
  if (status === undefined) return;
  const page = PAGES[location.hash.slice(1)] ? location.hash.slice(1) : "today", { kind, strip } = situation();
  const root = document.documentElement, scale = device.font_scale || 1;
  root.dataset.theme = device.dark ?? matchMedia("(prefers-color-scheme:dark)").matches ? "dark" : "light";
  root.style.fontSize = `${100 * scale}%`;
  root.className = innerWidth / scale < 312 ? "large" : "";
  $("strip").className = kind;
  put($("strip"), h`<i></i><span>${LABELS[kind] && h`<b>${LABELS[kind]}</b> – `}${strip}</span>`);
  const box = $("message"), before = box.drawn;
  put(box, message && h`<div class="note ${!message.alarm && "calm"}"><p>${message.text}</p>${button("close", "Close")}</div>`);
  $("stop").classList.toggle("on", live() || interrupted() || paperOn());
  $("stop").setAttribute("aria-label", live() || interrupted() ? "STOP live trading" : paperOn() ? "STOP the paper run" : "STOP. Nothing is running now");
  put($("page"), h`<section data-k="${page}">${PAGES[page]()}</section>`);
  if (page !== shown) turn(page);
  // In a low narrow window a message scrolls with the page, so bring a new one into view.
  if (message && box.drawn !== before && getComputedStyle($("top")).display === "contents") box.scrollIntoView();
}

function turn(page) {
  const first = shown === undefined;
  shown = page;
  for (const tab of document.querySelectorAll("nav a,.gear")) tab.hash === `#${page}` ? tab.setAttribute("aria-current", "page") : tab.removeAttribute("aria-current");
  if (!first) {
    if (!busy) fault = undefined;
    scrollTo(0, 0);
    document.querySelector("#page h1").focus({ preventScroll: true });
  }
  report = undefined;
  refresh(true);
}

addEventListener("hashchange", draw);
addEventListener("click", ({ target }) => {
  const pressed = target.closest("button,a");
  if (pressed?.tagName === "A") say("");
  else if (pressed?.id === "stop") stop();
  else if (pressed?.dataset.do && !pressed.hasAttribute("aria-disabled")) DO[pressed.dataset.do](pressed.dataset.extra);
});
for (const kind of ["input", "change"]) addEventListener(kind, ({ target }) => {
  if (target.id.startsWith("word-")) typed[target.id] = target.value; else form[target.id] = target.type === "checkbox" ? target.checked : target.value;
  if (fault?.id === target.id) fault = undefined;
  draw();
});
addEventListener("grandedevice", () => refresh(true));
document.addEventListener("visibilitychange", () => refresh());
matchMedia("(prefers-color-scheme:dark)").onchange = draw;
refresh();
setInterval(() => document.hidden || refresh(), 2e3);
