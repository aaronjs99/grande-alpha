// ---------- The worker's codes in words ----------
const CHECKS = {
  NO_TICKET: "Nothing to buy or sell",
  THESIS_NOT_VALID: "Entry skipped, research condition not met",
  BELOW_MINIMUM: "No order, below the minimum size",
  RISK_BLOCKED: "An order was held back",
  RESPONSE_RECORDED: "Order sent",
  WAITING_ON_ORDER: "Waiting for an open order to finish",
  WAITING_ON_POSITION: "Waiting for a fill to appear in holdings",
  WAITING_ON_DATA: "Waiting for newer market data",
  HOLDING_WITHOUT_DATA: "Market data missing, holding, no new entries",
  READ_UNAVAILABLE: "Robinhood did not answer, will retry",
  BUSY: "A strategy check is already in progress",
};
const REASONS = {
  MOVE_TURNED_AROUND: "the move it was bought for has turned around",
  ETF_SIGNAL_UNQUALIFIED: "QQQ became too volatile for your limits, or its prices too old",
  NO_ROOM_IN_LIMITS: "your limits left no room for it",
  HOLDING_HORIZON_REACHED: "the longest holding time was reached",
  DATA_UNAVAILABLE: "there were no usable prices for too long",
  QUOTE_NOT_EXECUTABLE: "the quote was too old, or bid and ask too far apart",
  ORDER_OR_DAILY_CAP: "the orders or the traded amount of the day are used up",
  ORDER_RATE_LIMIT: "the orders per minute are used up",
  PORTFOLIO_EXPOSURE_CAP: "the total exposure is used up",
  DAILY_LOSS_STOP: "the daily loss stop is reached",
  INSUFFICIENT_SETTLED_BUYING_POWER: "there is not enough free cash",
  OPPOSING_LEVERAGED_POSITION: "the opposite fund is still held",
  UNRESOLVED_ORDER: "an earlier order has no answer yet",
};
const why = reasons => (reasons || []).join("; ").replace(/[A-Z]+(_[A-Z]+)+/g, code => REASONS[code] || code.toLowerCase().replace(/_/g, " "));
const said = check => `${CHECKS[check.status] || "Strategy check completed"}${check.reasons?.length ? `: ${why(check.reasons)}` : ""}`;
/** How much a check held GRANDE back: "" not at all, "w" it waited, "b" it was blocked. */
const weight = ({ status }) => /BLOCKED|UNAVAILABLE/.test(status) ? "b" : /WAITING|WITHOUT|NOT_VALID/.test(status) ? "w" : "";
/** What the desktop adds to a check's result, for the owner of a phone. */
const ADVICE = [
  [/INSUFFICIENT_SETTLED_BUYING_POWER/, "Money in SGOV or BIL, or from a sale that has not settled, cannot be used."],
  [/WAITING_ON_ORDER/, "If Robinhood asks you to approve this order, approve or cancel it in the Robinhood app: until it ends, GRANDE sends no other order, not even a sale. If you cancel it, GRANDE sends it again while it is still due; press STOP first to prevent that."],
];
const advice = cycle => ADVICE.filter(([code]) => code.test([cycle.status, ...cycle.reasons || []])).map(([, text]) => text).join(" ");

const ROBINHOOD = "Check your orders and holdings in the Robinhood app.";
const ASLEEP = "With the screen off nothing may be sold either, not even to limit a loss.";
const EDGE = "Ten years of past prices showed no clear advantage of the default rolling rule.";
const ONE_DEVICE = "Only one device may trade an account at a time, and GRANDE cannot check this: stop it on your PC before you start it here.";
