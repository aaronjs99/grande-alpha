// The way to real money as the owner goes it: sign in on a PC, choose limits in five steps, approve with a word.
const assert = require("node:assert/strict"), { test } = require("./page.js");

// ---------- Sign in on a PC: Robinhood refuses it on a phone, so a link goes out and the address of its last page comes back ----------
const CONNECTED = { ok: true, result: { connected: true, accounts: [{ masked: "4821", agentic_allowed: true }] } }, DONE = { ok: true, result: {} }, no = error => ({ ok: false, error });
/** A sign-in that waits for its link. With play money running STOP is in reach. */
async function signIn(open, scene = "first") {
  const app = await open(scene, { at: "limits/connect" });
  await app.hold(/^(connect|app_send_link|app_signed_in)$/);
  const start = async () => { await app.tap("#do-connect"); await app.has("#do-connect", "Connecting"); }, link = async url => { await app.change("app_now", { sign_in: url }); await app.refresh(); };
  /** The link comes, and the page sends it by itself. */
  const sent = async url => { await link(url); assert.equal((await app.answer("app_send_link", DONE)).link, url); await app.has("#do-signedIn", "Finish"); };
  const twice = id => app.page.evaluate(id => { for (let i = 0; i < 2; i++) document.getElementById(id)?.click(); }, id);
  await start();
  return Object.assign(app, { start, link, sentLink: sent, twice });
}
test("sign-in: one link, sent once, and its whole address comes back", async open => {
  const app = await signIn(open);
  await app.twice("do-connect");
  assert.equal(await app.held("connect"), 1, "A double tap begins two sign-ins");
  assert.ok(await app.read(() => SECONDS.connect) > 900, "The page gives up before the link does");
  await app.link("https://example.com/first");
  assert.equal((await app.answer("app_send_link", no("This phone has nothing to send the link with"))).link, "https://example.com/first");
  await app.has("#page .note", "nothing to send the link with");
  assert.equal(await app.count("#address,#do-signedIn"), 0, "A link that nobody got is called sent");
  await app.twice("do-sendLink");
  assert.equal(await app.held("app_send_link"), 1, "A double tap sends the link twice");
  await app.answer("app_send_link", DONE);
  await app.twice("do-sendLink");
  await app.has("#do-signedIn", "Finish");
  assert.equal(await app.held("app_send_link"), 0, "A double tap sends it again");
  assert.equal(await app.text("#snack"), "");
  await app.press("#do-signedIn");
  await app.refused("address", "Paste the last address.");
  await app.type("address", "https://robinhood.com/");
  await app.tap("#do-signedIn");
  await app.has("#do-signedIn", "Connecting");
  await app.answer("app_signed_in", no("That is not the whole address"));
  await app.refused("address", "That is not the whole address.");
  await app.type("address", "http://localhost:37654/callback?code=1&state=2");
  await app.tap("#do-signedIn");
  await app.until("The address does not go out", () => held.app_signed_in?.length);
  await app.link("");
  await app.has("#do-signedIn", "Connecting");  // It waits for its own answer.
  assert.equal((await app.answer("app_signed_in", CONNECTED)).address, "http://localhost:37654/callback?code=1&state=2");
  await app.has("#do-connect", "Send link");  // The made-up engine knows nothing of it.
  assert.deepEqual(await app.read(() => [accounts.length, form.address, busy]), [1, "", ""]);
  await app.answer("connect", CONNECTED);
  await app.change("app_now", { sign_in: "", status: { connected: true } });
  await app.refresh();
  await app.at("limits");
  await app.has("#page .foot", "Enter the account");
});
test("sign-in: another link takes the place of the old one without a word", async open => {
  const app = await signIn(open, "paper");
  await app.sentLink("https://example.com/first");
  await app.type("address", "half");
  await app.tap("#stop");
  await app.has("#snack", "Play money stopped");
  await app.at("limits/connect");
  assert.equal(await app.value("address"), "half", "STOP takes the address away");  // It blocks orders; the link still waits.
  await app.link("");
  await app.start();
  await app.answer("connect", no("Another sign-in has taken over"));
  await app.page.waitForTimeout(300);
  await app.lacks("#page", /taken over/);
  await app.link("https://example.com/second");
  await app.until("The new link is not sent", () => held.app_send_link?.length);
  // The share list answers only after a newer link was made. That one has not been sent.
  await app.link("https://example.com/newer");
  assert.equal((await app.answer("app_send_link", DONE)).link, "https://example.com/second");
  await app.until("The page still sends it", () => sending !== "https://example.com/second");
  await app.has("#do-sendLink", "Send link");
  assert.equal(await app.count("#address"), 0);
  // An answer that was asked for before a new link says nothing of it.
  await app.hold(/^(connect|app_send_link|app_signed_in|app_now)$/);
  await app.read(() => { signIn = busy = ""; draw(); refresh(); });
  await app.until("Nothing is asked", () => held.app_now?.length);
  await app.press("#do-connect");
  await app.answer("app_now");
  await app.page.waitForTimeout(100);
  assert.equal(await app.read(() => signIn), "", "The link before is offered again");
});
test("sign-in: what it needs comes first, and a link that is spent gives way to a new one", async open => {
  const app = await signIn(open);
  await app.has("#page", "GRANDE needs its own Agentic cash account.");
  await app.sentLink("https://example.com/first");
  for (const text of ["The link works once, for 15 minutes.", "An error page there is right.", "The whole address"]) await app.has("#page", text);
  await app.type("address", "half");
  assert.equal(await app.count("#do-connect .ring"), 0, "The new link looks as if it were on its way");
  await app.tap("#page .body #do-connect");
  assert.equal(await app.held("connect"), 2, "No other sign-in begins");
  await app.answer("connect", no("Another sign-in has taken over"));
  await app.link("");
  await app.page.waitForTimeout(300);
  await app.lacks("#page", /taken over/);
  await app.sentLink("https://example.com/second");
  assert.equal(await app.value("address"), "");
});
test("sign-in from an order without an answer leads back to it", async open => {
  const app = await open("unclear");
  await app.change("app_now", { status: { connected: false } });
  await app.go("home/resolve");
  await app.tap("#page a[href='#limits/connect']");
  await app.at("limits/connect");
  await app.change("app_now", { status: { connected: true } });
  await app.refresh();
  await app.at("home/resolve");
  await app.has("#do-lookUp", "Look it up");
  await app.back();
  await app.at("home");
});
test("sign-in: cancelled, brought by the phone's own browser, and too late", async open => {
  const app = await signIn(open, "paper");
  await app.sentLink("https://example.com/first");
  await app.type("address", "http://localhost:37654/callback?error=access_denied&state=3");
  await app.tap("#do-signedIn");
  await app.link("");
  const cancelled = no("The sign-in was cancelled on Robinhood's page; connect again");
  await app.answer("app_signed_in", cancelled);
  await app.has("#page", "Sign-in cancelled");
  assert.equal(await app.focus(), "page H1", "The focus is lost with the field");
  assert.equal(await app.read(() => form.address), "");
  await app.answer("connect", cancelled);
  for (const stopped of [false, true]) {
    await app.start();
    await app.sentLink(`https://example.com/other${stopped}`);
    if (stopped) await app.tap("#stop");
    await app.type("address", "half");
    await app.link("");
    await app.answer("connect", CONNECTED);
    await app.has("#do-connect", "Send link");  // Nothing waits for the address any more.
    assert.deepEqual([await app.read(() => [accounts.length, busy]), await app.count("#address")], [[1, ""], 0]);
  }
  await app.start();
  await app.sentLink("https://example.com/slow");
  await app.type("address", "half");
  await app.tap("#do-signedIn");
  await app.answer("app_signed_in", no("That is not the whole address"));
  await app.refused("address", "That is not the whole address.");
  await app.link("");
  await app.answer("connect", no("Request deadline expired"));
  await app.has("#page", "Sign-in took too long");
});
test("sign-in: neither STOP nor exit hides why it failed, or loses its own words to it", async open => {
  const app = await signIn(open, "paper");
  await app.tap("#stop");
  await app.has("#snack", "Play money stopped");
  await app.has("#do-connect", "Connecting");
  await app.answer("connect", no("The sign-in port 37654 is in use by another program"));
  await app.has("#page", "Sign-in blocked by another app");
  await app.start();
  await app.sentLink("https://example.com/closing");
  await app.type("address", "http://localhost:37654/callback?code=1&state=5");
  await app.tap("#do-signedIn");
  await app.go("settings?exit");
  await app.tap("#do-shutdown");
  await app.has("#snack", "Closed");
  for (const name of ["app_signed_in", "connect"]) await app.answer(name, no("The broker runtime is closing"));
  await app.link("");
  await app.page.waitForTimeout(300);
  await app.has("#snack", "Closed");
  await app.go("limits/connect");
  await app.lacks("#page", /closing/);
});
test("play money does not wait for a sign-in", async open => {
  const app = await signIn(open);
  await app.go("practice");
  await app.tap("#do-paperStart");
  await app.until("Play money does not start", () => paperOn() && busy !== "paperStart");
});

// ---------- Five steps, each saved or refused where it stands ----------
const AMOUNTS = ["max_exposure_usd", "max_order_usd", "max_daily_notional_usd", "max_orders", "max_daily_loss_usd"], amounts = (app, ids = AMOUNTS) => app.page.evaluate(ids => ids.map(id => document.getElementById(`f-${id}`).value), ids);
const choose = (app, id) => app.page.click(`label:has(#${id})`);
/** Leaves a step for the list, and has it all saved and reviewed. */
const review = async app => { await app.go("limits"); await app.tap("#do-review"); };

test("from the first opening to real trading", async open => {
  const app = await open("first", { size: [360, 640, 1] }), foot = "#page .foot .btn", next = async (words, leads) => { await app.has(foot, words); await app.tap(foot); await app.at(leads); };
  await app.tap("#page a[href='#limits']");
  await app.tap("#do-connect");
  await app.has("#page", "Until I press STOP, day and night");  // By night too, unless the owner says no.
  assert.deepEqual(await app.read(() => [chosenFunds(), amounts(), number()]), [[], null, ""], "Something was chosen for the owner");
  assert.equal(await app.count("#do-save,#do-review"), 0, "A setup that is not complete can be saved");
  await next("Enter the account", "limits/account");  // The button leads to the first step that is missing.
  await app.has("#page", "Step 1 of 5");
  await app.has("#f-account_number-help", "Ends 4821");
  await app.type("f-account_number", "5550004821");
  await next("Next", "limits/funds");
  await app.has("#page", "You can lose all of it.");
  await next("Next", "limits/rule");
  await app.has("#page", "No proven edge.");
  await next("Next", "limits/amounts");
  assert.deepEqual(await amounts(app), ["", "", "", "", ""]);
  assert.equal(await app.count("[name=preset]:checked"), 0);
  await next("Next", "limits/time");
  await next("Done", "limits");
  await next("Choose funds", "limits/funds");
  await choose(app, "f-TQQQ");
  await app.go("limits");
  await next("Set amounts", "limits/amounts");
  await choose(app, "do-preset-100");
  assert.deepEqual(await amounts(app), ["100", "50", "400", "10", "5"]);
  await app.go("limits");
  await next("Review", "limits/approve");
  const { document } = (await app.sent("app_setup_save")).at(-1), { scope, strategy } = document, example = await app.read(() => setup.strategies.find(({ profile }) => profile.name === "qqq_momentum").profile);
  assert.deepEqual([document.schema_version, strategy, scope.account_number, scope.allowed_symbols, scope.night, scope.expires_at], [3, example, "5550004821", ["TQQQ"], true, null]);
  assert.deepEqual(["max_spread_bps", "max_quote_age_seconds", "max_orders_per_minute"].map(name => scope[name]), [20, 8, 1]);
  await app.type("word-approve", "authorize");
  await app.tap("#do-approve");
  await app.at("home");
  await app.has("#words", "Live");
  assert.equal(await app.read(() => document.getElementById("view").scrollTop), 0);
  assert.match((await app.sent("authorize"))[0].phrase, /^AUTHORIZE [0-9a-f]{64}$/);
});
test("amounts: presets, numbers as people write them, and refusals at their fields", async open => {
  const app = await open("review", { at: "limits/amounts" }), on = () => app.page.$$eval("[name=preset]:checked", chips => chips.map(chip => chip.value));
  for (const [most, ...rest] of [["250", "125", "1,000", "10", "12.5"], ["500", "250", "2,000", "10", "25"], ["100", "50", "400", "10", "5"]]) {
    await choose(app, `do-preset-${most}`);
    assert.deepEqual([await amounts(app), await on()], [[most, ...rest], [most]]);
  }
  await app.type("f-max_orders", "2.5");
  assert.deepEqual(await on(), [], "An amount was changed, and the preset still looks chosen");
  for (const [field, text, refusal, good] of [["max_orders", "2.5", "Enter a positive whole number", "5"], ["max_daily_loss_usd", "0,500", "Enter a positive number", "1,000"], ["max_order_usd", "0.001", "Enter at least 0.01", "10"]]) {
    await app.type(`f-${field}`, text);
    await app.tap("#do-save");
    await app.refused(`f-${field}`, refusal);
    await app.type(`f-${field}`, good);
  }
  await app.type("f-max_order_usd", "500");  // More than all buys together.
  await app.go("limits");
  await app.has("#page a[href='#limits/amounts']", "Check them");
  await app.lacks("#page", /Up to \$/);  // Amounts that contradict each other are not shown as agreed.
  assert.equal(await app.count("#do-review"), 0);
  await app.go("limits/amounts");
  await app.tap("#do-save");
  await app.refused("f-max_order_usd", "Not more than Buys up to or Traded a day");
  await app.type("f-max_order_usd", "10");
  await app.tap("#do-save");
  await app.at("limits");
  await app.has("#snack", "Saved");
  await app.has("#page", "Up to $100, $10 per order");
  assert.equal((await app.sent("app_setup_save")).at(-1).document.scope.max_daily_loss_usd, 1000);
});
test("an amount that is typed during a save is kept, and not called saved", async open => {
  const app = await open("review", { at: "limits/amounts" }), saves = async () => (await app.sent("app_setup_save")).map(({ document }) => [document.scope.max_order_usd, document.scope.max_exposure_usd]);
  await app.hold(/^app_setup_save$/);
  await app.type("f-max_order_usd", "20");
  await app.tap("#do-save");
  await app.until("Nothing is saved", () => held.app_setup_save?.length);
  await app.type("f-max_exposure_usd", "90");
  await app.answer("app_setup_save");
  await app.until("The save does not end", () => !busy);
  assert.equal(await app.value("f-max_exposure_usd"), "90");
  assert.equal(await app.text("#snack"), "");
  await app.at("limits/amounts");
  await app.hold(/^$/);
  await app.tap("#do-save");
  await app.at("limits");
  await app.has("#page", "Up to $90, $20 per order");
  assert.deepEqual(await saves(), [[20, 100], [20, 90]]);
});
test("the account: the whole number of the one that is connected", async open => {
  const app = await open("first", { at: "limits" }), type = async text => { await app.go("limits/account"); await app.type("f-account_number", text); };
  await app.tap("#do-connect");
  await app.has("#page .foot", "Enter the account");
  await app.read(() => { fill([...AMOUNTS, "TQQQ"], key => key === "TQQQ" || preset(key)); });
  for (const [text, refusal] of [["5550004812", "This is not the connected account, which ends 4821"], ["4821", "Enter the whole number"], ["9990004821", "None of your accounts that allow Agentic trading has this number"]]) {
    await type(text);
    await review(app);
    await app.at("limits/account");
    await app.refused("f-account_number", refusal);
    await app.go("limits");
    await app.has("#page a[href='#limits/account']", refusal);  // The row says it as well, until something is changed.
  }
  await type("5550004821");
  await review(app);
  await app.at("limits/approve");
});
test("the strategy: only those for real money, with what past prices say, and saved exactly", async open => {
  const app = await open("review", { at: "limits/rule" }), ticks = inside => app.page.$$eval(inside, ticks => ticks.map(tick => (tick.querySelector("input") || tick).value));
  await app.until("The setup does not come", () => setup);
  const catalog = await app.read(() => setup.strategies), live = catalog.filter(rule => rule.live).map(rule => rule.profile.name);
  assert.deepEqual((await ticks("[name=strategy]")).sort(), live.sort());
  assert.deepEqual(await ticks(".pick:has(small .ic)"), catalog.filter(rule => rule.night).map(rule => rule.profile.name), "The moon stands at another strategy than those for the night");
  await choose(app, "rule-opening_breakout");
  await app.type("exact-opening_range_minutes", "90");
  await app.press("#do-save");
  await app.has(".slide .fault", "15 to 60 minutes");
  await app.at("limits/rule");
  await app.type("exact-opening_range_minutes", "60");
  await app.press("#do-save");
  await app.at("limits");
  await app.go("limits/fine");
  await app.has("#page", "0.25 to 30. Longer saves battery.");
  await app.type("f-poll_seconds", "31");
  await app.tap("#do-save");
  await app.refused("f-poll_seconds", "Enter at most 30. The rule Breakout needs two checks in each bar");
  await app.type("f-poll_seconds", "30");
  await app.go("limits");
  await app.has("#page", "Strategy Breakout, 60 min, 0.10%");
  await app.tap("#do-review");
  await app.at("limits/approve");
  await app.has("#page", "Strategy Breakout, 60 min, 0.10%");
  await app.go("limits/terms");
  await app.has("#page", "Strategy Breakout, 60 min, 0.10%");
  await app.has("#page", "This rule has not been tested with your settings.");  // Changed settings do not borrow the words of the tested ones.
  await app.lacks("#page", /steady holding/);
  const { profile } = catalog.find(rule => rule.profile.name === "opening_breakout");
  assert.deepEqual((await app.sent("app_setup_save")).at(-1).document.strategy, { ...profile, parameters: { ...profile.parameters, opening_range_minutes: 60 } });
});
test("the night: on by default, off for a rule that cannot, and the owner's own choice is kept", async open => {
  const app = await open("review", { at: "limits/time" }), night = () => app.page.isChecked("#f-night"), saved = async () => (await app.sent("app_setup_save")).at(-1).document.scope.night;
  const rule = async name => { await app.go("limits/rule"); await choose(app, `rule-${name}`); await app.tap("#do-save"); await app.at("limits"); await app.go("limits/time"); };
  for (const text of ["4:00 PM to 9:30 AM", "Whole shares at a fixed price.", "Day and night share your limits.", "Past prices showed no extra gain at night."]) await app.has("#page", text);
  assert.equal(await night(), true);
  await rule("opening_breakout");
  await app.has("#page", "Only with Recent move");
  assert.deepEqual([await night(), await app.page.getAttribute("#f-night", "aria-disabled"), await saved()], [false, "true", false]);
  await app.go("limits");
  await app.has("#page a[href='#limits/time']", "only in the day");
  await rule("qqq_momentum");  // Turned off with the rule, not by the owner: it comes back.
  assert.deepEqual([await night(), await saved()], [true, true]);
  await app.go("limits/amounts");
  await app.has("#page .note", "At night one SQQQ costs $14.02");  // Of which $10 per order buys none.
  await app.go("limits");
  await app.go("limits/time");
  await choose(app, "f-night");
  await app.tap("#do-save");
  await app.at("limits");
  await rule("opening_breakout");
  await rule("qqq_momentum");  // Turned off by the owner: it stays off.
  assert.deepEqual([await night(), await saved()], [false, false]);
  await app.go("limits/amounts");
  await app.lacks("#page", /At night/);
  await review(app);
  await app.has("#page .risks", "Only in the day.");
  await app.lacks("#page", /At night|8 PM/);
});
test("the time: until STOP, until the close, an hour, or any other", async open => {
  const app = await open("review", { at: "limits/time" }), way = () => app.page.$$eval("[name=ends]:checked", ways => ways.map(way => way.value)), row = "#page a[href='#limits/time']";
  for (const [ends, words] of [["never", "Until I press STOP, day and night"], ["hour", "Until 10:42 AM"], ["close", "Until 4:00 PM"]]) {
    await choose(app, `do-ends-${ends}`);
    assert.deepEqual(await way(), [ends]);
    await app.go("limits");
    await app.has(row, words);
    await app.go("limits/time");
  }
  await app.tap("#other summary");
  await app.type("f-expires_at", "2021-01-05T10:00");
  assert.deepEqual(await way(), []);
  await app.go("limits");
  await app.has(row, "Time is over");
  assert.equal(await app.count("#do-review"), 0);
});
test("fine limits go back to the preset, and the pause can end by itself", async open => {
  const app = await open("review", { at: "limits/fine" }), row = "#page a[href='#limits/fine']";
  await choose(app, "do-recovery-days");
  await app.type("f-loss_recovery_delay", "3");
  await app.go("limits");
  await app.has(row, "Changed");
  await review(app);
  await app.at("limits/approve");
  await app.go("limits/terms");
  await app.has("#page", "Buys again After 3 days");
  await app.go("limits/fine");
  await app.tap("#do-fine");
  await app.go("limits");
  await app.has(row, "Preset");
});
test("what was typed survives Back and other places", async open => {
  const app = await open("setup", { at: "limits/amounts" });
  await app.type("f-max_exposure_usd", "321");
  await app.tap("#do-leave");
  await app.at("limits");
  await app.go("practice");
  await app.go("limits/amounts");
  assert.equal(await app.value("f-max_exposure_usd"), "321");
});
test("a rule that may not trade, or has changed, is not approved again unseen", async open => {
  for (const [scene, words] of [["paperonly", "Two averages is only for play money"], ["outdated", "Yours has changed"]]) {
    const app = await open(scene);
    await app.has("#page a[href='#limits/rule']", words);
    assert.equal(await app.count("#do-save,#do-review"), 0);
    await app.tap("#page .foot .btn");
    await app.at("limits/rule");
    assert.equal(await app.count("[name=strategy]:checked,#rule-ema_momentum"), 0);
    await choose(app, "rule-qqq_momentum");
    await app.go("limits");
    await app.has("#page", "Strategy Recent move, 120 min, 0.30%");
    await review(app);
    await app.at("limits/approve");
    assert.deepEqual((await app.sent("app_setup_save")).at(-1).document.strategy, await app.read(() => setup.strategies.find(({ profile }) => profile.name === "qqq_momentum").profile));
  }
});
test("a setup that cannot be read says so until another one is saved", async open => {
  const app = await open("review");
  await app.change("app_setup_read", { damaged: true });
  await app.read(() => { setup = undefined; refresh(true); });
  await app.has("#page", "Setup unreadable. Set your limits again.");
  await app.change("app_setup_read", null);
  await app.go("limits/account");
  await app.change("app_setup_read", {});
  await app.tap("#do-save");
  await app.at("limits");
  await app.lacks("#page", /unreadable/);
});
test("STOP leaves the limits that were saved", async open => {
  const app = await open("watching", { at: "limits" });
  await app.tap("#page a[href='#limits?change']");
  await app.has("#dialog", "This stops trading.");
  await app.tap("#do-change");
  await app.has("#page .foot", "Review");
  assert.equal(await app.stops(), 1);
  await app.has("#page", "Up to $100, $10 per order");
});

// ---------- The approval ----------
const TERMS = ["Account 4821 TQQQ, SQQQ", "Buys up to $100", "Per order $10", "Traded a day $200", "Orders a day 5", "Loss limit $5", "Strategy Recent move, 120 min, 0.30%", "Starts Now", "Ends 4:00 PM"];
const ALWAYS = ["You can lose all of it. No proven edge.", "STOP does not sell.", "The loss limit only stops buying.", "Only this device may trade."];
const NIGHT = ["Day and night. At night whole shares at a fixed price; past prices showed no extra gain.", "If GRANDE is cut off, a night order can stay open until 8 PM New York."];
for (const size of [[360, 640, 1], [412, 892, 1], [360, 780, 1], [320, 568, 2], [740, 360, 1], [800, 1200, 1]]) test(`the approval names everything before its word at ${size.join(" x ")}`, async open => {
  const app = await open("approve", { size });
  for (const text of TERMS) await app.has("#page", text);
  for (const text of [...ALWAYS, ...NIGHT, "At night one SQQQ costs $14.02 (9:42 AM). $10 per order buys nothing then."]) await app.has("#page .risks", text);
  const found = await app.read(() => {
    const box = selector => document.querySelector(selector).getBoundingClientRect(), inside = selector => { const { top, bottom } = box(selector); return top >= 0 && bottom <= document.getElementById("session").getBoundingClientRect().top + 1 || top >= 0 && bottom <= innerHeight; };
    return [document.querySelector(".risks").compareDocumentPosition(document.getElementById("word-approve")) & Node.DOCUMENT_POSITION_FOLLOWING, inside(".risks") && inside("#word-approve") && inside("#do-approve")];
  });
  assert.ok(found[0], "The word stands before what it is for");
  if (size[1] === 640 || size[1] === 892) assert.ok(found[1], "What is approved, its word and the button are not in one window");
});
test("the approval takes the word alone, in any letters", async open => {
  const app = await open("approve"), authorized = () => app.sent("authorize");
  for (const wrong of ["", "AUTHORIZ", "AUTHORIZE IT", "APPROVE"]) {
    await app.type("word-approve", wrong);
    await app.press("#do-approve");
    await app.refused("word-approve", "Type AUTHORIZE.");
  }
  assert.deepEqual(await authorized(), []);
  await app.type("word-approve", " authorize ");
  assert.equal(await app.read(() => getComputedStyle(document.getElementById("word-approve")).textTransform), "uppercase");
  await app.page.waitForTimeout(2300);  // A round of reading takes away neither what was typed nor the focus.
  assert.deepEqual([await app.value("word-approve"), await app.focus()], [" authorize ", "page INPUT word-approve"]);
  await app.resize([780, 360, 1]);  // The phone is turned.
  assert.equal(await app.value("word-approve"), " authorize ");
  await app.tap("#page a[href='#limits/terms']");
  for (const text of ["Strategy Recent move, 120 min, 0.30%", "Ten years of prices showed no clear advantage", "The loss limit only blocks buying", "Only one device may trade an account", "Neither STOP nor the end of the approval sells anything."]) await app.has("#page", text);
  await app.tap("#full summary");
  assert.match((await app.text("#full p:last-child")).replace(/\s/g, ""), /^[0-9a-f]{64}$/);
  await app.back();
  await app.at("limits/approve");
  assert.equal(await app.value("word-approve"), " authorize ");
  await app.tap("#do-approve");
  await app.at("home");
  await app.has("#words", "Live");
  const [{ phrase, withdraw_earlier }] = await authorized(), [{ scope_digest }] = await app.sent("start");
  assert.deepEqual([phrase, withdraw_earlier], [`AUTHORIZE ${scope_digest}`, false]);
  assert.match(scope_digest, /^[0-9a-f]{64}$/);
  await app.lacks("#page", /Review again/);
});
test("the approval says what else is so", async open => {
  const app = await open("review"), risks = "#page .risks", again = async change => { await app.change("review", change); await review(app); await app.at("limits/approve"); };
  await again({ can_buy: false });
  await app.has(risks, "The loss limit only stops buying. No daily limit stops a sale.");
  await app.has(risks, "It buys nothing before it ends.");
  await again({ can_buy: false, expires_at: null });
  await app.has(risks, "It buys nothing.");
  await app.has("#page", "Ends When I press STOP");
  await again({ replaces_approval: true });
  await app.has(risks, "Replaces your earlier approval.");
  await app.type("word-approve", "AUTHORIZE");
  await app.tap("#do-approve");
  await app.at("home");
  assert.equal((await app.sent("authorize"))[0].withdraw_earlier, true);
});
test("an approval under the pause of a loss says that nothing is bought, until the pause is cleared", async open => {
  const app = await open("paused"), risks = "#page .risks", reviewed = async () => { await review(app); await app.at("limits/approve"); };
  await app.tap("#stop");
  await app.has("#snack", "Stopped");
  await app.go("limits/time");
  await choose(app, "do-ends-close");
  await reviewed();
  await app.has(risks, "It buys nothing before it ends.");
  assert.equal(await app.read(async () => (await ask("recovery_ack")).recovery_pause_cleared), true);
  await reviewed();
  await app.lacks(risks, /before it ends/);
});
test("a review stands beside an answer that was asked for before it", async open => {
  const app = await open("review");
  await app.has("#page .foot", "Sends no order.");
  await app.go("limits/approve");
  await app.has("#page", "Review first.");
  await app.lacks("#page", /Changed/);
  await app.go("limits");
  const before = await app.read(() => ask("app_now", { device }));
  await app.hold(/^app_now$/);
  await app.read(() => { refresh(); });
  await app.until("Nothing is asked", () => held.app_now?.length);
  await app.tap("#do-review");
  await app.at("limits/approve");
  await app.hold(/^$/);
  await app.answer("app_now", { ok: true, result: before });
  await app.until("It is still busy", () => !busy);
  await app.has("#page", "AUTHORIZE");
  await app.lacks("#page", /Review again|Review first/);
});
test("an approval that has become old asks for another review", async open => {
  const app = await open("approve");
  await app.type("word-approve", "AUTHORIZE");
  await app.change("start", { refusal: "The broker generation changed after the review" });
  await app.tap("#do-approve");
  await app.has("#page", "Changed. Review again.");
  assert.equal(await app.count("#word-approve,#do-approve"), 0);
  await app.has("#page .foot", "Review");
});
test("Android's battery setting stands in the place of the word", async open => {
  const app = await open("restricted");
  await app.has("#page", "Account 4821");  // What is approved is named beside the warning.
  await app.has("#page", "Battery restricted");
  assert.equal(await app.count("#word-approve"), 0);
  await app.change("app_device", { battery_restricted: false });  // The page does not know it yet: the engine refuses, and its whole text can be read.
  await app.refresh();
  await app.type("word-approve", "AUTHORIZE");
  await app.tap("#do-approve");
  await app.has("#page .note", "Battery setting blocks GRANDE");
  await app.tap("#page .note summary");
  await app.has("#page .note", "battery setting for GRANDE Alpha is Restricted");
  await app.change("app_device", {});
  await app.refresh();
  await app.has("#page", "Battery restricted");
  await app.tap("#do-battery");
  await app.until("The word does not come back", () => document.getElementById("word-approve"));
});
test("real money and play money never share a page", async open => {
  const play = await open("paper"), real = await open("holding"), all = await play.read(() => [...Object.keys(PAGES)]);
  for (const place of all.filter(name => !/^(practice|limits\/(connect|rule)|limits$|settings)/.test(name))) { await play.go(place); await play.lacks("#page", /(?<!More in )Practice|\$1,000|DEMO-STOCK/); }
  for (const place of ["practice", "practice/rule"]) { await real.go(place); await real.lacks("#page", /1,281|20\.62|4821/); }
  for (const place of ["home", "practice"]) { await play.go(place); assert.equal(await play.read(() => getComputedStyle(document.getElementById("session")).backgroundColor), "rgb(255, 255, 255)", place); }
});
