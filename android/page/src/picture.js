// ---------- Home's picture: the stretch of the market as a day in the mountains ----------
const isOpen = () => !!told.stretch && told.stretch.kind !== "closed", opening = () => ms(told.stretch.next.starts_at) - now();
/** What the sky is: nobody watching is gone, held is warm, night is night. The first start is a dawn, unless the market stays closed for long. */
const mood = () => starting() ? isOpen() || opening() < 60 * MINUTE ? "dawn" : "night" : /gone|unknown/.test(told.light) ? "gone" : told.stretch?.kind !== "day" ? "night" : told.held ? "warm" : "day";

/** The box in which the ridge stands, and the scale below it. The canvas reaches up to the edge of the window, behind the words. */
function picture() {
  const { stretch } = told, { prices = [], base } = day || {}, last = prices[prices.length - 1], move = last && base && (last[1] / base - 1) * 100, first = starting();
  const next = known.bar?.line2;  // The same words here as in the bar.
  const scale = !stretch ? [] : !isOpen() ? ["Market closed", /^Opens/.test(next) ? next : `Opens ${opening() < 60 * MINUTE ? `in ${count(Math.ceil(opening() / MINUTE), "minute")}` : coming(stretch.next.starts_at)}`] : first ? ["Market open", `Until ${clock(stretch.ends_at)}`]
    : [clock(stretch.starts_at), move != null && !(awaited() && told.watch.gauge?.buys && told.watch.gauge.unit === "move") && `QQQ ${move < 0 ? "−" : "+"}${Math.abs(move).toFixed(2)}%`, clock(stretch.ends_at)];
  return h`<canvas id="sky" aria-hidden="true"></canvas><p class="sr">${pictureWords()}</p><div class="picture ${first ? "first" : !isOpen() ? "low" : told.held && "less"}"></div><p class="scale">${scale.map(text => h`<span>${text}</span>`)}</p>`;
}

/** The fund of a golden part: what was bought at its start or sold at its end, else what is still held. */
const fundOf = ([from, to]) => [...day.orders.filter(({ side, at, quantity }) => quantity && ms(at) === ms(side === "buy" ? from : to)), ...day.held][0]?.symbol;

/** The picture for those who cannot see it. */
function pictureWords() {
  const { prices = [], spans = [], gaps = [] } = day || {}, say = (what, [from, to]) => `${what} from ${clock(from)} to ${to && ms(to) < now() ? clock(to) : "now"}. `;
  return h`${told.market && `Market ${told.market}. `}${spans.map(span => say(`${fundOf(span)} held`, span))}${gaps.map(gap => say("No checks", gap))}${prices.length > 1 && `QQQ, as GRANDE read it, from ${usd(prices[0][1])} to ${usd(prices[prices.length - 1][1])}.`}`;
}

/** The labels in the picture. What finds no free place is left out, so the low comes last, and the high before it. */
function notes(view, pen) {
  const { x, arc, r, line } = Sky.plan(view), { w, top, base, at, size, held, prices } = view, tall = size * 1.3, found = [];
  if (line.length < 2) return found;
  const light = [x(at), arc(at), 2 * r, 2 * r], lines = [...line, ...Array.from({ length: 101 }, (_, i) => [x(i / 100), arc(i / 100)])];
  const touches = (box, others) => others.some(([a, b, wide = 0, high = 0]) => Math.abs(box[0] - a) < (box[2] + wide) / 2 + 5 && Math.abs(box[1] - b) < (tall + high) / 2 + 4);
  /** Not outside, not on the light or another label, and if possible not on a line. */
  const put = (text, places, gold) => {
    const wide = pen.measureText(text).width + size, edge = 8 + wide / 2;
    const free = places(wide).map(([px, py]) => [Math.min(w - edge, Math.max(edge, px)), py, wide, tall, text, gold]).filter(box => box[1] - tall / 2 > top && box[1] + tall / 2 < base && !touches(box, [light, ...found]));
    if (free[0]) found.push(free.find(box => !touches(box, lines)) || free[0]);
  };
  /** Tries these sides of a point: [1, 0] is right of it, [0, -1] over it. */
  const price = (point, ...sides) => {
    const text = prices[line.indexOf(point)][1].toFixed(2);
    if (!found.some(box => Math.abs(box[4] - text) < .2)) put(text, wide => sides.map(([right, below]) => [point[0] + right * (wide / 2 + 10), point[1] + below * (tall / 2 + 8)]));
  };
  const [high, ...others] = [...line].sort((a, b) => a[1] - b[1]);
  price(line[line.length - 1], [1, 0], [-1, 0], [0, 1], [0, -1]);
  // The fund stands under its golden line, where that is highest.
  for (const [from, to, fund] of held) put(fund, wide => line.filter(([, , part]) => part >= from && part <= to).filter((_, i, all) => i >= all.length * .2 - 1 && i < all.length * .8).map(([px]) => [px, Math.max(...line.filter(point => Math.abs(point[0] - px) < wide / 2 + 6).map(([, py]) => py)) + tall / 2 + 7]).sort((a, b) => a[1] - b[1]), true);
  price(high, [0, -1], [1, 0], [-1, 0]);
  price(others[others.length - 1], [0, 1], [1, 0], [-1, 0]);
  return found;
}

/** Paint it when the page stands, because only then its places are known. */
function paint() {
  const canvas = $("sky"), { offsetLeft: side, offsetTop: top, offsetWidth, offsetHeight, offsetParent } = find(".picture"), base = top + offsetHeight, w = Math.min(offsetParent.offsetWidth, wide() ? side + offsetWidth + 40 : Infinity);
  const open = isOpen() && !starting(), { seen = [], prices = [], spans = [], gaps = [] } = open && day || {}, start = ms(told.stretch?.starts_at), looked = told.light !== "none" && ms(seen[seen.length - 1]?.[1]);
  const part = at => Math.round(1e3 * Math.min(1, Math.max(0, (at - start) / (ms(told.stretch.ends_at) - start)))) / 1e3, size = Math.min(20, parseFloat(getComputedStyle(root).fontSize));
  const view = { w, h: base + 40, top, base, side, size, font: `600 ${size}px Office`, mode: mood(), veil: /veiled|unknown/.test(told.light), large: starting(), at: open ? part(looked || now()) : null,
    prices: prices.map(([seconds, price]) => [part(start + seconds * 1e3), price]), held: spans.map(span => [...span.map(at => part(ms(at))), fundOf(span)]), gaps: gaps.map(gap => gap.map(at => at ? part(ms(at)) : 1)) };
  const key = JSON.stringify(view), pen = canvas.getContext("2d");
  if (canvas.drawn === key) return;  // The sky does not move by itself, only with a check.
  canvas.drawn = key;
  pen.font = view.font;
  Object.assign(canvas.style, { width: `${w}px`, height: `${view.h}px` });
  Sky.draw(canvas, { ...view, notes: notes(view, pen) });
}
