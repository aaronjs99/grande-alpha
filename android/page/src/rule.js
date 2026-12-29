// ---------- The rule: which one reads QQQ. Paper ("paper") and the broker setup ("f") each have a choice of their own ----------
// Python sends the names, what each rule does and what past prices say about it, its settings and their values.
const rules = () => setup?.strategies || [];
const ruleOf = (name, list = rules()) => list.find(rule => rule.profile.name === name);
/** Paper has them all, first its own tests, which have no name; real money only those that may trade it. */
const offered = mode => rules().filter(rule => mode === "paper" || rule.live);
/** The rule of the last paper run, or of the saved setup. A setup from before the choice has the default rule, as the example. */
const savedRule = mode => mode === "paper" ? journal?.session?.strategy_profile : setup.document.strategy || setup.example.strategy;
const edition = ({ version, components }) => JSON.stringify([version, components]);

/** What is chosen, with the saved settings; nothing for a saved rule that this version does not have any more, or not for real money. */
function chosen(mode) {
  const saved = savedRule(mode), kept = saved && ruleOf(saved.name, offered(mode)), same = kept && edition(kept.profile) === edition(saved);
  const rule = ruleOf(form[`${mode}-rule`] ?? (same ? saved.name : ""), offered(mode));
  return rule && { ...rule, profile: same && kept === rule ? saved : rule.profile };
}
/** A name as the engine writes it, without version and step. */
const plainRule = label => label?.replace(/ v\d.*/, "");
const idOf = (mode, rule, key) => `${mode}-rule-${rule.profile.name || "own"}${key ? `-${key}` : ""}`;

/** The settings as they stand in the form: [key, name, value]. The step is the time that one bar of prices covers. */
const ruleSettings = (mode, rule) => [...rule.intervals?.length > 1 ? [["step", "One step", `${rule.profile.interval_seconds}`]] : [],
  ...Object.entries(rule.profile.parameters || {}).map(([key, value]) => [key, rule.settings[key], value])].map(([key, name, value]) => [key, name, form[idOf(mode, rule, key)] ?? value]);

/** The chosen rule for Python, which alone decides whether it is valid; text that is no number goes as null. */
function ruleProfile(mode) {
  const rule = chosen(mode);
  if (!rule?.settings) return;
  const { step = rule.profile.interval_seconds, ...parameters } = Object.fromEntries(ruleSettings(mode, rule).map(([key, , value]) => [key, amount(value)]));
  return { ...rule.profile, interval_seconds: step, parameters };
}

/** Each rule with what it does. What past prices say about the chosen one, and its settings, are one tap away. */
const ruleSheet = mode => h`<fieldset class="f"><legend class="sr">What decides</legend>${offered(mode).map(rule => {
  const now = chosen(mode), name = rule.profile.name, on = now?.profile.name === name, id = idOf(mode, rule);
  return h`<label class="tick" data-k="${id}"><input type="radio" name="${mode}-rule" id="${id}" value="${name}" ${on && "checked"}><span><b>${rule.label}</b><small>${rule.what}</small></span></label>${on && ruleForm(mode, now)}`;
})}</fieldset>`;
function ruleForm(mode, rule) {
  const list = ruleSettings(mode, rule), id = key => idOf(mode, rule, key), steps = list[0]?.[0] === "step" && list.shift();
  return (steps || list.length > 0) && more(id("settings"), rule.told ? "Past prices and settings" : "Settings", h`${rule.told && h`<p>${rule.told}</p>`}${steps && select(id("step"), steps[1], rule.intervals.map(seconds => [`${seconds}`, count(seconds / 60, "minute")]), steps[2])}
    <div class="two">${list.map(([key, name, value]) => input(id(key), name, value))}</div>`);
}

/** The setting that a refusal is about, named in words or by its key, and what it needs. */
function refusedRule(mode, text) {
  const rule = chosen(mode), [key, name] = Object.entries(rule?.settings || {}).find(names => names.some(name => text.startsWith(name))) || [];
  return key && [`rule-${rule.profile.name}-${key}`, text.slice((text.startsWith(key) ? key : name).length).replace(/^:? /, "")];
}

/** A rule as it was saved or reviewed, in short lines. */
const ruleLines = ({ name, version, components, interval_seconds, parameters }) => lines([["Version", `${version}`], ...Object.entries(components || {}).map(([part, version]) => [ruleOf(part)?.label || part, `version ${version}`]),
  ["One step", interval_seconds > 0 && count(interval_seconds / 60, "minute")], ...Object.entries(parameters).map(([key, value]) => [ruleOf(name)?.settings[key] || key, `${value}`])]);
