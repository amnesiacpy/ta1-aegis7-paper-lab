# TA-1 AEGIS-7 — Public Deploy Blueprint (Render-first)

This is the repo layout + render.yaml + Dockerfile to get the paper-mode
service onto a public HTTPS URL. You push; you connect your own Render
account. Nothing here claims it's live until the URL answers.

---

## Repo layout

```
aegis7/
├── main.py                 # from the paper-mode skeleton
├── requirements.txt
├── Dockerfile
├── render.yaml
├── README.md
└── verifier.py             # (optional) audit hash-chain checker
```

### requirements.txt
```
fastapi>=0.110
uvicorn[standard]>=0.29
httpx>=0.27
```

### Dockerfile
```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV AEGIS_AUDIT_PATH=/data/audit.jsonl
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
```

### render.yaml
```yaml
services:
  - type: web
    name: aegis7-demo
    runtime: docker
    plan: free
    healthCheckPath: /health
    autoDeploy: true
    envVars:
      - key: AEGIS_SYMBOLS
        value: XXBTZUSD,ETHUSD
      - key: AEGIS_EQUITY
        value: "100000"
      - key: AEGIS_POLL_SECONDS
        value: "15"
      - key: AEGIS_AUDIT_PATH
        value: /data/audit.jsonl
      - key: AEGIS_ENABLE_UAT
        value: "0"
    disk:
      name: aegis-data
      mountPath: /data
      sizeGB: 1
```

Notes:
- `plan: free` + a disk is a conflict on Render's free tier in many accounts;
  if the disk is refused, drop `disk:` and accept that the ledger resets on
  redeploy — or move to the paid starter. The app should treat a missing
  `/data` dir gracefully (the skeleton catches `OSError` and halts trading
  rather than silently continuing).
- `AEGIS_POLL_SECONDS=15` on a public instance keeps you well under Kraken's
  public ticker rate limit, with one shared poller for all visitors.
- `--proxy-headers` so the app sees the real client IP behind Render's proxy
  (useful for rate limiting later).
- Healthcheck on `/health` — Render will restart a container that stops
  answering, which is what you want for a "continuously accessible" claim.

### Public-exposure posture
Ship the public deployment **read-only**:
- Keep `/api/exec`, `/api/kill`, `/api/resume` behind an env flag
  (`AEGIS_PUBLIC_READONLY=1`) that returns 403 unless disabled.
- The public surface: `/`, `/health`, `/api/state`, `/api/cvar`,
  `/api/audit/tail`.
- Add a thin `GET /api/mode` that returns just `{mode, simulated, venue}` so
  the front-end banner is driven by the API, not a template variable.

### Render setup steps (your account, your click)
1. Push the repo to GitHub.
2. Render → New → Blueprint → point at the repo → accepts `render.yaml`.
3. Add any secrets in the Render dashboard → Environment (none needed for
   paper mode; never commit a `.env`).
4. Wait for the first deploy; hit `https://<name>.onrender.com/health` and
   confirm `"mode": "PAPER_SIMULATED"` and a fresh `last_tick_age_s`.
5. Only when that responds do you call it "online."

### Health semantics (for the "continuously accessible" claim)
`/health` returns `warming_up` until the first ticker poll succeeds. A monitor
that treats `warming_up` as down will flap on cold start; a monitor that treats
a stale `last_tick_age_s` (> 3× poll interval) as down is the one you want.
