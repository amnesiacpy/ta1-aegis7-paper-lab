# Deploy TA-1 AEGIS-7 to Render

## Before you start

- You need a GitHub repository connected to your Render account.
- The repository root must contain `render.yaml`, `Dockerfile`, `main.py`, `requirements.txt`, `verifier.py`, and the `static/` directory.
- No Kraken credentials or environment secrets are needed or permitted for this public paper demo.

## GitHub

Create an empty repository (for example, `aegis7-public-paper-demo`). Extract this ZIP and push the *contents* of `AEGIS7-render-public/` to the repository root. Do not push the enclosing folder as an extra nested directory.

## Render Blueprint

1. Open the Render Dashboard and choose **New → Blueprint**.
2. Connect the GitHub repository and select the branch containing `render.yaml`.
3. Review the Blueprint before applying it. It creates one Docker web service named `aegis7-public-paper-demo`, selects `starter`, and attaches a 1 GB disk at `/data`.
4. Apply the Blueprint and wait for the first deploy to finish.
5. Open the service URL. The dashboard should show the `PAPER_SIMULATED` public-read-only banner.
6. Confirm `/api/mode` returns `mode=PAPER_SIMULATED`, `simulated=true`, `venue=PAPER_SIMULATED`, and `read_only=true`.
7. Confirm `/health` eventually returns `status=ok` and a recent `last_tick_age_s`. A fresh instance can report `warming_up` while it waits for its first successful Kraken public ticker poll.

## Deployment constraints

- Keep exactly one service instance while using the attached disk. Render persistent disks are single-instance and prevent zero-downtime deploys.
- Free web services cannot attach persistent disks. The selected Starter plan is intentional so the append-only ledger survives restarts and deploys.
- The process uses one shared public ticker poller at a 15-second interval; visitor requests do not fan out to Kraken.
- Public POST routes `/api/exec`, `/api/kill`, and `/api/resume` return HTTP 403.
- Do not set API keys, switch mode, or expose a Kraken private/UAT process in this public service.

## Post-deploy checks

```bash
curl -fsS https://YOUR-SERVICE.onrender.com/health
curl -fsS https://YOUR-SERVICE.onrender.com/api/mode
curl -i -X POST https://YOUR-SERVICE.onrender.com/api/exec
```

The POST check should return `403 Forbidden`. Download the audit tail from `/api/audit/tail?n=200`; if you export the full `/data/audit.jsonl` through an authorized operator workflow, verify it with `python verifier.py audit.jsonl`.
