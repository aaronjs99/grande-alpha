// Nothing in the page may be left over: node test/unused.js names every function, class, id and icon that one side has and the other does not know.
const fs = require("node:fs"), path = require("node:path");
const read = name => fs.readFileSync(path.join(__dirname, "../src", name), "utf8").replace(/\/\*[\s\S]*?\*\/|(^|\s)\/\/ .*/g, "");
const css = read("style.css"), html = read("page.html"), scripts = fs.readdirSync(path.join(__dirname, "../src")).filter(name => /(?<!demo)\.js$/.test(name)).map(read).join("\n"), code = html + scripts;
const names = (text, pattern) => new Set([...text.matchAll(pattern)].map(([, name]) => name)), times = (text, name) => text.split(new RegExp(`(?<![\\w-])${name.replace("$", "\\$")}(?![\\w-])`)).length - 1;
/** A name such as mark-TQQQ is put together: `mark-${symbol}`. */
const known = name => times(code, name) || code.includes(`${name.replace(/-.*/, "-")}\${`);

const selectors = css.replace(/\{[^{}]*\}/g, ";"), icons = scripts.match(/const ICONS = \{[\s\S]*?\n\};/)[0];
const left = {
  "functions and constants nobody uses": [...names(scripts, /^(?:async )?(?:function|const|let) ([\w$]+)/gm)].filter(name => times(scripts, name) < 2),
  "classes and ids only in the style": [...names(selectors, /[.#]([a-z][\w-]*)/gi)].filter(name => !known(name)),
  "classes only in the scripts": [...names(code.replace(/\$\{[^{}]*\}/g, " "), /class="([^"]*)"/g)].flatMap(list => list.split(/\s+/)).filter(name => /^[a-z][\w-]*\w$/i.test(name) && !times(selectors, name)),
  "colours and sizes never read": [...names(css, /(--[\w-]+):/g)].filter(name => !css.includes(`var(${name}`)),
  "icons never drawn": [...names(icons, /(?:^|[ ,])(\w+): '/gm)].filter(name => name !== "sun" && !times(code.replace(icons, ""), name)),  // "sun" comes from the engine.
};
for (const [what, found] of Object.entries(left)) if (found.length) console.error(`${what}: ${found.join(" ")}`);
process.exitCode = Object.values(left).some(found => found.length) ? 1 : 0;
