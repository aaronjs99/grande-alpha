// The page Strategy: fingers, keys, fields, what is saved, and its words about money.
const assert = require("node:assert/strict"), { test } = require("./page.js");

const SIZES = [[412, 892, 1], [360, 640, 1], [320, 568, 2], [892, 412, 1], [800, 1280, 1], [1280, 800, 1]], BACK = "#slide-lookback_minutes", MOVE = "#exact-entry_bps", RULE = '[href="#limits/rule"]';
/** Short ways to use this page in one browser window. `state` waits until Python has answered and says what the page shows. */
async function hand(begin) {
  const { page, context, hold } = await begin("savedrule"), cdp = await context.newCDPSession(page), url = page.url().split("?")[0];
  let times = 0;
  const settled = () => page.waitForFunction(() => { const { rule, spot, error } = stage(look.mode); return (!rule?.name || spot || error) && !document.querySelector(".plot.old"); });
  const load = async (scene, at = "", text = 1) => {
    await page.goto(`${url}?scene=${scene}&seed=1&text=${text}&time=${++times}${at}`);  // Another address each time, so that the page begins anew.
    await page.waitForSelector("#page h1");
  };
  const open = async (scene, [width, height, text] = SIZES[0]) => {
    await page.setViewportSize({ width, height });
    await load(scene, "", text);
    await page.waitForSelector(".strat");
    await settled();
  };
  const state = async () => { await page.waitForTimeout(80); await settled(); return page.evaluate(() => {
    const text = selector => (document.querySelector(selector)?.innerText || "").replace(/\s+/g, " ").trim();
    return { values: [...document.querySelectorAll(".exact input")].map(input => input.value).join(" "), head: text(".now b"), why: text(".now small"), past: text("a.past[href$=past],p.past"), note: text(".foot .note"), help: text(".slide .help"), buys: text(".day>:last-child"),
      top: document.getElementById("view").scrollTop, focus: document.activeElement.id }; }); };
  const pick = async name => { await page.evaluate(name => document.getElementById(`rule-${name}`).click(), name); return state(); };
  const type = async (field, text) => { await page.fill(field, text); await page.press(field, "Enter"); await page.evaluate(() => document.activeElement.blur()); return state(); };
  const box = selector => page.evaluate(selector => { const { x, y, width, height } = document.querySelector(selector).getBoundingClientRect(); return { x, y, width, height }; }, selector);
  const touch = (type, ...touchPoints) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints });
  const swipe = async (x, y, dx, dy, end = "touchEnd") => {
    await touch("touchStart", { x, y });
    for (let i = 1; i <= 12; i++) await touch("touchMove", { x: x + dx * i / 12, y: y + dy * i / 12 });
    await touch(end);
    return state();
  };
  /** From now on each answer to `operation` goes through `change` on its way to the page. */
  const answers = (operation, change) => page.evaluate(`(() => { const before = ask, change = ${change}; ask = async (operation, payload) => { const answer = await before(operation, payload); return operation === "${operation}" ? change(answer, payload) : answer; }; })()`);
  const go = async (address, wait) => { await page.evaluate(address => { location.hash = address; }, address); await page.waitForSelector(wait); };
  const saved = () => page.evaluate(() => { const { name, parameters } = setup.document.strategy; return [name, ...Object.values(parameters)].join(" "); });
  /** Python's answer to the next pictures waits until the test lets it through. */
  const wait = () => hold(/^app_strategy_look$/), release = () => page.evaluate(() => { holds = /^$/; for (const { pass } of held.app_strategy_look.splice(0)) pass(); });
  return { page, settled, open, load, state, pick, type, box, touch, swipe, answers, go, saved, wait, release };
}
const check = (name, job) => test(`strategy: ${name}`, async begin => job(await hand(begin)));

check("A finger that scrolls changes nothing; only the knob is dragged", async ({ page, open, state, box, touch, swipe }) => {
  const track = '[data-slide="lookback_minutes"]', knob = `${track} .knob`;
  for (const [where, dx] of [[track, 4], [track, 40], [knob, 3], [knob, -40]]) {
    await open("strategy", SIZES[1]);
    await page.evaluate(() => { document.getElementById("view").scrollTop = 130; });
    const { x, y, width } = await box(where), before = await state(), after = await swipe(x + (where === track ? 60 : width / 2), y + 24, dx, -160);
    assert.ok(after.values === before.values && after.top > before.top, `A finger that scrolls from ${where} makes ${after.values} of ${before.values}`);
  }
  await open("strategy");
  let at = await box(track);
  assert.match((await swipe(at.x + 30, at.y + 24, 90, 2)).values, /^120 /, "A track without its knob was dragged");
  await page.touchscreen.tap(at.x + 88, at.y + 24);
  assert.match((await state()).values, /^60 /, "A tap on the track did not set the nearest step");
  at = await box(knob);
  assert.match((await swipe(at.x + 24, at.y + 24, 100, 2)).values, /^(90|105) /, "The knob does not follow the finger");
  const moved = (await state()).values;
  at = await box(knob);
  await touch("touchStart", { x: at.x + 24, y: at.y + 24 });
  await touch("touchMove", { x: at.x - 60, y: at.y + 24 });
  await page.evaluate(() => dispatchEvent(new PointerEvent("pointercancel", { isPrimary: true })));
  await touch("touchEnd");
  assert.equal((await state()).values, moved, "What the browser took back still counts");
});

check("A moment is chosen when the finger is lifted, or moves sideways", async ({ page, open, state, box, touch, swipe }) => {
  await open("speed");
  const at = await box("#plot"), first = await state();
  await touch("touchStart", { x: at.x + at.width - 6, y: at.y + 60 });
  assert.equal((await state()).head, first.head, "A finger that only touches the picture has chosen");
  await touch("touchEnd");
  const late = await state();
  assert.notEqual(late.head, first.head, "A tap on the picture does nothing");
  assert.notEqual((await swipe(at.x + at.width - 10, at.y + 60, 20 - at.width, 2)).head, late.head, "A finger along the picture does nothing");
  await page.click("#do-mark-1");
  assert.equal(await page.evaluate(() => stage("paper").at), 1, "The arrow does not lead to the next moment");
});

check("Fields and keys", async ({ page, open, state, type }) => {
  await open("strategy");
  assert.deepEqual(await type(MOVE, "0,45").then(({ values, help }) => [values, help]), ["120 0.45", ""], "A comma is no point");
  for (const text of ["", "abc", "0.2", "5", "1.2.3"]) assert.deepEqual(await type(MOVE, text).then(({ values, help }) => [values, help]), [`120 ${text}`, "0.30 to 1.00 percent"], `"${text}" was taken`);
  assert.deepEqual(await type(MOVE, "0.6").then(({ values, help }) => [values, help]), ["120 0.60", ""], "A right value leaves the fault");
  const steps = [];
  await page.focus(BACK);
  for (const key of ["ArrowLeft", "Home", "End", "ArrowRight", "ArrowLeft"]) { await page.press(BACK, key); const { values, focus } = await state(); steps.push(values.split(" ")[0]); assert.equal(`#${focus}`, BACK, "The slider lost the focus"); }
  assert.equal(steps.join(), "105,31,120,120,105", "Keys do not lead from step to step");
  await page.click("#do-reset-lookback_minutes");
  assert.equal((await state()).values, "120 0.60", "Reset sets another slider too");
});

check("What was saved stays until it is changed, and is asked for as a whole rule that Python has checked", async ({ page, open, state, pick }) => {
  await open("ownvalues");
  const saved = await page.evaluate(() => JSON.stringify(setup.document.strategy));
  assert.deepEqual(await state().then(({ values, note }) => [values, note]), ["100 0.50", ""], "Saved values were changed by looking at them");
  await page.focus(BACK);
  await page.press(BACK, "ArrowLeft");
  assert.deepEqual(await state().then(({ head, why, note }) => [/^Cannot be shown$/.test(head), why, note]), [true, "The demo knows only the steps of the sliders", "Needs your approval."], "What cannot be shown is not said");
  await open("ownvalues");
  await page.click("#do-save");
  await page.waitForFunction(() => !busy);
  assert.equal(await page.evaluate(() => JSON.stringify(setup.document.strategy)), saved, "An untouched rule was saved differently");
  await open("savedrule");
  const costs = await pick("opening_breakout");
  assert.equal(costs.note, "Day only. Turns off night trading. Buys from tomorrow. Needs your approval.");
  await page.press("#slide-breakout_buffer_bps", "ArrowRight");
  await state();
  await page.click("#do-save");
  await page.waitForFunction(() => setup.document.strategy.name === "opening_breakout");
  assert.deepEqual(await page.evaluate(() => [setup.document.strategy.parameters, setup.document.scope.night, setup.night]), [{ opening_range_minutes: 30, breakout_buffer_bps: 4 }, false, true], "Not what was chosen is saved, or the night was forgotten");
  await page.evaluate(() => { location.hash = "limits/rule"; });
  assert.equal((await pick("qqq_momentum")).note, "Turns on night trading. Needs your approval.");
});

check("Limits may stop a purchase, never a sale", async ({ page, open, pick }) => {
  await open("savedrule");
  await pick("opening_breakout");
  await page.evaluate(() => { location.hash = "limits/moments"; });
  await page.waitForSelector("#sheet .row");
  const moments = await page.evaluate(() => [...document.querySelectorAll("#sheet .row")].map(row => row.innerText));
  const stopped = moments.findIndex(text => /Limits may stop this/.test(text));
  assert.ok(stopped > 0 && moments.slice(stopped).every(text => /buy/.test(text) ? /Limits may stop this/.test(text) : /Only if it was bought/.test(text)) && moments.slice(stopped).some(text => /sell/.test(text)), `After the limits the moments are told as ${moments.join(" | ")}`);
});

check("An answer never shows another rule, day or value", async ({ page, settled, open, state }) => {
  await open("strategy");
  const held = await page.evaluate(async () => {
    const real = GrandeHost.postMessage, kept = [];
    GrandeHost.postMessage = text => { if (JSON.parse(text).operation === "app_strategy_look") kept.push(text); else real.call(GrandeHost, text); };
    DO.strategy("opening_breakout");
    await new Promise(done => setTimeout(done, 400));
    const waiting = [document.querySelector(".plot").classList.contains("old"), document.querySelector(".now").innerText.trim(), document.querySelector(".past").innerText.trim()];
    DO.strategy("day");
    await new Promise(done => setTimeout(done, 400));
    GrandeHost.postMessage = real;
    for (const text of kept.reverse()) real.call(GrandeHost, text);
    return waiting;
  });
  assert.deepEqual(held, [true, "", "No proven edge."], "While it computes, something of the last rule is told");
  await settled();
  assert.match((await state()).why, /average/, "A late answer shows another rule");
});

check("While Live runs: what GRANDE did, and nothing else is told as done. Nothing here changes the session", async ({ page, open, state, pick }) => {
  await open("liverule");
  const engine = () => page.evaluate(() => JSON.stringify([setup, status.generation, status.running]));
  const before = await engine(), done = await state();
  assert.match(done.head, /^Sold TQQQ/);
  assert.equal(done.note, "Live keeps Recent move, 120 min, 0.30%.");
  await page.evaluate(() => DO.day("2027-01-08"));
  assert.match((await state()).head, /^Would /, "An earlier day is told as done");
  assert.match((await pick("day")).head, /^Would /, "Another rule is told as done");
  await page.press("#slide-average_bps", "ArrowRight");
  await state();
  assert.equal(await engine(), before, "Looking around changed the session or its limits");
  assert.equal(await page.locator("#do-save").count(), 0, "A running session offers Save");
  await page.evaluate(() => { location.hash = "home"; });
  await page.waitForSelector("#page .hero,#page [href='#home/watch']");
  await page.evaluate(() => { location.hash = "limits/rule"; });
  assert.match((await state()).head, /^(Sold|Bought) /, "What was only looked at has become the choice");
});

check("Practice: every rule, no cost, nothing pale, and its settings reach the run", async ({ page, open, state, pick }) => {
  await open("speed");
  assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll(".pick b")].slice(0, 2).map(node => node.innerText)), ["Speed", "Speeding up"]);
  assert.ok(!(await pick("bend")).note && !await page.locator("#plot .pale").count(), "Practice tells what real money would cost");
  await pick("opening_breakout");
  await page.evaluate(() => { document.querySelector(".tune details").open = true; });
  await page.press("#slide-breakout_buffer_bps", "ArrowRight");
  await state();
  await page.evaluate(() => { location.hash = "practice"; });
  await page.click("#do-paperStart");
  await page.waitForFunction(() => paperOn() && journal?.session);
  assert.deepEqual(await page.evaluate(() => [journal.session.strategy_profile].map(({ name, parameters }) => [name, parameters.breakout_buffer_bps])), [["opening_breakout", 4]]);
});

check("Every state says that there is no proven edge, and every size keeps its picture, its targets and Close", async ({ page, open, load, pick, box }) => {
  for (const [scene, at] of [["computing"], ["norecord"], ["outdated", "#limits/rule"], ["paper", "#practice/rule"], ["liverule"], ["night", "#limits/rule"], ["bend"]]) {
    await load(scene, at);
    await page.waitForSelector(".past");
    assert.equal(await page.evaluate(() => document.getElementById("page").innerText.split("No proven edge.").length - 1), 1, `${scene} does not say once that there is no proven edge`);
  }
  for (const at of ["limits/past", "limits/moments", "practice/past", "practice/moments"]) {  // Opened by its address, before anything is known.
    await load("savedrule", `#${at}`);
    await page.waitForSelector("#sheet .facts,#sheet .row,#sheet .small");
  }
  for (const size of SIZES) for (const [scene, order, to] of [["strategy", "f", "limits"], ["liverule", "f", "limits"], ["speed", "paper", "practice"]]) {
    await open(scene, size);
    const names = await page.evaluate(order => setup.order[order], order);
    for (const name of names) {
      assert.ok((await pick(name)).head !== "Cannot be shown" || scene === "liverule", `${scene}, ${name}`);  // The demo knows what GRANDE did today only for its own rule.
      const wrong = await page.evaluate(() => {
        const wrong = [], shape = document.querySelector("#plot clipPath path"), price = shape && Number(shape.getAttribute("d").match(/V([\d.]+)/)[1]) - 44;
        if (!document.querySelector("#rule-cash:checked") && !(price > 95.9)) wrong.push(`the price is ${price} px high`);
        if (root.scrollWidth > innerWidth) wrong.push("wider than the window");
        for (const node of document.querySelectorAll("#page .btn,#page .glide,#page .knob,#page .exact,#page a.past,#page .pick")) { const { width, height } = node.getBoundingClientRect(); if (Math.min(width, height) < 47.5) wrong.push(`${node.className} ${width.toFixed()}x${height.toFixed()}`); }
        for (const node of document.querySelectorAll(".scale span,.now b,.set label,.past span")) if (node.scrollWidth > node.clientWidth + 1 && getComputedStyle(node).display !== "inline") wrong.push(`cut: ${node.innerText}`);
        const chips = [...document.querySelectorAll(".day .tick>span:not(.sr)")].map(node => node.getBoundingClientRect());
        if (chips.some(({ left }, i) => i && left < chips[i - 1].right - .5)) wrong.push("a day lies over another");
        return wrong;
      });
      assert.deepEqual(wrong, [], `${size}, ${scene}, ${name}`);
    }
    await pick(names[0]);
    for (const sheet of ["past", "moments"]) {
      await page.evaluate(sheet => { location.hash = sheet; }, `${to}/${sheet}`);
      await page.waitForSelector("#sheet #do-leave-sheet");
      await page.waitForTimeout(60);
      const close = await box("#do-leave-sheet");
      assert.ok(close.y > 0 && close.y + close.height <= size[1] + .5, `${size}: Close is out of sight in ${to}/${sheet}`);
      await page.click("#do-leave-sheet");
      await page.waitForFunction(() => !document.querySelector("#do-leave-sheet"));
    }
  }
});

check("What has the focus is in sight, and has a name", async ({ page, open }) => {
  for (const size of SIZES.slice(0, 4)) {
    await open("strategy", size);
    for (const key of ["Tab", "Shift+Tab"]) for (let i = 0; i < 16; i++) {
      await page.keyboard.press(key);
      await page.waitForTimeout(30);
      const hidden = await page.evaluate(() => {
        const node = document.activeElement, own = node.type === "radio" ? node.parentNode : node.type === "range" ? node.parentNode.querySelector(".knob") : node.closest(".exact") || node, { left, right, top, bottom, height } = own.getBoundingClientRect();
        if (node === document.body || !node.closest(".strat")) return "";
        const x = Math.min(innerWidth - 2, Math.max(2, (left + right) / 2)), seen = [top + 4, top + height / 2, bottom - 4].every(y => { const found = document.elementFromPoint(x, y); return found && (own.contains(found) || found.contains(own)); });
        return seen ? "" : node.id || node.href;
      });
      assert.equal(hidden, "", `${size}: ${key} leads out of sight`);
    }
  }
  assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll("#page button,#page input,#page a")].filter(node => !(node.getAttribute("aria-label") || node.textContent).trim() && !node.labels?.length).map(node => node.id)), [], "A control has no name");
});

// ---------- What two people who tried to break this page have found ----------

check("Trying a slider chooses nothing, and what is approved is named with its numbers", async ({ page, open, state, type, go }) => {
  await open("savedrule");
  await page.press(BACK, "ArrowLeft");
  assert.match((await state()).values, /^105 /);
  await go("limits", RULE);
  assert.deepEqual(await page.evaluate(() => Object.keys(form)), [], "Leaving without Save keeps what was only tried");
  assert.match(await page.innerText(RULE), /Recent move, 120 min, 0\.30%/, "The list does not name the numbers");
  await go("limits/rule", ".strat");
  await page.fill(MOVE, "0.45");
  await page.evaluate(() => DO.leave());  // The arrow back, with the number still in its field.
  await page.waitForSelector(RULE);
  assert.deepEqual(await page.evaluate(() => [Object.keys(form), typed]), [[], {}], "Leaving a field without Save keeps its number");
  await go("limits/rule", ".strat");
  await type(MOVE, "0.6");
  await page.click("#do-save");
  await page.waitForSelector("#do-review");
  await page.click("#do-review");
  await page.waitForSelector("#word-approve");
  assert.match(await page.innerText("#page .facts"), /Recent move, 120 min, 0\.60%/, "The approval does not name the numbers");
});
check("A setup saved by an earlier version is not changed by looking, though the night still has to be saved", async ({ page, open, pick, answers, go }) => {
  await open("savedrule");
  await answers("app_setup_read", answer => ({ ...answer, ready: false }));  // As Python reads a setup from before the night.
  await page.evaluate(() => { setup = undefined; });  // It is read anew.
  await go("limits", RULE);
  await page.waitForFunction(() => setup?.ready === false);
  await go("limits/rule", ".strat");
  await pick("opening_breakout");
  await page.evaluate(() => DO.leave());
  await page.waitForSelector(RULE);
  assert.deepEqual(await page.evaluate(() => Object.keys(form)), [], "Looking at another rule chose it for the next approval");
  assert.match(await page.innerText(RULE), /Recent move, 120 min, 0\.30%/);
  await go("limits/rule", ".strat");
  await pick("opening_breakout");
  await page.click("#do-save");  // The page's own button still chooses it.
  await page.waitForFunction(() => setup.document.strategy.name === "opening_breakout");
});
check("All terms tell the numbers of the sliders, not those that are stored for them", async ({ page, open, state, pick, go }) => {
  await open("savedrule");
  await pick("opening_breakout");
  await page.press("#slide-breakout_buffer_bps", "ArrowRight");
  const [, shown] = (await state()).values.split(" ");
  await page.click("#do-save");
  await page.waitForSelector("#do-review");
  await page.click("#do-review");
  await page.waitForSelector("#word-approve");
  await go("limits/terms", "#strategy");
  const terms = (await page.evaluate(() => document.querySelector("#strategy").textContent)).replace(/\s+/g, " ");
  assert.ok(terms.includes(`Distance${shown}%`) && terms.includes("Opening range30 min"), `The slider stands at ${shown}, and the terms say ${terms}`);
});
check("A session that ends takes the slider out of the hand", async ({ page, open, box, touch }) => {
  await open("liverule");
  const at = await box(`[data-slide="lookback_minutes"] .knob`), y = at.y + 24;
  await touch("touchStart", { x: at.x + 24, y });
  await touch("touchMove", { x: at.x - 30, y });
  await page.evaluate(() => DO.stop());
  await page.waitForFunction(() => !live() && !stuck());
  await page.waitForTimeout(100);
  await touch("touchMove", { x: at.x - 90, y });
  await touch("touchEnd");
  await page.waitForTimeout(100);
  assert.deepEqual(await page.evaluate(() => Object.keys(form).filter(id => id.startsWith("f-"))), [], "The finger went on in the owner's choice");
});
check("A number that is refused is never passed over", async ({ page, open, saved }) => {
  for (const [scene, press, field, text] of [["savedrule", "Save", MOVE, "0.2"], ["savedrule", "Save", MOVE, "abc"], ["savedrule", "Save", MOVE, ""], ["strategy", "Next", MOVE, "9"], ["speed", "Done", "#exact-slope_minutes", "500"]]) {
    await open(scene);
    const before = await saved(), place = await page.evaluate(() => location.hash);
    await page.fill(field, text);
    await page.click(`.foot >> text=${press}`, { force: true });
    await page.waitForTimeout(300);
    assert.deepEqual(await page.evaluate(field => [location.hash, document.querySelector(field)?.value, !!document.querySelector(".slide .fault")], field), [place, text, true], `${press} passes over "${text}"`);
    assert.equal(await saved(), before);
  }
});
check("Before the first save, the rule is tried with the funds of the form", async ({ page, open, state, go }) => {
  await open("strategy");
  await go("limits/funds", "#f-SQQQ");
  await page.click("#f-SQQQ");
  await go("limits/rule", ".strat");
  const { past } = await state();
  assert.deepEqual(await page.evaluate(() => [...new Set(stage("f").spot.marks.map(({ fund }) => fund))]), await page.evaluate(() => chosenFunds()), "It buys a fund that is not chosen");
  assert.match(past, /not tested/, "One fund alone was never tested");
});
check("A page that stays open over night takes the new names of the days", async ({ page, open, state, answers }) => {
  await open("savedrule");
  await page.evaluate(() => DO.day(look.days[1].id));
  await state();
  await answers("app_strategy_days", answer => ({ days: [{ ...answer.days[0], short: "Mon" }] }));
  await page.evaluate(() => { look.dated = 0; draw(); });
  await page.waitForTimeout(300);
  const after = await state();
  assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll(".day .tick i")].map(node => node.textContent)), ["Mon"], "The days keep their old names");
  assert.match(after.head, /^Would buy/, "A day that is gone is still asked for");
});
check("What the limits stop, and what a choice costs, is told for the value that is shown", async ({ page, open, state, pick, answers, go }) => {
  await open("savedrule");
  await go("limits/moments", "#sheet .row");
  assert.match(await page.innerText("#sheet"), /Limits may stop this/);
  await open("savedrule");
  await answers("app_strategy_look", (answer, { positions }) => ({ ...answer, cost: [`For ${positions[0]}.`], positions: answer.positions.map(position => ({ ...position, cost: [`For ${position.values}.`] })) }));
  await pick("opening_breakout");
  await page.waitForTimeout(900);  // The other steps are asked ahead.
  await page.press("#slide-opening_range_minutes", "ArrowRight");
  const { values, note } = await state();
  assert.ok(note.startsWith(`For ${values.split(" ").map(Number)}.`), `The slider stands at ${values}, and the cost is that of "${note}"`);
});
check("The words of times, days and approvals are true", async ({ page, open }) => {
  await open("savedrule");
  const [early, ...heads] = await page.evaluate(() => {
    const opened = Date.parse("2027-01-11T14:30:00Z"), spot = { marks: [], near: null, later: "", waits: "" }, head = (short, now) => headline({ day: { opened, now, short, seconds: 23400 }, spot, at: 0 })[0].replace(/\s/g, " ");
    return [hour({ opened }, -8e4).replace(/\s/g, " "), head("Mon", 9000), head("Today", 9000), head("Today", 23360)];
  });
  assert.equal(early, "Sun 11:16 AM", "A purchase of the day before reads as one of this day");
  assert.deepEqual(heads, ["No buy by 12:00 PM", "No buy yet", "No buy this day"]);
  assert.match(await page.evaluate(() => { told = { ...told, free: false }; draw(); return document.querySelector(".foot").innerText; }), /^Saved: Recent move/, "Nothing was approved");
});
check("What is saved is what stood there when Save was pressed", async ({ page, open, state, pick, answers, saved }) => {
  await open("savedrule");
  await pick("opening_breakout");
  await page.press("#slide-breakout_buffer_bps", "ArrowRight");
  await state();
  await answers("app_strategy_look", async (answer, { day }) => { if (day === "example") await new Promise(done => setTimeout(done, 500)); return answer; });
  await page.click("#do-save");
  await page.evaluate(() => { document.getElementById("rule-qqq_momentum").click(); sliderOf("opening_range_minutes").write(15); });
  await page.waitForFunction(() => !busy);
  assert.deepEqual([await saved(), await page.evaluate(() => [location.hash, refused?.text])], ["opening_breakout 30 4", ["#limits", undefined]]);
});

// ---------- Under a finger nothing moves away ----------
check("A tap on Save counts while a number is still in its field, and a tap in a field takes the old number away", async ({ page, open, state, box, pick, go, saved }) => {
  await open("savedrule");
  let at = await box("#exact-lookback_minutes");
  await page.touchscreen.tap(at.x + at.width - 12, at.y + 24);
  await page.keyboard.type("60");
  assert.equal(await page.inputValue("#exact-lookback_minutes"), "60", "The new number is written behind the old one");
  at = await box("#do-save");
  await page.touchscreen.tap(at.x + 100, at.y + 16);
  await page.waitForFunction(() => location.hash === "#limits", undefined, { timeout: 3000 }).catch(() => assert.fail("The tap on Save is lost"));
  assert.equal(await saved(), "qqq_momentum 60 30");
  await go("limits/rule", ".strat");
  await page.fill(MOVE, "0.45");
  assert.equal(await page.getAttribute("#do-save", "aria-disabled"), null, "Save is off while a right number is typed");
  await page.evaluate(() => document.getElementById("do-save").click());  // As a screen reader presses, with the focus still in the field.
  await page.waitForFunction(() => location.hash === "#limits", undefined, { timeout: 3000 }).catch(() => assert.fail("A press without the focus is lost"));
  assert.equal(await saved(), "qqq_momentum 60 45");
  await open("strategy", SIZES[2]);
  await page.fill(MOVE, "0.4");  // Reset now needs a line of its own.
  await page.evaluate(() => document.querySelector("#page .foot .btn").scrollIntoView());
  at = await box("#page .foot .btn");
  await page.touchscreen.tap(at.x + 40, at.y + 30);
  await page.waitForFunction(() => location.hash === "#limits/amounts", undefined, { timeout: 3000 }).catch(() => assert.fail("The tap on Next is lost"));
  await open("strategy");
  await pick("opening_breakout");
  assert.ok((await state()).note, "What this rule costs is not told");
  await page.evaluate(() => { window.foot = document.querySelector("#page .foot .btn"); });
  await pick("qqq_momentum");
  assert.ok(await page.evaluate(() => foot.isConnected), "Next is another button once Python has answered, so a tap in between is lost");
});
check("A finger that scrolls from the picture changes no moment and leaves nothing behind", async ({ page, open, state, box, swipe }) => {
  await open("speed", SIZES[1]);
  for (const [dx, dy] of [[-40, -120], [-60, -130], [50, -110]]) {
    const at = await box("#plot"), before = await state();
    const after = await swipe(at.x + 200, at.y + 100, dx, dy);
    assert.deepEqual([after.head, await page.evaluate(() => finger)], [before.head, undefined], `${dx}, ${dy}`);
    await page.evaluate(() => { document.getElementById("view").scrollTop = 0; });
  }
});
check("While Python computes, every row keeps its place", async ({ page, open, state, wait, release }) => {
  await open("savedrule");
  const places = () => page.evaluate(() => [".plot", ".scale", ".past", ".day", ".slide"].map(name => { const { top, height } = document.querySelector(name).getBoundingClientRect(); return `${name} ${Math.round(top)} ${Math.round(height)}`; }));
  for (const change of ["DO.day(look.days[1].id)", "(({ stops, write }) => write(stops[1]))(sliderOf('entry_bps'))", "DO.strategy('day')", "DO.strategy('close_momentum')"]) {
    const before = await places();
    await wait();
    await page.evaluate(`look.spots = {}; ${change}`);
    await page.waitForSelector(".plot.old");
    assert.deepEqual(await places(), before, change);
    assert.doesNotMatch(await page.evaluate(() => document.querySelector(".now").innerText), /\S/, "An old moment is told");
    await release();
    await state();
  }
});
check("The button is in sight, the sliders are long enough, and the times stand in order", async ({ page, open, state, pick }) => {
  for (const size of [[412, 892, 1], [360, 800, 1], [393, 851, 1], [673, 841, 1], [892, 412, 1], [412, 892, 1.3], [360, 800, 1.15], [1024, 768, 1], [1000, 700, 1], [700, 900, 1], [800, 1280, 1], [1280, 800, 1]]) for (const scene of ["savedrule", "strategy", "speed"]) {
    await open(scene, size);
    await page.evaluate(() => { document.documentElement.style.setProperty("--top", "32px"); document.documentElement.style.setProperty("--bot", "24px"); look.fitted = ""; draw(); });
    if (scene !== "speed") await pick("opening_breakout");
    await page.press(".glide input", "ArrowRight");
    await state();
    const wrong = await page.evaluate(() => {
      document.getElementById("view").scrollTop = 0;
      const wrong = [], { bottom } = document.querySelector(".foot .btn").getBoundingClientRect(), [first, , last] = [...document.querySelectorAll(".look .scale span")].map(node => node.getBoundingClientRect());
      if (bottom > innerHeight - 24) wrong.push(`the button ends at ${bottom}`);
      for (const node of document.querySelectorAll(".glide")) { const step = (node.clientWidth - 28) / (node.querySelectorAll("i:not(.home)").length); if (step < 24) wrong.push(`${step.toFixed()} px from step to step`); }
      if (Math.abs(first.top - last.top) > 1 || last.left < first.right) wrong.push("the closing time is not at the end");
      return wrong;
    });
    assert.deepEqual(wrong, [], `${size}, ${scene}`);
  }
});

// ---------- What is seen explains itself ----------
check("Every setting is explained, and its button says what it does", async ({ page, open, state }) => {
  await open("strategy");
  await page.press(BACK, "ArrowLeft");
  await state();
  assert.match(await page.innerText("#do-reset-lookback_minutes"), /^Reset/);
  await page.click(".slide .set a");
  await page.waitForSelector("#sheet .facts");
  assert.match(await page.innerText("#sheet"), /^Look back\s+Compares QQQ with its price this long ago\./);
  await page.click("#do-leave-sheet");
  await page.waitForFunction(() => document.activeElement.matches(".set a"));
  assert.deepEqual(await page.evaluate(() => setup.strategies.flatMap(rule => rule.sliders.filter(({ key }) => !settingOf(rule, key).help).map(({ key }) => `${rule.name} ${key}`))), []);
});
check("SQQQ is hollow, and funds without room for their name are named above", async ({ page, open, pick }) => {
  await open("strategy");
  assert.deepEqual(await page.evaluate(() => [document.querySelectorAll("#plot .inner").length, stretches(stage("f").spot).filter(({ fund }) => fund === "SQQQ").length]), [1, 1]);
  await open("speed");
  assert.deepEqual(await page.evaluate(() => ["TQQQ", "SQQQ"].filter(fund => ![...document.querySelectorAll("#plot text")].some(node => node.textContent === fund))), []);
  const edges = async () => page.evaluate(() => { const range = document.createRange(); range.selectNodeContents(document.querySelector(".day>.btn")); return Math.round(range.getBoundingClientRect().right); }), some = await edges();
  await pick("cash");
  assert.equal(await edges(), some, "\"0 buys\" stands elsewhere than \"8 buys\"");
  await open("speed", SIZES[1]);
  assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll(".pick>span:not(.sr)")].map(node => node.getBoundingClientRect()).filter(({ left }, i, all) => i && left - all[i - 1].right < 7.5).length), 0, "The cards touch");
  await open("savedrule", SIZES[2]);
  assert.ok(await page.evaluate(() => document.querySelector(".now .tri").getBoundingClientRect().left >= document.querySelector(".look,.plot").getBoundingClientRect().left && document.querySelector(".now .tri").getBoundingClientRect().left >= document.querySelector(".plot").getBoundingClientRect().left), "The triangle hangs out of its headline");
});
test("strategy: one clock, so what a choice costs is told in the time of the phone", async begin => {
  const app = await begin("strategy", { zone: "America/Los_Angeles" });
  await app.until("No picture", () => document.querySelector(".past[href]"));
  await app.read(() => DO.strategy("opening_breakout"));
  await app.has(".foot", "Start before 6:30 AM");
});
