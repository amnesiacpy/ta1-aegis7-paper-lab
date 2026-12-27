# TA-1 AEGIS-7 Elite Intelligence Research Specification — v1.2

## Volume II: Deep Technical Annex — v1.2 Integrated Revision

| Field | Value |
| --- | --- |
| Document ID | AEGIS7-EIRS-1.2-DTA |
| Version | 1.2.0 (PROPOSED) |
| Date | 2026-12-27 |
| Status | Proposed engineering and research specification — **not implemented** |
| Relationship to prior versions | v1.2 supersedes v1.1 as the deep technical annex. It extends v1.0 (AEGIS7-EIRS-001) and folds the accepted cross-review additions from the Lumo review (see `AEGIS-7-Cross-Review-and-Novelty-Register-v1.0.md`). v1.1 is retained in history; where versions conflict, v1.2 controls technical detail. |
| System baseline | Original integrated v0.5.2 bundle: 211 tests; current readiness branch: 238 tests on exact pins. See `LIVE-READINESS-STATUS.md` for the current operational state. |
| Operational posture | Paper/research only; **live-money status remains NO-GO** |
| Licence baseline | MIT |

> **Status honesty (binding on every reader).** Sections marked VERIFIED describe what exists in
> v0.5.2 and what was actually observed. Everything else — every module, interface, schema,
> algorithm, threshold, gate and deployment stage in this annex — is **PROPOSED** and has not
> been implemented or validated. No profitability, safety or return is promised or implied.
> Live trading is a conditional future phase that requires all evidence gates **and** a separate
> human authorization record. No metric, credential, or model output can flip that flag.

> **Current product-scope update (2026-12-27):** the earlier Spot-only pilot language in
> this specification is historical. The current requested target is Kraken Derivatives
> US Bitnomial-listed crypto perpetual futures. Public US Perps FIX/SBE API and UAT specs
> exist. The migration guide says equity perps move first and crypto perps follow about a
> month later, without an exact cutover date. Selected-contract UAT availability, account
> entitlement, onboarding credentials/CompIDs, FCM/clearing, and production cutover are
> unverified; no derivatives order integration or live authority exists. The
> product-specific gate in `AEGIS-7-KRAKEN-US-FUTURES-READINESS-GATE-v1.0.md` controls.
> The local readiness branch also adds finite/malformed evidence-input rejection; that
> change does not implement a trading signal, a Kraken venue, or any order capability.

### Normative language

Requirement statements use **MUST**, **MUST NOT**, **SHOULD**, **SHOULD NOT**, **MAY** in the
RFC 2119 sense. Each requirement carries an ID (`DO-`, `ET-`, `MS-`, `IF-`, `LK-`, `ST-`,
`EX-`, `RG-`, `OB-`, `DP-`). A requirement is satisfied only when a named test or evidence
artifact demonstrates it; otherwise its status is `PENDING_NOT_RUN`.

### Requirement ID families

| Prefix | Area | Section |
| --- | --- | --- |
| DO- | Data ontology | 2 |
| ET- | Event-time pipeline | 3 |
| MS- | Model stack | 4 |
| IF- | Interfaces | 5 |
| LK- | Leakage controls | 6 |
| ST- | Statistical testing | 7 |
| EX- | Execution realism | 8 |
| RG- | Risk governance | 9 |
| OB- | Observability | 10 |
| DP- | Conditional deployment pathway | 11 |

---

## 1. Scope, baseline, and status vocabulary

### 1.1 Verified baseline carried forward (unchanged by this annex)

Status tags used in summaries: **[V]** verified present in v0.5.2 or directly observed; **[P]** proposed work (not implemented); **[N]** explicit non-goal. Requirement IDs are proposed unless evidenced.

| Statement | Status |
| --- | --- |
| Original v0.5.2 integrated bundle passed **211 tests** on Python 3.12, `pytest 9.2.0`, `websockets 17.4`; the readiness branch passed **238 tests** with those pins; audit chain/tamper checks passed | VERIFIED; scope recorded in `LIVE-READINESS-STATUS.md` |
| A later local Kraken Spot OHLC run was reported as successful, but its data and manifest are not in this repository; do not treat its summary statistics as reproducible evidence yet | REPORTED_NOT_REPRODUCED |
| Walk-forward out-of-sample hit rates ≤ ~50% with negative mean test returns; earlier 60-second shadow run: 177 decisions, 0 entries, 0 fills | VERIFIED |
| No Kraken Spot or KDUS `Venue` adapter exists; submit/cancel/amend remain disabled. US Perps API/UAT specs are public, but selected-contract UAT availability, this account's entitlement, credentials/CompIDs, FCM route, and production cutover are unverified | VERIFIED |
| Both latest Render deploys were marked live; v0.5.2 read-only routes and v0.7.0 health returned HTTP 200. Both actual services report Free plan and no persistent disk; `render.yaml` Starter + disk is unapplied. | VERIFIED for the named check only |
| Live-money trading | **NO-GO** |

Everything that follows is proposed work that must earn promotion through the gates in v1.0
§10 and the evidence pathway in §11 of this annex.

---

## 2. Data ontology (DO)

### 2.1 Ontology principles

- **DO-001 — Single canonical meaning.** Every concept has one definition in a controlled
  vocabulary registry; modules MUST NOT invent synonyms (e.g. `qty`, `size`, `volume`).
- **DO-002 — Bitemporal truth.** Every record carries both the time the fact was true in the
  world (event/valid time) and the time AEGIS-7 knew it (record/knowledge time).
- **DO-003 — Immutability.** Raw and normalized records are append-only. Corrections are new
  vintages; historical rows MUST NOT be overwritten.
- **DO-004 — Addressability.** Every entity has a stable deterministic identifier and a
  content hash; identifiers and hashes are what memory, lineage and reconciliation join on.
- **DO-005 — Typed money and size.** Money, prices and quantities are stored as exact
  decimal strings or integer ticks/scaled integers — never binary floating point.
- **DO-006 — Provenance by construction.** Each derived record references the IDs/hashes of
  its inputs; provenance is a graph, not a comment.

### 2.2 Canonical entity model

| Entity | Stable key | Natural/venue keys | Core attributes | Relationships |
| --- | --- | --- | --- | --- |
| Venue | `venue_id` | venue name, environment (prod/uat) | venue type, status, terms version | instruments, sources, accounts (future) |
| Instrument | `instrument_id` | `venue_id` + `venue_symbol` | canonical base/quote asset, product (spot/perp/future/index), multiplier, tick size, lot/precision rules, fee schedule, active window | venue, order book, trades, orders, fills |
| Asset | `asset_id` | canonical symbol | aliases (e.g. XBT↔BTC), class, decimal places | instruments |
| SourceFeed | `source_id` | venue, endpoint family, protocol | allowlist status, cadence, outage history | raw events |
| MarketEvent | `event_id` | source sequence, trade id or snapshot id | event_type, timestamps, sequence, payload, raw hash | instrument, source, generation |
| FeatureSnapshot | `snapshot_id` | deterministic hash of as_of + feature version + inputs | values, quality, feature code version, input hashes | MarketEvent lineage, forecasts |
| Forecast | `forecast_id` | deterministic of snapshot + model version + horizon | distribution, probabilities, uncertainty, validity window | feature snapshot, model, decision |
| Decision | `decision_id` | deterministic of forecast + policy version | action, net-edge estimate, abstention codes | forecast, risk decision, order intent |
| RiskDecision | `risk_decision_id` | deterministic of decision + risk config hash | approve/reject/clip, rule hits, limits state | decision, config |
| OrderIntent | `client_order_id` | caller-generated idempotency key | instrument, side, type, qty, price, tif, expiry | decision, risk decision |
| VenueOrder | `venue_order_id` | venue-supplied | state, fills, rejects, fees | order intent, fills |
| Fill | `fill_id` | venue trade/exec id | price, qty, fee, liquidity flag | order, position |
| Position | `position_id` | account + instrument | qty, avg price, mark, unrealized, as_of | fills |
| DataQuality | `dq_id` | deterministic of source + window | lag, completeness, gaps, stale, status | source, events |
| Incident | `incident_id` | monotonic + date | severity, cause, state, actions | service, risk, orders |
| ModelVersion | `model_id` | name + semver + artifact hash | params hash, training data hash, calibration hash | forecasts, promotions |
| DatasetManifest | `manifest_sha256` | content-addressed | coverage, row counts, gaps, hashes, licence | experiments, models |
| AuditAnchor | `anchor_id` | chain head hash + time | chain head, external timestamp/proof | audit chain |
| Experiment | `experiment_id` | registered ID | preregistration hash, config, status, evidence | datasets, models, decisions |

### 2.3 Identifiers, instruments, and metadata

- **DO-010 — Canonical instrument ID.** Format `venue:product:base/quote` (e.g.
  `kraken:spot:XBT/USD` where the venue symbol is preserved separately). A versioned mapping
  table MUST translate venue symbols to canonical assets; XBT→BTC alias rules are explicit
  and versioned, never implicit.
- **DO-011 — Contract specification snapshot.** Instrument metadata MUST be stored
  point-in-time and versioned: tick size, price/qty precision, minimum order size, order
  types, fee tier source, status (online/cancel-only/reduced), effective-from/to times.
- **DO-012 — Venue environment separation.** `prod`, `uat`/demo and `paper` instruments carry
  distinct `venue_id`/environment tags. Paper identity MUST NOT be presented as a venue fill.
- **DO-013 — Currency and units.** Quote currency, base quantity units and any multiplier
  are explicit fields; derivatives carry contract/multiplier and settlement definitions even
  when used read-only for research.
- **DO-014 — Deterministic order key.** For venues without an idempotent client order ID,
  `client_order_id` is deterministic over `(account, instrument, decision_id, attempt)` and
  persisted before submission; retries reuse it only under the reconciliation policy.

### 2.4 Event taxonomy

| Category | Events | Notes |
| --- | --- | --- |
| Market input | `trade`, `book_snapshot`, `book_delta`, `quote`, `ticker`, `bar`, `funding`, `mark_price`, `index_price`, `open_interest`, `liquidation` | Raw or normalized; derivatives are research-only data |
| Derived intelligence | `feature_snapshot`, `regime_posterior`, `cross_market_snapshot`, `forecast`, `uncertainty_assessment`, `decision`, `abstention` | Deterministic re-computable from inputs + code/config |
| Risk & control | `risk_decision`, `limit_change`, `kill_switch`, `safe_state`, `resume`, `config_change` | Authoritative, append-only, never model-generated |
| Execution | `order_intent`, `order_submitted`, `order_ack`, `order_reject`, `cancel_request`, `cancel_ack`, `fill`, `partial_fill`, `position_snapshot`, `reconciliation` | Paper/UAT/live tagged; live authority disabled pre-Gate F |
| Research | `experiment_registered`, `dataset_published`, `backtest_completed`, `promotion_decision`, `demotion` | Evidence chain |
| Operations | `service_start`, `heartbeat`, `incident_opened`, `incident_closed`, `alert_raised`, `audit_anchor` | Observability & audit |
| Proprietary labels | `label_outcome`, `markout`, `liquidity_survival`, `failed_move`, `forecast_calibration` | Derived from outcomes; see v1.0 §7.4 |

### 2.5 Bitemporal model

| Time field | Meaning | Set by |
| --- | --- | --- |
| `event_time_ns` | When the fact occurred at the venue (exchange timestamp) | Venue |
| `receive_time_ns` | When AEGIS-7 received it | Ingest |
| `ingest_time_ns` | When durable storage accepted it | Store |
| `process_time_ns` | When a derived computation ran | Compute |
| `decision_time_ns` | Feature/label knowledge cutoff used for a decision | Decision policy |
| `valid_from_ns` / `valid_to_ns` | Instrument/config/metadata validity interval | Metadata management |
| `recorded_at_ns` | When a record version was written | Store |
| `knowledge_from_ns` | Earliest time the record was available to any decision | Integrity layer |
| `label_end_ns` | When a forward outcome became fully known | Labeler |

Requirements:
- **DO-020.** Every record exposes at least `event_time_ns`, `receive_time_ns`,
  `knowledge_from_ns`, and `recorded_at_ns` (when applicable to its kind).
- **DO-021.** Historical "as-of" queries MUST resolve on knowledge time, not merely event time.
  A corrected value discovered later MUST NOT appear in an earlier decision's feature set.
- **DO-022.** Corrections (e.g. venue trade busts, metadata changes) are new record vintages
  keyed by original identifier; old vintages remain queryable for audit.

### 2.6 Common envelope and numeric conventions

Every serialized record shares a common envelope (normative shape):

```json
{
  "schema_version": "1.1.0",
  "kind": "market_event | feature_snapshot | forecast | decision | ...",
  "id": "<stable deterministic id>",
  "parent_ids": ["<input ids/hashes>"],
  "source": {"venue_id": "...", "feed_id": "..."},
  "instrument_id": "kraken:spot:XBT/USD",
  "event_time_ns": 0,
  "receive_time_ns": 0,
  "knowledge_from_ns": 0,
  "recorded_at_ns": 0,
  "sequence": 0,
  "quality": {"status": "healthy|degraded|rejected", "flags": []},
  "payload": {},
  "payload_sha256": "<hex>",
  "software_version": "<git commit>",
  "schema_registry_id": "..."
}
```

- **DO-030.** Prices/quantities in payloads use exact decimal strings (e.g. `"49726.30"`)
  or integer ticks; internal analytics may convert to `float64` only after exact validation
  and MUST record the conversion/tolerance policy.
- **DO-031.** All numeric fields MUST be finite; NaN/Infinity MUST be rejected at validation
  and MUST NOT be serialized.
- **DO-032.** Canonical hashing: JSON with sorted keys, compact separators, UTF-8, no
  ambiguous number formatting (integers/strings only; floats prohibited in hashed payloads).
- **DO-033.** Enumerations are closed and versioned; unknown enum values propagate as
  `UNKNOWN` and MUST NOT be silently dropped or coerced.
- **DO-034.** Timestamps are UTC nanoseconds since Unix epoch (`int64`); durations are
  monotonic nanoseconds; no local time zone, no naive timestamps.

### 2.7 Quality states, quarantine, and correction

States: `RECEIVED → VALIDATED → NORMALIZED → AVAILABLE`, with side paths
`QUARANTINED` (schema/sequence anomaly, replayable) and `REJECTED` (unrecoverable bad input).
A record in `QUARANTINED`/`REJECTED` MUST NOT feed features unless a documented recovery
policy reconstructs trustworthy state.

- **DO-040.** Every quality decision is itself an event with reason codes and counts.
- **DO-041.** Feed health is a first-class entity with lag percentiles, completeness,
  gap/duplicate/parse counts, stale flag and status.
- **DO-042.** Missing data is represented as missing. Imputation, if ever used, is a feature
  policy with a recorded flag and MUST NOT masquerade as observed data.

### 2.8 Lineage and provenance graph

`RawFeed → NormalizedEvents → FeatureSnapshot → Forecast → Decision → RiskDecision →
OrderIntent → VenueOrder/Fill → Position → Outcome/Label → Calibration/Report`.

- **DO-050.** Each node stores parent IDs/hashes; traversal from any forecast to raw bytes
  MUST be possible offline.
- **DO-051.** Dataset manifests record coverage, counts, gaps, symbol mappings, source terms,
  licence notes, code/config versions and SHA-256 of raw and normalized partitions.
- **DO-052.** Reproducibility check: given manifest + code commit, replay MUST reproduce
  normalized hashes and feature values exactly (modulo declared nondeterminism, which is
  prohibited in core paths).

### 2.9 Storage and retention (proposed)

| Layer | Format | Partitioning | Retention |
| --- | --- | --- | --- |
| Raw immutable | compressed JSONL/objects with raw bytes and hashes | source/venue/instrument/date/hour | ≥ experiment lifetime; legal/terms permitting |
| Normalized events | Parquet / columnar | same + schema_version | same |
| Features/labels | Parquet | feature_set_version/instrument/date | reproducible from raw; retain manifests |
| Audit/forecast memory | append-only JSONL via existing `ta1.audit` chain | single writer, checkpointed | long-term; external anchor for deployed files |
| Aggregates/reports | Parquet/JSON/Markdown | versioned | long-term |

- **DO-060.** Raw bytes are preserved where the source permits and the source terms allow;
  otherwise a canonical lossless normalized form plus hash is stored.
- **DO-061.** External anchoring is required for deployed audit files; a local hash chain
  alone cannot prevent suffix truncation or whole-file replacement.
- **DO-062 — Claim boundary.** The local `ta1.audit` chain is tamper-evident for records
  present when verified, but it is NOT by itself truncation-resistant (tail removal or
  whole-file replacement is possible). No truncation-resistance, complete-history, or
  immutable-against-tail-deletion claim is permitted unless a verified external tail anchor
  exists with recorded identifier, timestamp, and proof. Otherwise evidence MUST state
  "local chain verified; no external tail anchor".

### 2.10 Ontology governance and versioning

- **DO-070.** `schema_version` semver: minor = backward-compatible additive; major = breaking.
  Readers MUST tolerate only declared versions and MUST fail closed on unknown majors.
- **DO-071.** Every schema change ships with migration notes, dual-read tests and verifier
  compatibility tests; audit schema changes require an explicit migration event.
- **DO-072.** A schema registry documents each field: name, type, units, nullability,
  semantic meaning, allowed range, owner and change history.

---

## 3. Event-time pipeline (ET)

### 3.1 Time discipline

- **ET-001.** Order market events by `(event_time_ns, sequence, ingest_time_ns, event_id)`
  with a documented tie-break rule; never rely on arrival order alone.
- **ET-002.** Local clock offset versus exchange time MUST be continuously estimated and
  stored as quality telemetry (p50/p99/max drift, NTP/PTP sync status).
- **ET-003.** A configured drift/staleness limit breached MUST mark the feed degraded and
  block dependent features/decisions (NO_TRADE).
- **ET-004.** Duration measurements use a monotonic clock; event ordering uses UTC event time.

### 3.2 Pipeline stages

```text
source adapter -> validate schema/values -> dedup (idempotency key) -> sequence & clock gate
  -> append immutable raw -> normalize to canonical envelope -> event store (append-only)
  -> watermark / late-event router -> book builder & derived state
  -> feature engine (as-of decision_time) -> model layer -> decision -> risk authority
  -> paper or (future isolated) venue adapter -> forecast memory & audit anchor
```

- **ET-010.** Every stage is idempotent; retries MUST NOT duplicate records or double-count.
- **ET-011.** Each stage emits lag/latency metrics and error counters.
- **ET-012.** A failure in any stage fails closed for decisions depending on it; the pipeline
  continues to preserve raw input for replay where feasible.

### 3.3 Watermarks, late data, and revisions

- **ET-020.** Watermark = highest observed `event_time_ns` minus a declared allowed lateness
  window per event type; state is emitted only when the watermark passes the needed horizon.
- **ET-021.** Events arriving after their window are `LATE`: they are stored, flagged, and
  excluded from the affected already-emitted aggregates (bitemporal rule). Re-computation,
  if any, yields a new dataset/feature vintage.
- **ET-022.** Late/duplicate/reordered rates are measured; exceeding thresholds degrades the
  feed and requires operator review.

### 3.4 Order-book reconstruction and sequence integrity

- **ET-030.** Book state is built from a full snapshot plus contiguous sequence deltas. A
  delta whose predecessor sequence is not the last applied state MUST NOT be applied; enter
  `RESYNC_REQUIRED`.
- **ET-031.** On reconnect/gap: rebuild from a fresh snapshot before any derived feature is
  available again; emit a `book_resync` event with timing.
- **ET-032.** Reject/quarantine crossed, negative, non-finite or malformed books; validate
  best bid < best ask (allowing documented auction states).
- **ET-033.** Apply the venue's provided checksum where available; mismatches trigger resync.
- **ET-034.** Book depth is bounded and the truncation policy is explicit. Snapshots/deltas
  are reconciled by deterministic rule and tested with reorder and replay fixtures.

### 3.5 Deduplication and idempotency

- **ET-040.** Idempotency key for market events = `(source_id, instrument_id, event_type,
  sequence)` or `(venue trade id)`; conflicting payload for the same key is quarantined and
  raises an integrity alert.
- **ET-041.** Write path uses content-addressed keys so retries overwrite nothing and
  duplicate ingestion is joined by idempotency, yielding effectively-once effects.

### 3.6 Feature time semantics and online/offline parity

- **ET-050.** Every feature declares its input window, max event age, warmup length, and
  `as_of` semantics. Features MUST be computable in one pass over events with
  `knowledge_from_ns ≤ decision_time_ns` and `event_time_ns ≤ decision_time_ns`.
- **ET-051.** No feature may depend on an event whose `knowledge_from_ns` exceeds the
  decision timestamp (see LK controls).
- **ET-052.** Offline replay and online inference MUST use the same code path and produce
  identical values on the same inputs (contract test with fixed fixtures).
- **ET-053.** Warmup: features emit `WARMING_UP`/insufficient history until the declared
  minimum sample is met; models MUST abstain in that state.
- **ET-054.** Feature validity carries a max age; expired features cause abstention.

### 3.7 Sampling and bars

- **ET-060.** Time bars are usable only when explicitly marked complete/final; incomplete
  current candles MUST be excluded from historical training.
- **ET-061.** Proposed information-driven sampling: tick bars, volume bars, dollar bars,
  range bars, CUSUM-event bars. Each sample records its open/close event times, constituents
  and a deterministic close rule; thresholds are preregistered per instrument/horizon.
- **ET-062.** Sampling parameters are versioned and are features of the experiment, not
  tunables chosen after seeing results.

### 3.8 Labeling at event time

- **ET-070.** Triple-barrier labels use only the event-time path following entry:
  first-touch of upper/lower/time barrier, with costs from the declared cost model; the
  label carries `label_start_ns`, `label_end_ns`, barrier config hash and touched barrier.
- **ET-071.** A label MUST NOT enter training before its `label_end_ns`/knowledge time
  (anti-leakage; see LK-014).
- **ET-072.** Overlapping labels are identified; effective independent sample size is
  reported (see ST).

### 3.9 Determinism and replay

- **ET-080.** Given identical raw inputs, code commit, config, schema and deterministic seeds,
  replay MUST produce byte-identical normalized events, features, labels and decisions.
- **ET-081.** Forbidden in deterministic paths: wall-clock time, naive hash iteration order,
  unseeded randomness, floating-point nondeterminism beyond declared tolerance.
- **ET-082.** A golden-fixture suite tests replay determinism and the future-shift/negative
  controls (see LK).

### 3.10 Backpressure, durability, crash recovery

- **ET-090.** Ingest is durable before acknowledgement; consumer offsets/checkpoints are
  committed only after durable downstream write.
- **ET-091.** Buffering/backpressure policies are explicit and observable; dropping events is
  never silent.
- **ET-092.** After a crash, recovery resumes from the last checkpoint, dedups by idempotency
  key, re-establishes book state via snapshot, and records a recovery event.

---

## 4. Model stack (MS)

### 4.1 Principles

- **MS-001 — Baseline first, complexity must pay.** Every added layer must demonstrate
  incremental out-of-sample net value or lower tail risk versus the frozen baseline.
- **MS-002 — Offline training only.** No production-process online learning or self-modifying
  policy. Retraining is offline, versioned and separately promoted.
- **MS-003 — Probabilistic and calibrated.** Uncertainty is an output, never a hidden
  afterthought.
- **MS-004 — Abstention is first-class.** "No reliable edge" is a valid prediction.
- **MS-005 — Explainable for risk.** The risk authority must be able to inspect features,
  regime, confidence and reasons without trusting an opaque score.
- **MS-006 — Model registry or no deployment.** An unregistered artifact is not eligible.

### 4.2 Layered stack (proposed)

| Layer | Name | Inputs | Outputs | Authority |
| --- | --- | --- | --- | --- |
| L0 | Data integrity | raw events | trustworthy validated events/quality | can block all |
| L1 | Event substrate | normalized events | bars/samples/book state | proposes samples |
| L2 | Features | event state | point-in-time feature snapshot | descriptive only |
| L3 | Market-state models | features | regime posterior, change probability, OOD | can disable |
| L4 | Conditional forecasts | features + regime | return/event distribution | proposes |
| L5 | Calibration & uncertainty | forecasts + calibration set | calibrated probabilities, intervals, coverage | can abstain |
| L6 | Meta-labeling / abstention | forecast + costs + quality | take/skip with confidence | can abstain |
| L7 | Net-edge estimator | calibrated forecast + cost model | expected net return and conservative lower bound | proposes |
| L8 | Risk authority | proposal + portfolio + risk config | approve/reject/clip | **veto only** |
| L9 | Portfolio/allocation | approved proposals | target weights under caps | constrained |
| L10 | Execution adapter | approved orders | paper/UAT/live actions | paper only until Gate F |

- **MS-010.** Layers L0–L9 MUST be runnable with no venue credentials; all tests exercise
  them offline.
- **MS-011.** L8 risk authority is independent of L1–L7 and deterministic; if every model is
  wrong or compromised it still rejects by default.

### 4.3 Feature families (proposed candidates, no claim of edge)

| Family | Example features | Cadence | Min history | Leakage/quality risks |
| --- | --- | --- | --- | --- |
| Liquidity & spread | spread, top-N depth, depth slope, quoted size | event/1s | days | stale books, crossed book, snapshot gaps |
| Order flow | OFI multi-level, queue imbalance, trade flow imbalance | event | days | aggressor side unknown, duplicates |
| Microprice & impact | microprice deviation, book pressure, markout | event | days | event ordering and latency |
| Volatility | realized vol, vol-of-vol, range | 1s–1h | weeks | incomplete bars |
| Regime | HMM state probabilities, change-point probability, OOD | 1m–1h | months | label leakage on fitted states, look-ahead standardization |
| Cross-market | rolling correlations, lead-lag coefficients, basis | event–1m | months | asynchronous timestamps, leakage via forward-fill |
| Derivatives context | funding, open interest, basis (read-only data) | hours | months | data licensing, revision timing |
| On-chain/macro | flows, activity, event windows | hours–days | months–years | publication lag/vintage, revisions |
| Quality context | lag, gap counts, reconnect flags, clock offset | event | immediate | using quality flags computed after the fact |

- **MS-020.** Every feature declares `available_at_ns` semantics and is tested for future
  dependence with the future-shift control (LK-030).
- **MS-021.** Stationarity/regime handling (returns, ratios, rolling normalization) is a
  modelling choice documented per experiment; scaling parameters are fit only on training data within each fold.

### 4.4 Candidate models by task

| Task | Baseline | Candidates (complexity order) | Minimum data to attempt | Key risks |
| --- | --- | --- | --- | --- |
| Direction / return | Logistic/linear; ridge/elastic net | regularized GBM (LightGBM/CatBoost), quantile regression | ≥ 12 months PIT; ≥ 500 non-overlapping OOS opportunities | overfit, feature leakage, regime drift |
| Event classification (triple-barrier) | Fixed-horizon logistic | GBM on event samples, calibrated classifiers, meta-labeling | sufficient independent events per barrier config | overlapping-label dependence |
| Microstructure | OFI/queue-imbalance heuristic | regularized nonlinear, Hawkes/point-process for arrivals | full L2/trade window incl. stress regimes | latency sensitivity, feed gaps |
| Regime | realized-vol/corr thresholds | Gaussian HMM (2–4 states), BOCPD, CUSUM, robust clustering | ≥ 12 months, ≥ 3 material regimes | false alarms, unstable states; fitted states leakage |
| Cross-market | lagged regression | VAR, sparse VAR, conditional lead-lag, transfer entropy (research) | aligned multi-asset PIT panel | asynchrony, spurious causality |
| Uncertainty | empirical calibration | Platt/isotonic, conformal, ensemble disagreement | adequate calibration sample per regime | small-sample calibration |
| OOD | rule-based quality checks | robust covariance/mahalanobis, isolation forest, density embeddings | long history | flagging already-seen regimes; OOD is not a signal |
| Portfolio | equal risk, constrained mean-variance | shrinkage covariance, robust optimization, conservative fractional Kelly | portfolio return history | optimizer overconfidence; must never override hard caps |
| Sequence/MLP/RL | — | small TCN, RL only later | only after data+simulator validation and simple edge evidence | simulator exploitation; not first |

- **MS-030.** Simpler model is the default; any complexity must show incremental OOS net
  value and pass the same gates as the baseline.
- **MS-031.** RL and large sequence models are deferred until (a) point-in-time L2 datasets
  exist, (b) the execution simulator is validated against real book outcomes, and (c) simple
  models show repeatable edge.

### 4.5 Training and artifact pipeline

1. Freeze dataset manifest hash and target/horizon definitions.
2. Split chronologically; fit all preprocessing, feature selection, calibration and
   hyperparameters on training folds only (nested CV where tuning occurs).
3. Train, then calibrate on a held-out calibration split inside training (never test).
4. Evaluate with purged walk-forward/CPCV; open final holdout once, after design freeze.
5. Produce a model card and artifact set: weights, feature list/version, preprocessing,
   calibration, config hash, environment lock, training data hash, code commit.
6. Register in the model registry; promotion requires Gate B/C evidence and a written record.

- **MS-040.** No training on the final test period. No hyperparameter search on it.
- **MS-041.** Artifacts are immutable and content-addressed; rollback is a pointer change.

### 4.6 Calibration and uncertainty

- **MS-050.** Probabilities MUST be calibrated on independent out-of-sample data; ECE,
  reliability diagrams, Brier/log-loss skill reported with bin counts.
- **MS-051.** Conformal/interval methods report nominal vs empirical coverage and width;
  coverage outside tolerance invalidates the uncertainty claim.
- **MS-052.** Calibration is conditioned on the dimensions the policy promises (instrument,
  horizon, regime) only when each cell has enough independent calibration samples; otherwise
  abstain or fall back to a more conservative pre-registered policy.

### 4.7 Abstention policy (priority-ordered, reason-coded)

Abstain with the first applicable code: `DATA_STALE`, `SEQ_GAP`, `BOOK_INVALID`,
`FEED_DEGRADED`, `WARMING_UP`, `MODEL_UNAVAILABLE`, `FEATURE_EXPIRED`,
`CALIBRATION_MISSING`, `OOD_STATE`, `REGIME_UNVALIDATED`, `COST_UNKNOWN`,
`NET_EDGE_NOT_POSITIVE`, `UNCERTAINTY_TOO_HIGH`, `ENSEMBLE_DISAGREEMENT`,
`RISK_LIMIT`, `INCIDENT_ACTIVE`.

- **MS-060.** Every abstention is recorded with code, context and a counterfactual outcome
  tracked later (not a fill).

### 4.8 Ensembling

- **MS-070.** Aggregation rule (mean/median/stacking), weights and disagreement thresholds are
  preregistered; weights do not update online.
- **MS-071.** High disagreement causes abstention or size reduction per policy, never
  confident averaging.

### 4.9 Forecast validity and decay

- **MS-080.** Each forecast carries `as_of_ns`, `valid_until_ns`, horizon and measured decay
  curve; expired forecasts are unusable.
- **MS-081.** Signal decay is estimated by horizon/regime and monitored in production.

### 4.10 Model lifecycle, drift, retraining

- **MS-090.** Registry fields: model id/semver, artifact hash, training data manifest hash,
  feature set version, calibration id, code commit, approval record, active window.
- **MS-091.** Champion/challenger evaluation; retraining is a new version with new evidence.
- **MS-092.** Drift monitors: feature distribution shift, calibration drift, regime mix,
  forecast error, coverage; breaches alert and can force abstention/demotion.
- **MS-093.** Demotion/rollback is immediate and recorded; no silent model swaps.

### 4.11 Language-model boundary

- **MS-100.** LLMs/outputs may summarize research, explain evidence, propose hypotheses or
  review artifacts; they MUST NOT emit numeric trading authority or call execution/risk
  APIs. Their outputs are untrusted hypotheses requiring human review and code/tests.

## 5. Interfaces (IF)

All interfaces below are **proposed**. They MUST use frozen dataclasses, schema versions,
UTC nanoseconds, exact decimals for money/size, finite checks, and explicit result/error
types. Modules communicate through these contracts; a module MUST NOT reach into another's
internal state.

### 5.1 Core protocol set

```python
class Clock(Protocol):
    def now_utc_ns(self) -> int: ...
    def monotonic_ns(self) -> int: ...
    def offset_estimate_ns(self, source: str) -> int: ...

class SourceAdapter(Protocol):
    def history(self, instrument_ids, start_ns: int, end_ns: int,
                event_types: tuple[str, ...]) -> "Iterator[RawRecord]": ...
    def subscribe(self, instrument_ids, event_types: tuple[str, ...]) -> None: ...
    def health(self) -> "DataQuality": ...

class IntegrityMonitor(Protocol):
    def validate(self, raw: "RawRecord") -> "EventValidation": ...
    def apply(self, event: "MarketEvent", state: "FeedState") -> "FeedState": ...
    def allow_features(self, quality: "DataQuality", horizon_ms: int,
                       policy: "QualityPolicy") -> bool: ...

class EventStore(Protocol):
    def append(self, records: Sequence["MarketEvent"]) -> "AppendResult": ...
    def stream(self, instrument_id: str, start_ns: int, end_ns: int,
               kinds: tuple[str, ...]) -> "Iterator[MarketEvent]": ...
    def asof(self, instrument_id: str, decision_time_ns: int) -> "BookState": ...

class FeatureView(Protocol):
    def features(self, instrument_id: str, as_of_ns: int,
                 feature_set_version: str) -> "FeatureSnapshot": ...
    def publish(self, snapshot: "FeatureSnapshot") -> None: ...

class Sampler(Protocol):
    def on_event(self, event: "MarketEvent") -> "EventSample | None": ...

class Labeler(Protocol):
    def label(self, entry_ns: int, instrument_id: str, barrier_config: "BarrierConfig",
              cost_model: "CostModel") -> "LabelResult": ...

class Forecaster(Protocol):
    version: str
    def predict(self, snapshot: "FeatureSnapshot",
                regime: "RegimePosterior | None") -> "ForecastDistribution": ...

class Calibrator(Protocol):
    version: str
    def calibrate(self, raw: "ForecastDistribution") -> "CalibratedForecast": ...

class UncertaintyEstimator(Protocol):
    def assess(self, forecast: "CalibratedForecast", regime: "RegimePosterior | None",
               quality: "DataQuality", config: "AbstentionPolicy") -> "ConfidenceAssessment": ...

class CostModelProvider(Protocol):
    def estimate(self, instrument_id: str, side: str, qty: Decimal,
                 order_type: str, as_of_ns: int) -> "CostEstimate": ...

class DecisionPolicy(Protocol):
    version: str
    def evaluate(self, forecast: "CalibratedForecast", confidence: "ConfidenceAssessment",
                 regime: "RegimePosterior | None", costs: "CostEstimate",
                 constraints: "DecisionConfig") -> "DecisionProposal": ...

class RiskAuthority(Protocol):
    config_hash: str
    def evaluate(self, proposal: "DecisionProposal", portfolio: "PortfolioState",
                 risk_config: "RiskConfig", quality: "DataQuality") -> "RiskDecision": ...

class ExecutionAdapter(Protocol):
    authority: str  # "paper" | "uat" | "live"  (live requires Gate F)
    def submit(self, intent: "OrderIntent") -> "OrderAck": ...
    def cancel(self, client_order_id: str) -> "CancelAck": ...
    def amend(self, client_order_id: str, patch: "OrderPatch") -> "OrderAck": ...
    def state(self, client_order_id: str) -> "VenueOrder": ...
    def reconcile(self) -> "ReconciliationReport": ...

class Memory(Protocol):
    def append(self, kind: str, payload: Mapping[str, object]) -> str: ...
    def outcome(self, forecast_id: str, outcome: "ForecastOutcome") -> str: ...
    def query(self, criteria: "MemoryQuery") -> "Iterator[Mapping[str, object]]": ...
    def verify(self) -> "AuditVerifyResult": ...

class PromotionEvaluator(Protocol):
    def evaluate(self, candidate: "ExperimentResult",
                 protocol: "ValidationProtocol") -> "ValidationReport": ...

class MetricsSink(Protocol):
    def emit(self, metric: "MetricPoint") -> None: ...
    def event(self, event: "OperationalEvent") -> None: ...
```

### 5.2 Interface rules

- **IF-001.** All public methods accept and return immutable, versioned types; no raw
  `dict` across core boundaries except inside `payload` of versioned events.
- **IF-002.** Every method returns an explicit result object; exceptions are reserved for
  programmer errors. Expected domain failures (stale data, unknown order state) are typed
  results with reason codes.
- **IF-003.** Interface implementations declare `supports_offline` and `supports_live` and
  MUST fail fast if used in an unsupported mode.
- **IF-004.** The forecasting stack MUST NOT import or call any venue/private execution
  module. Dependency direction is enforced by an import-boundary test.
- **IF-005.** RiskAuthority and ExecutionAdapter interfaces are the only ones with any
  execution vocabulary; the intelligence modules cannot construct OrderIntent objects
  without passing through risk authority.
- **IF-006.** Interface/contract tests run against every implementation and include property
  tests for invariants (finite values, monotone sequence, hash round-trip, idempotency).

### 5.3 Error taxonomy (proposed, closed set)

| Code | Meaning | Default effect |
| --- | --- | --- |
| `DATA_STALE` | feed older than allowed age | NO_TRADE, degraded telemetry |
| `SEQ_GAP` | missing sequence/delta | resync; NO_TRADE until rebuilt |
| `BOOK_INVALID` | crossed/corrupt/negative book | quarantine; NO_TRADE |
| `PARSE_ERROR` / `SCHEMA_UNKNOWN` | unparseable or unknown major schema | reject record; alert |
| `CLOCK_DRIFT` | clock offset beyond budget | degrade feed; NO_TRADE for affected horizons |
| `WARMING_UP` | insufficient history | abstain |
| `FEATURE_EXPIRED` | feature age > max | abstain |
| `MODEL_UNAVAILABLE` | model/version missing or failed | abstain; alert |
| `CALIBRATION_MISSING` | no valid calibration for cell | abstain |
| `OOD_STATE` / `REGIME_UNVALIDATED` | out of domain / not validated in regime | abstain |
| `COST_UNKNOWN` | cost model unavailable/invalid | abstain |
| `NET_EDGE_NOT_POSITIVE` | conservative net edge ≤ threshold | abstain |
| `UNCERTAINTY_TOO_HIGH` / `ENSEMBLE_DISAGREEMENT` | confidence gate | abstain or size clip |
| `RISK_LIMIT` | deterministic risk veto | reject |
| `AUDIT_INVALID` | audit verification failure | SAFE_STATE, operator alert |
| `RECONCILIATION_MISMATCH` | state differs from venue | SAFE_STATE; human intervention |
| `UNKNOWN_ORDER_STATE` | submission timeout/ambiguous ack | block resubmission; reconcile |
| `INCIDENT_ACTIVE` | open incident | NO_TRADE |

---

## 6. Leakage controls (LK)

### 6.1 Leakage taxonomy and controls

| ID | Class | Example | Mandatory control |
| --- | --- | --- | --- |
| LK-001 | Look-ahead price/event | feature uses trades after decision time | strict as-of join on knowledge time; ET-050/051 |
| LK-002 | Look-ahead metadata | using future instrument tick size/status | point-in-time metadata versions; DO-011 |
| LK-003 | Label leakage | label barrier end known before horizon | label availability gating (LK-014) |
| LK-004 | Overlapping label leakage | training and validation labels share future path | purge + embargo (LK-010/011) |
| LK-005 | Preprocessing leakage | scaler/imputer fit on all data | fit inside each training fold only |
| LK-006 | Feature-selection leakage | top-K features chosen using test labels | selection inside training fold |
| LK-007 | Hyperparameter tuning leakage | tuning on test / final holdout | nested CV; holdout sealed |
| LK-008 | Survivorship bias | delisted/rejected instruments dropped | retain delisted/renamed universe point-in-time |
| LK-009 | Selection/peeking bias | choosing best of many runs | preregistration; experiment count; ST-030 |
| LK-010 | Temporal leakage via chronological split | random split of time series | strict chronological splits |
| LK-011 | Leakage via forward-fill | filling missing bars from future data | as-of fills only; missing stays missing |
| LK-012 | Cross-sectional leakage | using contemporaneous cross-asset info not available at decision time | availability-time intersections; LK-015 |
| LK-013 | Revision/vintage leakage | using final macro/on-chain values in past decisions | point-in-time vintage data; record vintages |
| LK-014 | Label availability | training on a label whose outcome time is later than allowed | labels enter training only after `label_end_ns` |
| LK-015 | Asynchronous alignment leakage | pairing BTC at t with ETH at t+lag while pretending simultaneous | timestamp intersection with declared lag policy and delay budget |
| LK-016 | Order-book leakage | using future snapshot/delta sequence | sequence-consistent reconstruction; no future levels |
| LK-017 | Data-snoop / p-hacking | repeated testing until positive | multiple-testing correction; preregistration; archive all runs |
| LK-018 | Oracle leakage | using true fills/queue information not knowable | conservative simulator; no oracle state in features |
| LK-019 | Target leakage via label price | using entry price not available at decision | decision-time mid/quote snapshot only |
| LK-020 | Time-zone/clock leakage | naive/UTC mismatch shifting data | UTC-ns normalization; clock tests |

### 6.2 Leakage requirement set

- **LK-030 — Future-shift control.** For each candidate feature family, run the model on
  synthetically shifted-future data; scores MUST collapse toward baseline/random, proving no
  accidental future information.
- **LK-031 — Label-shuffle control.** Shuffle training labels; OOS performance MUST collapse
  to chance; any residual signal indicates pipeline leakage.
- **LK-032 — Time-travel test.** For a random sample of decisions, recompute features using
  only records with `knowledge_from_ns ≤ decision_time_ns`; results MUST match the stored
  snapshot bit-for-bit. This test runs in CI on every feature code change.
- **LK-033 — Availability audit.** Every feature declares its latest permitted knowledge time;
  an automated audit verifies the executed query window never exceeds it.
- **LK-034 — Leakage-free split test.** Unit tests assert that train/validation/test index
  sets are disjoint and chronologically ordered and that purge/embargo gaps exist.
- **LK-035 — Negative controls in every experiment report.** An experiment without the
  future-shift, label-shuffle and shifted-time null controls MUST be marked incomplete.
- **LK-036 — Final holdout seal.** Access to the final holdout requires a recorded
  preregistration hash and is logged; repeated holdout peeks invalidate the result.
- **LK-037 — All experiments recorded.** The number of experiments tried is stored and used
  in multiple-testing correction (ST-030).
- **LK-038 — Time-reversal control.** Reversing the time series MUST NOT reveal an edge;
  any apparent advantage is an artifact and blocks promotion.
- **LK-039 — Placebo-lag control.** Shifting the signal one bar/sample forward MUST collapse
  performance toward the baseline.
- **LK-040 — Future-poison control.** Appending synthetic future data from another regime
  MUST NOT improve validation metrics for decisions made before the cutoff.
- **LK-041 — Dataset-version pin control.** Re-running on two adjacent dataset versions MUST
  produce differences exactly matching the manifests; unexplained divergence is an incident.
- **LK-042 — Sentinel gate.** Failure of any leakage sentinel (LK-030..041) blocks all
  promotion until a root cause is reported and fixed.

---

## 7. Statistical testing (ST)

### 7.1 Hypotheses and estimands

- **ST-001.** Null hypotheses and primary estimands are preregistered per experiment. The
  primary estimand is usually net-of-cost expectancy per independent opportunity and/or
  return distribution conditional on a feature state — not raw hit rate alone.
- **ST-002.** Report effect size with uncertainty (confidence interval), not only p-values.
- **ST-003.** Separate confirmatory tests (preregistered, alpha-controlled) from exploratory
  analyses (clearly labeled, hypothesis-generating only).

### 7.2 Metrics to report

Net expectancy per trade and per unit time; distribution (quantiles/skew); Sharpe, Sortino,
Calmar; max drawdown; CVaR95/CVaR99 and expected shortfall; hit rate; payoff ratio;
turnover; capacity; net return decomposition (gross, fees, spread, slippage, impact,
funding); performance by asset, regime, month, volatility/liquidity bucket; calibration
(ECE, Brier, log-loss, reliability diagram).

### 7.3 Dependence-aware estimation

- **ST-010.** Use moving-block or stationary bootstrap on time-ordered PnL/outcome series to
  get confidence intervals; block length chosen from autocorrelation and disclosed.
- **ST-011.** Overlapping labels reduce the effective sample; report design-effect/effective
  N, not just row count.
- **ST-012.** Paired comparisons (candidate vs baseline) use the same dates/instruments and
  paired bootstrap or Diebold-Mariano-type tests where appropriate.

### 7.4 Multiple-testing and selection-bias controls

- **ST-020.** Correct for the number of tests with a declared method: family-wise
  (Holm/Bonferroni or White's Reality Check/SPA style) or false-discovery control.
- **ST-021 — Deflated Sharpe Ratio (DSR)** computed using the number of trials, skewness,
  kurtosis and sample length when the estimator is applicable.
- **ST-022 — Probability of Backtest Overfitting (PBO)** estimated with CSCV or a stated
  equivalent, with the exact configuration space disclosed.
- **ST-023.** A single in-sample equity curve, regardless of Sharpe, is never evidence.
- **ST-024.** Report the experiment ledger (all attempts), not only the winning one.

### 7.5 Sequential testing and optional stopping

- **ST-030.** Monitoring a strategy over time for early stop MUST use a predeclared
  alpha-spending or always-valid procedure; naive repeated p-value peeking invalidates alpha.
- **ST-031.** Bayesian monitors report the prior, likelihood, and stopping rule; posterior
  probability is not turned into a guaranteed-frequency claim.

### 7.6 Sample-size and power

- **ST-040.** Preregister the minimum detectable effect and required independent event
  count/universe of dates; use historical variance for power estimates on past data only.
- **ST-041.** Report minimum sample thresholds per subgroup; a regime/asset cell with too few
  independent outcomes is `INSUFFICIENT_EVIDENCE`, not silently pooled unless the pooling is
  preregistered.
- **ST-042.** Multiplicity across assets/regimes/horizons must be accounted for whenever
  they are searched.

### 7.7 Calibration testing

- **ST-050.** Evaluate calibration on untouched OOS data with reliability bins and ECE ≤
  preregistered bound; report bin counts and CIs.
- **ST-051.** Interval coverage tested empirically; coverage deviation beyond tolerance
  invalidates interval-based sizing/abstention.
- **ST-052.** Report Brier skill vs base rate and vs uncalibrated forecasts.

### 7.8 Economic vs statistical significance

- **ST-060.** Statistical edge must survive the declared cost and latency model; report
  break-even cost multiple (how many × assumed costs the gross edge supports).
- **ST-061.** Capacity analysis: expected impact at target notional; negative capacity
  disqualifies promotion regardless of paper Sharpe.
- **ST-062.** Stress PnL under 1.5×/2.0× costs, worse latency, widened spreads and reduced
  depth; promotion thresholds must account for stress (Gate C).

### 7.9 Reporting and reproduction

- **ST-070.** Every report states data manifest hash, code commit, config hash, seeds,
  sample sizes, experiment count, tests performed and limitations.
- **ST-071.** Independent reproduction on the frozen manifest is required for any promotion
  claim; a non-reproducible result is `INSUFFICIENT_EVIDENCE`.
- **ST-072.** Result vocabulary: `PASS_LOCAL_EXACT_VERSION`, `FAIL_LOCAL_EXACT_VERSION`,
  `PENDING_NOT_RUN`, `PASS_UAT`, `PASS_DEPLOYMENT`, `INSUFFICIENT_EVIDENCE`, `NO_GO`.

### 7.10 Mandatory baselines, holdout seal, and Phase 0 threshold calibration (folded from cross-review)

- **ST-080 — Three mandatory baselines.** Every strategy evaluation compares at least:
  - **B0 — No-trade** (the v0.5.2 shadow behaviour: 0 entries, 0 fills).
  - **B1 — Passive** buy-and-hold of the instrument over the same window and cost model.
  - **B2 — Simple rule** baseline (e.g. moving-average crossover with volatility sizing), same costs.
  The no-trade baseline has undefined Sharpe and zero drawdown; it cannot be beaten on
  drawdown and cannot be compared on Sharpe. Promotion requires positive net absolute
  return vs B0, superior risk-adjusted metrics vs B2, drawdown within the declared limit,
  and calibration better than base rate. Beating B1 on raw return is reported for context,
  not required in every regime.
- **ST-081 — Threshold calibration period (non-negotiable).** Thresholds MUST be calibrated
  on a **development/calibration window** that is separate from the confirmatory holdout.
  The holdout MUST NOT be used to estimate baseline variance, choose thresholds, select
  features/models, or tune any configuration. Using the holdout for threshold calibration
  turns it into a tuning set; the confirmatory result is then void.
- **ST-082 — Holdout seal.** The confirmatory holdout remains sealed until the protocol
  (hypotheses, metrics, thresholds, models, costs, stopping rules) is locked and hashed.
  Access occurs only under the holdout unlock budget (proposed max 3, each logged and
  signed); additional unlocks downgrade the result to exploratory.
- **ST-083 — Phase 0 questions.** Phase 0 pre-registration addresses exactly two validity
  questions, neither of which is a strategy-performance test:
  1. **Reproduction:** does the v0.5.2 environment reproduce its documented behaviour
     from pinned artifacts? A zero-entry/zero-fill replay requires the original raw inputs,
     configuration, risk/strategy config, and code version. If any of these are missing,
     the replay status MUST be `BLOCKED_MISSING_ARTIFACTS`; the outcome must not be
     reconstructed, inferred, or fabricated. Passing the test suite alone is not a replay
     reproduction.
  2. **Measurement validity:** can the data and benchmark pipeline produce valid,
     point-in-time, leakage-controlled comparisons on the development/calibration period?
- **ST-084 — No implicit edge claim.** Passing Phase 0 establishes only environment
  integrity and measurement validity. It does not establish a profitable edge and does
  not advance to D2 paper trading by itself.
- **ST-085 — Provisional thresholds.** All numeric thresholds are provisional policy gates
  until calibrated on the development/calibration period and then frozen; they are not
  scientific guarantees, and none is currently met.

Operational companion documents on the readiness branch:
`AEGIS-7-PHASE-0-PREREGISTRATION-v1.0.md` (two-question protocol, artifacts, BLOCKED rules)
and `AEGIS-7-READINESS-PLAN-v1.0.md` (prioritized workstreams, owners, blockers, gates).

Threshold harmonization (proposed; provisional):

| Metric | Canonical proposed threshold |
| --- | --- |
| Deflated Sharpe (DSR) | > 0 and multiplicity-adjusted significance where applicable |
| PBO (CSCV) | ≤ 0.10 |
| Net Sharpe | ≥ +0.10 vs B2 AND absolute ≥ 1.0 floor (both reported) |
| Max drawdown | research: pre-registered budget; live pilot: high-water stop ≤ 2.0% (draft) |
| Calibration | ECE ≤ 0.05; Brier skill vs base rate > 0 |
| Slippage model error | ≤ 25% relative error vs shadow/live (provisional) |

---

## 8. Execution realism (EX)

### 8.1 Order types and venue rules

- **EX-001.** Each execution model declares supported order types (limit, market, post-only,
  IOC/FOK where applicable), time-in-force, reduce-only/repost rules, min size/tick/precision,
  and venue-specific reject conditions.
- **EX-002.** The execution adapter validates price/qty against point-in-time instrument
  metadata before submission; invalid orders are rejected pre-trip with a reason code.
- **EX-003.** Post-only/maker orders are not assumed filled when price trades at the level;
  queue position and fill probability are modeled explicitly.
- **EX-004.** Stop/conditional semantics (if ever used) are venue-specific and tested in UAT.

### 8.2 Cost model

The per-trade cost MUST include: maker/taker fee for the assumed fee tier; spread paid
(half-spread or full depending on order type); empirical slippage distribution; market-impact
estimate; fees on both entry and exit; funding/carry for derivatives (research-only at first);
and an explicit uncertainty reserve. Formula:

```
net_edge = gross_edge - fee_entry - fee_exit - spread_cost - slippage - impact - funding - reserve
```

- **EX-010.** Fee tiers and spread/slippage estimates carry timestamps and point-in-time
  metadata; cost changes are versioned.
- **EX-011.** Costs are estimated conservatively per instrument/liquidity bucket; using a
  favorable single point estimate is prohibited.
- **EX-012.** Break-even cost multiple is reported for every candidate (ST-060).

### 8.3 Market impact and slippage models (candidates to calibrate, not assumptions)

- Linear temporary impact: `impact_bps = k * participation_rate` (fit on own fills/markouts).
- Square-root impact (research candidate): `impact_bps ≈ c * σ * sqrt(Q / ADV)` — parameters
  calibrated to observed data, validated out-of-sample; never assumed universally valid.
- Queue/level-walk model for aggressive orders: consume displayed depth level by level, then
  apply residual impact.
- For limit orders: model queue position from snapshot/delta history; fill only when enough
  trade volume trades through the queue; include cancel/repost behavior.
- **EX-020.** Impact parameters are instrument/regime/horizon-specific, fitted only on
  training periods, reported with uncertainty.
- **EX-021.** Slippage is sampled from an empirical distribution (including P99/tail) in
  stress tests; results must survive tail assumptions.

### 8.4 Latency, throughput, partial fills, rejects

- **EX-030.** Model end-to-end latency distributions (data feed → decision → order arrival)
  from measurements; stress at P99 and 2×P99, plus +1 bar/sample delay.
- **EX-031.** Partial fills, cancels, rejects, rate limits and exchange outages are explicit
  event types in the simulator, not ignored.
- **EX-032.** Ambiguous submission result → `UNKNOWN_ORDER_STATE`; block blind resubmission
  and reconcile against venue order state (UAT and future live).

### 8.5 Paper simulator validation

- **EX-040.** The paper/replay fill model MUST be validated against real observed subsequent
  book/trade data for each order type used (e.g. compare fill probabilities, markouts,
  slippage to realized behavior on UAT or conservative counterfactuals).
- **EX-041.** Simulator bias checks: compare paper fill rate/latency/cost to UAT demo fills;
  unexplained divergence is a blocker for paper→UAT promotion claims.
- **EX-042.** Paper fills and synthetic stress fills are never described as exchange fills.
- **EX-043.** Markout analysis (post-fill price movement at 1s/10s/1m/etc.) is reported per
  strategy/regime to detect adverse selection.

### 8.6 Capacity and sizing realism

- **EX-050.** Capacity = notional where expected net edge after impact remains positive and
  participation stays below a predefined share of available liquidity.
- **EX-051.** Position sizing uses the conservative lower bound of net edge and risk-authority
  caps; fractional Kelly only as research with independent caps and uncertainty, default zero
  when covariance/edge unavailable.
- **EX-052.** Correlated BTC/ETH/SOL exposure treated as common-factor concentration, not
  diversified bets.

### 8.7 Transaction-cost analysis (TCA) and reconciliation

- **EX-060.** Every fill records arrival price, decision price, executed price, fees, spread
  at arrival, slippage, and markout; TCA aggregates by strategy/order type/regime.
- **EX-061.** Reconcile orders, fills, balances and positions against venue state at startup,
  periodically, and after any ambiguous outcome; mismatches trigger SAFE_STATE.
- **EX-062.** All execution events are tagged paper/UAT/live and linked to decision/risk
  records in audit.

### 8.8 Stress matrix (minimum)

| Stress dimension | Variants |
| --- | --- |
| Costs | 1.0× baseline, 1.5×, 2.0×, 3.0×; fee-tier downgrade |
| Slippage | empirical median, P90, P99, 2×P99 |
| Latency | measured P50/P99, 2×P99, +1 bar/sample |
| Liquidity | 50% and 75% depth reduction; spread widening 2×–3× |
| Fills | fewer/no maker fills; higher reject rate; partial-fill haircut |
| Regimes | each claimed regime plus excluded/unknown regimes (must abstain) |

- **EX-070.** Stress results are part of Gate C/D evidence; failure at any declared stress
  level blocks promotion.

### 8.9 Simulator fidelity ladder and shadow calibration (folded from cross-review)

| Level | Model | Permitted use |
| --- | --- | --- |
| E0 | mid/close price fill | never for promotion |
| E1 | spread crossing + fees | early screening only |
| E2 | book walk + latency + fees + slippage | minimum for promotion evidence |
| E3 | E2 + queue model + partial fills + rejects + impact + funding | paper trading |
| E4 | shadow comparison of E3 against the live touch | pre-live calibration |

- **EX-080.** Promotion evidence MUST use at least E2; paper trading uses E3; shadow/live
  calibration uses E4.
- **EX-081.** Shadow calibration: for every intended order record the intended order, the
  E3 simulated fill, and the actual best bid/offer at decision time plus realized latency.
  Track the running discrepancy; a fill model that cannot match shadow within the
  predeclared threshold blocks promotion.
- **EX-082.** Markouts at 1s/10s/60s (or declared horizon set) after fills are recorded and
  included in cost accounting; maker fills are charged for adverse selection.

## 9. Risk governance (RG)

### 9.1 Authority hierarchy and separation of duties

Authority order (highest last): data quality gate → deterministic risk authority → human
account owner / live approver. Models, ensembles, LLMs, UI and public endpoints are never
above risk authority.

| Role | Responsibility | Cannot |
| --- | --- | --- |
| Researcher | propose hypotheses, build features/models, run preregistered experiments | approve own promotion to live; change risk limits |
| Independent Reviewer | reproduction, leakage/statistical audit, adversarial validation | run or approve the live service |
| Risk Owner | define/version risk limits, veto proposals, incident command | submit orders manually |
| Operator / On-call | monitor, acknowledge alerts, execute runbooks, trigger kill switch | override hard limits; change model code during incident |
| Security Reviewer | key custody, access review, penetration test, secrets/SBOM review | trade or approve capital |
| Legal/Compliance (qualified humans) | eligibility, jurisdiction, terms, tax review | authorize beyond risk mandate |
| Account Owner / Live Approver | written Gate F authorization, capital mandate, revocation | bypass evidence gates or auto-activate |

- **RG-001.** Separation of duties is enforced: the entity that trains/promotes a model
  MUST NOT be the sole approver of its live activation.
- **RG-002.** Every risk-limit change, model promotion, and live-authority change is a
  recorded, versioned event with actor, reason, timestamp and evidence hash.
- **RG-003.** Two-person control for any action that creates or expands live order authority.

### 9.2 Limits hierarchy

**Hard limits** are immutable at runtime; changing them is a release event requiring review
and evidence refresh. **Soft limits** may tighten automatically (never loosen) and generate
alerts. **Structural caps** bound model output regardless of forecast confidence.

The following ceilings were a Spot-only draft. They are **withdrawn for the current KDUS
futures target** and must not be applied to futures, leverage, or margin. A new
product-specific risk policy and independent review are required before UAT promotion.
These figures are not a claim of safety:

| Limit | Draft ceiling |
| --- | --- |
| Product | Historical Spot-only draft; not applicable to current KDUS target |
| Leverage | 1.0 |
| Positions | at most one open position (initial design review only) |
| Per-trade planned loss | ≤ 0.10% of pilot equity |
| Daily realized + unrealized loss stop | ≤ 0.50% of pilot equity |
| Pilot high-water drawdown stop | ≤ 2.0% |
| Total pilot capital at risk | explicit absolute amount in Gate F record |
| Withdrawals permission on API keys | prohibited |
| Minimum order compliance | orders below venue minimum are refused pre-trip |

- **RG-010.** Exact dollar amounts MUST NOT be inferred from a desired profit target; they
  are explicit absolute caps in the Gate F record.
- **RG-011.** If venue minimums conflict with the risk mandate, the correct action is
  NO_TRADE, not loosening limits.
- **RG-012.** Gross/net exposure, concentration, per-asset caps, liquidity participation,
  tail/CVaR limits, correlation-break scenarios and stale-data blocks are all evaluated
  deterministically before submission.

### 9.3 Pre-trade and real-time risk checks

Pre-trade (ordered, deterministic): schema/config match → data freshness/quality →
audit integrity → model/version/calibration presence → OOD/regime eligibility →
cost validity → net-edge lower bound → position/exposure/concentration limits →
drawdown/loss-budget state → minimum size/precision → duplicate-order check → approval.
Any failure yields a `RiskDecision` reject with reason code.

Real-time monitors: drawdown/loss accumulation; mark-to-market and margin (spot: no margin);
exposure; feed staleness; sequence gap; correlation-break; abnormal volatility; rate-limit
status; open-order count; reconciliation freshness; incident state.

- **RG-020.** Risk checks are re-run immediately at order time (not only at decision time).
- **RG-021.** Mark-to-market prices must be explicitly sourced and timestamped; missing
  marks stop new risk and trigger reconciliation.

### 9.4 Safe states, kill switch, incident response

Safe-state machine: `NORMAL → ALERT(tightened) → SAFE_STATE(new risk blocked,
entries halted) → HALTED(all new orders blocked, reconciliation required) → RECOVERY`
(human-authorized resumption with recorded reason and post-mortem).

- **RG-030.** Kill switch MUST be operable independently of the forecasting stack and the
  normal UI path (e.g. operator CLI/console, environment-level stop), retained through
  restarts, and tested at least quarterly and before each release.
- **RG-031.** Entering SAFE_STATE/HALTED MUST NOT assume flat positions; preserve state,
  block new entries, cancel per venue policy where safe, reconcile, and alert.
- **RG-032.** Unknown order outcome blocks all automated resubmission until reconciliation
  with the venue; never blindly retry a potentially duplicate order.
- **RG-033.** Audit integrity failure, state-recovery mismatch, or unexplained balance/
  position forces SAFE_STATE.

Incident severity (proposed):

| Severity | Example | Response target |
| --- | --- | --- |
| S1 | loss beyond mandate; unintended live orders; key compromise; audit tamper | immediate HALT, page all, executive/legal/security escalation |
| S2 | reconciliation mismatch; feed outage with open risk; repeated rejects | SAFE_STATE ≤ 15 min, on-call engaged |
| S3 | degraded feed, model drift alert, calibration breach (no live orders) | alert; tighten/abstain; fix in next cycle |
| S4 | cosmetic/telemetry issue | ticket |

- **RG-040.** Every S1/S2 incident has an incident record with timeline, evidence snapshots
  (logs/audit hashes), decisions, and a post-incident review published to the repo/records.

### 9.5 Key and access management

- **RG-050.** Secrets are stored in a secrets manager (or encrypted vault), never in code,
  prompts, logs, archives, dashboards, or GitHub.
- **RG-051.** API keys are least-privilege; withdrawals disabled; separate read-only keys
  for monitoring and trade-only keys for UAT/live; permissions revoked after pilot.
- **RG-052.** Key rotation schedule and revocation drills are documented; access review
  periodic and logged.
- **RG-053.** The Render public demo holds no exchange credentials; env vars contain only
  non-secret config. Public control routes remain blocked.
- **RG-054.** Any credential found in plaintext storage must be treated as exposed, rotated
  through the provider, and removed from the exposed location. Never include credentials in
  public documentation, logs, or agent prompts.

### 9.6 Model risk management and change control

- **RG-060.** Model inventory with owner, purpose, version, validation status, usage limits,
  last review date and retirement plan.
- **RG-061.** Any change to features, model, calibration, risk config, costs or execution
  logic is a new version; observe whether it resets the relevant evidence window.
- **RG-062.** Emergency changes require a recorded post-hoc review within a defined window.

---

## 10. Observability (OB)

### 10.1 Pillars and correlation

- **OB-001.** Telemetry has four pillars: metrics (timeseries), structured logs, traces
  (cross-service spans), and immutable audit events. All carry `service_version` and
  correlation IDs.
- **OB-002.** Correlation keys: `event_id`, `snapshot_id`, `forecast_id`, `decision_id`,
  `risk_decision_id`, `client_order_id`, `incident_id`.
- **OB-003.** Logs/traces never contain secrets, API keys, passwords or account PII beyond
  what is necessary; redaction is tested.

### 10.2 Metrics catalog (minimum)

| Domain | Metrics |
| --- | --- |
| Feed/data | event lag p50/p99, clock offset, completeness, gaps, duplicates, parse errors, stale duration, book resync count, depth |
| Pipeline | throughput, backpressure, late events, watermark lag, replay duration, checkpoint age |
| Features/models | warmup ratio, feature staleness, missing feature rate, inference latency, calibration (ECE/Brier) over time, drift (PSI/KS), OOD rate, abstention rate by reason, ensemble disagreement |
| Decisions | proposals, approved/rejected counts by rule, net-edge distribution, shadow counterfactual tracking |
| Risk | exposure, position, drawdown, daily loss, kill-switch state, limit hits, reconciliation age, unknown-order count |
| Execution (UAT/live later) | submit latency, ack latency, fill rate, reject rate, slippage, fees, markouts, order age, rate-limit usage |
| Audit | chain verify status/age, record count, anchor age, last verification result |
| Service | uptime, availability, error rate, latency p99, memory/disk, queue depth, restart count |

### 10.3 SLIs, SLOs and alerting (proposed thresholds to baseline)

| SLI | Draft objective | Alert |
| --- | --- | --- |
| Feed lag P99 (declared horizon budget) | within budget ≥ 99% of windows | page if stale blocks trading unexpectedly or lag exceeds 2× budget |
| Feed completeness | ≥ 99.5% declared windows | warn at < 99.9%, page < 99.5% or any unresolved gap |
| Audit chain verification | 100% of checks pass | any failure = S2+ SAFE_STATE |
| Reconciliation freshness | ≤ N seconds while authoritative state exists | stale > budget = S2 |
| Public API availability | 99.5% monthly best-effort (free host caveat) | monitor |
| Decision pipeline error rate | < 0.1% | warn/page by impact |
| Kill switch readiness | verifiable on demand | failed drill = release blocker |
| Calibration drift | ECE within tolerance | breach → abstain/review/demote |

- **OB-010.** Alert thresholds are versioned; alerts have severity, owner, runbook link and
  escalation page.
- **OB-011.** Every alert outcome is recorded; no alert silently self-resolves without an
  audit log entry.

### 10.4 Audit events and anchoring

- **OB-020.** Append-only audit chain is authoritative; every append event has kind, ids,
  payload hash, code commit and timestamps.
- **OB-021.** Checkpoints taken on schedule; external anchor (independent destination)
  proves ledger head existed at a point in time (defends against truncation/replacement).
- **OB-022.** The standalone verifier and core CLI verify must remain compatible; schema
  changes include compatibility tests.
- **OB-023 — Claim boundary.** The local hash chain is tamper-evident for existing records
  when verified but is NOT, by itself, truncation-resistant. No truncation-resistance,
  complete-history, or immutable-against-tail-deletion claim may be made unless a verified
  external tail anchor exists and its identifier/timestamp/proof are recorded. Evidence
  states anchor status explicitly; absent an anchor, record "local chain verified; no
  external tail anchor". (See DO-062.)

### 10.5 Runbooks, drills, review

- **OB-030.** Runbooks for: stale feed, sequence gap, audit failure, reconciliation mismatch,
  unknown order, kill switch, model/calibration failure, key rotation, incident escalation.
- **OB-031.** Drills: restart/recovery, kill switch, feed loss, rate-limit, partial fills,
  duplicate-submit protection — scheduled and evidenced.
- **OB-032.** Post-incident reviews stored with follow-up actions and owners.
- **OB-033.** Public read-only deployment exposes only non-sensitive status/health and
  verified audited tail; it never exposes private endpoints, balances, model weights or
  internal datasets.

---

## 11. Conditional deployment pathway (DP)

### 11.1 Environments

| Env | Purpose | Authority | Data | Notes |
| --- | --- | --- | --- | --- |
| E0 Local dev | unit/property tests | none | fixtures only | no network required |
| E1 CI | full suite on exact pins; reproducibility | none | sealed fixtures/datasets | Gate 0 |
| E2 Research/paper host | offline/live market research, paper execution | paper only | public market data + own memory | no venue creds |
| E3 Public read-only demo (Render) | status/health/audit viewer | read-only public | public Kraken ticker | no credentials, 403 controls; ephemeral on Free |
| E4 Venue UAT/demo | authenticated US Perps FIX order lifecycle, SBE market data, and FIX drop-copy reconciliation | account-provisioned UAT credentials/CompIDs | KDUS UAT endpoints after entitlement and onboarding | withdrawals disabled; no production endpoint |
| E5 Isolated live pilot | conditional product-specific real-money pilot after account-specific production cutover and all evidence gates | separate live authority | provider-confirmed production account and route | private service, product-specific risk review, Gate F required |

- **DP-001.** Environments are separated by credentials, deployment, network and data.
  Models/experiments never run inside the live execution process.
- **DP-002.** E5 MUST be private-by-default and separately deployed/reviewed; the public
  Render demo must not be repurposed as an execution host.
- **DP-003.** Free Render storage is ephemeral; persistent audit requires a paid plan with a
  persistent disk (Starter + 1 GB at `/data`). No persistence claim may be made on Free.

### 11.2 Evidence package for every promotion

A promotion request is a signed/committed evidence bundle containing at minimum:

1. Preregistration hash and experiment ID; all experiments tried (ledger).
2. Dataset manifest SHA-256 (raw + normalized), coverage/gap report, vintage policies.
3. Code commit SHA, environment lock/SBOM, dependency versions, seeds.
4. Model card: purpose, features, training period, hyperparameters, calibration, limits,
   known failure modes, owner.
5. Validation report: purged walk-forward/CPCV folds, OOS results, PBO/DSR/SPA,
   multiple-testing correction, cost/latency/impact/slippage assumptions and stress matrix,
   regime/asset breakdown, ablation vs baseline.
6. Leakage tests: future-shift, label-shuffle, time-travel, split/embargo, negative controls.
7. Reproducibility log (fresh run from pinned environment) and audit verification report.
8. Risk assessment, updated limits, runbooks and drill evidence.
9. Independent review sign-offs (statistical/security/operational/legal/eligibility as
   applicable).
10. Gate F human authorization record (for live only), with exact commit/config/hash,
    instrument, capital caps, expiry, kill switch and recovery conditions.

- **DP-010.** Missing any item = `PENDING_NOT_RUN` / `INSUFFICIENT_EVIDENCE`; promotion is
  refused.
- **DP-011.** Approval records are specific to exact artifacts hashes; any change invalidates
  the approval and requires re-evaluation.

### 11.3 Promotion/demotion flow and gates

Map to v1.0 §10 gates; no skipping:

| Gate | Deepened evidence focus | Exit |
| --- | --- | --- |
| A Data integrity | DO/ET/LK tests, manifests, clocks, book reconstruction | dataset eligible |
| B Model & calibration | MS/IF/LK/ST calibration and leakage controls | model eligible |
| C Economic edge & robustness | ST + EX OOS, DSR/PBO, cost/latency stress, capacity | strategy eligible for paper evidence |
| D Paper/shadow | natural simulated lifecycle ≥90 days / sample per threshold | paper evidence eligible |
| E Venue/security/ops | UAT Spot adapter lifecycle, reconciliation, kill-switch drills, security/legal review | operational eligibility |
| F Human live-pilot authorization | signed human record with caps/expiry | live pilot may be enabled deliberately |

- **DP-020.** Passing Gate C/D/E never automatically triggers Gate F; the live authority
  remains `live_trading_allowed=false` until a separate deliberate release activates it.
- **DP-021.** Any model, feature, cost, risk-config, venue or fee change invalidates the
  affected evidence and triggers re-review; no silent auto-deploy into live.

### 11.4 Rollout, rollback and demotion

Rollout (Gate F only): pre-flight read-only account/balance check → confirm flat → enable
one Spot instrument/one position/leverage 1.0 with fixed small capital → human-supervised
first order → verify ack, fills, fees, balances, position, audit → reconcile after every
order and restart → review TCA/markouts/slippage/losses against paper assumptions.

Rollback triggers (any): loss/drawdown limit breach; reconciliation mismatch; repeated
rejects; unexplained order/position; audit failure; latency/slippage out of tolerance;
model/calibration drift; incident; operator/kill-switch activation; approval expiry.

- **DP-030.** Rollback disables live authority, reverts to SAFE_STATE/paper, and preserves
  evidence for post-mortem; expansion requires a new written approval.
- **DP-031.** Pilot capital/notional stays fixed during observation; gains never auto-increase
  size.
- **DP-032.** After-action review compares live outcomes with frozen OOS/paper expectations;
  material divergence stops the pilot.

### 11.4.1 Operational stages D0–D6 (folded from cross-review)

| Stage | Scope | Exit evidence |
| --- | --- | --- |
| D0 Baseline integrity | Pinned environment (`websockets==17.4`); exact-pin CI; replay determinism; reproduce the documented zero-entry/zero-fill shadow outcome **only if original inputs/config/code are present; otherwise record `BLOCKED_MISSING_ARTIFACTS`** | CI report, replay diff or BLOCKED artifact list, manifest, anchor status |
| D1 Research sandbox | Intelligence layers; no order endpoints | Experiment reports; leakage sentinels pass |
| D2 Paper trading | E3 fills; ≥90 days and pre-registered sample thresholds (or written untestable statement); §7 thresholds | Paper report, calibration, capacity, stress suite |
| D3 Shadow live-read-only | Live data, no orders; E3 calibrated against live touch | Sim-vs-shadow slippage within threshold; fill-model residuals |
| D4 Micro-live sandbox | Absolute Gate F capital cap; manual approval per session; hard limits; kill switch | ≥8 weeks; metrics in bands; clean incident log; Compliance+Risk+Operations signatures |
| D5 Graduated live | Capital ladder; each rung requires fresh evidence and signed authorization | Per-rung metrics; re-validation |
| D6 Steady state | Periodic re-validation; quarterly full review; retirement or re-approval | Quarterly evidence bundle |

- **DP-040.** No stage advances automatically. Passing a gate makes a stage eligible, not
  authorized; a signatory may refuse and must record the reason.
- **DP-041.** Live stages require at least three independent signatures (Validation,
  Risk, Compliance/authorized approver) plus two-person deployment.
- **DP-042.** D0 is a reproduction and measurement-integrity stage only; it is not a
  strategy-performance test.

### 11.4.2 Capital ladder and automatic de-risking (folded from cross-review)

- **DP-050.** Rungs: 0 = $0 baseline; 1 = pilot cap; higher rungs = capped multiples of
  the pilot cap only after fresh evidence and authorization. All absolute amounts come
  from the privately held Gate F record and actual capital. Public research documentation
  must not include private account balances; example amounts are not mandates.
- **DP-051.** Automatic action on drawdown, loss limit, calibration failure, drift breach,
  execution deviation, or venue anomaly: reduce to zero, pause the strategy, or disable
  the symbol. Provisional research-scale triggers: 10% pause, 15% full stop; these must
  be aligned with the tighter draft pilot ceilings (daily loss ≤ 0.50%, high-water drawdown
  ≤ 2.0%) before any live activation.
- **DP-052.** Any reset or de-risking release requires review and a recorded reason.

### 11.4.3 Future profit retention and reinvestment preference (policy only — not implemented)

- **DP-060.** The account owner's stated preference is that, in some future approved live
  programme, **50% of realized net profit be retained (set aside) and 50% reinvested**.
  This is recorded as an accounting/allocation preference only; it is not implemented, not
  an auto-transfer, and not a guarantee of returns.
- **DP-061.** It applies only after Gate F approval and a separately signed accounting
  policy. "Realized net profit" is realized trading profit less all fees, funding,
  slippage, and applicable taxes/charges over a defined realized period; unrealized gains,
  deposits, and reinvested principal are not profit. If realized net profit is zero or
  negative, no transfer/distribution is made.
- **DP-062.** Reinvestment MUST NOT breach hard risk limits or the approved capital cap;
  risk authority and Gate F caps override the 50% preference. No automatic transfer,
  sweep, smart contract, or scheduled movement is authorized. Any future implementation
  requires written approval, audit trail, legal/tax review, and paper/UAT testing first.
- **DP-063.** The preference creates no entitlement, no profit target, and no expectation;
  it may be amended or withdrawn. Until activated it is 100% paper and no money moves.

### 11.5 Deployment status update (checked 2026-12-27)

- Both latest Render deploys were marked `live` in Render's read-only service data. The
  v0.5.2 viewer returned HTTP 200 on `/health`, `/api/state`, `/api/cvar`, and
  `/api/audit/tail`; credentials are false, orders are disabled, and `/api/cvar` reports
  unavailable without a configured dataset. The v0.7.0 URL timed out once, then returned
  HTTP 200 with `PAPER_SIMULATED`, `last_poll_error=null`, and a fresh tick at check time.
- Both actual services report Free plan with no persistent disk. The Starter + 1 GB disk in
  `render.yaml` is a desired Blueprint configuration, not the deployed configuration.
- The public v0.5.2 branch is `render-v0.5.2` at `8c3763a`. The local readiness branch
  adds fail-closed evidence validation at `29bb3e1`.
- E4/E5 do not exist. US Perps UAT is documented but selected-contract availability,
  account onboarding and credentials remain unverified; production API use depends on
  entitlement and engine cutover. No live
  authority; live-money **NO-GO**.

---

## 12. Traceability matrix (summary)

| Area | Primary interfaces | Key tests | Gate | Evidence artifact |
| --- | --- | --- | --- | --- |
| Data ontology (DO) | contracts, EventStore, manifests | schema validation, hash round-trip, vintage tests | A | schema registry, manifest hashes |
| Event-time (ET) | IntegrityMonitor, EventStore | determinism replay, reorder/late, gap/resync, clock | A | replay hash logs, quality reports |
| Model stack (MS) | Forecaster, Calibrator, UncertaintyEstimator | nested CV, calibration, ablation, drift | B/C | model card, registry, calibration report |
| Interfaces (IF) | all protocols | contract + property tests, import-boundary | all | CI test reports |
| Leakage (LK) | FeatureView, Labeler, validation | future-shift, label-shuffle, time-travel, sealed holdout | B | leakage test report + hashes |
| Statistics (ST) | PromotionEvaluator | bootstrap CIs, DSR/PBO/SPA, stress | B/C | statistical report, experiment ledger |
| Execution realism (EX) | CostModelProvider, ExecutionAdapter(paper), simulator | fill/queue tests, stress matrix, TCA | C/D | TCA report, simulator validation |
| Risk governance (RG) | RiskAuthority, kill switch | pre-trade rule tests, drill evidence | E/F | risk config hash, drill reports, approvals |
| Observability (OB) | MetricsSink | alert/drill tests, audit verify, anchoring | E | dashboards, runbooks, anchor proofs |
| Deployment pathway (DP) | all | gate review, canary, rollback drill | A–F | signed evidence bundle |

---

## 13. Revised phased roadmap (deepened)

| Phase | Scope | Deliverables | Exit tests / criteria | Gate |
| --- | --- | --- | --- | --- |
| 0 Baseline lock | pin archive/wheel hashes; CI on py3.11/3.12 exact pins | pinned env, SBOM draft, reproducible baseline report | all suite/smoke/verifier tests pass; no live paths | A(partial) |
| 1 Ontology & event substrate | schemas, registry, bitemporal store, raw/normalized lineage | `contracts`, schema registry, EventStore, manifests, clock/quality monitors | schema/round-trip/vintage tests; replay reproducibility | A |
| 2 Event-time pipeline | book reconstruction, watermark/late handling, dedup, crash recovery | deterministic pipeline, golden replays, recovery tests | reorder/gap/resync/recovery; byte-identical replay | A |
| 3 Baselines, sampling, labels, memory | bars/event samples, triple-barrier, forecast memory on ta1.audit | samplers, labeler, memory events, counterfactual records | label availability tests; ledger verifier compatible | A/B(partial) |
| 4 Leakage & validation harness | purge/embargo, walk-forward/CPCV, PBO/DSR, negative controls, registry | validation library, experiment registry, CI controls | leakage controls LK-030..037 pass; reports generated | B |
| 5 Feature/model modules | microstructure, regime, cross-market, forecast, calibration, abstention | modular implementations + model cards | incremental OOS net value or documented rejection | B/C |
| 6 Adversarial validation | freeze hypotheses; untouched holdout; stress; independent reproduction | full evidence bundle for each candidate | Gates B & C pass; otherwise archived as failed/insufficient | B/C |
| 7 Paper/shadow evidence | PaperVenue/replay with validated fill assumptions; natural observation | ≥90-day shadow records, lifecycle stats, markout/TCA | Gate D thresholds; zero-entry periods visible | D |
| 8 KDUS UAT adapter & ops | implement against public FIX/SBE specs after selected-contract UAT availability, account entitlement, FCM/clearing, UAT credentials/CompIDs and schema delivery are confirmed; lifecycle, reconciliation, kill/alert drills, security/legal review | Product-specific UAT contract tests, runbooks, drill reports, reviews | Gate E; production order code still disabled until Gate F and confirmed cutover | E |
| 9 Conditional live pilot | private service; explicit human authorization; fixed small caps | Gate F record; canary; TCA/live monitoring | Gate F approved; staged caps verified; rollback tested | F |
| 10 Expansion or withdrawal | evidence review for instrument/notional/order-type expansion | new evidence + approval | new written approval; no auto-expansion | F/new |

---

## 14. Assumptions, limitations, open items

- **Status.** v0.5.2 remains a research/paper system. No out-of-sample edge is established;
  the prior shadow had 0 natural entries/fills. This annex does not change that.
- **Not implemented.** Every new module, interface, schema, formula, threshold and gate is
  proposed. None may be cited as existing capability until implemented and evidenced.
- **No guarantee.** No method guarantees gains; draft ceilings are not claims of safety.
- **Data.** L2/L3 microstructure history for BTC/ETH/SOL does not yet exist in this repo;
  data must be collected, validated, and stored with lineage. US Perps SBE and instrument
  metadata specs are public, but no KDUS data has been collected and account-specific feed
  entitlement and schema delivery still require confirmation.
- **Infrastructure.** Free Render is ephemeral; persistent audit needs paid disk; public
  host is read-only and not a live host.
- **Human gates.** Gate F approval, legal/eligibility review, and emergency stop authority
  require qualified humans; an AI agent cannot supply them.
- **Open decisions.** Exact numeric thresholds per instrument, block-bootstrap length,
  simulator validation tolerances, observation-window lengths, fee tiers and risk caps must
  be fixed by preregistered policy for the actual market/account before use.

---

## Appendix A — Example canonical envelopes (illustrative, proposed)

```json
{
  "schema_version": "1.1.0", "kind": "market_event",
  "id": "evt:sha256:...", "event_type": "trade",
  "source": {"venue_id": "kraken:spot", "feed_id": "ws-public"},
  "instrument_id": "kraken:spot:XBT/USD",
  "event_time_ns": 1798370975294423600,
  "receive_time_ns": 1798370975301000000,
  "knowledge_from_ns": 1798370975301000000,
  "recorded_at_ns": 1798370975304000000,
  "sequence": 1234567, "quality": {"status": "healthy", "flags": []},
  "payload": {"price": "49710.8", "qty": "0.20116", "side": "buy", "trade_id": "..."},
  "payload_sha256": "...", "software_version": "8c3763a"
}
```

```json
{
  "schema_version": "1.1.0", "kind": "forecast",
  "id": "fc:sha256:...", "as_of_ns": 1798371000000000000,
  "instrument_id": "kraken:spot:XBT/USD", "model_version": "ms-xgboost-1.0.0",
  "horizon_ms": 60000, "valid_until_ns": 1798371060000000000,
  "training_data_hash": "sha256:...", "calibration_version": "cal-1.0.0",
  "payload": {"p_up": 0.57, "p_down": 0.38, "p_flat": 0.05,
              "return_quantiles_bps": {"p05": -12.0, "p50": 1.2, "p95": 14.0},
              "abstain": true, "abstain_code": "CALIBRATION_MISSING"}
}
```

```json
{
  "schema_version": "1.1.0", "kind": "decision",
  "id": "dec:sha256:...", "forecast_id": "fc:...", "policy_version": "dp-1.0.0",
  "action": "no_trade", "reason_codes": ["UNCERTAINTY_TOO_HIGH"],
  "expected_gross_bps": 3.1, "expected_net_bps": -0.4,
  "feature_snapshot_id": "fs:...", "risk_decision_id": null
}
```

## Appendix B — Minimum validation test catalog

| Class | Minimum tests |
| --- | --- |
| Unit/property | schema validation, finite/decimal handling, enum handling, hash round-trip, idempotency, boundary times |
| Data quality | stale, gap, duplicate, crossed book, out-of-order, late, reconnect/resync, clock drift |
| Determinism | raw→feature replay byte-identical; golden fixtures; offline/online parity |
| Leakage | future-shift, label-shuffle, time-travel, split/embargo, availability audit |
| Statistics | bootstrap CI, DSR/PBO computation checks, calibration/coverage, negative controls |
| Simulator/execution | queue/fill/reject/partial/latency stress, TCA, markout, reconciliation |
| Risk | every rule test, limit breach, drawdown stop, kill switch, safe-state, unknown order |
| Security/ops | import boundary, secrets scan, redaction, backup/restore, audit tamper, drill tests |
| Reproducibility | pinned env, SBOM build, fresh-run report hashes |

## Appendix C — Glossary

| Term | Meaning |
| --- | --- |
| PIT | Point-in-time; reflecting only data knowable at the decision timestamp |
| Vintage | Version of a record reflecting what was known at a particular time |
| Watermark | Bound on event time used to decide when windows/aggregates are final |
| Purge/embargo | Removal/gap separating train and test to prevent label-overlap leakage |
| Triple-barrier | Label by first touch of profit/loss/time barrier |
| DSR | Deflated Sharpe Ratio, adjusted for trials/skew/kurtosis |
| PBO/CSCV | Probability of backtest overfitting / combinatorial symmetric cross-validation |
| TCA | Transaction-cost analysis |
| SAFE_STATE / HALTED | New risk blocked (SAFE_STATE); all new orders blocked pending reconciliation (HALTED) |
| Gate F | Separate human live-pilot authorization; not automatic |

---

## Appendix D — Prior-art register and novelty discipline (folded from cross-review)

No claim of uniqueness may be made without an entry here. The constituent methods below
are published; differentiation is claimed only for integration depth, proprietary
point-in-time data, and evidence discipline.

| Method | Established prior art |
| --- | --- |
| Order-flow imbalance / microstructure | Hasbrouck (1991); Cont, Kukanov & Stoikov (2014); exchange microstructure literature |
| Order-book reconstruction / checksums | Exchange API documentation (e.g. Binance depth snapshot+diff rules) |
| HMM regimes | Hamilton (1989) |
| CUSUM change detection | Page (1954) |
| Bayesian online change-point detection | Adams & MacKay (2007) |
| Triple-barrier labels, meta-labelling, purged CV, CPCV | López de Prado (2018) |
| Probabilistic/Deflated Sharpe, minimum track record | Bailey & López de Prado (2012, 2014) |
| Probability of backtest overfitting (CSCV) | Bailey, Borwein, López de Prado & Zhu (2015) |
| Reality Check / SPA / Romano-Wolf | White (2000); Hansen (2005); Romano & Wolf (2005) |
| Stationary/block bootstrap | Politis & Romano; Künsch; Ledoit & Wolf |
| Conformal prediction / adaptive conformal | Vovk et al.; Angelopoulos & Bates; Gibbs & Candès (2021) |
| Market impact models | Kyle (1985); Almgren & Chriss (2000); Almgren et al. (2005); Bouchaud et al. |
| Queue position / markout analysis | Market-microstructure literature |
| Fractional Kelly / volatility targeting | Kelly (1956); Thorp; MacLean, Thorp & Ziemba |
| Isolation forest / robust anomaly detection | Liu, Ting & Zhou (2008); robust statistics |
| On-chain exchange-flow heuristics | Chain-analytics industry practice; heuristic, not fact |
| LLM for research summaries only | General practice; never an execution authority |

**Honest positioning.** The credible differentiators are: (1) proprietary event-time
forecast memory with counterfactual abstention outcomes; (2) evidence-weighted signal
admissibility with automatic demotion; (3) abstention treated as a measured decision;
(4) microstructure-liquidity survival and markout feedback into a versioned cost model;
(5) adversarial controls embedded in CI (sentinels, holdout unlock budget, sealed
pre-registration); and (6) strict separation of research, risk authority, execution and
human approval. None is a secret alpha source; no profitability is claimed.

---

*(End of v1.2 Deep Technical Annex. All proposed items remain unimplemented until evidenced;
live-money status remains NO-GO.)*
