"""Production broker-permission adapter for the mixed execution engine."""

from grande_alpha.broker.base import TicketRefused
from grande_alpha.execution.standing import night_possible, validate_contract


class VerifiedBrokerEligibility:
    """Resolve one exact instrument against the connected, pinned provider contract."""

    def __init__(self, broker):
        self.broker = broker

    async def __call__(self, account_number: str, intent):
        """Return whether it may trade, whether in fractions, and the quote that came with the order review."""
        validate_contract(self.broker)
        symbol = intent.symbol
        rows = await self.broker.get_tradability(account_number, [symbol])
        if not rows:
            raise TicketRefused("The broker returned no trading permission")
        if set(rows) != {symbol} or rows[symbol].symbol != symbol:
            raise RuntimeError("Broker did not return exactly the requested instrument permission")
        item = rows[symbol]
        if item.tradeable is not True:
            return False, False, None
        if intent.night and not (item.night and night_possible(self.broker)):
            return False, False, None  # It rests until the opening.
        review = await self.broker.review_order(account_number, intent)
        if any(value not in (None, "", []) for value in review.checks.values()):  # {"alert": null} warns of nothing.
            # The checks are provider text and this message reaches worker status.
            raise TicketRefused("The broker's order review returned warnings")
        # A successful dollar-notional review establishes fractional eligibility for
        # this exact ticket; a quantity ticket does not need fractional eligibility.
        return True, True, review.quote
