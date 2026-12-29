// ---------- Words that only the page needs ----------
const CHANGED = "Changed. Review again.";
/** What a text of the engine comes down to. The whole text stays one tap away, and a text that is not listed here is shown whole. */
const BRIEF = [
  [/^The approved time window has ended/, "Approved time is over"],
  [/^The time window of this setup has ended/, "Time is over"],
  [/^The approval was withdrawn|^Authorization has been revoked|^No saved approval|^The approval, its time/, "No valid approval"],
  [/the reply was lost|answered the order with an error|^Outstanding order/, "One order has no answer"],
  [/^Robinhood lists an open order/, "Foreign order open at Robinhood"],
  [/^GRANDE still holds (\w+)/, "Setup does not allow held $1"],
  [/^Robinhood account number: none/, "Wrong account number"],
  [/^Live sessions need an active cash/, "Needs an active cash account"],
  [/^Android's battery setting/, "Battery setting blocks GRANDE"],
  [/^GRANDE's notifications are off/, "Alarms are off"],
  [/^A saved live session is still/, "Resume or stop the live session first"],
  [/engine did not start/, "Engine did not start"],
  [/Try again in a (minute|moment)/, "Try again in a $1"],
  [/^The Robinhood sign-in (ended|was removed)/, "Sign in again"],
  [/^Robinhood (did not accept|ended) this sign-in/, "Robinhood refused the sign-in"],
  [/^The sign-in was cancelled/, "Sign-in cancelled"],
  [/^The live session is ending/, "Try again in a moment"],
  [/^Broker connection|cannot be reached/, "Robinhood cannot be reached"],
  [/changed (after|since) (the )?review|^The saved approval is for/, CHANGED],
  [/still holds this account/, "Try again in 30 seconds"],
  [/may still appear or fill|may be this one|differ from the recorded/, "Robinhood may have it"],
  [/under a minute old/, "Wait one minute"],
  [/^Broker orders and holdings could not be read/, "Could not read Robinhood"],
  [/^Candidate file could not be read/, "Setup cannot be read"],
  [/^The saved worker control record could not be read/, "Records unreadable"],
  [/local records cannot be written/, "Phone storage is full"],
  [/^No browser/, "No browser opened"],
  [/^The sign-in port/, "Sign-in blocked by another app"],
  [/^The sign-in could not be saved/, "Sign-in not saved"],
  [/^This phone does not open/, "Open Android's battery settings"],
  [/did not answer in time|^timed out$|deadline expired/, "No answer in time"],
  [/^This page cannot reach/, "Close and open the app"],
];
function brief(text) {
  const [pattern, words] = BRIEF.find(([pattern]) => pattern.test(text)) || [];
  return pattern && words.replace("$1", pattern.exec(text)[1]);
}

const ROBINHOOD = "Look at your orders and holdings in the Robinhood app.";
const EDGE = "No proven edge. Ten years of prices showed no clear advantage of its default rule, and no other rule has shown one.";
const RISK = "TQQQ and SQQQ can lose all the money you put in. The loss stop only blocks buying, so a loss can grow past it.";
const ONE_DEVICE = "Only one device may trade an account, and GRANDE cannot check this. Stop your PC first.", LOSE = "You can lose all of it.", KEEPS = "It cancels no order and does not sell.";
