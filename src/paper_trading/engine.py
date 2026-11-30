import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from .models import MANDATES, Snapshot
from .risk import check

D = Decimal

SCHEMA = """
CREATE TABLE IF NOT EXISTS branches (
    slug TEXT PRIMARY KEY, cash TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS positions (
    slug TEXT, symbol TEXT, quantity TEXT NOT NULL, opened TEXT NOT NULL,
    mark TEXT NOT NULL, PRIMARY KEY (slug, symbol)
);
CREATE TABLE IF NOT EXISTS daily_nav (
    slug TEXT, day TEXT, value TEXT NOT NULL, PRIMARY KEY (slug, day)
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, slug TEXT, time TEXT, status TEXT, inputs TEXT, error TEXT
);
CREATE TABLE IF NOT EXISTS decisions (
    id TEXT PRIMARY KEY, run_id TEXT, proposal TEXT, verdict TEXT, reasons TEXT
);
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY, decision_id TEXT, slug TEXT, time TEXT, symbol TEXT,
    side TEXT, quantity TEXT, price TEXT, day_trade INTEGER NOT NULL
);
"""


def recent_weekdays(day, n: int):
    days = []
    while len(days) < n:
        if day.weekday() < 5:
            days.append(day.isoformat())
        day -= timedelta(days=1)
    return days


class Engine:
    def __init__(self, db_path: str, agent, starting_cash: Decimal = D("100000")):
        self.db_path = db_path
        self.agent = agent
        with self.connect() as db:
            db.executescript(SCHEMA)
            db.executemany(
                "INSERT OR IGNORE INTO branches (slug, cash) VALUES (?, ?)",
                [(slug, str(starting_cash * mandate.weight)) for slug, mandate in MANDATES.items()],
            )

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db_path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def read(self, sql: str, params: tuple = ()) -> list[dict]:
        with self.connect() as db:
            return [dict(row) for row in db.execute(sql, params)]

    def branches(self) -> list[dict]:
        with self.connect() as db:
            accounts = db.execute("SELECT * FROM branches").fetchall()
            return [
                {
                    "slug": row["slug"], "name": MANDATES[row["slug"]].name,
                    "weight": str(MANDATES[row["slug"]].weight), "enabled": bool(row["enabled"]),
                    "cash": row["cash"],
                    "nav": str(D(row["cash"]) + sum(q * mark for q, _, mark in
                                                     self.positions(db, row["slug"]).values())),
                }
                for row in accounts
            ]

    def set_enabled(self, slug: str, enabled: bool) -> None:
        with self.connect() as db:
            db.execute("UPDATE branches SET enabled = ? WHERE slug = ?", (enabled, slug))

    @staticmethod
    def positions(db, slug: str) -> dict:
        return {
            row["symbol"]: (D(row["quantity"]), datetime.fromisoformat(row["opened"]), D(row["mark"]))
            for row in db.execute("SELECT * FROM positions WHERE slug = ?", (slug,))
        }

    def run(self, slug: str, snapshot: Snapshot, now: datetime | None = None) -> str:
        now = now or datetime.now(timezone.utc)
        timestamp, day = now.isoformat(), now.date().isoformat()
        run_id = uuid4().hex
        mandate = MANDATES[slug]

        with self.connect() as db:
            branch = db.execute("SELECT * FROM branches WHERE slug = ?", (slug,)).fetchone()
            positions = self.positions(db, slug)
            nav = D(branch["cash"]) + sum(
                q * (snapshot.quotes[s].price if s in snapshot.quotes else mark)
                for s, (q, _, mark) in positions.items()
            )
            inputs = {
                "market": snapshot.model_dump(mode="json"), "nav": str(nav),
                "positions": {s: str(p[0]) for s, p in positions.items()}, "mandate": mandate.name,
            }
            db.execute("INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?)",
                       (run_id, slug, timestamp, "pending", json.dumps(inputs), None))

        if not branch["enabled"]:
            self.finish(run_id, "paused")
            return run_id
        try:
            response = self.agent.propose(mandate, snapshot, nav, positions)
        except Exception as exc:
            # Store the error category without provider payloads or credentials.
            self.finish(run_id, "failed", type(exc).__name__)
            return run_id

        with self.connect() as db:
            # Re-read account state under the write lock before checking and booking a batch.
            db.execute("BEGIN IMMEDIATE")
            branch = db.execute("SELECT * FROM branches WHERE slug = ?", (slug,)).fetchone()
            if not branch["enabled"]:
                db.execute("UPDATE runs SET status = 'paused' WHERE id = ?", (run_id,))
                return run_id
            positions = self.positions(db, slug)
            for symbol, quote in snapshot.quotes.items():
                if symbol in positions:
                    db.execute("UPDATE positions SET mark = ? WHERE slug = ? AND symbol = ?",
                               (str(quote.price), slug, symbol))
            positions = self.positions(db, slug)
            cash = D(branch["cash"])
            nav = cash + sum(q * mark for q, _, mark in positions.values())
            db.execute("INSERT OR IGNORE INTO daily_nav VALUES (?, ?, ?)", (slug, day, str(nav)))
            day_open_nav = D(db.execute("SELECT value FROM daily_nav WHERE slug = ? AND day = ?",
                                       (slug, day)).fetchone()["value"])

            for proposal in response.proposals:
                last = db.execute(
                    "SELECT time FROM orders WHERE slug = ? AND symbol = ? ORDER BY time DESC LIMIT 1",
                    (slug, proposal.symbol),
                ).fetchone()
                days = recent_weekdays(now.date(), 5)
                day_trades = db.execute(
                    "SELECT COUNT(*) FROM orders WHERE day_trade = 1 "
                    "AND substr(time, 1, 10) IN (?, ?, ?, ?, ?)", days,
                ).fetchone()[0]
                reasons = check(
                    proposal, mandate, snapshot, cash=cash, nav=nav, day_open_nav=day_open_nav,
                    positions={s: (p[0], p[1]) for s, p in positions.items()},
                    last_trade=datetime.fromisoformat(last["time"]) if last else None,
                    now=now, day_trades=day_trades,
                )
                decision_id = uuid4().hex
                db.execute("INSERT INTO decisions VALUES (?, ?, ?, ?, ?)",
                           (decision_id, run_id, proposal.model_dump_json(),
                            "rejected" if reasons else "approved", json.dumps(reasons)))
                if reasons:
                    continue
                price = snapshot.quotes[proposal.symbol].price
                cash = self.fill(db, slug, proposal, price, cash, timestamp, now,
                                 decision_id, positions)
                positions = self.positions(db, slug)
            db.execute("UPDATE runs SET status = 'complete' WHERE id = ?", (run_id,))
        return run_id

    def finish(self, run_id: str, status: str, error: str | None = None) -> None:
        with self.connect() as db:
            db.execute("UPDATE runs SET status = ?, error = ? WHERE id = ?", (status, error, run_id))

    @staticmethod
    def fill(db, slug, proposal, price, cash, timestamp, now, decision_id, positions):
        held, opened, _ = positions.get(proposal.symbol, (D(0), now, price))
        is_buy = proposal.side == "buy"
        delta = proposal.quantity if is_buy else -proposal.quantity
        updated = held + delta
        cash -= delta * price
        day_trade = not is_buy and opened.date() == now.date() and "/" not in proposal.symbol
        if updated:
            db.execute("INSERT OR REPLACE INTO positions VALUES (?, ?, ?, ?, ?)",
                       (slug, proposal.symbol, str(updated), opened.isoformat(), str(price)))
        else:
            db.execute("DELETE FROM positions WHERE slug = ? AND symbol = ?", (slug, proposal.symbol))
        db.execute("UPDATE branches SET cash = ? WHERE slug = ?", (str(cash), slug))
        db.execute("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (uuid4().hex, decision_id, slug, timestamp, proposal.symbol, proposal.side,
                    str(proposal.quantity), str(price), int(day_trade)))
        return cash
