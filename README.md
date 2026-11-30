# AI Paper Trading System

A Python reconstruction of the architecture shown in the [Ares Investment project artifact](https://claude.ai/artifact/RXA5FkSmtAYANwLmzdNzC4). Five portfolio mandates get separate cash allocations and proposal inputs. Pydantic validates the proposals, a deterministic risk gate approves or rejects them, and SQLite stores the run, proposal, verdict, and simulated fill.

| Mandate | Allocation | Sample universe |
| --- | ---: | --- |
| Technology | 30% | AAPL, MSFT, NVDA |
| Crypto | 30% | BTC/USD, ETH/USD |
| Energy & Power | 20% | XOM, NEE |
| Pharma & Biotech | 10% | JNJ, MRNA |
| Long-Term Investing | 10% | SPY, VTI |

The gate checks mandate membership, quote availability, equity session status, proposal confidence, cash buffers, order size, position concentration, daily drawdown, cooldowns, holding periods, and a configurable-in-code simulated day-trade budget. Allocation and limits are illustrative simulation settings. The local fills are immediate at the supplied quote.

## Quick start

Requires Python 3.11 or newer.

```sh
python -m pip install -e .
paper-trading demo
PAPER_ADMIN_TOKEN=local-demo-token paper-trading serve
```

Open the dashboard at `http://127.0.0.1:8000` and the API explorer at `http://127.0.0.1:8000/docs`. Start a Technology agent turn from the API explorer or from a second terminal:

```sh
curl -X POST http://127.0.0.1:8000/branches/technology/run \
  -H 'X-Admin-Token: local-demo-token' \
  -H 'Content-Type: application/json' \
  -d '{}'
```

The default agent is deterministic and uses synthetic quotes. To try an external model, set `PAPER_AGENT_ENDPOINT` to a chat-completions endpoint that supports JSON object responses and set `PAPER_AGENT_MODEL` and `PAPER_AGENT_API_KEY`. That provider receives mandate inputs, quotes, headlines, and position context. The risk gate still evaluates every proposal. Supply a custom snapshot in the run request to use your own quotes and headlines.

The REST API exposes branches, run inputs, decisions, orders, and daily NAV. A branch can be enabled or paused with its status endpoint. Keep the development server on localhost, as the read endpoints expose the simulated portfolio and run inputs.

## Historical replay

Supply a CSV with columns `timestamp,symbol,price,change_pct`. Example:

```csv
timestamp,symbol,price,change_pct
2026-01-05T15:00:00Z,AAPL,190,1.5
2026-01-06T15:00:00Z,AAPL,193,1.58
```

Run `paper-trading backtest quotes.csv` to replay the quotes in timestamp order. Replay uses an isolated ledger and reports final marked equity and filled order count.

## Broker adapter

The source includes an HTTPX Alpaca paper-order adapter with client order IDs and order lookup after transport errors. The local engine uses its simulated ledger. Live market feeds, scheduled model invocations, broker reconciliation into the ledger, and the original backend are outside this reconstruction.

## Tests

```sh
python -m unittest discover -s tests -v
```
