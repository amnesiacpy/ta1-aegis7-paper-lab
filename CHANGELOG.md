# Changelog

## Unreleased readiness branch (2026-12-27; not a package release)

- Hardened the evidence eligibility gate so non-finite metrics, invalid ranges, malformed
  flags/policies, and unexpected object types return NO-GO.
- Added regression coverage. The complete readiness branch suite passes 238 tests with the
  project's Python 3.12, pytest 9.2.0, and websockets 17.4 pins.
- Recorded the public US Perps FIX/SBE and UAT specifications, the account-specific
  onboarding/entitlement gaps, and the new-engine cutover dependency. Corrected the Render
  deployment status. No live trading capability or credential support was added.

## 0.5.2 — live-readiness hardening (not live-authorized)

- Added Kraken Spot authenticated read-only REST client with monotonic nonce and HMAC-SHA512 signing.
- Added Spot AddOrder validation-only (`validate=true`) path; actual submit/cancel/amend remain hard-disabled.
- Added Kraken Futures REST Authent signing and demo-host-only account/order/position read client; production host is rejected.
- Added timestamp-intersection covariance, moving-block bootstrap mean-return interval, tail-risk/CVaR and scenario stress helpers.
- Added evidence-gated allocation authority requiring OOS, regime, natural-fill, venue, recovery, kill-switch, audit-anchor, security-review and human-approval evidence.
- Fixed volatility sizing so risk scaling has no artificial 50% floor and fails closed on missing volatility.
- This release does not enable live order placement and does not validate profitability.


## 0.5.1 — 2026-12-26

- Added credential-free Kraken Spot public OHLC/Ticker collection for BTC, ETH and SOL.
- Added normalized hourly/daily candle CSVs, incomplete-candle exclusion, UTC manifest and SHA-256 provenance.
- Added descriptive return, realized-volatility, tail-loss, drawdown, intrabar-range, volume and cross-asset-correlation analysis.
- Added mocked collector/analytics tests. Network collection is opt-in; no credentials, private endpoints or orders are used.
- This environment could not resolve Kraken's API host, so no live market observations are claimed or fabricated.


## 0.5.0 — 2026-12-26

- Added Bayesian posterior edge estimation with cost-aware conservative fractional Kelly sizing.
- Added pairwise covariance estimation with diagonal shrinkage and constrained long-only portfolio allocation.
- Added isolated Kraken Spot/Futures endpoint registry and an opt-in unauthenticated Spot ticker client.
- Added a fail-closed Kraken order gateway: private authentication and all order submission remain disabled.
- Added deterministic tests for posterior behavior, covariance shrinkage, allocation caps and venue guardrails.
- This is a research/paper integration milestone, not live-trading approval or profitability evidence.

## 0.4.3 — 2026-12-26

- Added an automated release-consistency test tying package `__version__`,
  `pyproject.toml`, CHANGELOG heading, README public version and QC report title.
- Prevents accidental metadata drift; no runtime or trading behavior changed.
- Full suite is now **186 passed**.

## 0.4.2 — 2026-12-26

- Added clearly labeled hand-written synthetic replay fixture
  `examples/offline-events.jsonl` with five events and provenance/limits document.
- README replay command now works out of the box against the bundled fixture.
- Added a test verifying the fixture processes five events, expected type counts,
  zero errors/fills without a strategy, and remains unmodified. Suite: **185 passed**.
- No new execution, network, credential, or live-trading capability.

## 0.4.1 — 2026-12-26

- Strengthened offline replay failure-path coverage.
- Verified permissive replay records malformed events, returns failure status,
  and writes an honest summary with nonzero `error_count`.
- Verified `--strict` returns failure and does not create a summary for the
  malformed event; verified missing input never creates an output file.
- No new live/network capability. Full suite is now **184 passed**.

## 0.4.0 — 2026-12-26

- Added `python -m ta1 replay INPUT --output NEW_SUMMARY.json [--strict]`.
- Replays recorded or synthetic event files through the deterministic offline
  `PaperVenue` research harness; the input is read-only.
- Refuses existing output paths and uses exclusive creation. Output is a
  research summary, not evidence of live fills or profitability.
- Supports JSONL/JSON-array inputs and optional strict malformed-event handling.
- Added a test covering event processing, deterministic byte-identical output,
  input immutability, and overwrite refusal. Full suite is now **182 passed**.

## 0.3.0 — 2026-12-26

- Added `python -m ta1 demo --output-dir NEW_DIRECTORY`: a synthetic,
  deterministic-result, in-memory simulated entry/stop-exit demonstration.
- Writes `audit.jsonl` and `report.json` only to a new directory; existing paths
  are refused and verified untouched on refusal.
- Labels artifacts prominently as synthetic/offline, never live trading or a
  profit claim. Simulation uses the bundled static public config, no exchange
  client, no credentials and no network.
- Added two tests for successful simulation/audit verification and overwrite
  refusal. Full suite is now **181 passed**.

## 0.2.1 — 2026-12-26

- Fixed wheel/install packaging: the default risk configuration now ships
  inside `ta1/data/risk_config.json` so `python -m ta1 doctor` works outside
  the source checkout.
- Root demo `risk_config.json` and packaged copy are verified semantically equal.
- CI now builds the wheel, installs it, and runs `doctor` from outside the checkout.
- Added one parity regression test; full suite is now **179 passed**.

## 0.2.0 — 2026-12-26

- Restored a deliberately narrow, credential-free CLI: `ta1 doctor` and
  `ta1 verify-audit PATH`. Both are local and offline.
- `doctor` validates the bundled static spot-only posture and refuses a
  live-stage config, derivatives, leverage other than 1.0, or any
  exchange-private module present beside the public package.
- `verify-audit` verifies a JSONL hash chain read-only, supports an optional
  trusted anchor, and returns distinct success/invalid/usage exit statuses.
- Added seven public CLI and fail-closed tests; full suite is now **178 passed**.
- No live/network execution commands, credentials, signing, LLM policy, or
  proprietary weights were added.

## 0.1.0 — 2026-12-25

- Initial public MIT release under the **TA-1 AEGIS-7** identifier.
- Derived from the private TA-1 v4.1 reference implementation.
- Retains deterministic execution/risk contracts, paper venue, replay,
  calibration, market-data quality, markout/near-miss research, audit chain,
  checkpoint recovery, rate-limit helpers and their tests.
- Excludes exchange-private clients/signing, credential loaders, live
  validation harnesses, LLM trading policy, private strategy weights, raw
  run artifacts, workstation identifiers, raw logs and private anchors.
- Replaced private strategy config with a synthetic demo file.
- Added new public documentation, MIT license and publication/QC records.

### Verification

- Original private archive baseline: **209 passed** in the author's isolated
  TA-1 environment.
- Sanitized public subset: **171 passed** using the same Python 3.12.14
  environment with the synthetic demo configuration. See `QC-REPORT.md`.
