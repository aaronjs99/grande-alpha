// The owner's path through the built page, with the made-up engine. After build.py: node test/page.js (needs Playwright with Chromium).
const assert = require("node:assert/strict"), path = require("node:path"), { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const dist = name => pathToFileURL(path.join(__dirname, "../dist", name)).href;

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined });

  /** Open a situation and return short ways to look at the page and to use it. */
  async function open(scene, zone = "America/New_York", file = "demo/index.html") {
    const context = await browser.newContext({ viewport: { width: 360, height: 780 }, timezoneId: zone }), page = await context.newPage();
    page.on("pageerror", error => { throw error; });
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
        if (reply.ok) Object.assign(reply.result, changed[sent.find(request => request.id === reply.id)?.operation]);
        receive({ data: JSON.stringify(reply) });
      };
    });
    const has = (box, text) => page.waitForFunction(([box, text]) => document.querySelector(box)?.innerText.includes(text), [box, text], { timeout: 5e3 })
      .catch(async () => assert.fail(`${scene}: "${text}" is not in ${box}: ${await page.innerText(box).catch(() => "nothing")}`));
    return {
      page, has, tap: id => page.click(`#${id}`), type: (id, text) => page.fill(`#${id}`, text), close: () => context.close(),
      tab: name => page.click(`.tabs [href="#${name}"]`),
      stop: () => page.getAttribute("#stop", "aria-label"),
      /** From now on the engine's answer to this request is changed. */
      change: (name, answer) => page.evaluate(([name, answer]) => { changed[name] = answer; }, [name, answer]),
      sent: name => page.evaluate(name => sent.filter(request => request.operation === name).map(request => request.payload), name),
      /** A refusal stands at its field, which has the focus. */
      refused: async (id, text) => {
        await has(`#${id}-fault`, text);
        const field = await page.evaluate(id => { const box = document.getElementById(id); return [document.activeElement === box, box.getAttribute("aria-invalid"), box.getAttribute("aria-describedby")]; }, id);
        assert.ok(field[0] && field[1] === "true" && field[2].includes(`${id}-fault`), `${id}: ${field}`);
      },
    };
  }

  // The first opening is calm, and paper never shows as real.
  let app = await open("first");
  // Supply a catalog as the Python engine would. The mock demo itself doesn't
  // implement the ETF rules, so only verify the edits and the messages here.
  const profiles = [
    { label: "Rolling QQQ momentum", intervals: [0], profile: { name: "qqq_momentum", version: 1, interval_seconds: 0, parameters: { lookback_minutes: 120, entry_bps: 30 } } },
    { label: "Opening-range breakout", intervals: [60, 300], profile: { name: "opening_breakout", version: 1, interval_seconds: 60, parameters: { opening_range_minutes: 30, breakout_buffer_bps: 3 } } },
  ];
  await app.page.evaluate(rows => {
    setup.strategies = rows;
    setup.example.strategy = rows[0].profile;
    Object.assign(setup.document, { schema_version: 2, strategy: rows[0].profile });
  }, profiles);
  await app.has("#strip", "Not started");
  await app.has("h1", "Nothing is running");
  assert.equal(await app.stop(), "STOP. Nothing is running now");
  await app.tab("paper");
  await app.type("paper-trade_cash", "2000");
  await app.tap("do-paperStart");
  await app.refused("paper-trade_cash", "each buy must be $1 up to virtual cash");
  await app.type("paper-trade_cash", "100");
  await app.page.selectOption("#paper-rule", "opening_breakout");
  await app.page.click("#paper-rule-settings summary");
  await app.page.selectOption("#paper-rule-opening_breakout-seconds", "300");
  await app.type("paper-rule-opening_breakout-breakout_buffer_bps", "4.5");
  await app.tap("do-paperStart");
  await app.has("#strip", "PAPER – virtual money");
  assert.deepEqual((await app.sent("research_paper_start")).at(-1).strategy,
    { ...profiles[1].profile, interval_seconds: 300, parameters: { opening_range_minutes: 30, breakout_buffer_bps: 4.5 } });
  assert.equal(await app.page.evaluate(() => document.activeElement.tagName), "H1", "The focus is lost after the start");
  assert.equal(await app.stop(), "STOP the paper run");
  await app.tab("today");
  await app.has("h1", "No real money is trading");
  assert.equal(await app.page.locator(".line").count(), 0);
  await app.tap("stop");
  await app.has("#message", "The paper run is stopped");

  // Set up, review and approve. Python's refusals stand at their fields.
  await app.tab("live");
  await app.tap("do-connect");
  await app.has("#step-2", "Set limits");
  assert.equal(await app.page.inputValue("#f-rule"), "qqq_momentum");
  await app.tap("do-save");
  await app.refused("f-TQQQ", "Choose at least one");
  assert.deepEqual((await app.sent("app_setup_save")).at(-1).document.strategy, profiles[0].profile);
  await app.page.check("#f-TQQQ");
  await app.tap("do-example");
  await app.page.waitForFunction(() => document.getElementById("f-max_orders").value === "5");
  await app.type("f-max_orders", "2.5");
  await app.tap("do-save");
  await app.refused("f-max_orders", "Enter a positive whole number");
  await app.type("f-max_orders", "5");
  await app.type("f-max_daily_loss_usd", "0,500");
  await app.tap("do-save");
  await app.refused("f-max_daily_loss_usd", "Enter a positive number");
  await app.type("f-max_daily_loss_usd", "1,000");
  await app.has(".plainly", "has lost $1,000 in a day");
  await app.type("f-max_daily_loss_usd", "5");
  await app.type("f-max_order_usd", "500");
  assert.equal(await app.page.innerText(".plainly"), "");
  await app.tap("do-save");
  await app.refused("f-max_order_usd", "Per-order limit cannot exceed exposure");
  await app.type("f-max_order_usd", "10");
  await app.type("f-account_number", "5550004812");
  await app.tap("do-save");
  await app.refused("f-account_number", "This is not the connected account ••••4821");
  await app.type("f-account_number", "9990004821");
  await app.has(".plainly", "at most $10 per order and $200 traded a day, in 5\u00a0orders");
  await app.tap("do-save");
  await app.tap("do-review");
  await app.refused("f-account_number", "not among your Robinhood accounts");
  await app.type("f-account_number", "5550004821");
  await app.tap("do-save");
  await app.tap("do-review");
  await app.has("#steps .now", "Ten years of prices showed no clear advantage");
  await app.tap("do-read");
  await app.has("#steps .now", "This is the final step before real-money automation");
  await app.has("#steps .now", "Only one device may trade an account at a time");
  for (const wrong of ["", "authorize", "AUTHORIZE IT"]) {
    await app.type("word-approve", wrong);
    assert.ok(await app.page.isDisabled("#do-approve"), `"${wrong}" was accepted`);
  }
  await app.type("word-approve", "AUTHORIZE");
  await app.page.waitForTimeout(2500);  // A round of reading must not take away what was typed, nor the focus.
  assert.equal(await app.page.evaluate(() => `${document.activeElement.id} ${document.activeElement.value}`), "word-approve AUTHORIZE");
  await app.tap("do-approve");
  await app.has("#strip", "LIVE – real money – account ••••4821");
  await app.has("h1", "Waiting for the market");
  assert.match((await app.sent("authorize"))[0].phrase, /^AUTHORIZE [0-9a-f]{64}$/);
  assert.equal(await app.page.evaluate(() => scrollY), 0);

  // Back moves between the pages and stops nothing. The strip and STOP stay in sight.
  await app.tab("trades");
  await app.has("h1", "No live result yet");
  await app.page.goBack();
  await app.has("h1", "Waiting for the market");
  assert.equal((await app.sent("stop")).length, 1);
  await app.tab("live");
  await app.page.evaluate(() => scrollTo(0, 1e6));
  assert.ok(await app.page.evaluate(() => ["strip", "stop"].every(id => { const box = document.getElementById(id).getBoundingClientRect(); return box.top >= 0 && box.bottom <= innerHeight; })));
  assert.equal(await app.stop(), "STOP live trading");
  await app.tap("stop");
  await app.has("#message", "An order already sent can still fill, and nothing is sold");
  await app.has("h1", "Stopped");
  await app.close();

  // Android ended the app during a session.
  app = await open("interrupted");
  await app.has("#strip", "Not trading – session interrupted");
  assert.ok(await app.page.isDisabled("#do-resume"));
  await app.type("word-resume", "RESUME");
  await app.tap("do-resume");
  await app.has("#strip", "LIVE");
  await app.close();

  // STOP without an answer from the engine says what it did not reach.
  app = await open("noanswer");
  await app.has("#strip", "No answer – may still trade");
  assert.equal(await app.page.locator("#do-resume").count(), 0);
  await app.tap("stop");
  await app.has("#message", "STOP is saved on this phone, but GRANDE's engine did not confirm it");
  await app.has("#strip", "No answer – stop saved");
  await app.close();

  // An order without an answer.
  app = await open("uncertain");
  await app.has("#strip", "an order is unresolved");
  await app.tap("do-lookUp");
  await app.type("word-resolve-7b0f4c52-demo", "RESOLVE");
  await app.tap("do-resolve-7b0f4c52-demo");
  await app.has("#message", "Recorded as absent");
  assert.equal((await app.sent("resolve_order"))[1].phrase, "RESOLVE 7b0f4c52-demo");
  await app.close();

  // Elsewhere, both times are shown. What is held without a session is said on top.
  app = await open("holding", "America/Los_Angeles");
  await app.has("#page", "4:00 PM New York, 1:00 PM here");
  await app.close();

  // A holding without a session: what is true, and both ways out of it. The approval can be withdrawn without a connection.
  app = await open("held");
  await app.has("#strip", "a holding is not managed");
  await app.has("#page", "No session manages it, so GRANDE does not sell it");
  await app.has("#page", "If you sell it yourself in the Robinhood app");
  assert.equal(await app.page.locator('#page [href="#paper"]').count(), 0);
  await app.page.click('#page [href="#live"]');
  await app.page.click("#withdraw summary");
  await app.type("word-revoke", "REVOKE");
  await app.tap("do-revoke");
  await app.has("#message", "The approval is withdrawn");
  assert.equal((await app.sent("revoke"))[0].phrase, "REVOKE 5550004821");
  await app.close();

  app = await open("differs");
  await app.has("h1", "Trading ended by itself");
  await app.has("#page", "It cannot trade this account until they match. Check your orders");
  assert.ok(!/not managed|Approve a new time/.test(await app.page.innerText("body")));
  await app.close();

  // A loss stop stays in sight all day, also after a new approval; its pause can be cleared, the day's stop cannot.
  app = await open("loss");
  await app.has("h1", "Loss stop reached");
  await app.has("#page", "Nothing is bought for the rest of the day, and after that not until you clear the pause");
  await app.tab("live");
  await app.tap("do-clearPause");
  await app.has("#message", "The loss of today still counts");
  await app.has("#page", "Nothing is bought for the rest of the day. Sales can still run");
  assert.equal(await app.page.locator("#do-clearPause").count(), 0);
  // In a low window with large text the open message does not cover STOP, and the owner can read and close it.
  await app.change("app_device", { font_scale: 2 });
  await app.page.setViewportSize({ width: 360, height: 330 });
  await app.page.waitForFunction(() => document.documentElement.style.fontSize === "200%");
  assert.equal(await app.page.evaluate(() => {
    const box = document.getElementById("stop").getBoundingClientRect();
    return document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2).id;
  }), "stop");
  await app.tap("do-close");
  await app.page.setViewportSize({ width: 360, height: 780 });
  await app.tab("today");
  await app.has("h1", "Loss stop reached");
  await app.change("app_day", { held: [{ symbol: "TQQQ", quantity: 1.25, cost: 100 }] });
  await app.has("#page", "GRANDE holds 1.25 TQQQ. It can still sell it");
  // Without Robinhood or an open market it cannot, and an error ends the session.
  for (const [phase, title] of [["Waiting for Robinhood", "Waiting for Robinhood"], ["Waiting for market", "Waiting for the market"]]) {
    await app.change("status", { phase });
    await app.has("h1", title);
    await app.has("#page", "The daily loss stop was reached");
    assert.ok(!/still sell/.test(await app.page.innerText("#page")));
  }
  await app.change("status", { phase: "Error", error: "The session ended, but local records cannot be written" });
  await app.has("#strip", "Not trading");
  await app.has("#page", "local records cannot be written");
  await app.close();
  app = await open("paused");
  await app.has("h1", "Buying is paused");
  await app.has("#page", "after the loss stop of Fri, Jan 8, until you clear the pause");
  await app.tap("do-clearPause");
  await app.page.waitForFunction(() => document.querySelector("h1").innerText !== "Buying is paused");
  await app.tap("stop");
  await app.has("h1", "Stopped");

  // An order of an earlier day and a holding in another account are in no list of today.
  await app.change("app_day", { held: [{ symbol: "SQQQ", quantity: .00001, cost: .0004 }] });
  await app.change("status", { held: ["1.250000 TQQQ"] });
  await app.has("#page", "still show 1.25 TQQQ as held, in another account than the one you reviewed last");
  await app.change("status", { order_unresolved: true });
  await app.has("#strip", "an order is unresolved");
  await app.has("h1", "An order has no answer yet");
  await app.tap("do-lookUp");
  await app.has("#orders", "The order without an answer belongs to another account");
  await app.change("status", { order_unresolved: true, generation: 99 });  // A later order may be of this account.
  await app.page.waitForFunction(() => !document.getElementById("orders").innerText.includes("another account"), null, { timeout: 5e3 });
  await app.close();

  // Checks that stop, Android's own limits, and purchases without a sale.
  app = await open("stalled");
  await app.has("h1", "GRANDE has stopped checking");
  await app.has(".now", "Market closes in");
  await app.close();
  app = await open("restricted");
  await app.has("#steps .now", "No live session can start yet");
  await app.type("word-approve", "AUTHORIZE");
  await app.tap("do-approve");
  await app.has("#message", "battery setting for GRANDE Alpha is Restricted");
  await app.tap("do-battery");
  await app.page.waitForFunction(() => !document.getElementById("do-battery"));
  await app.close();
  app = await open("firstbuy");
  await app.has("h1", "No live result yet");
  await app.has("#page", "GRANDE holds");
  assert.equal(await app.page.locator(".score, .pick, #do-compare").count(), 0);
  await app.close();

  // Another grouping, chosen before the report has come, shows its own groups.
  app = await open("results");
  await app.has(".bars", "QQQ");
  await app.page.evaluate(() => {
    const send = GrandeHost.postMessage;
    GrandeHost.postMessage = text => {
      if (/app_trade_report/.test(text)) {
        GrandeHost.postMessage = send;
        document.getElementById("by-year").click();
      }
      return send(text);
    };
    document.getElementById("by-symbol").click();
  });
  await app.page.waitForFunction(() => document.querySelector(".bars")?.innerText.startsWith("2026"), null, { timeout: 5e3 });
  await app.close();

  // Without the shell the app shows an error and no data.
  app = await open("first", undefined, "index.html");
  await app.has("#message", "cannot reach GRANDE's engine");
  await app.has("#strip", "No answer");
  await app.page.setViewportSize({ width: 360, height: 150 });
  await app.tap("stop");
  await app.has("#message", "STOP could not be confirmed");
  assert.ok(await app.page.evaluate(() => {
    const box = document.querySelector("#message p").getBoundingClientRect();
    return document.elementFromPoint(box.x + 9, box.y + 9)?.closest("#message");
  }), "In a low window nobody can see that STOP failed");
  assert.ok(!/Demo|made up|4821/.test(await app.page.innerText("body")));

  await browser.close();
  console.log("The page does what it should.");
})();
