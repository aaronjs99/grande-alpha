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

/** The owner types the word himself; the page adds the rest of the worker's exact phrase, which it shows. */
function wordField(action, word, rest, text, { kind = "bad", off, extra } = {}) {
  const id = `word-${action}${extra ? `-${extra}` : ""}`;
  return h`${input(id, `Type ${word} to confirm`, typed[id], rest, h`autocapitalize="characters" autocorrect="off" spellcheck="false" enterkeyhint="done"`)}
    ${row(button(action, text, { kind, extra, off: off || typed[id]?.trim() !== word }))}`;
}

/** Mark the field that a refusal names and go there; without one, say it on top. */
function refuse(text, id) {
  fault = id && { id, text: sentence(text) };
  draw();
  const box = id && $(id);
  if (!box) return say(sentence(text), true);
  const folded = box.closest("details");
  if (folded) folded.open = true;
  box.focus();
}
