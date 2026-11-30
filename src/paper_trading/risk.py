from datetime import datetime, timedelta
from decimal import Decimal

from .models import Mandate, Proposal, Snapshot

D = Decimal


def check(
    proposal: Proposal, mandate: Mandate, snapshot: Snapshot, *,
    cash: Decimal, nav: Decimal, day_open_nav: Decimal,
    positions: dict, last_trade: datetime | None, now: datetime,
    day_trades: int,
) -> list[str]:
    reasons = []
    if proposal.symbol not in mandate.symbols:
        reasons.append("outside mandate")
    quote = snapshot.quotes.get(proposal.symbol)
    if quote is None:
        return reasons + ["missing quote"]
    if proposal.confidence < D(".55"):
        reasons.append("confidence below minimum")
    if "/" not in proposal.symbol and not snapshot.equities_open:
        reasons.append("equity market closed")
    if last_trade is not None and now - last_trade < timedelta(minutes=15):
        reasons.append("symbol cooldown")
    if nav <= 0 or nav < day_open_nav * D(".97"):
        reasons.append("daily loss limit")

    notional = quote.price * proposal.quantity
    held, opened = positions.get(proposal.symbol, (D(0), None))
    if notional > nav * D(".10"):
        reasons.append("order exceeds 10% of mandate NAV")
    if proposal.side == "buy":
        if proposal.stop_loss_pct is None:
            reasons.append("missing stop-loss")
        if notional > cash * D(".95"):
            reasons.append("insufficient cash after buffer")
        if (held + proposal.quantity) * quote.price > nav * D(".20"):
            reasons.append("position concentration exceeds 20%")
    else:
        if proposal.quantity > held:
            reasons.append("insufficient position")
        if opened is not None and now - opened < timedelta(days=mandate.min_holding_days):
            reasons.append("minimum holding period")
        if opened is not None and opened.date() == now.date() and "/" not in proposal.symbol and day_trades >= 3:
            reasons.append("paper account day-trade budget exhausted")
    return reasons
