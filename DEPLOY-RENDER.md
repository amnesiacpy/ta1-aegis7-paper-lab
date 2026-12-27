# TA-1 AEGIS-7 v0.5.2 public paper demo on Render

This package keeps the v0.5.2 research engine as its source of truth. The v0.5.1 Kraken public measurement collector and analyzer are included in that engine; their source, audit module, and measurement test are byte-identical to the v0.5.1 release.

The hosted service is a public read-only viewer. It reads unauthenticated Kraken Spot tickers and exposes paper-mode, measurement, and audit status. It does not run the strategy, create simulated fills, keep simulated portfolio state, connect to a Kraken account, or submit orders. The offline synthetic paper simulator remains available through the v0.5.2 CLI.

## Render configuration

The settings below describe the desired `render.yaml` Blueprint. They do not describe the
currently deployed services: Render currently reports both public services on Free with no
persistent disk. See `RENDER-DEPLOYMENT-REPORT.md` and `docs/LIVE-READINESS-STATUS.md` for
the latest checked deployment state. Applying the paid plan and disk is a separate
infrastructure change and has not been done.

- Python web service on the paid Starter plan.
- One service instance and one Gunicorn worker.
- A 1 GB persistent disk mounted at `/data`.
- The engine's SHA-256 JSONL audit chain at `/data/audit.jsonl`.
- Health check at `/health`.
- No exchange credentials or secrets.

The single instance and single worker keep one process as the audit writer. Persistent disks do not support scaling a service to multiple instances, and Render stops the old instance before a disk-backed redeploy starts the new one. Expect a short service interruption during redeploys.

## Public routes

| Route | Behavior |
| --- | --- |
| `/` | Dashboard |
| `/health` | Process and audit-chain health |
| `/api/mode` | `PAPER_SIMULATED`, public and read-only posture |
| `/api/state` | Public ticker state and explicit `not_running` strategy/portfolio state |
| `/api/cvar` | Historical measurements from a configured v0.5.1 `measurements.json`, or an explicit unavailable result when no dataset exists |
| `/api/audit/tail` | Verified tail of the v0.5.2 core audit chain |

`/api/exec`, `/api/kill`, and `/api/resume` return HTTP 403. Every method other than GET and HEAD returns HTTP 403. The dashboard and API use security headers and do not accept account data.

## Audit format and verification

The adapter calls `ta1.audit.AuditLog`, `read_records`, and `verify_records` from v0.5.2. It does not add a second audit schema. Startup verifies the existing ledger before appending a service-start record; every GET or HEAD request verifies the full chain before returning data. A corrupt ledger fails closed with HTTP 503.

Run the standalone verifier locally with:

```bash
python verifier.py audit.jsonl
```

On Render, the file is `/data/audit.jsonl`. The on-disk format is JSONL and the engine's normal `python -m ta1 verify-audit /data/audit.jsonl` command is also available.

The ledger records service starts because the hosted strategy is not running. It is not a record of paper fills or strategy decisions. Existing files from a different v0.7.0 ledger format are not imported; begin with a new `/data/audit.jsonl` for this engine version.

## Local checks

From the repository root:

```bash
python -m pip install -e ".[test]" -r requirements-render.txt
python -m pytest
python -m ta1 doctor
python -m ta1 demo --output-dir work/aegis7-demo-run
python verifier.py work/aegis7-demo-run/audit.jsonl
```

The synthetic demo writes a labeled local artifact and does not call Kraken. The Render app's external Kraken feed must be checked after deployment. `/api/cvar` has no observed market results until a real v0.5.1 collector run and analysis output are supplied.

## Publish after validation

1. Add the contents of this package directory to the intended GitHub repository root or a dedicated branch.
2. Confirm `render.yaml` is present at that repository root.
3. Connect the repository in Render Blueprints and review the paid Starter service plus disk before applying the Blueprint.
4. After the service is live, check `/health` for `status: ok`, then `/api/state` for a fresh Kraken `observedAt` timestamp.

The public service is online only after the deployed endpoint passes those checks. A local test does not establish external Kraken connectivity.
