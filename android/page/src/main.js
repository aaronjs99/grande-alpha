// ---------- Actions ----------
/** One thing at a time, but STOP, exit and the way back never wait. A sign-in waits for a PC and holds nothing up; another one can begin as soon as its link is there. */
const waits = action => busy && !/^(stop|shutdown|leave)$/.test(action) && (busy !== "connect" || action === "connect" && !signIn);
let stops = 0, turns = 0;
const go = to => { location.hash = to; };
/** Another view of the same page: it begins at its title. */
const next = () => { draw(); $("view").scrollTop = 0; find("#page h1").focus({ preventScroll: true }); };

/** Only one at a time, except STOP and exit, which never wait. The job may return a sentence for the owner. */
async function run(name, job, failing = refuse) {
  if (waits(name)) return;
  busy = name;
  const turn = ++turns, current = () => turn === turns && busy === name;
  fault = refused = undefined;
  say("");
  try {
    const text = await job();
    if (text) say(text);
  } catch (error) { if (current()) failing(error.message); } finally { if (current()) busy = ""; }
  draw();
  await refresh(true);
}

Object.assign(DO, {
  battery: () => run("battery", async () => { await ask("app_battery_settings"); }),
  notifications: () => run("notifications", async () => { await ask("app_notification_settings"); }),
  clearPause: () => run("clearPause", async () => (await ask("recovery_ack")).recovery_pause_cleared ? "Pause cleared. Today's loss still counts." : "There was no pause."),
  /** Close the dialog or the sheet, or go up from a page. */
  leave() {
    const [address, box] = here(), place = placeOf(shown);
    const above = box ? address : lifted ? shown : PLACES[place] && place !== shown ? place : "home";
    if (!moved) return location.replace(`#${above}`);
    const nowhere = setTimeout(() => location.replace(`#${above}`), 300);  // There was nothing to go back to.
    addEventListener("hashchange", () => clearTimeout(nowhere), { once: true });
    history.back();
  },
  stop() {
    const real = atWork(), virtual = paperOn() || busy === "paperStart";
    return end("stop", () => real ? "Stopped. Sent orders can still fill." : virtual ? "Play money stopped" : "Nothing was running");
  },
  shutdown: () => end("shutdown", ({ broker_verified, open_order_ids, positions, warning }) => !broker_verified ? warning ? "Closed. Check Robinhood." : "Closed"
    : open_order_ids.length ? "Closed. An order is still open." : positions.length ? "Closed. Something is still held." : "Closed. Nothing is held."),
});

/** The engine has accepted a start, but no status tells of it yet. */
function started() { underway = "started"; judge(known); }

/** STOP or exit, whatever else is going on. Without an answer the phone's own record blocks new orders, and the bar says so. */
async function end(operation, words) {
  if (busy === "connect" && signIn || operation === "shutdown" && /^(connect|signedIn)$/.test(busy)) busy = "";  // The sign-in may still end; the page does not wait for it.
  const { starting } = device, real = atWork(), answer = ask(operation);  // It goes out before anything is drawn.
  if (operation === "shutdown") links++;  // That a sign-in ends with it needs no words.
  let text, saved;
  stops++;
  underway = "stopping";
  fault = refused = undefined;
  forgetReview();
  judge(known);
  say("");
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
      else failed = `${sentence(fallback.message)} Use the Robinhood app now.`;
    }
  }
  underway = "stopped";
  missed = true;
  judge(known);
  say(text || "");
  await refresh(true);
  if (saved && told.free && !wrong("saved")) say(real ? "Stopped. Check Robinhood." : words({}));
}

// ---------- Where the owner is: page, open sheet and dialog, all from the address, so that Back closes them ----------
/** The four places, with the icon and the word of the navigation. */
const PLACES = { home: ["home", "Home"], activity: ["activity", "Activity"], practice: ["flask", "Practice"], limits: ["limits", "Limits"] };
/** Addresses of versions before 0.31. */
const OLD = [[/^today\/details/, "home/session"], [/^today\/order/, "home/resolve"], [/^today/, "home"], [/^trades.*/, "activity/results"], [/^paper/, "practice"],
  [/^live\/details/, "limits/terms"], [/^live\/more/, "limits/fine"], [/^live\/address/, "limits/connect"], [/^live/, "limits"]];

const placeOf = address => address.split("/")[0];
/** "limits/terms?withdraw" is the dialog "withdraw" over the page "limits/terms". */
const here = () => location.hash.slice(1).split("?");
let shown, lifted, boxed, moved, icons = "light";

/** The page and the sheet over it: [page, sheet, what follows the name of the sheet]. A sheet lies over the page of its place that is shown. */
function route() {
  const [address] = here(), parts = address.split("/"), place = parts[0], sheet = parts.slice(0, 2).join("/");
  if (PAGES[address]) return [address, ""];
  if (SHEETS[sheet]) return [shown && placeOf(shown) === place ? shown : place, address, sheet, ...parts.slice(2)];
  return [PAGES[place] ? place : "home", ""];
}

/** Old addresses are led to the new ones. */
function forward() {
  const [address] = here(), old = OLD.find(([pattern]) => pattern.test(address));
  if (old) location.replace(`#${address.replace(...old)}`);
}

// ---------- Drawing ----------
/** What cannot be drawn is replaced, and holds nothing else up, least of all STOP. */
function attempt(inside, instead) {
  try { return inside(); } catch (error) { console.error(error); return instead; }
}
const draw = () => { if (told) attempt(render); };
const wide = () => innerWidth >= 700;
/** The field that has the focus. */
const focused = () => document.activeElement.closest("input,select");

/** The frame around what a page returns: its top bar, tabs or step, and its one large button at the foot. `side` is the list that stands beside a step
    in a wide window. `loose`: the button is about a risk that the page names, so it stands after the text and never over it. A `body` that is a
    function gets the foot where the window has room for columns, and puts it into one of them. */
function frame(page, { title, sky, tabs, step, body, side, foot, loose }) {
  const sub = !PLACES[page] && !tabs, stray = refused?.page === page && noted(refused.action);  // Its button is in the foot, or not here at all.
  const end = foot && h`<div class="foot ${loose && "loose"}">${stray}${foot}</div>`, inside = typeof body === "function", main = h`${!foot && stray}${inside ? body(roomy() && end) : body}`;
  return h`<section data-k="${page}" class="${sky && "sky"}">
    <header class="top ${sub && "sub"}">${sub ? h`<button class="btn gear" id="do-leave" data-do="leave" aria-label="Back">${icon("back")}</button>`
      : sky && icon("mark")}
      <h1 tabindex="-1">${title}</h1>${!sub && h`<a class="btn gear" href="#settings" aria-label="Settings">${icon("gear")}</a>`}</header>
    ${tabs && h`<div class="tabs">${tabs.map(([to, text]) => h`<a href="#${to}" ${to === page && h`aria-current="page"`}>${text}</a>`)}</div>`}
    ${step && h`<p class="step" style="--part:${step[0] / step[1]}">Step ${step[0]} of ${step[1]}</p>`}
    <div class="body">${side ? cols(side, h`${main}${end}`) : main}</div>${!side && !(inside && roomy()) && end}</section>`;
}
/** A sheet or a dialog: a box with a title, which gets the focus. */
const box = (key, role, title, modal, before, inside) => h`<section data-k="${key}" role="${role}" ${modal && h`aria-modal="true"`} aria-label="${title}">${before}<div><h2 tabindex="-1">${title}</h2>${inside}</div></section>`;
const page = name => {
  const what = PAGES[name](), side = what.beside && wide() && PAGES[what.beside]().body;
  return { ...what, html: frame(name, { ...what, side }) };
};

function render() {
  const [place, sheet, name, ...rest] = route(), asked = here()[1] || "", before = [shown, lifted, boxed], scale = device.font_scale || 1, at = document.activeElement, around = at.closest("#dialog,#sheet,#page");
  if (place !== shown || sheet !== lifted) focused()?.blur();  // A field that is drawn away would call for another drawing inside this one.
  if (place !== shown) forgetLook();  // After that field: what was typed there still belongs to the page.
  shown = place;
  root.classList.toggle("on", attempt(session, true));  // First, so that nothing below can keep STOP away.
  if (refused) refused = { ...refused, placed: false, page: refused.page || shown };
  root.style.fontSize = `${(Math.min(innerWidth, screenHeight()) < 600 ? 100 : 125) * scale}%`;  // A tablet stands farther away.
  const open = sheet && attempt(() => SHEETS[name](...rest), { title: "Cannot be shown" });  // Before the page, so that a note stands at the button on top.
  const what = attempt(() => page(shown)) || { html: frame(shown, { title: "Cannot be shown", body: h`<p>${told.words}</p>` }) }, beside = what.aside && wide();
  const dialog = asked && attempt(DIALOGS[asked]), modal = open && !beside || dialog;
  put($("page"), what.html);
  put($("sheet"), open && box(sheet, "dialog", open.title, !beside, h`<i class="grip"></i>`, h`${open.body}<div class="acts stay">${button("leave", "Close", "text", { extra: "sheet" })}</div>`));
  put($("dialog"), dialog && box(asked, "alertdialog", dialog.title, true, "", h`${dialog.text && h`<p>${dialog.text}</p>`}${acts(button("leave", dialog.safe, "text", { extra: "dialog" }), dialog.act)}`));
  put($("snack"), snack && h`<p>${snack}</p>`);
  put($("nav"), [...Object.entries(PLACES), ["settings", ["gear", "Settings"]]].map(([to, [sign, text]]) => h`<a href="#${to}" class="${to === "settings" && "rail"}" ${to === placeOf(shown) && h`aria-current="page"`}><i>${icon(sign)}</i>${text}</a>`));
  const keys = keyboard(), classes = { sub: keys || !PLACES[shown] && !what.tabs, keys, paper: placeOf(shown) === "practice", up: open, asks: dialog, aside: open && beside, big: scale >= 1.5 };
  for (const name in classes) root.classList.toggle(name, !!classes[name]);
  for (const [id, hidden] of [["view", modal], ["nav", modal], ["sheet", dialog]]) $(id).setAttribute("aria-hidden", !!hidden);
  const wanted = classes.paper ? "dark" : "light";
  if (wanted !== icons) ask("app_bars", { icons: icons = wanted }).catch(() => {});
  if (`${before}` !== `${[shown, sheet, asked]}`) turn(before, sheet, asked);
  else if (!at.isConnected) around?.querySelector("h1,h2")?.focus({ preventScroll: true });  // The button that was pressed is no longer there.
  if (what.paint) attempt(what.paint);
}

/** The words of the bar beside STOP, which itself is never drawn again. */
function session() {
  const now = bar();
  if (!now) return false;
  const { icon: sign, line1, line2, play, away } = now, box = $("session"), stop = $("stop"), night = sign === "moon" ? " at night" : "";
  box.className = play ? "paper" : "night";
  put($("words"), h`<button id="do-session" data-do="session" aria-label="${line1}${night}. ${line2 && `${line2}. `}Open details">${icon(sign)}<span><b>${line1}</b>${line2 && h`<small>${line2}</small>`}</span></button>`);
  if ($("spoken").textContent !== line1) $("spoken").textContent = line1;  // Only what matters: the time of the last check changes every minute.
  stop.hidden = sign === "square" || !!away;  // Stopped, which is said for ten seconds, or left alone: there is nothing to stop.
  stop.className = line1 === "Stopping" ? "busy" : "";
  stop.setAttribute("aria-label", play ? "STOP play money" : sign === "question" ? "STOP. The state is not known" : "STOP live trading");
  return true;
}
/** The details of what runs lie over Home, those of play money are its place, and of what nobody looks after Home itself tells. */
DO.session = () => {
  if (bar().play || bar().away) return go(bar().play ? "practice" : "home");
  if (shown !== "home") go("home");
  go("home/session");
};

const from = {};  // Where each page, sheet or dialog was opened.
/** Another page, sheet or dialog: the focus goes into it, and back to what opened it when it closes. */
function turn([page, sheet, box], newSheet, newBox) {
  [lifted, boxed] = [newSheet, newBox];
  if (page === undefined) return void refresh(true);
  const entered = page !== shown, closed = box ? `${here()[0]}?${box}` : sheet || page, opened = newBox ? here().join("?") : newSheet || shown, back = from[closed] === opened;
  root.classList.toggle("moved", entered);
  if (sheet !== newSheet) root.classList.remove("tall");
  if (entered) {
    reports = {};
    $("view").scrollTop = 0;
    if (!busy) fault = refused = undefined;
  }
  if (!back) from[opened] = closed;
  const opener = back && find(`#page :not(.tabs)>[href="#${closed}"],#sheet [href="#${closed}"]`), target = newBox ? find("#dialog h2") : newSheet ? find("#sheet h2") : opener || find("#page h1");
  target?.focus({ preventScroll: target !== opener });
  refresh(true);
}

// ---------- The window ----------
const tallest = {};
/** The height without the keyboard: the largest one so far at this width. */
const screenHeight = () => tallest[innerWidth] = Math.max(tallest[innerWidth] || 0, innerHeight);
/** The keyboard takes at least a quarter of the window, and only while a field has the focus. */
const keyboard = () => focused()?.matches(":not([type=radio]):not([type=checkbox]):not([type=range])") && innerHeight < screenHeight() * .75;

addEventListener("hashchange", () => { moved = true; forward(); draw(); });
/** The number of a slider that is being typed. */
const typing = () => /^exact-/.test(document.activeElement.id) && document.activeElement;
// It is taken once the button is released: before that, another line in the page would move the button away from the finger.
addEventListener("mousedown", event => typing() && event.target.closest("button,a") && event.preventDefault());
addEventListener("click", event => {
  const pressed = event.target.closest("button,a,input,[data-do]");
  if (!pressed) return;
  if (pressed.id === "stop") return void DO.stop();
  if (typing() && typing() !== pressed) typing().blur();  // What was typed counts first.
  const { need, at, do: action, extra } = pressed.dataset;
  if (need) refuse(need, at);
  else if (pressed.getAttribute("aria-disabled")) event.preventDefault();
  else if (action) {
    if (action !== "leave" && pressed.closest("#dialog")) DO.leave();  // The answer closes the question.
    DO[action](extra);
  }
});
addEventListener("keydown", ({ key }) => key === "Escape" && (lifted || boxed) && DO.leave());
addEventListener("input", ({ target: { type, name, id, value, checked, validity } }) => {
  if (type === "range") return;
  if (type === "radio") { if (DO[name]) return DO[name](value); form[name] = value; }
  else if (/^(word|exact)-/.test(id)) typed[id] = value;
  else form[id] = type === "checkbox" ? checked : value;
  unfinished[validity.badInput ? "add" : "delete"](id);
  if (fault?.id === (name || id)) fault = undefined;
  draw();
});
/** While a sheet or a dialog lies over the page, the focus stays in it or on the bar. A number beside a slider is typed anew. */
addEventListener("focusin", ({ target }) => {
  if (/^exact-/.test(target.id)) target.select();
  const box = boxed ? $("dialog") : lifted && $("view").getAttribute("aria-hidden") === "true" && $("sheet");
  if (box && !box.contains(target) && !$("session").contains(target)) box.querySelector("h2")?.focus();
});
addEventListener("focusout", () => setTimeout(draw));
$("view").addEventListener("scroll", ({ target }) => root.classList.toggle("over", target.scrollTop > 4), { passive: true });

/** The sheet follows the finger on its grip: far enough down it closes, upwards it grows. */
let grip;
const grow = () => root.classList.add("tall");
$("sheet").addEventListener("scroll", ({ target }) => target.scrollTop > 8 && grow(), true);
addEventListener("pointerdown", ({ target, clientY }) => { if (target.className === "grip") grip = { sheet: target.parentNode, from: clientY, by: 0 }; });
addEventListener("pointermove", ({ clientY }) => {
  if (!grip) return;
  grip.by = clientY - grip.from;
  grip.sheet.style.transform = `translateY(${Math.max(0, grip.by)}px)`;
});
for (const name of ["pointerup", "pointercancel"]) addEventListener(name, () => {
  if (!grip) return;
  const { sheet, by } = grip;
  grip = undefined;
  if (by > 72) return DO.leave();
  sheet.style.transform = "";
  if (by < -24) grow();
});

addEventListener("grandedevice", () => refresh(true));
let resized;
addEventListener("resize", () => {
  draw();
  focused()?.closest('[data-k^="field "],.slide')?.scrollIntoView({ block: "nearest" });  // The keyboard has come.
  clearTimeout(resized);
  resized = setTimeout(draw, 120);
});
document.addEventListener("visibilitychange", () => refresh());
forward();
document.fonts.load("1em Office").finally(() => refresh());
setInterval(() => document.hidden || refresh(), 2e3);
