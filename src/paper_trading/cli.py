import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from .agents import DemoAgent, demo_snapshot
from .api import create_app
from .engine import Engine
from .models import MANDATES, Quote, Snapshot


def replay(path: Path):
    snapshots: dict[datetime, dict[str, Quote]] = {}
    with path.open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            timestamp = datetime.fromisoformat(row["timestamp"])
            timestamp = (timestamp.replace(tzinfo=timezone.utc) if timestamp.tzinfo is None
                         else timestamp.astimezone(timezone.utc))
            snapshots.setdefault(timestamp, {})[row["symbol"]] = Quote(
                price=row["price"], change_pct=row["change_pct"]
            )
    if not snapshots:
        raise ValueError("The history CSV must contain at least one quote.")
    with TemporaryDirectory() as temp:
        engine = Engine(str(Path(temp) / "replay.sqlite3"), DemoAgent())
        for timestamp, quotes in sorted(snapshots.items()):
            snapshot = Snapshot(quotes=quotes)
            for slug in MANDATES:
                engine.run(slug, snapshot, timestamp)
        return {"snapshots": len(snapshots), "branches": engine.branches(),
                "filled_orders": engine.read("SELECT COUNT(*) AS count FROM orders")[0]["count"]}


def main():
    parser = argparse.ArgumentParser(description="AI Paper Trading System")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="Start the local dashboard and API")
    serve.add_argument("--port", type=int, default=8000)
    commands.add_parser("demo", help="Run all five agents against synthetic quotes")
    backtest = commands.add_parser("backtest", help="Replay historical quotes from CSV")
    backtest.add_argument("csv", type=Path)
    args = parser.parse_args()

    if args.command == "serve":
        uvicorn.run(create_app(), host="127.0.0.1", port=args.port)
    elif args.command == "backtest":
        print(json.dumps(replay(args.csv), indent=2))
    else:
        with TemporaryDirectory() as temp:
            engine = Engine(str(Path(temp) / "demo.sqlite3"), DemoAgent())
            for slug in MANDATES:
                engine.run(slug, demo_snapshot())
            print(json.dumps({
                "branches": engine.branches(),
                "orders": engine.read("SELECT * FROM orders"),
            }, indent=2))
