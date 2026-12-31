// The page as its owner uses it: the four places, Back, STOP, what Home says of each trouble, orders and results, and play money.
const assert = require("node:assert/strict"), fs = require("node:fs"), path = require("node:path"), { test, python } = require("./page.js");

const SIZES = [[412, 892, 1], [360, 640, 1], [320, 568, 2], [892, 412, 1], [800, 1200, 1]], ZONE = "America/Los_Angeles";
/** The same walk in a phone, a small one, one with large text, one on its side and a tablet. */
const everywhere = (name, job, sizes = SIZES) => { for (const size of sizes) test(`${name} at ${size.join(" x ")}`, open => job((scene, more) => open(scene, { size, zone: ZONE, ...more }), size)); };
const gone = (app, selector) => app.until(`${selector} is still there`, selector => !document.querySelector(selector), selector);
const focus = (app, what) => app.until(`The focus is not on ${what}`, what => { const node = document.activeElement; return `${node.closest("#dialog,#sheet,#page,#nav,#session")?.id} ${node.nodeName} ${node.getAttribute("href") || node.id}`.trim() === what; }, what).catch(async error => assert.fail(`${error.message}, but on ${await app.focus()}`));

// ---------- The frame: four places, sheets and dialogs over them, and Back ----------
everywhere("the four places", async open => {
  const app = await open("holding"), current = () => app.page.$$eval("#nav [aria-current]", links => links.map(link => link.getAttribute("href")));
  assert.deepEqual(await app.page.$$eval("#nav a:not(.rail)", links => links.map(link => link.innerText.trim())), ["Home", "Activity", "Practice", "Limits"]);
  for (const [place, title] of [["activity", "Activity"], ["practice", "Practice"], ["limits", "Limits"], ["home", "Live 4821"]]) {
    await app.tap(`#nav a[href="#${place}"]`);
    await app.at(place);
    assert.equal(await app.text("#page h1"), title);
    assert.deepEqual(await current(), [`#${place}`]);
    await focus(app, "page H1");
  }
  for (const place of ["limits", "practice", "activity", "home"]) { await app.back(); await app.at(place); }
  await app.tap("[href='#settings']:visible");
  await app.at("settings");
  await app.back();
  await app.at("home");
  assert.equal(await app.stops(), 0, "Going about stops the trading");
});
everywhere("Back closes the dialog, then the sheet, then the page", async open => {
  const app = await open("holding"), row = '#page a[href="#limits/terms"]', withdraw = '#page a[href="#limits/terms?withdraw"]';
  await app.go("limits");
  await app.tap(row);
  await focus(app, "page H1");
  await app.tap(withdraw);
  await focus(app, "dialog H2");
  await app.back();
  await app.at("limits/terms");
  await gone(app, "#dialog h2");
  await focus(app, "page A #limits/terms?withdraw");
  await app.tap("#do-leave");
  await app.at("limits");
  await focus(app, "page A #limits/terms");
  await app.go("home");
  await app.tap('#page a[href="#home/hold/TQQQ"]');
  await app.back();
  await app.at("home");
  await gone(app, "#sheet h2");
  assert.equal(await app.stops(), 0);
});
everywhere("a sheet takes the focus, keeps it and gives it back", async (open, [width, height]) => {
  const app = await open("holding"), row = '#page a[href="#home/hold/TQQQ"]', covered = () => app.page.getAttribute("#view", "aria-hidden");
  const lift = async () => { await app.tap(row); await focus(app, "sheet H2"); }, closed = async how => { await gone(app, "#sheet h2"); await focus(app, "page A #home/hold/TQQQ"); assert.equal(await covered(), "false", how); };
  await lift();
  assert.equal(await covered(), "true");
  for (let i = 0; i < 20; i++) { await app.page.keyboard.press("Tab"); assert.match(await app.focus(), /^(sheet|session|undefined)/); }
  await app.page.keyboard.press("Escape");
  await closed("Escape");
  await lift();
  await app.tap("#do-leave-sheet");
  await closed("Close");
  if (height < 480) return;  // There the sheet is as large as the window.
  await lift();
  await app.page.mouse.click(width - 6, 6);
  await closed("a tap beside it");
});
test("a sheet follows the finger on its grip", async open => {
  const app = await open("holding"), finger = await app.page.context().newCDPSession(app.page), touch = (type, y) => finger.send("Input.dispatchTouchEvent", { type, touchPoints: y ? [{ x: 200, y }] : [] });
  const drag = async by => {
    const { y } = await app.page.locator("#sheet .grip").boundingBox();
    await touch("touchStart", y + 5);
    for (const part of [.3, .6, 1]) await touch("touchMove", y + 5 + by * part);
    await touch("touchEnd");
  };
  await app.go("home/session");
  await drag(30);  // Not far enough: it stays.
  await drag(-60);
  await app.until("It does not grow", () => document.documentElement.classList.contains("tall"));
  assert.equal(await app.count("#sheet h2"), 1);
  await drag(120);
  await app.at("home");
  assert.equal(await app.stops(), 0);
});
test("a message goes by itself", async open => {
  const app = await open("holding");
  await app.read(() => say("Saved"));
  await app.has("#snack", "Saved");
  await gone(app, "#snack p");
});
test("the words of the bar open what runs, from every place", async open => {
  for (const [scene, place, leads] of [["holding", "home", "home/session"], ["holding", "activity", "home/session"], ["holding", "limits/terms", "home/session"], ["paper", "home", "practice"], ["paper", "settings", "practice"]]) {
    const app = await open(scene);
    await app.go(place);
    await app.tap("#do-session");
    await app.at(leads);
  }
});
test("every address opens by itself and can be left", async open => {
  const { read } = await open("holding");
  for (const address of await read(() => [...Object.keys(PAGES), ...Object.keys(SHEETS)])) {
    const app = await open("holding", { at: address }), before = await app.read(() => location.hash);
    await app.lacks("#sheet", /Cannot be shown/);
    await app.lacks("#page", /Cannot be shown/);
    const up = await app.page.$("#do-leave-sheet") || await app.page.$("#do-leave");
    if (up) {
      await up.click();
      await app.until(`${address} cannot be left`, before => location.hash !== before, before);
    }
    await app.context.close();  // Dozens of open pages would each go on drawing.
  }
});
test("the arrow leads up where nothing lies before the page", async open => {
  for (const [address, up] of [["limits/terms", "limits"], ["home/hold/TQQQ", "home"], ["activity/results", "activity/results"], ["settings", "home"], ["limits/terms?withdraw", "limits/terms"]]) {
    const app = await open("holding");
    await app.page.evaluate(address => { history.back = () => {}; location.replace(`#${address}`); }, address);
    await app.at(address);
    if (address !== up) await app.tap(await app.count("#do-leave-dialog") ? "#do-leave-dialog" : await app.count("#do-leave-sheet") ? "#do-leave-sheet" : "#do-leave");
    await app.at(up);
  }
});
test("addresses of the page before lead to the new ones, an unknown one to Home", async open => {
  for (const [old, now, scene = "holding"] of [["today", "home"], ["today/details", "home/session"], ["today/resume", "home/resume", "interrupted"], ["today/order", "home/resolve", "uncertain"], ["trades", "activity/results"], ["paper", "practice"], ["live", "limits"],
    ["live/details", "limits/terms"], ["live/more", "limits/fine"], ["live/connect", "limits/connect", "first"], ["live/address", "limits/connect", "first"], ["live/approve", "limits/approve", "approve"]]) await (await open(scene, { at: old })).at(now);
  await (await open("holding", { at: "nowhere/at/all" })).has("#page h1", "Live 4821");
});
test("paper colours only in Practice", async open => {
  const app = await open("holding");
  for (const [place, paper] of [["home", false], ["practice", true], ["practice/rule", true], ["limits", false], ["settings", false]]) { await app.go(place); assert.equal(await app.read(() => document.documentElement.classList.contains("paper")), paper, place); }
});

// ---------- STOP ----------
const SURFACES = { "a page": ["home"], "a page that was scrolled": ["limits/terms", app => app.read(() => { document.getElementById("view").scrollTop = 1e6; })], "a sheet": ["home/session"], "a dialog": ["limits/terms?withdraw"], "a message": ["home", app => app.read(() => say("Approval withdrawn. No order was cancelled."))] };
everywhere("STOP stops over everything", async open => {
  for (const what in SURFACES) for (const [x, y] of [[.5, .5], [.05, .18]]) {
    const app = await open("holding"), [place, prepare] = SURFACES[what];
    await app.go(place);
    await prepare?.(app);
    const box = await app.page.locator("#stop").boundingBox();
    await app.page.mouse.click(box.x + box.width * x, box.y + box.height * y);
    assert.equal(await app.stops(), 1, `STOP over ${what} is not reached at ${x}, ${y}`);
    await app.until(`STOP over ${what} does not stop`, () => status.running === false && !told.live);
    await app.has("#snack", "Stopped. Sent orders can still fill.");
    await app.context.close();
  }
}, SIZES.slice(0, 4));
test("STOP goes out before anything is drawn, and the bar follows at once", async open => {
  const app = await open("holding");
  await app.hold(/^stop$/);
  // The page cannot even make a node any more: STOP goes out all the same.
  assert.equal(await app.read(() => { const make = document.createElement; document.createElement = () => { throw Error("fixture"); }; document.getElementById("stop").click(); document.createElement = make; return sent.filter(({ operation }) => operation === "stop").length; }), 1);
  await app.refresh();  // The engine still says "Live". It has not heard of STOP.
  await app.has("#words", "Stopping");
  await app.has("#words", "Orders can still fill");
  await app.lacks("#page", /Live/);
  assert.equal(await app.count("#stop.busy"), 1);
  await app.answer("stop");
  await app.has("#words", "Stopped");
  await app.until("There is still something to stop", () => document.getElementById("stop").hidden);
  await app.has("#page", "Nobody is watching");
});
test("STOP before the first answer, and with nothing to draw on", async open => {
  const app = await open("holding", { ready: false });
  await app.until("The page has no STOP", () => typeof ask === "function" && window.holds);
  await app.tap("#stop");
  assert.equal(await app.stops(), 1);
  await app.until("STOP has no effect", () => told && status.running === false);
});
/** The status when the engine does not answer and its records tell of nothing that runs, in the place of its last answer. */
const silence = (status, last, change = {}) => {
  Object.assign(last, status);
  for (const name in status) delete status[name];
  Object.assign(status, { worker_reachable: false, absent: false, idle: false, running: null, connected: null, control_record: "available", local_stop_recorded: false, recorded_running: false }, change);
};
test("STOP stays while nobody can say whether anything runs", async open => {
  for (const [scene, change, words, says] of [
    ["connected", {}, "May still trade No answer", { home: "No contact GRANDE does not answer.", limits: "Press STOP first.", practice: "No contact." }],
    ["connected", { control_record: "unavailable", control_error: "Disk fault" }, "May still trade Records unreadable", { home: "It may still trade. Check Robinhood.", limits: "Press STOP first.", practice: "Records unreadable." }],
    ["connected", { control_record: "unchecked" }, "May still trade", { home: "GRANDE Alpha", limits: "Press STOP first." }],  // Python has no line for this.
    ["paper", {}, "Play money, no answer", { home: "The play money run does not answer.", practice: "No contact The play money run does not answer." }],
  ]) {
    const app = await open(scene);
    await app.real((status, last) => silence(status, last, change));
    for (const place in says) {
      await app.go(place);
      await app.has("#words", words);
      assert.deepEqual(await app.read(() => [...Look.layout(), ...Look.stop()]), [], `${scene}, ${place}`);
      await app.has("#page", says[place]);
      assert.equal(await app.count("#do-paperStart:not([aria-disabled]),#do-review:not([aria-disabled]),#do-connect:not([aria-disabled])"), 0, `${place}: something new can begin`);
    }
  }
});
test("STOP stands and works though neither its words nor the page can be drawn", async open => {
  const app = await open("holding");
  await app.read(() => { root.classList.remove("on"); PAGES.home = bar = () => { throw Error("fixture"); }; draw(); });
  await app.has("#page h1", "Cannot be shown");
  await app.tap("#stop");
  assert.equal(await app.stops(), 1);
});
test("STOP answers for what ran", async open => {
  for (const [scene, words] of [["held", "Nothing was running"], ["interrupted", "Stopped. Check Robinhood."], ["paper", "Play money stopped"], ["holding", "Stopped. Sent orders can still fill."], ["nightorder", "Stopped. Sent orders can still fill."]]) {
    const app = await open(scene);
    await app.read(() => DO.stop());  // Where nothing runs the page has no STOP, but the shell or another tap may still send it.
    await app.has("#snack", words);
    await app.judge(`${scene}, STOP`);
  }
});
test("STOP during the review, the approval and the start wins", async open => {
  const app = await open("approve");
  await app.hold(/^(start|stop)$/);
  await app.type("word-approve", "AUTHORIZE");
  await app.tap("#do-approve");
  await app.has("#words", "Live, starting");
  await app.until("Nothing starts", () => held.start?.length);
  await app.tap("#stop");
  for (const name of ["start", "stop", "stop"]) await app.answer(name);  // The start was accepted while STOP was on its way: a second STOP ends it.
  await app.until("The start outlives STOP", () => !busy && status.running === false && !told.live);
  await app.lacks("#page", /Live/);
  const early = await open("approve");
  await early.hold(/^(authorize|stop)$/);
  await early.type("word-approve", "AUTHORIZE");
  await early.tap("#do-approve");
  await early.until("Nothing is approved", () => held.authorize?.length);
  await early.tap("#stop");
  for (const name of ["authorize", "stop"]) await early.answer(name);
  await early.until("STOP does not end", () => !busy && !underway);
  assert.deepEqual(await early.sent("start"), [], "A start goes out after STOP");
  const play = await open("first", { at: "practice" });
  await play.read(() => { document.getElementById("do-paperStart").click(); DO.stop(); });  // The same with play money.
  await play.until("Play money outlives STOP", () => sent.filter(({ operation }) => operation === "stop").length === 2 && !busy && !paperOn());
});
test("STOP without an answer from the engine", async open => {
  const app = await open("noanswer");
  await app.has("#words", "May still trade");
  assert.equal(await app.count("[href='#home/resume'],#do-resume"), 0);
  await app.go("limits");
  await app.has("#page", "Press STOP first.");
  await app.tap("#stop");
  await app.go("home");
  await app.has("#page", "STOP not confirmed");
  await app.go("home/trouble");
  await app.has("#sheet", "STOP is saved and blocks new orders, but orders that were sent can still fill.");
  await app.judge("STOP without an answer");
  assert.equal(await app.page.getAttribute("#stop", "aria-label"), "STOP. The state is not known");
});
test("one late answer is no alarm, a second one is", async open => {
  const app = await open("holding");
  await app.read(() => { SECONDS.app_now = .2; changed.app_now = { lost: true }; refresh(true); });
  await app.until("The answer is not late", () => missed);
  await app.has("#words", "Live, holds TQQQ");
  await app.has("#words", "May still trade");
  await app.has("#page", "0.251 TQQQ held.");
  assert.match(await app.text("#page .value"), /\$1,281\.64/);
  await app.has("#page .result", "at 12:50 PM");  // What was known at last stays, with its time.
  await app.has("#page", "paid $20.00");
  assert.deepEqual(await app.read(() => { const { mode, veil } = document.getElementById("sky").view; return [mode, veil]; }), ["gone", true]);
  assert.equal(await app.page.getAttribute("#stop", "aria-label"), "STOP. The state is not known");
  await app.read(() => { changed.app_now = {}; refresh(true); });
  await app.has("#words", "Live, holds TQQQ");
});
test("STOP that fails says so, stays and works again", async open => {
  const app = await open("stopfailed"), before = await app.stops();
  await app.has("#words", "STOP failed");
  await app.has("#words", "Press again");
  await app.has("#page", "It may still trade.");
  await app.go("home/trouble");
  await app.has("#sheet", "Use the Robinhood app now.");
  await app.go("home");
  await app.tap("#stop");
  assert.equal(await app.stops(), before + 1);
  await app.has("#words", "STOP failed");
});
test("while the engine starts nobody is alarmed, and STOP does not fail before anything ran", async open => {
  const app = await open("first");
  assert.deepEqual(await app.read(async () => {
    const wait = seconds => new Promise(done => setTimeout(done, seconds * 1e3)), seen = [];
    changed.app_now = { lost: true };
    for (const starting of [true, false]) {
      changed.app_device = { starting };
      told = known = reading = undefined;
      refresh();
      await wait(.4);
      for (const { fail } of waiting.values()) fail(Error("GRANDE's engine did not answer in time"));  // As after minutes behind another app.
      await wait(.1);
      seen.push(known?.words);
    }
    changed.app_device = { starting: true };
    device = { ...device, starting: true };
    told = known = reading = undefined;
    changed.stop = { lost: true };  // A slow phone takes long to start Python, but its own record answers.
    changed.app_stop_fallback = { refusal: "Nothing was running" };
    end("stop", () => "");
    for (const { fail } of waiting.values()) fail(Error("GRANDE's engine did not answer in time"));
    await wait(.3);
    return [...seen, failed, document.getElementById("snack").innerText.trim()];
  }), [undefined, "May still trade", "", "Nothing was running"]);
});
test("without the shell the page says so and shows no data", async open => {
  const app = await open("first", { file: "index.html", ready: false });
  await app.has("#words", "May still trade");
  await app.has("#page", "Close and open the app");
  await app.page.click("#page .note summary");
  await app.has("#page .note", "This page cannot reach GRANDE's engine. Close the app and open it again");
  await app.lacks("body", /Demo|made up|4821|\$\d/);
  await app.page.setViewportSize({ width: 360, height: 150 });
  await app.tap("#stop");
  await app.has("#words", "STOP failed");
  assert.deepEqual(await app.read(() => Look.stop()), []);
  await app.page.setViewportSize({ width: 360, height: 780 });
  await app.go("home/trouble");
  await app.has("#sheet", "Use the Robinhood app now.");
});

// ---------- Home, and what stands behind it ----------
/** What a situation says at a place, with the box: `sheet` where it is one. scenes.js compares the bar and the troubles themselves with Python's. */
const SAYS = {
  collecting: { home: ["Nothing held 16 of 30 Minutes of prices First buy possible 10:00 AM"], "home/session": ["Signal Collecting 30 minutes of prices"] },
  waiting: { home: ["Nothing held 16 min Can buy from 10:31 AM"], "home/session": ["Strategy Breakout, 60 min, 0.10%"] },
  nottoday: { home: ["Nothing held No buying today Missed part of the opening range"], "home/session": ["It buys nothing before the approval ends"] },
  lasthour: { home: ["Nothing held 3 h 51 min Can buy from 3:31 PM"], "home/session": ["Strategy Day's move, 0.36%"] },
  watching: { home: ["Nothing held QQQ +0.17% since 9:40 AM Buys SQQQ −0.30% Buys TQQQ +0.30%"], "home/session": ["Last check 11:40 AM. Nothing to buy or sell", "Ends 4:00 PM", "Holds $0 of $100", "Orders 0 of 5"] },
  noprices: { home: ["No QQQ prices No buying yet."] },
  kept: { home: ["TQQQ 0.1269 shares $10.05", "Sells by 11:52 AM"], "home/session": ["No signal, still holding: TQQQ is sold after 90 minutes without one"] },
  cash: { home: ["Bought TQQQ 10:11 AM $20.00"], "activity/results": ["GRANDE −$0.09"] },
  sold: { home: ["Sold TQQQ 12:56 PM $20.19 +$0.19", "Nothing held QQQ −0.90% since 11:52 AM Buys TQQQ +0.30%"], "activity/results": ["GRANDE +$0.19", "Too few trades to judge."] },
  firstbuy: { "activity/results": ["No result yet It comes with the first sale.", "TQQQ 0.251 shares"] },
  stalled: { home: ["No checks For 20 minutes. Nothing is sold meanwhile.", "paid $20.00"], "home/trouble": ["The loss can grow. If this lasts, use the Robinhood app."] },
  over: { home: ["Approved time is over Nobody manages 0.251 TQQQ. Approve again"] },
  held: { home: ["Nobody is watching 0.251 TQQQ still held.", "Approve again"], "home/trouble": ["A new approval manages it again.", "If you sell it yourself"] },
  rests: { home: ["TQQQ Rests until tomorrow 9:30 AM $103.15"], "home/hold/TQQQ": ["Can be sold from tomorrow 9:30 AM", "Sells when QQQ turns", "STOP does not sell it."] },
  weekend: { home: ["at Fri 7:59 PM", "Market closed Opens Mon 8:00 PM", "paid $20.00"] },
  night: { home: ["Market open at night until 9:30 AM."], "home/session": ["Ends When I press STOP"] },
  nightorder: { home: ["Buying 7 SQQQ Waits until 12:36 AM $98.70"], activity: ["Open Buying 7 SQQQ"] },
  nightcancel: { home: ["Buying 7 SQQQ Being cancelled"] },
  nightheld: { "home/hold/SQQQ": ["Worth $101.33", "Bought 12:35 AM", "Sells when QQQ turns, else 9:30 AM"] },
  nightstays: { home: ["Night order still open Cancel it in the Robinhood app. Open Robinhood"] },
  nightopen: { home: ["An order may still be open Until 8:00 PM. Cancel it in the Robinhood app.", "Open Robinhood", "Can fill until 8:00 PM"], "home/trouble": ["night order to buy 7 SQQQ at $14.10", "Approve again"] },
  elsewhere: { home: ["Left in another account 0.3282 TQQQ still held.", "Nothing held"] },
  battery: { home: ["Android may stop checks Alarms are off Allow checks"], settings: ["Battery May stop checks", "Alarms Off"] },
  holding: { "home/hold/TQQQ": ["Worth $20.64", "Gain +$0.64", "Shares 0.251", "Paid $20.00", "Price $82.21 at 12:50 PM", "Bought 10:17 AM", "Can be sold any time"] },
};
for (const scene in SAYS) test(`what ${scene} says`, async open => {
  const app = await open(scene, { at: "home" });
  for (const place in SAYS[scene]) {
    await app.go(place);
    for (const text of SAYS[scene][place]) await app.has(await app.count("#sheet h2") ? "#sheet" : "#page", text);
  }
});
test("elsewhere the first level has the phone's own time, and the details have both", async open => {
  const app = await open("holding", { zone: ZONE });
  await app.has("#page .scale", "6:30 AM QQQ +1.60% 1:00 PM");
  await app.has("#page", "Bought TQQQ 7:17 AM");
  await app.lacks("#page", /New York/);
  for (const [place, text] of [["home/session", "Ends 1:00 PM, 4:00 PM New York"], ["home/session", "Time 9:50 AM, 12:50 PM New York"], ["home/hold/TQQQ", "Bought 7:17 AM, 10:17 AM New York"], ["limits/terms", "Starts 6:30 AM, 9:30 AM New York"]]) {
    await app.go(place);
    await app.has(/limits/.test(place) ? "#page" : "#sheet", text);
  }
});
test("the page follows the phone into another time zone", async open => {
  const app = await open("holding");
  assert.deepEqual(await app.read(async () => {
    const now = () => clock(Date.UTC(2026, 0, 5, 12)).replace(/\s/, " "), { DateTimeFormat } = Intl, before = now();
    Intl.DateTimeFormat = function (tongue, parts) { return new DateTimeFormat(tongue, { ...parts, timeZone: parts.timeZone || "Asia/Tokyo" }); };
    await refresh(true);
    return [before, now()];
  }), ["7:00 AM", "9:00 PM"]);
});

test("figures have their time, or are not there", async open => {
  const app = await open("holding"), value = "#page .value", result = "#page .result", row = '#page a[href="#home/hold/TQQQ"]';
  await app.has(value, "$1,281.64");
  await app.lacks(value, / at /);
  await app.alter(status => { const { money } = status, old = ago(money.value_at, 20); money.value_at = money.marked_at = old; for (const symbol in money.prices) money.prices[symbol][1] = old; });
  await app.has(result, "at 12:30 PM");  // Now the last figure is old, and the holding has no price of now.
  await app.has(row, "paid $20.00");
  await app.lacks(row, /20\.62|0\.62/);
  await app.alter(status => { status.money = { account: status.money.account, prices: {} }; });
  assert.equal(await app.count(value), 0, "A value from nowhere");
  await app.has(row, "paid $20.00");
  await app.lacks("#page", /1,281|20\.62|NaN|null|undefined/);
});
test("no figure of another account", async open => {
  const app = await open("holding");
  await app.alter((status, last) => { status.money.account = "5550009999"; last.money = status.money; });
  assert.equal(await app.count("#page .value"), 0);
  await app.lacks("#page", /1,281/);
  for (const place of ["home/session", "limits", "settings"]) { await app.go(place); await app.lacks("body", /1,281|9999/); }
});
test("limits that are used up are named", async open => {
  const app = await open("loss", { at: "home/session" });
  for (const text of ["Traded $475.10 of $800", "Orders 6, only sales after 5", "Loss $9.56, only sales after $4"]) await app.has("#sheet", text);  // It is no broken promise.
  assert.deepEqual(await app.read(() => [shares(17585.3302), usd(-.4), usd(0, true), usd(1234.5, true)]), ["17,585.3302", "−$0.40", "$0.00", "+$1,234.50"]);
});

// ---------- Ways out of a trouble ----------
test("resume after an interruption: what is held, all limits, one tap, and the start", async open => {
  const app = await open("interrupted");
  await app.has("#page", "0.251 TQQQ still held.");
  assert.equal(await app.count("#page .filled"), 1);
  for (const [place, words] of [["practice", "Resume or stop real trading first."], ["limits", "Resume or STOP first."]]) { await app.go(place); await app.has("#page", words); }
  await app.go("home");
  await app.read(() => { setup.ready = false; draw(); });  // Then the engine would refuse.
  assert.equal(await app.count('#page [href="#home/resume"]'), 0);
  await app.read(() => { setup.ready = true; draw(); });
  await app.tap('#page [href="#home/resume"]');
  for (const text of ["Account 4821", "Buys up to $100", "Per order $10", "Traded a day $200", "Orders a day 5", "Loss limit $5", "Strategy Recent move, 120 min, 0.30%", "Ends 4:00 PM", "Only this device may trade. Stop your PC first.", "STOP does not sell. You can lose all of it."]) await app.has("#page", text);
  assert.equal(await app.count("#page input"), 0);
  await app.tap("#do-resume");  // No word again: the approval still counts.
  await app.at("home");
  await app.has("#words", "Live, starting");
  await focus(app, "page H1");
  await app.lacks("#page", /Nobody is watching/);
  assert.equal((await app.sent("app_resume")).length, 1);
});
everywhere("with the keyboard open the bar and the field stay in sight", async (open, [width, height]) => {
  const app = await open("approve"), inside = selector => app.page.evaluate(selector => { const node = document.querySelector(selector), { top, bottom } = node.getBoundingClientRect(); return node.getClientRects().length > 0 && top >= -1 && bottom <= innerHeight + 1; }, selector);
  await app.tap("#word-approve");
  await app.page.setViewportSize({ width, height: Math.round(height * .55) });
  await app.until("The keyboard is not noticed", () => document.documentElement.classList.contains("keys"));
  assert.ok((!await app.page.isVisible("#stop") || await inside("#stop")) && await inside("#word-approve"), "STOP or the field is out of sight");
  if (width < 600) assert.equal(await app.page.isVisible("#nav"), false, "The navigation takes the room");
  assert.deepEqual(await app.read(() => Look.stop()), []);
  await app.page.keyboard.type("AUTHO");
  await app.page.setViewportSize({ width, height });  // The phone is turned, or the keyboard goes.
  await app.page.keyboard.type("RIZE");
  assert.equal(await app.value("word-approve"), "AUTHORIZE");
  await app.tap("#do-approve");  // The first tap counts, also with the keyboard open.
  await app.has("#words", "Live, starting");
}, SIZES.filter(([, height]) => height > 480));
test("held without a session: both ways out, and the approval can be withdrawn without a connection", async open => {
  const app = await open("held");
  assert.equal(await app.count('#page [href="#practice"]'), 0);
  await app.tap('#page .filled[href="#limits"]');
  await app.has("#page", "Connect Robinhood");
  await app.go("limits/terms");
  await app.go("limits/terms?withdraw");
  await app.has("#dialog", "Withdraw the approval? Nothing is sold. Keep");  // No order is open.
  await app.tap("#do-leave-dialog");
  await app.at("limits/terms");
  assert.deepEqual(await app.sent("revoke"), []);
  await app.go("limits/terms?withdraw");
  await app.tap("#do-revoke");
  await app.has("#snack", "Approval withdrawn");
  assert.deepEqual(await app.sent("revoke"), [{ phrase: "REVOKE 5550004821" }]);
});
test("what an exit and a withdrawal leave is said as it is", async open => {
  const nightly = "The open night order is cancelled.", alone = "An open order stays at Robinhood. Cancel it there.";
  for (const [scene, text] of [["first", "Nothing trades now."], ["holding", "This stops trading. Nothing is sold."], ["paper", "This ends the play money run."], ["nightorder", `This stops trading. Nothing is sold. ${nightly}`], ["nightopen", `Nothing is sold. ${alone}`]]) {
    const app = await open(scene, { at: "settings?exit" });
    await app.has("#dialog", `Stop and exit? ${text} `);
    if (scene === "nightorder") {
      await app.alter(status => { Object.assign(status, { worker_reachable: false, absent: false, running: null, connected: null, idle: false, local_stop_recorded: false, night_order: null }); });
      await app.has("#dialog", alone);  // Nobody is there to cancel it.
      await app.lacks("#dialog", /is cancelled/);
    }
  }
  for (const [orders_cancelled, text] of [[true, "Approval withdrawn. Night order cancelled."], [false, "Approval withdrawn. An order may still be open."]]) {
    const app = await open("nightopen", { at: "limits/terms?withdraw" });
    await app.has("#dialog", alone);
    await app.change("revoke", { orders_cancelled });
    await app.tap("#do-revoke");
    await app.has("#snack", text);
  }
});
test("an interruption whose approval is over leads through STOP to another one", async open => {
  const app = await open("interrupted");
  await app.alter((status, last, day) => { day.approval.expires_at = new Date(Date.parse(day.now) - 6e4).toISOString(); });
  await app.read(() => { setup.document.scope.expires_at = day.approval.expires_at; draw(); });
  await app.go("limits");
  await app.has("#page", "Approval ended ");
  await app.lacks("#page", /Approved until|Press STOP first/);
  await app.has("#do-change", "Stop, then approve again");
  await app.go("home");
  await app.tap("#page #do-change");
  await app.at("limits");
  assert.equal(await app.stops(), 1);
  await app.until("It is still stuck", () => told.free);
});
test("outside Home the bar names what nobody looks after, without a STOP", async open => {
  const app = await open("over");
  assert.ok(!await app.read(() => bar()));  // There the card says it.
  for (const place of ["activity", "limits", "practice", "settings"]) {
    await app.go(place);
    await app.has("#words", "Approved time is over 0.251 TQQQ still held");
    assert.deepEqual(await app.read(() => Look.stop()), [], place);
  }
  await app.tap("#words");
  await app.at("home");
  const lost = await open("nightopen", { at: "activity" });
  await lost.has("#words", "An order may still be open Holdings not known");
});
test("an order from elsewhere is ended at Robinhood, before another approval", async open => {
  const app = await open("stopped");
  await app.alter(status => { status.phase = "Error"; status.error = "Robinhood lists an open order that is not in GRANDE's records (TQQQ buy). Let it finish or cancel it in the Robinhood app, then start again"; });
  await app.has("#page", "Ended by another order Not from GRANDE: TQQQ buy.");
  await app.has("#page #do-robinhood", "Open Robinhood");
  await app.lacks("#page", /Approve again/);
});
test("where the holdings differ nobody is told to approve again", async open => {
  const app = await open("differs");
  await app.has("#page", "Robinhood has 0 TQQQ, GRANDE recorded 0.251.");
  await app.lacks("#page", /You have/);  // Which of the two numbers is right nobody knows.
  await app.go("home/trouble");
  await app.has("#sheet", "It cannot trade this account until they match.");
  assert.doesNotMatch(await app.read(() => ["page", "sheet"].map(id => document.getElementById(id).textContent).join(" ")), /nobody manages|approve again|new approval/i);
});
test("the loss limit stays in sight all day, and its pause can be cleared", async open => {
  const app = await open("loss");
  await app.has("#page", "Loss limit reached No more buys today. It still sells.");
  assert.equal(await app.count("#do-clearPause"), 0, "Today's loss limit looks as if it could be cleared");
  await app.go("home/trouble");
  await app.has("#sheet", "Reached at 11:13 AM. After today, buying stays off until you clear the pause.");
  await app.go("limits");
  await app.has("#page", "Loss limit reached");
  const paused = await open("paused");
  await paused.has("#page", "Buying is paused After the loss limit. It still sells.");
  await paused.go("limits");
  await paused.has("#page", "Reached on Fri, Jan 8. Buying stays off until you clear the pause.");
  await paused.go("home");
  await paused.tap("#do-clearPause");
  await paused.has("#snack", "Pause cleared. Today's loss still counts.");
  await gone(paused, "#do-clearPause");
  await paused.lacks("#page", /paused/);
});
test("battery and alarms lead to Android, and Robinhood to its app", async open => {
  const app = await open("battery", { at: "home/trouble" });
  await app.tap("#sheet #do-battery");
  await app.until("Android is not asked", () => sent.some(({ operation }) => operation === "app_battery_settings"));
  await app.until("The trouble stays", () => !told.troubles.some(({ key }) => key === "battery"));
  const differs = await open("differs");
  await differs.change("app_robinhood", { opened: false });
  await differs.tap("#do-robinhood");
  await differs.has("#page", "The Robinhood app is not on this phone");
});

test("settings: what is good to know is short, and signing out waits until nothing trades", async open => {
  const app = await open("holding", { at: "settings" });
  for (const id of await app.read(() => Object.keys(TEXTS))) {
    await app.go(`settings/${id}`);
    const words = (await app.text("#sheet .body")).split(/\s+/).length;
    assert.ok(words <= 60, `settings/${id} has ${words} words`);
  }
  await app.go("settings?signout");
  await app.has("#dialog", "Press STOP first.");
  await app.press("#do-signOut");
  assert.equal(await app.count("#dialog h2"), 1, "The question goes without an answer");
  assert.deepEqual([await app.sent("shutdown"), await app.sent("app_sign_out")], [[], []]);
  await app.tap("#stop");  // The question stays open and can be answered now.
  await app.has("#dialog", "A new sign-in needs a PC. The approval stays.");
  await app.tap("#do-signOut");
  await app.has("#snack", "Signed out");
  await app.has("#page", "Sign-in Signed out");
  assert.equal(await app.count("#page a[href='#settings?signout']"), 0);
  assert.deepEqual([(await app.sent("shutdown")).length, (await app.sent("app_sign_out")).length], [1, 1]);
});
test("settings: exit stops, and the licences are read when they are asked for", async open => {
  const app = await open("holding", { at: "settings/about" });
  await app.change("app_licences", { refusal: "fixture" });
  await app.tap("#do-licences");
  await app.has("#sheet .note", "fixture");
  await app.change("app_licences", { text: "Apache License" });
  await app.tap("#do-licences");
  await app.has("#sheet pre", "Apache License");
  await app.go("settings?exit");
  await app.has("#dialog", "Nothing is sold.");
  await app.tap("#do-shutdown");
  await app.has("#snack", "Closed. Something is still held.");
  await app.until("STOP stays", () => !document.getElementById("stop").offsetHeight);
  await app.has("#words", "0.251 TQQQ still held");
  assert.equal((await app.sent("shutdown")).length, 1);
});

// ---------- What cannot be read is never shown as calm ----------
test("what the engine cannot read is null, and every place is still drawn", async open => {
  const app = await open("holding");
  await app.change("app_now", { day: { limits: null, approval: null, poll_seconds: null, prices: [] } });
  await app.change("app_setup_read", { poll_seconds: null });
  await app.read(() => { setup = undefined; });
  await app.refresh();
  for (const place of await app.read(() => [...Object.keys(PAGES), ...Object.keys(SHEETS)])) {
    await app.read(`location.hash = ${JSON.stringify(place)}`);
    await app.until(`${place} is not shown`, place => [shown, lifted].includes(place) || shown === "limits", place);
    for (const box of ["#page", "#sheet"]) await app.lacks(box, /Cannot be shown|NaN|undefined|null|Invalid/);
    assert.deepEqual(await app.read(() => Look.stop()), [], place);
  }
});
test("records that cannot be read say so everywhere", async open => {
  const unread = (status, last, day) => Object.assign(day, { unread: "Disk fault", orders: [], held: [], checks: [], prices: [], base: null, limits: null, used: null, approval: null, account: null, poll_seconds: null, last_order_at: null, today: null });
  const never = await open("connected");
  await never.real((status, last, day) => { unread(status, last, day); silence(status, last); });
  await never.has("#page", "Holdings not known");
  await never.lacks("#page", /Nothing held/);
  const app = await open("holding");
  await app.real(unread);
  await app.has("#page", "Records unreadable");
  await app.has("#page", "TQQQ");  // What is held does not come from the records.
  for (const place of ["activity", "activity/results"]) { await app.go(place); await app.has("#page", "Records unreadable Disk fault."); await app.lacks("#page", /No orders yet|No result yet/); }
  await app.read(() => { PAGES.home = Sky.draw = () => { throw Error("fixture"); }; });
  await app.go("home");
  await app.has("#page h1", "Cannot be shown");
  assert.deepEqual(await app.read(() => Look.stop()), []);
  assert.equal(await app.count("#sky"), 0, "An old picture stays when the new one fails");
});
test("while nothing happens nothing is painted", async open => {
  const app = await open("holding");  // The phone lies on a table all day.
  await app.page.waitForTimeout(700);
  const times = () => app.read(() => document.getElementById("sky").times), before = await times();
  assert.ok(before > 0);
  await app.page.waitForTimeout(4500);
  assert.equal(await times(), before);
});
test("the sky says what is so", async open => {
  for (const [scene, mode, veil] of [["first", "dawn", false], ["watching", "day", false], ["holding", "warm", false], ["night", "night", false], ["closed", "night", false], ["interrupted", "gone", false], ["noanswer", "gone", true]]) {
    const app = await open(scene, { at: "home" });
    assert.deepEqual(await app.read(() => { const { mode, veil } = document.getElementById("sky").view; return [mode, veil]; }), [mode, veil], scene);
  }
});
test("an order of the night waits for one minute, then its end is asked for", async open => {
  for (const [scene, asked] of [["nightorder", false], ["nightcancel", true]]) assert.equal(await (await open(scene)).read(() => !!day.night_order.asked), asked, scene);
});
test("the painter knows every sky at every hour", async open => {
  const app = await open("first");
  await app.read(() => {
    const canvas = document.createElement("canvas"), held = [[0, .2, "TQQQ"], [.3, .5, "SQQQ"]];
    for (const mode of ["dawn", "day", "warm", "night", "gone"]) for (const veil of [false, true]) for (const at of [null, 0, .5, 1]) for (const large of [false, true]) for (const some of [[], held])
      Sky.draw(canvas, { w: 390, h: 340, top: 80, base: 300, side: 24, size: 16, font: "600 16px Office", mode, veil, large, at, prices: some.length ? [[0, 600], [.1, 601], [.3, 599], [.5, 602]] : [], held: some, gaps: some, notes: [] });
  });
});
test("a page that was drawn behind a locked screen fills it when it is shown", async open => {
  const app = await open("holding");
  assert.ok(await app.read(() => { innerHeight = 0; draw(); return document.body.offsetHeight >= document.documentElement.clientHeight; }));
});
/** What the engine and Android say, as far as it stands in their code in one piece, the few words for it, and what follows it. */
const SENTENCES = [
  ["The approved time window has ended", "Approved time is over"], ["The time window of this setup has ended", "Time is over"], ["The approval was withdrawn", "No valid approval"],
  ["Authorization has been revoked", "No valid approval"], ["No saved approval was found", "No valid approval"], ["The approval, its time window or the account lease ended", "No valid approval"],
  ["Order to ", "One order has no answer", "buy TQQQ: TQQQ holdings differ from the recorded fills"], ["One order has no known end", "One order has no answer"],
  ["Robinhood lists an open order", "Foreign order open at Robinhood"], ["GRANDE still holds ", "Setup does not allow held SQQQ", "SQQQ, which this setup does not allow"], ["Robinhood account number: none of your accounts", "Wrong account number"],
  ["Live sessions need an active cash account", "Needs an active cash account"], ["Android's battery setting for GRANDE Alpha is Restricted", "Battery setting blocks GRANDE"], ["GRANDE's notifications are off", "Alarms are off"],
  ["A saved live session is still marked running", "Resume or stop the live session first"], ["GRANDE's engine did not start. Try again", "Engine did not start"], ["GRANDE's engine does not answer. Try again in a minute", "Try again in a minute"],
  ["GRANDE's engine has not ended yet. Try again in a moment", "Try again in a moment"], ["The Robinhood sign-in ended", "Sign in again"], ["The Robinhood sign-in was removed", "Sign in again"], ["Robinhood did not accept this sign-in", "Robinhood refused the sign-in"],
  ["Robinhood ended this sign-in", "Robinhood refused the sign-in"], ["The sign-in was cancelled", "Sign-in cancelled"], ["The live session is ending", "Try again in a moment"], ["Broker connection or request failed", "Robinhood cannot be reached"],
  ["Robinhood cannot be reached", "Robinhood cannot be reached"], ["trading rule changed after the review", "Changed. Review again."], ["The saved approval is for another setup", "Changed. Review again."], ["still holds this account", "Try again in 30 seconds"],
  ["it may still appear or fill", "Robinhood may have it"], ["at the broker may be this one", "Robinhood may have it"], ["holdings differ from the recorded fills", "Robinhood may have it"], ["The attempt is under a minute old", "Wait one minute"],
  ["Broker orders and holdings could not be read", "Could not read Robinhood"], ["Candidate file could not be read", "Setup cannot be read"], ["The saved worker control record could not be read", "Records unreadable"], ["local records cannot be written", "Phone storage is full"],
  ["The sign-in port ", "Sign-in blocked by another app"], ["The sign-in could not be saved", "Sign-in not saved"], ["This phone does not open that page", "Open Android's battery settings"], ["GRANDE's engine did not answer in time", "No answer in time"],
  ["Request deadline expired", "No answer in time"], ["", "No answer in time", "timed out"], ["This page cannot reach GRANDE's engine", "Close and open the app"],
];
test("years and refusals come down to words that are true", async open => {
  const app = await open("first"), code = ["../../../scripts", "../../src", "../src/host.js"].map(root => {
    const at = path.join(__dirname, root);
    return fs.statSync(at).isFile() ? fs.readFileSync(at, "utf8") : fs.readdirSync(at, { recursive: true }).filter(name => /\.(py|kt)$/.test(name)).map(name => fs.readFileSync(path.join(at, name), "utf8")).join("\n");
  }).join("\n");
  assert.deepEqual(await app.read(() => [until(Date.UTC(2031, 0, 11, 15)), date(now())].map(text => /\d{4}/.test(text))), [true, false]);
  assert.deepEqual(SENTENCES.map(([said]) => said).filter(said => !code.includes(said)), [], "Nobody says this any more");
  const texts = SENTENCES.map(([said, , rest = ""]) => said + rest);
  assert.deepEqual(await app.page.evaluate(texts => texts.map(brief), texts), SENTENCES.map(([, few]) => few));
  assert.deepEqual(await app.page.evaluate(texts => BRIEF.filter(([pattern]) => !texts.some(text => pattern.test(text))).map(String), texts), [], "Words for nothing that is said");
  assert.equal(await app.read(() => brief("Order review failed (KeyError)")), undefined);  // What has no few words is shown whole.
});

// ---------- The built page ----------
test("the built page reaches no network and suits the oldest web view", async () => {
  const built = fs.readFileSync(path.join(__dirname, "../dist/index.html"), "utf8");
  assert.match(built, /<meta http-equiv="Content-Security-Policy" content="default-src 'none';/);
  assert.doesNotMatch(built, /fetch\(|XMLHttpRequest|WebSocket|sendBeacon|EventSource|importScripts|<iframe|<img|@import|\beval\(/);
  assert.deepEqual([...new Set(built.match(/https?:\/\/[^\s"'`<]+/g))], ["https://github.com/aaronjs99/grande-alpha"]);  // A link that the owner taps.
  assert.doesNotMatch(built, /made.up engine|SITUATIONS|5550004821|\{\{/);
  // What Chromium 83 does not know, one of each: build.py must refuse it.
  assert.deepEqual(await python("oldest.py", {
    style: ["a{display:flex;gap:4px}", ":is(a,b){}", ":where(a){}", "a:has(b){}", "a:focus-visible{}", "a{inset:0}", "a{inset-inline:0}", "a{aspect-ratio:1}", "a{height:100dvh}", "a{color:color-mix(in srgb,red,blue)}", "a{overflow:clip}", "a{overflow-x: clip}", "a{rotate:4deg}", "a{scale:2}", "a{translate:1px}", "@layer a;", "@container (width>1px){}", "a{color:red;& b{color:blue}}"],
    script: ["a.replaceAll(b, c)", "a ||= b", "a &&= b", "a ??= b", "a.at(-1)", "Object.hasOwn(a, b)", "structuredClone(a)", "pen.roundRect(1, 2)", "a.findLast(b)", "a.toSorted()", "h`<div inert>`"],
  }), []);
});

// ---------- Activity ----------
test("results: months, funds and years, side by side with QQQ", async open => {
  const app = await open("results");
  await app.has("#page", "Since August, after costs −$0.56");
  await app.has("#page", "Same money in QQQ +$0.18");
  assert.equal(await app.count(".bars .track"), 5);
  // Another grouping, chosen before the report has come, shows its own groups.
  await app.hold(/^app_trade_report$/);
  await app.tap("#do-grouping-symbol");
  await app.until("No report", () => held.app_trade_report?.length);
  await app.has("#page", "Since August, after costs −$0.56");
  await app.press("#do-grouping-year");
  await app.hold(/^$/);
  await app.answer("app_trade_report");
  await app.has(".bars", "2026");
  await app.lacks(".bars", /TQQQ/);
  // Another trade makes them old.
  const reports = () => app.sent("app_trade_report"), before = (await reports()).length;
  await app.change("app_now", { day: { last_order_at: "2026-12-24T18:30:00Z" } });
  await app.refresh();
  await app.until("The report is not asked again", before => sent.filter(({ operation }) => operation === "app_trade_report").length > before, before);
});
test("results that are refused are asked for again, and the refusal stands until then", async open => {
  const app = await open("results"), refuse = () => app.answer("app_trade_report", { ok: false, error: "Disk fault" });
  await app.hold(/^app_trade_report$/);
  await app.read(() => { reports = {}; refresh(true); });
  await refuse();
  await app.has("#page", "Records unreadable Disk fault.");
  await app.until("It is not asked for again", () => held.app_trade_report.length);
  await app.has("#page", "Records unreadable Disk fault.");
  await app.answer("app_trade_report");
  await app.has("#page", "Since August");
});
test("comparing with QQQ is asked for, and what is refused stands at its button", async open => {
  const app = await open("sold", { at: "activity/results" });
  await app.has("#page", "Loads daily prices from Yahoo. Your trades are not sent.");
  await app.lacks("#page", /Same money in QQQ/);
  await app.change("app_trade_report", { refusal: "Yahoo request for QQQ failed (ConnectError); nothing was saved" });
  await app.tap("#do-compare");
  await app.has("#page .note", "Yahoo request for QQQ failed (ConnectError); nothing was saved");
});
test("an order shows its parts", async open => {
  const app = await open("sold", { at: "activity" });
  await app.has("#page", "Today Sold TQQQ 12:56 PM");
  await app.tap("#page .body a[href^='#activity/order/']");
  for (const text of ["$20.19", "Shares 0.251", "Orders", "Result +$0.19", "Reason"]) await app.has("#sheet", text);
});

test("an order that is filled in part, or whose end nobody knows, is told as such", async open => {
  const app = await open("nightorder", { at: "activity" }), order = '#page .body a[href^="#activity/order/"]';
  await app.alter((status, last, day) => { day.orders[0].quantity = 2; day.night_order.shares = 5; });
  await app.has("#page", "Open Buying 7 SQQQ Waits until 12:36 AM $98.70 2 of 7 filled");  // Shares and dollars are both those of the whole order.
  await app.tap(order);
  for (const text of ["$98.70", "Shares 2 of 7 filled", "Price $14.10 at most", "State Partly filled"]) await app.has("#sheet", text);
  await app.back();
  await app.alter((status, last, day) => { Object.assign(day.orders[0], { quantity: null, state: "over" }); day.night_order = null; });
  await app.has("#page", "Today Buy SQQQ 12:35 AM $98.70 May have filled");
  await app.lacks("#page", /Open|not filled/);
  await app.tap(order);
  for (const text of ["Shares 7", "Price $14.10 at most", "State May have filled"]) await app.has("#sheet", text);
});
test("tries in vain are not added up, and one share is one share", async open => {
  const app = await open("nightorder", { at: "activity" });
  await app.alter((status, last, day) => {
    const at = minutes => new Date(Date.parse(day.now) - minutes * 6e4).toISOString(), [order] = day.orders;
    day.orders = [{ ...order, at: at(60), asked: 1, quantity: 1, dollars: 14.1, price: 14.1, state: "filled" }, { ...order, at: at(9), dollars: 98.7, limit: 14.1, state: "ended" }, { ...order, at: at(6), state: "ended" }];
    day.night_order = null;
  });
  await app.has("#page", "$98.70 2 tries, not filled");
  await app.has("#page", "$14.10 1 share");
  await app.lacks("#page", /197|1 shares/);
  await app.tap("#page .body a[href^='#activity/order/']");
  for (const text of ["$98.70", "Shares 7", "Price $14.10 at most", "Tries 2", "State Not filled"]) await app.has("#sheet", text);
});
test("what held GRANDE back is one line, and never longer than it was", async open => {
  const app = await open("watching", { at: "activity" });
  await app.alter((status, last, day) => {
    const at = minutes => new Date(Date.parse(day.now) - minutes * 6e4).toISOString(), check = (from, to, state, said, ...reasons) => ({ from: at(from), to: at(to), count: 9, status: state, reasons, said });
    const quiet = (from, to) => check(from, to, "NO_TICKET", "Nothing to buy or sell"), blocked = (from, to) => check(from, to, "RISK_BLOCKED", "Order held back: quote too old or too wide", "QUOTE_NOT_EXECUTABLE");
    day.checks = [quiet(125, 100), blocked(99, 92), quiet(91, 41), blocked(40, 35), quiet(34, 20), blocked(19, 18), quiet(17, 0)];
  });
  await app.has("#page", "Order held back Quote too old or too wide, 2 times, last until 11:05 AM");
  assert.equal((await app.text("#page")).split("Order held back").length, 2);
});
test("a share that costs more than the limit leads to the limits", async open => {
  const app = await open("nightsmall");
  await app.tap("#page a[href='#limits']:has-text('One share costs more than your limit')");
  await app.at("limits");
});
test("orders of earlier days have their day, come a part at a time, and are missed when they do not", async open => {
  const app = await open("results", { at: "activity" }), again = () => app.read(() => { earlier = undefined; refresh(true); }), order = (at, state = "filled") => ({ at, side: "buy", symbol: "TQQQ", dollars: 20, quantity: state === "filled" ? .25 : 0, price: 80, state, result: null, night: false, reasons: "" });
  await app.has("#page", "Tue, Dec 22, 2026 Sold TQQQ 1:41 PM, the move turned around $27.81");
  await app.lacks("#page", /Sat, |Sun, /);
  await app.tap("#page .body a[href^='#activity/order/']");
  await app.has("#sheet", "Time Tue, Dec 22, 2026, 1:41 PM");
  await app.go("activity");
  await app.change("app_orders", { orders: [order("2026-12-21T15:00:00Z", "ended"), order("2026-12-18T15:00:00Z")], more: true });
  await again();
  await app.has("#do-earlier", "Earlier");
  await app.has("#page", "Fri, Dec 18, 2026");
  await app.lacks("#page", /Dec 21/);  // What was not filled matters for one day.
  await app.change("app_orders", { refusal: "Disk fault" });
  await app.tap("#do-earlier");
  await app.has("#page .note", "Disk fault");
  await app.change("app_orders", { orders: [order("2026-12-17T15:00:00Z")], more: false });
  await app.tap("#do-earlier");
  await app.has("#page", "Thu, Dec 17, 2026");
  await app.has("#page", "Fri, Dec 18, 2026");
  assert.equal((await app.sent("app_orders")).at(-1).before, "2026-12-18T15:00:00Z");
  assert.equal(await app.count("#do-earlier"), 0);
  await app.change("app_orders", { refusal: "Disk fault" });
  await again();
  await app.has("#page", "Only today's orders are here.");
});

// ---------- Practice ----------
test("play money: refused at its field, started, never shown as real, and stopped", async open => {
  const app = await open("first");
  await app.tap("#nav a[href='#practice']");
  await app.has("#page", "Nothing is sent.");
  await app.tap("#page a[href='#practice/rule']");
  await app.tap("label:has(#rule-own)");  // The engine's own tests, which have no strategy.
  await app.tap("#page .foot .btn");
  await app.has("#page", "Strategy Stocks and crypto");
  await app.type("paper-trade_cash", "2000");
  await app.tap("#do-paperStart");
  await app.refused("paper-trade_cash", "Each buy must be $1 up to virtual cash");
  await app.type("paper-initial_cash", "0,5");
  await app.type("paper-trade_cash", "100");
  await app.tap("#do-paperStart");
  await app.until("The other field is not named", () => fault?.id === "paper-initial_cash");
  await app.type("paper-initial_cash", "$1,000");
  await app.tap("#do-paperStart");
  await app.has("#words", "Play money");
  await focus(app, "page H1");
  await app.has("#words", "30 min left");
  assert.deepEqual((await app.sent("research_paper_start")).at(-1).strategy, undefined);
  assert.deepEqual(await app.read(() => [document.documentElement.classList.contains("paper"), document.getElementById("stop").getAttribute("aria-label"), getComputedStyle(document.getElementById("session")).backgroundColor, sent.some(({ operation }) => /authorize|^start$|setup_save/.test(operation))]), [true, "STOP play money", "rgb(255, 255, 255)", false]);
  await app.go("home");
  await app.has("#page h1", "GRANDE Alpha");
  await app.has("#page", "Nothing held Play money runs");
  await app.lacks("#page", /Live|\$/);
  assert.deepEqual(await app.read(() => { const { prices, held, gaps, at } = document.getElementById("sky").view; return [prices, held, gaps, at]; }), [[], [], [], null], "A run with play money is drawn as a real day");
  await app.tap("#stop");
  await app.has("#snack", "Play money stopped");
});
test("play money has a strategy of its own, with settings that no slider has", async open => {
  const app = await open("first", { at: "practice" }), field = "exact-breakout_buffer_bps";
  await app.until("The setup does not come", () => setup);
  const { profile } = await app.read(() => ruleOf("opening_breakout"));
  await app.has("#page", "Strategy Speed");
  await app.tap("#page a[href='#practice/rule']");
  await app.at("practice/rule");
  assert.deepEqual(await app.page.$$eval("[name=strategy]", ticks => ticks.map(tick => tick.value)), await app.read(() => [...setup.order.paper, ""]));
  for (const { label, few } of await app.read(() => setup.strategies)) await app.has("#page", `${label} ${few}`);
  await app.tap("label:has(#rule-opening_breakout)");
  await app.tap("#finer summary");
  await app.page.selectOption("#paper-opening_breakout-step", "300");
  await app.type(field, "nothing");
  await app.press("#page .foot .btn");
  await app.until("The field is not named", field => document.activeElement.id === field && document.querySelector(".slide .fault"), field);
  await app.type(field, "0.1");
  await app.press("#page .foot .btn");
  await app.at("practice");
  await app.has("#page", "Strategy Breakout");
  await app.tap("#do-paperStart");
  await app.has("#words", "Day 1 of 2");
  assert.deepEqual((await app.sent("research_paper_start")).at(-1).strategy, { ...profile, interval_seconds: 300 });
  assert.equal(await app.count("#page a[href='#practice/rule']"), 0, "A running strategy looks as if it could be changed");
  await app.tap("#stop");
  await app.has("#snack", "Play money stopped");
  await app.go("practice/details");
  await app.has("#sheet", "Nothing is sent. It says nothing about real trading.");
  await app.lacks("#sheet", /test rules of its own/);
  await app.tap("#used summary");
  await app.has("#used", "Distance 0.10%");
  await app.go("limits");
  assert.equal(await app.read(() => setup.document.strategy.name), "qqq_momentum", "A strategy for play money becomes one for real money");
});
test("a run that has ended keeps its sum, also beside a live account", async open => {
  const app = await open("paperend");
  await app.has("#page", "Run over Play money $999.13 −$0.87 (−0.09%)");
  await app.has("#do-paperStart", "Start again");
  await app.change("app_now", { told: { mark: "Live 4821", live: true, free: false } });
  await app.refresh();
  await app.has("#page", "Stop real trading first.");
  await app.has("#page", "Play money $999.13");
  await app.press("#do-paperStart");
  assert.deepEqual(await app.sent("research_paper_start"), []);
});
