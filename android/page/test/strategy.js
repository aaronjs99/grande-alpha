// The page Strategy: fingers, keys, fields, what is saved, and its words about money. Build the page first, then node test/strategy.js (needs Playwright with Chromium).
const assert = require("node:assert/strict"), path = require("node:path"), { pathToFileURL } = require("node:url"), { chromium } = require("playwright");

const SIZES = [[412, 892, 1], [360, 640, 1], [320, 568, 2], [892, 412, 1], [800, 1280, 1], [1280, 800, 1]], BACK = "#slide-lookback_minutes", MOVE = "#exact-entry_bps";
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined });
  const context = await browser.newContext({ hasTouch: true, isMobile: true, timezoneId: "America/New_York", reducedMotion: "reduce" }), page = await context.newPage(), cdp = await context.newCDPSession(page);
  page.on("pageerror", error => { throw error; });
  page.on("console", message => { if (message.type() === "error") throw Error(message.text()); });
  const settled = () => page.waitForFunction(() => { const { rule, spot, error } = stage(look.mode); return (!rule?.name || spot || error) && !document.querySelector(".plot.old"); });
  const load = async (scene, at = "", text = 1) => {
    await page.goto("about:blank");
    await page.goto(`${pathToFileURL(path.join(__dirname, "../dist/demo/index.html")).href}?scene=${scene}&seed=1&text=${text}${at}`);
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

  // ---------- A finger that scrolls changes nothing; only the knob is dragged ----------
  const track = '[data-slide="lookback_minutes"]', knob = `${track} .knob`;
  for (const [where, dx] of [[track, 4], [track, 40], [knob, 3], [knob, -40]]) {
    await open("strategy", SIZES[1]);
    await page.evaluate(() => { document.getElementById("view").scrollTop = 60; });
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

  // ---------- A moment is chosen when the finger is lifted, or moves sideways ----------
  await open("speed");
  at = await box("#plot");
  const first = await state();
  await touch("touchStart", { x: at.x + at.width - 6, y: at.y + 60 });
  assert.equal((await state()).head, first.head, "A finger that only touches the picture has chosen");
  await touch("touchEnd");
  const late = await state();
  assert.notEqual(late.head, first.head, "A tap on the picture does nothing");
  assert.notEqual((await swipe(at.x + at.width - 10, at.y + 60, 20 - at.width, 2)).head, late.head, "A finger along the picture does nothing");
  await page.click("#do-mark-1");
  assert.equal(await page.evaluate(() => stage("paper").at), 1, "The arrow does not lead to the next moment");

  // ---------- Fields and keys ----------
  await open("strategy");
  assert.deepEqual(await type(MOVE, "0,45").then(({ values, help }) => [values, help]), ["120 0.45", ""], "A comma is no point");
  for (const text of ["", "abc", "0.2", "5", "1.2.3"]) assert.deepEqual(await type(MOVE, text).then(({ values, help }) => [values, help]), ["120 0.45", "0.30 to 1.00 percent"], `"${text}" was taken`);
  assert.deepEqual(await type(MOVE, "0.6").then(({ values, help }) => [values, help]), ["120 0.60", ""], "A right value leaves the fault");
  const steps = [];
  await page.focus(BACK);
  for (const key of ["ArrowLeft", "Home", "End", "ArrowRight", "ArrowLeft"]) { await page.press(BACK, key); const { values, focus } = await state(); steps.push(values.split(" ")[0]); assert.equal(`#${focus}`, BACK, "The slider lost the focus"); }
  assert.equal(steps.join(), "105,31,120,120,105", "Keys do not lead from step to step");
  await page.click("#do-reset-lookback_minutes");
  assert.equal((await state()).values, "120 0.60", "Preset sets another slider too");

  // ---------- What was saved stays until it is changed, and is asked for as a whole rule that Python has checked ----------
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
  assert.equal(costs.note, "Day only. The night goes off. Buys from tomorrow. Needs your approval.");
  await page.press("#slide-breakout_buffer_bps", "ArrowRight");
  await state();
  await page.click("#do-save");
  await page.waitForFunction(() => setup.document.strategy.name === "opening_breakout");
  assert.deepEqual(await page.evaluate(() => [setup.document.strategy.parameters, setup.document.scope.night, setup.night]), [{ opening_range_minutes: 30, breakout_buffer_bps: 4 }, false, true], "Not what was chosen is saved, or the night was forgotten");
  await page.evaluate(() => { location.hash = "limits/rule"; });
  assert.equal((await pick("qqq_momentum")).note, "The night goes on. Needs your approval.");

  // ---------- An answer never shows another rule, day or value ----------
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

  // ---------- While Live runs: what GRANDE did, and nothing else is told as done. Nothing here changes the session ----------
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

  // ---------- Practice: every rule, no cost, nothing pale, and its settings reach the run ----------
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

  // ---------- Every state says that there is no proven edge, and every size keeps its picture, its targets and Close ----------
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
      await pick(name);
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

  // ---------- What has the focus is in sight, and has a name ----------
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
  await browser.close();
  console.log("Strategy: fingers, keys, fields, choices, records, words and sizes hold.");
})();
