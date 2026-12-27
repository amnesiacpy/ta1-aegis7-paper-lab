# AEGIS-7 Readiness Sprint Plan — v1.0

| Field | Value |
| --- | --- |
| Document ID | AEGIS7-RSP-001 |
| Version | 1.0 (proposed) |
| Date | 2026-12-27 |
| Branch base | `readiness/phase0-sprint` from `main` `74a5a55` |
| Objective | Move the project as close to live-ready as responsibly possible, as quickly as possible |
| Operational posture | **Research/paper only; live-money NO-GO**; this plan gives no authority to trade |

This plan is subordinate to the v1.2 Elite Intelligence Research Specification (technical
requirements, Gates A–F), the Phase 0 Preregistration, and the cross-review register. It
schedules work; it does not waive gates or authorize deployment, credentials, or orders.

## 1. Guardrails (non-negotiable during the sprint)

1. **No live orders, no live credentials, no deployment or billing changes, no secrets in
   code/logs/reports.** Local branch work only until a separate human release decision.
2. **No alpha claim.** Phase 0 proves reproducibility and measurement validity only.
3. **Holdout stays sealed.** Thresholds are calibrated on development/calibration data only;
   the confirmatory holdout is opened only after protocol lock.
4. **No fabrication.** Missing original inputs/config → `BLOCKED_MISSING_ARTIFACTS`; never
   substitute synthetic data or a summary for a replay.
5. **No truncation-resistance claim** for the local `ta1.audit` chain without a verified
   external tail anchor; evidence states anchor status explicitly.
6. **One canonical audit chain.** No second ledger format; no replacing `ta1.audit`.
7. **Risk authority is independent and authoritative.** No model/LLM override; fail closed.
8. **Profit policy is future accounting only** (Section 7) — not an auto-transfer and not a
   return guarantee.

## 2. Verified current state (what the sprint starts from)

| Item | Status |
| --- | --- |
| Remote `main` | `74a5a55faa56b4b49eb33e1d436923ffd8ff639d` (v1.2 spec, register, v1.0/v1.1 history) |
| `render-v0.5.2` branch | `8c3763a9368787e860bc445ec05847b587099127` (parent `4f9cc66`) |
| v0.5.2 suite | **211 passed** in a clean environment with `websockets==17.4`, Python 3.12, `pytest 9.2.0` |
| Audit | `ta1.audit` hash-chain verifier and tamper rejection verified; **no claim of tail-truncation resistance** without external anchor |
| Public Render demos | Live on Free plan, no persistent disk: v0.5.2 read-only viewer; v0.7.0 embedded **simulated** paper strategy; `/health` ok; control POSTs 403; `/api/cvar` unavailable (no bundled dataset) |
| Edge evidence | **None established.** Prior walk-forward hit rate ≤ ~50% with negative mean returns; historical shadow = 177 decisions, **0 entries, 0 fills** |
| Kraken Spot adapter / UAT | **Not implemented / not provisioned**; submit/cancel/amend disabled |
| Live money | **NO-GO**; no Gate F authorization exists |

## 3. What "live-ready" means (and does not mean)

"Live-ready" means: the evidence bundle demonstrates readiness for a **human** Gate F
decision about a small live pilot. It does not mean profitable, and it never self-activates.

Exit prerequisites for an eventual Gate F package:

- Gate A: validated point-in-time data and event-time pipeline;
- Gate B: calibrated, leakage-controlled model evaluation;
- Gate C: positive, robust, cost-inclusive out-of-sample evidence (currently absent);
- Gate D: natural paper/shadow evidence (currently absent: 0 entries/fills);
- Gate E: UAT/authenticated Spot order lifecycle, reconciliation, kill switch, security,
  observability, and independent reviews;
- Gate F: explicit written human authorization with absolute capital cap, expiry, and
  revocation conditions.

No sprint step below may claim completion of a gate without the named evidence artifact.

## 4. Shortest responsible path — prioritized workstreams

Priority order is by critical-path dependency and by evidence risk (retire the biggest
unknowns first). Workstreams marked parallel can run while Kraken UAT onboarding proceeds.

| Priority | Workstream | Owner (role) | Key artifacts | Blockers / risks | Acceptance gate |
| --- | --- | --- | --- | --- | --- |
| P0 | **Readiness controls & Phase 0 preregistration** — freeze protocol, vocab, artifact hashes, start clean-env evidence | Validation Lead (independent), Research Lead | This plan; Phase 0 preregistration; signed protocol; artifact index | Original shadow raw inputs/config must be located; if absent, replay BLOCKED. Evidence storage location. | Preregistration signed/hashed; Q1/Q2 run formally scheduled |
| P1 | **Phase 0 Q1 reproduction** — exact-pin suite, doctor, demo, audit verify, deterministic replay where inputs exist | Validation Lead + Operations Lead | Clean-env test report; run manifest; replay report or BLOCKED list; audit verification/anchor status | Missing original inputs/config → BLOCKED; environment drift; nondeterminism | Q1 passes or exact blocker recorded; no alpha claim |
| P2 | **Phase 0 Q2 measurement validity** — PIT data, manifests, leakage sentinels, B0/B1/B2 on dev/calibration, threshold freeze | Data Platform Lead, Validation Lead, Research Lead, Risk Owner | Dataset manifests; sentinel results; baseline/variance report; frozen thresholds; holdout seal hash | No L2/trade history yet; data licensing; holdout discipline; small/edge-case samples | Q2 criteria in Phase 0 preregistration pass; holdout untouched |
| P3 | **Data substrate (Gate A)** — collectors for trades + L2 snapshots/deltas, book reconstruction, sequence/clock/late policies, lineage | Data Platform Lead | Replayable collectors; normalized event store; integrity monitor; golden replay tests; manifests | Public data availability/terms; storage; feed gaps/reconnects; time synchronization | Gate A thresholds met on a declared collection window |
| P4 | **Validation harness completion** — purged walk-forward/CPCV, three baselines, leakage sentinels in CI, holdout unlock ledger, DSR/PBO/SPA reports | Validation Lead + Research Lead | Validation library; CI sentinel jobs; experiment registry; negative-control reports | Overfitting/multiplicity; sample sufficiency; leakage near label boundaries | Gate B measurement tools executable and auditable; reports reproducible |
| P5 | **Intelligence research modules (Gates B/C)** — microstructure (OFI/liquidity survival), regime (HMM/BOCPD/CUSUM), cross-market conditional lead-lag, calibration/conformal/abstention, meta-labelling | Research Lead | Modular features/models with model cards; preregistered experiments; ablations; OOS net-cost reports; failure records | **No edge may exist**; feature leakage; regime instability; cost impact; capacity | Gate B and Gate C pass, or candidate recorded FAIL/INSUFFICIENT_EVIDENCE (no promotion) |
| P6 | **Paper/shadow evidence (Gate D)** — E3 simulator validation vs E4 shadow touch; natural entries; markouts/TCA; ≥90-day observation and sample thresholds | Research Lead + Operations Lead | E0–E4 validation report; shadow fill-model residuals; natural paper lifecycle report; incident log; kill-switch drill records | Prior shadow had 0 entries/fills; generating trades by loosening filters is forbidden; time required | Gate D thresholds met, or documented untestable/insufficient status |
| P7 | **Kraken Spot UAT adapter & lifecycle (Gate E)** — `KrakenSpotVenue`; balances, preview, submit, cancel, amend, fills, history; idempotency, rate limits, reconciliation, recovery | Execution/Ops Lead + Security Lead | Venue adapter; UAT contract-test suite; reconciliation/recovery reports; kill-switch/alert drills; key-permission attestation | **External:** Kraken UAT/demo provisioning and eligibility; no trade-only UAT credentials yet; no adapter exists | Gate E UAT contract tests pass; production order code still disabled |
| P8 | **Operational/security/compliance reviews (Gate E/F inputs)** — SBOM, penetration test of public/private boundary, runbooks, anchor strategy, legal/jurisdiction/tax review | Security Lead, Operations Lead, Risk/Compliance Lead | Security review; SBOM/vuln report; redaction tests; runbooks; incident drill reports; legal review; external anchor where used | Review availability; legal eligibility unknown; hosting is public Free (ephemeral) and must remain read-only | Reviews signed; gate evidence complete; no live authority granted |
| P9 | **Gate F human read-off package (not activation)** — evidence bundle hash, exact commit/config/limits, capital cap, expiry, revocation | Account Owner + Risk/Compliance | Signed Gate F candidate package; explicit absolute caps; pilot plan; rollback conditions | Human authorization required; can be denied; current capital ~$19 makes live pilot economics questionable | Human decision only — no automated advance |
| P10 | **Conditional live pilot (only after Gate F)** — tiny fixed cap, Spot-only, leverage 1.0, one session at a time | Account Owner, Risk, Operations | Signed approval; canary order; TCA/reconciliation; monitoring | Not authorized now; execution risk; unknown venue behavior | Only after all gates + written authorization; still may be denied |

### 4.1 Parallel lanes (do not block on Kraken)

- Build data substrate, validation harness, and simulation evidence offline while waiting
  for Kraken UAT provisioning.
- Record the exact missing-artifact list for any unrecoverable shadow inputs immediately.
- Keep Render public demo read-only/simulated; do **not** deploy research modules there or
  treat it as an execution host. Persistent audit requires a paid plan with disk; no billing
  changes during this sprint.

## 5. Critical-path ordering and blockers

**Critical path:** P0 preregistration → P1 reproduction status → P2 measurement validity
→ P3 data substrate → P4 validation harness → P5 research evidence (Gate C) → P6 paper/shadow
(Gate D) → P7 UAT adapter (Gate E) → P8 reviews → P9 human Gate F → P10 conditional pilot.

| Blocker | Severity | Owner | Unblocks | Mitigation |
| --- | --- | --- | --- | --- |
| Original shadow raw inputs/config/code not yet located | High for Q1 replay | Validation Lead / Account Owner | Q1 historical replay | Search archives; if absent, record BLOCKED_MISSING_ARTIFACTS; never reconstruct |
| Exact baseline archive hash/CI report not yet attached to a run manifest | Medium | Operations Lead | Q1 evidence | Re-run 211 tests on exact pins and archive hash; attach logs |
| No historical L2/trade dataset with sequence/lineage | High | Data Platform Lead | Gates A/B/C | Start public collection with manifests; use free/approved sources per terms |
| No demonstrated out-of-sample edge (0 entries/0 fills) | Critical | Research Lead | Gate C/D | Pre-register honest experiments; accept failure/INSUFFICIENT_EVIDENCE; do not loosen filters to trade |
| No Kraken Spot `Venue` adapter / UAT credentials | Critical for live | Execution Lead + Account Owner | Gate E | Start onboarding now; build against a venue simulator only; no credentials in repo |
| Public Render is Free/ephemeral; no persistent audit disk | Medium (production posture) | Operations Lead | Reliable audit retention | Keep read-only; do not claim persistence; paid Starter+disk needs user billing action, not in this sprint |
| Audit external tail anchor absent | Medium | Operations Lead | Truncation-resistance claims | Add external checkpoint/anchor before claiming it; otherwise state local-only |
| Legal/jurisdiction/UAT eligibility unconfirmed | High for live | Compliance Lead | Gate F | Written review before any live stage; no assumptions |

## 6. Gate-to-artifact acceptance map (short form)

| Gate | Minimum evidence artifact | Owner | Current status |
| --- | --- | --- | --- |
| A Data | manifests, PIT checks, leakage/PIT sentinels, replay determinism | Data Platform Lead | Pending (Phase 0 Q2 + P3) |
| B Model/calibration | model cards, nested CV, calibration/ECE/Brier, sentinel reports | Validation Lead | Pending |
| C Edge/robustness | OOS net-cost metrics, DSR/PBO/SPA, cost/latency/capacity stress | Validation Lead + Research | **Not met — no edge established** |
| D Paper/shadow | natural paper lifecycle ≥90 days/sample; simulator E3/E4 residual checks | Research Lead + Ops | **Not met — prior shadow 0/0** |
| E Venue/ops | UAT lifecycle contract tests, reconciliation, kill switch, security/ops reviews | Execution Lead + Security | **Not started — adapter/UAT missing** |
| F Human live | signed authorization with absolute cap, expiry, revocation; 3 signatures | Account Owner + Risk/Compliance | **Not requested; NO-GO** |

## 7. Future profit retention / reinvestment preference (policy only — not implemented)

The account owner has expressed a preference that, **in some future approved live
programme**, 50% of realized net profit be retained (set aside) and 50% reinvested. This is
recorded as a **future accounting/allocation preference only** and is not an implemented
feature, an auto-transfer, or a guarantee of returns.

Proposed policy text for later review (not active):

- **RSP-PROFIT-01.** Applies only after Gate F approval and a separately signed accounting
  policy; until then the allocation is 100% paper and no money moves.
- **RSP-PROFIT-02.** "Realized net profit" means realized trading profit after all fees,
  funding, slippage, and applicable taxes/charges, measured over a defined realized period;
  unrealized gains, deposits, and reinvested principal are not profit.
- **RSP-PROFIT-03.** If realized net profit is zero or negative, no transfer/distribution is
  made. Losses are borne before any distribution.
- **RSP-PROFIT-04.** Reinvestment must never breach hard risk limits or the approved capital
  cap; risk authority and Gate F caps override the 50% reinvestment preference. Retained
  funds are not automatically withdrawn unless the signed policy specifies a destination.
- **RSP-PROFIT-05.** No automatic transfer mechanism, smart contract, or scheduled sweep is
  authorized. Any future implementation requires written approval, audit trail, legal/tax
  review, and testing in paper/UAT first.
- **RSP-PROFIT-06.** This preference creates no entitlement or expectation; no profit target
  is implied; it may be amended or withdrawn.

## 8. Owners to name before P1 begins

| Role | Accountable for | Must be a named human by |
| --- | --- | --- |
| Research Lead | Protocol, features/models, preregistered experiments | At Phase 0 sign-off |
| Validation Lead (independent, veto) | Reproduction, leakage, statistical validity | At Phase 0 sign-off |
| Data Platform Lead | Ingestion, storage, manifests, event-time pipeline | Before P3 |
| Risk Owner | Limits, capital policy, threshold freeze acceptance | Before threshold freeze |
| Operations/SRE Lead | Clean env, observability, kill-switch drills, evidence storage | Before P1 run |
| Security Lead | Key custody, access review, SBOM/pen test, redaction | Before P7/P8 |
| Compliance/Legal (qualified human) | Eligibility, jurisdiction, tax/legal review | Before Gate E/F |
| Account Owner | Absolute capital cap, Gate F written authorization and revocation | Before Gate F |
| Independent Reviewer (external) | Independent reproduction/sign-off | Before Gate F; an AI collaborator can review artifacts but cannot replace a qualified human signatory |

## 9. Immediate next actions (first work cycle)

1. **Sign/hash the Phase 0 preregistration** and attach it to an evidence index.
2. **Locate or declare missing** the original shadow run inputs/config/code; produce either a
   replay manifest or an explicit `BLOCKED_MISSING_ARTIFACTS` record.
3. Re-run exact-pin suite/doctor/demo/audit verification with logs stored in the evidence
   bundle; record **no external tail anchor** status unless verified.
4. Freeze the development/calibration window and the three baselines; ensure holdout seal
   hash is recorded and unopened.
5. Start P3 data collection for L2/trade data with manifests; request Kraken UAT onboarding
   via the account owner; keep all order paths disabled.
6. Produce the first Gate A/B evidence gap report; **do not** evaluate a performance claim.

## 10. Reporting and status vocabulary

Use the v1.2 vocabulary: `PASS_LOCAL_EXACT_VERSION`, `FAIL_LOCAL_EXACT_VERSION`,
`PENDING_NOT_RUN`, `BLOCKED_MISSING_ARTIFACTS`, `PASS_UAT`, `PASS_DEPLOYMENT`,
`INSUFFICIENT_EVIDENCE`, `NO_GO`. Every report identifies source hashes, commit, environment,
commands, counts, timestamps, logs, and limitations. Negative results remain in the record.

---

*(End of readiness plan v1.0. Proposed only. No deployment, credential use, or live order
authority is granted. Live-money status remains NO-GO.)*
