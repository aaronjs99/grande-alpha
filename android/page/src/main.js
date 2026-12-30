// ---------- Actions ----------
const NEVER_WAITS = new Set(["close", "shutdown"]);
/** One thing at a time. A sign-in waits for a PC and holds nothing up; another one can begin as soon as its link is there. */
const waits = action => busy && !NEVER_WAITS.has(action) && (busy !== "connect" || action === "connect" && !signIn);
let stops = 0, turns = 0, links = 0, sending;
const go = to => { location.hash = to; };
/** The next screen of the same page. */
const next = () => { draw(); const title = document.querySelector("#page h1"); scrollTo(0, 0); title.scrollIntoView({ block: "nearest" }); title.focus({ preventScroll: true }); };

/** Only one at a time, except STOP and exit, which never wait. The job may return a sentence for the owner. */
async function run(name, job, refused = refuse) {
  if (waits(name)) return;
  busy = name;
  const turn = ++turns, current = () => turn === turns && busy === name;
  fault = undefined;
  say("");
  draw();
  try {
    const text = await job();
    if (text) say(text);
  } catch (error) { if (current()) refused(error.message); } finally { if (current()) busy = ""; }
  draw();
  await refresh(true);
}

const DO = {
  battery: () => run("battery", async () => { await ask("app_battery_settings"); }),
  notifications: () => run("notifications", async () => { await ask("app_notification_settings"); }),
  close: () => { say(""); draw(); },
  leave: () => { if (moved) history.back(); else location.replace(`#${shown}`); },

  paperStart: () => run("paperStart", async () => {
    const amounts = Object.fromEntries(Object.keys(PAPER_FIELDS).map(name => [name, String(form[`paper-${name}`] ?? PAPER_FIELDS[name]).trim()])), before = stops;
    await ask("research_paper_start", { ...amounts, strategy: ruleProfile("paper"), loop_demo: false, news_enabled: false, social_enabled: false, local_ai_enabled: false, local_ai_model: "" });
    if (stops > before) return void await ask("stop");
    await refresh(true);  // Then the first number is there.
    location.replace("#paper");
    next();
  }, text => {
    const [id, need] = refusedRule("paper", text) || [];
    if (id) return refuse(need, `paper-${id}`, "paper/rule");
    refuse(text, /virtual|^Each buy/i.test(text) && (amount(form["paper-initial_cash"] ?? "1000") >= 1 ? "paper-trade_cash" : "paper-initial_cash"), "paper/details");
  }),

  connect: () => run("connect", async () => {
    const mine = ++links, before = stops;
    signIn = form.address = "";
    if (lifted) DO.leave(); else draw();
    try { connected(await ask("connect")); } catch (error) { if (mine === links && (before === stops || !message)) signInOver(error.message); }
  }),
  async sendLink() {
    if (sending) return;
    const link = sending = signIn;
    try {
      await ask("app_send_link", { link });
      say("");
      await new Promise(done => setTimeout(done, 600));  // Paste takes this button's place, but not under a double tap.
      sentLink = link;
    } catch (error) { refuse(error.message); }
    sending = "";
    draw();
  },
  signedIn: () => run("signedIn", async () => {
    connected(await ask("app_signed_in", { address: form.address }));
    await refresh(true);
    signInOver();
  }, signInOver),
  async example() {
    const { example } = await ask("app_setup_read");
    for (const [key, value] of Object.entries(example.scope)) if (value !== null && key !== "allowed_symbols") form[`f-${key}`] = /_at$/.test(key) ? local(ms(value)) : String(value);
    draw();
  },
  ends(until) {
    form["f-expires_at"] = until === "never" ? "" : local(until === "hour" ? now() + 60 * MINUTE : ms(day.closes_at));
    if (!entry("starts_at")) form["f-starts_at"] = local(now());
    unfinished.clear();
    draw();
  },
  save: () => run("save", async () => {
    for (const key of unfinished) throw Error(`${NAMES[key]}: enter a complete date and time`);
    const number = String(entry("account_number")).trim(), masks = accounts.map(account => account.masked);
    if (number && masks.length && !masks.some(mask => mask.endsWith(number.slice(-4)))) throw Error(`${NAMES.account_number}: this is not the connected account, which ends ${masks.map(mask => mask.slice(-4)).join(" or ")}`);
    const document = documentFromForm();
    setup = { ...setup, document, ...await ask("app_setup_save", { document, poll_seconds: amount(entry("poll_seconds")) }) };
    for (const id in form) if (id.startsWith("f-")) delete form[id];
    editing = false;
    forgetReview();
    next();
  }, refuseSetup),
  edit() { editing = true; forgetReview(); location.replace("#live"); next(); },
  review: () => run("review", async () => {
    const { candidate_path, authorization_path, earnings_database, poll_seconds } = setup;
    review = await ask("review", { candidate_path, authorization_path, earnings_database, poll_seconds });
    next();
  }, refuseReview),
  approve: () => run("approve", async () => {
    const { scope_digest, generation, replaces_approval } = review, before = stops;
    await ask("authorize", { phrase: `${word("approve")} ${scope_digest}`, withdraw_earlier: replaces_approval === true });
    if (stops > before) return;  // STOP wins over a start that is still on its way.
    await ask("start", { scope_digest, expected_generation: generation });
    if (stops > before) return void await ask("stop");
    started();
    go("today");
  }, text => {
    if (brief(text) === CHANGED) forgetReview();
    refuse(text);
  }),
  resume: () => run("resume", async () => {
    await ask("app_resume");
    forgetReview();
    started();
    location.replace("#today");
    next();
  }),

  lookUp: () => run("lookUp", async () => {
    unresolved = (await ask("resolve_order")).unresolved;
    // Only a connected engine sees whether one order at Robinhood fits.
    if (status.connected) for (const order of unresolved) order.looked = await ask("resolve_order", { ref: order.ref });
    go("today/order");
  }),
  resolve: ref => run("resolve", async () => {
    const { offer } = unresolved[0].looked, order_id = offer?.order_id;
    const result = await ask("resolve_order", { ref, phrase: `${word(`resolve-${ref}`)} ${ref}`, ...offer && { order_id } });
    if (!result.resolved) throw Error(result.reasons.join(". "));
    unresolved = undefined;
    return offer ? "Taken over. Approve again." : `${result.doubt ? `${result.doubt}. ` : ""}Recorded as absent. It still counts for its day.`;
  }),
  clearPause: () => run("clearPause", async () => (await ask("recovery_ack")).recovery_pause_cleared
    ? "Pause cleared. Today's loss still counts." : "There was no pause."),
  revoke: () => run("revoke", async () => {
    await ask("revoke", { phrase: `${word("revoke")} ${day.account}` });
    forgetReview();
    return "Approval withdrawn. No order was cancelled.";
  }),

  group(id) { grouping = id; draw(); refresh(true); },
  compare: () => run("compare", async () => { reports = { month: await ask("app_trade_report", { by: "month", download: true }) }; }),
  licences: () => run("licences", async () => { licences = h`${(await ask("app_licences")).text}`; }),
  signOut: () => run("signOut", async () => {
    await ask("shutdown").catch(() => {});  // Without a worker there is nothing to close.
    const { stored_sign_in_removed } = await ask("app_sign_out");
    missed = true;
    forgetReview();
    return stored_sign_in_removed ? "Signed out" : "There was no sign-in";
  }),
  shutdown: () => end("shutdown", ({ warning }) => [`Trading is stopped and the engine is closed. ${sentence(warning) || ""}`, `Closed. ${/remain/.test(warning) ? "Something is still held." : /^No open/.test(warning || "No open") ? "" : "Check Robinhood."}`]),
};

/** Only a wrong address can be corrected. Else what was pasted is of no more use, and the owner stays on the page where he is by now. */
function signInOver(text) {
  if (/address/.test(text)) return refuse(text, "address", "live/address");
  signIn = form.address = "";
  if (lifted === "address") location.replace("#live");  // Not Back, because this may be found out twice.
  if (text) refuse(/^(timed out|Request deadline)/.test(text) ? "Sign-in took too long" : text);
}

function connected(answer) {
  accounts = answer.accounts.filter(account => account.agentic_allowed);
  if (!accounts.length) throw Error("No account allows Agentic trading");
}

/** The engine has accepted a start, but no status tells of it yet. */
function started() { underway = "started"; judge(known); }

/** STOP or exit, whatever else is going on. Without an answer the phone's own record blocks new orders, and Today says so. */
async function end(operation, words, page) {
  if (busy === "connect" && signIn || operation === "shutdown" && /^(connect|signedIn)$/.test(busy)) busy = "";  // The sign-in may still end; the page does not wait for it.
  const { starting } = device, real = atWork(), answer = ask(operation);  // It goes out before anything is drawn.
  let text, saved;
  stops++;
  underway = "stopping";
  if (page) go(page);
  say("");
  forgetReview();
  judge(known);
  draw();
  try {
    text = words(await answer);
    failed = "";
  } catch {
    try {
      await ask("app_stop_fallback");
      failed = "";
      saved = true;
    } catch (fallback) {
      if ((!real || starting) && /^Nothing was running/.test(fallback.message)) text = "Nothing was running";
      else {
        failed = `${sentence(fallback.message)} Use the Robinhood app now.`;
        judge(known);
        go("today");
        attempt(next);
      }
    }
  }
  underway = "stopped";
  missed = true;
  say(...[text].flat());
  draw();
  await refresh(true);
  if (saved && told.free && !wrong("saved") && !message) { say(...[real ? "Stopped. Check Robinhood." : words({})].flat()); draw(); }
}

function stop() {
  const real = atWork(), virtual = paperOn();
  const ended = end("stop", () => real ? `${told.held ? "Stopped. " : ""}Sent orders can still fill.` : virtual ? "Play money stopped" : "Nothing was running", virtual ? "paper" : "today");
  scrollTo(0, 0);
  return ended;
}

// ---------- Drawing ----------
const PAGES = { today, paper: paperPage, trades: tradesPage, live: livePage, settings: settingsPage };
const SHEETS = { today: { details: todaySheet, resume: resumeSheet, order: orderSheet }, paper: { details: paperSheet, rule: () => ["Rule", ruleSheet("paper")] }, trades: { details: tradesSheet }, live: { details: liveSheet, address: addressSheet, ...drawn(FORMS) }, settings: drawn(SETTINGS) };
/** A name and what draws it, as a sheet. */
function drawn(list) { return Object.fromEntries(Object.entries(list).map(([id, [name, inside]]) => [id, () => [name, inside()]])); }
let shown, lifted, moved, icons = "light";

/** The page and its open sheet, from the address, so that Back closes a sheet. */
function route() {
  const [page, sheet] = location.hash.slice(1).split("/"), known = PAGES[page] ? page : "today";
  return [known, SHEETS[known][sheet] && (known !== "live" || !(sheet in FORMS) || setup && day) ? sheet : ""];
}

/** What cannot be drawn is replaced, and holds nothing else up, least of all STOP. */
function attempt(inside, instead) {
  try { return inside(); } catch (error) { console.error(error); return instead; }
}
const draw = () => { if (told) attempt(render); };

function render() {
  if (`${route()}` !== `${[shown, lifted]}`) document.activeElement.blur();  // A field that is drawn away would call for another drawing inside this one.
  const [page, sheet] = route(), root = document.documentElement, scale = device.font_scale || 1, turned = page !== shown, before = shown;
  shown = page;
  root.dataset.theme = device.dark ?? matchMedia("(prefers-color-scheme:dark)").matches ? "dark" : "light";
  root.style.fontSize = `${(Math.min(innerWidth, innerHeight) < 600 ? 100 : 125) * scale}%`;  // A tablet stands farther away.
  root.classList.toggle("print", page === "paper");
  root.classList.toggle("up", !!sheet);
  const [kind, words] = mark();
  $("strip").className = kind;
  put($("strip"), words);
  const box = $("message"), drawn = box.drawn, few = message?.few;
  put(box, message && h`${few ? h`<details id="message-text"><summary>${few}</summary><p>${sentence(message.text)}</p></details>` : h`<p>${message.text}</p>`}<button class="close" id="do-close" data-do="close" aria-label="Close"></button>`);
  $("stop").setAttribute("aria-label", !atWork() ? paperOn() ? "STOP play money" : "STOP. Nothing is running now" : told.free && busy !== "approve" ? "STOP. The state is not known" : "STOP live trading");
  put($("page"), h`<section data-k="${page}">${attempt(PAGES[page], screen(page === "today" ? { title: told.words, lines: told.lines } : { title: "Cannot be shown" }))}</section>`);
  const [name, inside] = sheet ? attempt(SHEETS[page][sheet], ["Details", h`<p>This cannot be shown.</p>`]) : [];
  put($("sheet"), sheet && h`<section data-k="${page}/${sheet}" role="dialog" aria-label="${name}"><div class="head"><h2 tabindex="-1">${name}</h2><button class="link" id="do-leave" data-do="leave">${page === "live" && sheet in FORMS || page === "paper" && sheet === "rule" ? "Done" : "Close"}</button></div>${inside}</section>`);
  const lift = (turned || sheet !== lifted) && turn(before, sheet);
  if (message && box.drawn !== drawn && box.getBoundingClientRect().top < 0) box.scrollIntoView();
  const wanted = page === "paper" && root.dataset.theme === "light" ? "dark" : "light";
  if (wanted !== icons) ask("app_bars", { icons: icons = wanted }).catch(() => {});
  attempt(() => paint(page, sheet));
  if (lift) attempt(lift);
}

/** Another page or sheet: the focus goes into it, and back to what opened a sheet when that closes. */
function turn(before, sheet) {
  const closed = lifted, other = before !== shown;
  lifted = sheet;
  for (const tab of document.querySelectorAll("nav a,.gear")) tab.hash === `#${shown}` ? tab.setAttribute("aria-current", "page") : tab.removeAttribute("aria-current");
  if (other) reports = {};
  const lift = before !== undefined && attempt(rise);
  if (before !== undefined) {
    if (!busy) fault = undefined;
    scrollTo(0, 0);
    (sheet ? document.querySelector("#sheet h2") : !other && document.querySelector(`#page [href="#${shown}/${closed}"]`) || document.querySelector("#page h1")).focus({ preventScroll: true });
  } else if (told.key === "ready" && !told.troubles.length && status.control_record === "missing") {  // The very first sight, and nothing runs: night, dawn, then the words.
    const { classList } = document.documentElement, end = () => classList.remove("first");
    classList.add("first");
    setTimeout(end, 2400);
    addEventListener("pointerdown", end, { once: true });
  }
  refresh(true);
  return lift;
}

addEventListener("hashchange", () => { moved = true; draw(); });
addEventListener("click", ({ target }) => {
  const pressed = target.closest("button,a");
  if (pressed?.tagName === "A") message?.stays || say("");
  else if (pressed?.id === "stop") stop();
  else if (pressed?.dataset.do && !pressed.hasAttribute("aria-disabled")) DO[pressed.dataset.do](pressed.dataset.extra);
});
addEventListener("keydown", ({ key }) => key === "Escape" && lifted && DO.leave());
addEventListener("input", ({ target }) => {
  const id = target.type === "radio" ? target.name : target.id;
  if (id.startsWith("word-")) typed[id] = target.value; else form[id] = target.type === "checkbox" ? target.checked : target.value;
  if (target.type === "datetime-local") unfinished[target.validity.badInput ? "add" : "delete"](target.id.slice(2));
  if (fault?.id === id) fault = undefined;
  draw();
});
addEventListener("grandedevice", () => refresh(true));
let resized;
addEventListener("resize", () => {
  if (document.activeElement.matches("input")) document.activeElement.scrollIntoView({ block: "nearest" });  // The keyboard has come.
  if (goal.width !== innerWidth) {  // After a turn the label may lie outside, so all is drawn again.
    goal.key = "";
    put($("labels"), "");
  }
  clearTimeout(resized);
  resized = setTimeout(draw, 120);
});
document.addEventListener("visibilitychange", () => refresh());
matchMedia("(prefers-color-scheme:dark)").onchange = draw;
document.fonts.load("1em Office").finally(() => refresh());
setInterval(() => document.hidden || refresh(), 2e3);
