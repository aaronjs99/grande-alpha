// The owner's path through the built page, with the made-up engine. After build.py: node test/page.js (needs Playwright with Chromium, and python3 for judge.py).
const assert = require("node:assert/strict"), fs = require("node:fs"), path = require("node:path"), { spawnSync } = require("node:child_process"), { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const dist = name => pathToFileURL(path.join(__dirname, "../dist", name)).href;

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined });

  /** Open a situation and return short ways to look at the page and to use it. */
  async function open(scene, zone = "America/New_York", file = "demo/index.html") {
    const context = await browser.newContext({ viewport: { width: 360, height: 780 }, timezoneId: zone, hasTouch: true }), page = await context.newPage();
    page.on("pageerror", error => { throw error; });
    page.on("console", note => { if (note.type() === "error" && !/fixture/.test(note.text())) throw Error(note.text()); });
    await page.goto(`${dist(file)}?scene=${scene}&seed=1`);
    await page.waitForSelector("#page h1");
    await page.evaluate(() => {
      window.sent = [];
      window.changed = {};
      const { postMessage: send, onmessage: receive } = window.GrandeHost || {};
      if (!send) return;
      GrandeHost.postMessage = text => { sent.push(JSON.parse(text)); return send(text); };
      GrandeHost.onmessage = ({ data }) => {
        const reply = JSON.parse(data);
        const change = changed[sent.find(request => request.id === reply.id)?.operation];
        if (reply.ok) for (const [name, value] of Object.entries(change || {})) reply.result[name] = value && value.constructor === Object ? { ...reply.result[name], ...value } : value;
        receive({ data: JSON.stringify(reply) });
      };
    });
    const has = (box, text) => page.waitForFunction(([box, text]) => document.querySelector(box)?.innerText.replace(/\s+/g, " ").includes(text), [box, text], { timeout: 5e3 })
      .catch(async () => assert.fail(`${scene}: "${text}" is not in ${box}: ${await page.innerText(box).catch(() => "nothing")}`));
    const gone = selector => page.waitForFunction(selector => !document.querySelector(selector), selector, { timeout: 5e3 });
    return {
      page, has, gone, tap: id => page.click(`#${id}`), type: (id, text) => page.fill(`#${id}`, text), close: () => context.close(),
      tab: name => page.click(`.tabs [href="#${name}"]`),
      /** Open a sheet by its link on the page, and close it again. */
      sheet: async name => { await page.click(`#page [href="#${name}"]`); await page.waitForSelector(`#sheet [data-k="${name}"]`); },
      leave: async () => { await page.click("#do-leave"); await gone("#sheet section"); },
      stop: () => page.getAttribute("#stop", "aria-label"),
      focus: () => page.evaluate(() => `${document.activeElement.tagName} ${document.activeElement.id} ${document.activeElement.value ?? ""}`.trim()),
      /** From now on the engine's answer to this request is changed; what stands in an object of it is added there. */
      change: (name, answer) => page.evaluate(([name, answer]) => { changed[name] = answer; }, [name, answer]),
      sent: name => page.evaluate(name => sent.filter(request => request.operation === name).map(request => request.payload), name),
      /** A refusal opens the sheet of its field and stands there; the field has the focus. */
      refused: async (id, text) => {
        await has(`#${id}-fault`, text);
        const field = await page.evaluate(id => { const box = document.getElementById(id); return [document.activeElement === box, box.getAttribute("aria-invalid"), box.getAttribute("aria-describedby")]; }, id);
        assert.ok(field[0] && field[1] === "true" && field[2].includes(`${id}-fault`), `${id}: ${field}`);
      },
    };
  }

  // ---------- What the demo says of a moment is what the real judge says of it ----------
  const moments = [];
  const compare = async (app, name) => moments.push([name, ...await app.page.evaluate(async () => { const { told, day, android } = await ask("app_now", { device }); return [JSON.parse(GrandeHost.asked), { told, day, android }]; })]);
  /** The same moment with everything else that live_data.py can say of the rule, now or for ten minutes, and with a holding that nobody can sell. */
  const NOTES = { collecting: ["Collecting 30 minutes of prices"], warming: ["Building the opening range"], later: ["This rule only buys in the last half hour"], ready: [""], no_prices: ["No fresh QQQ price", "The QQQ quote is too wide"],
    not_today: ["Missed the opening price. This rule waits for the next trading day", "Missed the opening price. TQQQ will be sold within 12 minutes without a signal", "Missed the opening price. TQQQ will be sold now"] };
  const [rule] = /def _rule_state[^]*?\n    async def/.exec(fs.readFileSync(path.join(__dirname, "../../../scripts/data/live_data.py"), "utf8"));
  assert.deepEqual([...new Set(rule.match(/return .*/g).flatMap(line => line.match(/(?<=")\w+(?=")/g)))].sort(), Object.keys(NOTES).sort(), "live_data.py knows other states of a rule");
  async function imagine(app, scene) {
    const cases = Object.entries(NOTES).flatMap(([state, notes]) => notes.flatMap(note => [0, 10].flatMap(minutes => [[], ["TQQQ"]].map(unsold => [`${scene}, ${state} "${note}", ${minutes} minutes, ${unsold}`, { rule_state: state, rule_note: note, warmup_minutes: 31 },
      { status: "HOLDING_WITHOUT_DATA", reasons: ["TQQQ: 3 of 45 minutes"] }, minutes, [...unsold, ...state === "ready" || state === "later" ? [] : state === "no_prices" ? ["signal", "QQQ"] : ["signal"]]]))));
    // An approval that ends before the sale, and one that has not begun or has only just begun.
    for (const [until, from, checked = 0] of [[11, -60], [60, 30], [60, -4], [60, -5.8, 5.9], [60, 1500]]) cases.push(...cases.filter(([name]) => /12 min|"No fresh/.test(name)).slice(0, 8).map(([name, ...rest]) => [`${name}, approved from ${from} to ${until}, checked ${checked} minutes ago`, ...rest, [from, until], checked]));
    for (const reason of ["TQQQ: ORDER_RATE_LIMIT", "ORDER_RATE_LIMIT", "TQQQ: QUOTE_NOT_EXECUTABLE"]) cases.push([`${scene}, ${reason}`, {}, { status: "RISK_BLOCKED", reasons: [reason] }, 0, []]);
    moments.push(...await app.page.evaluate(cases => cases.map(([name, coverage, cycle, minutes, lacks, approved, checked]) => {
      const asked = JSON.parse(GrandeHost.asked), [status, , today] = asked;
      if (checked) status.last_cycle.at = new Date(Date.parse(today.now) - checked * 6e4).toISOString();
      const since = new Date(Date.parse(status.last_cycle.at) - minutes * 6e4).toISOString();
      Object.assign(status.data_coverage, coverage);
      Object.assign(status.last_cycle, cycle, { without: Object.fromEntries(lacks.map(name => [name, [since, name === "TQQQ" ? "QUOTE_NOT_EXECUTABLE" : ""]])) });
      if (approved) [today.approval.starts_at, today.approval.expires_at] = approved.map(minutes => new Date(Date.parse(today.now) + minutes * 6e4).toISOString());
      const { told, day, android } = GrandeHost.view(...JSON.parse(JSON.stringify(asked)));
      return [name, asked, { told, day, android }];
    }), cases));
  }
  const plain = value => Array.isArray(value) ? value.map(plain) : value && typeof value === "object" ? Object.fromEntries(Object.entries(value).map(([name, value]) => [name, plain(value)]))
    : typeof value === "number" ? +value.toFixed(6) : /^\d{4}-\d\d-\d\dT/.test(value) ? Date.parse(value) : typeof value === "string" ? value.replace(/\s+/g, " ") : value;
  function judged() {
    const { stdout, stderr } = spawnSync("python3", [path.join(__dirname, "judge.py")], { input: JSON.stringify(moments.map(([, asked]) => asked)), env: { ...process.env, TZ: "America/New_York" }, encoding: "utf8", maxBuffer: 1e9 });
    assert.ok(stdout, stderr);
    JSON.parse(stdout).forEach(({ told, day, android }, i) => assert.deepEqual(plain(moments[i][2]), plain({ told, day, android }), `The demo says something else of "${moments[i][0]}" than situation.py`));
  }

  // ---------- Every situation: few words, STOP in reach, every holding named, nothing covered ----------
  /** What stands on the screen before anything is opened. */
  const look = page => page.evaluate(() => {
    const texts = [], walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) {
      const node = walk.currentNode, box = node.parentElement;
      if (!node.data.trim() || box.closest("script,style,.sr,.word i,details>:not(summary)") || !box.getClientRects().length) continue;
      const range = document.createRange();
      range.selectNodeContents(node);
      texts.push({ text: node.data.trim(), counted: !box.closest(".dock,.scale,#labels,#demo"), still: !box.closest("#top,.dock"), rects: [...range.getClientRects()].map(({ left, top, right, bottom, height }) => [left, top + height * .2, right, bottom - height * .15]) });  // Without the air of the font.
    }
    const crossed = [];
    texts.forEach((a, i) => texts.slice(i + 1).forEach(b => {
      if (a.still === b.still && a.rects.some(p => b.rects.some(q => p[0] < q[2] - 1 && q[0] < p[2] - 1 && p[1] < q[3] && q[1] < p[3]))) crossed.push(`${a.text} | ${b.text}`);
    }));
    const stop = document.getElementById("stop").getBoundingClientRect(), hit = document.elementFromPoint(stop.x + stop.width / 2, stop.y + stop.height / 2);
    return {
      crossed, words: texts.filter(item => item.counted).map(item => item.text).join(" ").split(/\s+/),
      stop: hit?.id === "stop" && stop.top >= 0 && stop.bottom <= innerHeight && stop.right <= innerWidth && stop.width >= 82,
      wide: document.documentElement.scrollWidth - innerWidth, most: shown === "live" && told.free && step() > 1 ? { 2: 22, 3: 18, 4: 45 }[step()] : told.troubles.length ? 20 : 14, held: told.held, page: shown,
      picture: document.getElementById("sky").getAttribute("aria-hidden"), titles: document.querySelectorAll("#page h1").length,
      twice: document.querySelector("#page h1").innerText === document.getElementById("strip").innerText, low: [...document.querySelectorAll(".rows a")].filter(row => row.offsetHeight < 48).length,
    };
  });
  const list = await open("first");
  await list.tap("demo");
  await list.has("#sheet", "Everything is made up");
  const scenes = await list.page.$$eval('#sheet [href^="?scene="]', links => links.map(link => link.search.slice(7)));
  await list.close();
  assert.ok(scenes.length >= 40);
  const sizes = [[360, 780, 1], [320, 568, 2], [740, 360, 1], [360, 330, 2], [1180, 820, 1]];
  for (const scene of scenes) {
    const app = await open(scene);
    if (/approve|restricted/.test(scene)) await app.page.waitForFunction(() => review);
    if (scene === "results") await app.has("#page", "the same money in QQQ");
    await compare(app, scene);
    for (const [width, height, scale] of sizes) {
      await app.change("app_device", { font_scale: scale });
      await app.page.setViewportSize({ width, height });
      await app.page.waitForFunction(size => parseFloat(document.documentElement.style.fontSize) === size, (Math.min(width, height) < 600 ? 100 : 125) * scale);
      await app.page.waitForTimeout(160);
      const seen = await look(app.page), where = `${scene} at ${width} x ${height}`;
      assert.deepEqual(seen.crossed, [], `${where}: words cross`);
      assert.ok(seen.stop, `${where}: STOP cannot be pressed`);
      assert.ok(seen.wide <= 0, `${where}: ${seen.wide} px too wide`);
      assert.ok(seen.words.length <= seen.most, `${where}: ${seen.words.length} words, at most ${seen.most}: ${seen.words.join(" ")}`);
      if (height < 381) {  // What dims the words behind the header must not cover the page.
        const veil = await app.page.evaluate(() => { scrollTo(0, 20); const top = document.getElementById("top"), veil = parseFloat(getComputedStyle(top, "::before").height) - top.offsetHeight; scrollTo(0, 0); return veil; });
        assert.ok(veil < 20, `${where}: the header covers ${veil} px of the page`);
      }
      assert.ok(seen.titles === 1 && seen.picture === "true" && !seen.twice && !seen.low, where);
      if (seen.held && seen.page !== "paper" && !/differs/.test(scene)) assert.ok(seen.words.join(" ").includes(seen.held), `${where}: ${seen.held} is not named: ${seen.words.join(" ")}`);
      // The same with every sheet of this page.
      for (const link of await app.page.$$eval(`#page a[href^="#${seen.page}/"]`, links => links.map(link => link.hash))) {
        await app.page.evaluate(link => { location.hash = link; }, link);
        await app.page.waitForSelector("#sheet h2");
        const sheet = await look(app.page);
        assert.ok(sheet.stop, `${where} ${link}: STOP cannot be pressed`);
        assert.deepEqual(sheet.crossed, [], `${where} ${link}: words cross`);
        assert.ok(sheet.wide <= 0, `${where} ${link}: ${sheet.wide} px too wide`);
        await app.leave();
      }
    }
    if (/watching|holding/.test(scene)) await imagine(app, scene);
    await app.close();
  }
  judged();

  // ---------- The first opening is calm, and paper never shows as real ----------
  let app = await open("first");
  await app.has("#strip", "GRANDE Alpha");
  await app.has("h1", "12");
  await app.has("#page", "minutes until the market opens");
  assert.equal(await app.stop(), "STOP. Nothing is running now");
  // A sheet takes the focus and gives it back; its button, Escape and Back close it and stop nothing.
  for (const close of [() => app.leave(), () => app.page.keyboard.press("Escape"), () => app.page.goBack()]) {
    await app.sheet("today/details");
    assert.equal(await app.focus(), "H2");
    await app.has("#sheet", "Ten years of prices showed no clear advantage");
    await close();
    await app.gone("#sheet section");
    assert.equal(await app.page.evaluate(() => document.activeElement.hash), "#today/details");
  }
  assert.equal((await app.sent("stop")).length, 0);
  await app.tab("paper");
  await app.sheet("paper/details");
  await app.type("paper-trade_cash", "2000");
  await app.tap("do-paperStart");
  await app.refused("paper-trade_cash", "each buy must be $1 up to virtual cash");
  await app.type("paper-trade_cash", "100");
  await app.tap("do-paperStart");
  await app.gone("#sheet section");
  await app.has("#page", "of 30 minutes");
  assert.ok(await app.page.evaluate(() => document.documentElement.classList.contains("print")));
  assert.equal(await app.focus(), "H1", "The focus is lost after the start");
  assert.equal(await app.stop(), "STOP play money");
  await app.tab("today");
  await app.has("h1", "No real money trades");
  for (const [page, mark] of [["live", "GRANDE Alpha"], ["trades", "Real money"], ["paper", "Demo"], ["today", "Demo"]]) {
    await app.tab(page);
    await app.page.waitForFunction(([page, mark]) => shown === page && $("strip").textContent === mark, [page, mark]);  // The demo hides its second "Demo".
  }
  assert.deepEqual(await app.page.evaluate(() => { const { kind, light, curve, seen, held } = goal.view; return [kind, light, curve, seen, held]; }), ["live", "none", [], [], []], "A paper run is drawn as a real day");
  await app.tap("stop");
  await app.has("#message", "Play money stopped");

  // ---------- Paper has a rule of its own: chosen under one quiet line, its settings one tap away, sent exactly as typed ----------
  await app.tab("paper");
  await app.has("#page", "Stocks and crypto");
  assert.equal((await app.sent("research_paper_start")).at(-1).strategy, undefined);
  await app.sheet("paper/rule");
  const catalog = await app.page.evaluate(() => setup.strategies);
  assert.equal(await app.page.locator("[name=paper-rule]").count(), catalog.length);
  for (const { label, what } of catalog) await app.has("#sheet", `${label} ${what}`);
  await app.page.click("#paper-rule-opening_breakout");
  await app.page.click("details#paper-rule-opening_breakout-settings summary");
  await app.page.selectOption("#paper-rule-opening_breakout-step", "300");
  await app.type("paper-rule-opening_breakout-breakout_buffer_bps", "nothing");
  await app.leave();
  await app.has("#page", "Next: Breakout");
  await app.tap("do-paperStart");
  await app.refused("paper-rule-opening_breakout-breakout_buffer_bps", "Enter more than 0");
  await app.type("paper-rule-opening_breakout-breakout_buffer_bps", "4.5");
  await app.leave();
  await app.tap("do-paperStart");
  await app.has("#page", "Day 1 of 2");
  await app.has("#page", "Breakout");
  const breakout = catalog.find(rule => rule.profile.name === "opening_breakout").profile, traded = { ...breakout, interval_seconds: 300, parameters: { ...breakout.parameters, breakout_buffer_bps: 4.5 } };
  assert.deepEqual((await app.sent("research_paper_start")).at(-1).strategy, traded);
  assert.equal(await app.page.locator('#page [href="#paper/rule"]').count(), 0, "A running rule looks as if it could be changed");
  await app.tap("stop");
  await app.has("#message", "Play money stopped");
  await app.sheet("paper/details");
  await app.has("#sheet", "The rule is the same as in live trading, but fills and limits are not");
  await app.page.click("#used summary");
  await app.has("#used", "Distance from the range (0.01%) 4.5");
  await app.leave();

  // ---------- Set up, review and approve. Python's refusals stand at their fields ----------
  await app.tab("live");
  await app.has("h1", "Real money");
  await app.has("#page", "GRANDE can read all your accounts");
  await app.tap("do-connect");
  await app.has("h1", "Your limits");
  // The button names what is still to choose and leads there; nothing can be saved before.
  assert.equal(await app.page.locator("#do-save").count(), 0);
  assert.equal(await app.page.getAttribute("#page .slip", "href"), "#live/funds");
  // Whoever types amounts of his own finds the technical fields filled with the example's values, and can change them.
  await app.sheet("live/more");
  assert.equal(await app.page.inputValue("#f-max_spread_bps"), "");
  await app.leave();
  await app.sheet("live/amounts");
  for (const [key, value] of Object.entries({ max_order_usd: 50, max_exposure_usd: 200, max_daily_notional_usd: 300, max_orders: 6, max_daily_loss_usd: 20 })) await app.type(`f-${key}`, `${value}`);
  assert.equal(await app.page.locator("#do-example").count(), 0);
  await app.leave();
  assert.equal(await app.page.locator('#page .slip[href="#live/more"], #page .open').count(), 2, "More than the funds and the time is still to choose");
  await app.sheet("live/more");
  assert.deepEqual(await app.page.$$eval("#f-max_spread_bps, #f-max_quote_age_seconds, #f-max_orders_per_minute", fields => fields.map(field => field.value)), ["20", "8", "1"]);
  assert.deepEqual(await app.page.evaluate(() => { const { scope } = documentFromForm(); return PACE.map(key => scope[key]); }), [20, 8, 1]);
  await app.leave();
  await app.page.evaluate(() => { for (const id in form) if (id.startsWith("f-")) delete form[id]; draw(); });
  await app.sheet("live/amounts");
  await app.tap("do-example");
  await app.leave();
  await app.has("#page", "Buys up to $100");
  await app.sheet("live/time");
  assert.equal(await app.page.getAttribute("#do-ends-hour", "aria-pressed"), "true");
  assert.equal(await app.page.$eval("#do-ends-close", end => getComputedStyle(end).textDecorationLine), "underline", "A choice does not look like one");
  await app.leave();
  await app.has("#page", "Rule Recent move");  // The choice for paper changes nothing here.
  assert.equal(await app.page.evaluate(() => chosenFunds().length), 0, "The example chose a fund");
  await app.page.click('#page .slip[href="#live/funds"]');
  await app.page.check("#f-TQQQ");
  await app.leave();
  await app.sheet("live/amounts");
  assert.equal(await app.page.inputValue("#f-max_orders"), "5");
  await app.type("f-max_orders", "2.5");
  await app.leave();
  await app.tap("do-save");
  await app.refused("f-max_orders", "Enter a positive whole number");
  await app.type("f-max_orders", "5");
  await app.type("f-max_daily_loss_usd", "0,500");
  await app.leave();
  await app.tap("do-save");
  await app.refused("f-max_daily_loss_usd", "Enter a positive number");
  await app.type("f-max_daily_loss_usd", "1,000");
  await app.has(".plainly", "no buys after $1,000 loss");
  await app.type("f-max_daily_loss_usd", "5");
  await app.type("f-max_order_usd", "500");
  assert.equal(await app.page.innerText(".plainly"), "");
  await app.leave();
  await app.has("#page", "Amounts Check");
  assert.ok(!/buys up to/i.test(await app.page.innerText("#page")), "Amounts that contradict each other are shown as agreed");
  await app.tap("do-save");
  await app.refused("f-max_order_usd", "Not more than Buys up to or Traded a day");
  await app.type("f-max_order_usd", "10");
  await app.has(".plainly", "$10 per order, $200 and 5 orders a day, buys up to $100, no buys after $5 loss");
  await app.leave();
  await app.sheet("live/account");
  await app.has("#sheet", "The full number, ends 4821");
  await app.type("f-account_number", "5550004812");
  await app.leave();
  await app.tap("do-save");
  await app.refused("f-account_number", "This is not the connected account, which ends 4821");
  await app.type("f-account_number", "4821");  // The digits that the screens show.
  await app.leave();
  await app.tap("do-save");
  await app.refused("f-account_number", "Enter the whole number");
  await app.type("f-account_number", "9990004821");
  await app.leave();
  await app.tap("do-save");
  await app.tap("do-review");
  await app.refused("f-account_number", "None of your accounts that allow Agentic trading has this number");
  await app.type("f-account_number", "5550004821");
  await app.leave();
  await app.sheet("live/amounts");
  await app.type("f-max_order_usd", "0.001");
  await app.leave();
  await app.tap("do-save");
  await app.refused("f-max_order_usd", "Enter at least 0.01");
  await app.type("f-max_order_usd", "10");
  await app.leave();
  await app.tap("do-save");
  await app.has("#page", "Account 4821 buys up to $100");
  await app.has("#strip", "Not trading yet");
  await app.tap("do-review");
  const example = catalog.find(rule => rule.profile.name === "qqq_momentum").profile, saved = (await app.sent("app_setup_save")).at(-1).document;
  assert.deepEqual([saved.schema_version, saved.strategy], [2, example]);
  for (const term of ["buys up to $100", "$10 per order", "Rule: Recent move", "TQQQ", "until 10:18 AM", "$200 daily", "5 orders", "No buys after $5 loss", "You can lose all of it", "No proven edge", "STOP does not sell", "One device only"]) await app.has("#page", term);
  assert.equal(await app.page.innerText("#strip"), "");
  await app.has("#page", "Account 4821 buys up to $100");
  for (const wrong of ["", "AUTHORIZ", "AUTHORIZE IT"]) {
    await app.type("word-approve", wrong);
    assert.ok(await app.page.isDisabled("#do-approve"), `"${wrong}" was accepted`);
  }
  await app.type("word-approve", "authorize");  // Small letters look like capitals and count as such.
  assert.equal(await app.page.evaluate(() => getComputedStyle(document.getElementById("word-approve")).textTransform), "uppercase");
  await app.page.waitForTimeout(2500);  // A round of reading must not take away what was typed, nor the focus.
  assert.equal(await app.focus(), "INPUT word-approve authorize");
  // The terms can be opened without losing the word.
  await app.sheet("live/details");
  await app.has("#sheet", "Rule Recent move");
  await app.has("#sheet", "Ten years of prices showed no clear advantage");
  await app.page.click("#full summary");
  await app.has("#full", "Only one device may trade an account");
  await app.has("#full", "The loss stop only blocks buying");
  assert.match((await app.page.innerText(".code")).replace(/\s/g, ""), /^[0-9a-f]{64}$/);
  await app.leave();
  assert.equal(await app.page.inputValue("#word-approve"), "authorize");
  // Back in the middle of a word turns the whole page, also the mark of its tab.
  await app.page.focus("#word-approve");
  await app.page.keyboard.type("s");
  await app.page.evaluate(() => { location.hash = "today"; });
  await app.page.waitForFunction(() => document.querySelector("nav [aria-current]").hash === "#today" && document.activeElement.tagName === "H1");
  await app.page.goBack();
  await app.type("word-approve", "authorize");
  await app.tap("do-approve");
  await app.has("#strip", "Live 4821");
  await app.has("#page", "minutes until the market opens");
  assert.match((await app.sent("authorize"))[0].phrase, /^AUTHORIZE [0-9a-f]{64}$/);
  assert.equal(await app.page.evaluate(() => scrollY), 0);

  // Back moves between the pages and stops nothing. The mark and STOP stay in sight.
  await app.tab("trades");
  await app.has("h1", "No result yet");
  await app.page.goBack();
  await app.has("#page", "minutes until the market opens");
  assert.equal((await app.sent("stop")).length, 2);
  await app.sheet("today/details");
  await app.page.evaluate(() => scrollTo(0, 1e6));
  assert.ok(await app.page.evaluate(() => ["strip", "stop"].every(id => { const box = document.getElementById(id).getBoundingClientRect(); return box.top >= 0 && box.bottom <= innerHeight; })));
  assert.equal(await app.stop(), "STOP live trading");
  await app.tap("stop");  // Also above an open sheet.
  await app.has("#message", "Sent orders can still fill");
  await app.has("h1", "Stopped");
  await app.close();

  // Robinhood refuses its sign-in page on a phone, so the link goes to a PC and the address of its last page comes back. Neither STOP nor
  // anything else waits for that, and another link can be asked for. The first one then ends without a word and leaves the second one alone.
  app = await open("first");
  await app.tab("live");
  await app.page.evaluate(() => {
    const send = GrandeHost.postMessage;
    window.asked = {};
    GrandeHost.postMessage = text => { const { id, operation, payload } = JSON.parse(text); if (/connect|link|signed/.test(operation)) (asked[operation] = asked[operation] || []).push({ id, ...payload }); else send(text); };
  });
  const asked = name => app.page.evaluate(name => asked[name]?.length || 0, name), reply = (name, answer) => app.page.evaluate(([name, answer]) =>
    GrandeHost.onmessage({ data: JSON.stringify({ id: asked[name].shift().id, ...answer }) }), [name, answer]);
  const open_ = link => app.change("app_now", { sign_in: link });
  await app.tap("do-connect");
  await app.has("#do-connect", "Connecting");
  await app.page.evaluate(() => document.getElementById("do-connect").click());
  assert.equal(await asked("connect"), 1, "A double tap begins two sign-ins");
  await open_("https://example.com/first");
  await app.has("h1", "Sign in on a PC");
  await app.has("#page .slip", "Send link");
  assert.match(await app.focus(), /^H1/);
  const few = async () => { const { words } = await look(app.page); assert.ok(words.length <= 25, `${words.length} words: ${words.join(" ")}`); };
  await few();
  await app.tap("do-sendLink");
  assert.equal(await app.page.evaluate(() => asked.app_send_link[0].link), "https://example.com/first");
  await reply("app_send_link", { ok: false, error: "This phone has nothing to send the link with" });
  await app.has("#message", "nothing to send the link with");
  await app.has("#page .slip", "Send link");  // Nothing was sent.
  const twice = () => app.page.evaluate(() => { for (let i = 0; i < 2; i++) document.querySelector("#page .slip").click(); });
  await twice();
  assert.equal(await asked("app_send_link"), 1, "A double tap sends the link twice");
  await reply("app_send_link", { ok: true, result: {} });
  await twice();
  assert.deepEqual([await asked("app_send_link"), await app.page.evaluate(() => location.hash)], [0, "#live"], "A double tap goes on to Paste");
  await app.has("#page .slip", "Paste");
  assert.equal(await app.page.innerText("#message"), "");
  await few();
  await app.sheet("live/details");
  await app.has("#sheet", "GRANDE needs a cash account");
  await app.page.evaluate(() => { changed.app_now = { sign_in: "" }; document.getElementById("do-connect").click(); });  // A new link. The old one is of no use any more.
  await app.gone("#sheet section");
  await app.has("#do-connect", "Connecting");
  await reply("connect", { ok: false, error: "Another sign-in has taken over" });
  await app.page.waitForTimeout(300);
  assert.equal(await app.page.innerText("#message"), "");
  await open_("https://example.com/second");
  await app.has("#page .slip", "Send link");
  // The share list answers only after a newer link was made. That one has not been sent.
  await app.tap("do-sendLink");
  await app.sheet("live/details");
  await app.page.evaluate(() => { changed.app_now = { sign_in: "" }; document.getElementById("do-connect").click(); });
  await app.has("#do-connect", "Connecting");
  await open_("https://example.com/newer");
  await app.has("#page .slip", "Send link");
  await reply("app_send_link", { ok: true, result: {} });
  await app.page.waitForFunction(() => !sending);
  await app.has("#page .slip", "Send link");
  await reply("connect", { ok: false, error: "Another sign-in has taken over" });
  await app.sheet("live/address");
  assert.ok(await app.page.isDisabled("#do-signedIn"));
  await app.type("address", "https://robinhood.com/");
  await app.tap("do-signedIn");
  await app.has("#do-signedIn", "Connecting");
  await reply("app_signed_in", { ok: false, error: "That is not the whole address" });
  await app.refused("address", "That is not the whole address.");
  await app.tap("stop");
  await app.has("#message", "Nothing was running");
  await app.tab("live");
  await app.has("h1", "Sign in on a PC");  // STOP blocks orders; the link still waits.
  await app.sheet("live/address");
  assert.equal(await app.page.inputValue("#address"), "https://robinhood.com/");
  await app.type("address", "http://localhost:37654/callback?code=1&state=2");
  await app.tap("do-signedIn");
  await app.page.waitForFunction(() => asked.app_signed_in?.length);
  assert.equal(await app.page.evaluate(() => asked.app_signed_in[0].address), "http://localhost:37654/callback?code=1&state=2");
  await open_("");
  await app.page.evaluate(() => refresh(true));
  await app.has("#do-signedIn", "Connecting");  // It waits for its own answer.
  await reply("app_signed_in", { ok: true, result: { connected: true, accounts: [{ masked: "4821", agentic_allowed: true }] } });
  await app.gone("#sheet section");
  await app.has("#do-connect", "Connect Robinhood");  // The made-up engine knows nothing of it.
  assert.deepEqual(await app.page.evaluate(() => [accounts.length, form.address, busy]), [1, "", ""]);
  await reply("connect", { ok: true, result: { connected: true, accounts: [{ masked: "4821", agentic_allowed: true }] } });
  // STOP before the link is there leaves this sign-in alone, and no second one begins beside it. Cancelled, it takes the address along.
  await app.tap("do-connect");
  await app.tap("stop");
  await app.has("#message", "Nothing was running");
  await app.tab("live");
  await app.has("#do-connect", "Connecting");
  await open_("https://example.com/third");
  await app.sheet("live/address");
  await app.type("address", "http://localhost:37654/callback?error=access_denied&state=3");
  await app.tap("do-signedIn");
  await app.page.waitForFunction(() => asked.app_signed_in?.length);
  await open_("");
  await reply("app_signed_in", { ok: false, error: "The sign-in was cancelled on Robinhood's page; connect again" });
  await app.has("#message", "Sign-in cancelled");
  await app.gone("#sheet section");
  assert.match(await app.focus(), /^H1/);
  assert.equal(await app.page.evaluate(() => form.address), "");
  assert.ok(await app.page.evaluate(() => SECONDS.connect) > 900);
  await reply("connect", { ok: false, error: "The sign-in was cancelled on Robinhood's page; connect again" });
  assert.equal(await app.page.getAttribute("#do-connect", "aria-disabled"), null);
  // The phone's own browser may bring the address. Then nothing waits for it here, also after a STOP.
  for (const stopped of [false, true]) {
    await app.tap("do-connect");
    await open_("https://example.com/other");
    await app.has("h1", "Sign in on a PC");
    if (stopped) await app.tap("stop");
    await app.tab("live");
    await app.sheet("live/address");
    await app.type("address", "half");
    await open_("");
    await reply("connect", { ok: true, result: { connected: true, accounts: [{ masked: "4821", agentic_allowed: true }] } });
    await app.gone("#sheet section");
    assert.match(await app.focus(), /^H1/);
    assert.deepEqual(await app.page.evaluate(() => [location.hash, form.address, busy]), ["#live", "", ""]);
  }
  // Neither STOP nor exit hides why a sign-in failed, or loses its own words to it.
  await app.tap("do-connect");
  await app.tap("stop");
  await app.tab("live");
  await reply("connect", { ok: false, error: "The sign-in port 37654 is in use by another program" });
  await app.has("#message", "Sign-in blocked by another app");
  await app.tap("do-connect");
  await open_("https://example.com/closing");
  await app.has("h1", "Sign in on a PC");
  await app.sheet("live/address");
  await app.type("address", "http://localhost:37654/callback?code=1&state=5");
  await app.tap("do-signedIn");
  await app.page.waitForFunction(() => asked.app_signed_in?.length);
  await app.page.evaluate(() => { DO.shutdown(); });
  await app.has("#message", "Nothing was running");
  for (const name of ["app_signed_in", "connect"]) await reply(name, { ok: false, error: "The broker runtime is closing" });
  await open_("");
  await app.page.waitForTimeout(300);
  await app.has("#message", "Nothing was running");
  await app.tab("live");
  await app.gone("#sheet section");
  // A time that runs out is told also after a wrong address.
  await app.tap("do-connect");
  await open_("https://example.com/slow");
  await app.has("h1", "Sign in on a PC");
  await app.sheet("live/address");
  await app.type("address", "half");
  await app.tap("do-signedIn");
  await reply("app_signed_in", { ok: false, error: "That is not the whole address" });
  await app.refused("address", "That is not the whole address.");
  await open_("");
  await reply("connect", { ok: false, error: "Request deadline expired" });
  await app.has("#message", "Sign-in took too long");
  await app.gone("#sheet section");
  // An answer that was asked for before a new link says nothing of it. Whoever comes back too late is told so.
  await open_("https://example.com/fourth");
  await app.has("h1", "Sign in on a PC");
  await app.page.evaluate(() => {
    const answer = GrandeHost.onmessage;
    GrandeHost.onmessage = event => {
      const { id } = JSON.parse(event.data);
      if (window.late || sent.find(request => request.id === id).operation !== "app_now") return answer(event);
      window.late = () => answer(event);
    };
    refresh();
  });
  await app.page.waitForFunction(() => window.late);
  await app.sheet("live/details");
  assert.equal(await app.page.evaluate(async () => {
    document.getElementById("do-connect").click();
    late();
    changed.app_now = { sign_in: "" };
    await new Promise(done => setTimeout(done));
    return signIn;
  }), "", "The link before is offered again");
  await app.has("#do-connect", "Connecting");
  await reply("connect", { ok: false, error: "timed out" });
  await app.has("#message", "Sign-in took too long");
  await app.page.click(".gear");
  await app.has("h1", "Settings");
  assert.deepEqual(await app.page.evaluate(() => [goal.view.light, goal.view.at]), ["none", -.35]);
  // Before the first run Paper speaks of the rule that is chosen.
  await app.tab("paper");
  await app.sheet("paper/details");
  await app.has("#sheet", "Paper has test rules of its own");
  await app.leave();
  await app.sheet("paper/rule");
  await app.page.click("#paper-rule-opening_breakout");
  await app.leave();
  await app.sheet("paper/details");
  await app.has("#sheet", "The rule is the same as in live trading");
  // With the keyboard open, a sheet stays in its place and the first tap on Done counts, also in a sheet that was opened from another one.
  await app.page.click('#sheet [href="#paper/rule"]');
  await app.page.click("#paper-rule-opening_breakout-settings summary");
  await app.page.waitForTimeout(500);
  await app.page.focus("#paper-rule-opening_breakout-opening_range_minutes");
  await app.page.setViewportSize({ width: 360, height: 480 });
  await app.page.waitForTimeout(300);
  assert.equal(await app.page.evaluate(() => document.documentElement.style.getPropertyValue("--high")), "780px", "The keyboard squeezes a sheet");
  await app.page.keyboard.type("1");
  await app.page.evaluate(() => scrollTo(0, 0));
  const { x, y } = await (await app.page.$("#do-leave")).boundingBox();
  await app.page.touchscreen.tap(x + 20, y + 20);
  await app.page.waitForSelector('#sheet [data-k="paper/details"]', { timeout: 5e3 });
  await app.page.setViewportSize({ width: 360, height: 780 });
  await app.leave();
  // Play money that STOP overtakes ends as soon as it has begun.
  await app.page.evaluate(() => { document.getElementById("do-paperStart").click(); stop(); });
  await app.page.waitForFunction(() => sent.filter(request => request.operation === "stop").length === 6 && !busy && !paperOn());
  // Play money does not wait for a sign-in.
  await app.tab("live");
  await app.tap("do-connect");
  await app.has("#do-connect", "Connecting");
  await app.tab("paper");
  await app.tap("do-paperStart");
  await app.page.waitForFunction(() => paperOn() && !busy);
  await app.close();

  // Another rule for the broker setup: only rules for real money are offered, what past prices say about each is one tap away, and the
  // rule is named again wherever it is saved, reviewed and approved. Python's limits on it stand at their fields.
  app = await open("review");
  await app.tap("do-edit");
  await app.sheet("live/rule");
  assert.deepEqual(await app.page.$$eval("[name=f-rule]", ticks => ticks.map(tick => tick.value)), catalog.filter(rule => rule.live).map(rule => rule.profile.name));
  for (const { label, told, live, profile: { name } } of catalog) if (live && told) {
    await app.page.click(`#f-rule-${name}`);
    await app.page.click(`details#f-rule-${name}-settings summary`);
    await app.has(`#f-rule-${name}-settings`, told);
    assert.match(told, /years of prices .* Other settings have not been tested\. At a minimum confidence/, label);
  }
  await app.type("f-rule-opening_breakout-opening_range_minutes", "90");
  await app.leave();
  await app.has("#page", "Rule Breakout");
  await app.tap("do-save");
  await app.refused("f-rule-opening_breakout-opening_range_minutes", "Enter at most 88. A fund held overnight is sold after 90 minutes without a signal");
  await app.page.selectOption("#f-rule-opening_breakout-step", "300");
  await app.leave();
  await app.tap("do-save");
  await app.refused("f-rule-opening_breakout-opening_range_minutes", "Enter at most 80");
  await app.page.selectOption("#f-rule-opening_breakout-step", "60");
  await app.type("f-rule-opening_breakout-opening_range_minutes", "60");
  await app.leave();
  await app.sheet("live/more");
  await app.has("#sheet", "0.25 to 30. Longer saves battery");
  await app.type("f-poll_seconds", "31");
  await app.leave();
  await app.tap("do-save");
  await app.refused("f-poll_seconds", "Enter at most 30. The rule Breakout needs two checks in each bar");
  await app.type("f-poll_seconds", "30");
  await app.leave();
  await app.tap("do-save");
  await app.has("#page", "Rule: Breakout");
  await app.sheet("live/details");
  await app.has("#sheet", "Rule Breakout");
  await app.leave();
  await app.tap("do-review");
  await app.has("#page", "One device only");
  await app.has("#page", "Rule: Breakout");
  await app.sheet("live/details");  // Changed settings do not borrow the words of the tested ones.
  await app.has("#sheet", "These settings have not been tested.");
  assert.ok(!/Ten years/.test(await app.page.innerText("#sheet")));
  await app.leave();
  assert.deepEqual((await app.sent("app_setup_save")).at(-1).document.strategy, { ...breakout, parameters: { ...breakout.parameters, opening_range_minutes: 60 } });
  await app.close();

  // What the rule does now. Only one that can buy is watching; the reason is one tap away.
  for (const [scene, words, line, reason] of [["collecting", "Collecting prices", "No buying yet", "Collecting 30 minutes of prices"], ["waiting", "Waiting for 10:31 AM", "No buying yet", "Building the opening range"],
    ["nottoday", "No buying today", "Missed part of the opening range", "It buys nothing before the approval ends"], ["noprices", "No QQQ prices", "No buying yet", "No fresh QQQ price"],
    ["lasthour", "Waiting for 3:30 PM", "Nothing held", "This rule only buys in the last half hour"], ["watching", "Watching", "Nothing held", ""],
    ["kept", "Sale within 79 minutes", "Missed part of the opening range", "TQQQ will be sold within 79 minutes without a signal"], ["cash", "Watching", "Nothing held", "the rule asks for cash"], ["sold", "Watching", "Nothing held", "the move turned around"]]) {
    app = await open(scene);
    await app.has("h1", words);
    await app.has("#page", line);
    await app.sheet("today/details");
    await app.has("#sheet", reason);
    assert.ok(reason || !/Signal/.test(await app.page.innerText("#sheet")), scene);
    if (/cash|sold/.test(scene)) { await app.leave(); await app.tab("trades"); await app.has("#page", "GRANDE, after costs"); }
    await app.close();
  }

  // A saved rule that may not trade real money, or that has changed since, is not approved again unseen, and no other one takes its place.
  app = await open("paperonly");
  await app.has("h1", "Choose a rule");
  await app.has("#page", "Two averages is for paper only");
  assert.equal(await app.page.locator("#do-save, #do-review").count(), 0);
  await app.sheet("live/rule");
  assert.equal(await app.page.locator("[name=f-rule]:checked, #f-rule-ema_momentum").count(), 0);
  await app.close();
  app = await open("outdated");
  await app.has("h1", "Choose a rule");
  await app.has("#page", "Yours has changed");
  assert.equal(await app.page.locator("#do-save, #do-review").count(), 0);
  await app.sheet("live/rule");
  assert.equal(await app.page.locator("[name=f-rule]:checked").count(), 0);
  await app.page.click("#f-rule-cash");
  await app.leave();
  await app.has("h1", "Buys nothing");
  await app.sheet("live/rule");
  await app.page.click("#f-rule-qqq_momentum");
  await app.leave();
  await app.tap("do-save");
  await app.has("#page", "Rule: Recent move");
  assert.deepEqual((await app.sent("app_setup_save")).at(-1).document.strategy, example);
  // An approval that ends before its rule can buy says so first.
  await app.change("review", { can_buy: false });
  await app.tap("do-review");
  await app.has("h1", "Account 4821 buys nothing");
  await app.has("#page", "before it ends");
  await app.close();
  app = await open("setup");  // A damaged file is replaced by new limits.
  await app.page.evaluate(() => { setup.damaged = true; draw(); });
  await app.has("h1", "Setup unreadable");
  await app.has("#page", "Choose funds");
  await app.close();

  // Android ended the app during a session.
  app = await open("interrupted");
  await app.has("#strip", "Live 4821, interrupted");
  await app.has("h1", "Nobody is watching");
  await app.has("#page", "0.2513 TQQQ still held");
  await app.tab("paper");
  await app.has("#strip", "Nobody manages 0.2513 TQQQ");
  await app.has("#page", "Resume or stop the live session first");
  await app.tab("live");
  await app.has("h1", "Resume or STOP");
  await app.tab("today");
  await app.page.evaluate(() => { setup.ready = false; draw(); });  // Then the engine would refuse.
  assert.equal(await app.page.locator('#page [href="#today/resume"]').count(), 0);
  await app.page.evaluate(() => { setup.ready = true; draw(); });
  await app.sheet("today/resume");
  for (const term of ["Real money account 4821", "Rule Recent move", "Until today 4:00 PM", "$10 per order"]) await app.has("#sheet", term);
  assert.ok(await app.page.isDisabled("#do-resume"));
  await app.type("word-resume", "RESUME");
  await app.tap("do-resume");
  await app.has("h1", "Starting");
  assert.equal(await app.page.innerText("#strip"), "Live 4821");
  assert.equal(await app.focus(), "H1");
  await app.close();

  // STOP without an answer from the engine says what it did not reach.
  app = await open("noanswer");
  await app.has("h1", "May still trade");
  await app.has("#page", "No answer since 12:40 PM");
  assert.equal(await app.page.locator('[href="#today/resume"], #do-resume').count(), 0);
  await app.tab("live");
  await app.has("#strip", "May still trade");
  await app.has("h1", "Press STOP first");
  await app.tap("stop");
  await app.has("h1", "STOP not confirmed");
  assert.equal(await app.stop(), "STOP. The state is not known");
  await app.sheet("today/details");
  await app.has("#sheet", "No new order goes out. Sent orders can still fill.");
  await compare(app, "STOP without an answer");
  await app.leave();
  // Then not even Python answers: one late answer is no alarm, a second one is, and what was held is still named.
  await app.page.evaluate(() => { const send = GrandeHost.postMessage; GrandeHost.postMessage = text => /app_now/.test(text) || send(text); SECONDS.app_now = .2; });
  await app.has("h1", "No contact");
  await app.has("#page", "0.2513 TQQQ held");
  await app.has("#strip", "May still trade");
  assert.equal(await app.page.evaluate(() => goal.view.light), "unknown");
  assert.equal(await app.stop(), "STOP live trading");
  await app.close();

  // On a later day no engine runs, and nothing was running. Only a session that Android ended may have left something at Robinhood.
  for (const [scene, answer] of [["held", "Nothing was running"], ["interrupted", "Stopped. Check Robinhood."]]) {
    app = await open(scene);
    await app.tap("stop");
    await app.has("#message", answer);
    await app.close();
  }
  // The limits of a session that was stopped are still saved.
  app = await open("watching");
  await app.tap("stop");
  await app.has("h1", "Stopped");
  await app.has("#page", "Go live");
  await app.close();

  // An order without an answer. GRANDE looks for it by itself and goes on.
  app = await open("uncertain");
  await app.has("h1", "Checking the last order");
  await app.has("#page", "Nothing else is sent meanwhile");
  assert.equal(await app.stop(), "STOP live trading");
  await app.gone("#page .acts button");
  await app.page.goto(app.page.url().replace("&seed=1", ""));  // Without a seed its clock runs.
  await app.has("h1", "Checking the last order");
  await app.page.waitForFunction(() => !/Checking/.test(document.querySelector("h1")?.innerText || "Checking"), null, { timeout: 30e3 });
  await app.has("#strip", "Live");
  await app.close();
  app = await open("asked");
  await app.has("h1", "Robinhood wants your yes");
  await app.has("#page", "Answer in the Robinhood app");
  await app.sheet("today/details");
  await app.has("#sheet", "Trade approvals off");
  await app.close();
  // If it cannot tell, the owner recognises the one order that fits, or says that there is none.
  for (const [answer, word, sent, told] of [[{}, "TAKE", { order_id: "order-demo" }, "Taken over"], [{ offer: null, reasons: [] }, "RESOLVE", {}, "Recorded as absent"]]) {
    app = await open("unclear");
    await app.has("h1", "One order has no answer");
    await app.change("resolve_order", answer);
    await app.tap("do-lookUp");
    await app.has("#sheet", "Buy TQQQ, $10.00");
    await app.has("#sheet", word === "TAKE" ? "One order at Robinhood fits" : "Look into Robinhood's order history first.");
    assert.ok(await app.page.isDisabled("#do-resolve-7b0f4c52-demo"));
    await app.type("word-resolve-7b0f4c52-demo", word);
    await app.tap("do-resolve-7b0f4c52-demo");
    await app.has("#message", told);
    assert.deepEqual((await app.sent("resolve_order")).slice(1), [{ ref: "7b0f4c52-demo" }, { ref: "7b0f4c52-demo", phrase: `${word} 7b0f4c52-demo`, ...sent }]);
    await app.close();
  }
  app = await open("unclear");
  await app.change("resolve_order", { offer: null, reasons: ["Robinhood still waits for your answer to this order"] });
  await app.tap("do-lookUp");
  await app.has("#sheet", "Robinhood still waits for your answer to this order.");
  assert.equal(await app.page.locator("#sheet input").count(), 0, "A word is asked for that cannot help");
  await app.close();

  // Elsewhere the first level has the phone's own time, and Details have both.
  app = await open("holding", "America/Los_Angeles");
  await app.tab("live");
  await app.has("#page", "Rule: Recent move");
  await app.tab("today");
  await app.has("#page", "at 7:15 AM");
  await app.has("#page .scale", "6:30 QQQ 1:00");
  await app.sheet("today/details");
  await app.has("#sheet", "4:00 PM New York, 1:00 PM here");
  await app.close();

  // A holding without a session: what is true, and both ways out of it. The approval can be withdrawn without a connection.
  app = await open("held");
  await app.has("h1", "Nobody is watching");
  await app.has("#page", "0.2513 TQQQ still held");
  assert.equal(await app.page.locator('#page [href="#paper"]').count(), 0);
  await app.sheet("today/details");
  await app.has("#sheet", "A new approval manages it again");
  await app.has("#sheet", "If you sell it yourself");
  await app.leave();
  await app.page.click('#page [href="#live"]');
  await app.has("#strip", "Nobody manages 0.2513 TQQQ");
  await app.sheet("live/details");
  await app.page.click("#withdraw summary");
  await app.type("word-revoke", "REVOKE");
  await app.tap("do-revoke");
  await app.has("#message", "Approval withdrawn");
  assert.equal((await app.sent("revoke"))[0].phrase, "REVOKE 5550004821");
  await app.close();

  app = await open("differs");
  await app.has("h1", "Holdings differ");
  await app.has("#page", "GRANDE recorded 0.2513");
  await app.sheet("today/details");
  await app.has("#sheet", "It cannot trade this account until they match.");
  assert.ok(!/nobody manages|approve again|new approval/i.test(await app.page.evaluate(() => document.body.textContent.replace(/<script[^]*$/, "") && ["top", "page", "sheet"].map(id => document.getElementById(id).textContent).join(" "))));
  await app.close();

  // ---------- A loss stop stays in sight all day, also after a new approval; its pause can be cleared, the day's stop cannot ----------
  app = await open("loss");
  await app.has("h1", "Loss stop reached");
  await app.sheet("today/details");
  await app.has("#sheet", "No more buys today, sales still run. Reached at 11:13 AM. After today, buying stays off until you clear the pause.");
  await app.leave();
  assert.equal(await app.page.locator("#do-clearPause").count(), 0);
  await app.tab("live");
  await app.has("#page", "Loss stop reached");
  await app.tap("do-clearPause");
  await app.has("#message", "Today's loss still counts");
  await app.gone("#do-clearPause");
  await app.has("#page", "Loss stop reached");
  await app.sheet("live/details");
  await app.has("#sheet", "Reached at 11:13 AM.");
  assert.ok(!/After today/.test(await app.page.innerText("#sheet")));
  await app.leave();
  // In a low window with large text the open message does not cover STOP, and the owner can read and close it.
  await app.page.evaluate(() => say("Something that the owner has to read before anything else"));
  await app.change("app_device", { font_scale: 2 });
  await app.page.setViewportSize({ width: 360, height: 330 });
  await app.page.waitForFunction(() => document.documentElement.style.fontSize === "200%");
  assert.ok((await look(app.page)).stop);
  await app.tap("do-close");
  await app.gone("#message p");
  await app.page.setViewportSize({ width: 360, height: 780 });
  await app.tab("today");
  await app.has("h1", "Loss stop reached");
  await app.close();

  app = await open("paused");
  await app.has("h1", "Buying is paused");
  await app.sheet("today/details");
  await app.has("#sheet", "Since the loss stop. Sales still run. Reached on Fri, Jan 8. Buying stays off until you clear the pause.");
  await app.leave();
  await app.tap("do-clearPause");
  await app.page.waitForFunction(() => document.querySelector("h1").innerText !== "Buying is paused");
  await app.tap("stop");
  await app.has("h1", "Stopped");

  await app.close();

  // Else GRANDE looks for it itself, so a new approval is enough. What Robinhood said stands in Details only.
  const trouble = (key, words, text) => ({ key, words, lines: [], troubles: [{ key, words, told: words, text }] });
  app = await open("connected");
  await app.change("app_now", { told: trouble("unsettled", "One order has no answer", ". It finds out by itself.") });
  await app.has("#page .acts", "Approve again");
  assert.equal(await app.page.locator("#do-lookUp").count(), 0);
  // GRANDE looks only in the account that was approved last.
  await app.change("app_now", { status: { order_unresolved: true, order_unclear: true, order_elsewhere: true }, told: trouble("unsettled", "One order has no answer", " in another account. Approve that account again.") });
  await app.has("#page .acts", "Approve again");
  assert.equal(await app.page.locator("#do-lookUp").count(), 0);
  await app.change("app_now", { told: trouble("approvals", "Robinhood asks you", ". Trade approvals off.") });
  await app.has("h1", "Robinhood asks you");
  await app.has("#page .acts", "Set limits");
  await app.close();
  app = await open("holding");
  await app.change("app_now", { status: { last_cycle: { failed: { said: "Not <b>now</b>" } } }, told: trouble("failing", "Robinhood takes no orders", ". Not enough buying power.") });
  await app.has("h1", "Robinhood takes no orders");
  assert.ok(!(await app.page.innerText("#page")).includes("<b>now"), "The first level shows Robinhood's own words");
  await app.sheet("today/details");
  await app.has("#sheet", "Robinhood said Not <b>now</b>");
  await app.close();

  // ---------- Checks that stop, Android's own limits, and purchases without a sale ----------
  app = await open("stalled");
  await app.has("h1", "No checks");
  await app.has("#page", "for 20 minutes Nothing is sold meanwhile");
  assert.equal(await app.page.evaluate(() => goal.view.light), "veiled");
  await app.sheet("today/details");
  await app.has("#sheet", "Until 4:00 PM, market close");
  await app.close();
  app = await open("restricted");
  await app.has("#page", "Battery restricted");
  assert.equal(await app.page.locator("#word-approve").count(), 0);
  await app.change("app_device", { battery_restricted: false });  // The page does not know it yet: the engine refuses, and its whole text can be read.
  await app.type("word-approve", "AUTHORIZE");
  await app.tap("do-approve");
  await app.has("#message", "Battery setting blocks GRANDE");
  await app.page.click("#message summary");
  await app.has("#message", "battery setting for GRANDE Alpha is Restricted");
  await app.sheet("live/details");  // No refusal is lost on the way to its reason.
  await app.has("#message", "battery setting for GRANDE Alpha is Restricted");
  await app.leave();
  await app.change("app_device", {});
  await app.has("#page", "Battery restricted");
  await app.tap("do-battery");
  await app.gone("#do-battery");
  await app.page.waitForSelector("#word-approve");
  await app.close();
  app = await open("firstbuy");
  await app.has("h1", "No result yet");
  await app.has("#page", "0.2513 TQQQ held");
  assert.equal(await app.page.locator(".bars, .pick, #do-compare").count(), 0);
  assert.deepEqual(await app.page.evaluate(() => goal.view.months), []);
  await app.close();

  // What the engine cannot read is null. Every page and every sheet is still drawn, and STOP is there.
  app = await open("holding");
  await app.change("app_now", { day: { limits: null, approval: null, poll_seconds: null, prices: [] } });
  await app.change("app_setup_read", { poll_seconds: null });
  await app.page.waitForFunction(() => day.limits === null);
  for (const place of await app.page.evaluate(() => Object.entries(SHEETS).flatMap(([page, sheets]) => [page, ...Object.keys(sheets).map(sheet => `${page}/${sheet}`)]))) {
    await app.page.evaluate(place => { location.hash = place; }, place);
    await app.page.waitForFunction(page => document.querySelector(`#page [data-k="${page}"] h1`), place.split("/")[0]);
    assert.ok((await look(app.page)).stop, place);
  }
  await app.tab("today");
  await app.has("#page", "put into 0.2513 TQQQ");
  // While nothing happens, nothing is painted: the phone lies on a table all day.
  await app.page.waitForTimeout(1500);
  assert.equal(await app.page.evaluate(async () => {
    const paint = Scene.draw;
    let times = 0;
    Scene.draw = (...all) => { times++; paint(...all); };
    await new Promise(done => setTimeout(done, 4500));
    return times;
  }), 0);
  await app.close();

  // Another grouping, chosen before the report has come, shows its own groups. The picture keeps the months.
  app = await open("results");
  await app.has("#page", "the same money in QQQ");
  assert.equal(await app.page.evaluate(() => goal.view.months.length), 5);
  await app.sheet("trades/details");
  await app.has(".bars", "QQQ");
  await app.page.evaluate(() => {
    const send = GrandeHost.postMessage;
    GrandeHost.postMessage = text => {
      if (/app_trade_report/.test(text)) {
        GrandeHost.postMessage = send;
        document.getElementById("do-group-year").click();
      }
      return send(text);
    };
    document.getElementById("do-group-symbol").click();
  });
  await app.has(".bars tbody", "2026");
  assert.ok(!/TQQQ/.test(await app.page.innerText(".bars")));
  assert.equal(await app.page.evaluate(() => goal.view.months.length), 5);
  // Another trade makes them old.
  await app.page.evaluate(() => { sent.length = 0; });
  await app.change("app_now", { day: { last_order_at: "2026-12-24T18:30:00Z" } });
  await app.page.waitForFunction(() => sent.filter(request => request.operation === "app_trade_report").length === 2, undefined, { timeout: 5e3 });
  // A refusal is asked again after half a minute, not before, and stands until the next answer.
  assert.deepEqual(await app.page.evaluate(async () => {
    const real = setTimeout, later = [], asked = [], seen = [];
    window.setTimeout = (job, time) => time === 3e4 ? later.push(job) : real(job, time);
    GrandeHost.postMessage = text => { const { id, operation } = JSON.parse(text); if (operation === "app_trade_report") asked.push(id); };
    grouping = "month";
    reports = {};
    const look = () => { readFiles(); draw(); seen.push([document.querySelector("h1").innerText, asked.length]); };
    for (let round = 0; round < 2; round++) {
      look();
      for (const id of asked.splice(0)) GrandeHost.onmessage({ data: JSON.stringify({ id, ok: false, error: "Disk fault" }) });
      await new Promise(done => real(done));
      look();
      for (const job of later.splice(0)) job();
    }
    look();
    window.setTimeout = real;
    return seen;
  }), [["Reading", 1], ["Trades unreadable", 0], ["Trades unreadable", 1], ["Trades unreadable", 0], ["Trades unreadable", 1]]);
  await app.close();

  // ---------- STOP is sent before anything is drawn, also before the first answer, and the screen follows at once ----------
  app = await open("holding");
  await app.page.evaluate(() => {
    const send = GrandeHost.postMessage;
    window.held = [];
    GrandeHost.postMessage = text => { if (/"stop"|app_trade_report/.test(text)) { sent.push(JSON.parse(text)); held.push(() => send(text)); } else send(text); };
  });
  await app.tab("trades");  // The report hangs from now on.
  await app.page.waitForFunction(() => held.length);
  await app.tap("stop");
  assert.deepEqual(await app.page.evaluate(() => [document.querySelector("h1").innerText, document.getElementById("strip").innerText, goal.view.light]), ["Stopping", "Account 4821", "veiled"]);
  await app.page.waitForTimeout(2500);  // The engine still says "Live", but nobody is told so.
  await app.has("h1", "Stopping");
  await app.has("#page", "0.2513 TQQQ held");
  await app.tab("trades");
  await app.has("#strip", "Stopping");
  await app.page.evaluate(() => held.find((_, i) => i === held.length - 1)());
  await app.has("#strip", "Nobody manages 0.2513 TQQQ");
  await app.tab("today");
  await app.has("h1", "Nobody is watching");
  await app.has(".scale", "QQQ");  // The mountain keeps its name.
  await app.close();
  app = await open("holding");
  assert.deepEqual(await app.page.evaluate(() => {
    told = known = undefined;
    sent.length = 0;
    const draw = document.createElement;
    document.createElement = () => { throw Error("fixture"); };  // Nothing can be drawn.
    stop();
    document.createElement = draw;
    return sent[0].operation;
  }), "stop");
  await app.has("#message", "Sent orders can still fill");
  assert.deepEqual(await app.page.evaluate(() => {
    told = known = undefined;
    stop();
    return [document.getElementById("strip").innerText, document.querySelector("#page .sr").textContent.slice(0, 9)];
  }), ["GRANDE Alpha", "Held from"], "Before the first answer STOP calls it trading, or the market is told without its hours");
  assert.deepEqual(await app.page.evaluate(() => [spent(6, 5, String, " orders"), spent(60, 200, cap), shares(17585.3302)]), ["6 orders, only sales after 5", "$60 of $200", "17,585.3302"]);
  assert.deepEqual(await app.page.evaluate(async () => {
    const { postMessage: send } = GrandeHost, wait = seconds => new Promise(done => setTimeout(done, seconds * 1e3)), seen = [];
    await refresh(true);
    GrandeHost.postMessage = text => /app_now/.test(text) || send(text);
    SECONDS.app_now = .1;
    for (const starting of [true, false]) {
      changed.app_device = { starting };
      reading = known = undefined;
      refresh();
      await wait(.5);
      for (const { fail } of waiting.values()) fail(Error("GRANDE's engine did not answer in time"));  // As after minutes behind another app.
      await wait(.1);
      seen.push(known?.words);
    }
    return seen;
  }), [undefined, "No contact"], "While the engine still starts, nothing trades and nobody is alarmed");
  // STOP has nothing to stop as long as nothing ever ran, and does not say that it failed.
  assert.deepEqual(await app.page.evaluate(async () => {
    const { postMessage: send } = GrandeHost;
    SECONDS.stop = SECONDS.app_stop_fallback = .1;  // A slow phone takes longer than that to start Python.
    GrandeHost.postMessage = text => {
      const { id, operation } = JSON.parse(text);
      if (/stop/.test(operation)) setTimeout(() => GrandeHost.onmessage({ data: JSON.stringify({ id, ok: false, error: "Nothing was running" }) }), 300);
      else if (operation !== "app_now") send(text);
    };
    changed.app_device = { starting: true };
    device = { ...device, starting: true };
    told = known = reading = undefined;
    const ended = end("stop", () => "");
    await new Promise(done => setTimeout(done, 1e3));
    const seen = [failed, $("message").innerText.trim()];
    changed.app_device = {};
    GrandeHost.postMessage = send;
    for (const { fail } of waiting.values()) fail(Error("fixture"));
    await ended;
    return seen;
  }), ["", "Nothing was running"], "STOP fails before anything has run");
  // The owner may travel while the page is open.
  assert.deepEqual(await app.page.evaluate(async () => {
    const now = () => clock(Date.UTC(2026, 0, 5, 12)), { DateTimeFormat } = Intl, before = now();
    Intl.DateTimeFormat = function (tongue, parts) { return new DateTimeFormat(tongue, { ...parts, timeZone: parts.timeZone || "Asia/Tokyo" }); };
    await refresh(true);
    return [before, now()];
  }), ["7:00 AM", "9:00 PM"], "The page keeps the time of the zone that was left");
  assert.ok(await app.page.evaluate(() => {
    innerHeight = 0;
    draw();
    return document.body.offsetHeight >= document.documentElement.clientHeight;
  }), "A page that was drawn behind a locked screen is too short when it is shown");
  await app.close();

  // ---------- What cannot be read or drawn is never shown as calm ----------
  app = await open("holding");
  await app.change("app_now", { day: { unread: "Disk fault", orders: [], held: [], checks: [], prices: [], seen: [], gaps: [], spans: [], limits: null, used: null, approval: null, last_order_at: null },
    told: { key: "day", words: "Records unreadable", lines: ["Today's orders are not shown", "0.2513 TQQQ held"], light: "veiled", troubles: [{ key: "day", words: "Records unreadable", told: "Records unreadable", text: ". Disk fault." }] } });
  await app.has("h1", "Records unreadable");
  await app.has("#page", "0.2513 TQQQ held");
  await app.tab("trades");
  await app.has("h1", "Trades unreadable");
  await app.sheet("trades/details");
  await app.has("#sheet", "Disk fault.");
  await app.leave();
  await app.page.evaluate(() => { PAGES.today = Scene.draw = () => { throw Error("fixture"); }; });
  await app.tab("today");
  await app.has("h1", "Records unreadable");
  assert.ok((await look(app.page)).stop);
  assert.equal(await app.page.evaluate(() => goal.view && $("sky").width), 0, "An old picture stays when the new one fails");
  await app.close();
  // The painter knows every light at every hour, and without one.
  app = await open("first");
  await app.page.evaluate(() => {
    const canvas = document.createElement("canvas");
    [canvas.width, canvas.height] = [390, 700];
    for (const light of ["none", "point", "warm", "veiled", "gone", "unknown"]) for (const at of [null, -3, 0, .5, 1, 4]) for (const seen of [[], [[0, .2], [.3, .5]]])
      Scene.draw(canvas, { kind: "live", light, at, seen, held: seen, curve: [[0, 600], [.1, 601], [.3, 599], [.5, 602]], start: null });
  });
  // Another year is named. A refusal comes down to words that are true.
  assert.deepEqual(await app.page.evaluate(() => [until(Date.UTC(2031, 0, 11, 15)), date(now())].map(text => /\d{4}/.test(text))), [true, false]);
  for (const [text, few] of [["The Robinhood sign-in ended. Sign in again with Connect", "Sign in again"], ["The sign-in port 1455 is in use; close the other app and connect again", "Sign-in blocked by another app"],
    ["The live session is ending; connect again in a few seconds", "Try again in a moment"], ["Candidate file could not be read: x", "Setup cannot be read"], ["Order review failed (KeyError)", undefined]])
    assert.equal(await app.page.evaluate(text => brief(text), text), few, text);
  await app.close();

  // ---------- Virtual money says so also under the mark of a live account, and an approval names its account beside a warning ----------
  app = await open("paperend");
  await app.has("h1", "Play money $");
  assert.ok(await app.page.evaluate(() => {  // The snow stands where the light sets, not below its noon.
    const { width, height } = $("sky"), { data } = $("sky").getContext("2d").getImageData(0, 0, width, height), snow = [];
    for (let i = 0; i < data.length; i += 4) if (data[i + 1] > 200 && data[i + 1] - data[i] > 25 && Math.abs(data[i + 1] - data[i + 2]) < 25) snow.push(i / 4 % width / width);
    return snow.sort()[snow.length >> 1] > .75;
  }));
  await app.change("app_now", { told: { mark: "Live 4821", live: true, free: false } });
  await app.has("#strip", "Live 4821");
  await app.has("h1", "Play money $");
  await app.close();
  app = await open("restricted");
  await app.change("app_now", { told: { troubles: [{ key: "order", words: "One order has no answer", told: "One order has no answer", text: "." }] } });
  await app.has("#strip", "One order has no answer");
  await app.has("h1", "Account 4821 buys up to $100");
  await app.close();

  // ---------- Without the shell the app shows an error and no data ----------
  app = await open("first", undefined, "index.html");
  await app.has("#message", "Close and open the app");
  await app.page.click("#message summary");
  await app.has("#message", "cannot reach GRANDE's engine");
  await app.has("h1", "No contact");
  await app.has("#strip", "May still trade");
  await app.page.setViewportSize({ width: 360, height: 150 });
  await app.tap("stop");
  await app.has("h1", "STOP failed");
  await app.has("#page", "Stop your orders in the Robinhood app now");
  await app.page.waitForTimeout(300);
  assert.ok(await app.page.evaluate(() => {
    const box = document.querySelector("h1").getBoundingClientRect();
    return document.elementFromPoint(box.x + 9, box.y + box.height / 2)?.closest("h1");
  }), "In a low window nobody can see that STOP failed");
  assert.ok(!/Demo|made up|4821/.test(await app.page.innerText("body")));

  judged();
  await browser.close();
  console.log("The page does what it should.");
})();
