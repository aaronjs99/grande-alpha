// An order whose answer was lost: GRANDE looks for it by itself, Robinhood asks its owner first, or only its owner can tell what became of it.
const assert = require("node:assert/strict"), { test, moments } = require("./page.js");

const REF = "7b0f4c52-demo", FIELD = `word-resolve-${REF}`, SIGN = `#do-resolve-${REF}`;
/** The page to resolve the order of this situation, after the look at Robinhood; `looked` replaces what that look found. */
async function looked(open, looked) {
  const app = await open("unclear", { at: "home/resolve" });
  await app.has("#page", "Bought TQQQ? 10:54 AM $10.00 Nothing trades until it is clear.");
  if (looked) await app.change("resolve_order", looked);
  await app.tap("#do-lookUp");
  await app.until("Nobody looked", () => unresolved);
  return app;
}

test("GRANDE looks for an order by itself, without an alarm", async open => {
  const app = await open("uncertain");
  await app.has("#session", "Live, checking an order Sent 10:54 AM");
  await app.has("#page", "Buy TQQQ 10:54 AM $10.00 No answer");
  await app.lacks("#page", /Nothing held/);  // The order may have filled.
  assert.equal(await app.count("#page .card"), 0);
  await app.go("home/session");
  await app.has("#sheet", "Checking the last order: TQQQ buy");
  await app.tap("#stop");
  await app.until("It still trades", () => status.running === false);
});
test("Robinhood asks its owner first", async open => {
  const app = await open("asked");
  await app.has("#session", "Live, needs your yes In the Robinhood app");
  await app.has("#page .card", "Robinhood wants your yes Answer in the Robinhood app.");
  await app.tap("#do-robinhood");
  assert.equal((await app.sent("app_robinhood")).length, 1);
  await app.go("home/trouble");
  await app.has("#sheet", "Until then no other order is sent, not even a sale to limit a loss. For GRANDE to trade alone: Robinhood app, your agent, Safety Controls, Trade approvals off.");
});
test("the one order that fits is taken over with TAKE", async open => {
  const app = await looked(open);
  await app.has("#page", "One order at Robinhood fits: Buy TQQQ 10:54 AM $10.00 If you did not place it, it is GRANDE's.");
  await app.type(FIELD, "RESOLVE");
  await app.press(SIGN);
  await app.refused(FIELD, "Type TAKE.");
  await app.type(FIELD, "take");
  await app.tap(SIGN);
  await app.has("#snack", "Taken over. Approve again.");
  await app.at("home");
  assert.deepEqual(await app.sent("resolve_order"), [{}, { ref: REF }, { ref: REF, phrase: `TAKE ${REF}`, order_id: "demo-order" }]);
});
test("where none fits the owner's word RESOLVE records that", async open => {
  const app = await looked(open, { offer: null, reasons: [] });
  await app.has("#page", "Look into Robinhood's own history first.");
  await app.has("#page", "It still counts for its day.");
  await app.type(FIELD, "RESOLVE");
  await app.change("resolve_order", { offer: null, reasons: [], doubt: "TQQQ holdings differ" });
  await app.tap(SIGN);
  await app.has("#snack", "TQQQ holdings differ. Recorded as absent. It still counts for its day.");
  assert.deepEqual((await app.sent("resolve_order")).pop(), { ref: REF, phrase: `RESOLVE ${REF}` });
  await app.at("home");
  await app.until("The order stays", () => !wrong("order"));
  await app.go("home/resolve");
  await app.has("#page", "Every order is clear.");
  assert.equal(await app.count("#do-lookUp"), 0);
});
test("while something speaks against both there is no word to type", async open => {
  const app = await looked(open, { offer: null, reasons: ["Robinhood may not list it yet", "TQQQ holdings differ"] });
  await app.has("#page", "Robinhood may not list it yet. TQQQ holdings differ.");
  assert.equal(await app.count("#page input"), 0);
  await app.change("resolve_order", { unresolved: [] });
  await app.tap("#do-lookUp");
  await app.has("#page", "There is none.");
});
test("an order of another account asks for the approval of that account", async open => {
  const app = await open("stopped");
  await app.real(status => Object.assign(status, { order_unresolved: true, order_unclear: true, order_elsewhere: true }));
  await app.has("#page .card", "In another account.");
  await app.tap('#page .card [href="#limits"]');
  await app.at("limits");
});
test("that Robinhood asks about each order is one quiet line", async open => {
  for (const [scene, there] of [["watching", "Nothing held"], ["holding", "0.251 shares"]]) {
    const app = await open(scene);
    await app.real(status => { status.approvals_required = true; });
    await app.has("#page", there);
    await app.has("#page", "Robinhood asks you About each order");
    assert.equal(await app.count("#page .card"), 0);
    await app.tap('#page [href="#home/trouble"]');
    await app.has("#sheet", "Trade approvals off");
  }
});
test("Robinhood takes no orders, and its own words stand in the details as text", async open => {
  const app = await open("watching");
  await app.real(({ last_cycle: cycle }) => Object.assign(cycle, { status: "WAITING_TO_RETRY", failed: { kind: "", count: 3, at: cycle.at, again: { buy: new Date(Date.parse(cycle.at) + 18e5).toISOString() }, said: "<b>Not</b> now" } }));
  await app.has("#page .card", "Robinhood takes no orders");
  await app.has("#session", "Live, orders fail Next try 12:10 PM");
  await app.lacks("#page", /<b>|Not now/);
  for (const place of ["home/trouble", "home/session"]) {
    await app.go(place);
    await app.has("#sheet", "<b>Not</b> now");
  }
});

test("after a crash an order without an answer asks for no new approval", async open => {
  const app = await open("interrupted");
  await app.real(status => Object.assign(status, { order_unresolved: true, order_unclear: false }));
  assert.deepEqual(await app.page.$$eval("#page .card .button, #page .card button, #page .card a", buttons => buttons.map(button => button.innerText.trim()).filter(text => /Resume|Approve/.test(text))), ["Resume"]);
  await app.go("home/trouble");
  await app.has("#sheet", "Resume or approve again. It finds out by itself what became of the order");
  assert.equal(await app.count('#sheet [href="#limits"]'), 0);
});
test("what GRANDE looks after once it has stopped", async open => {
  for (const [look, words, robinhood] of [["SETTLING", "Checking the last order", 0], ["WAITING_FOR_YES", "One order waits for your yes Refuse the request in the Robinhood app.", 1]]) {
    const app = await open("connected");
    await app.real(status => Object.assign(status, { order_unresolved: true, order_unclear: false, order_look: look }));
    await app.has("#page .card", words);
    await app.has("#page", "Holdings not known");
    await app.lacks("#page", /Nothing held|Approve again/);
    assert.equal(await app.count("#page .card #do-robinhood"), robinhood);
  }
});
test("a fund that could not be sold, and an order that Robinhood does not list, lead to the Robinhood app", async open => {
  const unsold = await open("rests");
  await unsold.real((status, last, day) => { for (const item of day.held) item.unsold = true; });
  await unsold.has("#page .card", "TQQQ could not be sold It rests until");
  await unsold.tap("#do-robinhood");
  const app = await open("uncertain");
  await app.real(({ last_cycle: cycle }) => { cycle.reasons = ["ORDER_NOT_LISTED"]; });
  await app.has("#page .card", "Last order not listed If it is open in the Robinhood app, cancel it there.");
  await app.has("#session", "Live, checking an order");
  await app.tap("#do-robinhood");
});
test("one share is one share, also of what the night holds", async open => {
  const held = await open("nightheld");
  await held.real(({ last_cycle: cycle }, last, day) => { cycle.holdings = { SQQQ: 1 }; day.held[0].quantity = 1; });
  await held.has("#page", "1 share");
  await held.lacks("#page", /1 shares/);
});
test("where Robinhood asks about each order, the approval says that the night needs its owner too", async open => {
  const app = await open("approve");
  await app.read("review.approvals_required = true; draw()");
  await app.has("#page", "Robinhood asks you about each order, by night too.");
});
test("an approval of an older version trades by day only", async open => {
  for (const [version, there] of [[2, 1], [3, 0]]) {
    const app = await open("holding", { at: "limits" });
    await app.until("The setup is not there", () => setup);
    await app.read(`setup.document.schema_version = ${version}; draw()`);
    assert.equal(await app.count('#page .note:has-text("Trades by day only. Approve again for the night.")'), there);
  }
});

test("a session of an older approval says on Home that it stays out of the night, and leads to approving again", async open => {
  for (const [version, there] of [[2, 1], [3, 0]]) {
    const app = await open("holding");
    await app.until("The setup is not there", () => setup);
    await app.read(`setup.document.schema_version = ${version}; draw()`);
    assert.equal(await app.count('#page a[href="#limits?change"]:has-text("Trades by day only")'), there);
    if (there) {
      await app.tap('#page a[href="#limits?change"]');
      await app.has("#dialog", "This stops trading.");
    }
  }
});

/** What a check can say of such an order, at once and after a while, live and stopped, with a holding and without one. */
function variations(scene) {
  const found = [], start = GrandeHost.asked;
  for (const code of ["SETTLING", "SETTLED", "WAITING_FOR_YES"]) for (const minutes of [0, 4, 9, 40]) for (const left of [{}, { order_unclear: true }, { order_open: true }, { order_open: true, order_over: true }]) for (const alone of [false, true]) {
    const asked = JSON.parse(start), [status, last, day, , known] = asked, cycle = status.last_cycle;
    Object.assign(cycle, { status: code, reasons: ["TQQQ buy"], order: { text: "buy TQQQ, about $10.00", at: ago(cycle.at, minutes) }, without: { TQQQ: [ago(cycle.at, minutes), "QUOTE_NOT_EXECUTABLE"] } });
    Object.assign(status, { order_unresolved: true, order_open: false, order_over: false, order_unclear: false }, left);
    if (alone) known.now = day.now = ago(known.now, -8);
    const { told, android, ...answer } = GrandeHost.view(...JSON.parse(JSON.stringify(asked)));
    found.push([`${scene}: ${code} for ${minutes} minutes, ${JSON.stringify(left)}, ${alone ? "no check since" : "checked"}`, asked, { told, day: answer.day, android }]);
  }
  return found;
}
for (const scene of ["watching", "holding", "night", "nightheld", "nightorder", "weekend", "stopped", "uncertain", "asked", "unclear"])
  test(`moments of an order in ${scene}`, async open => { moments.push(...await (await open(scene)).page.evaluate(variations, scene)); });
