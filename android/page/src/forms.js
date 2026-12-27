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

// Python supplies the allowlist, versions, defaults and parameter names. Each
// mode owns its edits. A paper selection cannot change the broker document.
function ruleEditor(mode, read = false) {
  const live = mode === "f", prefix = mode + "-rule", options = setup?.strategies || [];
  const saved = live ? setup?.document.strategy : null;
  const current = saved && options.find(item => item.profile.name === saved.name)?.profile;
  const matches = current && current.version === saved.version && Object.keys(current.components || {}).length === Object.keys(saved.components || {}).length
    && Object.entries(current.components || {}).every(([key, version]) => saved.components?.[key] === version);
  const name = form[prefix] ?? (saved && !matches ? "outdated" : saved?.name ?? (live ? setup?.example.strategy?.name : ""));
  const row = options.find(item => item.profile.name === name);
  const choices = options.map(item => [item.profile.name, item.label + " v" + item.profile.version]);
  if (!live) choices.unshift(["", "Stocks + crypto"]);
  if (name === "outdated") choices.unshift(["outdated", "Choose current rule", true]);
  const selector = select(prefix, "Strategy", choices, name);
  if (!options.length || !row) {
    if (read) {
      if (live && setup?.document.schema_version === 2 || name) throw Error("Select a current ETF strategy");
      return null;
    }
    return options.length ? selector : null;
  }
  const profile = matches && saved.name === name ? saved : row.profile;
  const id = key => prefix + "-" + name + "-" + key;
  const seconds = String(form[id("seconds")] ?? profile.interval_seconds);
  const values = Object.entries(profile.parameters).map(([key, value]) => [key, form[id(key)] ?? value]);
  if (read) return { ...profile, interval_seconds: Number(seconds),
    parameters: Object.fromEntries(values.map(([key, value]) => [key, amount(value)])) };
  const cadence = +seconds ? +seconds / 60 + "m" : "Quotes";
  return h`${selector}${more(prefix + "-settings", "Settings · " + cadence, h`
    ${row.intervals.length > 1 ? select(id("seconds"), "Bar length", row.intervals.map(n => [String(n), n / 60 + " min"]), seconds)
      : null}
    <div class="two">${values.map(([key, value]) => input(id(key), capital(key.replace(/_/g, " ").replace("ema", "EMA")), value))}</div>`)}`;
}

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
