// ---------- Settings, behind the gear ----------

let removed;  // Whether the sign-in was removed, once that was tried. The engine does not say whether this phone keeps one.
PAGES.settings = () => {
  const found = key => android.some(trouble => trouble.key === key), digits = (status.account_masked || day?.account || "").slice(-4), on = !!status.connected;
  if (on) removed = undefined;
  const stored = on || removed === false || digits && !removed;
  return { title: "Settings", body: cols(h`${group("This phone")}
    ${row({ to: "settings/battery", icon: "battery", title: "Battery", small: found("restricted") ? "Restricted" : found("battery") ? "May stop checks" : "Not limited" })}
    ${row({ to: "settings/alarms", icon: "bell", title: "Alarms", small: found("alarms") ? "Off" : "On" })}
    ${group("Robinhood")}${row({ to: !on && "limits/connect", icon: "person", title: "Sign-in", small: on ? ["Connected", digits].filter(Boolean).join(", ") : removed ? "Signed out" : "Not connected" })}
    ${day?.account && row({ to: "limits/terms", icon: "check", title: "Approval" })}${wrong("order") && row({ to: "home/resolve", icon: "question", title: "Order without an answer" })}
    ${stored && row({ to: "settings?signout", icon: "out", title: "Sign out" })}${noted("signOut")}`,
  h`${group("Good to know")}${[["trades", "half", "How it trades"], ["stop", "square", "What STOP does"], ["risk", "triangle", "Risk"], ["account", "person", "Your account"]].map(([id, icon, title]) => row({ to: `settings/${id}`, icon, title }))}
    ${group("App")}${row({ to: "settings/about", icon: "info", title: "About", small: device.version })}${row({ to: "settings?exit", icon: "power", title: "Stop and exit" })}`) };
};

const phonePage = (title, keys, ready, action, always) => () => {
  const found = android.find(({ key }) => keys.includes(key));
  return { title, body: h`<p><b>${found ? found.words : ready}</b>${found && found.text}</p>${always && h`<p>${always}</p>`}<p>If the phone is off or Android ends the app, nothing is traded and holdings stay. Open GRANDE again, then resume or press STOP.</p>`,
    foot: button(action, found ? "Allow" : "Open settings", "filled") };
};
PAGES["settings/battery"] = phonePage("Battery", ["restricted", "battery"], "Android does not limit GRANDE.", "battery");
PAGES["settings/alarms"] = phonePage("Alarms", ["alarms"], "Alarms are on, with sound.", "notifications", "A muted phone stays silent.");

/** What is worth knowing, in at most 60 words: the first sentence says it, the others explain. */
const TEXTS = { trades: ["How it trades", "A rule reads QQQ.", "When it points up, GRANDE buys TQQQ, when down, SQQQ. It sells when the rule turns, or after two days.",
    "What the day bought rests at night, what the night bought is sold at the opening.", "Each day, each night and after a gap, it first collects prices for 30 minutes or more."],
  stop: ["What STOP does", "It blocks new orders at once.", "It also ends play money. Nothing is sold. While GRANDE runs, it cancels an open night order. Other sent orders can still fill.", ROBINHOOD], risk: ["Risk", LOSE, RISK, EDGE],
  account: ["Your account", "Leave it to GRANDE.", "Other holdings, your own sales, reinvested dividends or a stock split end trading at the first check. SGOV and BIL may stay.", "It trades again when Robinhood holds the number of shares that GRANDE recorded."] };
for (const id in TEXTS) SHEETS[`settings/${id}`] = () => { const [title, first, ...rest] = TEXTS[id]; return { title, body: h`<p><b>${first}</b></p>${rest.map(text => h`<p>${text}</p>`)}` }; };
SHEETS["settings/about"] = () => ({ title: "About", body: h`<p>GRANDE Alpha ${device.version}. Experimental, no investment advice.</p><p>Free and open source, Apache-2.0.</p>
  ${acts(h`<a class="btn text" href="https://github.com/aaronjs99/grande-alpha">Source code and guide</a>`, !licences && button("licences", "Licences"))}${noted("licences")}${licences && h`<pre tabindex="0" role="region" aria-label="Licences">${licences}</pre>`}` });

/** Signing out closes the engine, so it waits until nothing trades. */
DIALOGS.signout = () => ({ title: "Sign out?", text: told.free ? `A new sign-in needs a PC. The approval stays.${paperOn() ? ` ${ENDS_PLAY}` : ""}` : "Press STOP first.", safe: "Stay", act: button("signOut", "Sign out", "filled", { off: !told.free }) });
DIALOGS.exit = () => ({ title: "Stop and exit?", text: ending(), safe: "Stay", act: button("shutdown", "Stop and exit", "filled") });
Object.assign(DO, {
  licences: () => run("licences", async () => { licences = (await ask("app_licences")).text; }),
  signOut: () => run("signOut", async () => {
    await ask("shutdown").catch(() => {});  // Without a worker there is nothing to close.
    missed = true;
    forgetReview();
    await refresh(true);  // From here on nobody is connected.
    removed = false;
    const { stored_sign_in_removed } = await ask("app_sign_out");
    removed = true;
    return stored_sign_in_removed ? "Signed out" : "There was no sign-in";
  }),
});
