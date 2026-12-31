// What can be seen and measured of the page. Runs in the browser, before the page's own scripts; each function returns what is wrong, as sentences.
window.Look = (() => {
  const all = selector => [...document.querySelectorAll(selector)], rect = node => node.getBoundingClientRect();
  const drawn = node => !!node.getClientRects().length && !node.closest(".sr") && getComputedStyle(node).visibility !== "hidden" && !node.closest("details:not([open])>:not(summary)");
  const place = ({ left, top, right, bottom }) => [left, top, right, bottom].map(Math.round).join(" ");
  const named = node => node.nodeType === 3 ? `"${node.data.trim().slice(0, 40)}"` : `${node.nodeName}#${node.id || node.getAttribute("class")} "${node.textContent.trim().slice(0, 40)}"`;

  /** Every piece of text in a box, with each line of it as far as its own box lets it be seen: an order's reason is cut off, and at large text the second line of the bar. */
  function* texts(box) {
    const walk = document.createTreeWalker(document.querySelector(box), NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) {
      const node = walk.currentNode, range = document.createRange(), cut = node.parentNode.closest(".cut,#words span"), strip = node.parentNode.closest(".picks");  // The strategies stand in a row that goes on beside the window.
      if (!node.data.trim() || !drawn(node.parentNode) || node.parentNode.closest("option")) continue;
      range.selectNodeContents(node);
      for (const { left, top, right, bottom } of range.getClientRects()) {
        const line = { left, top, right: cut ? Math.min(right, rect(cut).right) : right, bottom };
        if (strip) Object.assign(line, { left: Math.max(left, rect(strip).left), right: Math.min(line.right, rect(strip).right) });
        if (line.right - line.left >= 1 && bottom - top >= 1) yield { node, line };
      }
    }
  }
  /** The colour of a node's ground: its own, or the nearest one below it. */
  const ground = node => { for (; node; node = node.parentElement) { const found = getComputedStyle(node).backgroundColor; if (!/, 0\)$/.test(found)) return found; } return "rgb(0, 0, 0)"; };
  const parts = colour => colour.match(/[\d.]+/g).map(Number);
  const light = colour => parts(colour).slice(0, 3).map(part => part / 255).map(part => part <= .03928 ? part / 12.92 : ((part + .055) / 1.055) ** 2.4).reduce((sum, part, i) => sum + part * [.2126, .7152, .0722][i], 0);
  const contrast = (one, two) => { const [low, high] = [light(one), light(two)].sort((a, b) => a - b); return (high + .05) / (low + .05); };
  const red = colour => { const [r, g, b, a = 1] = parts(colour); return a > 0 && r > 140 && r > 2.5 * g && r > 2.5 * b; };

  /** The foot stays in sight, and may cover this node: on a wide window it can stand beside it. */
  const covers = (foot, node) => foot && getComputedStyle(foot).position === "sticky" && rect(node).right > rect(foot).left && rect(node).left < rect(foot).right;
  /** The cards of the strategies are swiped sideways, and the name of a slider is no button: its knob is.
      Nothing crossed, cut off, too small to hit or underlined, one title, at most one filled button, and red only for STOP. */
  function layout() {
    const bad = [], view = document.getElementById("view"), foot = document.querySelector("#page .foot");
    if (all("#page h1").length !== 1) bad.push(`${all("#page h1").length} titles`);
    if (document.documentElement.scrollWidth > innerWidth || view.scrollWidth > view.clientWidth) bad.push(`wider than the window: ${view.scrollWidth}`);
    for (const layer of ["#page", "#sheet", "#dialog", "#snack", "#session", "#nav"]) {
      const lines = [...texts(layer)].map(item => ({ ...item, stuck: !!item.node.parentNode.closest(".top,.foot,.tabs,.stay") }));
      for (const { node, line } of lines) {
        const box = node.parentNode.closest(".btn,#stop,.dot,.seg span,.chips span,#session,#nav a"), edge = box && rect(box);
        if ((line.left < -.5 || line.right > innerWidth + .5) && !node.parentNode.closest(".picks")) bad.push(`${named(node)} is outside the window: ${place(line)}`);
        if (box && (line.left < edge.left - .5 || line.right > edge.right + .5 || line.top < edge.top - 3 || line.bottom > edge.bottom + 3)) bad.push(`${named(node)} leaves its button: ${place(line)} of ${place(edge)}`);
        if (/underline/.test(getComputedStyle(node.parentNode).textDecorationLine)) bad.push(`${named(node)} is underlined`);
      }
      lines.forEach((a, i) => lines.slice(i + 1).forEach(b => {
        if (a.stuck === b.stuck && (a.node !== b.node || a.line.top !== b.line.top) && Math.min(a.line.right, b.line.right) - Math.max(a.line.left, b.line.left) > 2 && Math.min(a.line.bottom, b.line.bottom) - Math.max(a.line.top, b.line.top) > (a.line.bottom - a.line.top) * .3) bad.push(`${named(a.node)} crosses ${named(b.node)}`);
      }));
      for (const node of all(`${layer} a,${layer} button,${layer} summary,${layer} label`).filter(drawn)) {
        const { width, height } = rect(node);
        if ((width < 47.5 || height < 47.5) && !node.matches(".note summary,.set label")) bad.push(`${named(node)} is too small: ${Math.round(width)} x ${Math.round(height)}`);
      }
      const filled = all(`${layer} .filled,${layer} .btn.stop`).filter(drawn);
      if (filled.length > 1) bad.push(`${filled.length} filled buttons: ${filled.map(named)}`);
    }
    for (const node of all("body *").filter(node => drawn(node) && !node.closest("#stop,.btn.stop"))) {
      const { color, backgroundColor, borderTopColor, borderTopWidth } = getComputedStyle(node);
      if ([color, backgroundColor, borderTopWidth === "0px" ? "rgb(0, 0, 0)" : borderTopColor].some(red)) bad.push(`${named(node)} is red like STOP`);
    }
    // A sentence about a risk is in sight or still to come, never hidden behind the button that it is about.
    for (const node of all("#page .body p,#page .risks").filter(drawn)) if (covers(foot, node) && /No proven edge|can lose|does not sell/.test(node.textContent) && rect(node).bottom > rect(foot).top + 1) bad.push(`${named(node)} is hidden behind the button`);
    // A finger needs room between two buttons.
    const buttons = all(".acts .btn").filter(drawn);
    for (const one of buttons) for (const two of buttons) if (one !== two && one.parentNode === two.parentNode && Math.abs(rect(one).top - rect(two).top) < 8 && rect(two).left >= rect(one).left && rect(two).left - rect(one).right < 7.5) bad.push(`${named(one)} is too close to ${named(two)}`);
    return bad;
  }

  /** Scrolls to the end, where nothing may stay behind the foot of the page. */
  function end() {
    const view = document.getElementById("view"), foot = document.querySelector("#page .foot"), last = all("#page .body p,#page .body .row,#page .body .btn,#page .body dd,#page .body .field,#page .body summary").filter(drawn).filter(node => !node.closest(".foot")).pop();
    for (const box of [view, ...all("#sheet>section>div")]) box.scrollTop = 1e6;
    const edge = last && covers(foot, last) ? rect(foot).top : rect(view).bottom;
    return last && rect(last).bottom > edge + 1 ? [`${named(last)} stays hidden at the end of the page`] : [];
  }

  /** STOP is there when real or play money runs or nobody knows, and only then; large enough, uncovered, and beside the words of the engine. */
  function stop() {
    const bad = [], now = bar(), node = document.getElementById("stop"), there = drawn(node), { left, top, right, bottom, width, height } = rect(node);
    if (there !== (!!now && now.icon !== "square" && !now.away)) return [`STOP is ${there ? "there" : "missing"} beside ${JSON.stringify(now)}`];
    if (now?.away && (atWork() || paperOn())) return ["what may still trade is said to be left alone"];
    if (!now) return drawn(document.getElementById("session")) ? ["an empty bar is drawn"] : [];
    if (rect(document.querySelector("#words b")).height < 1 || [...texts("#words")].every(({ node }) => node.data !== now.line1)) bad.push(`the bar hides ${now.line1}`);
    const said = [document.querySelector("#words b"), document.querySelector("#words small")].map(line => line?.textContent || "");
    if (`${said}` !== `${[now.line1, now.line2]}`) bad.push(`the bar says ${said} for ${now.line1}, ${now.line2}`);
    if (!there) return bad;
    if (width < 96 || height < 47.9) bad.push(`STOP is only ${width} x ${height}`);
    if (left < 0 || top < 0 || right > innerWidth || bottom > innerHeight) bad.push(`STOP is outside the window: ${place(rect(node))}`);
    // Its corners are round.
    for (const [x, y] of [[left + width / 2, top + height / 2], [left + 10, top + 10], [right - 10, top + 10], [left + 10, bottom - 10], [right - 10, bottom - 10], [left + 4, top + height / 2], [right - 4, top + height / 2]]) {
      const hit = document.elementFromPoint(x, y);
      if (!hit?.closest("#stop")) bad.push(`STOP is covered at ${Math.round(x)} ${Math.round(y)} by ${hit && named(hit)}`);
    }
    if (contrast(getComputedStyle(node).backgroundColor, ground(document.getElementById("session"))) < 3) bad.push("STOP does not stand out from its ground");
    if (contrast(getComputedStyle(node).color, getComputedStyle(node).backgroundColor) < 4.5) bad.push("the word STOP is hard to read");
    return bad;
  }

  /** The different words in the window before anybody scrolls. Not counted: the navigation, STOP, amounts, times, names and the labels of the picture. */
  function words() {
    const edge = [...all("#session"), ...all("#page .foot")].filter(drawn).map(node => rect(node).top), found = new Set();
    for (const layer of ["#page", "#session"]) for (const { node, line } of texts(layer)) {
      if (node.parentNode.closest("#stop,.scale") || line.top < 0 || line.top > innerHeight - 4 || line.left >= innerWidth || layer === "#page" && !node.parentNode.closest(".foot") && line.top > Math.min(...edge) - 4) continue;
      for (const word of node.data.split(/\s+/)) {
        const plain = word.toLowerCase().replace(/^\W+|\W+$/g, "");
        if (/[a-z]/.test(plain) && !/\d/.test(plain) && !/^([ts]?qqq|grande|robinhood|am|pm|mon|tue|wed|thu|fri|sat|sun)$/.test(plain)) found.add(plain);
      }
    }
    return [...found];
  }

  /** The sentences of the page that can be seen without scrolling. */
  const sentences = () => [...new Set([...texts("#page")].filter(({ line }) => line.top < rect(document.getElementById("view")).bottom - 4).map(({ node }) => node.data))].flatMap(text => text.match(/[^.]+[a-z\d)]\.(?=\s|$)/g) || []);

  /** Home says an amount only when it is known, with its time when it is old, names all that is held, and has its picture in proportion. */
  function home() {
    const bad = [], page = document.getElementById("page"), said = page.innerText, { money, held } = told, value = document.querySelector("#page .value"), result = document.querySelector("#page .result")?.innerText || "";
    if (!!value !== (money?.value != null) && !starting()) bad.push(`the account value ${value?.innerText} is shown for ${money?.value}`);
    if (value && money.value_old && !/at .*\d:\d\d/.test(result)) bad.push(`the old value ${value.innerText} has no time`);
    if (/\$/.test(result) && !/GRANDE/.test(result)) bad.push(`whose result is ${result}?`);
    if (money?.today == null && /\$/.test(result)) bad.push(`the result ${result} is unknown`);
    if (money?.today_old && /\$/.test(result) && !/at .*\d:\d\d/.test(result)) bad.push(`the old result ${result} has no time`);
    for (const { node } of texts("#page")) if (/%/.test(node.data) && !/QQQ/.test((node.parentNode.closest(".row") || node.parentNode).textContent)) bad.push(`${named(node)} is a share of what?`);
    for (const symbol of [...(money?.held || []).map(item => item.symbol), ...held?.match(/[TS]QQQ/g) || []]) if (!said.includes(symbol)) bad.push(`${symbol} is held, but not named`);
    return [...bad, ...picture()];
  }
  function picture() {
    const bad = [], canvas = document.getElementById("sky"), box = document.querySelector(".picture"), { width, height } = rect(box);
    if (canvas.getAttribute("aria-hidden") !== "true" || !canvas.nextElementSibling.matches(".sr") || told.market && !canvas.nextElementSibling.textContent.trim()) bad.push("the picture has no words for those who cannot see it");
    if (innerWidth < 700 ? height > innerHeight / 3 + 1 : width * height > innerWidth * innerHeight / 3) bad.push(`the picture takes ${Math.round(width)} x ${Math.round(height)} of ${innerWidth} x ${innerHeight}`);
    const labels = canvas.view?.notes || [];
    labels.forEach(([x, y, wide, tall, text], i) => {
      if (x - wide / 2 < 0 || x + wide / 2 > canvas.view.w || y - tall / 2 < 0) bad.push(`the label ${text} is outside the picture`);
      for (const other of labels.slice(i + 1)) if (Math.abs(x - other[0]) < (wide + other[2]) / 2 && Math.abs(y - other[1]) < (tall + other[3]) / 2) bad.push(`the labels ${text} and ${other[4]} touch`);
    });
    return bad;
  }

  return { layout, end, stop, words, sentences, home };
})();
