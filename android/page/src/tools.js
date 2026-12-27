// ---------- HTML ----------
const $ = id => document.getElementById(id);

class Html { constructor(text) { this.text = text; } }

const flat = value => Array.isArray(value) ? value.map(flat).join("") : value instanceof Html ? value.text
  : value == null || value === false ? "" : String(value).replace(/[&<>"']/g, c => `&#${c.charCodeAt()};`);

/** Every value in h`...` is escaped unless it comes from h itself; false, null and undefined draw nothing. */
const h = (parts, ...values) => new Html(String.raw({ raw: parts }, ...values.map(flat)));

/** Bring a box up to date without replacing what stays, so that focus, a tap and a screen reader keep their place. */
function put(box, html) {
  const text = flat(html);
  if (box.drawn === text) return;
  box.drawn = text;
  const next = document.createElement("template");
  next.innerHTML = text;
  morph(box, next.content);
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

/** A button that runs DO[action](extra). While something else runs it only looks disabled, so that it keeps the focus. */
const button = (action, text, { kind, off, extra } = {}) =>
  h`<button class="btn ${kind}" id="do-${action}${extra && "-" + extra}" data-do="${action}" data-extra="${extra}" ${off && "disabled"} ${busy && !NEVER_WAITS.has(action) && h`aria-disabled="true"`}>${text}</button>`;
const link = (page, text, kind) => h`<a class="btn ${kind}" href="#${page}">${text}</a>`;
const row = (...buttons) => h`<div class="btns">${buttons}</div>`;
const more = (id, title, inside) => h`<details id="${id}"><summary>${title}</summary><div>${inside}</div></details>`;
const table = (heads, rows) => h`<table><thead><tr>${heads.map(name => h`<th scope="col">${name}</th>`)}</tr></thead>
  <tbody>${rows.map(([first, ...cells]) => h`<tr><th scope="row">${first}</th>${cells.map(cell => h`<td>${cell}</td>`)}</tr>`)}</tbody></table>`;
const terms = list => h`<dl>${list.map(([name, value]) => h`<div><dt>${name}</dt><dd>${value}</dd></div>`)}</dl>`;

// ---------- Numbers, words and times ----------
const usd = (value, signed) => {
  const cents = Math.round(value * 100) / 100, sign = cents < 0 ? "−" : signed && cents > 0 ? "+" : "";
  return `${sign}$${Math.abs(cents).toLocaleString("en-US", { minimumFractionDigits: 2 })}`;
};
const cap = value => usd(value).replace(".00", "");
const shares = value => String(+Number(value).toFixed(value < .01 ? 6 : 4));
const count = (n, noun) => `${n.toLocaleString("en-US")}\u00a0${noun}${n === 1 ? "" : "s"}`;
const capital = text => text[0].toUpperCase() + text.slice(1);
/** A worker's text as a sentence. */
const sentence = text => text && capital(text).replace(/[^.!?]$/, "$&.");

const MINUTE = 6e4, NEW_YORK = "America/New_York";
const ms = iso => iso ? Date.parse(iso) : null;
const formats = {};
const stamp = (at, zone, parts) => (formats[`${zone}${JSON.stringify(parts)}`] ||= new Intl.DateTimeFormat("en-US", { timeZone: zone, ...parts })).format(at);
/** Without a zone, the phone's own time. */
const clock = (at, zone) => stamp(at, zone, { hour: "numeric", minute: "2-digit" });
const short = at => clock(at, NEW_YORK).replace(/\s[AP]M/, "");
const date = (at, zone = NEW_YORK, parts) => stamp(at, zone, { weekday: "short", month: "short", day: "numeric", ...parts });
const elsewhere = at => clock(at) !== clock(at, NEW_YORK);
/** New York time, and the phone's own when it differs. */
const time = at => elsewhere(at) ? `${clock(at, NEW_YORK)} New York, ${clock(at)} here` : clock(at);
const when = at => {
  const [there, here] = [date(at), date(at, undefined)];
  return elsewhere(at) ? `${there}, ${clock(at, NEW_YORK)} New York, ${there === here ? "" : `${here}, `}${clock(at)} here` : `${there}, ${clock(at)}`;
};
const span = time => {
  const minutes = Math.round(time / MINUTE);
  if (minutes < 60) return count(minutes, "minute");
  if (minutes < 2880) return `${minutes / 60 | 0}\u00a0h${minutes % 60 ? `\u00a0${minutes % 60}\u00a0min` : ""}`;
  return count(Math.round(minutes / 1440), "day");
};
