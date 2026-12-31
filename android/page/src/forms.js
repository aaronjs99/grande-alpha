// ---------- Fields. What stands in them is kept in `form` and `typed` by its id, so a page that is drawn again loses nothing ----------
/** `control` draws the field itself; it receives the id and what ties it to its help, or to the reason of a refusal, which takes the place of the help. */
function field(id, label, control, { money, unit, help, look } = {}) {
  const bad = fault?.id === id, below = bad ? fault.text : help;
  return h`<div data-k="field ${id}"><label class="field ${look} ${bad && "bad"}"><span>${label}</span><div>${money && h`<i aria-hidden="true">$</i>`}${control(h`id="${id}" ${below && h`aria-describedby="${id}-help"`} ${bad && h`aria-invalid="true"`}`)}${unit && h`<i>${unit}</i>`}</div></label>
    ${below && h`<p class="help ${bad && "fault"}" id="${id}-help" ${bad && h`role="alert"`}>${bad && icon("triangle")}${below}</p>`}</div>`;
}
/** One line of text or a number. `kind` are the attributes that choose the keyboard. */
const input = (id, label, value, { kind = h`inputmode="decimal"`, ...rest } = {}) => field(id, label, ties => h`<input ${ties} value="${value}" autocomplete="off" ${kind}>`, rest);
const select = (id, label, options, value, rest) => field(id, label, ties => h`<select ${ties}>${options.map(([key, text = key]) => h`<option value="${key}" ${key === value && "selected"}>${text}</option>`)}</select>`, rest);
const unfinished = new Set();  // Date fields that hold a part of a date.

/** Something to choose. The input lies unseen over its label, so the whole label can be tapped. A radio tells its name and value to DO[name], if there
    is one, else to `form`; a checkbox tells its id. */
const tick = (type, id, name, value, on, inside, { off, look } = {}) => h`<label class="tick ${look}" data-k="tick ${id}"><input type="${type === "switch" ? "checkbox" : type}" ${type === "switch" && h`role="switch"`} id="${id}" name="${name}" value="${value}" ${on && "checked"} ${off && h`aria-disabled="true"`}>${inside}</label>`;
const oneOf = (look, name, title, ways, now) => h`<div class="${look}" role="radiogroup" aria-label="${title}">${ways.filter(Boolean).map(([value, text, off]) => tick("radio", `do-${name}-${value}`, name, value, value === now, h`<span>${value === now && icon("check")}${text}</span>`, { off }))}</div>`;
/** Two to four ways that stand side by side: [value, text, off]. */
const seg = (...all) => oneOf("seg", ...all);
/** Suggestions, as many as fit into a line. */
const chips = (...all) => oneOf("chips", ...all);
/** How a row of choices looks: two lines need more room. */
const tall = small => `row ${small ? "high" : ""}`;
/** Ways that stand below each other: [value, title]. */
const radios = (name, title, ways, now) => h`<div role="radiogroup" aria-label="${title}">${ways.map(([value, words]) =>
  tick("radio", `do-${name}-${value}`, name, value, value === now, h`<i class="mark"></i>${titled(words)}`, { look: tall() }))}</div>`;
/** On or off, each for itself. */
const check = (id, title, small, on) => tick("checkbox", id, "", "", on, h`${titled(title, small)}<i class="mark">${icon("check")}</i>`, { look: tall(small) });
const toggle = (id, title, small, on, { sign, off } = {}) => tick("switch", id, "", "", on, h`${sign && h`<span class="dot">${icon(sign)}</span>`}${titled(title, small)}<i class="mark"></i>`, { look: tall(small), off });

/** A small letter counts as a capital, and looks like one. Spaces do not count. */
const word = action => (typed[`word-${action}`] || "").replace(/\s/g, "").toUpperCase();
/** The word that only the owner may type, and the button beside it. The page adds the rest of the engine's exact phrase. */
function wordField(action, whole, text, { off, extra, kind = "filled" } = {}) {
  const name = `${action}${extra ? `-${extra}` : ""}`, id = `word-${name}`;
  return h`<div class="sign">${input(id, `Type ${whole}`, typed[id], { kind: h`autocapitalize="characters" autocorrect="off" spellcheck="false" enterkeyhint="done"`, look: "word" })}
    ${button(action, text, kind, { extra, off, need: word(name) !== whole && [`Type ${whole}`, id] })}</div>${noted(action)}`;
}

/** "$1,000" is a number; "0,5" and "0,500" are none. */
function amount(text) {
  const plain = String(text).replace(/[$\s]/g, "");
  if (!/\d/.test(plain)) return null;
  return Number(/^[1-9]\d{0,2}(,\d{3})+(\.\d*)?$/.test(plain) ? plain.replace(/,/g, "") : plain);
}

/** Something was refused. With the id of a field, on `page` if it stands on another one, the reason stands there and the focus goes there; else it
    becomes a note at the button of `action`, or below the title of this page when it has no such button. It stays until the next try. */
function refuse(text, id, page, action = busy) {
  fault = id && { id, text: sentence(text) };
  if (!id) { refused = { text, few: brief(text), action }; return draw(); }
  if (page) go(page);
  draw();
  const box = $(id), folded = box?.closest("details");
  if (!box) return refuse(text, "", "", action);
  if (folded) folded.open = true;
  box.focus();
}
/** The note at the buttons of these actions. The foot of a page and `wordField` have it by themselves. */
function noted(...actions) {
  if (!refused || refused.placed || !actions.includes(refused.action)) return;
  refused.placed = true;
  return note(refused.few || refused.text, refused.few && sentence(refused.text), "triangle", "alert");
}
