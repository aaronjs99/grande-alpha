// ---------- HTML ----------
const $ = id => document.getElementById(id), find = selector => document.querySelector(selector), root = document.documentElement;

class Html { constructor(text) { this.text = text; } }

const flat = value => Array.isArray(value) ? value.map(flat).join("") : value instanceof Html ? value.text
  : value == null || value === false ? "" : String(value).replace(/[&<>"']/g, c => `&#${c.charCodeAt()};`);

/** Every value in h`...` is escaped unless it comes from h itself; false, null and undefined draw nothing. */
const h = (parts, ...values) => new Html(String.raw({ raw: parts }, ...values.map(flat)));

/** Bring a box up to date without replacing what stays, so that focus, a tap and a screen reader keep their place. */
function put(box, html) {
  const text = flat(html);
  if (box.drawn === text) return;
  const next = document.createElement("template");
  next.innerHTML = text;
  morph(box, next.content);
  box.drawn = text;  // Not before: what failed is drawn again.
}

const keyOf = node => node.dataset?.k || node.id;

function morph(old, next) {
  const kept = new Map([...old.childNodes].filter(keyOf).map(node => [keyOf(node), node]));
  const wanted = new Set([...next.childNodes].map(keyOf));
  let at = old.firstChild;
  const drop = () => {
    const gone = at;
    at = at.nextSibling;
    gone.remove();
  };
  for (const node of [...next.childNodes]) {
    const key = keyOf(node), twin = key ? kept.get(key) : at && !keyOf(at) && at;
    if (!twin || twin.nodeName !== node.nodeName) { old.insertBefore(node, at); continue; }
    while (at && at !== twin && !wanted.has(keyOf(at) || " ")) drop();
    if (at === twin) at = at.nextSibling; else old.insertBefore(twin, at);
    if (twin.attributes) {
      dress(twin, node);
      morph(twin, node);
    } else if (twin.data !== node.data) twin.data = node.data;
  }
  while (at) drop();
}

/** Take over the attributes. What the owner typed or ticked is a property, and an open <details> is his choice. */
function dress(old, next) {
  if (old.nodeName === "CANVAS") return;  // Its size is an attribute, and another size wipes the picture.
  for (const { name } of [...old.attributes]) {
    if (next.hasAttribute(name) || name === "open") continue;
    old.removeAttribute(name);
    if (name === "checked") old.checked = false;
  }
  for (const { name, value } of next.attributes) {
    if (old.getAttribute(name) !== value) old.setAttribute(name, value);
    if (name === "value" && old.value !== value) old.value = value;
    if (name === "checked" || name === "selected") old[name] = true;
  }
}

// ---------- Icons: lines of 1.8 in a square of 24. "f" is filled at the chosen place of the navigation, "s" always. One plain path stands without its tag ----------
const ICONS = {
  mark: '<path d="M1.7 19.7 12 4.3l10.3 15.4Z"/><path d="M12 4.3 7.5 11l2.3-.7 1.7 1.9 2.2-2.6 3.2 2Z"/>',
  home: '<path class="f" d="M4 10.8 12 4l8 6.8V20H4Z"/><path class="n" d="M12 20v-5.5"/>',
  activity: '<path class="f" d="M5.5 3.5h13v17l-2.2-1.5-2.15 1.5L12 19l-2.15 1.5L7.7 19l-2.2 1.5Z"/><path class="n" d="M9 8.5h6M9 12.5h6"/>',
  flask: '<path class="f" d="M10 3.5v6L5.2 17.8a1.8 1.8 0 0 0 1.6 2.7h10.4a1.8 1.8 0 0 0 1.6-2.7L14 9.5v-6Z"/><path d="M8.5 3.5h7"/><path class="n" d="M8 15h8"/>',
  limits: '<path d="M4 7.5h7.5M18 7.5h2M4 16.5h2M12.5 16.5H20"/><circle class="f" cx="15" cy="7.5" r="2.8"/><circle class="f" cx="9" cy="16.5" r="2.8"/>',
  gear: '<path d="M21.2 10.9v2.2l-2.6.8-.6 1.5 1.3 2.4-1.5 1.5-2.4-1.3-1.5.6-.8 2.6h-2.2l-.8-2.6-1.5-.6-2.4 1.3-1.5-1.5L6 15.4l-.6-1.5-2.6-.8v-2.2l2.6-.8.6-1.5-1.3-2.4 1.5-1.5L8.6 6l1.5-.6.8-2.6h2.2l.8 2.6 1.5.6 2.4-1.3 1.5 1.5L18 8.6l.6 1.5Z"/><circle cx="12" cy="12" r="2.8"/>',
  back: "M20 12H4.5M11 5.5 4.5 12l6.5 6.5", go: "m9.5 6 6 6-6 6", check: "m5 12.5 4.5 4.5L19 7.5",
  triangle: "M12 4 2.8 19.8h18.4ZM12 10v4.5M12 17.2v.1", square: '<rect class="s" x="6" y="6" width="12" height="12" rx="1.5"/>',
  question: '<circle cx="12" cy="12" r="9"/><path d="M9.3 9.5a2.75 2.75 0 1 1 4 2.45c-.9.5-1.3 1-1.3 2M12 16.9v.1"/>', info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.6v.1"/>',
  half: '<circle cx="12" cy="12" r="8.5"/><path class="s" d="M12 3.5a8.5 8.5 0 0 1 0 17Z"/>', clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5.3l3.5 2"/>',
  moon: "M19.8 14.3A8.2 8.2 0 1 1 9.7 4.2a6.4 6.4 0 0 0 10.1 10.1Z",
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 3.2v1.6M12 19.2v1.6M3.2 12h1.6M19.2 12h1.6M5.8 5.8l1.1 1.1M17.1 17.1l1.1 1.1M18.2 5.8l-1.1 1.1M6.9 17.1l-1.1 1.1"/>',
  up: "m4 17.5 6-6.5 3.5 3.5L20 7M14.5 7H20v5.5", down: "m4 6.5 6 6.5 3.5-3.5L20 17M14.5 17H20v-5.5",
  buy: "M12 4v11M7 10.5l5 5 5-5M5 20h14", sell: "M12 15.5V4.5M7 9l5-5 5 5M5 20h14",
  battery: '<rect x="7" y="5.5" width="10" height="15" rx="2"/><path d="M10 3.2h4M10 13.5l1.5 1.5 2.8-3"/>', bell: "M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 1.5h-15ZM10 20.5h4",
  not: '<circle cx="12" cy="12" r="8.5"/><path d="m6 6 12 12"/>', person: '<circle cx="12" cy="8" r="3.8"/><path d="M4.5 20a7.5 7.5 0 0 1 15 0"/>', power: "M12 3.5V12M7 6.2a8 8 0 1 0 10 0", out: "M10 4H5v16h5M10 12h10M15.5 7.5 20 12l-4.5 4.5",
};
const icon = name => name === "ring" ? h`<i class="ring"></i>` : h`<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">${new Html(ICONS[name].replace(/^m.*/i, '<path d="$&"/>'))}</svg>`;

// ---------- Components: each once. FRAME.md shows every call ----------
/** A button that runs DO[action](extra), at most one of the kind "filled" on a page. While something else runs it only looks disabled, so that it
    keeps the focus. `need`: what is missing yet and the field for it; a tap says so there. The ring shows what is under way, but a link that is there
    waits for the PC and not for the phone. */
const button = (action, text, kind = "text", { off, extra, need } = {}) =>
  h`<button class="btn ${kind}" id="do-${action}${extra && "-" + extra}" data-do="${action}" data-extra="${extra}" ${need && h`data-need="${need[0]}" data-at="${need[1]}"`} ${(off || need || waits(action)) && h`aria-disabled="true"`}>${busy === action && !(action === "connect" && signIn) && icon("ring")}${text}</button>`;
const link = (to, text, kind = "text") => h`<a class="btn ${kind}" href="#${to}">${text}</a>`;
const acts = (...buttons) => h`<div class="acts">${buttons}</div>`;

const titled = (title, small) => h`<span class="mid"><b>${title}</b>${small && h`<small>${small}</small>`}</span>`;
/** One thing of a list. `to` opens a page, which shows an arrow, or a sheet. `icon` is a name or, in setup, a number; `look` colours its circle:
    "held", "next", "later", "done" or "wrong". `small`, `value` and `below` may be parts from h. `spoken` replaces what a screen reader would put together. */
const row = ({ to, icon: sign, look, badge, title, small, value, below, spoken }) => {
  const inside = h`${sign && h`<span class="dot ${look}">${typeof sign === "number" ? sign : icon(sign)}${badge && icon(badge)}</span>`}${titled(title, small)}
    ${(value || below) && h`<span class="end">${value && h`<b>${value}</b>`}${below && h`<small>${below}</small>`}</span>`}${PAGES[to] && icon("go")}`;
  const kind = (small || below) && "high";
  return to ? h`<a class="row ${kind}" href="#${to}" ${spoken && h`aria-label="${spoken}"`}>${inside}</a>` : h`<div class="row ${kind}" ${spoken && h`role="img" aria-label="${spoken}"`}>${inside}</div>`;
};
/** The heading of a group of rows, with what leads to all of them. */
const group = (title, act) => h`<div class="group"><h2>${title}</h2>${act}</div>`;
/** Short lines, the name left and the value right. With a third value from 0 to 1 a bar shows how much is used. A line without a value is left out.
    `look` "two": two columns, the name above its value. */
const facts = (list, look) => h`<dl class="facts ${look}">${list.filter(line => line && line[1]).map(([name, value, part]) => h`<div ${part != null && h`class="meter" style="--part:${Math.min(1, part)}"`}><dt>${name}</dt><dd>${value}</dd></div>`)}</dl>`;
/** A gain or a loss: a sign and an arrow, not only a colour. */
const change = value => h`<span class="${value < 0 ? "minus" : value > 0 && "plus"}">${value ? h`<svg class="way" viewBox="0 0 11 10" aria-hidden="true"><path d="${value > 0 ? "M5.5 0 11 10H0Z" : "M0 0h11L5.5 10Z"}"/></svg>` : ""}${usd(value, true)}</span>`;
/** Trouble: what is wrong, one sentence, the one button that helps, and what else is wrong in one small line each. */
const card = ({ title, text, act, details, also = [] }) => h`<div class="card" role="alert" data-k="card ${title}">${icon("triangle")}<div><h2>${title}</h2>${text && h`<p>${text}</p>`}
  ${also.map(line => h`<small>${icon("triangle")}${line}</small>`)}${(act || details) && acts(act, details && link(details, "Details"))}</div></div>`;
/** One sentence that belongs to a button or a field; `whole` is the full text behind it. */
const note = (text, whole, sign = "info", role) => h`<div class="note" ${role && h`role="${role}"`}>${icon(sign)}${whole ? h`<details id="note-whole"><summary>${text}</summary><p>${whole}</p></details>` : h`<p>${text}</p>`}</div>`;
/** What must be read before a word is typed, in a frame; the first line is the strongest. */
const risks = (...lines) => h`<div class="risks">${lines.filter(Boolean).map(line => h`<p>${line}</p>`)}</div>`;
/** A text button that opens what lies below it. */
const more = (id, title, inside) => h`<details class="more" id="${id}"><summary>${title}${icon("go")}</summary><div>${inside}</div></details>`;
/** While something is read for the first time. */
const LOADING = h`<p class="late">${icon("ring")} Reading</p>`;
/** Two columns from 700 wide on, else one below the other. A page with `beside` or `aside` has them already. */
const cols = (left, right) => h`<div class="cols"><div>${left}</div><div>${right}</div></div>`;
const table = (heads, rows) => h`<table><thead><tr>${heads.map(name => h`<th scope="col">${name}</th>`)}</tr></thead>
  <tbody>${rows.map(([first, ...cells]) => h`<tr><th scope="row">${first}</th>${cells.map(cell => h`<td>${cell}</td>`)}</tr>`)}</tbody></table>`;

// ---------- What each place adds: its pages, sheets, dialogs, actions and what it reads. FRAME.md says how ----------
const PAGES = {}, SHEETS = {}, DIALOGS = {}, DO = {}, READS = {};

// ---------- Numbers, words and times ----------
const usd = (value, signed) => {
  const cents = Math.round(value * 100) / 100, sign = cents < 0 ? "−" : signed && cents > 0 ? "+" : "";
  return `${sign}$${Math.abs(cents).toLocaleString("en-US", { minimumFractionDigits: 2 })}`;
};
/** For a screen reader: "20 dollars 41", "41 cents". */
const spelled = value => {
  const cents = Math.round(Math.abs(value) * 100), dollars = Math.floor(cents / 100), rest = cents % 100;
  return dollars ? `${count(dollars, "dollar")}${rest ? ` ${rest}` : ""}` : count(rest, "cent");
};
const cap = value => usd(value).replace(".00", "");
const shares = value => Number(value).toLocaleString("en-US", { maximumFractionDigits: value < .01 ? 6 : 4 });
const shareCount = value => `${shares(value)} share${Number(value) === 1 ? "" : "s"}`;
const count = (n, noun) => `${n.toLocaleString("en-US")} ${noun}${n === 1 ? "" : "s"}`;
const capital = text => text[0].toUpperCase() + text.slice(1);
/** A worker's text as a sentence. */
const sentence = text => text && capital(text).replace(/[^.!?]$/, "$&.");

const MINUTE = 6e4, NEW_YORK = "America/New_York";
const ms = iso => iso ? Date.parse(iso) : null;
const formats = {};
/** A moment, as a number or as Python writes it. */
const stamp = (at, zone, parts) => {
  const kept = `${zone}${JSON.stringify(parts)}`;
  return (formats[kept] = formats[kept] || new Intl.DateTimeFormat("en-US", { timeZone: zone, ...parts })).format(new Date(at));
};
/** Without a zone, the phone's own time. */
const clock = (at, zone) => stamp(at, zone, { hour: "numeric", minute: "2-digit" }).replace(" ", "\xa0");  // The time stays in one line.
const yearOf = (at, zone) => stamp(at, zone, { year: "numeric" });
/** Without a zone, the phone's own date. With its year when that is not this one. */
const date = (at, zone, parts) => stamp(at, zone, { weekday: "short", month: "short", day: "numeric", year: yearOf(at, zone) === yearOf(now(), zone) ? undefined : "numeric", ...parts });
const elsewhere = at => clock(at) !== clock(at, NEW_YORK);
/** The phone's own time, and New York's when it differs: "6:30 AM, 9:30 AM New York". */
const time = at => `${clock(at)}${elsewhere(at) ? `, ${clock(at, NEW_YORK)} New York` : ""}`;
const when = at => {
  const [here, there] = [date(at), date(at, NEW_YORK)];
  return there === here ? `${here}, ${time(at)}` : `${here}, ${clock(at)}, ${there}, ${clock(at, NEW_YORK)} New York`;
};
