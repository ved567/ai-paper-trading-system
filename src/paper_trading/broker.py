import httpx

from .models import Proposal


class AlpacaPaperBroker:
    """Submit paper orders and reconcile ambiguous responses by client order ID."""

    def __init__(self, key: str, secret: str):
        self.client = httpx.Client(
            base_url="https://paper-api.alpaca.markets/v2",
            headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret},
            timeout=10,
        )

    def close(self) -> None:
        self.client.close()

    def lookup(self, order_id: str) -> dict | None:
        result = self.client.get("/orders:by_client_order_id", params={"client_order_id": order_id})
        if result.status_code == 404:
            return None
        result.raise_for_status()
        return result.json()

    def submit(self, proposal: Proposal, order_id: str) -> dict:
        payload = {
            "symbol": proposal.symbol,
            "side": proposal.side,
            "qty": str(proposal.quantity),
            "type": "market",
            "time_in_force": "gtc" if "/" in proposal.symbol else "day",
            "client_order_id": order_id,
        }
        try:
            result = self.client.post("/orders", json=payload)
            if not result.is_success:
                existing = self.lookup(order_id)
                if existing is not None:
                    return existing
            result.raise_for_status()
            return result.json()
        except httpx.TransportError:
            existing = self.lookup(order_id)
            if existing is not None:
                return existing
            raise
