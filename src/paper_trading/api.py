import json
import os
import secrets
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .agents import ChatAgent, DemoAgent, demo_snapshot
from .engine import Engine
from .models import MANDATES, RunRequest


class BranchStatus(BaseModel):
    enabled: bool


def create_app(db_path: str | None = None) -> FastAPI:
    app = FastAPI(title="AI Paper Trading System")
    agent = ChatAgent() if os.getenv("PAPER_AGENT_ENDPOINT") else DemoAgent()
    engine = Engine(db_path or os.getenv("PAPER_DB_PATH", "paper_trading.sqlite3"), agent)

    def authorize(admin_token: Annotated[str | None, Header(alias="X-Admin-Token")] = None):
        expected = os.getenv("PAPER_ADMIN_TOKEN")
        if not expected or not secrets.compare_digest(admin_token or "", expected):
            raise HTTPException(403, "A matching PAPER_ADMIN_TOKEN is required for mutations.")

    def validate_branch(slug: str):
        if slug not in MANDATES:
            raise HTTPException(404, "Unknown branch")

    @app.get("/", response_class=HTMLResponse)
    def dashboard():
        return Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8")

    @app.get("/branches")
    def branches():
        return engine.branches()

    @app.get("/branches/{slug}")
    def branch(slug: str):
        validate_branch(slug)
        return next(row for row in engine.branches() if row["slug"] == slug)

    @app.post("/branches/{slug}/run", dependencies=[Depends(authorize)])
    def run_branch(slug: str, request: RunRequest):
        validate_branch(slug)
        run_id = engine.run(slug, request.snapshot or demo_snapshot())
        result = engine.read("SELECT id, slug, status, error FROM runs WHERE id = ?", (run_id,))
        return result[0]

    @app.post("/branches/{slug}/status", dependencies=[Depends(authorize)])
    def status(slug: str, request: BranchStatus):
        validate_branch(slug)
        engine.set_enabled(slug, request.enabled)
        return branch(slug)

    @app.get("/runs")
    def runs():
        return engine.read("SELECT id, slug, time, status, error FROM runs ORDER BY time DESC LIMIT 100")

    @app.get("/runs/{run_id}/inputs")
    def inputs(run_id: str):
        rows = engine.read("SELECT inputs FROM runs WHERE id = ?", (run_id,))
        if not rows:
            raise HTTPException(404, "Unknown run")
        return json.loads(rows[0]["inputs"])

    @app.get("/decisions")
    def decisions():
        rows = engine.read("SELECT * FROM decisions ORDER BY rowid DESC LIMIT 100")
        for row in rows:
            row["proposal"] = json.loads(row["proposal"])
            row["reasons"] = json.loads(row["reasons"])
        return rows

    @app.get("/orders")
    def orders():
        return engine.read("SELECT * FROM orders ORDER BY time DESC LIMIT 100")

    @app.get("/performance")
    def performance():
        return engine.read("SELECT * FROM daily_nav ORDER BY day DESC, slug LIMIT 150")

    return app
