// ---------- The scene: the market day as a picture ----------
// Real money is light: the sky fills the screen. Play money is a print: ink on paper with a margin.
const Scene = (() => {
  const MOST_PIXELS = 5.2e6;  // Of one canvas, so that a phone is not asked for more than it can fill.
  const STEP = .02;  // When the light has moved this far, the still picture is drawn anew.
  const RISE = -.06, SET = 1.06;  // Here the way of the light meets the horizon.
  let g, p;  // The pen and the plan of the picture that is being drawn.

  const clamp = (v, low = 0, high = 1) => Math.min(high, Math.max(low, v));
  const smooth = (from, to, v) => (v = clamp((v - from) / (to - from))) * v * (3 - 2 * v);
  const parts = count => Array.from({ length: count + 1 }, (_, i) => i / count);
  /** Between which two of the limits a value lies, and how far. */
  const between = (limits, v) => {
    const i = clamp(limits.filter(limit => limit <= v).length - 1, 0, limits.length - 2);
    return [i, clamp((v - limits[i]) / (limits[i + 1] - limits[i]))];
  };

  // ---------- Colours ----------
  const rgb = hex => [0, 2, 4].map(i => parseInt(hex.slice(i, i + 2), 16));
  const ink = (hex, a = 1) => `rgba(${rgb(hex)},${a})`;
  const times = (matrix, v) => matrix.map(row => row[0] * v[0] + row[1] * v[1] + row[2] * v[2]);
  const EYE = [[.4122214708, .5363325363, .0514459929], [.2119034982, .6806995451, .1073969566], [.0883024619, .2817188376, .6299787005]];
  const SCREEN = [[4.0767416621, -3.3077115913, .2309699292], [-1.2684380046, 2.6097574011, -.3413193965], [-.0041960863, -.7034186147, 1.707614701]];
  const cones = hex => times(EYE, rgb(hex).map(v => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)).map(Math.cbrt);

  /** Mixed as in OKLab: no gradient turns grey in the middle. */
  function mix(one, two, part) {
    const a = cones(one), b = cones(two);
    return times(SCREEN, a.map((v, i) => (v + (b[i] - v) * part) ** 3))
      .map(v => Math.round(255 * clamp(v <= .0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - .055)).toString(16).padStart(2, "0")).join("");
  }

  // A sky is seven colours from the zenith to the horizon.
  const HEIGHTS = [0, .28, .48, .66, .80, .92, 1];
  const sky = text => text.split(" ");
  const DEEP = sky("040817 081027 0c1836 122346 1a3055 243d62 2c4869"), DAWN = sky("0b1433 16254d 2b3f6d 5b6488 a58a95 dfaa93 f4cfa0");
  const DUSK = sky("0c1638 182b58 354a76 6f6a83 b77e78 e3a072 f5c98a"), NIGHT = sky("040817 071028 0c1b3b 152d55 26496f 456f92 7299b0");
  const DAY = [[-.30, DEEP], [-.03, DAWN], [.12, sky("0d2f6b 1a4d92 3f7ab3 86adc6 c5cfc9 eed9b6 f8e0b0")],
    [.50, sky("08286a 0f3f90 2262ae 4f93c8 92c0d9 cbe0e0 eef0dc")], [.70, sky("0a2862 143f87 2f69a6 6a9abd b1c0c0 e5cfae f5dba8")], [1, DUSK], [1.25, NIGHT]];
  // Nothing runs: the day goes on without GRANDE, so its sky stays dark.
  const IDLE = [[-.30, DEEP], [-.03, DAWN], [.10, NIGHT], [.90, NIGHT], [1, DUSK], [1.25, NIGHT]];
  const PRINT = [[0, sky("10366a 1b4c7e 3f7698 8fb3b8 cfd3c4 ecd3b4 f1e2cb")], [.40, sky("0e3a73 17508a 4687ac 79adbf 9fc3c8 d3dccf eee9d8")],
    [.78, sky("12346a 1c4a7c 3f7094 8aa9ae d5c3aa ecb893 f2d3b3")], [1, sky("141f47 24386a 4a5a80 8c7c8a cf8f7c eba67e f3cda2")]];
  const GOLDEN = sky("0d2458 1c3a78 4d6d9c a99f9e eabf8f f8d79c fbe4b2"), HAZE = sky("262f3b 3b444f 5c6167 86827d a89c8c bfae97 c9b89f"), FOG = sky("141b26 212b38 354250 52616f 74838f 95a2ab a9b4bb");
  const ECLIPSE = sky("04060b 070a12 0c131e 172432 2f4555 83979d f4dbb0");  // Dark at every hour, with a day all around behind the land.
  // The corona in radii of the disc: how far it is turned, its reach along and across, how far it is moved along, and its strength.
  const CORONA = [[0, 7, 7, 0, .15], [-34, 5.4, 1.5, 1, .4], [-11, 4.5, 1.2, .85, .3], [-58, 4.2, 1.2, .8, .29], [24, 4, 1.15, -.75, .27],
    [-20, 4.6, 1.2, -.95, .26], [-50, 4, 1.15, -.75, .24], [-30, 1.9, 1.9, .1, .75]];
  const PAPER = "f0f1ee", DYED = "1c2437", INK = "15264a", WHITE = "ffffff", GOLD = "ffe9bf", SHADOW = "060f24";

  function skyNow() {
    if (p.light === "gone") return ECLIPSE;
    const skies = p.print ? PRINT : p.light === "none" ? IDLE : DAY, at = p.at ?? 9, [i, part] = between(skies.map(([start]) => start), at);
    const [cover, strength] = p.light === "unknown" ? [FOG, .94] : p.light === "veiled" ? [HAZE, .9] : p.light === "warm" ? [GOLDEN, .7 * smooth(RISE, 0, at) * smooth(1.2, 1, at)] : [HAZE, 0];
    return skies[i][1].map((colour, k) => {
      const now = mix(colour, skies[i + 1][1][k], smooth(0, 1, part));
      return p.print ? now : mix(now, cover[k], strength * (cover === GOLDEN ? .5 + HEIGHTS[k] / 2 : 1));
    });
  }

  /** The gradient of a sky between two heights of the picture. Down to the end of the words it stays deep. */
  function heaven(colours, y0, y1) {
    const deep = Math.max(1, Math.log(.43) / Math.log(clamp((p.top - y0) / (y1 - y0), .01, .8)));
    return fade(y0, y1, ...parts(32).map(u => {
      const [i, part] = between(HEIGHTS, u ** deep);
      return ink(mix(colours[i], colours[i + 1], (part + smooth(0, 1, part)) / 2));
    }));
  }

  // ---------- Tools ----------
  /** The same numbers for the same seed, so that the scenery never changes. */
  const dice = seed => () => {
    seed = seed + 0x6D2B79F5 | 0;
    let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };

  /** A line of hills from the left to the right edge of the picture. */
  function hills(seed, halvings, swing, y) {
    const random = dice(seed);
    let line = [0, 0];
    for (; halvings; halvings--, swing /= 2) line = line.flatMap((v, i) => i ? [(line[i - 1] + v) / 2 + (random() - .5) * swing, v] : [v]);
    return line.map((v, i) => [p.frame.x + p.frame.w * i / (line.length - 1), y + v]);
  }

  /** The pen of a new sheet. */
  function sheet(width, height) {
    const canvas = document.createElement("canvas");
    [canvas.width, canvas.height] = [width, height].map(v => Math.max(1, Math.round(v)));
    return canvas.getContext("2d");
  }

  function line(points) {
    g.beginPath();
    for (const [x, y] of points) g.lineTo(x, y);
  }

  function fill(style, points, foot) {
    line(foot ? [...points, [points.at(-1)[0], foot], [points[0][0], foot]] : points);
    g.fillStyle = style;
    g.fill();
  }

  function box(style, x, y, w, h) {
    g.fillStyle = style;
    g.fillRect(x, y, w, h);
  }

  function stroke(style, width, dash = []) {
    Object.assign(g, { strokeStyle: style, lineWidth: width, lineJoin: "round" });
    g.setLineDash(dash);
    g.stroke();
  }

  /** A stop is a colour or [colour, its place]; colours alone stand in equal steps. */
  function shades(gradient, stops) {
    stops.forEach((stop, i) => Array.isArray(stop) ? gradient.addColorStop(clamp(stop[1]), stop[0]) : gradient.addColorStop(i / (stops.length - 1), stop));
    return gradient;
  }

  const fade = (y0, y1, ...stops) => shades(g.createLinearGradient(0, y0, 0, y1), stops);
  const sideways = (x0, x1, ...stops) => shades(g.createLinearGradient(x0, 0, x1, 0), stops);

  /** One colour that thins out from the middle in equal steps. */
  const glow = ([x, y], radius, colour, ...strengths) =>
    box(shades(g.createRadialGradient(x, y, 0, x, y, radius), strengths.map(a => ink(colour, a))), x - radius, y - radius, 2 * radius, 2 * radius);

  function circle([x, y], radius, from = 0, to = 7) {
    g.beginPath();
    g.arc(x, y, radius, from, to);
  }

  function dot(place, radius, colour, a) {
    circle(place, radius);
    g.fillStyle = ink(colour, a);
    g.fill();
  }

  // Light and dark specks: without them the long gradients show steps. Drawn out they are the streaks of a wooden block.
  let specks, streaks;
  function prepare() {
    const random = dice(7), image = new ImageData(256, 256);
    for (let i = 0; i < image.data.length; i += 4) {
      const v = random() + random() + random() - 1.5;
      image.data.set(v > 0 ? [255, 255, 255, v * 12] : [0, 0, 0, v * -8], i);
    }
    specks = sheet(256, 256);
    specks.putImageData(image, 0, 0);
    streaks = sheet(64, 1024);
    for (let i = 0; i < 8; i++) streaks.drawImage(specks.canvas, i * 30, 0, 6, 256, 0, i < 4 ? i * 256 : 0, 64, i < 4 ? 256 : 1024);
  }

  function grain() {
    g.save();
    g.resetTransform();
    if (p.light === "gone") g.globalAlpha = .5;  // It is loud on black.
    box(g.createPattern(specks.canvas, "repeat"), 0, 0, g.canvas.width, g.canvas.height);
    g.restore();
  }

  // ---------- Where everything stands ----------
  function plan(view, width, height) {
    const { kind, wide, light, top = height * .28, land = height * .775 } = view, print = kind === "print", lake = kind === "lake";
    const edge = print ? clamp(Math.min(width, height) * .046, 10, 36) : 0, head = print ? view.head ?? clamp(height * .078, 40, 68) : 0;
    const frame = { x: edge, y: head, w: width - 2 * edge, h: (print ? land : height) - head }, space = land - top;
    const unit = clamp(Math.min(frame.w / (wide ? 900 : 390), space / (wide ? 460 : 418)), .3, 2.6);
    const depth = lake ? space * .56 : wide ? space * .28 : print ? 62 * unit : 0, shore = land - depth;
    const horizon = shore - (lake ? 0 : kind === "note" ? 82 : wide ? 44 : 68) * unit, rise = clamp(horizon - top - (light === "warm" ? 72 : 46) * unit, 12, frame.w * .55);
    const middle = frame.x + frame.w / 2, reach = frame.w * .487, inset = frame.w * (print ? .085 : .065), left = frame.x + inset, right = middle * 2 - left;
    // The light of a print and a veiled light are always there; every other light rises and sets.
    const at = print ? clamp(view.at ?? 0) : light === "veiled" ? clamp(view.at ?? .5) : view.at, across = at => left + (right - left) * at;
    const spot = (at, wider = 1) => [across(at), horizon - rise * wider * Math.sqrt(Math.max(0, 1 - ((across(at) - middle) / reach / wider) ** 2))];
    const lit = print || at != null && light !== "none" && at > RISE && at < SET ? spot(at) : null;
    // Nobody watches, or nobody knows: the light stands where GRANDE was seen last, in the middle when no check of today is known.
    const checks = view.at == null ? [] : (view.seen ?? []).map(([, end]) => end);
    const last = !/gone|unknown/.test(light) ? null : checks.length ? clamp(Math.min(view.at, Math.max(...checks)), .03, .97) : .5;
    const size = print ? 23 * unit : light === "warm" ? 38 * unit : light === "veiled" ? 30 * unit : 12;
    const crest = frame.x + frame.w * (wide ? .64 : .78);
    const day = { held: [], seen: [[0, 1]], curve: [], ...view, timed: view.at != null, hazy: !print && /veiled|unknown/.test(light), width, height, top, land, print, frame, unit, depth, shore, horizon, rise, middle, reach,
      left, right, at, across, spot, crest, lit: last == null ? lit : null, last, size };
    return { ...day, ...slope(day) };
  }

  /** The points of the curve as [x, y, time]. One scale for all of them, and a quiet day stays low. */
  function slope({ curve, start, at, print, wide, horizon, rise, unit, across, spot, size, crest }) {
    // Four minutes more are allowed: the light may still be gliding to a new price.
    const later = at == null ? -1 : curve.findIndex(([when]) => when > at + .01);
    if (later >= 0) {
      const [[t0, v0], [t1, v1]] = [curve[Math.max(later - 1, 0)], curve[later]];
      curve = later ? [...curve.slice(0, later), [at, v0 + (v1 - v0) * (at - t0) / (t1 - t0)]] : [];
    }
    const values = [...curve.map(([, value]) => value), start].filter(value => value != null), low = Math.min(...values), high = Math.max(...values);
    const span = Math.max(high - low, Math.abs(high) * (print ? .002 : .006), 1e-9), above = value => value - low + (span - high + low) / 4;
    const from = curve[0]?.[0] ?? 0, to = curve.at(-1)?.[0] ?? 1, floor = horizon - rise * .1;
    // Early in the day the mountain is still small, or it would be a needle; and the ground under the light must not hide it.
    let scale = Math.min(rise * (wide ? .36 : .46), (across(to) - across(from)) * .55 + 14 * unit) / span;
    for (const [when, value] of curve) if (across(to) - across(when) < size) scale = Math.min(scale, Math.max(4, floor - spot(to)[1] - size * .35) / above(value));
    // The far mountain is the landmark: it grows with the near one, which stays below its snow.
    const least = 62 * unit, room = (when, size) => size * .8 + Math.max(0, Math.abs(across(when) - crest) - size * .7) * 1.5 - rise * .1;
    const far = clamp(Math.min(least * Math.max(1, ...curve.map(([when, value]) => above(value) * scale / room(when, least))), least * 1.5, rise * .42), least, 1e9);
    for (const [when, value] of curve) scale = Math.min(scale, Math.max(4, room(when, far)) / above(value));
    const y = value => floor - above(value) * scale;
    return { far, points: curve.map(([when, value]) => [across(when), y(value), when]), startY: start == null ? horizon : y(start) };
  }

  // ---------- The way of the light ----------
  function way(from, to, wider = 1) {
    const { middle, horizon, reach, rise, across } = p, angle = at => -Math.acos(clamp((across(at) - middle) / reach / wider, -1, 1));
    g.beginPath();
    if (to > from) g.ellipse(middle, horizon, reach * wider, rise * wider, 0, angle(from), angle(to));
  }

  /** What has happened between two moments: a line where checks ran, gold where something was held meanwhile. */
  function past(from, to) {
    const { print, light, hazy } = p, within = (spans, from, to) => spans.map(([a, b]) => [Math.max(a, from), Math.min(b, to)]).filter(([a, b]) => b > a), seen = within(p.seen, from, to);
    for (const [a, b] of seen) {
      way(a, b);
      stroke(print ? ink(PAPER, .85) : ink(WHITE, hazy ? .3 : .48), 1.2);
    }
    for (const [a, b] of seen.flatMap(ends => within(p.held, ...ends))) {
      way(a, b);
      for (const [width, strength] of [[5, .18], [1.8, .95]]) stroke(ink("ffe1b0", strength * (light === "warm" && b === to ? 1 : .5)), width);
    }
  }

  // ---------- The country ----------
  // The mark of GRANDE, in the coordinates of its drawing, is the snow on the far mountain.
  const SNOW_LEFT = "222 114 291 114 196 288 184 336 176 318 160 366 154 350 140 424 130 372 118 392 108 370 90 416 84 384 66 408 82 372";
  const SNOW_RIGHT = "291 114 392 302 429 372 446 408 424 384 418 398 404 362 396 410 384 366 374 376 364 338 352 352 340 316 326 304 265 196 235 217";
  const FOLD = "291 114 326 180 298 254 265 196 235 217";
  const ROCK = "219 114 293 114 331 184 372 262 433 372 452 416 498 482 572 563 688 652 860 740 -348 740 -176 652 -60 563 14 482 60 416 79 372 140 262 181 184";
  const FLANK = "256 196 293 114 331 184 433 372 498 482 572 563 688 652 860 740 330 740 300 593 322 497 286 409 304 330 272 280 284 240";

  function peak(x, size, { rock, mist, left, right, shade, snow = 1 }) {
    const scale = size / 258, summit = p.horizon - size * 2, foot = summit + 626 * scale;
    if (summit < p.top - 8) return;  // Never behind the words.
    const shape = (text, style) => fill(style, text.match(/\S+ \S+/g).map(pair => pair.split(" ")).map(([a, b]) => [x + (a - 256) * scale * 1.5, summit + (b - 114) * scale]));
    const white = colour => fade(summit, summit + 316 * scale, ink(colour, snow), ink(colour, snow * .95), ink(colour, snow * .3));
    shape(ROCK, fade(summit, foot, ink(rock), [ink(mix(rock, mist, .22)), .35], ink(mix(rock, mist, .86), .96)));
    shape(FLANK, fade(summit, foot, ink(shade, .55), [ink(shade, .1), .75], ink(shade, 0)));
    shape(SNOW_RIGHT, white(right));
    shape(FOLD, sideways(x + 9 * scale, x + 75 * scale, ink(shade, .85 * snow), ink(shade, 0)));
    shape(SNOW_LEFT, white(left));
  }

  /** Every real summit throws its flank away from the light into the shade. */
  function flanks(points, colour, strength) {
    const random = dice(3), least = 7 * p.unit, taken = new Set();
    const found = points.map(([x, y], i) => {
      const way = p.lit && x < p.lit[0] ? -1 : 1, flank = [i];
      let deepest = y;
      if (points[i - 1]?.[1] > y && points[i + 1]?.[1] >= y) {
        for (let j = i + way; points[j] && points[j][1] > Math.max(y, deepest - least / 3); j += way) deepest = Math.max(deepest, points[flank[flank.push(j) - 1]][1]);
      }
      return { x, y, way, flank, drop: deepest - y };
    }).filter(({ drop }) => drop > least).sort((a, b) => b.drop - a.drop);
    for (const { x, y, way, flank, drop } of found) {
      if (flank.some(i => taken.has(i))) continue;
      flank.forEach(i => taken.add(i));
      const length = drop * 1.3 + least, [endX, endY] = points[flank.at(-1)];
      fill(fade(y, y + length, ink(colour, strength), ink(colour, p.print ? strength / 4 : 0)), [...flank.map(i => points[i]), [endX, endY + length * .3],
        ...[1, .83, .67, .5, .33, .17].map((u, k) => [x - way * length * .1 * u + (k ? (k % 2 ? 1 : -1) * length * .055 * (.6 + random()) : 0), y + length * u])]);
    }
  }

  /** The near mountain: exactly the given points, and mist where nothing is known. */
  function ridge(look) {
    const { frame: { x, w }, unit, at, points, lit, print, light } = p, foot = p.shore + 6 * unit, pen = g, scale = g.getTransform().a, pieces = [];
    // Two prices without a check between them stand on two mountains.
    points.forEach((point, i) => {
      const from = points[i - 1]?.[2], to = point[2], half = (from + to) / 2;
      if (!i || to - from > .0185 && !p.seen.some(([a, b]) => a <= half && b >= half)) pieces.push([]);
      pieces.at(-1).push(point);
    });
    const summit = Math.min(...points.map(([, y]) => y)), roof = Math.floor((summit - 6) * scale), sink = print ? 0 : 12 * unit;
    // Between them the range goes on as mist, in a saddle without an edge, for nobody knows its height. A long gap is a deep one.
    const deep = (a, b) => Math.min(1, Math.abs(b[0] - a[0]) / unit / 110);
    const sag = (a, b, t) => { const y = a[1] + (b[1] - a[1]) * t; return [a[0] + (b[0] - a[0]) * t, y + (p.horizon - 14 * unit - y) * .42 * deep(a, b) * Math.sin(Math.PI * t)]; };
    pieces.slice(1).forEach(([b], i) => {
      const a = pieces[i].at(-1), near = piece => piece.filter(([x]) => x > a[0] - 60 * unit && x < b[0] + 60 * unit);
      for (const k of parts(17)) fill(ink(mix(look.ridge[1], look.near[0], .3 + deep(a, b) / 2), .04 + .34 * k), [...near(pieces[i]), ...parts(24).map(t => sag(a, b, t)), ...near(pieces[i + 1])].map(([x, y]) => [x, y + 34 * unit * deep(a, b) * k]), foot);
    });
    for (const [i, piece] of pieces.entries()) {
      const first = piece[0], last = piece.at(-1), early = first === points[0] && first[2] < .035, over = last === points.at(-1) && (at == null || at >= 1 && last[2] > .965);
      const before = pieces[i - 1]?.at(-1), after = pieces[i + 1]?.[0], falls = (end, other) => other ? Math.abs(other[0] - end[0]) / 2 : (foot - end[1]) * .8;
      const from = Math.floor((early ? 0 : first[0] - falls(first, before)) * scale), to = over ? p.width : last[0] + falls(last, after);
      const falling = (end, way, other) => parts(12).slice(1).map(t => other ? sag(end, other, t / 2) : [end[0] + way * falls(end) * t, end[1] + (foot - end[1]) * t ** .85 + Math.sin(t * 28) * 1.6 * (1 - t)]);
      g = sheet(to * scale - from, (foot + 8 * unit) * scale - roof);
      g.setTransform(scale, 0, 0, scale, -from, -roof);
      fill(fade(summit, foot, ink(look.ridge[0]), [ink(look.ridge[1]), .42], ink(look.ridge[2])), [
        ...early ? [[x - 4, first[1] + sink], [(x + first[0]) / 2, first[1] + sink / 3]] : falling(first, -1, before).reverse(),
        ...piece, ...over ? [[x + w + 4, last[1] + 3 * unit]] : falling(last, 1, after)], foot + 9 * unit);
      g.globalCompositeOperation = "source-atop";
      flanks(piece, look.flank, look.shade);
      if (lit && light === "warm") glow([lit[0], lit[1] + 30 * unit], 300 * unit, "ffb870", .3, .15, .08, .03, 0);
      g.globalCompositeOperation = "source-over";
      line(print && early ? [[x - 4, first[1]], ...piece] : piece);
      stroke(look.rim, print ? 1.5 : 1.2);
      for (const [buy, sale] of print ? [] : p.held) {
        line(piece.filter(([, , when]) => when >= buy && when <= sale));
        stroke(ink("ffe8ba", light === "warm" ? 1 : .6), 1.6);
      }
      g.globalCompositeOperation = "destination-out";
      for (const [end, way, other] of [...over ? [] : [[last, 1, after]], ...early ? [] : [[first, -1, before]]]) {
        const start = end[0] - (other ? way * Math.min(56 * unit, (last[0] - first[0]) * .35) : 0);
        box(sideways(start, end[0] + way * (other ? falls(end, other) : Math.max(falls(end) * .88, 28 * unit)), ...[0, .05, .32, .78, 1].map(a => ink(INK, a))), start, 0, way * p.width, p.height);
      }
      pen.save();
      pen.resetTransform();
      pen.drawImage(g.canvas, from, roof);
      pen.restore();
    }
    g = pen;
  }

  /** The colours of the land: the farther away, the more of the mist is in them. */
  function lookNow() {
    const { print, light, hazy } = p, sky = skyNow(), haze = hazy ? .9 : 0, warm = light === "warm" && !print;
    const gone = light === "gone" && !print, base = gone ? "05080e" : print ? "173a60" : haze ? "2b3440" : warm ? "1a2244" : "0d2140", deep = print ? 0 : warm ? .06 : haze ? .22 : .1;
    const mist = print ? mix(PAPER, sky[5], .45) : mix(sky[gone ? 3 : 6], sky[4], .35), far = part => mix(base, mist, part);
    return {
      far: [far(.56), far(.86)], ridge: [far(deep), far(deep + .15), far(deep + .42)], near: [far(.4 + haze * .2), far(.85)],
      flank: print ? INK : mix(far(deep), "040a1a", .55), shade: print ? .62 : haze ? .3 : .5, rim: print ? ink(INK) : ink(WHITE, gone ? .3 : haze ? .18 : .5),
      mist: [ink(mist, 0), [ink(mist, print ? .9 : .62 + haze * .25), .8], ink(mist, print ? .95 : .7 + haze * .2)],
      peak: { rock: far(.36 + haze * .3), mist, left: gone ? mix("dcfbfa", sky[2], .42) : mix("dcfbfa", sky[6], print ? .1 : .18 + haze / 2), right: gone ? mix("8fe0cb", sky[2], .58) : mix("8fe0cb", sky[6], print ? .08 : .25 + haze / 2), shade: far(.2 + haze * .35), snow: 1 - haze * .7 },
      water: gone ? [sky[4], sky[3], sky[2], sky[0]] : [mix(mist, sky[3], .3), mix(sky[2], base, .1), mix(sky[1], base, .35), mix(sky[0], base, .4)], shine: print ? PAPER : warm ? "ffe6b4" : "f2f8ff",
    };
  }

  /** From the far mountain to the water; the curve stands in the middle. */
  function country() {
    const look = lookNow(), { frame: { x, w }, unit, horizon, shore, print, depth } = p, foot = shore + 24 * unit;
    const ground = (points, y0, y1, colours, edge) => {
      fill(fade(y0, y1, ...colours.map(colour => ink(colour))), points, foot);
      line(points);
      if (print) stroke(ink(INK, edge), .9);
    };
    peak(p.crest, p.far, look.peak);
    ground(hills(15, 6, 60 * unit, horizon - 16 * unit), horizon - 60 * unit, horizon + 60 * unit, look.far, .28);
    ridge(look);
    ground(hills(55, 7, 42 * unit, horizon + (shore - horizon) * .48), horizon, shore, look.near, .4);
    box(fade(horizon + 6 * unit, shore + 14 * unit, ...look.mist), x, horizon, w, foot - horizon);
    if (depth) water(look);
  }

  /** What stands above still water stands in it again. */
  function water(look) {
    const { frame: { x, w }, shore, depth, unit, lit, size } = p, scale = g.getTransform().a, edge = Math.round(shore * scale), random = dice(8);
    const above = sheet(g.canvas.width, Math.min(edge, (depth / .72 + 20) * scale)), tall = above.canvas.height - 12 * unit * scale;
    above.drawImage(g.canvas, 0, above.canvas.height - edge);
    box(fade(shore, shore + depth, ...look.water.map((colour, i) => [ink(colour), [0, .18, .55, 1][i]])), x, shore, w, depth + 24 * unit);
    g.save();
    g.resetTransform();
    // Strips of two whole pixels, so that no seam shows between them.
    for (let y = 0; y < depth * scale && y / .72 < tall - 2; y += 2) {
      const down = y / scale, sway = Math.sin(down * .3 + Math.sin(down * .05) * 2) * (.3 + down * .02);
      g.globalAlpha = .7 * (1 - down / depth);
      g.drawImage(above.canvas, 0, Math.round(tall - y / .72), g.canvas.width, 2, (sway - 8) * scale, edge + y, g.canvas.width + 16 * scale, 2);
    }
    g.restore();
    for (let i = 0; lit && i < 16 && i * i / 2 + i * 3 < depth - 10; i++) {
      const half = size * (1.15 - i * .045) * (.55 + .6 * random());
      box(ink(look.shine, .7 * (1 - i / 17)), lit[0] - half + (random() - .5) * 10, shore + 6 + i * i / 2 + i * 3, half * 2, 1.2 + i * .09);
    }
    ripples(.35);
  }

  function ripples(edge) {
    const { frame: { x, w }, shore, depth, print } = p, random = dice(77);
    for (let i = 0; i < Math.min(150, w * depth / 1500); i++) {
      const u = random() ** .8, long = (16 + random() * 76) * (.4 + u);
      box(ink(random() < .75 ? "eaf4fb" : SHADOW, .06 + .1 * random()), x + random() * (w + long) - long, shore + 4 + u * (depth - 6), long, .7 + u * .6);
    }
    box(ink(print ? INK : "f0f8ff", edge), x, shore - .5, w, 1);
  }

  /** Fewer and smaller where the words stand. */
  function stars(strength, horizon = p.horizon, room = 1300) {
    const { width, top } = p, random = dice(21);
    for (let i = 0; i < width * horizon / room; i++) {
      const y = random() ** 1.25 * .9, quiet = y * horizon < top + 12;
      dot([random() * width, y * horizon], Math.min(.5 + random() ** 5 * 1.3, quiet ? .8 : 2), "eaf2ff", strength * (.35 + .65 * random()) * (1 - y * .75) * (quiet ? .7 : 1));
    }
  }

  // ---------- Real money: light ----------
  function liveBehind() {
    const { width, horizon, unit, light, lit, rise, hazy } = p, at = p.at ?? 9, sky = skyNow(), gone = light === "gone";
    box(heaven(sky, 0, horizon - (gone ? 24 * unit : 0)), 0, 0, width, horizon + 40 * unit);
    const dark = clamp(1.9 - rgb(sky[3]).reduce((sum, v) => sum + v) / 230);
    if (gone) stars(.85, .6 * horizon, 7600); else if (dark && !hazy) stars(dark);
    g.globalCompositeOperation = "screen";
    // The place where the light will rise, or has set.
    const red = at < .5 ? smooth(-.35, -.03, at) * smooth(.06, -.02, at) : smooth(.94, 1.02, at) * smooth(1.25, 1.04, at);
    if (red && !hazy && !gone) {
      g.save();
      g.translate(width * (at < .5 ? .1 : .9), horizon + 6);
      g.scale(1.5, 1);
      glow([0, 0], (120 + 200 * red) * unit, "ffa870", ...[.85, .46, .24, .11, .04, 0].map(a => a * red));
      g.restore();
    }
    if (lit && light === "warm") glow(lit, 300 * unit, "ffc480", .66, .4, .24, .14, .07, .03, .01, 0);
    if (lit && light === "point") glow(lit, 110 * unit, "d2eaff", .3, .1, .03, 0);
    g.globalCompositeOperation = "source-over";
    if (p.last != null) {
      if (p.timed && p.seen.length) past(RISE, p.last);  // Behind the disc there is no way.
      if (gone) eclipse(p.spot(p.last), (p.wide ? 36 : 40) * unit);
      else glow(p.spot(p.last), 120 * unit, "eef3f5", .66, .54, .34, .16, .05, 0);  // Somewhere there is a light, but no disc.
    } else if (p.timed) {
      const now = light === "none" ? RISE : at;
      way(Math.max(now, RISE), SET);
      stroke(ink(WHITE, .2), 1);
      past(RISE, now);
    }
    for (const [height, half, a] of hazy ? [[1.05, 34, .42], [.83, 22, .5], [.53, 44, .5]] : []) {
      const y = horizon - rise * height, h = half * unit;
      const bank = (light === "unknown" ? FOG : HAZE)[5];
      box(fade(y - h, y + h, ink(bank, 0), ink(bank, a), ink(bank, 0)), 0, y - h, width, 2 * h);
    }
  }

  /** The light is covered. Its corona shines around a dark disc, more on one side. */
  function eclipse([x, y], size) {
    g.save();
    g.translate(x, y);
    g.globalCompositeOperation = "screen";
    for (const [turn, along, across, shift, strength] of CORONA) {
      g.save();
      g.rotate(turn * Math.PI / 180);
      g.scale(1, across / along);
      glow([shift * size, 0], along * size, "d9e6f0", ...parts(12).map(t => strength * (1 - t) ** 2.4));
      g.restore();
    }
    g.globalCompositeOperation = "source-over";
    circle([.036 * size, -.024 * size], 1.14 * size);
    g.fillStyle = shades(g.createRadialGradient(.036 * size, -.024 * size, 0, .036 * size, -.024 * size, 1.14 * size),
      [[ink("fff6e4"), 0], [ink("fff6e4"), .872], [ink("ffefd2", .75), .9], [ink("ffe6c0", .24), .94], [ink("ffe2b8", 0), 1]]);
    g.fill();
    dot([0, 0], size, "04060b", 1);
    g.restore();
  }

  function liveFront() {
    const { land, height, unit, light, hazy, horizon, width } = p, sky = skyNow(), near = light === "gone" ? [sky[2], sky[1], sky[0]] : [hazy ? "2c3541" : "14294a", "0d1d38", "070f21"];
    country();
    // Nobody knows: a bank of fog covers half of what was read.
    if (light === "unknown") box(fade(horizon - 84 * unit, land, ...[0, .3, .72, .9, .94, .9, .8].map(a => ink(sky[5], a))), 0, horizon - 84 * unit, width, land - horizon + 84 * unit);
    fill(fade(land - 10, height, ink(near[0]), [ink(near[1]), .16], ink(near[2])), hills(9, 7, 30 * unit, land - 2), height);
  }

  function liveLight() {
    const { lit, unit, light } = p;
    if (light === "warm") {
      glow(lit, 73 * unit, "ffd898", 1, 1, 1, .95, .78, .5, .24, .07, 0);
      glow(lit, 58 * unit, "fffaea", 1, 1, .97, .8, .42, .12, 0);
    } else if (light === "veiled") {
      glow(lit, 73 * unit, "e6caa2", .42, .28, .16, .07, 0);
      glow(lit, 32 * unit, "f3dcb6", .92, .9, .88, .86, .82, .4, 0);
    } else {
      glow(lit, 42, "dcf0ff", .6, .26, .1, .03, 0);
      dot(lit, 3.6, WHITE);
    }
  }

  // ---------- Play money: a print ----------
  /** The edge of the block is never quite straight. */
  function plate(style, more = 0) {
    const { x, y, w, h } = p.frame, random = dice(31), near = v => v + (random() - .5) * .8;
    const x0 = x - more, y0 = y - more, x1 = x + w + more, y1 = y + h + more, corners = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]];
    fill(style, corners.slice(1).flatMap((to, i) => parts(50).map(u => corners[i].map((v, k) => near(v * (1 - u) + to[k] * u)))));
  }

  /** The marks of the wood. On dyed paper the inks are deeper, so that nothing glares in a dark room. */
  function pressed(from = 0) {
    const { x, y, w, h } = p.frame, { width, height } = streaks.canvas, area = [x, y + h * from, w, h * (1 - from)];
    g.globalCompositeOperation = "source-atop";
    g.drawImage(streaks.canvas, 0, height * from, width, height * (1 - from), ...area);
    if (p.dark) box(ink("090e24", .3), ...area);
  }

  function printBehind() {
    const { width, height, dark, shore, depth, horizon, frame: { x, y, w } } = p, random = dice(4);
    box(ink(dark ? DYED : PAPER), 0, 0, width, height);
    for (let i = 0; i < width * height / 3800; i++) {
      const turn = random() * 6.3, pale = random() < .5;
      circle([random() * width, random() * height], 8 + random() * 24, turn, turn + .6);
      stroke(dark ? ink("aabedc", pale ? .1 : .05) : pale ? ink(WHITE, .55) : ink("78828c", .1), .6);
    }
    plate(heaven(skyNow(), y, horizon));
    stroke(ink(INK, .5), .8);
    box(ink("122f58"), x - .4, shore, w + .8, depth + .4);
    way(RISE, SET);
    stroke(ink(PAPER, .6), 1, [1.5, 4]);
    past(0, p.at);
    pressed();
  }

  function printFront() {
    const { frame: { x, y, w, h }, startY, start, horizon, unit, rise, far } = p;
    country();
    line([[x, startY], [x + w, startY]]);
    if (start != null) stroke(ink(PAPER, .75), 1, [1.5, 4]);
    pressed(clamp((horizon - Math.max(2 * far + 6 * unit, rise * .7) - y) / h));
    g.globalCompositeOperation = "destination-in";
    plate(ink(INK), .6);  // Nothing of the sky shines through at the edge.
  }

  // ---------- What moves ----------
  /** A thread from the light down to the last point of the curve, and one soft ring when a check has run. */
  function thread() {
    const { points, lit, print, size, light, pulse } = p, end = points.at(-1), colour = print ? PAPER : light === "warm" ? "ffe8bc" : "f2f8ff";
    if (end) {
      const from = lit[1] + size + (print ? 5 : 0), to = end[1] - 5;
      line([[end[0], from], [end[0], to]]);
      if (Math.abs(lit[0] - end[0]) < 5 && to > from + 6) stroke(fade(from, to, ink(colour, print ? .8 : .15), ink(colour, .8)), 1);
      dot(end, print ? 3.2 : 2.6, colour);
    }
    const left = pulse == null || print ? 0 : 1 - clamp(pulse / 2.4);
    circle(lit, 6 + (1 - left ** 2) * 28);
    if (left) stroke(ink(WHITE, .6 * left ** 1.5), 1);
  }

  // ---------- The approval: the same day, engraved in lines like a banknote ----------
  function note() {
    const { width, height, horizon, unit, land, top, until } = p, low = Math.ceil(land + 60 * unit), at = p.at > 0 && p.at < 1 ? p.at : 0, pen = g;
    const words = clamp(top / horizon * .8), night = "070f21";
    // First a small picture in greys: its brightness becomes the thickness of the lines.
    g = sheet(width, low);
    box(fade(0, horizon, "#000", ["#080808", words], ["#3a3a3a", words * .6 + .4], "#a8a8a8"), 0, 0, width, low);
    glow(p.spot(at), 150 * unit, WHITE, .6, .38, .22, .1, .03, 0);
    box(fade(top - 8, top + 24, "#080808", "#0000"), 0, 0, width, top + 24);  // Dark behind the words.
    peak(width * .56, 62 * unit, { rock: "1c1c1c", mist: "6a6a6a", left: WHITE, right: "c4c4c4", shade: "111111" });
    fill(fade(horizon - 40 * unit, horizon + 70 * unit, "#262626", "#727272"), hills(12, 6, 64 * unit, horizon - 6 * unit), low);
    box(fade(horizon + 30 * unit, low, "#0000", "#000"), 0, horizon + 30 * unit, width, low);
    const { data } = g.getImageData(0, 0, width, low), columns = parts(Math.ceil(width / 3)).map(u => u * width);
    g = pen;
    box(fade(0, height, ink("081433"), [ink("123058"), horizon / height], ink(night)), 0, 0, width, height);
    for (let y0 = 0, i = 0; y0 < low + 8; y0 += 3.1, i++) {
      const above = [], below = [], u = y0 / horizon;
      for (const x of columns) {
        const y = y0 + Math.sin(x * .021 + i * .11) * 2.4 + Math.sin(x * .0075 - i * .05) * 5;
        const half = .05 + (data[(clamp(Math.round(y), 0, low - 1) * Math.round(width) + clamp(Math.round(x), 0, width - 1)) * 4] / 255) ** .9 * 1.22;
        above.push([x, y - half]);
        below.push([x, y + half]);
      }
      fill(ink(mix(mix("3f7fc4", "9fdcea", smooth(.2, .85, u)), "f6dcae", smooth(.72, 1.05, u) * .85)), [...above, ...below.reverse()]);
    }
    way(RISE, SET);
    stroke(ink(GOLD, .35), 1);
    // Gold until the end; one more arc for every later day; without an end they go on and grow faint.
    const days = until == null ? 5 : until <= 1 ? 0 : clamp(Math.round((until - 1) / 3.7), 1, 4), last = clamp(until ?? 1);
    way(at, days ? SET : last);
    stroke(ink(GOLD, .16), 7);
    stroke(ink(GOLD), 2);
    for (let day = 1; day <= days; day++) {
      way(RISE - .1, until != null && day === days ? last : SET + .1, 1 + day * .05);
      stroke(ink(GOLD, .75 - day * (until == null ? .14 : .08)), 1.2);
    }
    if (until != null) dot(p.spot(last, 1 + days * .05), 3.4, GOLD);
    box(fade(land - 40 * unit, low, ink(night, 0), ink(night)), 0, land - 40 * unit, width, height);
  }

  // ---------- The results: a lake at night. A gain stands above the water, a loss is only in it. ----------
  function lake() {
    const { width, height, shore, land, top, months = [] } = p;
    box(heaven(NIGHT, 0, shore), 0, 0, width, shore + 1);
    stars(1);
    fill(ink("2b5178"), hills(33, 6, 12, shore - 7).map(([x, y]) => [x, Math.min(y, shore - 2)]), shore);
    box(fade(shore, height, ink("6a92aa"), [ink("3f6b8e"), .05], [ink("1f456d"), .2], [ink("0f2547"), .48], ink("060d1e")), 0, shore, width, height);
    const values = [.5, -.5, ...months.flat().filter(value => value != null)], most = Math.max(...values), least = -Math.min(...values);
    const step = width * .9 / Math.max(months.length, 1), half = clamp(step * .47, 12, Math.min(width * .16, 90)), place = i => width * .05 + step * (i + .5);
    const scale = Math.min((shore - top - 24) / most, (land - shore - 20) / least, half * 7 / Math.max(most, least));
    months.forEach(([, qqq], i) => { if (qqq != null) berg(place(i) + half * .42, qqq * scale, half * .78, 90 + i, "5b8db8", "79b2df", .6); });
    months.forEach(([own], i) => berg(place(i) - half * .2, own * scale, half, 50 + i, "e9f3f6", "eef5f7", .86));
    ripples(.75);
  }

  function berg(x, height, half, seed, bright, sunk, strength) {
    const { shore } = p, random = dice(seed), up = height > 0, size = Math.abs(height), deep = up ? size * .7 : size, a = up ? .14 : strength;
    if (size < 1) return box(ink(sunk), x - half * .55, shore - .9, half * 1.1, 1.8);
    const side = way => parts(11).map(u => [way * half * (1 - u ** .9 + (u % 1 && random() - .5) * .055), u]);
    const left = side(-1), right = side(1).reverse(), crest = parts(11).map(u => [half * .13 * Math.sin(u * 17 + seed) * (1 - u), u]);
    const above = ([dx, u]) => [x + dx, shore - size * u];
    const below = ([dx, u]) => [x + dx + Math.sin(u * deep * .34 + Math.sin(u * deep * .06) * 2 + x) * (.4 + u * deep * .03) * (1 - u * .72) * Math.min(half / 26, 1), shore + deep * u];
    const face = (edge, place, foot, ...colours) => fill(fade(shore, foot, ...colours), [...edge, ...right].map(place));
    if (up) {
      face(left, above, shore - size, ink(mix(bright, "3f6b8e", .5)), ink(bright));
      stroke(ink(sunk, .85), 1);
      face(crest, above, shore - size, ink(SHADOW, .15), ink(SHADOW, .6));
    }
    face(left, below, shore + deep, ink(sunk, a), ink(sunk, a * .7));
    face(crest, below, shore + deep, ink(SHADOW, .34 * a), ink(SHADOW, .17 * a));
  }

  // ---------- Drawing ----------
  const stills = new WeakMap();

  /** Draw a view into a canvas that has its size from the style. Only what has changed is drawn. */
  function draw(canvas, view) {
    const width = canvas.clientWidth || canvas.width, height = canvas.clientHeight || canvas.height;
    const scale = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(MOST_PIXELS / (width * height))), size = [width, height].map(v => Math.round(v * scale));
    const now = plan(view, width, height), single = { note, lake }[view.kind], pace = single ? .0025 : STEP, step = view.at == null ? null : Math.floor(now.at / pace) * pace;
    const key = JSON.stringify([{ ...view, at: step, pulse: 0 }, size, now.points.at(-1)]), still = stills.get(canvas) || {}, fresh = still.key !== key;
    const layer = (pen, paint) => {
      g = pen || sheet(...size);
      [g.canvas.width, g.canvas.height] = size;
      g.scale(scale, scale);
      paint();
      return g;
    };
    if (!specks) prepare();
    if (fresh) {
      still.key = "";  // A picture that fails is never taken for a finished one.
      p = { ...plan({ ...view, at: step }, width, height), points: now.points, startY: now.startY };
      if (single) layer(canvas.getContext("2d"), single), grain();
      else {
        still.behind = layer(still.behind, now.print ? printBehind : liveBehind);
        still.front = layer(still.front, now.print ? printFront : liveFront);
        [canvas.width, canvas.height] = size;
      }
      stills.set(canvas, { ...still, key });
    }
    p = now;
    g = canvas.getContext("2d");
    if (!single) for (const area of fresh ? [[0, 0, width, height]] : moving(step)) compose(still, area.map(v => Math.round(v * scale)), scale, step);
  }

  /** The parts of the picture that a movement can touch while the still picture stays: [left, top, right, bottom]. */
  function moving(step) {
    const { unit, lit, print, size, light, points, spot } = p;
    if (!lit) return [];
    const reach = print ? size + 4 : light === "point" ? 46 : 77 * unit, [[x0, y0], [x1, y1]] = [spot(step ?? p.at), spot((step ?? p.at) + STEP)];
    return [[x0 - reach, Math.min(y0, y1) - reach, x1 + reach, Math.max(y0, y1) + reach], ...points.length ? [[x0 - 5, y0, x1 + 5, points.at(-1)[1] + 4]] : []];
  }

  function compose({ behind, front }, [x0, y0, x1, y1], scale, step) {
    g.resetTransform();
    g.save();
    g.beginPath();
    g.rect(x0, y0, x1 - x0, y1 - y0);
    g.clip();
    g.drawImage(behind.canvas, 0, 0);
    g.scale(scale, scale);
    if (p.lit) {
      if (p.timed) past(step, p.at);
      if (p.print) dot(p.lit, p.size, p.dark ? "e6e0d0" : PAPER); else liveLight();
    }
    g.resetTransform();
    g.drawImage(front.canvas, 0, 0);
    grain();
    g.scale(scale, scale);
    if (p.lit) thread();
    g.restore();
  }

  /** Where the page may set words beside things. */
  function place(view, width, height) {
    const { frame, startY } = plan(view, width, height);
    return { start: [frame.x, startY] };
  }

  return { draw, place };
})();
