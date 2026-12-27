# TA-1 AEGIS-7 — Public Paper Demo (Render)

**Deployment posture: public read-only API; PAPER_SIMULATED only.** The process reads Kraken public Spot ticker data without API keys. All positions, fills, PnL, and equity are simulated. It is not connected to a Kraken account, Kraken UAT/demo, or live execution.

## Public endpoints

- `/` — service/mode summary
- `/health` — `warming_up` until a ticker poll succeeds; includes last tick age and halt state
- `/api/mode` — authoritative `{mode, simulated, venue, read_only}` mode response
- `/api/state` — simulated account and positions
- `/api/cvar` — illustrative historical CVaR estimates from the in-memory price window
- `/api/audit/tail?n=100` — most recent hash-chained audit records (maximum 200)

`POST /api/exec`, `/api/kill`, and `/api/resume` deliberately return HTTP 403 in this public build. They are not operator controls and cannot be enabled by an environment flag. No private Kraken endpoints, credentials, or order APIs are included.

## Render deployment

1. Create a GitHub repository and upload the contents of this directory to its root (not the enclosing ZIP directory).
2. In Render, choose **New → Blueprint**, connect the repository, and apply `render.yaml`.
3. The Blueprint selects the paid `starter` web-service plan and attaches a 1 GB persistent disk at `/data`. This is intentional: Render Free web services cannot attach persistent disks and their local files are ephemeral. The disk is single-instance and prevents zero-downtime deploys; keep one instance.
4. Wait for deploy completion. Open `/health`; do not call it online until the response shows `status: ok` and a recent `last_tick_age_s`.
5. Check `/api/mode` and confirm `PAPER_SIMULATED`, `simulated: true`, `venue: PAPER_SIMULATED`, and `read_only: true`.

No secrets or API keys are required. Do not add Kraken credentials to this public service.

## Audit ledger

The JSONL ledger is append-only and hash chained. Each record includes a monotonically increasing sequence, wall-clock timestamp, monotonic timestamp, `prev_hash`, and SHA-256 `hash`. On startup the service verifies the existing chain and restores the kill-switch state from `kill_switch`/`resume` events. A corrupt chain halts the simulator and prevents further ledger writes. Audit-write failures also halt paper execution.

Verify an exported ledger locally:

```bash
python verifier.py /path/to/audit.jsonl
```

The verifier is independent of FastAPI and checks sequence continuity, links, and record hashes. Hash chaining detects alteration of the exported file; it does not prove that the operator's source events were truthful or prevent deletion of the entire file.

## Important limitations

- The simulated account/positions and price history are in-memory and reset on process restart; only the audit ledger and persisted halt/resume history survive via the disk. This is a demo, not a durable portfolio accounting system.
- CVaR is illustrative and based on the process-local sampled price history, not a calibrated risk model.
- The 5/20 SMA crossover is illustrative, not evidence of a validated trading edge.
- Kraken public market data can be delayed, unavailable, or returned under alternate pair names. A warming-up or stale feed is not a successful live demo.
- The public dashboard/API is intentionally read-only. No public endpoint can submit even simulated manual orders or control the kill switch.

## Local run

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
AEGIS_AUDIT_PATH=./audit.jsonl uvicorn main:app --host 127.0.0.1 --port 8000
```
