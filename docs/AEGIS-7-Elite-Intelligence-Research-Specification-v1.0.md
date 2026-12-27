# TA-1 AEGIS-7 Elite Intelligence Research Specification

**Document ID:** AEGIS7-EIRS-001  
**Version:** 1.0  
**Date:** 27 December 2026  
**Status:** Proposed engineering and research specification  
**System baseline:** TA-1 AEGIS-7 v0.5.2  
**License baseline:** MIT  
**Operational posture:** Paper/research only; live-money status remains **NO-GO**

> **Version note (2026-12-27):** The deep technical annex **v1.2** (superseding v1.1; `AEGIS-7-Elite-Intelligence-Research-Specification-v1.2.md`) extends this document with a deepened data ontology, event-time pipeline, model stack, normative interfaces, leakage controls, statistical testing protocols, execution realism, risk governance, observability, and conditional deployment pathway. Read it alongside this v1.0 baseline summary; all new work remains proposed and live-money status remains NO-GO.

> **Current-status correction (2026-12-27):** this v1.0 document contains an earlier
> Spot-only pilot proposal. The current requested product is KDUS Bitnomial-listed crypto
> perpetual futures. US Perps FIX/SBE API and UAT specifications are published, but the
> selected-contract UAT rollout, account entitlement, onboarding credentials/CompIDs, FCM
> arrangement, and production cutover status are unverified. This
> document's Spot-only proposal is historical and is superseded by
> `AEGIS-7-KRAKEN-US-FUTURES-READINESS-GATE-v1.0.md`. See `LIVE-READINESS-STATUS.md` for
> current test and deployment facts.

> **Purpose:** define a measurable path from the current AEGIS-7 research lab to a robust market-intelligence platform, with a conditional, separately authorized live pilot only after all research, execution, security, operational, provider, and human-approval gates pass. No return or profit is guaranteed or implied.

---

## 1. Executive summary

AEGIS-7 should evolve from a quantitative research and paper-execution laboratory into an **evidence-weighted market-intelligence system**. Its advantage should come from better point-in-time data, market-microstructure understanding, regime awareness, cross-market context, calibrated uncertainty, conservative portfolio risk, and an auditable record of forecasts and failures—not from maximizing the number of trades or adding complexity for its own sake.

The system must be able to abstain. A valid output is `NO_TRADE` whenever data is stale, evidence is conflicting, uncertainty is excessive, estimated net edge does not exceed costs, risk limits fail, or the current regime is outside the model's validated domain.

The existing v0.5.2 project already includes useful foundations: deterministic paper/replay infrastructure, features and order-book utilities, calibration tools, portfolio-risk calculations, hash-chained audit, recovery, Kraken public measurement tooling, Kraken Spot private read/validate-only helpers, and Futures demo-only reads. It does **not** currently have an implemented Kraken Spot `Venue` adapter or a live order lifecycle. All submit/cancel/amend paths remain disabled. The current release is explicitly NO-GO for live trading.

This specification adds six research capabilities:

1. **Data integrity and event-time substrate** — reliable, immutable, point-in-time market observations.
2. **Microstructure intelligence** — order flow, liquidity survival, absorption, spread, impact, and markouts.
3. **Regime and change intelligence** — detection of unstable, novel, or deteriorating market conditions.
4. **Cross-market information mapping** — conditional lead-lag and price-discovery analysis across assets and venues.
5. **Forecast, uncertainty, and selective-decision stack** — calibrated distributions, abstention, and net-edge estimation.
6. **Forecast memory and adversarial validation** — a durable record that attempts to disprove every claimed edge.

A seventh, separate authority layer handles portfolio limits and any future execution. Intelligence models may propose; only deterministic risk authority may approve; the venue adapter may act only when a separate release and human authorization explicitly permit it.

## 2. Evidence baseline and current boundaries

### 2.1 v0.5.2 source inspection

The inspected source archive is `TA1-AEGIS7-v0.5.2-live-readiness-hardening.zip` with SHA-256:

`fd84b61ca17ac5bba69f118b0ec289550bcc2229f0c650d2dd2ab4d645881c9c`

The archive contains the Kraken public measurement collector and analyzer, their tests, and `test_kraken_public_measurement.py`. Its `pyproject.toml` pins `websockets==17.4`; it does not declare `ta1-aegis7-paper-lab==0.5.1` as a dependency. The v0.5.2 archive is therefore treated as the self-contained source baseline for the v0.5.1 measurement capability. Do not install v0.5.1 alongside it as an implicit resolver choice. Pin the exact v0.5.2 source/wheel hash in downstream builds.

### 2.2 Local verification performed while preparing this specification

The v0.5.2 archive was extracted and the following checks were run locally:

| Check | Result | Boundary |
|---|---|---|
| Original v0.5.2 pytest suite | **202 tests passed** | Ran on Python 3.13.5 with installed `websockets 16.0`; project metadata pins 17.4, so a clean pinned-environment CI rerun is still required. |
| `python -m ta1 --version` | **PASS: 0.5.2** | Local package import. |
| `python -m ta1 doctor` | **PASS** | Static/offline stage; `live_trading_allowed=false`, derivatives disabled, no live-order modules present. |
| Offline synthetic `demo` | **PASS** | Six audit rows, one synthetic trade, one closed simulated position; not natural fills or profitability evidence. |
| Standalone `verify-audit` | **PASS** | Fresh synthetic ledger verified, six rows, no errors. |
| Live Kraken network collection | **REPORTED_NOT_REPRODUCED** | A later local run was reported with 720 daily and 720 hourly bars per asset, but its CSVs/manifest are absent from this repository. Do not use its summary figures as reproducible evidence until the manifest and outputs are restored and checked. |
| Kraken Spot live order lifecycle | **NOT IMPLEMENTED** | No Kraken Spot `Venue` adapter; submit/cancel/amend remain disabled. |
| Render deployment | **VERIFIED READ-ONLY — 2026-12-27** | Both latest Render deploys were marked `live`. v0.5.2 health/state/CVaR/audit GETs and v0.7.0 health returned HTTP 200; both report simulated posture. Actual services are Free with no persistent disk, while `render.yaml` Starter + disk remains unapplied. See `LIVE-READINESS-STATUS.md`. |

The v0.5.2 readiness report also records 202 passing tests, but explicitly retains NO-GO. The v0.5.1 measurement report describes public `Ticker` and `OHLC` collection for XBTUSD, ETHUSD, and SOLUSD, plus descriptive volatility, return, tail-loss, drawdown, volume, and correlation analytics. It does not establish a high-frequency, persistent Level-2/Level-3 order-book dataset or any profitable strategy.

### 2.2.1 Post-spec verification update (2026-12-27, local deployment agent)

The following was verified after the table above was drafted and supersedes its live-collection and Render rows:

- **Exact pinned-environment run:** the integrated v0.5.2 Render bundle (96 files) passed **211 tests** on Python 3.12 with `pytest 9.2.0` and `websockets 17.4` (the exact pins), plus independent audit-chain verification and tamper rejection. This supplements the 202-test engine-only run recorded above; it is not a substitute for CI on the exact baseline archive hash in §2.1.
- **Live Kraken collection:** an earlier run is recorded as DNS-blocked in `MEASUREMENT-RUN-REPORT.md`. A later note claimed a successful collection and reported 720 daily and hourly bars per asset, but the generated CSVs and manifest are not in this repo. That later collection remains `REPORTED_NOT_REPRODUCED`; it is descriptive OHLC only and provides no L2/L3 history or out-of-sample edge.
- **Render:** both latest deploys were marked `live` in Render's read-only resource data. The v0.5.2 viewer returned HTTP 200 on health, state, CVaR, and audit-tail GET routes; credentials were not configured, orders were disabled, and CVaR was unavailable without a dataset. The v0.7.0 URL timed out once and then returned HTTP 200 with simulated mode and a fresh tick. Both actual services report Free plan and no persistent disk; the Starter + 1 GB disk in `render.yaml` is not applied.
  - Branches: `render-v0.5.2` at `8c3763a` (parent `4f9cc66`); `render-public` at `65e304b`.
- **Live-money status is unchanged: NO-GO.** No live orders were placed; order submission remains disabled. Current target is KDUS U.S. crypto perpetuals; see the product-specific gate for account entitlement, UAT provisioning, and production cutover status.

### 2.3 Existing modules to preserve and reuse

The inspected v0.5.2 package already contains, among others:

- `ta1/audit.py` — canonical hash-chain audit, verification, checkpoints, and optional anchor functions.
- `ta1/marketdata.py`, `ta1/book.py`, `ta1/ws_feed.py` — market-data quality, book and feed foundations.
- `ta1/features.py` — returns, realized volatility, trend, OBI, microprice, trade-flow imbalance, intensity, toxicity, composite scores, and entry checks.
- `ta1/calibration.py`, `ta1/buckets.py` — calibration and fill-rate/timeout research.
- `ta1/portfolio.py`, `ta1/portfolio_risk.py`, `ta1/sizing.py` — Bayesian edge, allocation, covariance, bootstrap, tail risk, and sizing.
- `ta1/gates.py`, `ta1/state.py`, `ta1/engine.py`, `ta1/venue.py` — risk gates, state, deterministic engine, and current venue abstraction.
- `ta1/paper.py`, `ta1/replay.py`, `ta1/stress.py` — paper fill model, replay, and synthetic stress.
- `ta1/attribution.py`, `ta1/nearmiss.py` — attribution, near-miss and markout research.
- `ta1/recovery.py` — recovery and reconciliation foundations.
- `ta1/kraken.py`, `ta1/kraken_private.py`, `ta1/kraken_futures.py` — public ticker, Spot private read/validate-only and Futures demo-read boundaries as documented in v0.5.2.

Do not replace the existing `ta1.audit` implementation with a second ledger format. Extend its existing event payloads and anchor process with schema-versioned intelligence events. Any schema migration must be explicit and accompanied by a verifier compatibility test.

### 2.4 Current live-money NO-GO rationale

The existing evidence does not establish a positive out-of-sample edge. The earlier walk-forward results were negative on BTC, ETH and SOL, and the reported 177-decision shadow run had zero natural entries and zero fills. The v0.5.2 readiness report identifies missing Kraken Spot venue integration, actual order lifecycle testing, sufficient natural fill evidence, external audit anchoring, restart/reconciliation drills, kill-switch/alert testing, and independent security, operational, legal, tax, and jurisdictional review.

Passing unit tests, synthetic demos, paper fills, or UAT tests cannot by themselves establish profitable execution or authorize live capital.

## 3. Objectives, non-objectives, and design principles

### 3.1 Objectives

- Build an immutable, point-in-time, multi-source dataset with lineage and quality scores.
- Measure microstructure and cross-market information at event time, not just candle close.
- Classify market regimes and detect changes that invalidate model assumptions.
- Estimate predictive distributions and net expected value after realistic costs.
- Calibrate uncertainty and deliberately abstain outside validated conditions.
- Preserve every forecast, action, non-action, model version, and eventual outcome.
- Evaluate research using leakage-resistant, preregistered, adversarial protocols.
- Keep risk decisions deterministic, independent, and capable of vetoing every model.
- Define a strictly gated path to a limited live pilot without enabling it automatically; the current product target is controlled by the KDUS U.S. futures gate.

### 3.2 Non-objectives

- No promise of “almost guaranteed” gains, daily income, or any fixed profit target.
- No strategy tuned to hit a desired dollar-per-day number.
- No LLM-generated order instructions or natural-language override of risk controls.
- No automatic strategy self-modification in production.
- No live trading until selected-contract availability, account entitlement, FCM/clearing, UAT provisioning, provider certification, product-specific risk review, and production cutover are confirmed. Public US Perps API docs do not establish access for this account. The earlier Spot-only pilot assumption is historical and does not authorize KDUS futures.
- No claim that a high backtest Sharpe, hit rate, or synthetic fill rate proves future performance.
- No use of unlicensed, non-point-in-time, or unverifiable datasets.

### 3.3 Design principles

1. **Evidence before complexity:** establish a simple baseline before adding a model.
2. **Point-in-time correctness:** every feature must be computable only from data available at its decision timestamp.
3. **Fail closed:** stale, incomplete, contradictory, or out-of-domain data must result in `NO_TRADE`.
4. **Separation of powers:** forecasters propose; risk authority approves; venue adapters execute only under a separate permission gate.
5. **One audit authority:** the existing `ta1.audit` chain remains authoritative.
6. **Reproducibility:** data, code, configuration, models, and outputs are hash-addressed.
7. **Human release control:** no metric automatically activates live trading.

## 4. Target architecture

```text
External feeds and historical sources
  |-- Kraken Spot public REST / WebSocket
  |-- Later: approved additional spot venues
  |-- Later: derivatives data (read-only research only)
  |-- Later: on-chain and macro datasets
        |
        v
[1] Adapters -> Normalizer -> Clock/Sequence/Data-Quality Gate
        |
        v
[2] Immutable Raw Store + Point-in-Time Feature Store + Dataset Manifest
        |
        +--> [3A] Microstructure Intelligence
        +--> [3B] Regime / Change-Point Intelligence
        +--> [3C] Cross-Market Intelligence
                    |
                    v
             [4] Forecast Ensemble
                    |
             [5] Calibration / Uncertainty / OOD Gate
                    |
             [6] Expected-Net-Edge + Selective Decision Policy
                    |
             [7] Deterministic Portfolio Risk Authority
                    |
         +----------+-----------+
         |                      |
         v                      v
 [Paper / Replay only]   [Future isolated Live Authority]
         |                      |
         +-----------+----------+
                     v
      [8] Existing ta1.audit + Forecast Memory
                     |
                     v
      [9] Adversarial Research / Promotion Gate
```

Public Render deployment remains a read-only viewer and research status surface. It must not become the live execution host merely because the source tree contains additional research modules. Any future live service must be isolated, private by default, separately deployed, separately permissioned, and independently reviewed.

## 5. Proposed package structure

Add new, testable research modules without replacing stable v0.5.2 components:

```text
ta1/
  intelligence/
    __init__.py
    contracts.py             # shared immutable data contracts
    integrity.py             # timestamp, sequence, staleness and source checks
    microstructure.py        # OFI, queue imbalance, absorption, liquidity survival
    regimes.py               # HMM, change-point and OOD state estimates
    cross_market.py          # lead-lag, basis and conditional transmission
    forecasts.py             # benchmark/ensemble forecast registry
    uncertainty.py           # calibration, intervals, selective abstention
    decision.py              # edge-after-cost and decision proposal; no execution
    memory.py                # forecast/outcome records backed by ta1.audit
    registry.py               # model/data/config version and artifact hashes
  research/
    datasets.py               # point-in-time dataset builder and manifests
    sampling.py               # event/dollar/volume bars and CUSUM filters
    labeling.py               # triple-barrier and horizon labels
    validation.py             # purged walk-forward and embargo protocols
    adversarial.py            # stress, ablation, PBO/DSR and counterexamples
    promotion.py              # evidence-policy evaluation; defaults to NO-GO
  tools/
    collect_kraken_book.py    # only after feed contract and storage design pass
    build_intelligence_set.py
    run_research_matrix.py
```

The names above are proposed. During implementation, inspect actual v0.5.2 symbols and import behavior first. Do not duplicate existing functions or create competing state, audit, risk, or venue authorities.

## 6. Normative module interfaces

The following are target contracts, not claims that these classes currently exist. Use frozen/immutable dataclasses, explicit schema versions, UTC nanoseconds, finite-number checks, and typed return values. Avoid passing unstructured dictionaries between core modules except for versioned event payloads.

### 6.1 Shared contracts (`ta1.intelligence.contracts`)

```python
@dataclass(frozen=True)
class MarketEvent:
    schema_version: str
    event_id: str
    source: str
    venue: str
    instrument: str
    product: str                 # spot | perpetual | future | index
    event_type: str              # trade | book_snapshot | book_delta | ticker | bar | funding
    event_time_ns: int           # exchange event time, UTC
    receive_time_ns: int         # local receive time, UTC
    sequence: int | None
    payload: Mapping[str, object]
    raw_payload_sha256: str

@dataclass(frozen=True)
class DataQuality:
    source: str
    instrument: str
    as_of_ns: int
    event_lag_ms_p50: float | None
    event_lag_ms_p99: float | None
    gap_count: int
    duplicate_count: int
    parse_error_count: int
    stale: bool
    completeness: float
    status: str                  # healthy | degraded | rejected

@dataclass(frozen=True)
class FeatureSnapshot:
    schema_version: str
    snapshot_id: str
    as_of_ns: int
    instrument: str
    feature_set_version: str
    values: Mapping[str, float]
    quality_status: str
    input_event_hashes: tuple[str, ...]

@dataclass(frozen=True)
class RegimePosterior:
    as_of_ns: int
    labels: tuple[str, ...]
    probabilities: Mapping[str, float]
    change_probability: float
    out_of_domain_score: float
    model_version: str

@dataclass(frozen=True)
class ForecastDistribution:
    as_of_ns: int
    instrument: str
    horizon_ms: int
    return_quantiles: Mapping[str, float]
    probability_up: float
    probability_down: float
    probability_flat: float
    expected_gross_return_bps: float
    model_version: str
    training_data_hash: str

@dataclass(frozen=True)
class CostEstimate:
    as_of_ns: int
    instrument: str
    fee_bps: float
    spread_bps: float
    slippage_bps: float
    impact_bps: float
    uncertainty_bps: float
    model_version: str

@dataclass(frozen=True)
class DecisionProposal:
    as_of_ns: int
    instrument: str
    action: str                  # no_trade | paper_candidate
    expected_net_return_bps: float
    expected_net_risk_ratio: float | None
    confidence_status: str
    abstention_reasons: tuple[str, ...]
    feature_snapshot_id: str
    forecast_model_version: str

@dataclass(frozen=True)
class ForecastOutcome:
    forecast_id: str
    label_end_ns: int
    realized_mid_return_bps: float
    executable_return_bps: float | None
    realized_cost_bps: float | None
    outcome_label: str
    provenance_hash: str
```

`Mapping` objects must be serialized deterministically before hashing. Store probabilities as finite values in `[0, 1]` and validate their sum within a defined tolerance. Never silently coerce missing values to zero.

### 6.2 Adapter contract (`ta1.intelligence.sources`)

```python
class MarketDataSource(Protocol):
    def history(self, instruments, start_ns, end_ns, event_types): ...
    def subscribe(self, instruments, event_types): ...
    def health(self) -> DataQuality: ...
```

Responsibilities:

- Use explicit allowlisted endpoints and product types.
- Normalize symbols, timestamps, side conventions, decimals, and event types.
- Preserve original payload bytes or canonical raw representation and its hash.
- Emit sequence gaps, reconnects, stale subscriptions, and clock offsets as data-quality events.
- Separate source time from local receive time.
- Do not fabricate missing book deltas or interpolate trade prints.
- Provide a replayable historical interface using the same normalized event schema as live collection.

### 6.3 Integrity and normalization (`integrity.py`)

`validate_event(event) -> EventValidation`; `update_quality(event, prior_state) -> DataQuality`; `allow_features(quality, horizon, policy) -> bool`.

Reject invalid sequence transitions, impossible timestamps, non-finite prices/quantities, crossed or malformed books, unknown instruments, stale feeds, and incomplete book state. If a reconnect occurs, rebuild a full snapshot before resuming derived book features. No dependent forecast may run while its source state is invalid.

### 6.4 Microstructure engine (`microstructure.py`)

`compute_features(events, book_state, as_of_ns, horizon_config) -> FeatureSnapshot`.

Initial features:

- Multi-level order-flow imbalance and queue imbalance.
- Microprice deviation from mid-price.
- Aggressive buy/sell volume imbalance and trade intensity.
- Spread, depth, depth slope, and estimated price impact.
- Liquidity replenishment and withdrawal rates.
- Liquidity survival near touch and at selected depth bands.
- Absorption candidates: high aggressive flow with weak price response.
- Short-horizon realized volatility and volatility-of-volatility.
- Markout by horizon after observed flow shocks.
- Near-miss and failed-move descriptors.

Never label an inferred iceberg, stop hunt, spoof, or manipulation event as fact based solely on public order-book data. Use neutral labels such as `displayed_liquidity_withdrawal` or `absorption_candidate`, with confidence and provenance.

### 6.5 Regime engine (`regimes.py`)

`infer(features, recent_history, as_of_ns) -> RegimePosterior`.

Candidate states include quiet-range, directional trend, volatility expansion, liquidity impairment, correlation breakdown, event shock, and unknown/out-of-domain. `unknown` is a valid and important state. Regime output may tighten or disable a strategy; it must not by itself authorize an order.

### 6.6 Cross-market engine (`cross_market.py`)

`estimate_transmission(aligned_features, as_of_ns, windows) -> CrossMarketSnapshot`.

Estimate conditional lead-lag across BTC/ETH/SOL and, only when separately collected, same-asset spot/derivatives and cross-venue series. Use strict timestamp intersections, rolling cross-correlation, lagged regression/VAR baselines, and conditional information measures as research candidates. Report uncertainty and stability. Do not use correlation as proof of causality or use future observations to align asynchronous series.

### 6.7 Forecast ensemble (`forecasts.py`)

`predict(feature_snapshot, regime, model_registry) -> ForecastDistribution`.

Provide a baseline forecast and candidate model forecasts in parallel. Record model version, input feature hash, training period, data hash, hyperparameter hash, and inference timestamp. A model must not train online in the production process. Candidate retraining occurs offline and requires an independent promotion decision.

### 6.8 Calibration and abstention (`uncertainty.py`)

`assess(forecast, calibration_state, regime, quality) -> ConfidenceAssessment`.

Required outputs: calibrated probabilities, prediction interval, expected calibration error, ensemble disagreement, OOD score, calibration sample count, and one or more abstention reasons. If calibration is unavailable for the current regime/horizon/instrument, abstain rather than borrowing a calibration curve without evidence.

### 6.9 Decision policy (`decision.py`)

`evaluate(forecast, uncertainty, regime, costs, constraints) -> DecisionProposal`.

Net edge definition:

`expected_net_return = expected_gross_return - fees - spread - slippage - market_impact - funding_or_carry - uncertainty_reserve`.

A candidate is not eligible merely because expected net return is positive. Require a positive conservative lower confidence bound, validated conditions, minimum edge-to-cost margin, and risk authority approval. All failed checks produce a reason-coded `no_trade`.

### 6.10 Risk, allocation, and execution separation

Research allocation may reuse `ta1.portfolio`, `ta1.portfolio_risk`, `ta1.sizing`, and `ta1.gates`, after their present contracts are inspected. The intelligence package must not call a broker or private order endpoint.

`RiskAuthority.evaluate(proposal, portfolio_state, risk_config, data_quality) -> RiskDecision` must be deterministic, finite-safe, auditable, and default to reject. It must enforce maximum position, gross/net exposure, concentration, drawdown, tail-risk, liquidity, stale-data, and regime constraints. Risk authority must remain effective if every forecasting model is compromised.

The current `ta1.venue.Venue` abstraction and `ExecutionEngine` are paper/simulated in the public release. Kraken publishes a US Perps FIX/SBE API contract, but the account's entitlement, enabled endpoints, FIX dictionary/SBE schema delivery, and UAT session credentials are not verified. A future KDUS adapter must implement that product-specific contract and pass venue tests before any live authority is considered. The v0.5.2 Spot/Futures helpers are not that adapter.

### 6.11 Forecast memory and audit (`memory.py`)

`record_forecast(...)`, `record_decision(...)`, `record_outcome(...)`, `record_model_promotion(...)` must append schema-versioned events through the existing `ta1.audit.AuditLog`. Use the same chain and verifier. No second hash-chain format is permitted.

Persist both actions and abstentions. Outcome linkage must use a stable `forecast_id` and a predeclared horizon/label policy. Store raw data hashes and model/config identities. Apply an external anchor/checkpoint policy for deployed audit files; a local hash chain alone does not protect against suffix truncation or full-file replacement.

## 7. Required datasets and collection plan

### 7.1 Tiered data plan

| Tier | Data | Intended use | Gate |
|---|---|---|---|
| 0 - Existing | Kraken Spot ticker and completed OHLC for XBTUSD, ETHUSD, SOLUSD | Long-horizon baseline, descriptive risk, cross-asset returns | Verify collection on networked host; preserve manifest and hashes. |
| 1 - Core addition | Spot trades and Level-2 book snapshots/deltas, spread/depth, sequence, receive timestamps | Microstructure, impact, liquidity survival, realistic paper fills | Must pass feed completeness, reconnect and timestamp tests. |
| 2 - Context | Approved additional spot venues; derivatives funding/open interest/basis/liquidations as read-only data | Conditional information flow and positioning context | Separate source contracts, licensing, and product-risk review. |
| 3 - Enrichment | On-chain flows, stablecoin activity, network metrics, macro releases with point-in-time vintages | Event and structural context | Use source-vintage timestamps and provenance; test revisions/lookahead. |
| 4 - Proprietary | AEGIS-7 forecasts, abstentions, counterfactual outcomes, fill/markout/error and regime history | Proprietary model evaluation and learning | Append-only, audited, reproducible, access-controlled. |

Do not assume that the existing hourly/daily OHLC collector supplies Tier 1 data. It does not. Futures data collection does not mean Futures trading is authorized or supported.

### 7.2 Minimum event schema

Each normalized record must include:

- `schema_version`, `event_id`, `source`, `venue`, `instrument`, and `product`.
- `event_type`, exchange `event_time_ns`, local `receive_time_ns`, and `sequence` where available.
- A normalized payload, raw-payload SHA-256, and ingestion software version.
- Feed-health state, reconnect generation, and any data-quality flags.
- For trades: price, base quantity, quote notional, side/aggressor if explicitly supplied, and trade identifier.
- For book events: snapshot/delta marker, side, price, quantity, sequence range, and book checksum if supplied by venue.
- For candles: interval, open/high/low/close, volume, trade count if supplied, and explicit final/complete flag.
- For derivatives: contract identifier, mark/index/spot references, funding interval and rate, open-interest units, and source timestamp.

### 7.3 Storage and lineage

- Keep raw source events immutable, compressed and partitioned by source/product/instrument/date.
- Store normalized events separately from raw payloads.
- Store feature snapshots with input event hashes, feature code version and configuration hash.
- Store labels with barrier/horizon configuration and label-end timestamp.
- Store dataset manifests with time coverage, missing intervals, symbol mappings, source terms, licensing notes, and SHA-256 hashes.
- Prefer Parquet for historical feature/event tables and JSONL for append-only audit/event records; keep schema versions explicit.
- Never silently rewrite historical values after vendor corrections; create a new dataset version and preserve the original vintage.

### 7.4 Proprietary AEGIS-7 labels

Prioritize data ordinary candle-only research tends to discard:

- Liquidity survival/withdrawal after price approaches a displayed depth level.
- Absorption candidates and subsequent markout distribution.
- Failed breakouts and failed continuation events.
- Prediction decay by signal family, regime, and horizon.
- Forecast disagreements and calibration failure.
- Reasons for abstention and counterfactual market paths after abstention.
- Feed outages, clock offsets, sequence gaps, stale-book intervals, and recovery latency.
- Paper-order queue assumptions compared with subsequent observed trade flow.

Counterfactual results are not fills. Preserve the distinction between observed mid-price outcome, simulated executable outcome, UAT order result, and actual production fill.

## 8. Model candidates and selection order

| Intelligence task | First baseline | Candidate models | Selection caution |
|---|---|---|---|
| Direction/return distribution | Logistic/linear regression, ridge/elastic net | Gradient boosting (e.g. LightGBM/CatBoost), quantile regression, small TCN | Promote only on incremental net value after costs; keep a simple fallback. |
| Event labels | Fixed horizon baseline | CUSUM sampling + triple-barrier labels; calibrated classifiers | Purge overlapping labels; do not leak barrier end time. |
| Microstructure | OFI, queue imbalance, microprice, trade intensity | Regularized nonlinear models, point-process/Hawkes candidates | Check latency, feed completeness and feature decay. |
| Regimes | Rolling volatility/correlation thresholds | Gaussian HMM, Bayesian online change-point detection, robust clustering | Preserve unknown state; test false alarms and detection delay. |
| Cross-market | Rolling lagged correlation/regression | VAR, sparse VAR, transfer-entropy candidates | Conditional and time-varying; no causal claim from association. |
| Uncertainty | Empirical calibration bins | Platt/isotonic calibration, conformal intervals, ensemble disagreement | Regime-specific calibration requires enough independent observations. |
| Portfolio | Equal risk / constrained mean-variance baseline | Shrinkage covariance, robust optimization, conservative fractional Kelly | Never allow optimizer to override hard risk limits. |
| Anomaly / OOD | Rule-based quality checks | Robust covariance, isolation forest, density/embedding methods | OOD means abstain; it is not a directional signal. |

Defer reinforcement learning and large sequence models until (a) high-quality point-in-time datasets exist, (b) the execution simulator has been validated against representative order-book outcomes, and (c) simple models show repeatable edge. LLMs may summarize research and generate testable hypotheses, but must not produce numerical trading authority or bypass deterministic controls.

## 9. Experiment protocol

Every candidate strategy or feature family must follow this protocol. No experiment may be promoted because of an attractive equity curve alone.

### 9.1 Preregister the hypothesis

Before inspecting the final evaluation period, record:

- Hypothesis and economic mechanism.
- Target instrument/product and forecast horizon.
- Feature definition, source, sampling and label policy.
- Training, validation, embargo and final holdout date ranges.
- Baselines and ablations.
- Transaction-cost, latency, queue and impact assumptions.
- Metrics, thresholds, test family and planned number of experiments.
- Explicit conditions under which the hypothesis is rejected.

Hash and retain the preregistration. Changes create a new experiment ID; never overwrite a failed experiment.

### 9.2 Dataset and leakage controls

- Strict chronological splits. No random train/test split for time series.
- Purge observations whose label horizons overlap a validation/test boundary; apply an embargo at least as long as the maximum label horizon plus the measured data-latency allowance.
- Fit scalers, imputers, feature selectors, calibration and hyperparameters on training data only.
- Use point-in-time macro/on-chain revisions and exchange symbol metadata.
- Ensure every feature's `as_of_ns` is no later than its forecast timestamp.
- Freeze a final untouched holdout; do not use it for iterative model selection.
- Report effective sample size and dependence; a thousand overlapping labels are not a thousand independent trades.

### 9.3 Walk-forward evaluation

- Minimum 8 chronological out-of-sample folds for model comparison.
- Target at least 12 months of point-in-time history and at least 3 materially different regimes before considering promotion; if the strategy's horizon or market history requires more, extend it.
- Evaluate each instrument separately and as a portfolio.
- Require at least 500 non-overlapping OOS decision/trade opportunities for a preliminary edge claim; require at least 100 outcomes in each regime claimed as validated. If sample counts are lower, mark the result `INSUFFICIENT_EVIDENCE`.
- Run a final untouched holdout only after all design choices are frozen.

### 9.4 Baselines and ablations

Compare at minimum:

1. `NO_TRADE` / cash baseline.
2. Existing AEGIS-7 baseline strategy or signal, frozen at a named commit.
3. Simple transparent trend/momentum or mean-reversion baseline appropriate to the horizon.
4. Proposed new feature/model alone.
5. Full model stack.
6. Full model with each major intelligence family removed in turn.
7. A shuffled/negative-control feature set to expose spurious learning.

A new component is useful only if it adds statistically and economically meaningful value to the frozen baseline or reduces risk at equivalent return.

### 9.5 Cost and execution realism

Include actual fee tier assumptions, maker/taker distinctions, spread crossing, slippage, market impact, funding/carry if relevant, rejected orders, partial fills, queue position uncertainty, latency, data gaps and missed opportunities. Use conservative fills. Stress costs at 1.5x and 2.0x measured levels; test P99 and 2x-P99 latency; test widened spreads and reduced depth. If a strategy relies on a maker fill, it must not assume a fill simply because the bar touched the limit price.

### 9.6 Statistical review

- Use moving-block or stationary bootstrap to preserve serial dependence.
- Report one-sided and two-sided confidence intervals as appropriate.
- Correct for multiple testing using a declared procedure (e.g. White's Reality Check/SPA, false-discovery control) and report the Deflated Sharpe Ratio and Probability of Backtest Overfitting where applicable.
- Report net expectancy, distribution, Sharpe/Sortino, drawdown, CVaR/expected shortfall, turnover, capacity and tail-event contribution.
- Show results by asset, regime, month, volatility bucket and liquidity bucket.
- Independently reproduce the best result from a clean checkout and frozen dataset.

### 9.7 Forecast memory and post-run analysis

Record each forecast before its outcome is observable. Later append the outcome at the predeclared horizon. Do not rewrite the forecast. Monitor calibration drift, prediction decay, feature drift, regime frequency, fill-model error and strategy decay. A failed or rejected model remains in the registry with its failure reason.

## 10. Acceptance thresholds and promotion gates

All numeric thresholds below are **proposed default engineering gates**, not universal scientific laws or a guarantee of safety. Review them against the actual instrument, horizon, strategy, venue, fee tier, capacity, risk mandate and data distribution before baselining. Any threshold change must be preregistered and approved before evaluating the affected test set.

### 10.1 Gate A - Data integrity

| Metric | Proposed acceptance threshold |
|---|---|
| Required fields and schema validation | 100% of records either valid or explicitly quarantined; no silent coercion. |
| Feed completeness during declared collection windows | At least 99.5%; every gap is identified and marked. |
| Sequence continuity | No unresolved sequence gap in a book state used for a decision. Rebuild snapshot after reconnect. |
| Timestamp quality | P99 receive lag within the predeclared horizon budget; for horizons >= 60 seconds, target <= 500 ms. Tighter horizons require tighter limits. |
| Staleness | Any critical feed older than its source/horizon threshold forces `NO_TRADE`. |
| Reproducibility | Dataset manifest and raw/normalized hashes reproduce exactly from a clean replay. |

### 10.2 Gate B - Model and calibration quality

| Metric | Proposed acceptance threshold |
|---|---|
| Probability calibration | Expected calibration error (ECE) <= 0.05 on untouched OOS data, with reliability diagrams and bin counts. |
| Calibration skill | Brier score or log-loss improves on a declared uncalibrated/base-rate reference. |
| Conformal interval coverage | Nominal 90% interval has 87%-93% empirical OOS coverage, with useful width versus baseline. |
| OOD behavior | All OOD/unknown-regime cases abstain; false-negative OOD cases included in stress review. |
| Ensemble disagreement | Threshold preregistered; high disagreement causes abstention, not averaging into false certainty. |

Calibration does not establish profitability. A calibrated model can be consistently wrong about economic value.

### 10.3 Gate C - Economic edge and robustness

| Metric | Proposed acceptance threshold |
|---|---|
| OOS net expectancy | Positive after all estimated fees, spread, slippage, impact and carry. |
| Bootstrap lower bound | One-sided 95% moving-block-bootstrap lower confidence bound for net expectancy is > 0. |
| Fold consistency | At least 70% of OOS folds have positive net expectancy; no fold breaches the approved loss budget. |
| Regime consistency | Positive net expectancy in each regime claimed as live-eligible; untested/rare regimes are disabled. |
| Risk-adjusted performance | Net Sharpe >= 1.0 is a screening floor, never a sole promotion criterion; target >= 1.5 for stronger evidence. Include Sortino and tail metrics. |
| Drawdown and tail risk | Maximum drawdown and 95%/99% expected shortfall remain inside the written strategy risk budget in OOS and stress tests. |
| Multiple testing | DSR significance at 5% or better and PBO <= 10%, where the estimators are applicable and sample size supports them. |
| Incremental value | Full stack beats frozen baseline with positive paired OOS difference after costs, or achieves a materially lower drawdown/tail loss at equivalent net return. |
| Capacity | Edge remains positive at the intended notional after estimated impact and conservative fill assumptions. |
| Cost stress | Net expectancy remains positive at 1.5x observed costs; 2.0x cost stress must remain within the predeclared risk budget. |

### 10.4 Gate D - Paper/shadow evidence

- At least 90 calendar days of continuous or explicitly accounted-for shadow/paper observation after the model, feature set and risk config are frozen.
- At least 300 completed, non-synthetic paper order lifecycle observations with realistic conservative book/queue assumptions; report opportunities, no-fills, partials, cancels, rejects and stale-data skips. These remain paper observations, not actual exchange fills.
- No unresolved duplicate-order, stale-state, negative-balance, unexplained position, audit-chain, or recovery incident.
- Paper fill-model error and markout distributions are measured against subsequent observed market data; disclose uncertainty bands.
- All model/strategy changes reset or separately version the observation window.

If the strategy naturally produces too few opportunities to meet the sample threshold, do not loosen the filter to generate trades. Extend observation or retain `INSUFFICIENT_EVIDENCE`.

### 10.5 Gate E - Venue, security and operations

- An account-provisioned KDUS adapter implements the published FIX/SBE contract and current `Venue` contract without changing existing engine semantics; contract tests cover contract metadata, order types, precision, minimum size, fees/funding, timeouts and rejection behavior.
- Approved KDUS UAT contract tests cover submit, validate, amend/cancel-replace where supported, partial fill, duplicate client ID, unknown submission, reconnect, execution stream, and balance/order/position reconciliation. Every scenario must pass before promotion; ambiguous outcomes enter `UNKNOWN` and block blind resubmission.
- At least 50 repeated tests for each critical ambiguous/failure/reconnect scenario, with deterministic fault injection and preserved reports.
- Restart/recovery with open simulated/UAT positions is reconciled to authoritative venue state; the system stops for human intervention if reconciliation is incomplete.
- Out-of-band kill switch, alert delivery, rate-limit handling, stale-feed stop, audit verifier, external anchor, and incident escalation are demonstrated end-to-end.
- Independent security review, dependency/SBOM review, secrets review, threat model, access review, and penetration test of the public/private boundary are complete.
- Legal, jurisdictional, tax, exchange eligibility and operational review is documented by qualified humans.

UAT is not a substitute for production contract validation, and mocked tests are not proof of venue behavior.

### 10.6 Gate F - Human live-pilot authorization

All preceding gates are necessary but not sufficient. Before first live order, a human approval record must identify:

- exact repository commit, package hashes, model hashes, dataset hashes and configuration hash;
- venue, account, instrument, Spot product and allowed order types;
- absolute maximum pilot capital and maximum notional;
- per-trade risk, aggregate open risk, daily loss stop and pilot drawdown stop;
- monitoring owner, incident contact, kill-switch operator and recovery procedure;
- key permissions, rotation schedule and withdrawal prohibition;
- approval expiry, rollback version and criteria for immediate suspension.

The software must remain `live_trading_allowed=false` until that separate approval is recorded and the live authority is enabled through a deliberate release process. Passing a metric or receiving an API credential must never flip the flag.

## 11. Risk policy and safe-state behavior

### 11.1 Mandatory hard stops

Immediately reject new risk and enter a defined safe state on:

- stale/incomplete feed, unresolved sequence gap, clock anomaly or invalid book;
- audit verification failure, missing anchor, state-recovery mismatch or unexplained balance/position;
- high change-point probability, unknown/out-of-domain state, or unavailable calibration;
- cost estimate missing, non-finite or above allowed threshold;
- model version/hash mismatch or unapproved configuration;
- order submission timeout with unknown venue outcome;
- exchange/API rate-limit or repeated error threshold breach;
- kill-switch activation or operator uncertainty.

A stop should not assume that existing positions are flat. It must stop new entries, preserve current state, query/reconcile venue state when permitted, and alert the operator. Protective actions must be venue-specific and pretested; never blindly repeat a potentially duplicated order.

### 11.2 Risk budgets

The strategy risk mandate must define maximum single-position risk, portfolio exposure, concentration, per-day loss, peak-to-trough drawdown, expected shortfall, liquidity participation and maximum adverse slippage. The exact dollar amount cannot be inferred from the historical research or from a desired profit target. The policy should use explicit absolute caps as well as proportional limits.

The following ceilings were a Spot-only **historical draft** and are withdrawn for the current KDUS futures target. Do not apply them to futures, leverage, or margin. Any future pilot needs a product-specific risk policy and independent review; venue minimums that conflict with that policy mean NO_TRADE.

### 11.3 Portfolio allocation

Use equal-risk/strict capped baselines first. Covariance shrinkage and Bayesian edge posteriors may be evaluated as research tools. Fractional Kelly is not a license to take large risk: cap it independently, include parameter uncertainty, and default allocation to zero when edge or covariance is unavailable. Correlated BTC/ETH/SOL exposure must be treated as concentrated common-factor risk, not three independent bets.

## 12. Phased implementation plan

| Phase | Scope and deliverables | Exit criteria |
|---|---|---|
| 0 - Baseline lock | Pin v0.5.2 archive/wheel hashes; run clean Python 3.11/3.12 CI with `websockets==17.4`; retain test, doctor, demo and verifier reports; document exact source branch/commit. | All original tests and smoke checks pass in the declared supported environment; no live paths. |
| 1 - Data substrate | Build event schema, raw/normalized storage, dataset manifests, integrity gate and Kraken public collectors. First priority: reliable completed OHLC, trades, and Spot L2 snapshots/deltas with timestamp/sequence coverage. | Gate A passes on a representative collection window; replay reproduces exact normalized data. |
| 2 - Baselines and memory | Implement forecast IDs, no-trade baseline, event labels, triple-barrier/CUSUM research, feature snapshots and forecast memory using `ta1.audit`. | Every forecast/outcome joins deterministically; existing ledger verifier remains authoritative; leakage tests pass. |
| 3 - Intelligence modules | Implement microstructure, regime, cross-market models and a transparent forecast ensemble. | Unit/integration tests, ablations and shadow evaluation; no execution permission. |
| 4 - Adversarial validation | Freeze hypotheses; run purged walk-forward, final holdout, costs, bootstraps, DSR/PBO, stress, negative controls and independent reproduction. | Gates B and C pass; otherwise iterate or archive as failed/insufficient. |
| 5 - Extended paper/shadow | Use existing PaperVenue/replay only after validating fill assumptions; collect natural market observations and lifecycle evidence. Public Render remains read-only. | Gate D passes; zero-entry/no-fill periods remain visible, never masked. |
| 6 - KDUS UAT and operations | Implement against the public US Perps FIX/SBE spec after selected-contract UAT availability, account entitlement, FCM/clearing, endpoint route, credentials/CompIDs, and provider schema access are confirmed; run UAT lifecycle, recovery, kill-switch, monitoring, audit, security and operations drills. | Account-provisioned UAT certification and Gate E pass with signed reports; production order code remains disabled until Gate F and confirmed production cutover. |
| 7 - Conditional KDUS live pilot | Separate private service/release; exact product and contract, product-specific margin/funding/liquidation controls, confirmed production engine, explicit human authorization and private absolute capital cap. | Gate F approved; staged caps, reconciliation and live monitoring verified. Any breach disables orders and rolls back to paper. |
| 8 - Controlled expansion or withdrawal | Expand instruments, notional, or order types only through a new evidence review. Revalidate after model, venue, fee, market or risk-policy change. | New approval for each material expansion; no automatic increase based on profits. |

### 12.1 Live-pilot rollout sequence

1. Release candidate built from a clean, signed commit; verify SBOM and artifact hashes.
2. Confirm read-only account state and exact balances; verify no open orders/positions before starting.
3. Enable only the exact provider-approved instrument and contract after its margin, funding, liquidation and minimum-size rules have been independently reviewed; set private absolute capital and exposure caps.
4. Enable one small, human-supervised order only after explicit approval; verify exchange acknowledgement, execution stream, fill, fees, balance, position and audit event match.
5. Reconcile after every order and at restart. A submission with unknown result blocks all duplicate submits until human/venue reconciliation.
6. Review live slippage, fees, markouts, rejected/partial orders, outages and losses against paper assumptions. Suspend if out of tolerance.
7. Keep pilot capital and notional fixed during the observation window. Performance gains do not automatically increase size.
8. Expand only through a new written approval; if evidence deteriorates, disable live authority and revert to paper.

The pilot is a test of production execution and risk controls, not proof of a permanent profit stream. The live phase is conditional and may never be approved if evidence is insufficient.

## 13. Operational, deployment and security design

- Keep the public Render demo read-only. Existing public endpoints and `403` restrictions are not a live gateway.
- Use one worker for any append-only audit writer unless a tested concurrency/locking design is introduced.
- Persist the audit chain and checkpoints; export signed/offsite anchors to an independently controlled destination.
- Separate public dashboard, research workers, and any future private execution service.
- Do not expose private endpoints, account balances, API error details, model weights, internal datasets or control operations publicly.
- Secrets must be held in a secrets manager, not code, prompts, logs, archives or GitHub. Use least-privilege API keys; no withdrawal permission. Use separate keys for read-only monitoring and UAT validation.
- Pin direct and transitive dependencies, generate an SBOM, scan vulnerabilities, and maintain reproducible builds.
- Apply immutable release artifacts and explicit rollback configuration.
- Monitor feed quality, data age, process health, memory/disk, API errors, audit anchor age, forecast calibration and risk gate status.

## 14. Reporting and status vocabulary

Use these labels in all AEGIS-7 reports:

- `PASS_LOCAL_EXACT_VERSION` — test ran and passed against the named exact source/version.
- `FAIL_LOCAL_EXACT_VERSION` — test ran and failed against the named exact source/version.
- `PENDING_NOT_RUN` — not tested; never infer success.
- `PASS_UAT` — verified against the named venue demo/UAT environment, with evidence.
- `PASS_DEPLOYMENT` — verified against the actual hosted service, with URL, timestamp and response evidence.
- `INSUFFICIENT_EVIDENCE` — sample size, data quality or statistical confidence is inadequate.
- `NO_GO` — release or live-authority gate is not satisfied.

Every report must identify source archive SHA-256, Git commit, package version, Python/dependency versions, OS, command, timestamp, test count, logs/report hash, environment, and limitations.

## 15. Immediate work queue

1. Re-run v0.5.2 tests in a clean supported Python environment with `websockets==17.4`; preserve the report.
2. Define and validate the canonical event schema and point-in-time dataset manifest.
3. Collect versioned market data for research. Keep Kraken Spot data clearly labeled as context; do not present it as KDUS futures data. Add product-specific data only after the provider confirms the U.S. contract and feed.
4. Add forecast memory and decision/abstention records through the existing `ta1.audit` chain.
5. Establish baselines and preregister the first microstructure experiment.
6. Build regime and cross-market studies only after timestamp alignment and sufficient sample depth.
7. Keep current Render public demo read-only and keep the live-money flag NO-GO.

## 16. References and source basis

### Project artifacts inspected

- `TA1-AEGIS7-v0.5.2-live-readiness-hardening.zip` (source archive; SHA-256 recorded in Section 2.1).
- `TA1-AEGIS7-v0.5.2-live-readiness-report.md` (explicit NO-GO decision, implemented hardening, validation and remaining gaps).
- `TA1-AEGIS7-v0.5.1-kraken-measurement.zip` and `TA1-AEGIS7-v0.5.1-measurement-report.md` (public Kraken measurement collector, scope and network limitations).
- Existing v0.5.2 code paths listed in Section 2.3.

### Exchange contract references already named in the project report

- Kraken Spot API key permissions: https://docs.kraken.com/exchange/guides/rest/api-keys
- Kraken Spot private REST signing: https://support.kraken.com/articles/360029054811-what-is-the-authentication-algorithm-for-private-endpoints-
- Kraken Spot order lifecycle: https://docs.kraken.com/exchange/guides/general/order-lifecycle
- Kraken Futures REST authentication: https://docs.kraken.com/exchange/guides/futures/rest
- Kraken Futures demo environment: https://support.kraken.com/ca/articles/360024809011-api-testing-environment-derivatives

---

## Final policy statement

AEGIS-7 remains a research and paper-trading system until every required gate has passed and a separate human authorization is recorded. The earlier Spot-only pilot proposal is historical. The current requested target is KDUS Bitnomial-listed crypto perpetual futures. Public US Perps FIX/SBE and UAT specifications exist, but selected-contract UAT availability, account entitlement, onboarding, FCM/clearing, UAT certification, and production cutover remain unverified. No derivative order integration is enabled. No result in this document promises or guarantees financial gains.
