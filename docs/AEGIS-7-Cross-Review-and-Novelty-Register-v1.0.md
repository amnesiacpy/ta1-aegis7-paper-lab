# AEGIS-7 Cross-Review and Novelty Register — v1.0

| Field | Value |
| --- | --- |
| Document ID | AEGIS7-XRN-001 |
| Date | 2026-12-27 |
| Status | Working review record — proposed integration backlog |
| Inputs reviewed | Repo spec v1.0 (AEGIS7-EIRS-001), Repo v1.1 Deep Technical Annex (AEGIS7-EIRS-1.1-DTA), Lumo specification v1.0 and v1.1 (as pasted 2026-12-27) |
| Operational posture | Paper/research only; **live-money NO-GO** |

## 1. Verdict

Lumo's v1.1 is a strong, disciplined document. Its best contributions are in **measurement
discipline and operational governance**, not new mathematics:

1. The **three-baseline requirement (B0/B1/B2)** and the explicit identification of the
   zero-fill "no-trade baseline" measurement trap.
2. The **holdout unlock budget** (logged, limited holdout access).
3. A concrete **leakage sentinel suite** (shuffled-label, future-poison, time-reversal,
   placebo-lag, dataset-version pin).
4. The **simulator fidelity ladder E0–E4** and shadow calibration requirement.
5. **Deployment stages D0–D6** with explicit multi-signature, non-automatic authorization.
6. The **capital ladder**, automatic de-risking levels, and open-items list.
7. Insisting that thresholds stay **provisional** until calibrated in Phase 0.

Its technical stack (order-flow/microstructure, HMM/BOCPD/CUSUM regimes, triple-barrier
labels, GBM/quantile models, Platt/isotonic + conformal calibration, DSR/PBO/SPA) overlaps
the established literature and the repo v1.1; it is not proprietary alpha. This register
adopts the useful contributions and records the corrections needed before merge.

Also note: Lumo's v1.1 is a separate document from repo v1.1. **Repo v1.1 remains the
canonical detailed specification**; this register records what is adopted into the next
revision (v1.2).

## 2. Corrections and fact reconciliation

| # | Lumo position (v1.0/v1.1) | Verified / correct position | Action |
| --- | --- | --- | --- |
| 1 | Gate D0 "websockets 17.4 pinned rerun required; blocks everything" (tests passed on 16.0) | The original integrated v0.5.2 bundle (96 files) passed **211 tests** with exact pins. The current local readiness branch passed **238 tests** on CPython 3.12.10, pytest 9.2.0, and websockets 17.4. Lumo's earlier 202-test run used Python 3.13.5 and websockets 16.0. | Local test evidence is recorded; clean hosted CI for the exact consolidated branch remains pending. |
| 2 | Render deployment availability | On 2026-12-27, both latest deploys were marked `live`; v0.5.2 health/state/CVaR/audit GETs returned HTTP 200 and v0.7.0 health returned HTTP 200 on a second request. Both run on Free with no persistent disk. | Current status is recorded in `docs/LIVE-READINESS-STATUS.md`; `render.yaml` Starter + disk is a desired config, not the actual deployed plan. Services remain simulated and read-only. |
| 3 | "Deflated Sharpe ≤ baseline × 0.98" (v1.0) | DSR is a probability-like statistic (probability that true Sharpe exceeds a benchmark given trials, skew, kurtosis), not a ratio to a baseline. | Never use ratio phrasing. Use DSR > 0 / stated alpha. Lumo v1.1 correctly changed to DSR > 0. |
| 4 | PBO < 0.50 (v1.1 threshold table) | 0.50 is a weak bar (a coin-flip level). Repo v1.0 Gate C proposed PBO ≤ 10% (stricter). | Adopt **PBO ≤ 0.10** (or pre-registered tighter bound); record any loosening as a deliberate policy decision. |
| 5 | Max drawdown ≤ 15% (strategy threshold) vs repo pilot ceilings (daily loss ≤ 0.50%, high-water DD ≤ 2.0%) | Different levels: 15% is a research/backtest acceptance budget; 2% is a live-pilot emergency-stop ceiling. Both can coexist but must be stated as different layers. | Publish a one-page limits hierarchy mapping (research budget → paper → UAT → live pilot). |
| 6 | "Capital cap $50k" for live sandbox | A fixed $50k cap is not linked to a documented risk budget or account-specific affordability review. Public repository docs should not contain private account balances. | Gate F must set an **absolute** cap privately from what the owner can afford to lose entirely; the ladder is relative to that cap. No live authority now. |
| 7 | "At least 10 diverse market regimes" in live sandbox | Regimes must be countable, predeclared cells with sufficient samples; HMM latent states are not automatically 10 "diverse regimes". | Define regime taxonomy before counting; require minimum sample per cell (or mark INSUFFICIENT_EVIDENCE). |
| 8 | "Profit factor ≥ 1.2x of baseline" | Ambiguous: profit factor is gross profit / gross loss; "of baseline" is undefined. | Define metric and benchmark; prefer net expectancy, PF, DSR, DD with CIs. |
| 9 | "False-positive rate ≤ 15%" ("wins predicted but not realized") | Not a precise definition; base rate matters. | Define precision/recall/FPR explicitly with base rate and thresholds. |
| 10 | Lumo v1.0 memory schema: `features_json (pickled dict)` | Pickle is unsafe to deserialize. | Prohibit pickle; use typed JSON/columnar serialization with schema version. Repo v1.1 §2.6 already requires typed encoding. |
| 11 | "Weekly export to immutable blockchain anchor" | Blockchain is one option; cost/complexity may be unnecessary. Independent external timestamping/anchor suffices. | Accept external anchor requirement; keep blockchain optional, not mandatory. |
| 12 | "SVM classification of intraday RV bins" | Supervised SVM needs labeled state definitions; labeling is the hard part. | Clarify label construction; treat HMM/BOCPD/CUSUM as baseline regime candidates. |
| 13 | AI/LLM "natural-language uncertainty prose for console" | Allowed for explanation only; never execution authority. | Keep LLM strictly explanatory; matches repo v1.1 MS-100. |
| 14 | "No one else does this" / uniqueness implication | Cannot be supported. Every core method has prior art (see §6). | Publish prior-art register; claim only integration depth, proprietary data, evidence discipline. |

## 3. Accepted additions from Lumo (to fold into v1.2)

### 3.1 Status tags

Use explicit `[V]` verified, `[P]` proposed, `[N]` non-goal tags in summaries; repo v1.1
already labels requirements PROPOSED, but the compact tag ledger is useful in any document.

### 3.2 Three mandatory baselines and the measurement trap

A no-trade system has undefined Sharpe and zero drawdown; it cannot be beaten on drawdown
and cannot be compared on Sharpe. Therefore every strategy evaluation MUST compare:

- **B0** — No-trade (current shadow behaviour).
- **B1** — Passive buy-and-hold over the same window and cost model.
- **B2** — Simple rule baseline (e.g. MA crossover with volatility sizing), same costs.

Promotion requires positive net absolute return vs B0, superior risk-adjusted metrics vs
B2, drawdown within limit, and calibration better than base rate.

### 3.3 Holdout unlock budget

The final holdout may be accessed only a small predeclared number of times (e.g. 3),
each unlock logged and signed, with the reason and config hash recorded. More unlocks
invalidate the confirmatory status of that holdout.

### 3.4 Automated leakage sentinels (CI)

Add `time-reversal` and `placebo-lag` tests to the repo v1.1 sentinel list, plus explicit
`future-poison` and `dataset-version-pin` tests. A sentinel failure blocks all promotion.

### 3.5 Data quality classes Q0–Q3

Adopt compact Q0–Q3 labels mapped to repo v1.1 states:
Q0 = healthy/complete; Q1 = repaired-minor with marked interval; Q2 = degraded (stale/gap/
clock breach); Q3 = suspect/quarantined. Quality propagates worst-input to features.

### 3.6 Order-book reconstruction state machine

Adopt the explicit snapshot+delta rules already consistent with repo ET-030..034:
drop diffs ≤ snapshot id; first applied diff satisfies `U ≤ snapshot+1 ≤ u`;
each next diff satisfies `pu == previous u`; checksum verify; on any violation discard,
mark STALE, resync, buffer, replay. Never publish an inconsistent book; fail closed.

### 3.7 Provisional lateness and clock budgets

Record proposed defaults: absolute clock offset budget 50 ms and drift 5 ms/min, lateness
from observed p99.9 with a floor — all explicitly to be calibrated in Phase 0, not treated
as universal constants.

### 3.8 Simulator fidelity ladder E0–E4

| Level | Model | Use |
| --- | --- | --- |
| E0 | mid/close price fill | never for promotion |
| E1 | spread crossing + fees | early screening only |
| E2 | book walk + latency + fees + slippage | minimum for promotion evidence |
| E3 | E2 + queue model + partial fills + rejects + impact + funding | paper trading |
| E4 | shadow comparison of E3 against live touch | pre-live calibration |

### 3.9 Deployment stages D0–D6 and multi-signature authorization

Adopt D0–D6 as an explicit operational sequence mapped to repo Gates A–F:
D0 baseline integrity → D1 research sandbox → D2 paper → D3 shadow read-only →
D4 micro-live sandbox → D5 graduated live → D6 steady state. No stage advances
automatically; passing a gate makes a stage eligible, not authorized. At least three
independent signatures (Validation, Risk, Compliance/authorized approver) plus
two-person deployment for any live stage.

### 3.10 Capital ladder and automatic de-risking

Adopt the ladder concept (0 → pilot cap → multiples, each rung requiring fresh evidence
and approval). Absolute amounts must come from Gate F and actual capital. Adopt
predeclared pause/full-stop thresholds (e.g. 10%/15% from strategy high-water, subject to
the tighter pilot ceilings) with review required to reset.

### 3.11 Prior-art register and open items

Adopt the prior-art register (§6) and the open-items list (CI on exact archive, baseline
calibration, lateness/latency calibration, venue licensing, fill-model data, capacity,
custody/legal).

## 4. Threshold harmonization decisions (recommended)

| Metric | Repo v1.0 Gate C | Lumo v1.1 | Recommended canonical |
| --- | --- | --- | --- |
| DSR | significance at 5% | DSR > 0 | DSR > 0 AND multiplicity-adjusted significance where applicable |
| PBO | ≤ 10% | < 0.50 | ≤ 0.10 (strict) |
| Net Sharpe (screening floor) | ≥ 1.0 floor, ≥1.5 stronger | ≥ +0.10 vs B2 | ≥ +0.10 vs B2 AND absolute ≥1.0 floor; both reported |
| Max DD (research gate) | within written risk budget | ≤ 15% | pre-registered research budget; live pilot high-water stop ≤2.0% (draft) |
| Cost stress | 1.5× positive, 2.0× within budget | fees ×2, slippage ×3 | keep repo stress matrix; add ×3 slippage |
| Slip model error | not specified | ≤25% relative | adopt ≤25% relative error vs shadow/live as provisional, with sample requirement |
| Calibration | ECE ≤0.05, Brier skill >0 | same | same |
| Samples | ≥500 OOS opportunities preliminary, ≥100/regime | ≥200 label-unique/regime | use pre-registered power; minimums provisional |

All values remain provisional policy gates pending calibration on the **development/
calibration period only** — never on the confirmatory holdout, which stays sealed until
the protocol is locked (see spec v1.2 §7.10, ST-081–ST-085). They are not scientific
guarantees and none is currently met.

## 5. What is actually distinctive (honest answer to "what is no one else doing")

**No one can honestly claim "no one else is doing this."** The constituent methods are
published and widely used. Claiming uniqueness would violate the evidence discipline in
both specs. The credible differentiators are **integration, data, and rigor**:

1. **Proprietary event-time forecast memory with counterfactual abstention outcomes** —
   every forecast, abstention, and skipped opportunity linked to its later outcome and
   calibration, on one canonical audit chain. This compounds into a private dataset that
   competitors do not have; the moat is the data and the discipline, not the algorithm.
2. **Evidence-weighted signal admissibility** — each signal has a live reliability record
   conditioned on regime, liquidity, horizon, and cost; performance decay reduces its
   eligibility automatically. This is engineering policy, not novel math.
3. **Abstention treated as a measured, rewarded decision** — opportunity-cost tracking of
   every NO_TRADE permits tuning the abstention threshold on data rather than opinion.
4. **Microstructure-liquidity survival and markout feedback into a versioned cost model**
   — execution realism calibrated from own shadow observations rather than optimistic
   assumptions.
5. **Adversarial controls embedded in production CI** — sentinel leakage tests, holdout
   unlock budget, sealed preregistration, non-automatic multi-signature deployment.
6. **Strict separation of research, risk authority, execution, and human approval** with
   fail-closed safe states and out-of-band kill switch.

If the project wants an "elite" claim, it must be earned by independently reproduced
out-of-sample results and verified execution — none of which exists today. Until then the
honest description is: a well-specified, paper-only research programme with strong
evidence discipline and a live-money NO-GO.

## 6. Prior-art register (known work; not claimed as novel)

| Method used in the specs | Established prior art / provenance |
| --- | --- |
| Order-flow imbalance / microstructure | Hasbrouck (1991); Cont, Kukanov & Stoikov (2014); exchange microstructure literature |
| Order-book reconstruction / checksums | Exchange API documentation (e.g. Binance depth snapshot+diff rules) |
| HMM regimes | Hamilton (1989); standard regime-switching literature |
| CUSUM change detection | Page (1954); statistical process-control literature |
| Bayesian online change-point detection | Adams & MacKay (2007) |
| Triple-barrier labelling, meta-labelling, purged CV, CPCV | López de Prado (2018) *Advances in Financial Machine Learning* |
| Probabilistic/Deflated Sharpe, minimum track record | Bailey & López de Prado (2012, 2014) |
| PBO (CSCV) | Bailey, Borwein, López de Prado & Zhu (2015) |
| White's Reality Check / Hansen SPA / Romano-Wolf | White (2000); Hansen (2005); Romano & Wolf (2005) |
| Block/stationary bootstrap | Politis & Romano; Künsch; Ledoit & Wolf |
| Conformal prediction / adaptive conformal | Vovk et al.; Angelopoulos & Bates; Gibbs & Candès (2021) |
| Market impact (linear, square-root) | Kyle (1985); Almgren & Chriss (2000); Almgren et al. (2005); Bouchaud et al. |
| Queue position / markout analysis | Market-microstructure literature; exchange data studies |
| Fractional Kelly / volatility targeting | Kelly (1956); Thorp; MacLean, Thorp & Ziemba |
| Isolation forest / robust anomaly detection | Liu, Ting & Zhou (2008); standard robust statistics |
| On-chain exchange-flow heuristics | Chain-analytics industry practice; heuristic, not fact |
| LLM for research summaries only | General practice; not an execution authority |

## 7. Integration backlog → v1.2

Fold into the canonical spec on next revision:

1. Add status tags `[V]/[P]/[N]` to summary tables.
2. Add mandatory baselines B0/B1/B2 (§6.3 of canonical stats section).
3. Add holdout unlock budget and evaluation ledger discipline.
4. Extend sentinel suite: time-reversal, future-poison, placebo-lag, dataset-version pin.
5. Adopt Q0–Q3 labels and worst-input propagation.
6. Adopt simulator fidelity ladder E0–E4, with E2 minimum for promotion.
7. Add D0–D6 stage map and multi-signature authorization; keep Gates A–F canonical.
8. Add capital ladder/de-risking with absolute Gate F caps.
9. Harmonize threshold table using §4 decisions.
10. Add prior-art register as appendix; prohibit uniqueness claims without register entry.
11. Correct stale status statements (§2 rows 1–2); preserve verified v0.5.2 facts.

## 8. Immediate next actions (unchanged priority)

1. CI rerun on the **exact baseline archive hash** `fd84b61…` with pinned `websockets==17.4`; record report.
2. Define and freeze B0/B1/B2 on the development/calibration window (not the holdout);
   compute variance and calibrate thresholds there; keep the confirmatory holdout sealed
   until the protocol is locked.
3. Capture lateness/latency distributions; set budgets.
4. Confirm venue set and licensing; begin point-in-time L2/trade collection with manifests.
5. Lock the preregistration template and experiment registry; no model promotion before Gate A/B.
6. Keep Render public demos read-only and live-money **NO-GO**; no credentials in research containers.

---

## 9. Holdout correction (accepted 2026-12-27)

Threshold calibration MUST use a development/calibration period separate from the
confirmatory holdout. The holdout MUST NOT be used to estimate baseline variance, select
thresholds, or tune any configuration. The confirmatory holdout stays sealed until the
protocol is locked and hashed. Phase 0 pre-registration addresses two validity questions
only: (1) reproduction of documented v0.5.2 behaviour from pinned artifacts; (2) validity
of point-in-time, leakage-controlled data and benchmark pipelines on the calibration
period. Passing Phase 0 is not evidence of a profitable edge. These rules are normative in
spec v1.2 §7.10 (ST-081–ST-085). Operational details are in
`AEGIS-7-PHASE-0-PREREGISTRATION-v1.0.md` and the prioritized workstreams are in
`AEGIS-7-READINESS-PLAN-v1.0.md`.

---

*(End of cross-review register. All proposals remain unimplemented; live-money status
remains NO-GO; no result in this document promises profit.)*
