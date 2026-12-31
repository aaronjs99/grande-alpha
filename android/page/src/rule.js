// ---------- The rule: which one reads QQQ. Play money ("paper") and the setup for real money ("f") each have a choice of their own ----------
// Python sends the names, what each rule does and what past prices say about it, its sliders and settings, and whether it can trade at night.
const ruleOf = name => setup?.strategies.find(rule => rule.profile.name === name);
/** Real money has only the rules that may trade it. Play money has them all, last its own tests, which have no name. */
const offered = mode => setup ? [...setup.order[mode], ...mode === "paper" ? [""] : []].map(ruleOf) : [];
/** The rule of the last run with play money, or of the saved setup. A setup from before the choice has the default rule, as the example. */
const savedRule = mode => mode === "paper" ? journal?.session?.strategy_profile : setup && (setup.document.strategy || setup.example.strategy);
const edition = ({ name, version, components }) => JSON.stringify([name, version, components]);
/** The saved rule, if this version still has it and offers it here. */
const current = mode => { const saved = savedRule(mode); return saved && offered(mode).find(({ profile }) => edition(profile) === edition(saved)); };
/** Where a choice is kept in `form`. While the limits are in use the owner only looks around, and STOP must not turn that into his choice. */
const trying = mode => mode === "f" && (live() || stuck()) ? "look" : mode;

/** What is chosen, and where its sliders stand `now`. For real money nothing is chosen while this version does not have the saved rule any more.
    `mine` is the saved one, which keeps its settings; every other one begins with its presets. Practice begins with its first rule. */
function chosen(mode) {
  const kept = current(mode), place = trying(mode), first = mode === "f" ? "" : journal?.session && !savedRule(mode) ? "" : setup?.order[mode][0];
  const name = form[`${place}-rule`] ?? (kept ? kept.profile.name : first), rule = offered(mode).find(({ profile }) => profile.name === name), mine = !!rule && rule === kept;
  if (!rule) return;
  const stands = mine && (mode === "f" ? rule.values : journal.values) || rule.sliders.map(({ preset }) => preset);
  return { ...rule, name, mine, stands, profile: mine ? savedRule(mode) : rule.profile, now: form[`${place}-now-${name}`] || stands };
}
/** A name as the engine writes it, without version and step. */
const plainRule = label => label?.replace(/ v\d.*/, "");
/** The rule of the running session as it names it, nothing before its first check; else that of the saved setup. */
const ruleNow = () => live() ? plainRule(status.data_coverage?.strategy) : setup && (ruleOf(savedRule("f").name)?.label || savedRule("f").name);

/** The same with the numbers of its sliders, as they are saved. */
const wholeRule = () => { const kept = current("f"); return kept ? inWords(kept, kept.values) : ruleNow(); };

/** A setting as Python words it: "Smallest move (%)" is its name with its unit. A percentage is kept in steps of 0.01%, and shown and typed in percent. */
const settingOf = (rule, key) => {
  const [title, help] = rule?.settings[key] || [key], [, name = title, unit] = title.match(/^(.*) \((.*)\)$/) || [], steps = unit === "%" ? 100 : 1, exact = value => Number(value.toPrecision(15));
  return { name, unit, help, shown: value => exact(value / steps), kept: value => value && exact(value * steps) };
};
/** The settings that no slider has, which only Practice can change: [key, the id of its field, value]. The step is the time that one bar of prices covers. */
const finer = rule => [...rule.intervals?.length > 1 ? [["step", `${rule.profile.interval_seconds}`]] : [],
  ...Object.entries(rule.profile.parameters || {}).filter(([key]) => !rule.sliders.some(slider => slider.key === key)).map(([key, value]) => [key, settingOf(rule, key).shown(value)])]
  .map(([key, value]) => [key, `paper-${rule.name}-${key}`, form[`paper-${rule.name}-${key}`] ?? value]);
/** The rule for Python with these settings; text that is no number goes as null, and Python says what it needs. */
function finely(rule) {
  const { step = rule.profile.interval_seconds, ...parameters } = Object.fromEntries(finer(rule).filter(([, id]) => form[id] != null).map(([key, , value]) => [key, settingOf(rule, key).kept(amount(value))]));
  return { ...rule.profile, interval_seconds: step, parameters: { ...rule.profile.parameters, ...parameters } };
}
/** The field of a setting that a refusal is about, named in words or by its key, and what it needs. */
function refusedRule(text) {
  const rule = chosen("paper"), [key, [title] = []] = Object.entries(rule?.settings || {}).find(([key, [title]]) => text.startsWith(key) || text.startsWith(title)) || [];
  return key && [rule.sliders.some(slider => slider.key === key) ? `exact-${key}` : `paper-${rule.name}-${key}`, text.slice((text.startsWith(key) ? key : title).length).replace(/^:? /, "")];
}

/** A rule as it was saved or reviewed, in short lines. `values` are those of its sliders, because a session does not buy at every number as it is stored. */
const ruleFacts = ({ name, version, components, interval_seconds, parameters }, values) => { const sliders = values ? ruleOf(name).sliders : []; return facts([["Version", `${version}`], ...Object.entries(components || {}).map(([part, version]) => [ruleOf(part)?.label || part, `version ${version}`]),
  ["One step", interval_seconds > 0 && count(interval_seconds / 60, "minute")], ...sliders.map((slider, i) => [slider.label, measured(slider, values[i])]),
  ...Object.entries(parameters).filter(([key]) => !sliders.some(slider => slider.key === key)).map(([key, value]) => { const { name: title, unit, shown } = settingOf(ruleOf(name), key); return [title, `${shown(value)}${unit === "%" ? "%" : unit ? ` ${unit}` : ""}`]; })]); };
