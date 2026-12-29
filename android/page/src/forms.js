// ---------- Fields ----------
/** `control` draws the field itself; it receives the id and what ties it to its hint and to the reason of a refusal. */
function field(id, label, control, hint) {
  const refused = fault?.id === id, notes = [hint && `${id}-hint`, refused && `${id}-fault`].filter(Boolean).join(" ");
  return h`<div class="f"><label for="${id}">${label}</label>${control(h`id="${id}" ${notes && h`aria-describedby="${notes}"`} ${refused && h`aria-invalid="true"`}`)}
    ${refused && h`<p class="fault" id="${id}-fault">${fault.text}</p>`}${hint && h`<small id="${id}-hint">${hint}</small>`}</div>`;
}
const input = (id, label, value, hint, kind = h`inputmode="decimal"`) => field(id, label, ties => h`<input ${ties} value="${value}" autocomplete="off" ${kind}>`, hint);
const select = (id, label, options, value, hint) => field(id, label, ties => h`<select ${ties}>${options.map(([key, text = key, off]) =>
  h`<option value="${key}" ${key === value && "selected"} ${off && "disabled"}>${text}</option>`)}</select>`, hint);

/** A small letter counts as a capital, and looks like one. */
const word = action => (typed[`word-${action}`] || "").trim().toUpperCase();
/** The word stands there pale and fills with light while the owner types it himself. The page adds the rest of the worker's exact phrase. */
function wordField(action, whole, text, { off, extra } = {}) {
  const name = `${action}${extra ? `-${extra}` : ""}`, id = `word-${name}`, now = word(name), begun = whole.startsWith(now);
  return h`<div class="sign"><label for="${id}">Type <span class="sr">${whole}</span></label><span class="word ${begun && "lit"}"><i aria-hidden="true"><s>${begun && now}</s>${begun && whole.slice(now.length)}</i>
    <input id="${id}" value="${typed[id]}" autocomplete="off" autocapitalize="characters" autocorrect="off" spellcheck="false" enterkeyhint="done"></span>${button(action, text, { kind: "slip", extra, off: off || now !== whole })}</div>`;
}

/** Mark the field that a refusal names, open its sheet and go there; without one, say it on top. */
function refuse(text, id, sheet) {
  fault = id && { id, text: sentence(text) };
  if (!id) { say(text, undefined, true); return draw(); }
  if (sheet) go(sheet);
  draw();
  const box = $(id), folded = box?.closest("details");
  if (!box) return refuse(text);
  if (folded) folded.open = true;
  box.focus();
}
