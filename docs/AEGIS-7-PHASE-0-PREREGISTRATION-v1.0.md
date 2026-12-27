# AEGIS-7 Phase 0 Preregistration — Reproduction & Measurement Validity

| Field | Value |
| --- | --- |
| Document ID | AEGIS7-P0-PRE-001 |
| Version | 1.0 (proposed, preregistered before execution) |
| Date | 2026-12-27 |
| Branch base | `readiness/linear-production-path` from `render-v0.5.2` `8c3763a`, with evidence-gate hardening at `29bb3e1` |
| Status | Draft for sign-off — **no Phase 0 results are claimed by this document** |
| Scope | Environment reproduction and measurement-pipeline validity only |
| Operational posture | Paper/research only; **live-money NO-GO** |

## 0. Purpose and non-goals

Phase 0 answers exactly **two validity questions**:

1. **Q1 — Reproduction:** Does the pinned v0.5.2 environment reproduce its documented
   behaviour from pinned artifacts?
2. **Q2 — Measurement validity:** Can the data and benchmark pipeline produce valid,
   point-in-time, leakage-controlled comparisons on the development/calibration period?

Phase 0 is **not** a strategy-performance test. It does not estimate, claim, or imply a
profitable trading edge. Passing Q1 or Q2 does not authorize paper trading, UAT, or live
trading.

Non-goals: model selection for profit, threshold tuning on holdout data, alpha claims,
deployment changes, credential use, monetary transfers, or live orders.

## 1. Inputs, frozen before execution

The following must be recorded as hashes/commit pointers in the run manifest until fixed:

| Input | Required identifier |
| --- | --- |
| Baseline source | Exact v0.5.2 source archive/hash at `render-v0.5.2` `8c3763a`; separately record the readiness branch commit under test |
| Dependency environment | Python version, `pytest` version, `websockets==17.4` pin, full lock/SBOM |
| Code | Git commit of the Phase 0 harness on `readiness/linear-production-path`, plus any harness scripts |
| Configuration | Risk config, strategy/config files, seeds, and all runtime settings used for any reproduction |
| Documented behavior | Test reports, `doctor`, synthetic demo, standalone audit verification, and the historical shadow run report (177 decisions, 0 entries, 0 fills) |
| Historical shadow run inputs | Original raw market-data inputs, decision/config parameters, and the code version that produced the reported 0-entry/0-fill run — **must be located and hashed, or Q1 replay is BLOCKED** |
| Data for Q2 | Frozen development/calibration dataset manifest; confirmatory holdout manifest sealed and not opened |

If an input cannot be located, its status is `BLOCKED_MISSING_ARTIFACTS`; it must not be
substituted with synthetic data, a summary report, or a reconstructed approximation.

### 1.1 Known verified facts carried in as context (not Phase 0 results)

- The original v0.5.2 integrated bundle (96 files) passed 211 tests on Python 3.12 with
  `pytest 9.2.0` and `websockets==17.4`. The hardened readiness branch passed 238 tests in
  the exact-pin local environment. Attach the run output and commit to the Phase 0 manifest.
- The v0.5.2 public viewer is read-only/simulated; a current check returned HTTP 200 for
  `/health`, `/api/state`, `/api/cvar`, and `/api/audit/tail`. `/api/cvar` reports unavailable
  without a configured dataset. The v0.7.0 URL returned HTTP 200 after one timeout; Render
  reports both latest deploys live. Both services run Free with no persistent disk; see the
  current status file for details.
- Prior shadow outcome: 177 decisions, 0 entries, 0 fills. This is the baseline behaviour,
  not evidence of skill or of a profitable edge.

## 2. Q1 — Reproduction protocol

**Question:** Can the pinned environment reproduce the documented behaviour from pinned
artifacts?

### 2.1 Steps (in order)

1. Freeze the run manifest: source archive hash, git commit, dependency lock, Python
   version, environment OS/container image, config hashes, seeds.
2. Create a clean environment from the lock (`websockets==17.4`, `pytest 9.2.0` or declared
   versions). No global-state reuse.
3. Run the complete original v0.5.2 test suite; record count, failures, environment.
4. Run `python -m ta1 doctor`, offline synthetic demo, and standalone `verify-audit` /
   `verifier.py`, recording outputs and chain verification.
5. Attempt deterministic replay of the historical 0-entry/0-fill shadow run **only** if the
   original inputs, config, and code are all present and hashed. Compare:
   - decision counts and reasons (`177` total; 87 warming, 79 below threshold, 11 outside band);
   - entries (`0`) and fills (`0`);
   - audit chain/record identity where applicable.
6. If any original input/config/code is missing: record **`BLOCKED_MISSING_ARTIFACTS`** for
   the historical replay portion only. Do not fabricate or reconstruct the missing path.
   The test-suite/doctor/demo results may still be reported separately.

### 2.2 Acceptance criteria

- Clean environment reproduces the full test suite with zero failures on the exact pins.
- Doctor, synthetic demo, and audit verification pass with recorded evidence.
- Deterministic replay, when inputs are available, matches the documented decisions,
  counts, and zero entries/fills, and produces the same audit outcome/hash.
- All evidence artifacts are stored with hashes; rerun produces identical results.

### 2.3 Status vocabulary

`PASS_LOCAL_EXACT_VERSION`, `FAIL_LOCAL_EXACT_VERSION`, `BLOCKED_MISSING_ARTIFACTS`,
`PENDING_NOT_RUN`, `INSUFFICIENT_EVIDENCE`. Passing Q1 does not imply Q2 or alpha.

## 3. Q2 — Measurement validity protocol

**Question:** Can the data and benchmark pipeline produce valid, point-in-time,
leakage-controlled comparisons on the development/calibration period?

### 3.1 Window discipline (non-negotiable)

- **Development/calibration window:** used to test pipeline correctness, estimate baseline
  variance, and calibrate thresholds. It is the only window allowed for threshold
  calibration.
- **Confirmatory holdout:** kept sealed, hashed, and unopened until the protocol is locked
  and approved. It must not be used for feature selection, model selection, threshold
  variance estimates, or any tuning.
- No result from the confirmatory holdout may appear in Phase 0.

### 3.2 Steps

1. Freeze the development/calibration window, data manifest, and holdout seal hash.
2. Build/validate point-in-time datasets from allowed public market data (e.g. existing
   completed Kraken Spot OHLC) with manifest hashes, gap/late-data flags, and quality classes.
3. Run the leakage sentinel suite on the calibration pipeline:
   - feature timestamp/availability audit (zero violations);
   - future-shift / future-poison control;
   - label-shuffle control;
   - time-reversal control;
   - placebo-lag control;
   - dataset-version pin test.
4. Implement and run the three mandatory baselines on the calibration window with a frozen
   cost model:
   - **B0:** no-trade (documented 0-entry/0-fill baseline; undefined Sharpe, zero drawdown);
   - **B1:** passive buy-and-hold, same window and costs;
   - **B2:** simple rule (e.g. moving-average crossover with volatility sizing), same costs.
5. Record metrics, variance, and sampling limitations to calibrate provisional thresholds
   **on calibration data only**; freeze thresholds and configuration in a versioned file.
6. Re-run the pipeline from raw inputs to confirm deterministic reproduction (hash match)
   and capture the output as the Phase 0 evidence bundle.

### 3.3 Acceptance criteria

- Dataset manifests and hashes exist; provenance, gap handling, and quality flags are explicit.
- Zero point-in-time/availability violations; all required leakage sentinels either pass or
  explicitly block with a reported cause.
- B0/B1/B2 are computed from identical windows/costs; metrics and variance reports are stored.
- Thresholds are calibrated only on the development/calibration window and frozen with a hash.
- Holdout hash/seal attestation is recorded and no holdout values were read.
- Deterministic replay reproduces the Phase 0 outputs from frozen inputs.

### 3.4 Explicit exclusions

- No alpha or profitability claim; no statement that the strategy is "ready".
- No performance threshold is evaluated on the confirmatory holdout in Phase 0.
- No paper trade promotion is authorized by Phase 0 results alone.

## 4. Artifacts required in the Phase 0 evidence bundle

1. This preregistration document + its hash.
2. Run manifest: code commit, archive hashes, dependency lock, Python/OS, config hashes, seeds.
3. Test/doctor/demo/audit verification logs (exact-pin environment).
4. Historical replay report with status (`PASS` or `BLOCKED_MISSING_ARTIFACTS`) and input
   hashes, or the explicit missing-artifact list.
5. Dataset manifests (raw/normalized), coverage/gap report, quality flags, holdout seal hash.
6. Leakage sentinel results and future-timestamp audit output.
7. B0/B1/B2 baseline report and variance estimates on the development/calibration window.
8. Threshold calibration/freeze record.
9. Known-limitations and unresolved-items list.
10. Sign-off record (Validation Lead; Research Lead; Risk Owner as observer/signatory).

## 5. Audit-chain claim boundary (applies to all Phase 0 evidence)

The local `ta1.audit` hash chain is **tamper-evident for records present in the file** when
verified. It does **not**, by itself, provide truncation resistance against removal of the
tail or replacement of the whole file. Therefore:

- No claim of truncation resistance, immutability against tail deletion, or complete history
  is permitted unless an **external tail anchor / independent checkpoint proof** exists and
  is verified.
- Phase 0 evidence must state whether an external anchor exists. If it does not, the audit
  result is recorded as "local chain verified; no external tail anchor".
- Anchoring evidence must include anchor identifier, timestamp, and proof/verification record.

## 6. Owners and sign-off

| Role | Responsibility |
| --- | --- |
| Research Lead | Owns this preregistration; defines Q1/Q2 scope; confirms no alpha claim |
| Validation Lead (independent) | Executes/validates reproduction and measurement checks; signs report |
| Data Platform Lead | Produces/frozen dataset manifests and holdout seal |
| Risk Owner | Confirms thresholds frozen on calibration only; confirms no holdout access |
| Operations Lead | Provides clean environment; preserves artifacts; no deployment changes |
| Account Owner | Acknowledges Phase 0 is not live authorization; no capital authorization here |

Sign-off:

- Validation Lead: __________ Date: ________
- Research Lead: __________ Date: ________
- Risk Owner: __________ Date: ________

## 7. Stop and failure rules

- Missing original shadow inputs/config/code → replay portion is `BLOCKED_MISSING_ARTIFACTS`;
  do not claim reproduction.
- Any nondeterminism or test failure on exact pins → `FAIL_LOCAL_EXACT_VERSION`; stop and
  report before continuing.
- Any holdout access beyond the sealed protocol → confirmatory status void.
- Any leakage sentinel failure → stop pipeline promotion; report root cause.
- Any attempt to use credentials, alter deployment, or enable order submission is out of
  scope and must be refused/reverted.

---

*(End of Phase 0 preregistration. Proposed document; no results claimed; live-money remains NO-GO.)*
