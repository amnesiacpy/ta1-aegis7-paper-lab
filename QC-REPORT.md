# Release QC Report — TA-1 AEGIS‑7 v0.1.0

**Release date:** 2026-12-25 UTC  
**Public artifact:** `ta1-aegis7-paper-lab`, MIT  
**Validation runtime:** Windows, CPython 3.12.14 in the isolated environment built for the original TA-1 work  
**Test framework:** pytest 9.2.0 (from requirements.txt)

## Results

| Check | Result | Notes |
|---|---|---|
| Original archive baseline | `[PASS]` — 209 passed | Run before removing any modules; establishes the private baseline |
| Sanitized public subset | `[PASS]` — 171 passed | Local run with only public code and synthetic demo configuration; GitHub Actions also passed on Ubuntu Python 3.11 and 3.12 |
| MIT ownership/authorization | `[PASS]` | Explicitly authorized by the owner for this sanitized subset |
| Excluded live/private modules absent | `[PASS]` | Coinbase/Kraken clients, signing, live validation, credentials, LLM, CLI/session/policy files removed |
| Private strategy configuration absent | `[PASS]` | Original `strategy_config.json` removed and gitignored; synthetic demo fixture only |
| Secret/PII keyword scan | `[PASS]` | No matches for local username/host, email, private-key header, GitHub token prefix or AWS key pattern in the staged content |
| Live exchange calls | `[NOT RUN]` | Intentionally excluded; no credentials, no orders |
| Live LLM provider | `[NOT RUN]` | Excluded |
| Live public WebSocket network run | `[NOT RUN]` | Public-release tests are offline; no live-validation claim |
| Profitability/edge validation | `[NOT RUN]` / not claimed | Research software only |

## Public test count reconciliation

The original archive contained 209 tests including exchange adapter, credential,
LLM-policy and session tests. Those test modules were removed together with the
capabilities they covered. Twelve public test modules remain and execute
offline with deterministic venues, mocked transports and local fixtures.

The sanitized suite passed **171 tests**. Two strategy-dependent assertions
were changed to use the clearly labeled synthetic demo weights and synthetic
report-only benchmark; this avoids publishing private parameter values.

## What was removed

- `ta1/coinbase.py`, `ta1/kraken.py`, `ta1/kraken_live_validate.py`,
  `ta1/live_validate.py`, `ta1/credentials.py`, `ta1/llm.py`, `ta1/session.py`,
  `ta1/policy.py`, `ta1/cli.py`, `ta1/__main__.py`
- Their tests: coinbase, kraken, kraken validation, live validation, session,
  rate-limit (imported exchange client), and LLM policy
- Original README/specs/runbooks, deployment status, calibration artifacts,
  live recordings/replay summaries, private strategy config and credential
  environment template

## Residual limitations

- Only Windows CPython 3.12.14 was validated locally; GitHub Actions adds
  Ubuntu Python 3.11/3.12 if available.
- Public WebSocket networking was not exercised.
- This remains research software with no demonstrated edge or live readiness.
- Dependencies are pinned but a dependency lock/hash and SBOM are future work.
