// ---------- The picture: what the page knows, as a view for Scene ----------
/** A moment on the scale of the day: 0 is the opening, 1 the close. */
const part = at => (at - ms(day.opens_at)) / (ms(day.closes_at) - ms(day.opens_at));
const EMPTY = { light: "none", at: null, seen: [], held: [], curve: [], start: null };

/** The real day. Its light says whether something is held and whether anybody watches. */
function dayView() {
  const view = { kind: "live", ...EMPTY, light: told.light }, on = ends => ends.map(at => part(ms(at)));
  if (!day?.opens_at) return view;
  view.at = part(ms(day.now));
  if (paperOn()) return view;
  const length = (ms(day.closes_at) - ms(day.opens_at)) / 1e3;
  return { ...view, seen: day.seen.map(on), held: day.spans.map(on), curve: (day.prices || []).map(([seconds, price]) => [seconds / length, price]) };
}

/** The same hour on the pages that have no word for the mountain. */
const hour = () => ({ ...dayView(), curve: [] });

/** Virtual money. The demo has an end; real quotes have none, so their picture keeps some room. */
function paperView() {
  const run = paperRun(), points = run?.equity_history || [];
  if (!run) return { kind: "print", ...EMPTY, at: 0 };
  if (points.length < 2) return { kind: "print", ...EMPTY, at: paperOn() ? 0 : 1 };
  const length = run.source === "demo" ? demoMinutes(run) : Math.max(30, paperMinutes(run) / .8);
  const curve = points.map(point => [paperMinutes(run, point) / length, +point.equity]), at = curve[curve.length - 1][0];
  return { kind: "print", ...EMPTY, at, seen: [[0, at]], curve, start: +run.initial_cash };
}

/** The approval as a banknote: gold from now to its end. */
function noteView(ends) {
  const now = day.opens_at ? Math.min(1, Math.max(0, part(ms(day.now)))) : 0;
  return { kind: "note", at: now, until: ends === undefined ? now : ends ? day.opens_at ? part(ends) : 2 : null };
}

const night = () => ({ kind: "live", ...EMPTY, at: -.35 });
const VIEWS = {
  today: dayView,
  settings: night,
  paper: paperView,
  trades: () => ({ kind: "lake", months: (results()?.groups || []).map(group => [group.realized_pnl, group.qqq_pnl ?? null]) }),
  live() {
    if (stuck() || !day) return hour();
    if (live()) return noteView(ms(day.approval?.expires_at));
    if (!setup || step() === 1) return night();
    if (step() === 2) return noteView(amounts() || entry("expires_at") ? entry("expires_at") && Date.parse(entry("expires_at")) : undefined);
    return noteView(ms(review ? review.expires_at : setup.document.scope.expires_at));
  },
};

// ---------- Painting: at most once a minute, unless something happens. Between that, nothing is drawn ----------
const GLIDE = .9, RING = 1.8, less = matchMedia("(prefers-reduced-motion:reduce)");
let goal = {}, moving, rising;

/** Whether more lies above or below the window. */
function edges() {
  const { classList } = document.documentElement;
  classList.toggle("over", scrollY > 4);
  classList.toggle("below", scrollY + innerHeight < document.body.offsetHeight - 4);
}
addEventListener("scroll", edges, { passive: true });
addEventListener("toggle", edges, true);

/** Another picture lies over the old one, which fades, and the words come from a little below. STOP and the tabs stay as they are. */
function rise() {
  const sky = $("sky"), old = sky.cloneNode();
  rising?.cancel();
  if (less.matches || !sky.width) return;
  old.getContext("2d").drawImage(sky, 0, 0);
  old.removeAttribute("id");
  old.style.animation = "none";
  sky.after(old);
  put($("labels"), "");
  old.animate({ opacity: [1, 0] }, { duration: 300, easing: "ease-out", fill: "forwards" }).onfinish = () => old.remove();
  return () => {
    rising = document.querySelector("#sheet section,main section").animate({ opacity: [0, 1], translate: ["0 24px", "0 0"] }, { duration: 240, easing: "ease-out" });
    rising.onfinish = draw;
  };
}

/** The picture lies between the words and the controls, or beside them on a phone that lies on its side; so it is measured after them. */
function paint(page, sheet) {
  if (rising?.playState === "running") return;  // It measures where things stand, not where they pass.
  edges();
  if (goal.view && document.activeElement?.matches("input:not([type=checkbox])") && goal.page === page && goal.sheet === sheet && goal.width === innerWidth) return;  // The keyboard is only a guest.
  const root = document.documentElement, canvas = $("sky"), edge = (selector, side) => document.querySelector(selector).getBoundingClientRect()[side] + scrollY;
  root.style.setProperty("--high", innerHeight ? `${innerHeight}px` : "");  // Without a height yet, as behind a locked screen, the style asks the window.
  edges();
  const beside = canvas.offsetLeft > 0, width = canvas.offsetWidth, height = sheet || beside ? innerHeight : Math.max(innerHeight, document.body.offsetHeight), head = $("top").offsetHeight;
  canvas.style.height = `${height}px`;
  const view = { ...VIEWS[page](), wide: width > height * 1.1, dark: root.dataset.theme === "dark", ...page === "paper" && { head },
    top: sheet || beside ? head : edge("#page .say", "bottom") + 8, land: beside ? $("stop").parentNode.getBoundingClientRect().top : sheet ? edge("#sheet section", "top") : edge("#page .foot", "top") };
  // Times count by the minute, and the newest price only with them.
  const key = JSON.stringify([page, sheet, width, height, { ...view, curve: view.curve?.slice(0, -1) }], (name, value) => typeof value === "number" && Math.abs(value) < 9 ? Math.round(value * 390) : value);
  const now = performance.now(), check = live() && status.last_cycle?.at, rings = goal.check && check && check !== goal.check && now - goal.rung > 2e4;
  if (key === goal.key && !rings) return;
  const near = goal.page === page && Math.abs(view.at - goal.at) < .012;  // Farther away, the light does not glide.
  goal = { key, page, sheet, check, rings, view: key === goal.key ? goal.view : view, width: innerWidth, from: near ? goal.at : view.at, rung: rings ? now : goal.rung ?? now, begun: now };
  label(view, width, height);
  if (!moving) move();
}

/** The light glides to its new place, and one soft ring tells of a check. A picture that fails leaves none, never the one from before. */
function move() {
  moving = 0;
  const { view, from, begun, rings } = goal, passed = less.matches || document.hidden ? Infinity : (performance.now() - begun) / 1e3, part = Math.min(1, passed / GLIDE);
  goal.at = view.at == null ? null : from + (view.at - from) * part * part * (3 - 2 * part);
  const ringing = rings && passed < RING;
  try { Scene.draw($("sky"), { ...view, at: goal.at, pulse: ringing ? passed : null }); } catch (error) {
    $("sky").width = 0;
    return console.error(error);
  }
  moving = (ringing || part < 1 && from !== view.at) && setTimeout(() => requestAnimationFrame(move), 25);
}

/** The amount at which the dotted line of the print stands. */
function label(view, width, height) {
  const [x, y] = Scene.place(view, width, height).start;
  put($("labels"), !goal.sheet && view.start != null && y > view.top && h`<span style="left:${Math.round($("sky").offsetLeft + x + 14)}px;top:${Math.round(y + 7)}px">${cap(view.start)}</span>`);
}
