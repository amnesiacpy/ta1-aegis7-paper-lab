# TA-1 AEGIS-7 v0.5.2 Render integration report

## Source and API audit

- The selected research engine is v0.5.2, confirmed by `pyproject.toml`, `ta1.__version__`, and package metadata in the locally available source bundle.
- The v0.5.1 Kraken public measurement collector, analyzer, README, measurement test, and `ta1/audit.py` match the corresponding v0.5.2 files byte for byte. The measurement implementation is vendored; no separate v0.5.1 dependency is required.
- The v0.4.3 and v0.5.2 `ta1/audit.py` files also match byte for byte. v0.5.2 retains `AuditLog`, `verify_records`, `read_records`, `anchor_audit`, and `verify_anchor`.
- The v0.5.2 CLI exposes `doctor`, `demo`, `replay`, and `verify-audit`. The web layer does not call an engine execution command.
- There is no FastAPI factory in the research engine. The Render wrapper is WSGI and runs under one Gunicorn worker.
- The available v0.6.0 bundle's web shell was a public ticker viewer. It was replaced with the required routes and the v0.5.2 audit API; its separate ledger format was not reused.
- The earlier v0.4.3 Render adapter ZIP was not present among the local source files, so no claim is made that its wrapper code was directly diffed. Engine CLI and audit entry points were checked directly.

## Public service boundary

The service is labeled `PAPER_SIMULATED`, public, and read-only. The hosted strategy and portfolio are explicitly `not_running`; the API does not fabricate positions, fills, equity, or risk estimates. The web process reads only the public Kraken Spot ticker. It does not configure exchange credentials or access private Spot or Futures endpoints.

- GET/HEAD: `/`, `/health`, `/api/mode`, `/api/state`, `/api/cvar`, `/api/audit/tail`.
- HTTP 403: `/api/exec`, `/api/kill`, `/api/resume`, and every non-GET/HEAD method.
- `/api/cvar` returns descriptive measurements only when a v0.5.1 analyzer output file is configured. No such market dataset is bundled, so the default response is explicitly unavailable rather than fabricated.
- `/data/audit.jsonl` uses the v0.5.2 JSONL SHA-256 chain. Startup and every GET/HEAD request verify it. Tampering causes HTTP 503; the standalone verifier and the core CLI reject the altered record.

## Validation

Tested on Python 3.12.10 with the package's pinned `websockets==17.4` and `pytest==9.2.0` dependencies.

| Gate | Result |
| --- | --- |
| Original v0.5.2 test suite | 202 passed |
| New Render adapter tests | 9 passed |
| Full integrated suite | 211 passed |
| v0.5.1 measurement tests from the separate v0.5.1 source archive | 2 passed |
| Python compilation | Passed |
| `python -m ta1 doctor` | Passed; static posture, live trading false, derivatives false, no network used |
| Offline synthetic paper demo | Passed; one synthetic trade, six valid audit records, no network used |
| Standalone `verifier.py` and core `verify-audit` on the demo ledger | Both passed |
| Tampered audit record | Rejected; public health returned HTTP 503 |
| Read-only API and route restrictions | Passed; data routes HTTP 200, prohibited routes and non-GET/HEAD methods HTTP 403 |
| Render Blueprint JSON Schema validation | Passed against Render's current schema |
| Packaged ZIP integrity and extracted-package suite | ZIP integrity passed; all 211 tests passed again from the extracted ZIP |

The Render CLI was not installed, so the Blueprint was schema-validated but not checked with `render blueprints validate` or a Render remote plan.

## Render configuration

`render.yaml` specifies the paid Starter plan, one instance, one Gunicorn worker, a 1 GB disk mounted at `/data`, and a health check at `/health`. The current Render specification confirms the `starter` plan name and disk fields. Render documents that a disk-backed service cannot scale to multiple instances and that redeploys briefly stop the existing instance before starting its replacement.

## Deployment state and limits

The v0.5.2 integration is published on the public branch `render-v0.5.2`; the repository's `main` remains v0.4.3. No Render service has been created or deployed. No Blueprint sync or plan has been created, and no public URL exists. This branch provides the read-only paper viewer only; the hosted strategy is not running and the release is not approved for live orders.

The external Kraken feed was not verified from this environment. After deployment, verify `/health` reports `status: ok` and `/api/state` has a fresh `market.observedAt` timestamp before calling the service online.
