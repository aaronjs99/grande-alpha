// The page of the phone app in a real browser, with the made-up engine. Build it first: python3 build.py, then node test/page.js [part of a test's name].
// Needs Playwright with Chromium, and Python for judge.py and oldest.py. scenes.js looks at every situation, watch.js at what a session waits for, strategy.js at the page Strategy; walks.js, setup.js and orders.js use the page as its owner does.
const assert = require("node:assert/strict"), path = require("node:path"), { execFile } = require("node:child_process"), { pathToFileURL } = require("node:url"), { promisify } = require("node:util");
const { chromium } = require("playwright");

const tests = [], last = [], moments = [], only = (process.argv[2] || "").toLowerCase();
const test = (name, job) => tests.push([name, job]);
/** What can only be said when all the others are done. */
const finish = (name, job) => last.push([name, job]);
/** Runs a Python file of this folder with JSON as its input and output. The other tests go on meanwhile: building the pages again takes a while. */
async function python(file, input) {
  const running = promisify(execFile)("python3", [path.join(__dirname, file)], { env: { ...process.env, TZ: "America/New_York" }, maxBuffer: 1e9 });
  running.child.stdin.on("error", () => {}).end(JSON.stringify(input));  // If it ends before it has read this, it says itself why.
  return JSON.parse((await running).stdout);
}

/** Runs in the browser between the page and the made-up engine: notes what is asked, holds requests back, and changes answers or whole moments for a test. */
function between() {
  Object.assign(window, { sent: [], changed: {}, holds: /^$/, held: {}, ago: (time, minutes) => new Date(Date.parse(time) - minutes * 6e4).toISOString() });
  addEventListener("DOMContentLoaded", () => {
    const paint = Sky.draw;
    Sky.draw = (canvas, view) => { canvas.view = view; canvas.times = (canvas.times || 0) + 1; paint(canvas, view); };
    if (!window.GrandeHost) return;
    const { postMessage, onmessage } = GrandeHost;
    GrandeHost.postMessage = text => {
      const request = JSON.parse(text), { operation } = request;
      sent.push(request);
      if (holds.test(operation)) (held[operation] = held[operation] || []).push({ ...request, pass: () => postMessage(text) }); else postMessage(text);
    };
    GrandeHost.onmessage = ({ data }) => {
      const reply = JSON.parse(data), { operation } = sent.find(({ id }) => id === reply.id) || {}, change = changed[operation];
      if (operation === "app_now" && reply.ok && window.alter) {
        const asked = JSON.parse(GrandeHost.asked);
        alter(...asked);
        GrandeHost.asked = JSON.stringify(asked);
        Object.assign(reply.result, GrandeHost.view(...asked));
      }
      if (change?.refusal) Object.assign(reply, { ok: false, error: change.refusal });
      else if (reply.ok) for (const name in change) reply.result[name] = change[name]?.constructor === Object ? { ...reply.result[name], ...change[name] } : change[name];
      if (!change?.lost) onmessage({ data: JSON.stringify(reply) });
    };
  });
}

/** Where each situation of the demo begins, if not at Home, and what must have come by then. */
const BEGINS = { paper: "practice", paperrule: "practice", paperend: "practice", setup: "limits", outdated: "limits", paperonly: "limits", review: "limits", running: "limits", strategy: "limits/rule", savedrule: "limits/rule", ownvalues: "limits/rule", norecord: "limits/rule", computing: "limits/rule", liverule: "limits/rule", speed: "practice/rule", breakout: ["limits/rule", () => stage("f").spot], bend: ["practice/rule", () => stage("paper").spot], firstbuy: "activity/results",
  approve: ["limits/approve", () => review], restricted: ["limits/approve", () => review], results: ["activity/results", () => reports.month?.totals?.qqq_pnl != null], signin: ["limits/connect", () => sentLink], approved: ["home", () => told.live], stopfailed: ["home", () => failed] };

/** Opens a situation. What comes back are short ways to look at the page and to use it: `tap` waits until a button is ready, `press`
    is a finger that does not. */
async function open(contexts, scene, { at, zone = "America/New_York", size = [412, 892, 1], file = "demo/index.html", ready = true } = {}) {
  const [width, height, scale] = size, context = await contexts.browser.newContext({ viewport: { width, height }, timezoneId: zone, hasTouch: true, reducedMotion: "reduce" }), page = await context.newPage(), faults = [];
  contexts.push({ context, faults });
  page.setDefaultTimeout(15e3);
  page.on("pageerror", error => faults.push(error.message));
  page.on("console", line => line.type() === "error" && !/fixture/.test(line.text()) && faults.push(line.text()));
  page.on("request", request => /^(file|data):/.test(request.url()) || faults.push(`asks the network for ${request.url()}`));
  await page.addInitScript(between);
  await page.addInitScript({ path: path.join(__dirname, "look.js") });
  await page.goto(`${pathToFileURL(path.join(__dirname, "../dist", file)).href}?scene=${scene}&seed=1&text=${scale}${at ? `#${at}` : ""}`);
  const [begins, come] = [BEGINS[scene] || "home"].flat(), text = box => page.evaluate(box => document.querySelector(box)?.innerText.replace(/\s+/g, " ") || "", box);
  const until = (what, inside, ...given) => page.waitForFunction(inside, ...given).catch(() => assert.fail(what));
  const app = {
    page, context, text, until, tap: selector => page.click(selector), press: selector => page.click(selector, { force: true }), type: (id, text) => page.fill(`#${id}`, text), read: inside => page.evaluate(inside), value: id => page.inputValue(`#${id}`), count: selector => page.locator(selector).count(),
    has: (box, text) => page.waitForFunction(([box, text]) => document.querySelector(box)?.innerText.replace(/\s+/g, " ").includes(text), [box, text]).catch(async () => assert.fail(`"${text}" is not in ${box}: ${await app.text(box)}`)),
    async lacks(box, pattern) { assert.doesNotMatch(await text(box), pattern); },
    /** Waits until this address is shown. */
    at: address => until(`#${address} is not shown`, address => told && [shown, lifted].some(name => name === address.split("?")[0]) && (boxed || "") === (address.split("?")[1] || "") && `#${address}` === (location.hash || "#home"), address),
    async go(address) { await page.evaluate(address => { location.hash = address; }, address); await app.at(address); },
    async back() { await page.evaluate(() => history.back()); },
    /** The box and the element that have the focus: "sheet H2". */
    focus: () => page.evaluate(() => { const node = document.activeElement; return `${node.closest("#dialog,#sheet,#page,#nav,#session")?.id} ${node.nodeName} ${node.getAttribute("href") || node.id}`.trim(); }),
    refresh: () => page.evaluate(() => refresh(true)),
    /** From now on the engine's answer to this request is changed. An object is added to the one that is there; { refusal } refuses, { lost } never answers. */
    change: (operation, answer) => page.evaluate(([operation, answer]) => { changed[operation] = answer; }, [operation, answer]),
    /** Requests of these names wait until answer() says what comes of them. Without an answer of the test the made-up engine gives its own. */
    hold: names => page.evaluate(`holds = ${names}`),
    held: name => page.evaluate(name => held[name]?.length || 0, name),
    async answer(name, answer) {
      await until(`${name} was never asked`, name => held[name]?.length, name);
      return page.evaluate(([name, answer]) => { const { id, payload, pass } = held[name].shift(); if (answer) GrandeHost.onmessage({ data: JSON.stringify({ id, ...answer }) }); else pass(); return payload; }, [name, answer]);
    },
    sent: operation => page.evaluate(operation => sent.filter(request => request.operation === operation).map(({ payload }) => payload), operation),
    /** From now on every moment is another one: `alter` gets the arguments of phone_view.view and changes them. The real judge gets to see it too. */
    async alter(alter, name = `${alter}`) { await page.evaluate(`window.alter=${alter}`); await app.refresh(); await app.judge(`${scene}, ${name}`); },
    /** Shows what the real judge says of another moment, for those that the made-up engine never comes to. */
    async real(alter) {
      const asked = JSON.parse(await page.evaluate("GrandeHost.asked"));
      alter(...asked);
      const [{ status, told, day, android }] = await python("judge.py", [asked]);
      await page.evaluate(answer => { GrandeHost.view = () => answer; window.alter = () => {}; }, { status, told, day, android });
      await app.refresh();
    },
    async judge(name) { moments.push([name, ...await page.evaluate(async () => { const { told, day, android } = await ask("app_now", { device }); return [JSON.parse(GrandeHost.asked), { told, day, android }]; })]); },
    /** A refusal stands at its field, which has the focus. */
    async refused(id, text) {
      await app.has(`#${id}-help.fault`, text);
      assert.deepEqual(await page.evaluate(id => { const box = document.getElementById(id); return [document.activeElement === box, box.getAttribute("aria-invalid"), box.getAttribute("aria-describedby")]; }, id), [true, "true", `${id}-help`]);
    },
    async resize([width, height, scale]) {
      await page.setViewportSize({ width, height });
      await page.waitForFunction(([width, height]) => innerWidth === width && innerHeight === height, [width, height]);
      await page.evaluate(async scale => {
        if (scale !== (device.font_scale || 1)) { changed.app_device = { ...changed.app_device, font_scale: scale }; await refresh(true); }
        await new Promise(requestAnimationFrame);
        draw();
      }, scale);
    },
    /** Looks for whatever may be wrong with what is on the screen, at its beginning and at its end. */
    async look(where) {
      const found = await page.evaluate(() => {
        const view = document.getElementById("view"), before = view.scrollTop = 0, found = [...Look.layout(), ...Look.stop(), ...shown === "home" ? Look.home() : [], ...Look.end(), ...Look.stop()];
        view.scrollTop = before;
        return found;
      });
      assert.deepEqual(found, [], where);
    },
    /** STOP was pressed so often. */
    stops: () => page.evaluate(() => sent.filter(({ operation }) => operation === "stop").length),
  };
  if (ready) {
    await until(`${scene} does not open`, () => typeof told !== "undefined" && told && document.querySelector("#page h1"));
    if (at === undefined) await app.at(begins);
    if (come) await until(`${scene} is not ready`, come);
  }
  return app;
}

/** Runs the tests, a few at a time, and says which failed and why. */
async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined }), began = Date.now(), wanted = tests.filter(([name]) => name.toLowerCase().includes(only)), waiting = [...wanted];
  let failed = 0;
  const run = async ([name, job]) => {
    const contexts = Object.assign([], { browser });
    try {
      await job((...where) => open(contexts, ...where));
      for (const { faults } of contexts) assert.deepEqual(faults, []);
    } catch (error) { failed++; console.log(`FAILED ${name}\n  ${error.message.replace(/\n/g, "\n  ")}`); }
    for (const { context } of contexts) await context.close();
  };
  await Promise.all(Array.from({ length: Number(process.env.WORKERS) || 4 }, async () => { while (waiting.length) await run(waiting.shift()); }));
  for (const ending of last) await run(ending);
  await browser.close();
  console.log(`${wanted.length + last.length - failed} of ${wanted.length + last.length} passed in ${Math.round((Date.now() - began) / 1e3)} seconds`);
  process.exitCode = failed || !wanted.length ? 1 : 0;
}

module.exports = { test, finish, moments, python };
require("./walks.js");
require("./setup.js");
require("./orders.js");
require("./watch.js");
require("./strategy.js");
require("./scenes.js");
main();
