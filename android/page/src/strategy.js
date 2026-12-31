// ---------- Strategy: chosen by picture, tried on a day. Python finds every moment with the rule itself; this file only asks and draws ----------
/** The idea of each rule in 124 x 52: the price, "g" what the rule looks at, "a" a stretch of time, then where it buys and where it sells. */
const SKETCHES = {
  qqq_momentum: ["M2 38 14 42 26 36 38 40 52 30 66 22 80 14 92 18 104 30 122 40", "M26 36H66", "M26 4H66V48H26Z", [66, 22], [104, 30]],
  speed: ["M2 42 16 44 30 38 44 34 56 24 70 20 84 12 98 14 110 24 122 34", "M28 42 88 8", "", [58, 24], [110, 24]],
  bend: ["M2 38 18 42 32 41 46 37 58 29 70 18 82 11 94 9 108 12 122 20", "M22 43Q58 42 78 8", "", [52, 34], [92, 9]],
  band: ["M2 24 14 14 28 22 40 36 52 44 64 34 78 24 90 12 104 18 122 26", "M2 25H122M2 11H122M2 39H122", "", [52, 43], [78, 25]],
  day: ["M2 34 16 40 30 32 44 20 58 12 72 14 86 16 100 26 122 40", "M2 34 40 31 70 26 122 24", "", [38, 26], [98, 25]],
  opening_breakout: ["M2 30 10 22 20 34 30 24 40 32 52 28 64 16 78 8 92 12 106 24 122 28", "M42 20H122M42 36H122", "M2 20H42V36H2Z", [64, 16], [104, 22]],
  close_momentum: ["M2 42 16 38 30 40 46 30 60 32 74 24 88 22 104 14 122 8", "M2 42H122", "M92 4H122V48H92Z", [96, 18]],
  first_half_hour_momentum: ["M2 40 12 32 24 20 38 24 54 18 70 26 86 20 104 14 122 8", "M2 40 26 20", "M2 4H26V48H2Z", [100, 15]],
  ema_momentum: ["M2 14C40 20 60 46 122 10", "M2 24C50 28 70 34 122 26", "", [92, 29]],
  multi_horizon_trend: ["M2 44 18 38 32 40 48 28 64 30 80 18 96 20 122 8", "M8 34 104 4M44 40 114 18M80 34 120 24", "", [80, 18]],
  cost_aware_trend: ["M2 44 24 43 44 42 56 30 68 18 80 6 100 5 122 5", "M50 48 88 6", "", [68, 18]],
  conservative_ensemble: ["", "M20 16v20M10 26h20M48 16v20M38 26h20M68 26h20M96 26h20"],
  cash: ["M2 26H122"],
  "": ["M4 36h12v8h12V24h12v10h12V14h12v14h12V8h12v12h12V6h10"],
};
const TRIANGLE = { buy: "M0-7 7 6H-7Z", sell: "M0 7 7-6H-7Z" };
const triangle = (buys, x, y, size = 1) => h`<path class="${buys ? "buys" : "sells"}" d="${buys ? TRIANGLE.buy : TRIANGLE.sell}" transform="translate(${x} ${y})scale(${size})"/>`;
function sketch(name) {
  const [price, sees, time, buy, sell] = SKETCHES[name] || [];
  return h`<svg class="sketch" viewBox="0 -8 124 64" aria-hidden="true">${time && h`<path class="a" d="${time}"/>`}${sees && h`<path class="g" d="${sees}"/>`}<path d="${price}"/>
    ${buy && triangle(true, buy[0], buy[1] + 13)}${sell && triangle(false, sell[0], sell[1] - 9)}</svg>`;
}
/** Every rule as a card. For real money, last the way to the others in Practice. */
const picks = (mode, now) => h`<div class="picks" role="radiogroup" aria-label="Strategy">${offered(mode).map(({ profile: { name }, label, few, night }) => tick("radio", `rule-${name || "own"}`, "strategy", name, name === now?.name,
  h`<span>${sketch(name)}${name === now?.name && h`<i class="badge">${icon("check")}</i>`}<b>${label}</b><small>${few}${mode === "f" && night && h`<span class="sr">, day and night</span>${icon("moon")}`}</small></span>`, { look: "pick", off: saving() }))}
  ${mode === "f" && h`<a class="tick pick" href="#practice/rule"><span>${sketch("bend")}<i class="badge only">${icon("flask")}</i><b>More in Practice</b><small>Play money</small></span></a>`}</div>`;

// ---------- The picture of the day ----------
const LANE = 9, ROOM = 22, PRICE = 96, CROWD = 12;  // The lane under the price, what the triangles need above and below it, the least height of the price itself, and how many triangles are drawn large.
const each = (curves, em) => Math.round((curves.length > 1 ? 25 : 34) + 9 * em);
/** The least height of the picture. On a low window only the curve that names the rule is drawn, and where only one
    column has room on a window that is lower still, the price is lower too. */
const least = (curves, em) => (screenHeight() < 480 && !roomy() ? PRICE * .6 : PRICE) + 2 * ROOM + 15 * em + LANE + curves.length * each(curves, em) + 6;
const curvesOf = (spot, low) => (spot?.curves || []).slice(low ? -1 : 0);
/** What the limits would stop is pale: purchase number `stops` + 1 and all that follows it. */
const pale = (spot, at) => spot.stops != null && spot.marks.slice(0, at + 1).filter(mark => mark.buys).length > spot.stops;
/** From when to when a fund was held. What was bought or sold in several parts is one. */
function stretches(spot) {
  const all = [];
  spot.marks.forEach((mark, i) => {
    const last = all[all.length - 1];
    if (!mark.buys) { if (last) last.end = mark; }
    else if (!last || last.end || last.fund !== mark.fund) all.push({ fund: mark.fund, from: mark, off: pale(spot, i) });
  });
  return all;
}
/** `day` has the prices, `spot` what the rule does at one position of its sliders, `at` the moment that is explained. What was bought before the opening
    has a time below 0, and what GRANDE did without recorded prices has no price. */
function plot(day, spot, at, { width, height, em, low }) {
  const small = curvesOf(spot, low), line = 15 * em, lane = line + LANE, step = each(small, em), high = height - lane - small.length * step - 6, { prices } = day, { marks } = spot;
  const known = prices.map(([, price]) => price), bottom = Math.min(...known), top = Math.max(...known);
  const X = second => Math.round(Math.max(0, second) / day.seconds * width * 10) / 10, Y = price => Math.round((crown + (top - price) / (top - bottom || 1) * (high - ROOM - crown)) * 10) / 10;
  const way = (points, y = Y) => points.map(([second, value], i) => `${i && second - points[i - 1][0] <= 300 ? "L" : "M"}${X(second)} ${y(value)}`).join("");  // A hole in the prices stays a hole.
  const whole = points => `M${points.map(([second, price]) => `${X(second)} ${Y(price)}`).join("L")}`, size = marks.length > CROWD ? .55 : 1;
  const held = stretches(spot), seen = marks[at] || spot.near, [from, to] = seen?.band || [], early = X(spot.first ?? day.seconds), inside = mark => mark?.at >= 0 && mark.price != null;
  const block = ({ from, end }) => [X(from.at), Math.max(3, X(end ? end.at : day.now) - X(from.at))], room = line * 3.4;  // A name stands in its block, or else once beside "QQQ".
  const unnamed = [...new Set(held.map(({ fund }) => fund))].filter(fund => !held.some(part => part.fund === fund && block(part)[1] > room)), crown = ROOM + (unnamed.length && line * .8);
  const during = ({ from, end }) => [...inside(from) ? [[from.at, from.price]] : [], ...prices.filter(([second]) => second > from.at && second < (end ? end.at : Infinity)), ...inside(end) ? [[end.at, end.price]] : []];
  const left = !seen || X(seen.at) > width / 3, side = left ? h`x="0"` : h`x="${width}" text-anchor="end"`, names = left ? 0 : width - line * (2.5 + 4.3 * unnamed.length);  // Names stand on the side where the moment is not.
  const title = (name, y) => h`<rect class="name" x="${left ? 0 : width - name.length * line * .54}" y="${y - line * .8}" width="${name.length * line * .54}" height="${line}"/><text class="halo" font-size="${line}" ${side} y="${y}">${name}</text>`;
  return h`<svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}"><clipPath id="clip"><path d="M0 0H${width}V${high}H0Z"/></clipPath>
    ${!spot.real && h`<path class="early" d="M0 0H${early}V${high}H0Z"/>`}
    <g clip-path="url(#clip)">${from != null && h`<path class="band" d="M${X(from)} 0H${X(to)}V${high}H${X(from)}Z"/>${from < 0 ? h`<path class="open" d="M1.5 0V${high}"/>` : h`<path class="edge" d="M${X(from)} 0V${high}"/>`}`}
      ${seen?.range && h`<path class="sees" d="M${X(from)} ${Y(seen.range[1])}H${X(to)}V${Y(seen.range[0])}H${X(from)}Z"/>`}
      ${spot.lines.map(points => h`<path class="rule" d="${way(points)}"/>`)}<path class="price" d="${way(prices)}"/>${held.map(part => { const d = way(during(part)); return h`<g class="${part.off && "pale"}"><path class="own ${part.fund}" d="${d}"/>${part.fund === "SQQQ" && h`<path class="inner" d="${d}"/>`}</g>`; })}
      ${(seen?.levels || []).map(price => h`<path class="level" d="M${X(from ?? 0)} ${Y(price)}H${X(Math.max(seen.at, to ?? 0))}"/>`)}
      ${seen?.line && h`<path class="gap" d="${whole(seen.line)}"/><path class="sees" d="${whole(seen.line)}"/>`}</g><text class="halo" font-size="${line}" x="${names}" y="${line}">QQQ</text>
    ${unnamed.map((fund, i) => { const x = names + line * (2.9 + 4.3 * i); return h`<g><text class="halo" font-size="${line}" x="${x + line}" y="${line}">${fund}</text><rect class="fund-${fund}" x="${x}" y="${line * .3}" width="${line * .75}" height="${line * .6}" rx="3"/></g>`; })}
    ${marks.map((mark, i) => i !== at && inside(mark) && h`<g class="${pale(spot, i) && "pale"}">${triangle(mark.buys, X(mark.at), Y(mark.price) + (mark.buys ? 1 : -1) * (4 + 9 * size), size)}</g>`)}
    ${inside(marks[at]) && h`<circle class="buys" r="3.5" cx="${X(seen.at)}" cy="${Y(seen.price)}"/>${triangle(seen.buys, X(seen.at), Y(seen.price) + (seen.buys ? 17 : -17), 1.45)}`}
    ${small.map(({ name, points, smallest }, i) => {
      const y0 = high + 6 + i * step, most = Math.max(smallest * 1.25 || 0, ...points.map(([, value]) => Math.abs(value))), y = value => Math.round((y0 + step / 2 - value / most * (step / 2 - 3)) * 10) / 10;
      const now = seen && points.reduce((best, point) => Math.abs(point[0] - seen.at) < Math.abs(best[0] - seen.at) ? point : best);
      return h`<path class="edge" d="M0 ${y(0)}H${width}"/>${smallest && h`<path class="level" d="M0 ${y(smallest)}H${width}M0 ${y(-smallest)}H${width}"/>`}<path class="price" d="${way(points, y)}"/>
        ${now && h`<circle class="buys" r="4" cx="${X(now[0])}" cy="${y(now[1])}"/>`}${title(name, y0 + line * .8)}`;
    })}
    ${held.map(part => { const { fund, off } = part, [start, wide] = block(part), y = height - lane;
      return h`<g class="${off && "pale"}"><rect class="fund-${fund}" x="${start + .8}" y="${y + .8}" width="${wide - 1.6}" height="${lane - 1.6}" rx="${Math.min(6, wide / 3)}"/>${wide > room && h`<text font-size="${line}" text-anchor="middle" x="${start + wide / 2}" y="${y + lane / 2 + line * .34}">${fund}</text>`}</g>`; })}</svg>`;
}
const sign = ({ buys }) => h`<svg class="tri" viewBox="-8 -8 16 15" aria-hidden="true">${triangle(buys, 0, 0)}</svg>`;
/** With its weekday when that is not the one on which the day opened: "Wed 7:21 AM". */
const hour = (day, second) => {
  const at = day.opened + second * 1e3, name = at => stamp(at, undefined, { weekday: "short" });
  return `${name(at) === name(day.opened) ? "" : `${name(at)}\xa0`}${clock(at)}`;
};
/** What GRANDE did stands in the past; what only the rule says is never told as if it had happened. */
const did = ({ buys, fund }, real) => `${real ? buys ? "Bought" : "Sold" : buys ? "Would buy" : "Would sell"} ${fund}`;
function headline({ day, spot, at, error }) {
  if (error) return ["Cannot be shown", error];
  const mark = spot.marks[at];
  return mark ? [`${did(mark, spot.real)}, ${hour(day, mark.at)}`, mark.why] : spot.real ? ["Nothing bought or sold", ""] : spot.waits ? ["Cannot buy this day", spot.waits.split(". ")[0]]
    : [day.now > day.seconds - 60 ? "No buy this day" : day.short === "Today" ? "No buy yet" : `No buy by ${hour(day, day.now)}`, spot.near?.why || spot.later];
}
/** Why nothing is bought before a time, in the middle of the scale. */
const untilWhen = (day, spot) => spot.real ? "What GRANDE did" : spot.waits ? "Cannot buy" : spot.closing != null ? `Can buy from ${hour(day, spot.closing)}` : spot.first == null ? "Collects prices" : `Collects prices until ${hour(day, spot.first)}`;
/** The purchases of the day itself. Those of the night are counted beside them. */
const buysOf = spot => count(spot.marks.filter(mark => mark.buys && mark.at >= 0).length, "buy");

// ---------- One slider. Only its knob can be dragged, so that a finger that scrolls the page never moves it ----------
const KEYS = { band: h`<path class="band" d="M5 2H23V22H5Z"/><path d="M5 2V22M23 2V22"/>`, level: h`<path class="level" d="M2 6H26"/><path d="M2 20 10 16 18 18 26 7"/>`, line: h`<path class="level" d="M2 5H26M2 19H26"/><path d="M2 12H26"/>` };
/** Where a value stands, counted in steps. Between two steps it stands between them, and outside them at the end. */
const place = (stops, value) => {
  const next = stops.findIndex(stop => stop >= value);
  return next < 0 ? stops.length - 1 : next && next - 1 + (value - stops[next - 1]) / (stops[next] - stops[next - 1]);
};
const near = (stops, at) => stops[Math.max(0, Math.min(stops.length - 1, Math.round(at)))];
/** The range input moves in half steps, so that a key leads from between two steps to the next one. */
const stepped = (stops, value, wanted) => {
  const at = place(stops, value), now = Math.round(at * 2);
  return near(stops, Math.abs(wanted - now) > 1 ? wanted / 2 : wanted > now ? Math.floor(at) + 1 : Math.ceil(at) - 1);
};
/** The number in a field, a comma counting as a point; undefined for what is none or lies outside. */
const typedValue = ({ min, max, digits }, text) => {
  const plain = text.trim().replace(",", "."), value = Number(plain);
  return /^\d*\.?\d+$/.test(plain) && value >= min && value <= max ? Number(value.toFixed(digits)) : undefined;
};
/** What may stand in the field, and a value with its unit. */
const fromTo = ({ min, max, digits, spoken }) => `${min.toFixed(digits)} to ${max.toFixed(digits)} ${spoken}`;
const measured = ({ digits, unit }, value) => `${value.toFixed(digits)}${unit === "min" ? " min" : unit}`;
/** The first field whose text is not taken: what it needs, and its id. Nothing may go on as if that text counted. */
const untaken = rule => rule?.sliders.filter(({ key, ...slider }, i) => typed[`exact-${key}`] != null && meant({ ...slider, value: rule.now[i] }, typed[`exact-${key}`]) === undefined).map(slider => [fromTo(slider), `exact-${slider.key}`])[0];
function untype() {
  for (const id in typed) if (id.startsWith("exact-")) {
    delete typed[id];
    if (fault?.id === id) fault = undefined;
  }
}
/** `from`: the move at which a session really buys, if that is another one. `about` leads to what the setting means. */
function slide({ key, label, unit, spoken, stops, preset, draws, digits }, value, from, about) {
  const at = place(stops, value), last = stops.length - 1, share = i => (i / last).toFixed(4), shown = value.toFixed(digits), id = `exact-${key}`, bad = fault?.id === id, below = bad ? fault.text : from;
  return h`<div class="slide" data-k="slide ${key}"><div class="set"><svg class="key" viewBox="0 0 28 24" aria-hidden="true">${KEYS[draws]}</svg><a href="#${about}/${key}">${label}${icon("info")}</a>${value !== preset && button("reset", h`Reset<span class="sr">, ${label}</span>`, "text", { extra: key })}</div>
    <div class="move"><div class="glide" data-slide="${key}" style="--at:${share(at)}">${stops.map((stop, i) => h`${Math.abs(i - at) > .3 && h`<i class="${i > at && "off"}" style="--at:${share(i)}"></i>`}${stop === preset && h`<i class="home" style="--at:${share(i)}"></i>`}`)}
      <input type="range" id="slide-${key}" aria-label="${label}" min="0" max="${last * 2}" step="1" value="${Math.round(at * 2)}" aria-valuetext="${shown} ${spoken}${value === preset ? ", preset" : ""}"><b class="knob"></b></div>
      <label class="exact"><input id="${id}" inputmode="decimal" enterkeyhint="done" autocomplete="off" aria-label="${label}, ${spoken}" value="${typed[id] ?? shown}" ${below && h`aria-describedby="${id}-help"`} ${bad && h`aria-invalid="true"`}><i aria-hidden="true">${unit}</i></label></div>
    ${below && h`<p class="help ${bad && "fault"}" id="${id}-help" ${bad && h`role="alert"`}>${bad && icon("triangle")}${below}</p>`}</div>`;
}

// ---------- What Python answers. It reads the setup, its limits and the records itself, and never writes; the page asks and keeps the answers while it is open ----------
/** `day` and `at` are what the owner chose, `before` the moments that a slider has just changed. `tapes` has the prices by day; `spots` what a rule
    does and costs, by day, rule and values. `dated` is when `days` were read, `usual` the one among them that is shown until the owner chooses.
    `last` is what was drawn last. `failed` tells what could not be answered, and when. */
let look = {}, ticket = 0, resting, framed, drag, finger;
const recent = at => at > Date.now() - MINUTE;
const soon = () => { framed = framed || requestAnimationFrame(() => { framed = 0; draw(); }); };  // At most once for each picture of the screen.
/** Another page was opened: what the last one knew may have changed. Once a setup is saved, trying a rule without Save chooses nothing; only what
    was refused with something else of that setup waits for the correction. */
function forgetLook() {
  const tried = shown === "limits/rule" && setup && stored() && refusal?.typed !== typedNow();
  look = {};
  untype();
  for (const id in form) if (id.startsWith("look-") || tried && /^f-(rule|now)/.test(id)) delete form[id];
}
/** What is being saved is what stood there when Save was pressed, so nothing moves until that is done. */
const saving = () => /^(save|review)$/.test(busy);

/** What the page shows now. `spot` and `day` are missing as long as Python has not answered. */
function stage(mode) {
  const going = mode === "f" && live(), kept = trying(mode);
  if (look.mode !== mode || look.going !== going || look.kept !== kept) {  // A session began or ended: a finger that is still down must not go on in the other choice.
    look = { mode, going, kept, tapes: {}, spots: {}, failed: {} };
    drag = finger = undefined;
    untype();
  }
  const rule = chosen(mode), { days, tapes, failed } = look, whole = mode === "paper" && rule?.name ? finely(rule) : undefined;
  const id = days && (look.day || look.usual || "example"), keyOf = values => JSON.stringify([id, rule.name, values, whole]), key = rule?.name && id ? keyOf(rule.now) : "days";
  const spot = look.spots[key], error = spot?.error || !spot && failed[key]?.text;
  if (spot && look.before) {  // The first moment that differs from before is explained, so that the change is seen; else the same one.
    const { marks, real, at } = look.before, first = spot.marks.findIndex((mark, i) => ["at", "fund", "buys"].some(name => mark[name] !== marks[i]?.[name]));
    Object.assign(look, { before: undefined, at: spot.real || real ? undefined : first < 0 ? at : first });
  }
  const most = Math.max(0, spot?.marks.length - 1 || 0);
  return { mode, rule, days, id, key, keyOf, whole, spot, error, into: look, day: tapes[id], at: Math.min(look.at ?? (spot?.real ? most : 0), most) };
}
/** The same for a page that is being drawn: what it lacks is asked when it has rested for a moment. */
function drawn(mode) {
  const all = stage(mode);
  clearTimeout(resting);
  resting = setTimeout(inquire, all.spot || atWork() ? 150 : 0, all);
  return all;
}
/** What to ask next, or nothing: the days, what is shown, and when that is known the steps that the sliders can reach next, so that a drag only draws.
    What is shown is asked again after a minute, and the days too, because the page may stay open over night. While a session runs nothing is asked
    ahead, because the engine shares one Python with this work. */
function nextQuestion({ rule, days, key, keyOf, spot, into: { dated, spots, failed } }) {
  const due = (at, key) => !recent(at) && !recent(failed[key]?.at);
  if (!rule?.name) return;
  if (days && !(spot && drag) && due(spot?.at, key)) return { key, positions: [rule.now] };
  if (!drag && due(dated, "days")) return { key: "days" };
  if (!spot || !told.free || paperOn() || recent(failed.ahead?.at)) return;
  for (const [i, { stops }] of rule.sliders.entries()) {
    const positions = stops.map(stop => rule.now.map((value, n) => n === i ? stop : value)).filter(values => !spots[keyOf(values)]);
    if (positions.length) return { key: "ahead", positions };
  }
}
async function inquire(all) {
  const { mode, rule, id, keyOf, whole, into, day: tape } = all, question = nextQuestion(all), text = question && `${keyOf(0)}${JSON.stringify(question)}`;
  if (!question || into.asked === text) return;
  into.asked = text;
  try {
    if (question.key === "days") {
      const { days } = await ask("app_strategy_days"), names = days => JSON.stringify(days?.map(({ id, short }) => [id, short]));
      if (names(days) !== names(into.days)) {  // Another day has begun: what was "Today" has another name, and what happened in it is over.
        const usual = !into.going && days.find(({ now, seconds }) => now > seconds - 900) || days[0];
        Object.assign(into, { tapes: {}, spots: {}, at: undefined, before: undefined, usual: usual?.id, day: days.some(({ id }) => id === into.day) ? into.day : undefined });
      }
      Object.assign(into, { days, dated: Date.now() });
    } else {
      const { dropped, day, prices, positions } = await tryOut(mode, rule.name, id, question.positions, whole, question.key !== "ahead" && (!tape || tape.short === "Today"));
      if (dropped) return;
      if (prices) into.tapes[id] = { ...day, prices };
      for (const spot of positions) into.spots[keyOf(spot.values)] = { ...spot, at: Date.now() };
    }
    delete into.failed[question.key];
  } catch (error) { into.failed[question.key] = { text: error.message, at: Date.now() }; } finally {
    if (into.asked === text) into.asked = "";
    draw();
  }
}
/** Python answers only the newest question. It gets the funds and limits as they stand in the form, unless those of a session count. */
const tryOut = (mode, name, day, positions, rule, prices = false) => ask("app_strategy_look",
  { mode, name, day, positions, rule, prices, ticket: ++ticket, night: mode === "f" ? ownNight() : null, form: trying(mode) === "f" ? documentFromForm() : null });
/** The chosen rule as Python has checked it, which alone is saved. One whose sliders nobody moved stays as it is; GRANDE's own tests have none. */
async function checkedRule(mode) {
  const rule = chosen(mode);
  if (!rule?.name) return;
  const whole = mode === "paper" ? finely(rule) : rule.profile;
  if (`${rule.now}` === `${rule.stands}`) return whole;
  for (;;) {
    const { positions } = await tryOut(mode, rule.name, "example", [rule.now], mode === "paper" ? whole : undefined);
    if (positions) return positions[0].profile;
  }
}

// ---------- The page ----------
/** Everything below the cards. `end` is the foot of the page, where it stands inside the right one of two columns. While Python computes, everything keeps
    its place: the lines of the same rule stay and are pale, and those of another one cannot be seen. */
function trial(all, end) {
  const { mode, rule, days, day, spot, error, at } = all, to = mode === "f" ? "limits" : "practice", edge = h`<b>No proven edge.</b>`;
  if (!rule?.name) return h`<div class="see">${rule && h`<div class="moment"><p class="now"><b>Nothing to show</b><small>${rule.what}</small></p></div>`}<p class="past">${edge}</p></div>${end}`;
  const ready = error || spot && day, many = spot?.marks.length || 0;
  if (ready) {
    const [title, small] = headline(all), bought = !error && buysOf(spot);
    look.last = { name: rule.name, spot, title, small, bought, mark: !error && spot.marks[at], many, scale: day && [hour(day, 0), !error && untilWhen(day, spot), hour(day, day.seconds)] };
    speak(`${day?.name || ""}. ${bought || ""}. ${title}. ${small}`);
  }
  const { last = {} } = look, { limit, night, past } = last.spot || {}, wait = ready ? "" : last.name === rule.name ? "old" : "gone";
  return h`<div class="see"><div class="look"><div class="moment">${button("mark", h`${icon("go")}<span class="sr">Earlier moment</span>`, "text back", { extra: "-1", off: at <= 0 })}
      <p class="now">${wait && icon("ring")}<b class="${wait && "gone"}">${last.mark && sign(last.mark)}${last.title || "\xa0"}</b><small class="${wait && "gone"}">${last.small || "\xa0"}</small></p>
      ${button("mark", h`${icon("go")}<span class="sr">Later moment</span>`, "text", { extra: "1", off: at >= many - 1 })}</div>
    <div class="plot ${wait && "old"}" id="plot" aria-hidden="true"></div>
    <div class="scale ${wait}">${last.scale ? last.scale.map(text => h`<span>${text}</span>`) : "\xa0"}</div></div>
    <p class="sr" id="moments" role="status">${look.spoken}</p>
    ${limit && h`<p class="small cap ${wait}">${limit}</p>`}${night && h`<a class="past ${wait}" href="#${to}/moments"><span>${night}</span>${icon("go")}</a>`}
    ${past ? h`<a class="past" href="#${to}/past"><span>${edge} <span class="${wait}">${past.line}</span></span>${icon("info")}</a>` : h`<p class="past">${edge}</p>`}</div>
    <div class="tune"><div class="day">${days?.length ? chips("day", "Day", days.map(({ id, short, name }) => [id, h`<span class="sr">${name}</span><i aria-hidden="true">${short}</i>`]), all.id) : h`<p class="small">${days && "A made-up day. None is recorded yet."}</p>`}
      ${last.bought && (last.many ? link(`${to}/moments`, last.bought, `text ${wait}`) : h`<span class="btn text none ${wait}">${last.bought}</span>`)}</div>
    ${rule.sliders.map((slider, i) => slide(slider, rule.now[i], i === rule.sliders.length - 1 && spot?.from, `${to}/setting`))}${mode === "paper" && finerFields(rule)}${end}</div>`;
}
/** The settings that no slider has. */
function finerFields(rule) {
  const list = finer(rule);
  return list.length > 0 && more("finer", "More settings", list.map(([key, id, value]) => {
    if (key === "step") return select(id, "One step", rule.intervals.map(seconds => [`${seconds}`, count(seconds / 60, "minute")]), value);
    const { name, unit, help } = settingOf(rule, key);
    return input(id, name, value, { unit, help });
  }));
}
/** A rule with the values of its sliders: "Recent move, 120 min, 0.30%". */
const inWords = ({ label, sliders }, values) => [label, ...sliders.map((slider, i) => measured(slider, values[i]))].join(", ");
const strategyPage = (mode, rest) => {
  const all = drawn(mode);
  return { title: "Strategy", paint: () => paintStrategy(all), ...rest(all, untaken(all.rule)), body: end => h`<div class="strat">${picks(mode, all.rule)}<div class="try">${trial(all, end)}</div></div>` };
};
PAGES["practice/rule"] = () => strategyPage("paper", (all, need) => ({ foot: button("leave", "Done", "filled", { need }) }));
PAGES["limits/rule"] = () => !setup ? PAGES.limits() : strategyPage("f", ({ rule, spot }, need) => {
  if (live() || stuck()) {
    return { loose: true, foot: h`${note(`${live() ? "Live keeps" : day?.approval ? "Approved:" : "Saved:"} ${wholeRule()}.`)}${live() && link("limits/rule?change", "Change limits", "outlined")}` };
  }
  const { step, foot } = stepOf("rule", need), same = rule?.mine && `${rule.now}` === `${rule.stands}`, wrong = mistakes().rule;
  const lines = wrong ? [sentence(wrong)] : [...spot?.cost || [], ...setup.ready && !same ? ["Needs your approval."] : []];
  return { step, foot: h`${lines.length ? note(lines.join(" ").replace(/ (?=[AP]M\b)/g, "\xa0")) : h`<div class="note">\xa0</div>`}${foot}` };  // Its line is always there, so that the button never moves or changes under a finger.
});

/** Every moment of the day in words: the same as the picture, for reading. */
const momentsSheet = mode => () => {
  const { day, spot } = drawn(mode);
  if (!spot || !day) return { title: "Moments", body: LOADING };
  const rows = [...spot.marks.map((mark, i) => ({ mark, small: !pale(spot, i) ? mark.why : mark.buys ? "Limits may stop this" : "Only if it was bought" })), ...spot.others.map(mark => ({ mark, small: mark.why }))].sort((a, b) => a.mark.at - b.mark.at);
  return { title: [day.name, (spot.marks.length || !spot.night) && buysOf(spot), spot.night].filter(Boolean).join(", "), body: h`${rows.map(({ mark, small }) => row({ title: h`${sign(mark)}${did(mark, spot.real)}`, small, value: hour(day, mark.at) }))}
    <p class="small apart">${spot.real ? "From GRANDE's own records." : "The rule alone, from the prices of this day. Each day starts with nothing held."}</p>` };
};
const pastSheet = mode => () => {
  const { spot } = drawn(mode);
  return { title: "Past ten years", body: spot ? h`${facts(spot.past.facts)}${spot.past.words.map(line => h`<p class="small apart">${line}</p>`)}` : LOADING };
};
/** What a slider sets, in Python's words. */
const settingSheet = mode => key => {
  const rule = chosen(mode), slider = rule?.sliders.find(slider => slider.key === key);
  return !slider ? { title: "Setting", body: LOADING } : { title: slider.label, body: h`<p>${sentence(settingOf(rule, key).help)}</p>${facts([["Preset", measured(slider, slider.preset)], ["Range", fromTo(slider)]])}` };
};
Object.assign(SHEETS, { "limits/setting": settingSheet("f"), "practice/setting": settingSheet("paper"), "limits/moments": momentsSheet("f"), "practice/moments": momentsSheet("paper"), "limits/past": pastSheet("f"), "practice/past": pastSheet("paper") });

/** What a screen reader hears of the picture, when a change has rested for half a second. */
function speak(words) {
  if (look.words === words) return;
  look.words = words;
  clearTimeout(speak.later);
  speak.later = setTimeout(() => { look.spoken = words; draw(); }, 500);
}

/** Where the foot stands inside the page: beside the cards, or on a phone on its side below the sliders. As in style.css. */
const roomy = () => innerWidth >= 1000 || innerWidth >= 700 && innerHeight < 480;
/** The page is drawn before the picture, because it decides its size. The picture gets the height that the rest leaves, so that the button is seen
    without scrolling where the window allows it, and never less than it needs. */
function paintStrategy({ rule, day, spot, error, at }) {
  const box = $("plot"), view = $("view");
  if (look.picked !== rule?.name) find(".pick :checked")?.closest(".pick").scrollIntoView({ block: "nearest", inline: "nearest" });
  look.picked = rule?.name;
  if (!box) return;
  const em = Math.min(1.7, parseFloat(getComputedStyle(root).fontSize) / 16), low = screenHeight() < 700, size = `${innerWidth} ${screenHeight()} ${rule.name} ${em} ${!!spot}`;
  if (look.fitted !== size && (spot || error || !look.fitted) && !keyboard()) {  // Not while Python computes, so that nothing jumps twice.
    look.fitted = size;
    const pane = find(".try"), section = find("#page>section"), was = view.scrollTop;
    root.style.setProperty("--tall", "1px");
    section.style.cssText = "display:block;align-self:flex-start";  // Else it fills the window by itself.
    const used = roomy() ? pane.offsetTop + pane.offsetHeight + 16 : section.offsetHeight;
    section.style.cssText = "";
    root.style.setProperty("--tall", `${Math.max(Math.ceil(least(curvesOf(spot, low), em)), Math.min(innerWidth >= 700 ? innerHeight * .4 : 300, view.clientHeight - used + 1))}px`);
    view.scrollTop = was;
  }
  const foot = find("#page .foot"), stuck = [find(".look"), box].find(node => getComputedStyle(node).position === "sticky");
  root.style.setProperty("--stuck", `${stuck ? stuck.offsetHeight : 0}px`);
  root.style.setProperty("--foot", `${getComputedStyle(foot).position === "sticky" ? foot.offsetHeight : 0}px`);
  if (spot && day && !error) look.drawn = [day, spot, at];
  const seen = error ? day && [day, { marks: [], lines: [], real: true }, 0] : look.drawn;
  if (!box.firstChild) box.drawn = "";  // Drawing the page has emptied it, and the same picture must then be drawn again.
  if (box.clientWidth) put(box, seen && plot(...seen, { width: box.clientWidth, height: box.clientHeight, em, low }));
}

/** The setting of a slider, where it stands, and how to put it somewhere else. */
function sliderOf(key) {
  const { mode } = look, rule = chosen(mode), i = rule.sliders.findIndex(slider => slider.key === key), id = `exact-${key}`;
  return { ...rule.sliders[i], id, value: rule.now[i], write(value) {
    if (saving()) return draw();
    delete typed[id];
    if (fault?.id === id) fault = undefined;
    if (value !== rule.now[i]) {
      const { spot, at } = stage(mode);
      if (spot) look.before = { ...spot, at };
      form[`${trying(mode)}-now-${rule.name}`] = rule.now.map((old, n) => n === i ? value : old);
    }
    soon();
  } };
}
Object.assign(DO, {
  strategy(name) { form[`${trying(look.mode)}-rule`] = name; Object.assign(look, { at: undefined, before: undefined }); fault = undefined; untype(); draw(); },
  day(id) { Object.assign(look, { day: id, at: undefined, before: undefined }); draw(); },
  mark(by) { look.at = stage(look.mode).at + Number(by); draw(); },
  reset(key) { const { preset, write } = sliderOf(key); write(preset); $(`slide-${key}`).focus({ preventScroll: true }); },
});

// Fingers and mouse on a slider.
addEventListener("pointerdown", event => {
  const box = event.target.closest(".glide");
  if (!box || !event.isPrimary || event.button) return;
  const { stops, value } = sliderOf(box.dataset.slide), knob = event.target.closest(".knob");
  drag = { key: box.dataset.slide, stops, value, knob, x: event.clientX, y: event.clientY, at: place(stops, value), left: box.getBoundingClientRect().left + 14, wide: box.clientWidth - 28 };
  if (knob) knob.setPointerCapture(event.pointerId);
});
addEventListener("pointermove", event => {
  if (!drag?.knob || !event.isPrimary || !(drag.moved = drag.moved || Math.abs(event.clientX - drag.x) > 3)) return;
  sliderOf(drag.key).write(near(drag.stops, drag.at + (event.clientX - drag.x) / drag.wide * (drag.stops.length - 1)));
});
addEventListener("pointerup", event => {
  if (!drag || !event.isPrimary) return;
  const { key, stops, knob, x, y, left, wide } = drag;
  drag = undefined;
  if (!knob && Math.abs(event.clientX - x) + Math.abs(event.clientY - y) < 8) sliderOf(key).write(near(stops, (event.clientX - left) / wide * (stops.length - 1)));
  $(`slide-${key}`).focus({ preventScroll: true });
});
addEventListener("pointercancel", () => { const was = drag; drag = undefined; if (was?.moved) sliderOf(was.key).write(was.value); });  // The browser scrolls the page with this finger.
addEventListener("input", ({ target: { type, id, value } }) => {
  if (type !== "range") return;
  const { stops, value: now, write } = sliderOf(id.slice(6));
  write(stepped(stops, now, Number(value)));
});
/** The value a text means: one the slider can take, or the one it has, which may be a saved one from outside the steps. */
const meant = (slider, text) => typedValue(slider, text) ?? (text.trim() && Number(text.replace(",", ".")) === slider.value ? slider.value : undefined);
/** What is typed counts when it is complete. Anything wrong stays in the field and counts for nothing: the last value holds. */
addEventListener("change", ({ target: { id, value: text } }) => {
  if (!id.startsWith("exact-")) return;
  const slider = sliderOf(id.slice(6)), next = meant(slider, text);
  if (next !== undefined) slider.write(next); else [typed[id], fault] = [text, { id, text: fromTo(slider) }];
  draw();
});

// A finger on the picture explains the nearest moment: at once when it moves sideways, else when it is lifted, because it may only scroll the page.
function seek({ clientX }) {
  const { day, spot } = stage(look.mode), box = $("plot").getBoundingClientRect();
  if (!day || !spot?.marks.length) return;
  const far = ({ at }) => Math.abs(at - (clientX - box.left) / box.width * day.seconds);
  look.at = spot.marks.reduce((best, mark, i, marks) => far(mark) < far(marks[best]) ? i : best, 0);
  soon();
}
addEventListener("pointerdown", event => { if (event.isPrimary && !event.button && event.target.closest("#plot")) finger = { x: event.clientX, y: event.clientY, at: look.at }; });
addEventListener("pointermove", event => { if (finger && event.isPrimary && (finger.moved = finger.moved || Math.abs(event.clientX - finger.x) > 8)) seek(event); });
addEventListener("pointerup", event => {
  if (finger && event.isPrimary && (finger.moved || Math.abs(event.clientY - finger.y) < 8)) seek(event);
  finger = undefined;
});
addEventListener("pointercancel", () => { if (finger?.moved) { look.at = finger.at; soon(); } finger = undefined; });
