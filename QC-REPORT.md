# Release QC Report — TA-1 AEGIS‑7 v0.5.2

**Release date:** 2026-12-26 UTC  
**Public artifact:** `ta1-aegis7-paper-lab`, MIT  
**Validation runtime:** Windows, CPython 3.12.14 in the isolated environment built for the original TA-1 work  
**Test framework:** pytest 9.2.0 (from requirements.txt)

## Results

| Check | Result | Notes |
|---|---|---|
| Original archive baseline | `[PASS]` — 209 passed | Run before removing any modules; establishes the private baseline |
| Sanitized public subset v0.4.3 | `[PASS]` — 186 passed | Historical baseline |
| Integrated research release v0.5.0 | `[PASS]` — 191 passed | Includes Bayesian portfolio math, covariance shrinkage, constrained allocator, Kraken public-data boundary and fail-closed order-gateway tests |
| Kraken private trading | `[NOT IMPLEMENTED]` | No private auth, signing, order submission/cancel, or live validation |
| MIT ownership/authorization | `[PASS]` | Explicitly authorized by the owner for this sanitized subset |
| Excluded live/private modules absent | `[PASS]` | Private Coinbase/Kraken clients, signing, live validation, credentials, LLM, CLI/session/policy files removed; v0.5.0 adds read-only public Spot ticker access |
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

Version 0.1.0 passed 171 tests locally and in hosted CI. Version 0.2.0 adds
seven offline CLI/fail-closed tests and passes **178 tests** locally.
Version 0.2.1 fixes wheel data packaging and adds one parity test: **179 passed**.
Version 0.3.0 adds an offline synthetic simulated-execution demo and overwrite
refusal tests: **181 passed**. Manual smoke: demo wrote a six-row valid audit
and `verify-audit` returned `ok=true`, `mutated=false`.
Version 0.4.0 adds the offline recorded-event replay CLI and one test covering
determinism, input immutability and exclusive output: **182 passed**.
Version 0.4.1 adds two replay failure-path tests (permissive error reporting,
strict no-output fail-closed, missing input): **184 passed**.
Version 0.4.2 adds a bundled hand-written synthetic fixture and reproducibility
test: **185 passed**.
Version 0.4.3 adds automated release-version/docs consistency checks: **186 passed**.
Version 0.5.0 adds five tests for Bayesian edge estimation, covariance shrinkage, constrained allocation and Kraken guardrails: **191 passed**.
Two strategy-dependent assertions
were changed to use the clearly labeled synthetic demo weights and synthetic
report-only benchmark; this avoids publishing private parameter values.

## What was removed

- `ta1/coinbase.py`, `ta1/kraken_private.py`, `ta1/kraken_live_validate.py`,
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
- The restored CLI intentionally supports only `doctor` and read-only
  `verify-audit`; it does not place orders or contact a network.
- `demo` is deterministic in its simulated entry/stop-exit business result, but
  audit timestamps/hashes naturally vary between runs. It contacts no venue.
- `replay` runs only the offline paper harness on caller-supplied events. A
  zero-error replay proves the harness processed the input; it does not validate
  the provenance or truth of recorded market data.
- Wheel install smoke: `[PASS — LOCAL]` built `ta1_aegis7_paper_lab-0.2.1-py3-none-any.whl`,
  installed into a clean target, ran `python -m ta1 doctor` outside the source
  checkout: version 0.2.1, `ok=true`, network unused; packaged config present at
  `ta1/data/risk_config.json`. Hosted wheel job: `[PASS]` — GitHub Actions run
  `51892989101`, Python 3.12 job "Build and validate installed wheel" succeeded;
  Python 3.11 tests also succeeded.
  Version 0.3.0 local wheel: `ta1_aegis7_paper_lab-0.3.0-py3-none-any.whl`
  (116302 bytes) installed cleanly; from outside the checkout, installed
  `doctor` returned `ok=true`, `demo` produced `entry_status=filled`, one
  closed stop position, six valid audit rows, `network_used=false`, and
  `verify-audit` returned `ok=true`, `mutated=false`. Hosted CI on release
  commit `2739fe9`: both Python 3.11 and 3.12 test jobs succeeded; Python 3.12
  built the wheel and passed the outside-checkout installed `doctor` smoke.
  Version 0.4.0 local wheel: `ta1_aegis7_paper_lab-0.4.0-py3-none-any.whl`
  (117148 bytes) installed cleanly. From outside checkout, installed `replay`
  processed 3 synthetic events, 0 errors/fills, `ok=true`, `network_used=false`,
  `input_mutated=false`; two independent outputs were byte-identical and input
  SHA-256 was unchanged. Hosted CI on release commit `cf9502b`: Python 3.11 and
  3.12 tests succeeded; the Python 3.12 installed-wheel validation succeeded.
  Version 0.4.1 local wheel `ta1_aegis7_paper_lab-0.4.1-py3-none-any.whl`
  (117144 bytes) installed cleanly; installed `--version` returned 0.4.1 and
  installed `doctor` returned `ok=true`, `network_used=false`. Hosted CI on
  release commit `e9760c2`: Python 3.11/3.12 tests and Python 3.12 installed-wheel
  validation all succeeded.
  Version 0.4.2 local wheel `ta1_aegis7_paper_lab-0.4.2-py3-none-any.whl`
  (117248 bytes) installed cleanly; installed CLI replayed the bundled five-event
  fixture: `ok=true`, five events, zero fills/errors. Hosted CI on release commit
  `a23f051`: Python 3.11/3.12 tests and Python 3.12 installed-wheel validation
  succeeded.
  Version 0.4.3 local wheel `ta1_aegis7_paper_lab-0.4.3-py3-none-any.whl`
  (117245 bytes) installed cleanly; installed `--version` returned 0.4.3 and
  installed `doctor` returned `ok=true`, `network_used=false`. Hosted CI on
  release commit `860f310`: Python 3.11/3.12 tests and Python 3.12 installed-wheel
  validation succeeded.
- Post-release documentation commit `168d64d` added the public pre-live
  validation gate and linked it from README/ROADMAP. Local tests exited0,
  redaction scan clean, and hosted `aegis7-public-ci` succeeded. No runtime or
  trading behavior changed.
- Pre-live evidence update `efefa9d` recorded the private, credential-isolated
  bounded public-feed shadow observation (177 decisions, zero entries/fills,
  valid audit) and its limits. An independent read-only `verify-audit --path`
  run returned exit0 with `ok=true` and `errors=[]` over the four-record shadow
  chain. Hosted `aegis7-public-ci` succeeded; no runtime behavior or public
  package contents changed.
- Dependencies are pinned but a dependency lock/hash and SBOM are future work.


## v0.5.2 additional validation

- 202 tests passed on the current Python runtime.
- `python -m ta1 doctor`: PASS; static stage, live trading false, derivatives false.
- Spot signing/nonce and Futures demo Authent signing: offline unit tests passed.
- Spot private calls are restricted to reads and AddOrder validate-only.
- Futures private reads are restricted to the Kraken demo host.
- Live submit/cancel/amend remain disabled.
- Wheel built successfully with local build dependencies (`pip wheel --no-build-isolation`).
- No live credentials were loaded; no network private calls or orders were made.

## Readiness-branch update (2026-12-27; not a v0.5.3 release)

- Added fail-closed handling for NaN/infinite evidence, invalid ranges, malformed approval
  flags/policy values, and unexpected evidence/policy object types.
- The complete branch suite passed **238 tests** in the exact-pin local environment:
  CPython 3.12.10, pytest 9.2.0, websockets 17.4.
- `git diff --check` passed. The current code change is commit `29bb3e1` on
  `readiness/linear-production-path`.
- This is a local readiness branch, not a tagged package release and not live-order
  authorization. See `docs/LIVE-READINESS-STATUS.md` for current provider and Render facts.
