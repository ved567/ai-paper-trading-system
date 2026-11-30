import os
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from paper_trading.agents import demo_snapshot
from paper_trading.api import create_app
from paper_trading.broker import AlpacaPaperBroker
from paper_trading.cli import replay
from paper_trading.engine import Engine
from paper_trading.models import AgentResponse, MANDATES, Proposal


def proposal(symbol="AAPL", quantity="1"):
    return Proposal(symbol=symbol, side="buy", quantity=quantity, confidence=".8",
                    stop_loss_pct="3", thesis="An example proposal in a controlled test.")


class FixedAgent:
    def propose(self, mandate, snapshot, nav, positions):
        return AgentResponse(proposals=[proposal("BTC/USD"), proposal(quantity="100"), proposal()])


class ProjectTests(unittest.TestCase):
    def test_gate_persists_rejections_and_books_only_approved_order(self):
        with tempfile.TemporaryDirectory() as temp:
            engine = Engine(str(Path(temp) / "test.sqlite3"), FixedAgent())
            run_id = engine.run("technology", demo_snapshot())
            decisions = engine.read("SELECT * FROM decisions WHERE run_id = ? ORDER BY rowid", (run_id,))
            self.assertEqual([row["verdict"] for row in decisions], ["rejected", "rejected", "approved"])
            self.assertIn("outside mandate", decisions[0]["reasons"])
            self.assertIn("order exceeds", decisions[1]["reasons"])
            self.assertEqual([row["symbol"] for row in engine.read("SELECT * FROM orders")], ["AAPL"])
            self.assertEqual(Decimal(engine.branches()[0]["cash"]), Decimal("29810"))

    def test_dashboard_run_and_pause(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(
            os.environ, {"PAPER_ADMIN_TOKEN": "test-token", "PAPER_AGENT_ENDPOINT": ""}
        ):
            app = create_app(str(Path(temp) / "test.sqlite3"))
            with TestClient(app) as client:
                self.assertIn("Portfolio allocation", client.get("/").text)
                self.assertEqual(len(client.get("/branches").json()), len(MANDATES))
                path = "/branches/technology"
                self.assertEqual(client.post(path + "/run", json={}).status_code, 403)
                headers = {"X-Admin-Token": "test-token"}
                run = client.post(path + "/run", headers=headers, json={}).json()
                self.assertEqual(run["status"], "complete")
                self.assertIn("NVDA", client.get(f"/runs/{run['id']}/inputs").json()["market"]["quotes"])
                self.assertEqual(len(client.get("/orders").json()), 1)
                response = client.post(path + "/status", headers=headers, json={"enabled": False})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(client.post(path + "/run", headers=headers, json={}).json()["status"], "paused")
                self.assertEqual(len(client.get("/orders").json()), 1)

    def test_history_replays_in_order(self):
        with tempfile.TemporaryDirectory() as temp:
            history = Path(temp) / "quotes.csv"
            history.write_text(
                "timestamp,symbol,price,change_pct\n"
                "2026-01-06T15:00:00Z,AAPL,200,2\n"
                "2026-01-05T15:00:00Z,AAPL,190,2\n", encoding="utf-8"
            )
            report = replay(history)
        self.assertEqual(report["snapshots"], 2)
        self.assertEqual(report["filled_orders"], 1)
        self.assertGreater(Decimal(report["branches"][0]["nav"]), Decimal("30000"))

    def test_paper_broker_recovers_order_after_transport_error(self):
        requests = []

        def handler(request):
            requests.append(request)
            if request.method == "POST":
                raise httpx.ReadTimeout("response lost")
            self.assertEqual(request.url.params["client_order_id"], "order-id")
            return httpx.Response(200, json={"id": "broker-id"})

        broker = AlpacaPaperBroker("test-key", "test-secret")
        broker.close()
        with httpx.Client(base_url="https://paper-api.alpaca.markets/v2",
                          transport=httpx.MockTransport(handler)) as client:
            broker.client = client
            self.assertEqual(broker.submit(proposal(), "order-id")["id"], "broker-id")
        self.assertEqual([request.method for request in requests], ["POST", "GET"])
        self.assertEqual(requests[1].url.path, "/v2/orders:by_client_order_id")
