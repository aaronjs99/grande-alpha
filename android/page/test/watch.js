// What Home says while the rule waits, in the words and pictures of a real session.
const assert = require("node:assert/strict"), { test } = require("./page.js"), size = [360, 640, 1];

const WAITS = {  // The kind that Python names, and what a screen reader hears.
  collecting: ["collecting", /^16 of 30 minutes of prices\. First buy possible 10:00 AM$/], lasthour: ["time", /^Can buy from 3:31 PM, in 3 hours 51 minutes$/],
  watching: ["judging", /^QQQ \+0\.\d\d% since 9:40 AM\. Buys SQQQ −0\.30%, Buys TQQQ \+0\.30%$/], range: ["judging", /^QQQ \$610\.\d\d\. Buys SQQQ \$609\.\d\d, Buys TQQQ \$611\.\d\d$/],
  onefund: ["judging", /\. Buys SQQQ −0\.30%, No TQQQ now, one share costs more than your limit$/], nottoday: ["blocked", /^No buying today Missed part of the opening range$/],
  holding: ["holding", /^QQQ \$61\d\.\d\d\. Sells below QQQ \$61\d\.\d\d\. Approval ends 4:00 PM, then nobody sells$/], nightheld: ["holding", /^QQQ \$60\d\.\d\d\. Sells above QQQ \$61\d\.\d\d, or by 9:30 AM$/],
  turned: ["selling", /^Selling now One order a minute$/], kept: ["holding", /^Sells by 11:52 AM$/],
};
/** What Python can say and no scene shows: a scene, what is told instead, what then stands on Home, in the sheet, and where the light is. */
const AT = "2027-01-11T18:30:00+00:00", LATER = "2027-01-12T16:00:00+00:00", move = (value, rest) => ({ unit: "move", value, price: 600 * (1 + value), at: AT, first: 600, first_at: AT, range: null, buys: { SQQQ: -.003, TQQQ: .003 }, turn: null, ...rest });
const held = (fund, price, turn, rest) => ({ kind: "holding", fund, gauge: move(.001, { price, buys: null, turn }), sells_by: LATER, ends: null, ...rest });
const DRAWN = [
  ["watching", { gauge: move(.00299997) }, "QQQ +0.29% since 1:30 PM Buys SQQQ −0.30% Buys TQQQ +0.30%", "TQQQ Bought from QQQ +0.30%"],  // What is not reached does not look reached.
  ["range", { gauge: move(0, { unit: "price", value: 611.9463, range: [609, 611], buys: { SQQQ: 608.0537, TQQQ: 611.9468 } }) }, "QQQ $611.94 Buys SQQQ $608.05 Buys TQQQ $611.95", "SQQQ Bought from QQQ $608.05"],
  ["watching", { gauge: move(-.00299997) }, "QQQ −0.29%", "SQQQ Bought from QQQ −0.30%"],
  ["holding", held("TQQQ", 601.14, 601.14), "QQQ $601.14 Sells below QQQ $601.14, or by tomorrow 11:00 AM", "This can be a loss. The price moves with time.", [12, 12]],
  ["nightheld", held("SQQQ", 603, 600), "QQQ $603.00 Sells above QQQ $600.00", "TQQQ Not while SQQQ is held", [88, 98]],  // Beyond the price at which it is sold the light does not come back.
  ["holding", held("TQQQ", 609, 611.4), "QQQ $609.00 Sells below QQQ $611.40", "TQQQ Sold below QQQ $611.40", [2, 12]],
  ["holding", held("TQQQ", 606, 600, { line: "Buying, one order a minute" }), "Sells below QQQ $600.00", "TQQQ Buying, one order a minute", [80, 90]],
  ["holding", held("TQQQ", 606, 600, { sells_by: null, ends: AT }), "Approval ends 1:30 PM, then nobody sells", "Approval ends 1:30 PM, then nobody sells"],
  ["holding", held("TQQQ", 0, 0, { gauge: null, sells_by: null, ends: AT }), "Approval ends 1:30 PM Then nobody sells", "TQQQ Held"],
  ["holding", held("TQQQ", 0, 0, { gauge: null, why: "No QQQ prices", blind_by: AT }), "No QQQ prices Sells by 1:30 PM if this lasts", "TQQQ Held"],
  ["holding", held("TQQQ", 0, 0, { gauge: null, why: "Collecting prices", until: AT }), "Collecting prices Judges again from 1:30 PM", "Judges again from 1:30 PM"],
  ["holding", held("TQQQ", 0, 0, { gauge: null, why: "Collecting prices", until: LATER, sells_by: AT }), "Sells by 1:30 PM Collecting prices", "At the latest 1:30 PM"],
  ["holding", held("TQQQ", 0, 0, { kind: "selling", gauge: null, why: "Quote too old or too wide" }), "Cannot sell now Quote too old or too wide. Tries again", "TQQQ Cannot sell now: Quote too old or too wide"],
  ["lasthour", { fund: "TQQQ" }, "Can buy TQQQ from 3:31 PM", "SQQQ Not today"],
  ["nottoday", { line: "QQQ moved only +0.24% by 10:00 AM" }, "No buying today QQQ moved only +0.24% by 10:00 AM", "TQQQ Not now"],
];

for (const [scene, [kind, spoken]] of Object.entries(WAITS)) test(`what ${scene} waits for`, async open => {
  const app = await open(scene, { at: "home", size });
  const [waits, heard, height, moves, hidden, over] = await app.page.$eval('#page [href="#home/watch"]', box => [told.watch.kind, (box.getAttribute("aria-label") || box.innerText).trim().replace(/\s+/g, " "), box.offsetHeight,
    [...box.querySelectorAll("i,g,circle,.said")].some(part => getComputedStyle(part).transitionDuration !== "0s"), box.getBoundingClientRect().bottom - document.getElementById("session").getBoundingClientRect().top, document.querySelector(".scale").innerText]);
  assert.ok(waits === kind && spoken.test(heard) && height >= 48 && !moves, `${waits}, "${heard}", ${height} px high, ${moves ? "moves" : "still"}`);
  assert.ok(hidden <= 0, `${hidden} px of it lie behind the bar`);
  assert.equal(/QQQ/.test(over), !/QQQ [+−]/.test(heard), "two moves of QQQ stand on one page");
  await app.tap('#page [href="#home/watch"]');
  for (const text of ["What it watches", "QQQ Its price decides", "Not watched News, other stocks", "Checks every"]) await app.has("#sheet", text);
  await app.lacks("body", /will buy|buys (at|in) \d/i);  // Nobody knows when the price moves enough.
});
for (const [scene, watch, words, sheet, place] of DRAWN) test(`waits in ${scene}: ${words}`, async open => {
  const app = await open(scene, { at: "home/watch", size });
  const [seen, light, opened] = await app.page.evaluate(watch => {
    Object.assign(told.watch, watch);
    draw();
    const box = document.querySelector("#page [href='#home/watch']"), text = box => box.innerText.replace(/\s+/g, " ");
    return [text(box), parseFloat(box.querySelector(".now")?.style.left), text(document.getElementById("sheet"))];
  }, watch);
  assert.ok(seen.includes(words), `"${words}" is not in "${seen}"`);
  assert.ok(opened.includes(sheet), `"${sheet}" is not in "${opened}"`);
  if (place) assert.ok(light >= place[0] && light <= place[1], `the light is at ${light}, not in ${place}`);
});
for (const scene of ["paper", "first", "stopped", "weekend"]) test(`${scene} waits for no price`, async open => {  // No real money at work, or the market is closed.
  const app = await open(scene, { at: "home", size });
  assert.equal(await app.page.locator('[href="#home/watch"]').count(), 0);
});
