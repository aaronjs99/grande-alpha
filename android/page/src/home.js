// ---------- Home: the real account, how it does today, what is held, and what is wrong ----------
/** Nobody has ever connected here, so there is no account to show. */
const starting = () => told.free && !status.connected && !day?.account && !paperOn();

PAGES.home = () => {
  const title = paperOn() ? "GRANDE Alpha" : told.mark.replace(/,.*/, "");
  if (starting()) return { title, sky: true, paint, loose: true, body: h`${picture()}<p class="hero">Trades TQQQ and SQQQ by itself</p><p class="small">No proven edge. ${LOSE}</p>`,
    foot: h`${link("practice", "Try play money", "filled")}${link("limits", "Use real money", "outlined")}` };
  const { money } = told, trouble = troubleCard(), have = holdings(), all = grouped(day?.orders || []);
  const orders = all.sort((a, b) => unended(b) - unended(a)).slice(0, wide() ? 8 : 3);  // What waits comes first.
  const account = h`${money?.value != null && h`<p class="value"><span class="sr">Account value</span> ${usd(money.value)}</p>`}${money && result(money)}${picture()}`;
  const quiet = told.troubles.filter(({ key, words }) => QUIET.test(key) && !/^Sale/.test(words) && !(awaited() && words === told.watch.why)).map(({ words, line }) => row({ to: "home/trouble", icon: "clock", look: "later", title: words, small: line.slice(0, -1) }));
  const rest = h`${have && h`${group(awaited() && !money?.held?.length ? told.holding : "You have")}${have}`}${quiet}${dayOnly()}${orders.length > 0 && h`${group("Orders", link("activity", "All activity"))}${orders.map(order => orderRow(order))}`}`;
  return { title, sky: true, paint, body: wide() ? cols(account, h`${trouble}${rest}`) : h`${trouble}${account}${rest}`,
    foot: !trouble && told.free && told.key !== "stopping" && !paperOn() && link("limits", setup?.ready ? "Use real money" : "Set limits", "filled") };
};

/** A session approved before there was a night goes on without it. Only a new approval adds it, and nothing else would say so. */
const dayOnly = () => live() && setup?.document.schema_version < 3 && ruleOf(savedRule("f").name)?.night
  && row({ to: "limits?change", icon: "moon", look: "later", title: "Trades by day only", small: "Approve again for the night" });

/** What GRANDE made today, or since it last could count it. An old figure has its time beside it, and without a time it is left out. */
function result({ value_old, value_at, today, today_at, today_old, today_since }) {
  const known = today != null && (today_at || !today_old), at = known && today_old ? today_at : value_old && value_at;
  return (known || at) && h`<p class="result">${known && h`${change(today)}<span>GRANDE ${today_since ? `since ${stamp(today_since, "UTC", { month: "short", day: "numeric" })}` : "today"}</span>`}${at && h`<small>at ${coming(at)}</small>`}</p>`;
}

const unended = ({ state }) => /open|over|unknown/.test(state);
/** What is held, as far as anybody knows. A fund of which Robinhood and GRANDE have different numbers is left to the card. */
function holdings() {
  const held = told.money?.held, sure = held?.filter(({ symbol }) => !wrong("differs")?.text.includes(symbol)), waits = awaited();
  if (held?.length) return sure.length > 0 && h`${sure.map(heldRow)}${waits}`;
  if (told.held || !held && told.held == null) return !wrong("differs") && row({ icon: "question", title: told.held || "Holdings not known" });
  if (told.holding !== "Nothing held") return !day?.orders.some(unended) && row({ icon: "question", title: told.holding });  // Else that order says it itself.
  return waits || row({ to: /ONE_SHARE_OVER_LIMIT/.test(status.last_cycle?.reasons) && "limits", icon: "half", title: told.holding, small: paperOn() ? "Play money runs" : told.live ? !alarms().length && isOpen() && doing() : told.free && told.key !== "stopping" && (day?.account ? "Not trading" : "Not trading yet") });  // The card or the picture of a closed market has said why.
}

// ---------- What it waits for: the rule's own figures, as Python judges them. The page only draws them, and no word promises an order ----------
/** A figure of the rule, a move or a price, rounded down (`way` -1) or up (1), so that what is not reached yet does not look reached. */
const figure = ({ unit }, value, way) => {
  const steps = value * (unit === "price" ? 100 : 1e4), cut = (way < 0 ? Math.floor(steps + 1e-6) : Math.ceil(steps - 1e-6)) / 100;
  return unit === "price" ? usd(cut) : `${cut < 0 ? "−" : cut > 0 ? "+" : ""}${Math.abs(cut).toFixed(2)}%`;
};
/** From when on the rule counts the move. */
const counted = ({ rule, gauge }) => gauge.unit === "price" ? "" : rule === "close_momentum" ? " since the opening" : ` since ${coming(ms(gauge.first_at))}`;
/** Where QQQ makes the rule sell. At the price itself it still holds. */
const turning = ({ fund, gauge }) => `${fund === "SQQQ" ? "above" : "below"} QQQ ${usd(gauge.turn)}`;

/** A line with its places from 0 to 100: falling prices and SQQQ on the left, rising ones and TQQQ on the right. While nothing is held, its golden ends
    are where the rule buys, always as far from the middle; a fund that cannot be bought has none. A holding has gold from the price at which it is sold
    up to QQQ, one percent at most. */
function scale({ fund, gauge }) {
  const { value, price, buys, turn, range } = gauge;
  if (!buys) {
    const side = fund === "SQQQ" ? -1 : 1, from = 50 - 38 * side, at = from + 76 * side * Math.max(-.1, Math.min(1, side * (price / turn - 1) * 100));
    return { at, said: usd(price), zones: [["gold", Math.min(from, at), Math.max(from, at)], ["edge", from, from]] };
  }
  const { SQQQ, TQQQ } = buys, middle = range ? (range[0] + range[1]) / 2 : 0, far = Math.max(...[SQQQ, TQQQ].filter(edge => edge != null).map(edge => Math.abs(edge - middle)));
  const place = value => Math.min(98, Math.max(2, 50 + 30 * (value - middle) / far));
  return { at: place(value), said: figure(gauge, value, value < middle ? 1 : -1), zones: [range && ["band", ...range.map(place)], SQQQ != null && ["gold", 0, place(SQQQ)], TQQQ != null && ["gold", place(TQQQ), 100]].filter(Boolean) };
}

/** How far the next purchase or sale is: a ring while time must pass, a line while QQQ decides, else the reason. A tap says what is watched. */
function watching(watch) {
  const { kind, why, line, fund, until: end, done, needed, since, gauge, barred, sells_by, blind_by, ends: over } = watch, held = /holding|selling/.test(kind), at = time => coming(ms(time));
  const box = (look, inside, spoken) => h`<a class="row high ${look}" data-k="watch ${kind}" href="#home/watch" aria-label="${spoken}">${inside}</a>`, plain = (icon, title, small) => row({ to: "home/watch", icon, look: held && "later", title, small });
  if (gauge) {
    const { at: place, said, zones } = scale(watch), start = held ? "" : counted(watch), sells = held && [`Sells ${turning(watch)}${sells_by ? `, or by ${at(sells_by)}` : ""}`, over && `Approval ends ${at(over)}, then nobody sells`].filter(Boolean);
    const ends = ["SQQQ", "TQQQ"].map((symbol, i) => gauge.buys?.[symbol] != null ? [`Buys ${symbol}`, figure(gauge, gauge.buys[symbol], i || -1)] : barred[symbol] && [`No ${symbol} now`, barred[symbol]]);
    return box("gauge", h`<span class="said" style="--at:${place.toFixed(1)}"><b>QQQ ${said}</b>${start}</span><span class="line">${zones.map(([look, from, to]) => h`<i class="${look}" style="left:${from.toFixed(1)}%;width:${(to - from).toFixed(1)}%"></i>`)}<i class="now ${held && "warm"}" style="left:${place.toFixed(1)}%"></i></span>
      ${held ? sells.map(text => h`<small class="sells ${fund}">${text}</small>`) : h`<span class="ends">${ends.map(end => h`<span>${end && h`<small>${end[0]}</small>${/^No/.test(end[0]) ? h`<small>${end[1]}</small>` : h`<b>${end[1]}</b>`}`}</span>`)}</span>`}`,
      `QQQ ${said}${start}. ${held ? sells.join(". ") : ends.filter(Boolean).map(end => end.join(/^No/.test(end[0]) ? ", " : " ")).join(", ")}`);
  }
  if (kind === "selling") return why ? plain("clock", "Cannot sell now", `${why}. Tries again`) : plain("clock", "Selling now", line);
  if (held) return sells_by && ms(sells_by) <= now() ? plain("clock", "Sells with the next check") : blind_by ? plain("clock", why, `Sells by ${at(blind_by)} if this lasts`)
    : end && !(sells_by && ms(sells_by) <= ms(end)) ? plain("clock", why || "The rule cannot judge yet", `Judges again from ${at(end)}`) : sells_by ? plain("clock", `Sells by ${at(sells_by)}`, why) : over ? plain("clock", `Approval ends ${at(over)}`, "Then nobody sells") : why && plain("clock", why, "The rule cannot judge yet");
  if (kind === "blocked") return row({ to: /ONE_SHARE_OVER_LIMIT/.test(status.last_cycle?.reasons) ? "limits" : "home/watch", icon: "half", title: why, small: end ? `Can buy from ${at(end)}` : line });
  const left = Math.max(0, Math.ceil((ms(end) - now()) / MINUTE)), hours = Math.floor(left / 60), collects = kind === "collecting";
  const part = collects ? done / needed : (ms(end) - now()) / (ms(end) - ms(since)), [large, small] = collects ? [Math.floor(done), `of ${needed}`] : hours ? [`${hours} h`, `${left % 60} min`] : [left, "min"];
  const words = collects ? ["Minutes of prices", end && `First buy possible ${at(end)}`] : [`Can buy ${fund ? `${fund} ` : ""}from ${at(end)}`];
  return box("wait", h`<span class="round"><svg viewBox="0 0 72 72" aria-hidden="true"><circle cx="36" cy="36" r="32"/><circle cx="36" cy="36" r="32" pathLength="100" style="stroke-dashoffset:${(100 - 100 * part).toFixed(1)}"/><g style="transform:rotate(${(360 * part).toFixed(1)}deg)"><circle cx="36" cy="4" r="4"/></g></svg><b>${large}</b><small>${small}</small></span>${titled(...words)}`,
    collects ? `${large} ${small} minutes of prices. ${words[1] || ""}` : `${words[0]}, in ${hours ? `${count(hours, "hour")} ` : ""}${count(left % 60, "minute")}`);
}
/** The same on Home, unless a card has said it already. */
const awaited = () => told.live && !failed && told.watch && !told.troubles.some(({ key, words }) => words === told.watch.why && !QUIET.test(key)) && watching(told.watch);

/** Why nothing is held, in a few words: what the rule says, else what the last check says beside "Watching", which the bar says already. */
const doing = () => told.key !== "settling" && told.signal.split(". ")[0] || told.words === "Watching" && told.lines[0] !== told.holding && told.lines[0] || told.words;
/** What a holding or a rest of one brings with it is no alarm, and neither is that Robinhood asks about each order: it stands below the holdings and has no card. */
const QUIET = /^(judging|foreign|approvals)$/, alarms = () => told.troubles.filter(({ key }) => !QUIET.test(key));
/** Robinhood's own words about the last order it did not take. They stand in no first line. */
const answered = () => status.last_cycle?.failed?.said;
/** The worst trouble as a card; what else is wrong in a small line each. */
function troubleCard() {
  const [worst, ...others] = alarms();
  return worst && card({ title: worst.words, text: worst.line?.replace(/(\d) (?=[TS]QQQ)/g, "$1\u00a0"), act: remedy(worst.key), details: "home/trouble", also: others.slice(0, 2).map(({ told }) => told) });
}
SHEETS["home/trouble"] = () => ({ title: told.troubles[0]?.words || "Nothing to do now", body: h`${noted("battery", "notifications", "clearPause", "robinhood")}${told.troubles.map((trouble, i) =>
  h`<div data-k="${trouble.key}">${i > 0 && group(trouble.words)}<p>${why(trouble)}</p>${trouble.key === "failing" && answered() && h`<p>Robinhood said: ${answered()}</p>`}${acts(remedy(trouble.key, i ? "tonal" : "filled"))}</div>`)}` });

SHEETS["home/watch"] = () => {
  const { watch } = told, title = "What it watches";
  if (!watch) return { title, body: h`<p>Right now it waits for no price.</p>` };
  const { kind, why, line, gauge, fund, trades, barred, qqq, every, done, needed, until: from, sells_by, ends } = watch, held = /holding|selling/.test(kind), sells = held && gauge && turning(watch);
  const quoted = (icon, symbol, small, priced) => row({ icon, title: symbol, small, value: priced && usd(priced[0]), below: priced && clock(priced[1]) });
  /** What the rule can do with a fund now. */
  const does = (symbol, way) => held ? symbol !== fund ? `Not while ${fund} is held` : kind === "selling" ? why ? `Cannot sell now: ${why}` : `Selling now. ${line}` : line || (sells ? `Sold ${sells}` : "Held")
    : barred[symbol] ? `Not now: ${barred[symbol]}` : gauge ? `Bought from QQQ ${figure(gauge, gauge.buys[symbol], way)}` : fund && fund !== symbol ? "Not today" : from && kind !== "blocked" ? `Not before ${coming(ms(from))}` : "Not now";
  return { title, body: h`${kind === "blocked" && h`<p>${[why, line].filter(Boolean).join(". ")}</p>`}${quoted("half", "QQQ", "Its price decides", qqq)}
    ${[["TQQQ", "up", 1], ["SQQQ", "down", -1]].map(([symbol, sign, way]) => trades.includes(symbol) && quoted(sign, symbol, does(symbol, way), told.share_prices[symbol]))}
    ${row({ icon: "not", look: "later", title: "Not watched", small: `News${trades.every(symbol => /^[TS]QQQ$/.test(symbol)) ? ", other stocks" : ""}` })}
    ${facts([["Checks", every && `every ${count(every, "second")}`], ["Collected", needed && `${Math.floor(done)} of ${needed} minutes`], ["QQQ moved", !held && gauge?.unit === "move" && `${scale(watch).said}${counted(watch)}`],
      ["Compared with", gauge?.first && `${usd(gauge.first)}${gauge.first_at ? ` at ${clock(gauge.first_at)}` : ""}`], ["Opening range", gauge?.range && gauge.range.map(value => usd(value)).join(" to ")], ["Can buy from", !held && from && until(from)],
      ["Judges again", held && from && `from ${until(from)}`], ["Sells", sells], ["At the latest", sells_by && until(sells_by)], ["Approval ends", ends && `${until(ends)}, then nobody sells`]])}${sells && h`<p class="small">This can be a loss.${gauge.first_at ? " The price moves with time." : ""}</p>`}` };
};

SHEETS["home/session"] = () => {
  const { last_cycle: check } = status, at = ms(check?.at), prices = day?.prices || [], quote = prices[prices.length - 1];
  return { title: bar()?.line1 || "Not trading", body: h`${facts([["Last check", at && [coming(at), told.check].filter(Boolean).join(". ")], ["QQQ", quote && usd(quote[1])], ["Signal", told.signal], ["Robinhood said", answered()],
    ...day?.approval ? allowed(null, live() && wholeRule(), "", day.approval.expires_at) : [], ["Market", told.market && capital(told.market)], ["Time", elsewhere(now()) && time(now())]])}${meters()}${acts(link("limits", "All limits"), link("activity/checks", "All checks"))}` };
};

SHEETS["home/hold"] = symbol => {
  const item = told.money?.held?.find(item => item.symbol === symbol), [price, at] = told.share_prices[symbol] || [], next = nextSale(symbol);
  const last = ms(day?.held.find(item => item.symbol === symbol)?.sells_by), ends = ms(day?.approval?.expires_at) || Infinity;
  if (!item) return { title: symbol, body: h`<p>Nothing held</p>` };
  return { title: symbol, body: h`${facts([["Worth", item.worth != null && `${usd(item.worth)}${item.old ? ` at ${coming(item.at)}` : ""}`], ["Gain", item.gain != null && change(item.gain)], ["Shares", shares(item.shares)], ["Paid", usd(item.paid)],
    ["Price", price && `${usd(price)} at ${coming(at)}`], ["Bought", told.money.held.length === 1 && day.since && until(day.since)], ["Can be sold", next ? next.ends ? "not under this approval" : `from ${next.opens}` : live() && !told.troubles.length && "any time"], ["Sells", live() && ruleNow() !== "Cash" && `when QQQ turns${last > now() && last < ends ? `, else ${coming(last)}` : ""}`]])}<p class="small">STOP does not sell it.</p>` };
};

// ---------- After an interruption, and an order without an answer ----------
/** A session that did not go on by itself. The approval still counts, so one tap goes on; the engine checks everything again. */
PAGES["home/resume"] = () => ({ title: "Resume", body: h`${row({ title: `Account ${day?.account?.slice(-4)}`, small: told.held && `${told.held} still held` })}
  ${facts(allowed(day?.limits, wholeRule(), "", day?.approval?.expires_at), "two")}
  ${risks("GRANDE checks everything again first.", "Only this device may trade. Stop your PC first.", `STOP does not sell. ${LOSE}`)}
  ${hindrance() || button("resume", "Resume", "filled", { off: !wrong("interrupted") })}` });

/** An order that GRANDE could not settle by itself: the one at Robinhood that fits, for the owner to recognise, or his word that none is there. An account
    has at most one. */
PAGES["home/resolve"] = () => {
  const noAnswer = (day?.orders || []).filter(({ state }) => state === "unknown"), [lost] = unresolved || noAnswer, { offer, reasons } = lost?.looked || {}, can = !stuck() && !live();
  if (!status.order_unresolved && !wrong("order") && !lost && !noAnswer.length && day) return { title: "Orders", body: h`<p>Every order is clear.</p>` };
  const order = ({ side, symbol, dollar_amount, dollars = dollar_amount, quantity, submitted_at, created_at, at = submitted_at || created_at }, title) =>
    row({ icon: side, title: title || `${orderName({ side, symbol, state: "filled" })}?`, small: at && coming(at), value: dollars ? usd(dollars) : quantity && shareCount(quantity) });
  const sign = (word, text, kind) => wordField("resolve", word, text, { extra: lost.ref, kind });
  const found = offer ? h`<p>One order at Robinhood fits:</p>${order(offer, `${capital(offer.side)} ${offer.symbol}`)}<p>If you did not place it, it is GRANDE's.</p>${sign("TAKE", "It is GRANDE's")}`
    : reasons && (reasons.length ? h`<p>${sentence(reasons.join(". "))}</p>` : h`<p>Look into Robinhood's own history first.</p>${sign("RESOLVE", "Record as absent", "outlined")}<p class="small">It still counts for its day.</p>`);
  return { title: "One order has no answer", body: h`${lost && order(lost)}${!can ? h`<p>Stop real trading first.</p>` : found || h`<p>${unresolved && !lost ? "There is none." : "Nothing trades until it is clear."}</p>`}`,
    foot: can && (reasons ? !offer && reasons.length > 0 : !unresolved) && (status.connected ? button("lookUp", reasons ? "Look again" : "Look it up", "filled") : link("limits/connect", "Connect", "filled")) };
};

Object.assign(DO, {
  robinhood: () => run("robinhood", async () => { if (!(await ask("app_robinhood")).opened) throw Error("The Robinhood app is not on this phone"); }),
  resume: () => run("resume", async () => {
    await ask("app_resume");
    forgetReview();
    started();
    location.replace("#home");
  }),
  lookUp: () => run("lookUp", async () => {
    const found = (await ask("resolve_order")).unresolved;
    for (const order of found) order.looked = await ask("resolve_order", { ref: order.ref });  // Whether one order at Robinhood fits.
    unresolved = found;
  }),
  resolve: ref => run("resolve", async () => {
    const { offer } = unresolved[0].looked, result = await ask("resolve_order", { ref, phrase: `${word(`resolve-${ref}`)} ${ref}`, ...offer && { order_id: offer.order_id } });
    unresolved = undefined;  // What was found is old now, also when Robinhood says something else.
    if (!result.resolved) throw Error(result.reasons.join(". "));
    location.replace("#home");
    return offer ? "Taken over. Approve again." : `${result.doubt ? `${result.doubt}. ` : ""}Recorded as absent. It still counts for its day.`;
  }),
});
