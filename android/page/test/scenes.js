// Every situation of the demo in every window: nothing crossed or covered, few words, STOP in reach, honest figures, and what the demo says is what the real judge says.
const assert = require("node:assert/strict"), fs = require("node:fs"), path = require("node:path"), { isDeepStrictEqual } = require("node:util"), { test, finish, moments, python } = require("./page.js"), { NOTES, imagine } = require("./moments.js");
const read = name => fs.readFileSync(path.join(__dirname, "..", name), "utf8");

const WINDOWS = [[360, 780, 1], [320, 568, 2], [740, 360, 1], [360, 330, 2], [1180, 820, 1], [412, 892, 1], [360, 640, 1], [800, 1200, 1], [412, 892, 2], [360, 150, 1]];
const SCENES = read("src/demo.js").match(/const SITUATIONS = \{([^]*?)\n  \};/)[1].match(/^    \w+(?=:)/gm).map(name => name.trim());

// ---------- Words ----------
/** The most different words in the window, by what is shown. The approval needs all of its own, and a tablet shows the list of Limits beside each step. */
const MOST = { "first opening": 22, "calm Home": 14, "Home with trouble": 26, "Practice before a run": 22, Practice: 18, "Limits, list": 24, "Limits, in force": 35, step: 40, "rule or funds": 60, results: 30 };
/** Here the engine's reasons are longer, or two troubles come together. */
const LONGER = { nottoday: 15, nightsmall: 15, onefund: 17, holding: 17, gap: 17, nightheld: 15, turned: 19, limit: 18, after: 17, lasthour: 17, stopping: 17, uncertain: 18, unclear: 29, nightopen: 31, paperonly: 26, "holding practice": 27, liverule: 37, "interrupted limits": 36 };
const kind = () => shown === "home" ? starting() ? "first opening" : told.troubles.some(({ key }) => !QUIET.test(key)) ? "Home with trouble" : "calm Home" : shown === "practice" ? paperRun() ? "Practice" : "Practice before a run" : shown === "activity/results" ? "results"
  : !/^limits/.test(shown) || /approve|terms/.test(shown) || innerWidth >= 700 ? "" : live() || stuck() ? "Limits, in force" : shown === "limits" && status.connected ? "Limits, list" : /rule|funds/.test(shown) ? "rule or funds" : "step";
const said = {};
async function few(app, scene, where, place = "") {
  const found = await app.page.evaluate(`({ kind: (${kind})(), words: Look.words(), sentences: Look.sentences() })`), name = `${scene} ${place}`.trim(), most = Math.max(MOST[found.kind], LONGER[scene] || 0, LONGER[name] || 0), sentences = { "calm Home": 1, "first opening": 2, "Home with trouble": 2 }[found.kind];
  if (!found.kind) return;
  assert.ok(found.words.length <= most, `${where}: ${found.words.length} words, at most ${most}: ${found.words.join(" ")}`);
  if (sentences) assert.ok(found.sentences.length <= sentences, `${where}: ${found.sentences.length} sentences, at most ${sentences}: ${found.sentences.join(" ")}`);
  said[name] = Math.max(said[name] || 0, found.words.length);
}

// ---------- Every situation, with every sheet and page that it leads to ----------
for (const scene of SCENES) test(`scene ${scene}`, async open => {
  const app = await open(scene, { size: WINDOWS[0] });
  await app.judge(scene);
  for (const size of WINDOWS) {
    await app.resize(size);
    await few(app, scene, `${scene} at ${size.join(" x ")}`);
    await app.look(`${scene} at ${size.join(" x ")}`);
  }
  await app.resize(WINDOWS[0]);
  const begin = await app.read(() => shown), links = await app.page.$$eval("#page .body a[href^='#'],#page .foot a[href^='#']", links => [...new Set(links.map(link => link.hash.slice(1)))]);
  for (const link of links) {
    await app.go(link);
    await app.look(`${scene}, ${link}`);
    await app.go(begin);
  }
});

test("the demo lists its situations", async open => {
  const app = await open("first");
  await app.tap("#demo");
  await app.has("#sheet", "Everything is made up");
  assert.deepEqual(await app.page.$$eval('#sheet [href^="?scene="]', links => links.map(link => link.search.slice(7))), SCENES);
  assert.ok(SCENES.length >= 58);
});

// ---------- Every place of the app, in the situation in which it says most ----------
const PLACES = {
  holding: ["home/watch", "home/session", "home/hold/TQQQ", "activity", "activity/checks", "activity/results", "limits", "limits?change", "limits/terms", "limits/terms?withdraw", "practice", "practice/rule", "settings", "settings?exit", "settings?signout",
    "settings/battery", "settings/alarms", "settings/trades", "settings/stop", "settings/risk", "settings/account", "settings/about", "home/demo"],
  first: ["limits", "limits/may", "practice", "activity", "activity/results", "settings"], paper: ["practice/details", "home", "limits"], interrupted: ["home/trouble", "home/resume", "limits"], uncertain: ["home/session", "activity"], asked: ["home/trouble", "home/session"], unclear: ["home/trouble", "home/resolve"], battery: ["home/trouble"],
  review: ["home", "limits/account", "limits/funds", "limits/rule", "limits/amounts", "limits/time", "limits/fine"], setup: ["limits/account", "limits/funds", "limits/rule", "limits/amounts", "limits/time"],
  strategy: ["limits/rule", "limits/past", "limits/moments"], savedrule: ["limits/setting/lookback_minutes", "limits/moments", "limits/past"], speed: ["practice/rule", "practice/setting/slope_minutes", "practice/past", "practice/moments"], watching: ["home/watch"], range: ["home/watch"],
  approve: ["limits/terms", "limits/amounts"], signin: ["limits/connect"], nightorder: ["activity", "home/session"], rests: ["home/hold/TQQQ"], paused: ["limits", "home/trouble"], results: ["activity"],
};
for (const scene in PLACES) for (const size of WINDOWS) test(`places of ${scene} at ${size.join(" x ")}`, async open => {
  const app = await open(scene, { size });
  for (const place of PLACES[scene]) {
    const where = `${scene}, ${place} at ${size.join(" x ")}`;
    await app.go(place);
    if (!/\?/.test(place)) await few(app, scene, where, place);
    await app.look(where);
    if (/^(activity|limits|settings)/.test(place)) assert.equal(await app.page.$("#sky"), null, `${where}: a picture`);
    // A short message lies over everything but STOP.
    if (place === PLACES[scene][0]) { await app.read(() => say("Closed. Something is still held, and an order is still open at Robinhood.")); assert.deepEqual(await app.read(() => Look.stop()), [], `${where}, with a message`); }
  }
});
test("STOP stays at its place", async open => {
  const app = await open("holding");
  for (const size of WINDOWS) {
    const found = new Set();
    await app.resize(size);
    for (const place of ["home", "activity", "practice", "limits"]) { await app.go(place); found.add(await app.read(() => JSON.stringify(document.getElementById("stop").getBoundingClientRect()))); }
    assert.equal(found.size, 1, `${size.join(" x ")}: ${[...found].join(" ")}`);
  }
});
test("no place was forgotten", async open => {
  const app = await open("first"), all = await app.read(() => [...Object.keys(PAGES), ...Object.keys(SHEETS), ...Object.keys(DIALOGS).map(name => `?${name}`)]), table = Object.values(PLACES).flat().map(place => place.replace(/^.*(?=\?)|(?<=hold|setting)\/.*/g, ""));
  assert.deepEqual(all.filter(name => !table.includes(name) && !/^(practice|activity|limits|settings)\/demo|^activity\/order|^limits\/approve/.test(name) && name !== "home"), []);
});

// ---------- What the demo says of a moment is what the real judge says of it ----------
for (const scene of ["watching", "holding", "night", "nightheld", "rests", "nightorder", "nightcancel", "nightstays", "nightopen", "stopping", "weekend", "after", "loss", "paused", "stopped", "held", "interrupted", "noanswer", "elsewhere", "limit", "uncertain", "over", "kept", "collecting", "lasthour", "range", "turned"])
  test(`moments of ${scene}`, async open => { moments.push(...await (await open(scene)).page.evaluate(imagine, [scene, NOTES, 30, 7])); });
test("the engine knows no other states of a rule", () => {
  const [rule] = /def _rule_state[^]*?\n    (async )?def/.exec(read("../../scripts/data/live_data.py"));
  assert.deepEqual([...new Set(rule.match(/return .*/g).flatMap(line => line.match(/(?<=")\w+(?=")/g)))].sort(), Object.keys(NOTES).sort());
});
/** Numbers to a millionth, times to a thousandth of a second, and one kind of space. */
const plain = value => Array.isArray(value) ? value.map(plain) : value && typeof value === "object" ? Object.fromEntries(Object.entries(value).map(([name, value]) => [name, plain(value)]))
  : typeof value === "number" ? +value.toFixed(6) : /^\d{4}-\d\d-\d\dT/.test(value) ? Date.parse(value) : typeof value === "string" ? value.replace(/\s+/g, " ") : value;
finish("the demo says what situation.py says", async () => {
  const answers = (await python("judge.py", moments.map(([, asked]) => asked))).map(({ told, day, android }) => plain({ told, day, android })), other = moments.filter(([, , said], i) => !isDeepStrictEqual(plain(said), answers[i]));
  if (other.length) assert.deepEqual(plain(other[0][2]), answers[moments.indexOf(other[0])], `The demo says something else in ${other.length} of ${moments.length} moments: ${other.slice(0, 9).map(([name]) => name).join("; ")}`);
  console.log(`${moments.length} moments compared. Words: ${Object.entries(said).map(([name, count]) => `${name} ${count}`).join(", ")}`);
});
