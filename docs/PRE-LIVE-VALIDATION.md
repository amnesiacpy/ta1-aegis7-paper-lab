# Pre-Live Validation Gate

**Status: research software only. No live-money operation is approved by this
repository, by a green test run, or by an offline sandbox pass.**

This document separates reproducible public evidence from private laboratory
observations and lists the evidence still missing before a separate live
decision could be considered.

> **Historical status note:** sections 1–4 describe the v0.4.3 public baseline and
> private test observations recorded at that time. The later v0.5.2 engineering changes
> are summarized in section 5. For current implementation, KDUS API/UAT, and deployment
> status, see `LIVE-READINESS-STATUS.md` and
> `AEGIS-7-KRAKEN-US-FUTURES-READINESS-GATE-v1.0.md`.

## 1. Reproducible public evidence

The sanitized MIT package contains deterministic simulated execution, risk
gates, paper fill/replay logic, calibration/audit research and an offline CLI.

- Public automated suite: **186 tests passed** on CPython 3.12.14 at v0.4.3.
- `doctor` validates packaged risk/strategy configuration and refuses
  live-stage configuration or private exchange modules.
- `verify-audit` re-hashes a supplied audit log and fails on covered tampering;
  an external trusted anchor is needed to detect whole-history rewrites.
- Synthetic `demo` exercises a simulated entry, protective stop exit and audit
  verification without network access.
- Recorded-event `replay` is deterministic for the supplied synthetic fixture;
  malformed input and missing-input paths have explicit failure semantics.
- The public distribution `ta1_aegis7_paper_lab-0.4.3-py3-none-any.whl` was
  built, installed outside the checkout and validated by `doctor`.

These results establish only the covered contracts. They do not reproduce the
private bot, demonstrate a trading edge, or model every venue failure.

## 2. Private staging sandbox observations

A private development snapshot was checked separately on 2026-12-26. Its code,
strategy parameters, runtime files and logs are not included in this public
repository; these observations are reported as limited evidence, not as claims
a reader can reproduce from the public wheel alone.

| Check | Observed result | Scope and limits |
|---|---|---|
| Private test suite | 222 passed in 6.76 s | Offline deterministic tests; not venue certification |
| Static validator | stage1_ok=true, live_allowed=false | Static deployment stage only |
| Doctor/status | static stage, live trading disabled, derivatives disabled, no private credentials present, no live-order command | Confirms guardrails, not profitability |
| Simulated entry/stop demo | Entry filled, one simulated position closed, stop state `FILLED`, run audit valid | In-memory/simulated venue only |
| Synthetic pick-off stress | Passed: widened joins, negative markout detection, two-batch circuit breaker, no-trade bucket and alert | Synthetic scenario; not natural market evidence |
| Public BTC-USD read | Order book and five candles returned without credentials | Public data path only; no private authentication or order endpoint exercised |
| Bounded public-feed shadow/PaperVenue | 60 s deterministic, credential-isolated session: BTC/ETH/SOL feeds ready, 5336 messages, 0 gaps, 0 reconnects, dropped/parse/listener errors0, one connection, 177 decisions; independent read-only `verify-audit` returned ok=true/errors=[] on the four-record chain | **0 entries, 0 fills**; no natural strategy entry/exit. Near-miss records came only from a labeled synthetic probe |
| Portable release archive | Fresh credential-excluding ZIP built; source tests from extracted USB copy passed 222 in 18.21 s | Uses existing compatible test runtime; no claim of a self-contained dependency bundle |

### What the zero-entry shadow actually recorded

The private `decisions.jsonl` contains 177 rows: 59 each for BTC-USD, ETH-USD
and SOL-USD. Every row had `action=skip`, `qty=0.0`, `stop_price=null`, and
regime `quiet-range`. Reasons were:

| Reason | Decisions | Share |
|---|---:|---:|
| Feature history warming up | 87 | 49.2% |
| Score below threshold | 79 | 44.6% |
| Volatility outside band | 11 | 6.2% |

The observed event-clock offset was about 1.6 seconds and timestamp checks were
disabled. Both are latency/data-quality caveats, not evidence of an edge.
Repeat offline `sim-demo` again filled an entry and closed a simulated trade
with stop state `FILLED` and audit valid; repeat synthetic `pickoff-stress`
again passed all 60 attempts/two-batch checks. Repeating the same filtered
shadow or synthetic stress is not a substitute for natural entries, venue
integration or out-of-sample validation.

The private snapshot's own status report states that it is stage 1 (static), not
a validated live trading system. A checkpoint README prediction, a small sample
or a simulated demo is not evidence for a particular return.

## 3. Evidence still required before a real-money decision

The following are **open or unverified** and therefore a live-capital decision
remains **NO-GO** on current public evidence:

1. **Venue-private contract validation.** Exchange-specific authentication,
   order preview/submission/cancel/history and error semantics must be tested
   in the venue's approved sandbox/demo environment. Mocked transports are not a
   substitute. Any live validation must use the venue's smallest permitted size,
   no withdrawals, least-privilege keys and explicit human authorization.
2. **Historical replay and out-of-sample evaluation.** A sufficiently large,
   clean, point-in-time dataset with fees, funding, latency and fill/fee models
   must show whether a strategy has a stable edge. Tiny overlapping samples and
   in-sample tuning are not sufficient.
3. **Shadow and paper execution.** Continued credential-free shadow and suitable
   paper execution should demonstrate normal and adverse behavior, including
   real cancellation/near-miss cases and natural market moves—not only synthetic
   stress inputs.
4. **Calibration/fill validation.** Queue assumptions, timeout buckets and
   observed fill behavior require evidence against representative data. Do not
   treat simulated fills as proof of live execution.
5. **Restart/recovery/reconciliation.** Startup must reconstruct balances,
   fills, reservations and protective stops or stop with an incident requiring
   manual venue reconciliation. A crash with an open position is not a normal
   automated path.
6. **Monitoring and fail-closed behavior.** Audit chain, independent anchor,
   alerts, data-quality checks, kill switch and bounded retry rules must be
   exercised end-to-end. Ambiguous submissions stay `UNKNOWN` and must not be
   blindly retried.
7. **Attribution and adversarial review.** Missing markout attribution and a
   prompt-injection/abuse case suite for any optional model-assisted analysis
   remain open items. Deterministic risk/exchange code must remain authoritative.
8. **Operational and legal review.** Fees, tax, exchange eligibility,
   jurisdictional restrictions, incident-response ownership and maximum
   acceptable loss require human review. Software cannot certify compliance or
   remove financial risk.

## 4. Human authorization boundary

Passing automated checks is necessary but not sufficient. No order should be
submitted merely because tests are green. Before any later real order, a human
must explicitly approve the exact venue, instrument, maximum total capital,
per-trade risk, product-specific leverage/margin limits, allowed order
types and stop conditions. Keys must be trade-only with withdrawals disabled,
and credentials must never be placed in this repository, prompts, logs or public
issues. A desired starting balance is not a validated risk budget or a promise
of returns; losses and fees can consume it.

If evidence is missing, conflicting or unreproducible, the correct result is to
remain offline/paper and report the gap.


## 5. v0.5.2 engineering changes (2026-12-27)

The next hardening pass adds Spot private read signing, validate-only order checking,
Futures demo-only private reads, aligned covariance, block-bootstrap intervals,
tail-risk stress functions and an evidence-gated allocation decision. These are
unit-tested offline only. The live gate remains NO-GO. See `LIVE-READINESS-STATUS.md`
for the exact distinction between implemented software and outstanding venue,
strategy and operational evidence.
