// ---------- The painter of Home's picture. It knows places and colours, nothing of trading ----------
const Sky = (() => {
  // The near rock, then the sky from the horizon up to the top. Colours are written without "#", because they are mixed.
  const MOODS = { dawn: "0f2546 f4cfa0 dfaa93 a58a95 5b6488 2b3f6d 16254d 0b1433", day: "0f2546 ecd6ae cfcdb6 9dbdc6 5f97bf 2a5d9a 123775 0a2458", warm: "1a2244 f7dcaa ecc78f cdae90 8b95a4 3d6090 18356f 0b2050",
    night: "0a1730 55809a 315876 1d3b60 12264a 0b1734 071028 040817", gone: "05080e f4dbb0 83979d 2f4555 172432 0c131e 070a12 04060b" };
  const LAND = "070f21", SHADE = "0a1530", GOLD = "ffdf9e", WHITE = "eef2f8";
  // The light: radius, colour, and its glows: reach as a part of the picture's height, colour, strength; the rays of the covered sun also flat, turned and aside.
  const LIGHTS = { dawn: [0], day: [5, "ffffff", [.24, "d8ecff", .7]], night: [13, WHITE, [.3, "bcd2f2", .34]], warm: [15, "fff6df", [.75, "ffc480", .6], [.17, "ffe2ac", 2]],
    gone: [18, "000000", [.5, "d9e6f0", .2], [.42, "d9e6f0", .5, .3, -.6, 18], [.35, "d9e6f0", .4, .3, -.15, 16], [.32, "d9e6f0", .35, .3, .4, -14], [.35, "d9e6f0", .35, .3, -.35, -18], [.16, "fff3dc", 4]] };
  // The far mountain is the mark of GRANDE and no data: rock, dark side, snow in the light and in the shade.
  const PEAK = ["219 114 293 114 452 416 572 563 860 740 -348 740 -60 563 60 416", "256 196 293 114 452 416 572 563 860 740 330 740 300 593 322 497 286 409 304 330 272 280 284 240",
    "222 114 291 114 196 288 184 336 176 318 160 366 154 350 140 424 130 372 118 392 108 370 90 416 84 384 66 408 82 372", "291 114 392 302 446 408 424 384 418 398 404 362 396 410 384 366 374 376 340 316 326 304 265 196 235 217"]
    .map(text => text.match(/\S+ \S+/g).map(pair => pair.split(" ")));
  let g, grains;  // What is painted on, and a small piece of noise.

  const parts = n => Array.from({ length: n + 1 }, (_, i) => i / n), byte = part => Math.round(255 * Math.min(1, part)).toString(16).padStart(2, "0"), tint = (color, alpha = 1) => `#${color}${byte(alpha)}`;
  /** Mixed as light mixes, so that no mud lies between blue and gold. */
  const mix = (a, b, part) => [0, 2, 4].map(i => { const [from, to] = [a, b].map(color => (parseInt(color.slice(i, i + 2), 16) / 255) ** 2.2); return byte((from + (to - from) * part) ** (1 / 2.2)); }).join("");
  /** Numbers that look like chance and are the same each time. */
  const dice = seed => () => (seed = seed * 16807 % 2147483647) / 2147483647;

  /** Colours one after another, at even distances or at these places. */
  const shade = (gradient, colors, places = parts(colors.length - 1)) => { colors.forEach((color, i) => gradient.addColorStop(places[i], color)); return gradient; };
  const down = (from, to, ...colors) => shade(g.createLinearGradient(0, from, 0, to), colors);
  const block = (style, x, y, w, h) => { g.fillStyle = style; g.fillRect(x, y, w, h); };
  const dot = (x, y, r, style) => { g.beginPath(); g.arc(x, y, r, 0, 7); g.fillStyle = style; g.fill(); };
  const trace = points => { g.beginPath(); for (const [x, y] of points) g.lineTo(x, y); };
  const fill = (points, style) => { trace(points); g.fillStyle = style; g.fill(); };
  const stroke = (points, strokeStyle, lineWidth) => { trace(points); Object.assign(g, { strokeStyle, lineWidth, lineJoin: "round", lineCap: "round" }).stroke(); };
  /** A soft light, round, or flat, turned and aside. */
  function glow(x, y, r, color, strength, flat = 1, turn = 0, aside = 0) {
    g.save();
    g.translate(x, y);
    g.rotate(turn);
    g.translate(aside, 0);
    g.scale(1, flat);
    block(shade(g.createRadialGradient(0, 0, 0, 0, 0, r), parts(8).map(t => tint(color, strength * (1 - t) ** 2.4))), -r, -r, 2 * r, 2 * r);
    g.restore();
  }
  /** Hills down to `foot`: the middle of each piece moves up or down, each time by half as much. */
  function hills(seed, swing, w, y, foot, style) {
    const roll = dice(seed);
    let line = [y, y];
    for (let n = 6; n; n--, swing /= 2) line = line.flatMap((v, i) => i ? [(line[i - 1] + v) / 2 + (roll() - .5) * swing, v] : [v]);
    fill([[0, foot], ...line.map((v, i) => [w * i / 64, v]), [w, foot]], style);
  }

  /** Where things stand: `x` and `arc` of a moment (0 to 1 of the stretch), the radius of the light, and the line of prices. */
  function plan({ w, top, base, mode, prices, side }) {
    const high = base - top, horizon = base - .13 * high, levels = prices.map(([, price]) => price), low = Math.min(...levels), spread = Math.max(...levels, low * 1.008) - low, [r] = LIGHTS[mode], x = part => side + (w - 2 * side) * part;
    return { high, horizon, x, r, arc: part => horizon - (horizon - top - r - 12) * Math.sqrt(Math.max(0, 1 - ((part - .5) / .52) ** 2)), line: prices.map(([part, price]) => [x(part), horizon - high * (.1 + .4 * (price - low) / spread), part]) };
  }

  /** The near mountain is exactly the prices that GRANDE read. Both ends fall away into mist, and it is open where nobody looked. */
  function ridge({ base, gaps, held }, { x, line }, rock) {
    const slope = ([x, y], way) => parts(14).map(t => [x + way * Math.max(46, base - y) * t, y + (base - y) * t ** .85 + Math.sin(t * 28) * 1.6 * (1 - t)]), left = slope(line[0], -1).reverse(), right = slope(line[line.length - 1], 1), [from, to] = [left[0][0], right[14][0]];
    const seen = [[from, 0], [line[0][0], 1], ...gaps.filter(([, end]) => end < 1).flatMap(([start, end]) => [[0, 1], [.2, 0], [.8, 0], [1, 1]].map(([t, alpha]) => [Math.min(right[0][0], Math.max(line[0][0], x(start + (end - start) * t))), alpha])), [right[0][0], 1], [to, 0]];
    const open = color => shade(g.createLinearGradient(from, 0, to, 0), seen.map(([, alpha]) => tint(color, alpha)), seen.map(([at]) => (at - from) / (to - from)));
    fill([...left, ...line, ...right], open(rock));
    stroke(line, open(WHITE), 1.5);
    for (const [start, end] of held) {
      const gold = line.filter(([, , part]) => part >= start && part <= end);
      stroke(gold, open(GOLD), 2.4);
      if (gold[0]) dot(gold[0][0], gold[0][1], 4, tint(GOLD));
    }
  }

  /** The words end at `top`, the ground begins at `base` and goes on behind the scale. `at`, `held`, `gaps` and `prices` count from 0 to 1 over the stretch
      of the market. `veil`: the light is not clear. `large`: the mountain is the picture. `notes`: [middle x, middle y, width, height, text, gold]. */
  function draw(canvas, view) {
    const { w, h, top, base, mode, at, veil, large, held, notes, size, font } = view, scale = Math.min(devicePixelRatio, 3), place = plan(view), { high, horizon, x, arc, line, r } = place, X = x(at), Y = arc(at);
    const [rock, ...sky] = MOODS[mode].split(" "), mist = mix(sky[0], sky[2], .35), hazy = (...parts) => parts.map(part => tint(mix(rock, mist, part))), dark = /night|gone/.test(mode), roll = dice(21);
    [canvas.width, canvas.height] = [w * scale, h * scale];
    g = canvas.getContext("2d");
    g.scale(scale, scale);
    // Behind the words the sky stays deep, whatever their height.
    const deep = Math.max(1, Math.log(.4) / Math.log(Math.min(.86, (top + high * .12) / horizon)));
    block(shade(g.createLinearGradient(0, 0, 0, horizon), sky.map(color => tint(color)), sky.map((_, i) => (1 - (i / 6) ** 1.35) ** (1 / deep))), 0, 0, w, h);
    for (let n = { night: 120, gone: 50, dawn: 50 }[mode]; n > 0; n--) { const y = roll() ** 1.2 * .9; dot(roll() * w, y * horizon, .4 + roll() ** 5 * 1.2, tint(WHITE, (.25 + .5 * roll()) * (1 - y * .8))); }
    if (mode === "dawn") glow(w * .2, horizon, high * 1.5, "ffa870", .85, .6);
    if (at != null) {
      const [, color, ...glows] = LIGHTS[mode], way = (from, to, style, width) => stroke(parts(60).map(t => from + (to - from) * t).map(part => [x(part), arc(part)]), style, width);
      way(-.02, 1.02, "#fff4", 1);
      way(-.02, at, "#fff8", 1.3);
      for (const [from, to] of held) way(from, to, tint(GOLD), 2);
      if (veil) {  // A light behind clouds.
        glow(X, Y, high * .4, mode === "warm" ? GOLD : WHITE, .9);
        for (const dy of [-8, 2, 12]) glow(X + dy, Y + dy, high * .4, mist, .8, .1);
      } else {
        for (const [reach, ...rest] of glows) glow(X, Y, high * reach, ...rest);
        dot(X, Y, r, tint(color));
        if (mode === "night") for (const [dx, dy, size] of [[-4, -3, 4], [3, 2, 5], [-3, 7, 2.5]]) dot(X + dx, Y + dy, size, "#aebdd366");
      }
    }
    const tall = high * (large ? .8 : .47), foot = horizon + high * (large ? .1 : .05), peak = foot - tall, stone = mix("3a4563", mist, dark ? .3 : .62), snow = color => [1, .25].map(alpha => tint(mix(color, mist, dark ? .5 : .2), alpha));
    [[foot, tint(stone), tint(mist)], [foot, tint(SHADE, .4), tint(SHADE, 0)], [peak + tall * .6, ...snow("eafaf4")], [peak + tall * .6, ...snow("9fe3cd")]]
      .forEach((colors, i) => fill(PEAK[i].map(([a, b]) => [w * (large ? .68 : .8) + (a - 256) * tall / 360, peak + (b - 114) * tall / 540]), down(peak, ...colors)));
    hills(15, high * .17, w, horizon - high * .035, base, down(horizon - 26, horizon + 34, ...hazy(.55, .85)));
    if (line.length > 1) ridge(view, place, rock);
    hills(55, high * .1, w, horizon + high * .05, base, down(horizon, base, ...hazy(.42, .8)));
    block(down(horizon - high * .2, base, tint(mist, 0), tint(mist, dark ? .3 : .55)), 0, 0, w, base);
    if (line.length > 1) {  // From the light down to the price of its moment.
      const [px, py, part] = line[line.length - 1];
      if (part > at - .02 && py - 10 > Y + r) stroke([[px, Y + r + 5], [px, py - 5]], "#fff8", 1);
      dot(px, py, 3.4, "#fff");
    }
    if (!grains) {  // So that the slow change of the colours shows no steps.
      const pen = (grains = document.createElement("canvas")).getContext("2d");
      for (let n = 2e4; n; n--) { pen.fillStyle = n % 2 ? "#ffffff0b" : "#0000000f"; pen.fillRect(roll() * 300, roll() * 150, 1, 1); }
    }
    g.resetTransform();
    block(g.createPattern(grains, "repeat"), 0, 0, w * scale, base * scale);
    g.scale(scale, scale);
    hills(9, 12, w, base - 5, h, down(base - 12, h, tint(mix(LAND, rock, .6)), tint(LAND), tint(LAND)));
    for (const [x, y, wide, tall, text, gold] of notes) {  // Each on a dark plate, so that no sky and no snow makes it hard to read.
      stroke([-1, 1].map(side => [x + side * (wide - tall) / 2, y]), tint(SHADE, .75), tall);
      Object.assign(g, { fillStyle: tint(gold ? GOLD : WHITE), font, textBaseline: "middle", textAlign: "center" }).fillText(text, x, y + size * .03);
    }
  }
  return { draw, plan };
})();
