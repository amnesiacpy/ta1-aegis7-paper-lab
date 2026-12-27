# Integration test results — AEGIS-7 Render public paper demo

Generated 2026-12-27 (local, Windows). Read-only PAPER_SIMULATED deployment.
No exchange account, no UAT credentials, no live orders, no public URL yet.

## Source-of-truth reconciliation

The earlier premise referenced a "v0.5.2" engine that does not exist in the
artifact set. Actual files and roles:

| Artifact | Version | Role |
|---|---|---|
| ta1-aegis7-paper-lab-main.zip | 0.4.3 | base public research lab |
| v0.5.0 | 0.5.0 | engine + quant/Kraken modules |
| v0.5.1 | 0.5.1 | engine + Kraken measurement tools |
| v0.6.0 | render demo | older webapp.py public layer |
| v0.7.0 | render paper layer | main.py + verifier.py + static + Dockerfile + render.yaml (this package) |

Engine/measurement source of truth: **v0.5.1**. Public Render layer: **v0.7.0**.

## What this package is

Self-contained FastAPI paper demo. It does NOT import the ta1 research engine;
it runs its own lightweight momentum signal (SMA 5/20), illustrative CVaR, paper
fills, and a hash-chained audit ledger. The v0.5.1 measurement harness
(correlation, covariance, VaR, expected shortfall, drawdown, walk-forward) is a
separate offline pipeline and is not surfaced by this dashboard in this version.

## Verification performed locally

- v0.7.0 audit-chain verifier: synthetic 4-record ledger verified; chain head matched.
- Tamper test: a modified record was correctly rejected (`hash mismatch`).
- `python -m py_compile main.py verifier.py`: passed.
- v0.5.1 engine/measurement test suite: full run passed (exit 0).
- Security controls confirmed by inspection:
  - POST /api/exec, /api/kill, /api/resume return HTTP 403.
  - Read-only GET surface: /, /health, /api/mode, /api/state, /api/cvar, /api/audit/tail, /api/info.
  - PAPER_SIMULATED mode hard-coded; AEGIS_ENABLE_UAT=0; security headers present.
  - Kill switch persisted to the ledger and restored on startup.

## Fixes applied to this package

- render.yaml: AEGIS_SYMBOLS now `XXBTZUSD,ETHUSD,SOLUSD` (adds SOL to match measurement coverage).
- main.py: FastAPI version string corrected to `0.7.0-public-paper`.

## Known boundaries (do not silently merge)

- **Two audit formats coexist.** This web layer uses its own JSONL chain
  (`seq`, `prev_hash`, `hash = sha256(prev_hash + canonical(record))`). The ta1
  engine's `audit.py` uses a different record schema. They are separate by design;
  a future engine-backed deployment must call ONE authoritative format.
- **Dashboard does not run the research engine.** It is a read-only viewer with
  an illustrative strategy. Real measurement results (v0.5.1) remain offline.
- **No Kraken UAT/live connectivity.** Kraken's current Futures API testing
  requires onboarding/qualification; no UAT environment or credentials are
  provisioned. `AEGIS_ENABLE_UAT` is 0.

## To go live (requires the owner)

1. Create/push a GitHub repository containing this folder's contents at its root.
2. Connect Render Blueprint to that repository and apply render.yaml.
3. Use the Starter plan with the 1 GB disk at /data (Free cannot attach disks;
   single instance while using the disk).
4. Confirm `https://<name>.onrender.com/health` returns status ok and a fresh
   `last_tick_age_s` before describing the service as online.
5. Confirm the external Kraken public ticker feed resolves from Render (post-deploy check).
